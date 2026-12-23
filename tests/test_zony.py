"""
Tréninkové zóny u stupňovaného testu: nastavení u testu, stupně při zadávání, laktátové
prahy jako běžné ukazatele, přepočet po změně metody (apps/analytics/zone_data.py).
"""

import pytest

from apps.analytics import zone_data
from apps.analytics import zones as z
from apps.catalog.models import MetricDef, Protocol, ProtocolMetric, TestFamily
from apps.core.models import AuditLog, Organization, Role, User
from apps.measurements.forms import build_grid, field_name
from apps.measurements.models import Measurement, ProtocolRun, Stage, TestSession, Trial
from apps.subjects.models import Subject

STAGES = [(100, 120, 1.2), (150, 135, 1.4), (200, 150, 1.9), (250, 165, 2.8), (300, 180, 4.6),
          (350, 192, 7.5)]


@pytest.fixture
def org(db):
    return Organization.objects.create(name="FTVS", short_name="ftvs")


@pytest.fixture
def spiro(db):
    protocol = Protocol.objects.create(code="spiro_kolo", name="Spiroergometrie – kolo",
                                       family=TestFamily.SPIROERGOMETRY, default_trials=1)
    vo2 = MetricDef.objects.create(code="vo2max", name="VO2max", unit="ml/kg/min",
                                   family=TestFamily.SPIROERGOMETRY)
    ProtocolMetric.objects.create(protocol=protocol, metric=vo2, sides=["B"], is_primary=True)
    return protocol


@pytest.fixture
def admin(org):
    return User.objects.create_user("spravce", password="x", organization=org, role=Role.ADMIN)


@pytest.fixture
def run(org, spiro):
    subject = Subject.objects.create(organization=org, code="FTVS-0001")
    session = TestSession.objects.create(organization=org, subject=subject, date="2026-03-01")
    return ProtocolRun.objects.create(session=session, protocol=spiro)


def enable(protocol, **changes):
    setup = z.default_setup()
    setup.update(changes)
    zone_data.enable(protocol, setup)
    protocol.refresh_from_db()
    return setup


def post_setup(client, protocol, **extra):
    data = {"zatizeni": "vykon", "prahy": "ventilacni", "lt1_metoda": "pevna",
            "lt1_hodnota": "2", "lt2_metoda": "pevna", "lt2_hodnota": "4",
            "zona_nazev": ["Nízká", "Střední", "Vysoká"],
            "zona_procent": ["100", "100", ""], "zona_kotva": ["prah1", "prah2", ""],
            "zona_text": ["", "", ""], "zdroj": "Seiler a Kjerland 2006"}
    data.update(extra)
    return client.post(f"/sporty/testy/{protocol.pk}/zony/", data)


def grid_value(run, code, value):
    pm = run.protocol.protocol_metrics.get(metric__code=code)
    return {field_name(pm, {"side": "B", "mode": "", "speed": None, "segment": ""}, 1): value}


def stage_post(rows):
    return {"stupne_stav": "1",
            "stupen_zatizeni": [str(r[0]) for r in rows],
            "stupen_tep": [str(r[1]) for r in rows],
            "stupen_laktat": [str(r[2]).replace(".", ",") for r in rows],
            "stupen_smo2": ["" for _ in rows]}


# --- nastavení u testu --------------------------------------------------------------------

def test_zapnuti_doplni_ukazatele_prahu(client, admin, spiro):
    client.force_login(admin)
    response = post_setup(client, spiro)
    assert response.status_code == 302
    spiro.refresh_from_db()
    assert spiro.zones["zatizeni"] == z.POWER and spiro.zones["zdroj"] == "Seiler a Kjerland 2006"
    codes = set(spiro.protocol_metrics.values_list("metric__code", flat=True))
    assert {"vt1_power", "vt1_hr", "vt2_power", "vt2_hr", "max_power", "hr_max",
            "lt1_power", "lt2_power", "lt1_hr", "lt2_hr", "lt1_lactate", "lt2_lactate"} <= codes
    assert not codes & {"vt1_speed", "lt2_speed"}
    assert spiro.protocol_metrics.get(metric__code="vt2_power").is_primary
    assert spiro.protocol_metrics.get(metric__code="max_power").is_optional
    assert MetricDef.objects.get(code="lt2_power").organization is None   # sdílený ukazatel
    assert AuditLog.objects.filter(detail__has_key="treninkove_zony").exists()
    page = client.get(f"/sporty/testy/{spiro.pk}/zony/").content.decode()
    assert "počítá zóny" in page and "Vypnout zóny" in page


