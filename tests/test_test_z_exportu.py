"""
Formulář testu → krok „Co se měří“ → Načíst ze souboru z přístroje.

- z ukázkového exportu se navrhnou metriky jen ze sloupců s čísly; jméno,
  datum a další údaje o člověku i textové sloupce se vynechají;
- sloupce téže metriky (levá/pravá, části těla) se spojí do jednoho řádku;
  známé sloupce dostanou metriku z katalogu (i s převodem jednotek);
- po uložení testu může vzniknout přístroj s přiřazenými sloupci – vypnutý,
  dokud ho člověk nezkontroluje a neuloží; soubory z něj do té doby čekají;
- přístroje patří k nastavení testů: metodik bez importu do nich smí a po
  uložení se vrací k testu, ze kterého přišel; laborant bez nastavení testů ne.
"""

import json
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from django.conf import settings as dj_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.catalog.models import DeviceFormat, ImportProfile, MetricDef, Protocol
from apps.catalog.protocol_views import SESSION_EXPORT
from apps.core import access
from apps.core.middleware import section_rule
from apps.core.models import Organization, Role, User
from apps.ingest import device_setup as setup
from apps.ingest import services
from apps.ingest.models import ImportBatch
from tests.test_pristroje import odpovedi

BASE = Path(dj_settings.BASE_DIR)
IZOKINETIKA = BASE / setup.DEMO_EXPORTS["izokinetika"][1]
DEXA = BASE / setup.DEMO_EXPORT
URL = "/sporty/testy/z-exportu/"


