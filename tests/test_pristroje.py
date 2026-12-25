"""Přístroje: návrhy, co je ve sloupcích, uložení nastavení a import souboru z přístroje."""

from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from django.conf import settings as dj_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client

from apps.catalog.models import DeviceFormat, ImportProfile, MetricDef, Protocol
from apps.catalog.transfer import export_catalog, import_catalog
from apps.core.models import Organization, Role, User
from apps.ingest import device_setup as setup
from apps.ingest import services
from apps.ingest.models import ImportBatch
from apps.measurements.models import Measurement
from apps.subjects.models import SubjectExternalId

EXPORT = Path(dj_settings.BASE_DIR) / setup.DEMO_EXPORT
JINY = "Jméno;Datum;Hmotnost [kg]\nAdam Testovací;1.9.2026;78\n".encode()


@pytest.fixture
def lab(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    admin = User.objects.create(username="spravce", organization=org, role=Role.ADMIN)
    client = Client()
    client.force_login(admin)
    return org, admin, client


def _upload(name="dexa.csv", data=None):
    return SimpleUploadedFile(name, data if data is not None else EXPORT.read_bytes())


def odpovedi(page, zmeny=None) -> dict:
    """Formulář se třemi otázkami tak, jak ho odešle prohlížeč s návrhy; ``zmeny`` podle sloupce."""
    ctx = page.context
    data = {"name": ctx["name"], "protocol": ctx["protocol"].pk if ctx["protocol"] else ""}
    for c in ctx["columns"]:
        data.update({f"c{c['i']}": c["what"], f"c{c['i']}_side": c["side"],
                     f"c{c['i']}_segment": c["segment"], f"c{c['i']}_factor": c["factor"]})
        for key, value in ((zmeny or {}).get(c["name"]) or {}).items():
            data[f"c{c['i']}{key}"] = value
    return data


def _wizard(client, zmeny=None):
    """Nový přístroj podle ukázkového souboru: nahrát, zkontrolovat návrhy, uložit."""
    response = client.post("/import/pristroje/novy/", {"file": _upload()})
    assert response.url == "/import/pristroje/novy/sloupce/"
    data = odpovedi(client.get(response.url), zmeny)
    data["name"] = "DEXA"
    response = client.post(response.url, data)
    return DeviceFormat.objects.filter(code="dexa").first(), response


def test_navrhy_poznaji_jmeno_datum_metriky_a_prevody(db):
    call_command("seed_catalog", verbosity=0)
    sample = setup.read_sample(EXPORT.open("rb"))
    assert sample.header_row == 3 and len(sample.rows) == setup.SAMPLE_ROWS
    identity = setup.suggest_identity(sample)
    assert identity == {"first_name_column": "First Name", "last_name_column": "Last Name",
                        "id_column": "Patient ID", "birth_column": "Birth Date",
                        "sex_column": "Sex", "date_column": "Scan Date"}
    protocol = Protocol.objects.get(code="bodycomp")
    metrics = [m for group in setup.metric_choices(protocol, None) for m in group]
    got = setup.suggest_columns(sample.header, protocol, metrics, set(identity.values()))
    assert got["Total Fat (%)"].metric.code == "body_fat_pct"
    assert (got["Total Lean (g)"].metric.code, got["Total Lean (g)"].factor) == ("lean_mass", 0.001)
    arm = got["Left Arm Lean (g)"]
    assert (arm.metric.code, arm.side, arm.segment) == ("segment_lean_mass", "L", "paze")
    assert got["Trunk Lean (g)"].segment == "trup" and got["Trunk Lean (g)"].side == ""
    # Tuk v gramech není beztuková hmota a BMD v katalogu není – raději nic než omyl.
    assert got["Total Fat (g)"].metric is None
    assert got["Total BMD (g/cm2)"].metric is None


def test_jmeno_v_jednom_sloupci_cesky():
    sample = setup.Sample(header_row=1, header=["Jméno", "Datum", "Čas", "Hmotnost (kg)"])
    assert setup.suggest_identity(sample) == {"name_column": "Jméno", "date_column": "Datum",
                                              "time_column": "Čas"}


def test_pruvodce_ulozi_pristroj_i_nove_metriky(lab):
    org, _, client = lab
    device, response = _wizard(client, {
        "Total Fat (g)": {"": "nova", "_new_name": "Tuková hmota", "_new_unit": "kg",
                          "_new_dir": "neutral", "_factor": "0,001"},
        "Total BMD (g/cm2)": {"": "nova", "_new_name": "Kostní denzita",
                              "_new_unit": "g/cm2", "_new_dir": "higher"},
    })
    assert response.url == "/import/pristroje/"
    assert device.protocol.code == "bodycomp"           # test aplikace poznala podle ukazatelů
    assert device.is_active and device.date_column == "Scan Date"
    profile = ImportProfile.objects.get(device="vlastni:dexa")
    assert profile.columns.count() == 11
    fat = MetricDef.objects.get(name="Tuková hmota")
    assert fat.organization == org and fat.unit == "kg"
    assert profile.columns.get(column="Total Fat (g)").factor == 0.001
    bodycomp = Protocol.objects.get(code="bodycomp")
    assert bodycomp.protocol_metrics.filter(metric=fat).exists()
    assert "Kostní denzita" in str(list(bodycomp.protocol_metrics.values_list("metric__name")))


@pytest.mark.parametrize("zmeny, veta", [
    ({"First Name": {"": ""}, "Last Name": {"": ""}, "Patient ID": {"": ""}},
     "Vyberte, ve kterém sloupci je jméno"),
    ({"Last Name": {"": ""}}, "Vyberte křestní jméno i příjmení"),
    ({"Total Fat (g)": {"": "nova", "_new_name": " "}}, "Napište název nového ukazatele"),
    ({"First Name": {"": "last_name_column"}}, "už je ve sloupci"),
])
def test_nejasne_odpovedi_se_neulozi_a_rekne_se_proc(lab, zmeny, veta):
    _, _, client = lab
    device, response = _wizard(client, zmeny)
    assert response.status_code == 422 and device is None
    assert veta in " ".join(response.context["errors"].values())


def test_dva_sloupce_nemuzou_plnit_stejny_ukazatel(lab):
    """Výška z impulzu a výška z doby letu jsou dvě metody – druhá by první tiše přepsala."""
    _, _, client = lab
    fat = str(MetricDef.objects.get(code="body_fat_pct").pk)
    device, response = _wizard(client, {"Total Fat (g)": {"": fat}})
    assert response.status_code == 422 and device is None
    (chyba,) = response.context["errors"].values()
    assert "Stejný ukazatel už je ve sloupci Total Fat (%)" in chyba
    # po stranách a částech těla je to v pořádku
    segment = str(MetricDef.objects.get(code="segment_lean_mass").pk)
    device, response = _wizard(client, {"Total Fat (g)": {"": segment, "_segment": "hlava"}})
    assert device.is_active


def test_pristroj_bez_data_se_na_den_zepta(lab):
    """Export bez data měření: aplikace se na den zeptá a dva soubory téhož klienta se nepletou."""
    org, admin, client = lab
    device, response = _wizard(client, {"Scan Date": {"": ""}})
    assert response.status_code == 302 and device.date_column == ""

    def uloz(name, zmena, den):
        text = EXPORT.read_text(encoding="utf-8").replace(*zmena)
        client.post("/import/nahrat/", {"file": _upload(name, text.encode())})
        batch = ImportBatch.objects.get(raw_file__original_name=name)
        page = client.get(f"/import/{batch.pk}/")
        kontrola = page.context["review"]
        (otazka,) = kontrola.days
        assert otazka.reason == "V souboru chybí den měření."
        client.post(f"/import/{batch.pk}/ulozit/", {
            **{f"kdo_{p.key}": p.choice for p in kontrola.people}, "den_bez": "jiny",
            "den_bez_jiny": den})
        batch.refresh_from_db()
        assert batch.status == ImportBatch.Status.COMMITTED

    uloz("zari.csv", ("78,4", "78,4"), "2026-09-15")
    uloz("prosinec.csv", ("78,4", "79,9"), "2026-12-15")
    vahy = Measurement.objects.filter(
        metric__code="body_mass", trial__protocol_run__session__subject__external_ids__value=
        "dexa:U001").order_by("trial__protocol_run__session__date")
    assert [m.value for m in vahy] == [78.4, 79.9]             # první měření zůstalo


def test_soubor_z_pristroje_se_pozna_a_importuje(lab):
    org, admin, client = lab
    _wizard(client)
    batch = services.stage_file(uploaded_file=_upload("sken-zari.csv"), user=admin,
                                organization=org)
    assert batch.adapter == "vlastni:dexa" and batch.adapter_label == "DEXA"
    staged = {(s.subject_hint, s.metric_code, s.side, s.segment): s.value
              for s in batch.staged.all()}
    assert staged[("Adam Testovací", "lean_mass", "B", "")] == pytest.approx(63.12)
    assert staged[("Bára Ukázková", "segment_lean_mass", "R", "noha")] == pytest.approx(7.91)
    assert batch.summary["sportovcu"] == 6 and batch.summary["datum_od"] == "2026-09-15"

    result = services.commit_batch(batch, user=admin)
    assert result["sportovci"] == 6
    assert Measurement.objects.filter(metric__code="body_fat_pct").count() == 6
    assert SubjectExternalId.objects.filter(system="pristroj", value="dexa:U001").exists()

    # Další export (jiný den, Adam s překlepem ve jméně) se spáruje podle ID z přístroje.
    text = EXPORT.read_text(encoding="utf-8").replace("15.09.2026", "15.12.2026")
    text = text.replace("Testovací;Adam", "Testovaci;Adamm")
    batch = services.stage_file(uploaded_file=_upload("sken-prosinec.csv", text.encode()),
                                user=admin, organization=org)
    assert batch.summary["novych_sportovcu"] == 0


def test_soubor_bez_sloupcu_pristroje_ceka_na_vysvetleni(lab):
    org, admin, client = lab
    _wizard(client)
    batch = services.stage_file(uploaded_file=_upload("jiny.csv", b"a;b\n1;2\n"), user=admin,
                                organization=org)
    assert batch.status == ImportBatch.Status.UNKNOWN and batch.adapter == ""


def test_laborant_pristroj_nenastavuje(lab):
    org, _, _ = lab
    client = Client()
    client.force_login(User.objects.create(username="lab", organization=org, role=Role.LAB))
    response = client.get("/import/pristroje/novy/")          # nastavení testů, ne import
    assert response.status_code == 403 and "přístroje nastavuje" in response.content.decode()
    page = client.get("/import/dalsi/").content.decode()
    assert "Přidat přístroj" not in page and "aplikace vám nabídne ho předat" in page


def test_pristroj_se_prenese_s_katalogem(lab):
    _, _, client = lab
    _wizard(client)
    data = export_catalog()
    assert [d["code"] for d in data["pristroje"]] == ["dexa"]
    ImportProfile.objects.filter(device="vlastni:dexa").delete()
    DeviceFormat.objects.all().delete()
    import_catalog(data)
    device = DeviceFormat.objects.get(code="dexa")
    assert device.is_active and device.profile().columns.count() == 9
    arm = device.profile().columns.get(column="Left Arm Lean (g)")
    assert (arm.side, arm.segment) == ("L", "paze")


def test_ukazka_ma_pristroj_a_zkusebni_provoz_nahrava(lab, settings):
    """Zkušební provoz (DEMO_MODE) má ukázkový přístroj a nový přístroj jde založit jako v laboratoři."""
    _, _, client = lab
    settings.DEMO_MODE = True
    call_command("ukazkovy_pristroj", verbosity=0)
    device = DeviceFormat.objects.get(code="dexa")
    assert device.is_active and device.profile().columns.count() == 9
    assert client.get(f"/import/pristroje/{device.pk}/").status_code == 200
    # tentýž soubor podruhé nezaloží druhý přístroj, otevře ten známý
    response = client.post("/import/pristroje/novy/", {"file": _upload()})
    assert response.url == f"/import/pristroje/{device.pk}/" and DeviceFormat.objects.count() == 1
    client.post("/import/pristroje/novy/", {"file": _upload("jiny.csv", JINY)})
    page = client.get("/import/pristroje/novy/sloupce/")
    data = {**odpovedi(page), "name": "Jiný", "protocol": device.protocol_id}
    assert client.post("/import/pristroje/novy/sloupce/", data).status_code == 302
    assert DeviceFormat.objects.count() == 2