def test_chybne_nastaveni_se_neulozi_a_formular_zustane(client, admin, spiro):
    client.force_login(admin)
    response = post_setup(client, spiro, zona_procent=["100", "900", ""])
    assert response.status_code == 200
    page = response.content.decode()
    assert "Nastavení se neuložilo" in page and "30–150 %" in page
    spiro.refresh_from_db()
    assert spiro.zones is None


def test_rychlost_meni_ukazatele_a_vypnuti_data_necha(client, admin, spiro, run):
    client.force_login(admin)
    post_setup(client, spiro)
    post_setup(client, spiro, zatizeni="rychlost")
    codes = set(spiro.protocol_metrics.values_list("metric__code", flat=True))
    assert {"vt1_speed", "vt2_speed", "max_speed", "lt2_speed"} <= codes
    assert "vt1_power" not in codes            # bez hodnot – odebrán
    response = client.post(f"/sporty/testy/{spiro.pk}/zony/", {"vypnout": "1"})
    assert response.status_code == 302
    spiro.refresh_from_db()
    assert spiro.zones is None and "vt1_speed" in set(
        spiro.protocol_metrics.values_list("metric__code", flat=True))


def test_nastaveni_jen_s_opravnenim(client, org, spiro):
    lab = User.objects.create_user("laborant", password="x", organization=org, role=Role.LAB)
    client.force_login(lab)
    response = post_setup(client, spiro)
    assert response.status_code in (302, 403)        # laborant do Metodiky nesmí vůbec
    spiro.refresh_from_db()
    assert spiro.zones is None


def test_metodik_jen_u_testu_svych_produktu(client, org, spiro):
    from apps.catalog.models import TestKind
    from apps.core import access

    TestKind.objects.get_or_create(code="spiro", defaults={"name": "Zátěžový test"})[0] \
        .protocols.add(spiro)
    TestKind.objects.get_or_create(code="sila", defaults={"name": "Síla"})
    TestKind.objects.exclude(code="spiro").get(code="sila").protocols.remove(spiro)
    cizi = User.objects.create(username="metodik_sily", organization=org,
                               role=Role.METHODOLOGIST)
    access.grant(cizi, configured=True, all_families=False, families=["sila"])
    client.force_login(cizi)
    response = post_setup(client, spiro)
    assert response.status_code == 302
    spiro.refresh_from_db()
    assert spiro.zones is None                        # test není v jeho produktu
    svuj = User.objects.create(username="metodik_spiro", organization=org,
                               role=Role.METHODOLOGIST)
    access.grant(svuj, configured=True, all_families=False, families=["spiro"])
    client.force_login(svuj)
    post_setup(client, spiro)
    spiro.refresh_from_db()
    assert spiro.zones is not None


def test_uprava_testu_nabidne_zony(client, admin, spiro):
    client.force_login(admin)
    page = client.get(f"/sporty/testy/{spiro.pk}/").content.decode()
    assert "Nastavit zóny" in page and f"/sporty/testy/{spiro.pk}/zony/" in page


# --- stupně při zadávání -------------------------------------------------------------------

