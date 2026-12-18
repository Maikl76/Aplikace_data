"""
Tréninkové zóny ve zprávě: blok s prahy, zónami a laktátovou křivkou (tisk, PDF i portál),
fakta pro model, snímek při vydání a povinná část, kterou jde skrýt jen s důvodem.
"""

import json
from datetime import date

from apps.analytics import zone_data
from apps.analytics import zones as z
from apps.catalog.models import MetricDef, Protocol
from apps.measurements.models import Measurement, ProtocolRun, Trial
from apps.reports import blocks, narrative, prompts, services, web
from apps.reports.models import Audience
from apps.subjects.models import Consent
from tests.test_zpravy_nove_bloky import DAY2, _two_days, lab  # noqa: F401  (fixtura)

STAGES = [(100, 120, 1.2), (150, 135, 1.4), (200, 150, 1.9), (250, 165, 2.8), (300, 180, 4.6),
          (350, 192, 7.5)]
VT = {"vt1_power": 180, "vt1_hr": 142, "vt2_power": 250, "vt2_hr": 165, "max_power": 340,
      "hr_max": 195}


def _spiro(session, *, stages=True, vt=True, **changes):
    protocol = Protocol.objects.get(code="spiro_ramp")
    setup = z.default_setup()
    setup.update(changes)
    zone_data.enable(protocol, setup)
    run = ProtocolRun.objects.create(session=session, protocol=protocol)
    trial = Trial.objects.create(protocol_run=run, number=1)
    for code, value in (VT.items() if vt else ()):
        Measurement.objects.create(trial=trial, metric=MetricDef.objects.get(code=code),
                                   side="B", value=value)
    if stages:
        zone_data.save_stages(run, [{"load": a, "heart_rate": b, "lactate": c, "smo2": None}
                                    for a, b, c in STAGES])
    return run


def _report(data, audience=Audience.COACH, **kwargs):
    session = _two_days(data)
    _spiro(session, **kwargs)
    return services.build_draft(session, user=data["user"], audience=audience)


def test_blok_ve_zprave_tabulky_a_graf(lab):  # noqa: F811
    report = _report(lab)
    context = services.report_context(report)
    keys = [b["blok"] for b in context["blocks"]]
    assert keys.index("vysledky") < keys.index("zony")
    html = services.render_html(report)
    part = html.split("Tréninkové zóny</h2>")[1].split("<h2>")[0]
    assert "Nízká intenzita" in part and "do 180" in part and "180–250" in part
    assert "250–340" in part and "165–195" in part                  # nejvyšší zóna do maxima
    assert "Zóny podle ventilačních prahů (VT1, VT2)." in part
    assert "Seiler a Kjerland 2006" in part
    assert "Práh 2 – laktátový (LT2)" in part and "283 W" in part
    assert "LT1 = laktát 2,0 mmol/l (Kindermann 1979; Heck 1985)" in part
    assert "<svg" in part and "Laktátová křivka" in part
    # výsledky testu mají prahy jako běžné ukazatele (vývoj, normy, MDC)
    results = next(b for b in context["results"] if b["protocol"].code == "spiro_ramp")
    assert {r["metric"].code for r in results["rows"]} >= {"vt2_power", "lt2_power"}
    live = web.render(report, context)
    assert "data-karty-zon" in live and "tepy/min" in live


def test_rychlost_a_tempo_ve_zprave(lab):  # noqa: F811
    session = _two_days(lab)
    protocol = Protocol.objects.get(code="spiro_ramp")
    zone_data.enable(protocol, z.default_setup(z.SPEED))
    run = ProtocolRun.objects.create(session=session, protocol=protocol)
    trial = Trial.objects.create(protocol_run=run, number=1)
    for code, value in (("vt1_speed", 10.0), ("vt1_hr", 150), ("vt2_speed", 13.0),
                        ("vt2_hr", 172)):
        Measurement.objects.create(trial=trial, metric=MetricDef.objects.get(code=code),
                                   side="B", value=value)
    report = services.build_draft(session, user=lab["user"], audience=Audience.ATHLETE)
    html = services.render_html(report)
    assert "Tempo (min/km)" in html and "4:37–6:00" in html and "rychleji než 4:37" in html


def test_fakta_pro_model_a_pokyn(lab):  # noqa: F811
    report = _report(lab)
    facts = narrative.report_facts(report)[1]
    zones = facts["treninkove_zony"][0]
    assert zones["zony"][1] == {"zona": "2. Střední intenzita", "tep": "142–165",
                                "výkon_W": "180–250", "k_cemu": "Mezi prahy: tempový trénink."}
    assert {"prah": "Práh 2 – laktátový (LT2)", "výkon": "283 W", "tep": "175",
            "laktat_mmol_l": "4,0"} in zones["prahy"]
    assert zones["metody_laktatovych_prahu"] == {"lt1": "laktát 2,0 mmol/l",
                                                 "lt2": "laktát 4,0 mmol/l"}
    assert prompts.ZONES_RULE in prompts.system_prompt(report.session, report.audience)


