"""
Import: jasný soubor se uloží sám, na zbytek se aplikace zeptá (apps/ingest/review.py) a
uložený soubor jde vrátit zpět (apps/ingest/undo.py).
"""

import re
from datetime import date, datetime, timedelta

import pytest
from cryptography.fernet import Fernet
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import Protocol, TestKind
from apps.core.models import AuditLog, Organization, Role, User
from apps.ingest import review, services, undo
from apps.ingest.models import ImportBatch, StagedMeasurement
from apps.measurements.models import Measurement, ProtocolRun, TestSession, Trial
from apps.reports.models import Audience, Report
from apps.subjects.models import Sport, Subject, SubjectExternalId
from apps.subjects.services import create_subject
from tests.test_vald import cmj, forcedecks, humantrak
from tests.zpravy import Stranka

Q = Measurement.Quality


@pytest.fixture
def lab(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    user = User.objects.create(username="laborant", organization=org, role=Role.LAB)
    sport = Sport.objects.create(organization=org, name="Lední hokej", code="hokej")
    client = Client()
    client.force_login(user)
    out = {"org": org, "user": user, "sport": sport, "client": client}
    out["adam"] = klient(out, "Adam", "Smyšlený", date(2010, 3, 2))
    out["petr"] = klient(out, "Petr", "Pokusný", date(2011, 1, 21))
    return out


def klient(lab, first, last, birth):
    return create_subject(lab["org"], {
        "first_name": first, "last_name": last, "birth_date": birth, "sex": "M",
        "level": "trained", "sport": lab["sport"]})


ADAM = ("Adam Smyšlený", "v-1", "02.03.2010")
PETR = ("Petr Pokusný", "v-2", "21.01.2011")
NOVY = ("Ondřej Nový", "v-3", "07.07.2010")
DEN = datetime.combine(timezone.localdate() - timedelta(days=2), datetime.min.time()).replace(
    hour=10, minute=5)


def radky(osoba, *vysky, den=DEN):
    return [(*osoba, den, f"Trial {i}", cmj(h)) for i, h in enumerate(vysky, start=1)]


def soubor(*radky_souboru, name="cmj.xlsx", **kwargs):
    return SimpleUploadedFile(name, forcedecks([r for blok in radky_souboru for r in blok], **kwargs))


def nahraj(lab, *files, **data):
    return lab["client"].post(reverse("import_upload"), {"file": list(files), **data})


def stav():
    return {model.__name__: model.objects.count() for model in (
        Subject, SubjectExternalId, TestSession, ProtocolRun, Trial, Measurement, Report)}


def vysky(subject):
    return sorted(Measurement.objects.filter(
        trial__protocol_run__session__subject=subject, metric__code="cmj_height")
        .values_list("value", flat=True))


# --- jasný soubor ------------------------------------------------------------------------

def test_jasny_soubor_se_ulozi_hned(lab):
    response = nahraj(lab, soubor(radky(ADAM, 34, 35), radky(PETR, 31)))
    batch = ImportBatch.objects.get()
    assert batch.status == ImportBatch.Status.COMMITTED and batch.committed_at
    assert response.url == f"{reverse('import_list')}?hotovo={batch.pk}"
    assert vysky(lab["adam"]) == [34, 35] and vysky(lab["petr"]) == [31]
    page = lab["client"].get(response.url).content.decode()
    assert "<strong>Uloženo.</strong>" in page and "Vrátit zpět" in page
    assert "Adam Smyšlený" in page and "Petr Pokusný" in page
    assert f"?den={DEN:%Y-%m-%d}" in page                     # rovnou ke zprávám z toho dne
    assert "Čeká na vás" not in page
    # staging ani jména ze souboru nezůstala
    batch.refresh_from_db()
    assert not StagedMeasurement.objects.exists() and "Smyšlený" not in str(batch.summary)


def test_nahrani_nema_vyber_formatu_ani_druhe_tlacitko(lab):
    page = lab["client"].get(reverse("import_list")).content.decode()
    form = page[page.index('id="nahrat"'):page.index("</form>", page.index('id="nahrat"'))]
    assert "<select" not in form and form.count("<button") == 1      # jen pro prohlížeč bez JS
    assert "<noscript>" in form and "odeslat()" in form
    assert "IMPORT_WATCH_DIR" not in page and "Přidat přístroj" not in page


def test_vic_souboru_najednou(lab):
    response = nahraj(lab, soubor(radky(ADAM, 34)), soubor(radky(NOVY, 33), name="b.xlsx"),
                      SimpleUploadedFile("c.csv", b"ahoj\nnic\n"))
    ulozeny, ceka = ImportBatch.objects.order_by("pk")
    assert (ulozeny.status, ceka.status) == ("committed", "parsed")
    page = lab["client"].get(response.url).content.decode()
    assert "Uloženo." in page and "Čeká na vás" in page and "1 klienta neznám" in page
    assert "není tabulka s výsledky" in page and reverse("import_detail", args=[ceka.pk]) in page


# --- kontrola: kdo, kdy, hodnoty ---------------------------------------------------------------

def test_kontrola_se_pta_jen_na_nejasne(lab):
    response = nahraj(lab, soubor(radky(ADAM, 34), radky(NOVY, 33)))
    batch = ImportBatch.objects.get()
    assert response.url == reverse("import_detail", args=[batch.pk])     # rovnou k otázce
    page = lab["client"].get(response.url)
    found = page.context["review"]
    assert [p.hint for p in found.asked] == ["Ondřej Nový"]
    assert [p.hint for p in found.known] == ["Adam Smyšlený"]
    html = page.content.decode()
    assert html.count("hotovo</span>") == 2                  # den i hodnoty jsou v pořádku
    assert "Co se uloží" in html and "Countermovement jump: 34,0 cm" in html
    assert not Measurement.objects.exists()

    lab["client"].post(reverse("import_commit", args=[batch.pk]),
                       {"kdo_vald:v-1": lab["adam"].pk, "kdo_vald:v-3": "novy",
                        "sport": lab["sport"].pk})
    novy = Subject.objects.get(external_ids__value="v-3")
    assert novy.sport == lab["sport"] and novy.identity.full_name == "Ondřej Nový"
    assert vysky(novy) == [33] and vysky(lab["adam"]) == [34]


def test_bez_odpovedi_se_neulozi_a_rekne_proc(lab):
    jmenovec = ("Adam Smyšlený", "v-9", "14.06.1995")
    nahraj(lab, soubor(radky(jmenovec, 41)))
    batch = ImportBatch.objects.get()
    url = reverse("import_commit", args=[batch.pk])
    response = lab["client"].post(url, {})
    html = response.content.decode()
    assert response.status_code == 422 and "Vyberte, kdo to je." in html
    assert "jiné datum narození (2. 3. 2010)" in html
    response = lab["client"].post(url, {"kdo_vald:v-9": "jiny"})          # hledat, ale nevybral
    assert response.status_code == 422 and not Measurement.objects.exists()
    lab["client"].post(url, {"kdo_vald:v-9": "novy"})
    assert vysky(lab["adam"]) == [] and Subject.objects.count() == 3


def test_vyhledany_klient(lab):
    nahraj(lab, soubor(radky(NOVY, 33)))
    batch = ImportBatch.objects.get()
    lab["client"].post(reverse("import_commit", args=[batch.pk]),
                       {"kdo_vald:v-3": "jiny", "klient_vald:v-3": lab["petr"].pk})
    assert vysky(lab["petr"]) == [33] and Subject.objects.count() == 2


def test_dva_lide_nemuzou_byt_jeden_klient(lab):
    nahraj(lab, soubor(radky(("Jeden Muž", "v-7", ""), 30), radky(("Druhá Žena", "v-8", ""), 50)))
    batch = ImportBatch.objects.get()
    response = lab["client"].post(reverse("import_commit", args=[batch.pk]), {
        "kdo_vald:v-7": lab["adam"].pk, "kdo_vald:v-8": lab["adam"].pk})
    assert response.status_code == 422
    assert "Stejného klienta má i Jeden Muž." in response.content.decode()
    assert not Measurement.objects.exists() and not SubjectExternalId.objects.filter(
        value="v-8").exists()


def test_vynechana_osoba_a_vsichni_vynechani(lab):
    nahraj(lab, soubor(radky(ADAM, 34), radky(NOVY, 33)))
    batch = ImportBatch.objects.get()
    url = reverse("import_commit", args=[batch.pk])
    response = lab["client"].post(url, {"kdo_vald:v-1": "preskocit", "kdo_vald:v-3": "preskocit"})
    assert response.status_code == 422 and "Všechny osoby jsou vynechané" in response.content.decode()
    lab["client"].post(url, {"kdo_vald:v-1": lab["adam"].pk, "kdo_vald:v-3": "preskocit"})
    assert Subject.objects.count() == 2 and vysky(lab["adam"]) == [34]
    # stejný soubor znovu: vynechaná osoba se dá doplnit
    response = nahraj(lab, SimpleUploadedFile("cmj.xlsx", batch.raw_file.file.open().read()))
    dalsi = ImportBatch.objects.exclude(pk=batch.pk).get()
    assert dalsi.status == ImportBatch.Status.PARSED and "1 klienta neznám" in dalsi.summary["ceka"]


def test_den_v_budoucnosti_se_zepta(lab):
    zitra = DEN + timedelta(days=10)
    nahraj(lab, soubor(radky(ADAM, 34, den=zitra)))
    batch = ImportBatch.objects.get()
    page = lab["client"].get(reverse("import_detail", args=[batch.pk]))
    (otazka,) = page.context["review"].days
    assert "to ještě nebylo" in otazka.reason and batch.status == ImportBatch.Status.PARSED
    url = reverse("import_commit", args=[batch.pk])
    pole = f"den_{zitra:%Y-%m-%d}"
    assert lab["client"].post(url, {}).status_code == 422
    for spatne in ("", f"{zitra:%Y-%m-%d}"):
        response = lab["client"].post(url, {pole: "jiny", f"{pole}_jiny": spatne})
        assert response.status_code == 422
    lab["client"].post(url, {pole: "jiny", f"{pole}_jiny": f"{DEN:%Y-%m-%d}"})
    run = ProtocolRun.objects.get()
    assert run.session.date == DEN.date()
    # hodiny zůstaly, jen den je opravený
    assert timezone.localtime(run.started_at).replace(tzinfo=None) == DEN


def test_prohozeny_den_a_mesic_a_spatne_hodiny(lab, monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *a, **k: date(2026, 6, 20))
    batch = services.stage_file(uploaded_file=soubor(
        radky(ADAM, 34, den=datetime(2026, 11, 6, 9))), user=lab["user"], organization=lab["org"])
    (otazka,) = review.build(batch, lab["user"], today=date(2026, 6, 20)).days
    assert otazka.options[0] == ("2026-06-11", "11. 6. 2026 (prohozený den a měsíc)")
    assert otazka.choice == ""                         # jen nabídka, rozhodne člověk
    stare = services.stage_file(uploaded_file=soubor(
        radky(ADAM, 34, den=datetime(2000, 1, 1, 9)), name="b.xlsx"),
        user=lab["user"], organization=lab["org"])
    (otazka,) = review.build(stare, lab["user"], today=date(2026, 6, 20)).days
    assert "špatně nastavené hodiny" in otazka.reason and otazka.options == [
        (review.FILE, "Je to správně")]


def test_americke_datum_se_neprohodi(lab):
    radek = ";".join
    csv = "\n".join([
        "ForceDecks Test Results Export", "",
        radek(["Athlete", "Athlete Id", "Date of Birth", "Test Type", "Test Date", "Trial",
               "Jump Height (Imp-Mom) [cm]"]),
        radek(["Adam Smyšlený", "v-1", "03/02/2010", "Countermovement Jump",
               "05/06/2026 2:05:00 PM", "Trial 1", "34"]),
        radek(["Petr Pokusný", "v-2", "01/21/2011", "Countermovement Jump",
               "05/20/2026 9:00:00 AM", "Trial 1", "31"])])
    batch = services.stage_file(uploaded_file=SimpleUploadedFile("us.csv", csv.encode()),
                                user=lab["user"], organization=lab["org"])
    dny = dict(batch.staged.values_list("subject_hint", "session_date"))
    assert dny == {"Adam Smyšlený": date(2026, 5, 6), "Petr Pokusný": date(2026, 5, 20)}
    assert timezone.localtime(batch.staged.get(subject_hint="Adam Smyšlený").run_started_at).hour == 14


def test_jiny_den_nez_testovani_odkud_se_nahrava(lab):
    dnes = timezone.localdate()
    session = TestSession.objects.create(organization=lab["org"], subject=lab["adam"], date=dnes)
    run = ProtocolRun.objects.create(session=session, protocol=Protocol.objects.get(code="cmj"))
    response = nahraj(lab, soubor(radky(ADAM, 34)), provedeni=run.pk)
    batch = ImportBatch.objects.get()
    assert response.url == reverse("import_detail", args=[batch.pk])
    (otazka,) = lab["client"].get(response.url).context["review"].days
    assert otazka.reason.startswith("Nahráváte k testování") and otazka.choice == ""
    url = reverse("import_commit", args=[batch.pk])
    assert lab["client"].post(url, {}).status_code == 422
    response = lab["client"].post(url, {otazka.name: dnes.isoformat()})
    assert response.url == reverse("run_entry", args=[run.pk])
    run.refresh_from_db()
    assert run.trials.count() == 1 and TestSession.objects.count() == 1


def test_naplanovane_testovani_o_den_vedle(lab):
    planovano = (DEN + timedelta(days=1)).date()
    session = TestSession.objects.create(organization=lab["org"], subject=lab["adam"], date=planovano)
    ProtocolRun.objects.create(session=session, protocol=Protocol.objects.get(code="cmj"))
    nahraj(lab, soubor(radky(ADAM, 34)))
    batch = ImportBatch.objects.get()
    assert batch.status == ImportBatch.Status.PARSED and batch.summary["ceka"] == "den měření nesedí"
    (otazka,) = review.build(batch, lab["user"]).days
    assert "Testování je naplánované na" in otazka.reason
    lab["client"].post(reverse("import_commit", args=[batch.pk]),
                       {otazka.name: planovano.isoformat()})
    assert TestSession.objects.get().date == planovano and session.protocol_runs.count() == 1


def test_bez_data_se_zepta_na_den(lab):
    nahraj(lab, SimpleUploadedFile("box.xlsx", humantrak([("Adam Smyšlený", None, None, "5", "30")])))
    batch = ImportBatch.objects.get()
    found = review.build(batch, lab["user"])
    (otazka,) = found.days
    assert otazka.day is None and otazka.choice == timezone.localdate().isoformat()
    lab["client"].post(reverse("import_commit", args=[batch.pk]),
                       {"den_bez": f"{DEN:%Y-%m-%d}", f"kdo_{found.people[0].key}": lab["adam"].pk})
    assert TestSession.objects.get().date == DEN.date()


def test_nesmyslna_hodnota_se_nepocita_dokud_ji_nekdo_nepotvrdi(lab):
    nahraj(lab, soubor(radky(ADAM, 330, 33)))
    batch = ImportBatch.objects.get()
    page = lab["client"].get(reverse("import_detail", args=[batch.pk]))
    (skupina,) = page.context["review"].values
    assert skupina.metric.code == "cmj_height" and skupina.rows[0].values == ["330,0 cm"]
    assert "Obvykle bývá 5 až 80 cm" in page.content.decode()
    lab["client"].post(reverse("import_commit", args=[batch.pk]), {"kdo_vald:v-1": lab["adam"].pk})
    assert dict(Measurement.objects.filter(metric__code="cmj_height").values_list(
        "value", "quality")) == {330: Q.EXCLUDED, 33: Q.OK}

    # tentýž test v dalším exportu: o čísle už rozhodl člověk, neptá se znovu
    response = nahraj(lab, soubor(radky(ADAM, 330, 33), radky(PETR, 30), name="b.xlsx"))
    assert "hotovo" in response.url
    assert Measurement.objects.get(value=330).quality == Q.EXCLUDED


def test_potvrzena_hodnota_se_pocita(lab):
    nahraj(lab, soubor(radky(ADAM, 85)))
    batch = ImportBatch.objects.get()
    (skupina,) = review.build(batch, lab["user"]).values
    lab["client"].post(reverse("import_commit", args=[batch.pk]),
                       {"kdo_vald:v-1": lab["adam"].pk, skupina.rows[0].name: "ano"})
    assert Measurement.objects.get(metric__code="cmj_height").quality == Q.CONFIRMED


def test_kdyz_nesedi_cely_sloupec_pta_se_jednou(lab):
    lide = [(f"Hráč {chr(65 + i)}", f"v-{20 + i}", f"0{i + 1}.01.2005") for i in range(5)]
    batch = services.stage_file(uploaded_file=soubor(*[radky(o, 3400) for o in lide]),
                                user=lab["user"], organization=lab["org"])
    found = review.build(batch, lab["user"])
    (skupina,) = found.values
    assert skupina.bulk and len(skupina.rows) == 5
    odpovedi = {f"kdo_{p.key}": "novy" for p in found.people}
    assert review.answer(found, {**odpovedi, skupina.name: "ano"}, lab["user"])
    review.save(found, lab["user"])
    assert set(Measurement.objects.filter(metric__code="cmj_height").values_list(
        "quality", flat=True)) == {Q.CONFIRMED}


def test_ulozit_jen_tohoto_klienta(lab):
    session = TestSession.objects.create(organization=lab["org"], subject=lab["adam"], date=DEN.date())
    nahraj(lab, soubor(radky(ADAM, 34), radky(NOVY, 33)), testovaci_den=session.pk)
    batch = ImportBatch.objects.get()
    html = lab["client"].get(reverse("import_detail", args=[batch.pk])).content.decode()
    assert "Uložit jen klienta Adam Smyšlený" in html
    response = lab["client"].post(reverse("import_commit", args=[batch.pk]), {
        "kdo_vald:v-1": lab["adam"].pk, "kdo_vald:v-3": "", "jen_cil": "1"}, follow=True)
    assert response.redirect_chain[0][0] == reverse("session_detail", args=[session.pk])
    assert Subject.objects.count() == 2 and "1 osoba je vynechaná." in response.content.decode()


# --- opakované soubory a ruční opravy --------------------------------------------------------------

def test_stejny_soubor_podruhe_nic_neudela(lab):
    data = soubor(radky(ADAM, 34)).read()
    nahraj(lab, SimpleUploadedFile("cmj.xlsx", data))
    before = stav()
    page = lab["client"].post(reverse("import_upload"),
                              {"file": SimpleUploadedFile("cmj.xlsx", data)}, follow=True)
    text = page.content.decode()
    ulozeno = timezone.localtime(ImportBatch.objects.get().committed_at)
    assert f"už je uložený od {ulozeno.day}. {ulozeno.month}. {ulozeno.year} {ulozeno:%H:%M}" in text
    assert stav() == before and ImportBatch.objects.count() == 1


def test_rucni_oprava_prezije_dalsi_export(lab):
    nahraj(lab, soubor(radky(ADAM, 34)))
    run = ProtocolRun.objects.get()
    pm = run.protocol.protocol_metrics.get(metric__code="cmj_height")
    lab["client"].post(reverse("run_entry", args=[run.pk]), {f"v|{pm.pk}|B||||1": "43"})
    assert vysky(lab["adam"]) == [43]
    # export za celý měsíc nese starý test znovu
    page = lab["client"].post(reverse("import_upload"), {"file": soubor(
        radky(ADAM, 34), radky(PETR, 31), name="mesic.xlsx")}, follow=True).content.decode()
    assert vysky(lab["adam"]) == [43] and vysky(lab["petr"]) == [31]
    assert "1 ručně opravené číslo zůstává, jak je." in page
    # číslo, které nikdo neopravil a přístroj ho přepočítal, se aktualizuje
    nahraj(lab, soubor(radky(PETR, 31.6), name="znovu.xlsx"))
    assert vysky(lab["petr"]) == [31.6]


def test_vymazane_cislo_v_naplanovanem_testu_import_neshodi(lab):
    session = TestSession.objects.create(organization=lab["org"], subject=lab["adam"], date=DEN.date())
    run = ProtocolRun.objects.create(session=session, protocol=Protocol.objects.get(code="cmj"))
    Trial.objects.create(protocol_run=run, number=1)          # hodnota zapsaná a zase smazaná
    nahraj(lab, soubor(radky(ADAM, 34)))
    assert vysky(lab["adam"]) == [34] and run.trials.count() == 1


def test_stejny_radek_podruhe_se_vynecha(lab):
    blok = radky(ADAM, 34)
    nahraj(lab, soubor(blok, [(*blok[0][:5], cmj(34))]))
    assert ImportBatch.objects.get().status == ImportBatch.Status.COMMITTED
    assert vysky(lab["adam"]) == [34] and Trial.objects.count() == 1


@pytest.mark.parametrize("pokusy, cisla", [
    ((1, 2), [1, 2]),                      # místo „Trial 1“ jen číslo
    (("Trial 1", "Trial 1"), [1, 2]),      # přístroj pokusy nečísluje: druhý řádek je další pokus
    (("", ""), [1, 2]),
    (("Trial 1", "Trial 1", "Trial 2"), [1, 2, 3]),
])
def test_zadny_pokus_se_neztrati(lab, pokusy, cisla):
    """Tiše zahozený pokus by nikdo nepoznal, jen by nesedělo číslo ve zprávě."""
    vys = [31, 33, 35][:len(pokusy)]
    nahraj(lab, SimpleUploadedFile("cmj.xlsx", forcedecks(
        [(*ADAM, DEN, pokus, cmj(v)) for pokus, v in zip(pokusy, vys, strict=True)])))
    trials = Trial.objects.order_by("number")
    assert [t.number for t in trials] == cisla and vysky(lab["adam"]) == vys
    for trial in trials:                   # v žádném pokusu nejsou dvě hodnoty téhož ukazatele
        kde = list(trial.measurements.values_list("metric", "side"))
        assert len(kde) == len(set(kde))


# --- vrátit zpět ------------------------------------------------------------------------------------

def test_vraceni_odebere_vsechno_co_soubor_prinesl(lab):
    session = TestSession.objects.create(organization=lab["org"], subject=lab["adam"], date=DEN.date())
    naplanovany = ProtocolRun.objects.create(session=session, protocol=Protocol.objects.get(code="cmj"),
                                             conditions={"teplota": 21})
    before = stav()
    nahraj(lab, soubor(radky(ADAM, 34, 35), radky(NOVY, 33)))
    batch = ImportBatch.objects.get()
    lab["client"].post(reverse("import_commit", args=[batch.pk]),
                       {"kdo_vald:v-1": lab["adam"].pk, "kdo_vald:v-3": "novy"})
    assert Subject.objects.count() == 3 and stav() != before

    response = lab["client"].post(reverse("import_undo", args=[batch.pk]))
    assert response.url == reverse("import_detail", args=[batch.pk])
    assert stav() == before
    naplanovany.refresh_from_db()
    assert (naplanovany.external_ref, naplanovany.started_at, naplanovany.conditions) == (
        "", None, {"teplota": 21})
    batch.refresh_from_db()
    assert batch.status == ImportBatch.Status.PARSED and batch.journal == {}
    # soubor čeká na opravu: sám se znovu neuloží a jde v něm změnit i poznaného klienta
    page = lab["client"].get(reverse("import_detail", args=[batch.pk]))
    assert "Vráceno zpět" in page.content.decode() and not page.context["review"].clear
    lab["client"].post(reverse("import_commit", args=[batch.pk]),
                       {"kdo_vald:v-1": "preskocit", "kdo_vald:v-3": lab["petr"].pk})
    assert vysky(lab["petr"]) == [33] and vysky(lab["adam"]) == []
    assert AuditLog.objects.filter(detail__vraceno_zpet=True).exists()


def test_vraceny_jasny_soubor_se_sam_znovu_neulozi(lab):
    """Kdo ho vrátil, měl důvod – i když v něm aplikace nic nejasného nevidí."""
    data = soubor(radky(ADAM, 34)).read()
    nahraj(lab, SimpleUploadedFile("cmj.xlsx", data))
    batch = ImportBatch.objects.get()
    lab["client"].post(reverse("import_undo", args=[batch.pk]))
    assert "vráceno zpět" in lab["client"].get(reverse("import_list")).content.decode()
    response = nahraj(lab, SimpleUploadedFile("cmj.xlsx", data))
    assert response.url == reverse("import_detail", args=[batch.pk]) and vysky(lab["adam"]) == []


def test_vraceni_zapomene_cislo_z_pristroje(lab):
    """Omyl v přiřazení by se jinak opakoval při každém dalším souboru."""
    nahraj(lab, soubor(radky(NOVY, 33)))
    batch = ImportBatch.objects.get()
    lab["client"].post(reverse("import_commit", args=[batch.pk]), {"kdo_vald:v-3": lab["petr"].pk})
    assert SubjectExternalId.objects.filter(subject=lab["petr"], value="v-3").exists()
    lab["client"].post(reverse("import_undo", args=[batch.pk]))
    assert not SubjectExternalId.objects.filter(value="v-3").exists()
    assert vysky(lab["petr"]) == []


def test_vraceni_odebere_i_datum_narozeni_ktere_soubor_doplnil(lab):
    """Přiřazení k nesprávnému klientovi by mu jinak nechalo cizí datum narození."""
    identity = lab["petr"].identity
    identity.set_birth_date(None)
    identity.save()
    Subject.objects.filter(pk=lab["petr"].pk).update(birth_year=None)
    nahraj(lab, soubor(radky(NOVY, 33)))
    batch = ImportBatch.objects.get()
    lab["client"].post(reverse("import_commit", args=[batch.pk]), {"kdo_vald:v-3": lab["petr"].pk})
    identity.refresh_from_db()
    assert identity.birth_date == date(2010, 7, 7)
    lab["client"].post(reverse("import_undo", args=[batch.pk]))
    identity.refresh_from_db()
    assert identity.birth_date is None and identity.full_name == "Petr Pokusný"


def test_vraceni_opravenych_hodnot_obnovi_puvodni(lab):
    nahraj(lab, soubor(radky(ADAM, 34)))
    prvni = ImportBatch.objects.get()
    nahraj(lab, soubor(radky(ADAM, 36, 37), name="novejsi.xlsx"))
    druhy = ImportBatch.objects.exclude(pk=prvni.pk).get()
    assert vysky(lab["adam"]) == [36, 37]
    # starší soubor nejde vrátit dřív než ten, který jeho testy změnil
    page = lab["client"].post(reverse("import_undo", args=[prvni.pk]), follow=True).content.decode()
    assert "doplnil soubor novejsi.xlsx" in page and vysky(lab["adam"]) == [36, 37]
    lab["client"].post(reverse("import_undo", args=[druhy.pk]))
    assert vysky(lab["adam"]) == [34]
    lab["client"].post(reverse("import_undo", args=[prvni.pk]))
    assert not Measurement.objects.exists() and not TestSession.objects.exists()


def test_prazdny_naplanovany_test_neni_hlavni_mereni(lab):
    """
    Ráno se založí test i jeho opakování po zátěži, soubor přijde jen k prvnímu. Dřív se hlavním
    stal ten prázdný a naměřená hodnota ve výsledcích dne chyběla.
    """
    from apps.analytics import queries

    session = TestSession.objects.create(organization=lab["org"], subject=lab["adam"], date=DEN.date())
    protocol = Protocol.objects.get(code="cmj")
    prvni = ProtocolRun.objects.create(session=session, protocol=protocol)
    opakovani = ProtocolRun.objects.create(session=session, protocol=protocol, is_primary=False,
                                           started_at=timezone.make_aware(DEN.replace(hour=7)))
    nahraj(lab, soubor(radky(ADAM, 34)))
    prvni.refresh_from_db()
    opakovani.refresh_from_db()
    assert prvni.is_primary and prvni.external_ref and not opakovani.is_primary
    dne = queries.session_metric_values(session)
    assert next(v["value"] for k, v in dne.items() if k[0] == "cmj_height") == 34
    # po vrácení je hlavní tentýž test jako předtím
    lab["client"].post(reverse("import_undo", args=[ImportBatch.objects.get().pk]))
    assert list(session.protocol_runs.order_by("pk").values_list("is_primary", flat=True)) == [
        True, False]


def test_vraceni_se_zepta_na_rucni_upravy(lab):
    nahraj(lab, soubor(radky(ADAM, 34)))
    batch, run = ImportBatch.objects.get(), ProtocolRun.objects.get()
    Trial.objects.create(protocol_run=run, number=9)            # někdo přidal pokus
    page = lab["client"].post(reverse("import_undo", args=[batch.pk])).content.decode()
    assert "Opravdu vrátit zpět?" in page and "Adam Smyšlený (Countermovement jump)" in page
    assert vysky(lab["adam"]) == [34]
    lab["client"].post(reverse("import_undo", args=[batch.pk]), {"presto": "1"})
    assert not ProtocolRun.objects.exists()


def test_zprava_pripravena_diky_souboru_po_vraceni_zmizi(lab):
    """Soubor den doplnil, zpráva se připravila sama; po vrácení zase připravená být nemá."""
    session = TestSession.objects.create(organization=lab["org"], subject=lab["adam"], date=DEN.date())
    imtp = ProtocolRun.objects.create(session=session, protocol=Protocol.objects.get(code="imtp"))
    trial = Trial.objects.create(protocol_run=imtp, number=1)
    for pm in imtp.protocol.protocol_metrics.all():
        for side in pm.sides or ["B"]:
            Measurement.objects.create(trial=trial, metric=pm.metric, side=side, value=(
                (pm.metric.plausible_min or 1) + (pm.metric.plausible_max or 3)) / 2)
    ProtocolRun.objects.create(session=session, protocol=Protocol.objects.get(code="cmj"))
    cmj_test = Protocol.objects.get(code="cmj")
    cmj_test.protocol_metrics.exclude(metric__code="cmj_height").delete()
    nahraj(lab, soubor(radky(ADAM, 34)))
    batch, report = ImportBatch.objects.get(), Report.objects.get()
    assert report.auto_created and batch.journal["reports"] == [report.pk]
    # do zprávy už někdo psal: aplikace to napřed řekne
    Report.objects.update(custom_note="Pozor na koleno.")
    page = lab["client"].post(reverse("import_undo", args=[batch.pk])).content.decode()
    assert f"Rozepsaná zpráva {report.report_number} se smaže i s textem" in page
    # stejně tak, když v ní někdo jen skryl část
    Report.objects.update(custom_note="")
    stranka = Stranka(lab["client"], report)
    stranka.uprav("cast-skryt", klic=stranka.cast("Co jsme naměřili"))
    page = lab["client"].post(reverse("import_undo", args=[batch.pk])).content.decode()
    assert f"Rozepsaná zpráva {report.report_number} se smaže" in page
    stranka.uprav("zpet")
    lab["client"].post(reverse("import_undo", args=[batch.pk]))
    session.refresh_from_db()
    assert not Report.objects.exists() and not session.draft_deleted
    assert Measurement.objects.filter(trial__protocol_run=imtp).exists()


def test_z_vydane_zpravy_se_hodnoty_nevraceji(lab):
    nahraj(lab, soubor(radky(ADAM, 34)))
    batch, session = ImportBatch.objects.get(), TestSession.objects.get()
    Report.objects.filter(session=session).delete()
    report = Report.objects.create(organization=lab["org"], subject=lab["adam"], session=session,
                                   report_number="FT-1", audience=Audience.ATHLETE,
                                   status=Report.Status.RELEASED, released_at=timezone.now())
    page = lab["client"].post(reverse("import_undo", args=[batch.pk]), follow=True).content.decode()
    assert "vydaná zpráva FT-1" in page and vysky(lab["adam"]) == [34]
    # rozepsaná zpráva nevadí: bez hodnot nemá o čem být
    Report.objects.filter(pk=report.pk).update(status=Report.Status.DRAFT)
    lab["client"].post(reverse("import_undo", args=[batch.pk]))
    assert not Report.objects.exists() and not TestSession.objects.exists()


def test_den_s_jinym_obsahem_pri_vraceni_zustane(lab):
    nahraj(lab, soubor(radky(ADAM, 34)))
    session = TestSession.objects.get()
    session.protocol_runs.create(protocol=Protocol.objects.get(code="imtp"))
    lab["client"].post(reverse("import_undo", args=[ImportBatch.objects.get().pk]))
    session.refresh_from_db()
    assert [r.protocol.code for r in session.protocol_runs.all()] == ["imtp"]


def test_starsi_import_bez_zapisu_vratit_nejde(lab):
    nahraj(lab, soubor(radky(ADAM, 34)))
    batch = ImportBatch.objects.get()
    assert "bez tlačítka" not in lab["client"].get(reverse("import_saved")).content.decode()
    ImportBatch.objects.update(journal={}, committed_at=None,
                               summary={"sportovci_kody": ["FTVS-0001"], "hodnot": 7})
    page = lab["client"].get(reverse("import_saved")).content.decode()
    assert "cmj.xlsx" in page and "Vrátit zpět soubor" not in page
    assert "U souborů bez tlačítka Vrátit zpět" in page          # ať nikdo tlačítko nehledá
    assert ">1 klient</span>" in page
    assert undo.check(ImportBatch.objects.get(), lab["user"]).blockers
    lab["client"].post(reverse("import_undo", args=[batch.pk]))
    assert vysky(lab["adam"]) == [34]


def test_vraceny_stary_soubor_se_hned_nesmaze(lab):
    """Čekající soubory se po 30 dnech mažou – počítá se od poslední změny, ne od nahrání."""
    nahraj(lab, soubor(radky(ADAM, 34)))
    ImportBatch.objects.update(created_at=timezone.now() - timedelta(days=90))
    batch = ImportBatch.objects.get()
    lab["client"].post(reverse("import_undo", args=[batch.pk]))
    lab["client"].get(reverse("import_list"))
    assert ImportBatch.objects.filter(pk=batch.pk).exists()
    ImportBatch.objects.update(updated_at=timezone.now() - timedelta(days=31))
    assert services.expire_stale() == 1


# --- uložené -------------------------------------------------------------------------------------------

def test_ulozene_hledani_a_odkaz_na_den(lab):
    nahraj(lab, soubor(radky(ADAM, 34)))
    nahraj(lab, soubor(radky(PETR, 31), name="petr.xlsx"))
    client = lab["client"]
    page = client.get(reverse("import_saved")).content.decode()
    den = TestSession.objects.get(subject=lab["adam"])
    assert reverse("session_detail", args=[den.pk]) in page and "Petr Pokusný" in page
    page = client.get(reverse("import_saved"), {"q": "smysl"}).content.decode()
    assert "Adam Smyšlený" in page and "Petr Pokusný" not in page
    page = client.get(reverse("import_saved"), {"q": "petr.xlsx"}).content.decode()
    assert "Petr Pokusný" in page and "Adam Smyšlený" not in page
    detail = client.get(reverse("import_detail", args=[ImportBatch.objects.first().pk]))
    assert re.search(r"/import/ulozene/#import-\d+$", detail.url)


def test_dny_v_souboru_cesky():
    from apps.ingest.views import days_text

    dny = [date(2026, 9, 14 + i) for i in range(5)]
    assert days_text([]) == "" and days_text(dny[:1]) == "Pondělí 14. 9. 2026"
    assert days_text(dny[:2]) == "2 dny, od 14. 9. 2026 do 15. 9. 2026"
    assert days_text(dny) == "5 dnů, od 14. 9. 2026 do 18. 9. 2026"


def test_zahozeny_soubor(lab):
    nahraj(lab, soubor(radky(NOVY, 33)))
    batch = ImportBatch.objects.get()
    page = lab["client"].post(reverse("import_cancel", args=[batch.pk]), follow=True).content.decode()
    assert "je zahozený" in page and "Čeká na vás" not in page
    batch.refresh_from_db()
    assert batch.status == ImportBatch.Status.CANCELLED and "Ondřej" not in str(batch.summary)
    assert not StagedMeasurement.objects.exists() and Subject.objects.count() == 2
    nahraj(lab, soubor(radky(ADAM, 34)))                       # uložený soubor zahodit nejde
    ulozeny = ImportBatch.objects.get(status="committed")
    lab["client"].post(reverse("import_cancel", args=[ulozeny.pk]))
    ulozeny.refresh_from_db()
    assert ulozeny.status == ImportBatch.Status.COMMITTED and vysky(lab["adam"]) == [34]


def test_soubor_doplni_produkt_na_kartu_klienta_a_vraceni_ho_odebere(lab):
    """Podle karty se vybírá, kdo klienta vidí (docs/pristupy.md) – i když přišel jen z přístroje."""
    adam, petr = lab["adam"], lab["petr"]
    petr.products.set(TestKind.objects.filter(code="force_plate"))   # Petr ho na kartě měl
    nahraj(lab, soubor(radky(ADAM, 34, 35), radky(PETR, 31)))
    batch = ImportBatch.objects.get()
    assert [k.code for k in adam.products.all()] == ["force_plate"]
    assert batch.journal["products"] == [[adam.pk, petr.products.get().pk]]
    undo.undo(batch, user=lab["user"])
    assert not adam.products.exists() and petr.products.count() == 1