def test_stupne_se_ulozi_s_mrizkou_a_prahy_jsou_ukazatele(client, admin, spiro, run):
    enable(spiro)
    client.force_login(admin)
    page = client.get(f"/mereni/provedeni/{run.pk}/").content.decode()
    assert "Stupně testu" in page and 'name="stupen_laktat"' in page
    # vypočtené prahy se v mřížce nezadávají
    assert not any(r["metric"].code.startswith("lt") for r in build_grid(run))

    data = {**stage_post(STAGES), **grid_value(run, "vt1_power", "180"),
            **grid_value(run, "vt1_hr", "142"), **grid_value(run, "vt2_power", "250"),
            **grid_value(run, "vt2_hr", "165")}
    client.post(f"/mereni/provedeni/{run.pk}/", data)
    assert list(run.stages.values_list("load", "heart_rate", "lactate")) == [
        (float(a), float(b), c) for a, b, c in STAGES]
    values = {m.metric.code: m.value for m in Measurement.objects.filter(trial__protocol_run=run)}
    assert values["vt1_power"] == 180 and values["vt2_hr"] == 165
    assert values["lt1_power"] == round(200 + 0.1 * 50 / 0.9)          # 2,0 mmol/l
    assert values["lt2_power"] == round(250 + 1.2 * 50 / 1.8)          # 4,0 mmol/l
    assert values["lt2_lactate"] == 4.0
    note = Measurement.objects.get(trial__protocol_run=run, metric__code="lt2_power").note
    assert note == "vypočteno ze stupňů: laktát 4,0 mmol/l"
    audit = AuditLog.objects.filter(detail__has_key="stupne").last()
    assert audit is not None and audit.detail["stupne"]["nove"][0] == "100 W · tep 120 · laktát 1,2"

    data = zone_data.run_zones(run)
    assert [t["nazev"] for t in data["thresholds"]] == [
        "Práh 1 – ventilační (VT1)", "Práh 2 – ventilační (VT2)",
        "Práh 1 – laktátový (LT1)", "Práh 2 – laktátový (LT2)"]
    assert [r["zatizeni"] for r in data["zones"]] == ["do 180", "180–250", "nad 250"]
    assert data["zones_from"] == z.VENTILATORY
    page = client.get(f"/mereni/provedeni/{run.pk}/").content.decode()
    assert "Zóny podle ventilačních prahů" in page and "180–250" in page
    assert "data-smo2-nahled" not in page             # bez SmO2 o něm náhled mlčí
    # SmO2 na stupních: náhled ukáže sloupec u prahů (odečtené ze stupňů)
    post = stage_post(STAGES)
    post["stupen_smo2"] = ["71", "68", "63", "57", "49", "40"]
    client.post(f"/mereni/provedeni/{run.pk}/", post)
    page = client.get(f"/mereni/provedeni/{run.pk}/").content.decode()
    assert "<th>SmO2 (%)</th>" in page and "data-smo2-nahled" in page
    row = page.split("Práh 1 – ventilační (VT1)")[1].split("</tr>")[0]
    assert ">65<" in row                               # 180 W mezi 150 W (68 %) a 200 W (63 %)


def test_chybne_stupne_se_neulozi_ale_mrizka_ano(client, admin, spiro, run):
    enable(spiro)
    client.force_login(admin)
    data = {**stage_post([(100, 120, 1.2), (90, 130, 1.5)]),
            **grid_value(run, "vt1_power", "180")}
    response = client.post(f"/mereni/provedeni/{run.pk}/", data, HTTP_HX_REQUEST="true")
    page = response.content.decode()
    assert "Stupně se neuložily" in page and "Zatížení musí od prvního stupně stoupat" in page
    assert 'value="90"' in page                     # zapsané hodnoty zůstanou ve formuláři
    assert not run.stages.exists()
    assert Measurement.objects.filter(trial__protocol_run=run, metric__code="vt1_power").exists()
    bad = {**stage_post([(100, 120, 1.2)]), "stupen_laktat": ["x"]}
    page = client.post(f"/mereni/provedeni/{run.pk}/", bad, HTTP_HX_REQUEST="true")
    assert "„x“ není číslo" in page.content.decode()