def test_den_bez_zon_nema_blok_ani_fakta(lab):  # noqa: F811
    session = _two_days(lab)
    report = services.build_draft(session, user=lab["user"], audience=Audience.COACH)
    assert "Tréninkové zóny" not in services.render_html(report)
    assert "treninkove_zony" not in narrative.report_facts(report)[1]
    assert prompts.ZONES_RULE not in prompts.system_prompt(session, report.audience)
    # povinný blok bez obsahu jde vypnout i bez důvodu
    composition = [{**e, "zap": e["blok"] != "zony"} for e in blocks.composition_of(report)]
    assert blocks.missing_reasons(composition, services.report_context(report)) == []


def test_skryti_jen_s_duvodem_a_otisk_souhrnu(lab):  # noqa: F811
    report = _report(lab)
    context = services.report_context(report)
    before = blocks.facts_signature(blocks.composition_of(report), blocks.report_kind(report))
    hidden = [{**e, "zap": e["blok"] != "zony"} for e in blocks.composition_of(report)]
    assert [e["blok"] for e in blocks.missing_reasons(hidden, context)] == ["zony"]
    report.composition = [{**e, "duvod": "zóny dodá trenér" if e["blok"] == "zony"
                           else e["duvod"]} for e in hidden]
    report.save()
    assert "Tréninkové zóny" not in services.render_html(report)
    assert "treninkove_zony" not in narrative.report_facts(report)[1]
    assert before != blocks.facts_signature(blocks.composition_of(report),
                                            blocks.report_kind(report))
    # starší skladba (bez bloku zón) má stejný otisk jako se zapnutým blokem – koncepty
    # z doby před zónami se nehlásí jako „souhrn ze starší skladby“
    old = [e for e in blocks.composition_of(report) if e["blok"] != "zony"]
    assert blocks.facts_signature(old) == before


def test_vydana_zprava_zony_zmrazi(lab):  # noqa: F811
    report = _report(lab, audience=Audience.ATHLETE)
    Consent.objects.create(subject=lab["subject"], scope=Consent.Scope.REPORT_HANDOVER,
                           granted_on=date(2026, 1, 1))
    services.release(report, user=lab["user"])
    frozen = report.snapshot["zony"]
    assert frozen[0]["zony"][0]["zatizeni"] == "do 180"
    attached = json.loads(report.data_json.read().decode())["treninkove_zony"]
    assert attached[0]["zony"][0]["zona"] == "1. Nízká intenzita"
    # změna nastavení zón ani dat vydanou zprávu nezmění
    protocol = Protocol.objects.get(code="spiro_ramp")
    setup = dict(protocol.zones)
    setup["zony"] = [{"nazev": "Jen jedna hranice", "do": {"kotva": "prah2", "procent": 100},
                      "text": ""}, {"nazev": "Nad", "do": None, "text": ""}]
    protocol.zones = setup
    protocol.save()
    report.refresh_from_db()
    assert services.report_context(report)["zony"] == frozen
    assert "Nízká intenzita" in report.rendered_html and "Nízká intenzita" in report.rendered_web


def test_koncept_prepocita_prahy_podle_dnesni_metody(lab):  # noqa: F811
    report = _report(lab)
    protocol = Protocol.objects.get(code="spiro_ramp")
    Protocol.objects.filter(pk=protocol.pk).update(
        zones=dict(protocol.zones, lt2={"metoda": z.MOD_DMAX, "hodnota": None}))
    context = services.report_context(report)
    lt2 = next(p for p in context["zony"][0]["prahy"] if p["nazev"].endswith("(LT2)"))
    stored = Measurement.objects.get(trial__protocol_run__session=report.session,
                                     metric__code="lt2_power")
    assert lt2["zatizeni"] == f"{stored.value:.0f} W"
    assert stored.note == "vypočteno ze stupňů: modifikovaná Dmax"
    assert "LT2 = modifikovaná Dmax (Bishop 1998)" in services.render_html(report)


def test_jen_ventilacni_prahy_bez_grafu(lab):  # noqa: F811
    report = _report(lab, stages=False)
    item = services.report_context(report)["zony"][0]
    assert item["graf"] == "" and item["laktat"] is False and item["zony"]
    html = services.render_html(report)
    assert "Laktátové prahy:" not in html.split("Tréninkové zóny</h2>")[1].split("<h2>")[0]


def test_bez_prahu_vysvetli_proc_zony_chybi(lab):  # noqa: F811
    session = _two_days(lab)
    run = _spiro(session, vt=False, stages=False)
    zone_data.save_stages(run, [{"load": a, "heart_rate": b, "lactate": c, "smo2": None}
                                for a, b, c in STAGES[:3]])
    report = services.build_draft(session, user=lab["user"], audience=Audience.COACH)
    item = services.report_context(report)["zony"][0]
    assert item["zony"] == [] and item["chybi"] == "chybí práh 1"
    assert item["poznamky"] == [
        "Práh 1 (LT1) (laktát 2,0 mmol/l): laktát nedosáhl 2,0 mmol/l.",
        "Práh 2 (LT2) (laktát 4,0 mmol/l): laktát nedosáhl 4,0 mmol/l."]
    assert "Zóny zatím nejde spočítat: chybí práh 1." in services.render_html(report)
    assert DAY2 == session.date


def test_zkratky_v_souhrnu_zustanou_velkymi_pismeny():
    from apps.reports.narrative import _lower_first

    assert _lower_first("VO2max") == "VO2max" and _lower_first("Výkon na LT2") == "výkon na LT2"
    assert _lower_first("RSI modified") == "RSI modified"