@pytest.fixture
def lab(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    admin = User.objects.create(username="spravce", organization=org, role=Role.ADMIN)
    metodik = User.objects.create(username="metodik", organization=org, role=Role.METHODOLOGIST)
    access.grant(metodik, configured=True, all_families=True)
    return {"org": org, "admin": admin, "metodik": metodik}


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _groups(path, protocol=None):
    with path.open("rb") as fileobj:
        sample = setup.read_sample(fileobj)
    return setup.propose_groups(sample, None, protocol)


def test_navrh_z_izokinetiky_vynecha_cloveka_a_spoji_strany(db):
    call_command("seed_catalog", verbosity=0)
    data = _groups(IZOKINETIKA)
    assert data["identity"] == {"name_column": "Name", "id_column": "Patient ID",
                                "date_column": "Test Date", "birth_column": "Birth Date",
                                "sex_column": "Sex"}
    groups = {g["label"]: g for g in data["groups"]}
    assert list(groups) == ["Peak Torque Ext [Nm]", "Peak Torque Flex [Nm]", "H/Q Ratio [%]",
                            "Total Work Ext [J]"]                  # „Comment“ je text
    torque = groups["Peak Torque Ext [Nm]"]
    assert (torque["metric"], torque["new_name"], torque["new_unit"]) == (
        "nova", "Peak Torque Ext", "Nm")
    assert torque["sides"] == ["L", "R"] and torque["decimals"] == 1
    assert [(c["column"], c["side"], c["sample"]) for c in torque["columns"]] == [
        ("Peak Torque Left Ext (Nm)", "L", "212,4"), ("Peak Torque Right Ext (Nm)", "R", "224,8")]
    assert groups["Total Work Ext [J]"]["decimals"] == 0
    assert len({g["key"] for g in data["groups"]}) == 4


def test_navrh_z_dexa_najde_katalog_prevod_a_casti_tela(db):
    call_command("seed_catalog", verbosity=0)
    groups = _groups(DEXA, Protocol.objects.get(code="bodycomp"))["groups"]
    by_code = {MetricDef.objects.get(pk=g["metric"]).code: g for g in groups
               if g["metric"] != "nova"}
    assert by_code["lean_mass"]["columns"][0]["factor"] == 0.001        # g → kg
    segment = by_code["segment_lean_mass"]
    assert segment["sides"] == ["B", "L", "R"]
    assert segment["segments"] == ["paze", "noha", "trup"]
    assert len(segment["columns"]) == 5
    new = {g["label"] for g in groups if g["metric"] == "nova"}
    assert new == {"Total Fat [g]", "Total BMD [g/cm2]"}                  # raději nové než omyl


def test_nazev_nove_metriky_a_desetinna_mista():
    assert setup.proposed_name("Peak Torque Left Ext (Nm)") == "Peak Torque Ext"
    assert setup.proposed_name("Right Leg Lean (g)") == "Lean"
    assert setup.proposed_name("Jump height [cm]") == "Jump height"
    assert setup.guess_decimals(["1,284", "1,1", "2"]) == 3
    assert setup.guess_decimals(["12,50000", "7"]) == 1
    assert setup.guess_decimals(["1180", "text"]) == 0


def test_nacteni_ukazky_a_souboru(lab):
    client = _client(lab["metodik"])
    response = client.post(URL, {"ukazka": "izokinetika"})
    assert response.status_code == 200
    data = response.json()
    assert data["soubor"] == "ukazkovy-export-izokinetika.csv"
    assert len(data["skupiny"]) == 4
    assert "Den měření: Test Date" in data["identita"]
    assert "Jméno a příjmení: Name" in data["identita"]
    stored = client.session[SESSION_EXPORT]
    assert stored["header"][:3] == ["Patient ID", "Name", "Test Date"] and len(stored["rows"]) == 3

    upload = SimpleUploadedFile("sken.csv", DEXA.read_bytes())
    data = client.post(URL, {"soubor": upload}).json()
    assert data["soubor"] == "sken.csv" and len(data["skupiny"]) == 7
    assert client.session[SESSION_EXPORT]["soubor"] == "sken.csv"


@pytest.mark.parametrize("post, chyba", [
    ({"ukazka": "../settings.py"}, "nepodařilo přečíst"),
    ({}, "Vyberte soubor"),
    ({"soubor": SimpleUploadedFile("text.csv", "Jméno;Poznámka\nAdam;dobrý\n".encode())},
     "nenašel sloupce"),
])
def test_chyby_nacteni(lab, post, chyba):
    response = _client(lab["metodik"]).post(URL, post)
    assert response.status_code == 400 and chyba in response.json()["chyba"]


def test_velky_soubor_se_odmitne(lab, monkeypatch):
    monkeypatch.setattr("apps.catalog.protocol_views.MAX_EXPORT_BYTES", 100)
    response = _client(lab["metodik"]).post(
        URL, {"soubor": SimpleUploadedFile("velky.csv", DEXA.read_bytes())})
    assert response.status_code == 400 and "moc velký" in response.json()["chyba"]


def test_bez_nastaveni_testu_navrhy_nejsou(lab):
    laborant = User.objects.create(username="lab", organization=lab["org"], role=Role.LAB)
    client = _client(laborant)
    assert client.post(URL, {"ukazka": "izokinetika"}).status_code == 403
    assert SESSION_EXPORT not in client.session


def _form_from_export(client, *, import_too=True, name="Izokinetika kolene", demo="izokinetika",
                      units=None):
    """Formulář testu, jak ho odešle prohlížeč po „Přidat vybrané do testu“."""
    groups = client.post(URL, {"ukazka": demo}).json()["skupiny"]
    form = {"name": name, "family": "dynamometry", "device": "", "trials": "3",
            "active": "on", "radek": []}
    for i, g in enumerate(groups):
        key = str(100 + i)
        g["new_unit"] = (units or {}).get(g["new_name"], g["new_unit"])
        form["radek"].append(key)
        form.update({f"m{key}_metric": g["metric"], f"m{key}_new_name": g["new_name"],
                     f"m{key}_new_unit": g["new_unit"], f"m{key}_new_dir": "neutral",
                     f"m{key}_new_rule": "prumer", f"m{key}_new_decimals": g["decimals"],
                     f"m{key}_sides": g["sides"], f"m{key}_sloupce": json.dumps(g["columns"])})
    form["m100_primary"] = "on"
    if import_too:
        form.update({"nastavit_import": "on", "nazev_pristroje": "Izokinetický dynamometr"})
    return form


def test_ulozeni_testu_pripravi_pristroj_a_import_ho_pak_pozna(lab):
    org, metodik = lab["org"], lab["metodik"]
    client = _client(metodik)
    response = client.post(reverse("test_new"), _form_from_export(client))
    device = DeviceFormat.objects.get(name="Izokinetický dynamometr")
    assert response.url == reverse("device_edit", args=[device.pk]) + "?test=novy"
    protocol = Protocol.objects.get(name="Izokinetika kolene")
    assert device.protocol == protocol and not device.is_active
    assert (device.date_column, device.name_column, device.id_column) == (
        "Test Date", "Name", "Patient ID")
    profile = ImportProfile.objects.get(device=device.adapter_code)
    assert not profile.is_active and profile.columns.count() == 8
    flex = profile.columns.get(column="Peak Torque Right Flex (Nm)")
    assert (flex.metric.name, flex.side, flex.factor) == ("Peak Torque Flex", "R", 1.0)
    pm = protocol.protocol_metrics.get(metric=flex.metric)
    assert pm.sides == ["L", "R"]
    assert SESSION_EXPORT not in client.session                     # ukázka z relace pryč

    # nedokončený přístroj import nepoužije – soubor zatím čeká
    batch = services.stage_file(
        uploaded_file=SimpleUploadedFile("koleno.csv", IZOKINETIKA.read_bytes()),
        user=lab["admin"], organization=org)
    assert batch.status == ImportBatch.Status.UNKNOWN

    # tři otázky: všechno vyplněné, stačí uložit
    page = client.get(response.url)
    assert page.status_code == 200 and page.context["back"] == reverse("test_list")
    found = [c["what"] for c in page.context["columns"]]
    assert sum(what.isdigit() for what in found) == 8
    assert {"name_column", "date_column", "id_column"} <= set(found)
    response = client.post(response.url, odpovedi(page))
    assert response.url == reverse("test_list")                     # zpátky, kde test zakládal
    device.refresh_from_db()
    profile.refresh_from_db()
    assert device.is_active and profile.is_active

    # soubor, který na přístroj čekal, se mezitím načetl sám
    batch.refresh_from_db()
    assert batch.adapter == device.adapter_code and batch.status == ImportBatch.Status.PARSED
    assert any("koleno.csv" in str(m) for m in response.wsgi_request._messages)
    staged = {(s.subject_hint, s.metric_code, s.side): s.value for s in batch.staged.all()}
    torque = MetricDef.objects.get(name="Peak Torque Ext").code
    assert staged[("Testovací Adam", torque, "L")] == pytest.approx(212.4)
    assert staged[("Vzorový Cyril", torque, "R")] == pytest.approx(239.6)


def test_bez_zaskrtnuti_importu_jen_test(lab):
    client = _client(lab["metodik"])
    response = client.post(reverse("test_new"), _form_from_export(client, import_too=False))
    assert response.url == reverse("test_list")
    assert Protocol.objects.filter(name="Izokinetika kolene").exists()
    assert not DeviceFormat.objects.exists()
    assert SESSION_EXPORT not in client.session          # ukázka se jmény v relaci nezůstala


def test_podvrzene_sloupce_se_neprevezmou(lab):
    client = _client(lab["metodik"])
    form = _form_from_export(client)
    form["m100_sloupce"] = json.dumps([{"column": "Neexistuje", "side": "L"},
                                       {"column": "Name", "side": "X", "factor": "abc"}, "text"])
    form["m101_sloupce"] = "{nejde to přečíst"
    client.post(reverse("test_new"), form)
    profile = DeviceFormat.objects.get().profile()
    columns = {c.column: c for c in profile.columns.all()}
    assert "Neexistuje" not in columns
    assert (columns["Name"].side, columns["Name"].factor) == ("", 1.0)   # strana a převod opraveny
    assert "Peak Torque Left Flex (Nm)" not in columns                  # řádek s rozbitým JSON
    assert "H/Q Ratio Left (%)" in columns


def test_bez_nacteneho_exportu_pristroj_nevznikne(lab):
    client = _client(lab["metodik"])
    form = _form_from_export(client)
    session = client.session
    del session[SESSION_EXPORT]
    session.save()
    assert client.post(reverse("test_new"), form).url == reverse("test_list")
    assert not DeviceFormat.objects.exists()


def test_formular_nabizi_nacteni_z_exportu(lab):
    page = _client(lab["metodik"]).get(reverse("test_new")).content.decode()
    assert "Načíst ze souboru z přístroje" in page and reverse("test_from_export") in page
    assert "nacistExport('izokinetika')" in page and "nacistExport('dexa')" in page


def test_pruvodce_pristrojem_je_nastaveni_testu(lab):
    assert section_rule("/import/pristroje/3/", "GET") == "settings_tests"
    assert section_rule("/import/pristroje/novy/", "POST") == "settings_tests"
    assert section_rule("/import/", "GET") == "measure"
    metodik = _client(lab["metodik"])
    page = metodik.get(reverse("device_new"))
    assert page.status_code == 200 and page.context["back"] == reverse("device_list")
    page = metodik.get(reverse("device_list")).content.decode()
    # Import nemá, stránka je pro něj v Metodice
    assert "← Další nastavení" in page and 'href="/import/"' not in page
    assert 'aria-label="Metodika testování"' in page
    assert metodik.get(reverse("import_list")).status_code == 403      # data neimportuje
    laborant = User.objects.create(username="lab", organization=lab["org"], role=Role.LAB)
    response = _client(laborant).get(reverse("device_new"))
    assert response.status_code == 403 and "přístroje nastavuje" in response.content.decode()
    assert "← Další nastavení" in _client(lab["admin"]).get(
        reverse("device_list")).content.decode()
    assert reverse("device_list") in metodik.get(reverse("method_settings")).content.decode()


def test_formular_testu_ukaze_odkud_se_importuje(lab):
    """Metodik nemá Import – přístroje k testu najde u testu (a nedokončený dokončí)."""
    client = _client(lab["metodik"])
    client.post(reverse("test_new"), _form_from_export(client))
    protocol = Protocol.objects.get(name="Izokinetika kolene")
    device = DeviceFormat.objects.get()

    def line(pk):
        page = client.get(reverse("test_edit", args=[pk])).content.decode()
        return page.split("data-pristroje")[1].split("</p>")[0]

    text = line(protocol.pk)
    assert "Izokinetický dynamometr" in text and "nedokončený" in text and "dokončit" in text
    assert f"{reverse('device_edit', args=[device.pk])}?test={protocol.pk}" in text
    assert f"{reverse('device_new')}?test={protocol.pk}" in text
    assert "VALD ForceDecks" in line(Protocol.objects.get(code="cmj").pk)    # vestavěný přístroj
    assert "zatím žádný" in line(Protocol.objects.get(code="bodycomp").pk)
    # nový přístroj k testu: test je vybraný a po uložení se jde zpátky k testu
    url = f"{reverse('device_new')}?test={protocol.pk}"
    assert client.get(url).context["back"] == reverse("test_edit", args=[protocol.pk])
    response = client.post(url, {"file": SimpleUploadedFile("dexa.csv", DEXA.read_bytes())})
    assert response.url == f"{reverse('device_columns')}?test={protocol.pk}"
    page = client.get(response.url)
    assert page.context["protocol"] == protocol
    response = client.post(response.url, {**odpovedi(page), "name": "DEXA"})
    assert response.url == reverse("test_edit", args=[protocol.pk])


def test_prevod_podle_konecne_jednotky_metriky(lab):
    """Metodik u nové metriky přepíše g na kg – import pak hodnoty převede (× 0,001)."""
    client = _client(lab["metodik"])
    form = _form_from_export(client, demo="dexa", name="Složení těla DEXA",
                             units={"Total Fat": "kg"})
    client.post(reverse("test_new"), form)
    columns = {c.column: c for c in DeviceFormat.objects.get().profile().columns.all()}
    assert columns["Total Fat (g)"].metric.unit == "kg"
    assert columns["Total Fat (g)"].factor == 0.001                 # přepsaná jednotka
    assert columns["Total Lean (g)"].factor == 0.001                # metrika z katalogu v kg
    assert columns["Weight (kg)"].factor == 1.0
    assert columns["Total BMD (g/cm2)"].factor == 1.0
    left_leg = columns["Left Leg Lean (g)"]
    assert (left_leg.side, left_leg.segment, left_leg.factor) == ("L", "noha", 0.001)
    assert setup.unit_factor("Síla (N)", MetricDef(unit="kg"), 9.81) == 9.81   # neznámý převod


def test_pristroj_jen_k_testu_druhu_za_ktery_metodik_odpovida(lab):
    """Uložení přístroje mění test (nové metriky) – cizí druh testu ne."""
    client = _client(lab["metodik"])
    client.post(reverse("test_new"), _form_from_export(client))        # druh dynamometry
    device = DeviceFormat.objects.get()
    spiro = User.objects.create(username="spiro", organization=lab["org"],
                                role=Role.METHODOLOGIST)
    access.grant(spiro, configured=True, all_families=False, families=["spiro"])
    other = _client(spiro)

    other.post(reverse("device_new"), {"file": SimpleUploadedFile("a.csv", DEXA.read_bytes())})
    page = other.get(reverse("device_columns"))
    assert "Izokinetika kolene" not in page.content.decode()           # v nabídce testů není
    response = other.post(reverse("device_columns"), {
        **odpovedi(page), "name": "Cizí", "protocol": device.protocol_id})
    assert response.status_code == 422 and DeviceFormat.objects.count() == 1
    response = other.get(reverse("device_edit", args=[device.pk]))
    assert response.url == reverse("device_list")
    messages = [str(m) for m in response.wsgi_request._messages]
    assert any("neodpovídáte" in m for m in messages)
    assert other.post(reverse("device_delete", args=[device.pk])).url == reverse("device_list")
    assert DeviceFormat.objects.filter(pk=device.pk).exists()
    assert reverse("device_edit", args=[device.pk]) not in other.get(
        reverse("device_list")).content.decode()
    page = _client(lab["admin"]).get(reverse("import_more")).content.decode()
    assert reverse("device_edit", args=[device.pk]) in page             # správce smí vše
