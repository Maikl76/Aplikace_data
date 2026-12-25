"""
Soubor, kterému aplikace nerozumí: laborant ho předá, metodik jednou vysvětlí a soubor se
rovnou načte (apps/ingest/explain.py). Příště ho aplikace pozná sama.
"""

from datetime import date, datetime
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.assistant import todo
from apps.catalog.models import DeviceFormat, ImportProfile, MetricDef, Protocol
from apps.core import access
from apps.core.models import AuditLog, Organization, Role, User
from apps.ingest import explain, services
from apps.ingest.models import ImportBatch
from apps.measurements.models import Measurement, ProtocolRun
from apps.subjects.models import Sport, Subject
from apps.subjects.services import create_subject
from tests.test_pristroje import odpovedi
from tests.test_vald import cmj, forcedecks, humantrak

DEN = datetime(2026, 9, 1, 10, 0)
INBODY = ("Name;ID;Date of Birth;Test Date;Weight (kg);PBF (%);Poznámka\n"
          "Adam Smyšlený;77;02.03.2010;01.09.2026;71,5;14,2;po snídani\n").encode()


@pytest.fixture
def lab(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    settings.LLM_ENABLED = False
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    out = {"org": org, "sport": Sport.objects.create(organization=org, name="Hokej", code="hokej")}
    for username, role in (("laborant", Role.LAB), ("metodik", Role.METHODOLOGIST),
                           ("spravce", Role.ADMIN)):
        user = User.objects.create(username=username, organization=org, role=role)
        client = Client()
        client.force_login(user)
        out[username], out[f"{username}_web"] = user, client
    access.grant(out["metodik"], configured=True, all_families=True)
    out["adam"] = create_subject(org, {
        "first_name": "Adam", "last_name": "Smyšlený", "birth_date": date(2010, 3, 2), "sex": "M",
        "level": "trained", "sport": out["sport"]})
    return out


def nahraj(client, name="inbody.csv", data=INBODY, **extra):
    return client.post(reverse("import_upload"), {"file": SimpleUploadedFile(name, data), **extra},
                       follow=True)


def drop_jump(vyska=35.0, name="Adam Smyšlený", den=DEN, **kwargs):
    return forcedecks([(name, "v-1", "02.03.2010", den, "Trial 1", cmj(vyska))],
                      test_type="Drop Jump", **kwargs)


def vysvetli(client, batch, zmeny=None, **navic):
    url = reverse("import_explain", args=[batch.pk])
    data = {**odpovedi(client.get(url), zmeny), **navic}
    return client.post(url, data, follow=True)


# --- laborant ---------------------------------------------------------------------------------

def test_laborant_neznamy_soubor_jednim_tlacitkem_preda(lab):
    page = nahraj(lab["laborant_web"])
    batch = ImportBatch.objects.get()
    text = page.content.decode()
    assert batch.status == ImportBatch.Status.UNKNOWN and page.redirect_chain[-1][0] == "/import/"
    assert "přístroj neznám" in text and "Předat metodikovi" in text and "Vysvětlit" not in text
    assert Measurement.objects.count() == 0

    page = lab["laborant_web"].post(reverse("import_hand_over", args=[batch.pk]), follow=True)
    text = page.content.decode()
    assert "jakmile ho vysvětlí, načte se sám" in text and "předáno metodikovi" in text
    assert "Předat metodikovi" not in text
    # laborant ho sám nevysvětluje
    assert lab["laborant_web"].get(reverse("import_explain", args=[batch.pk])).status_code == 403
    # tentýž soubor podruhé nic nezdvojí a zůstane předaný
    nahraj(lab["laborant_web"])
    batch.refresh_from_db()
    assert ImportBatch.objects.count() == 1 and batch.summary["predano"]


def test_predani_kdyz_pristroje_nema_kdo_nastavit(lab):
    for user in (lab["metodik"], lab["spravce"]):
        user.is_active = False
        user.save()
    nahraj(lab["laborant_web"])
    page = lab["laborant_web"].post(
        reverse("import_hand_over", args=[ImportBatch.objects.get().pk]), follow=True)
    assert "zatím nemá kdo nastavit" in page.content.decode()


def test_soubor_bez_tabulky_se_odmitne_a_nic_nevznikne(lab):
    for name, data in (("poznamky.csv", b"ahoj\nnic\n"),
                       ("klienti.csv", "Jméno;Obec\nAdam;Praha\n".encode()),
                       ("sken.xlsx", b"PK\x03\x04rozbite"), ("stary.xls", b"\xd0\xcf\x11\xe0rest")):
        page = nahraj(lab["laborant_web"], name, data)
        assert f"V souboru „{name}“" in page.content.decode(), name
    assert "Uložte soubor v Excelu jako .xlsx" in page.content.decode()
    assert ImportBatch.objects.count() == 0


# --- metodik ------------------------------------------------------------------------------------------

def test_metodik_vysvetli_a_soubor_se_ulozi_laborantovi(lab):
    nahraj(lab["laborant_web"])
    batch = ImportBatch.objects.get()
    web = lab["metodik_web"]
    # metodik na stránku Import nesmí, soubor najde v Co teď, v Dalším nastavení a u přístrojů
    assert web.get(reverse("import_list")).status_code == 403
    ukol = next(i for i in todo.waiting_for(lab["metodik"]) if "inbody.csv" in i["title"])
    assert ukol["url"] == reverse("import_explain", args=[batch.pk]) and ukol["button"] == "Vysvětlit"
    assert "1 soubor čeká" in web.get(reverse("method_settings")).content.decode()
    assert ukol["url"] in web.get(reverse("device_list")).content.decode()

    page = web.get(ukol["url"])
    navrh = {c["name"]: c for c in page.context["columns"]}
    assert navrh["Name"]["what"] == "name_column" and navrh["Test Date"]["what"] == "date_column"
    assert page.context["protocol"].code == "bodycomp"        # test podle ukazatelů
    assert navrh["PBF (%)"]["what"] == str(MetricDef.objects.get(code="body_fat_pct").pk)
    assert navrh["Poznámka"]["what"] == ""
    # jména klientů metodik nevidí, čísla a data ano
    assert not access.can(lab["metodik"], "names")
    assert navrh["Name"]["samples"] == ["•••"] and navrh["Poznámka"]["samples"] == ["•••"]
    assert navrh["Weight (kg)"]["samples"] == ["71,5"] and "Smyšlený" not in page.content.decode()

    page = vysvetli(web, batch, name="InBody 770")
    assert "Tenhle je uložený." in page.content.decode()
    batch.refresh_from_db()
    assert batch.status == ImportBatch.Status.COMMITTED and batch.uploaded_by == lab["laborant"]
    assert Measurement.objects.get(metric__code="body_fat_pct").value == 14.2
    assert ProtocolRun.objects.get().session.subject == lab["adam"]
    assert DeviceFormat.objects.get().name == "InBody 770"
    assert AuditLog.objects.filter(object_type="ImportBatch", user=lab["metodik"]).exists()
    assert not [i for i in todo.waiting_for(lab["metodik"]) if "inbody" in i["title"]]
    # příště už bez ptaní
    dalsi = INBODY.replace(b"01.09.2026", b"08.09.2026")
    assert "Uloženo." in nahraj(lab["laborant_web"], "dalsi.csv", dalsi).content.decode()


def test_po_vysvetleni_se_nactou_i_dalsi_cekajici_soubory(lab):
    nahraj(lab["laborant_web"])
    nahraj(lab["laborant_web"], "zari.csv", INBODY.replace(b"01.09.2026", b"08.09.2026"))
    nahraj(lab["laborant_web"], "novy.csv", INBODY.replace("Adam Smyšlený;77".encode(), b"Eva Nova;78"))
    prvni, druhy, treti = ImportBatch.objects.order_by("pk")
    page = vysvetli(lab["spravce_web"], prvni, name="InBody")
    for batch in (prvni, druhy, treti):
        batch.refresh_from_db()
    assert [b.status for b in (prvni, druhy, treti)] == ["committed", "committed", "parsed"]
    assert treti.summary["ceka"] == "1 klienta neznám"        # nejasný se neuloží ani tak
    assert "Aplikace načetla i soubory, které na to čekaly: zari.csv, novy.csv." in \
        page.content.decode()


def test_nejasny_soubor_po_vysvetleni_ceka_na_laboranta(lab):
    nahraj(lab["laborant_web"], data=INBODY.replace(b"02.03.2010", b"14.06.1995"))   # jmenovec
    batch = ImportBatch.objects.get()
    page = vysvetli(lab["metodik_web"], batch, name="InBody")
    assert "Na zbytek odpoví ten, kdo soubor nahrál." in page.content.decode()
    batch.refresh_from_db()
    assert batch.status == ImportBatch.Status.PARSED and Measurement.objects.count() == 0
    assert "1 klienta neznám" in lab["laborant_web"].get(reverse("import_list")).content.decode()


def test_soubor_ktery_mezitim_vysvetlil_nekdo_jiny_se_jen_nacte(lab):
    nahraj(lab["laborant_web"])
    batch = ImportBatch.objects.get()
    vysvetli(lab["spravce_web"], batch, name="InBody")
    ImportBatch.objects.all().delete()
    # soubor čeká, ale přístroj už aplikace zná (třeba přišel s katalogem)
    DeviceFormat.objects.update(is_active=False)
    Measurement.objects.all().delete()
    ProtocolRun.objects.all().delete()
    nahraj(lab["laborant_web"], "jiny.csv", INBODY + b"\n")
    DeviceFormat.objects.update(is_active=True)
    batch = ImportBatch.objects.get()
    assert batch.status == ImportBatch.Status.UNKNOWN
    page = lab["spravce_web"].get(reverse("import_explain", args=[batch.pk]), follow=True)
    assert "Uloženo." in page.content.decode() and DeviceFormat.objects.count() == 1


def test_nahrani_podruhe_pozna_pristroj_pridany_mezitim(lab):
    nahraj(lab["laborant_web"])
    web = lab["spravce_web"]
    web.post(reverse("device_new"), {"file": SimpleUploadedFile("vzor.csv", INBODY)})
    page = web.get(reverse("device_columns"))
    page = web.post(reverse("device_columns"), {**odpovedi(page), "name": "InBody"}, follow=True)
    assert "Aplikace načetla i soubor, který na to čekal: inbody.csv." in page.content.decode()
    assert ImportBatch.objects.get().status == ImportBatch.Status.COMMITTED


# --- test, který aplikace nezná (VALD) ----------------------------------------------------------------------

def _soubor_se_dvema_testy():
    """Jeden export: známý výskok a neznámý Drop Jump."""
    import io

    import openpyxl

    znamy = openpyxl.load_workbook(io.BytesIO(forcedecks(
        [("Adam Smyšlený", "v-1", "02.03.2010", DEN, "Trial 1", cmj(33.0))])))
    for row in list(openpyxl.load_workbook(io.BytesIO(drop_jump())).active.iter_rows(
            min_row=9, values_only=True)):
        znamy.active.append(row)
    out = io.BytesIO()
    znamy.save(out)
    return out.getvalue()


def test_znamy_test_se_ulozi_a_neznamy_pocka(lab):
    page = nahraj(lab["laborant_web"], "smes.xlsx", _soubor_se_dvema_testy())
    text = page.content.decode()
    assert "Uloženo." in text and "Test „Drop Jump“ aplikace nezná, jeho 1 řádek se neuložil." in text
    batch = ImportBatch.objects.get()
    assert [r.protocol.code for r in ProtocolRun.objects.all()] == ["cmj"]
    lab["laborant_web"].post(reverse("import_hand_over", args=[batch.pk]))
    assert explain.to_explain(lab["metodik"]) == [batch]

    # vysvětlení: seskok patří k jinému testu, výška z něj nesmí spadnout do výšky výskoku
    dj = Protocol.objects.create(organization=lab["org"], code="dj", name="Drop jump",
                                 family="force_plate")
    page = lab["metodik_web"].get(reverse("import_explain", args=[batch.pk]))
    assert page.context["layout"].test_type == "Drop Jump" and page.context["protocol"] == dj
    assert page.context["columns"][0]["what"] == ""
    page = vysvetli(lab["metodik_web"], batch, {
        "Jump Height (Imp-Mom) [cm]": {"": "nova", "_new_name": "Výška seskoku", "_new_unit": "cm"}})
    assert "Tenhle je uložený." in page.content.decode()
    vyska = MetricDef.objects.get(name="Výška seskoku")
    assert Measurement.objects.get(metric=vyska).value == 35.0
    assert Measurement.objects.filter(metric__code="cmj_height").count() == 1
    assert ProtocolRun.objects.count() == 2                  # výskok se nezdvojil
    # poznámka u souboru ani úkol pro metodika nezůstaly
    text = lab["laborant_web"].get(reverse("import_saved")).content.decode()
    assert "Drop Jump" not in text and explain.to_explain(lab["metodik"]) == []


def test_ulozeny_soubor_jde_doplnit_kdyz_se_test_vysvetlil_jinde(lab):
    nahraj(lab["laborant_web"], "smes.xlsx", _soubor_se_dvema_testy())
    prvni = ImportBatch.objects.get()
    lab["laborant_web"].post(reverse("import_hand_over", args=[prvni.pk]))
    assert explain.to_explain(lab["metodik"]) == [prvni]
    dj = Protocol.objects.create(organization=lab["org"], code="dj", name="Drop jump",
                                 family="force_plate")
    profile = ImportProfile.objects.create(device="vald_forcedecks", test_type="Drop Jump", protocol=dj)
    profile.columns.create(column="Flight Time [ms]", metric=MetricDef.objects.create(
        code="dj_doba", name="Doba letu", family="force_plate", unit="ms"))
    text = lab["laborant_web"].get(reverse("import_saved")).content.decode()
    assert "Test Drop Jump už aplikace zná" in text and "Doplnit ze souboru" in text
    assert explain.to_explain(lab["metodik"]) == []         # na metodika už nečeká
    # stránka vysvětlení druhý stejný test nezaloží
    page = lab["spravce_web"].get(reverse("import_explain", args=[prvni.pk]), follow=True)
    assert "už aplikace zná" in page.content.decode()
    lab["laborant_web"].post(reverse("import_restage", args=[prvni.pk]))
    assert Measurement.objects.get(metric__code="dj_doba").value == 500
    text = lab["laborant_web"].get(reverse("import_saved")).content.decode()
    assert "Doplnit ze souboru" not in text and ProtocolRun.objects.count() == 2


def test_soubor_jen_s_neznamym_testem_neni_ulozeno_nula(lab):
    page = nahraj(lab["laborant_web"], "dj.xlsx", drop_jump())
    batch = ImportBatch.objects.get()
    assert batch.status == ImportBatch.Status.UNKNOWN
    text = page.content.decode()
    assert "test Drop Jump neznám" in text and "Uloženo" not in text.split('id="ceka"')[1]
    assert Subject.objects.count() == 1


def test_neznamy_test_v_kontrole_prezije_predani_i_ulozeni(lab):
    """Soubor s otázkou i neznámým testem: předá se hned, metodik o něm ví i po uložení."""
    data = _soubor_se_dvema_testy()
    lab["adam"].delete()
    nahraj(lab["laborant_web"], "smes.xlsx", data)
    batch = ImportBatch.objects.get()
    page = lab["laborant_web"].get(reverse("import_detail", args=[batch.pk])).content.decode()
    assert "jeho 1 řádek se neuloží." in page
    lab["laborant_web"].post(reverse("import_hand_over", args=[batch.pk]))
    assert explain.to_explain(lab["metodik"]) == [batch]
    lab["laborant_web"].post(reverse("import_commit", args=[batch.pk]), {"kdo_vald:v-1": "novy"})
    batch.refresh_from_db()
    assert batch.status == ImportBatch.Status.COMMITTED and explain.to_explain(lab["metodik"]) == [batch]


def test_metodik_vysvetluje_jen_testy_svych_produktu(lab):
    nahraj(lab["laborant_web"], "dj.xlsx", drop_jump())
    batch = ImportBatch.objects.get()
    spiro = User.objects.create(username="spiro", organization=lab["org"], role=Role.METHODOLOGIST)
    access.grant(spiro, configured=True, all_families=False, families=["spiro"])
    web = Client()
    web.force_login(spiro)
    url = reverse("import_explain", args=[batch.pk])
    page = web.get(url)
    codes = {p.code for p in page.context["protocols"]}
    assert "cmj" not in codes
    response = web.post(url, {**odpovedi(page), "protocol": Protocol.objects.get(code="cmj").pk})
    assert response.status_code == 422 and "protocol" in response.context["errors"]
    assert not ImportProfile.objects.filter(test_type="Drop Jump").exists()


def test_jednotky_sloupcu_a_prevody_pro_rucni_vyber(lab):
    """Sloupec v g a ukazatel v kg: prohlížeč převod nastaví sám, jinak by vyšlo 1000× víc."""
    nahraj(lab["laborant_web"], "sken.csv", "Name;Test Date;Lean (g);Speed (m/s)\n"
                                            "Adam Smyšlený;01.09.2026;63120;5\n".encode())
    page = lab["metodik_web"].get(reverse("import_explain", args=[ImportBatch.objects.get().pk]))
    data = page.context["explain_data"]
    assert [s["unit"] for s in data["sloupce"]] == ["", "", "g", "m/s"]
    assert data["prevody"]["g>kg"] == "0,001" and data["prevody"]["ms>s"] == "0,001"
    script = Path("static/js/import.js").read_text(encoding="utf-8")
    assert 'data.prevody[s.unit + ">" + m.unit.toLowerCase()]' in script
    assert '@change="vybrano(s)"' in Path("templates/ingest/explain.html").read_text(encoding="utf-8")


def test_navrhy_po_vyberu_testu(lab):
    nahraj(lab["laborant_web"])
    batch = ImportBatch.objects.get()
    bodycomp = Protocol.objects.get(code="bodycomp")
    data = lab["metodik_web"].get(reverse("import_explain", args=[batch.pk]),
                                  {"navrhy": bodycomp.pk}).json()["sloupce"]
    assert data["0"]["what"] == "name_column"
    assert data["5"]["what"] == str(MetricDef.objects.get(code="body_fat_pct").pk)


# --- cizí pracoviště a cizí soubory -----------------------------------------------------------------------------

def test_soubor_jineho_pracoviste_metodik_neotevre(lab):
    jinde = Organization.objects.create(name="Jiné", short_name="jine")
    cizi = User.objects.create(username="cizi", organization=jinde, role=Role.METHODOLOGIST)
    access.grant(cizi, configured=True, all_families=True)
    nahraj(lab["laborant_web"])
    batch = ImportBatch.objects.get()
    lab["laborant_web"].post(reverse("import_hand_over", args=[batch.pk]))
    web = Client()
    web.force_login(cizi)
    assert web.get(reverse("import_explain", args=[batch.pk])).status_code == 404
    assert explain.to_explain(cizi) == []


def test_stejny_soubor_ktery_uz_nahral_kolega(lab):
    """Účet s rozsahem cizí čekající soubor nevidí – dozví se to, místo stránky „nenalezeno“."""
    data = forcedecks([("Ondřej Nový", "v-5", "07.07.2010", DEN, "Trial 1", cmj(33.0))])
    nahraj(lab["laborant_web"], "a.xlsx", data)
    omezeny = User.objects.create(username="omezeny", organization=lab["org"], role=Role.LAB)
    access.grant(omezeny, configured=True, all_sports=False)
    omezeny.access.sports.set([lab["sport"]])
    access.forget(omezeny)
    web = Client()
    web.force_login(omezeny)
    page = nahraj(web, "b.xlsx", data)
    assert page.status_code == 200 and "už nahrál někdo jiný" in page.content.decode()
    assert ImportBatch.objects.count() == 1


# --- bez data v souboru ----------------------------------------------------------------------------------------------

def test_dva_soubory_bez_data_se_nepletou(lab):
    """HumanTrak bez data: druhý soubor nesmí přepsat čísla z prvního."""
    for name, uhel, den in (("a.xlsx", "30", "2026-09-01"), ("b.xlsx", "36", "2026-09-08")):
        data = humantrak([("Adam Smyšlený", None, None, "5", uhel)])
        batch = services.stage_file(uploaded_file=SimpleUploadedFile(name, data),
                                    user=lab["laborant"], organization=lab["org"])
        services.apply_assignments(batch, {k: lab["adam"].pk for k in batch.summary["subjects"]},
                                   lab["laborant"])
        services.commit_batch(batch, user=lab["laborant"], default_date=date.fromisoformat(den))
    uhly = Measurement.objects.filter(metric__code="boxlift_spine_flex_lift").order_by(
        "trial__protocol_run__session__date")
    assert [m.value for m in uhly] == [30, 36]
    with pytest.raises(services.NothingNew):               # tentýž soubor ale pozná
        services.stage_file(uploaded_file=SimpleUploadedFile("b2.xlsx", data),
                            user=lab["laborant"], organization=lab["org"])


def test_vsechno_ze_souboru_se_vejde_do_databaze(lab):
    """PostgreSQL na serveru delší text odmítne celý soubor, SQLite na počítači ho tiše přijme."""
    dlouhe = "Maximilián Bartoloměj " + "Velmidlouhý" * 20
    soubory = {
        "humantrak.xlsx": humantrak([(dlouhe, DEN, "10:00", "5", "30")]),
        "bez-cisla.xlsx": forcedecks([(dlouhe, "", "02.03.2010", DEN, "Trial 1", cmj(33.0))]),
        "x" * 60: forcedecks([("Eva Nova", "v" * 150, "", DEN, "Trial 1", cmj(33.0))])}
    for name, data in soubory.items():
        batch = services.stage_file(uploaded_file=SimpleUploadedFile(name, data),
                                    user=lab["laborant"], organization=lab["org"])
        assert batch.staged.exists(), name
        for record in (batch, batch.raw_file, *batch.staged.all()):
            for field in record._meta.concrete_fields:
                if limit := getattr(field, "max_length", None):
                    assert len(str(getattr(record, field.name) or "")) <= limit, (name, field.name)
        assert set(batch.staged.values_list("subject_key", flat=True)) == set(batch.summary["subjects"])


# --- vrácení, když se mezitím něco změnilo --------------------------------------------------------------------------------

def test_vraceni_souboru_ze_smazaneho_pristroje(lab):
    nahraj(lab["laborant_web"])
    batch = ImportBatch.objects.get()
    vysvetli(lab["spravce_web"], batch, name="InBody")
    device = DeviceFormat.objects.get()
    lab["spravce_web"].post(reverse("device_delete", args=[device.pk]))
    assert Measurement.objects.count() == 2                 # výsledky zůstaly
    page = lab["laborant_web"].post(reverse("import_undo", args=[batch.pk]), follow=True)
    assert "Vráceno zpět" in page.content.decode() and Measurement.objects.count() == 0
    batch.refresh_from_db()
    assert batch.status == ImportBatch.Status.UNKNOWN and batch.adapter == ""


def test_vraceni_kdyz_soubor_na_disku_chybi(lab):
    data = forcedecks([("Adam Smyšlený", "v-1", "02.03.2010", DEN, "Trial 1", cmj(33.0))])
    nahraj(lab["laborant_web"], "a.xlsx", data)
    batch = ImportBatch.objects.get()
    raw = batch.raw_file
    raw.file.storage.delete(raw.file.name)
    page = lab["laborant_web"].post(reverse("import_undo", args=[batch.pk]), follow=True)
    assert "Vráceno zpět, v aplikaci po souboru nic nezůstalo." in page.content.decode()
    assert Measurement.objects.count() == 0
    batch.refresh_from_db()
    assert batch.status == ImportBatch.Status.CANCELLED
    # a jde ho nahrát znovu
    assert "Uloženo." in nahraj(lab["laborant_web"], "a.xlsx", data).content.decode()