def test_zony_z_laktatu_a_navrat_k_ventilacnim(spiro, run):
    enable(spiro, prahy=z.LACTATE)
    zone_data.save_stages(run, [{"load": a, "heart_rate": b, "lactate": c, "smo2": None}
                                for a, b, c in STAGES])
    data = zone_data.run_zones(run)
    assert data["zones_from"] == z.LACTATE
    assert data["zones"][0]["zatizeni"] == f"do {round(200 + 0.1 * 50 / 0.9)}"
    # bez laktátu (modul se neměřil) zóny z ventilačních prahů – a zpráva to řekne
    run.stages.all().delete()
    zone_data.recompute(run)
    trial = Trial.objects.get_or_create(protocol_run=run, number=1)[0]
    for code, value in (("vt1_power", 180), ("vt1_hr", 142), ("vt2_power", 250),
                        ("vt2_hr", 165)):
        Measurement.objects.create(trial=trial, metric=MetricDef.objects.get(code=code),
                                   side="B", value=value)
    data = zone_data.run_zones(run)
    assert data["zones_from"] == z.VENTILATORY
    assert data["zones_note"] == ("Zóny jsou podle ventilačních prahů (VT1, VT2), protože "
                                  "laktátové prahy u tohoto testu chybí.")
    assert not Measurement.objects.filter(trial__protocol_run=run,
                                          metric__code__startswith="lt").exists()


def test_zmena_metody_prepocita_drivejsi_mereni(client, admin, spiro, run):
    enable(spiro)
    zone_data.save_stages(run, [{"load": a, "heart_rate": b, "lactate": c, "smo2": None}
                                for a, b, c in STAGES])
    before = Measurement.objects.get(trial__protocol_run=run, metric__code="lt2_power").value
    client.force_login(admin)
    post_setup(client, spiro, lt2_metoda="mdmax", lt2_hodnota="")
    after = Measurement.objects.get(trial__protocol_run=run, metric__code="lt2_power")
    assert after.value != before and after.note == "vypočteno ze stupňů: modifikovaná Dmax"


def test_metodu_zmenenou_zvenku_prepocita_otevreni_testu_i_start(client, admin, spiro, run):
    enable(spiro)
    zone_data.save_stages(run, [{"load": a, "heart_rate": b, "lactate": c, "smo2": None}
                                for a, b, c in STAGES])
    setup = dict(spiro.zones, lt2={"metoda": z.DMAX, "hodnota": None})
    Protocol.objects.filter(pk=spiro.pk).update(zones=setup)   # jako z vnějšího vchodu
    client.force_login(admin)
    client.get(f"/mereni/provedeni/{run.pk}/")
    assert Measurement.objects.get(trial__protocol_run=run, metric__code="lt2_power").note \
        == "vypočteno ze stupňů: Dmax"
    Protocol.objects.filter(pk=spiro.pk).update(zones=dict(setup, lt2={"metoda": z.FIXED,
                                                                      "hodnota": 4.0}))
    from django.core.management import call_command

    call_command("prepocitat_odvozene")
    assert Measurement.objects.get(trial__protocol_run=run, metric__code="lt2_power").value \
        == round(250 + 1.2 * 50 / 1.8)


def test_vyplnenost_nepocita_vypoctene_prahy(spiro, run):
    from apps.measurements import completeness

    enable(spiro)
    [annotated] = completeness.annotate([run])
    assert all("LT" not in name for name in annotated.chybi)


def test_stupne_jsou_jen_v_laboratori():
    from apps.core import entrance

    assert "measurements_stage" in entrance.LAB_ONLY_TABLES
    assert Stage._meta.db_table == "measurements_stage"


def test_prenos_katalogu_nese_nastaveni_zon(org, spiro):
    import json

    from apps.catalog import transfer

    enable(spiro, zatizeni=z.SPEED)
    data = json.loads(json.dumps(transfer.export_catalog(), default=str))
    item = next(p for p in data["protokoly"] if p["code"] == "spiro_kolo")
    assert item["zones"]["zatizeni"] == z.SPEED
    # cizí soubor s neplatnou částí: platná část se převezme, neplatná je výchozí
    item["zones"]["lt2"] = {"metoda": "nesmysl", "hodnota": 4}
    Protocol.objects.filter(pk=spiro.pk).update(zones=None)
    transfer.import_catalog(data, default_org=org)
    spiro.refresh_from_db()
    assert spiro.zones["zatizeni"] == z.SPEED and spiro.zones["lt2"]["metoda"] == z.FIXED
