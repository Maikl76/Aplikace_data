"""
Tréninkové zóny ve zprávě: blok s prahy, zónami a laktátovou křivkou (tisk, PDF i portál),
fakta pro model, snímek při vydání a povinná část, kterou jde skrýt jen u jedné zprávy.
"""

import json
from datetime import date

from django.test import Client

from apps.analytics import zone_data
from apps.analytics import zones as z
from apps.catalog.models import MetricDef, Protocol
from apps.measurements.models import Measurement, ProtocolRun, Trial
from apps.reports import blocks, narrative, prompts, readers, services, web
from apps.reports.models import Audience
from apps.subjects.models import Consent
from tests.test_zpravy_nove_bloky import DAY2, _two_days, lab  # noqa: F401  (fixtura)
from tests.zpravy import Stranka, neklikaci_texty

STAGES = [(100, 120, 1.2), (150, 135, 1.4), (200, 150, 1.9), (250, 165, 2.8), (300, 180, 4.6),
          (350, 192, 7.5)]
VT = {"vt1_power": 180, "vt1_hr": 142, "vt2_power": 250, "vt2_hr": 165, "max_power": 340,
      "hr_max": 195}


SMO2 = [71, 68, 63, 57, 49, 40]          # okysličení svalu na stupních (Moxy)


def _spiro(session, *, stages=True, vt=True, smo2=None, lactate=True, **changes):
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
        oxygen = smo2 or [None] * len(STAGES)
        zone_data.save_stages(run, [
            {"load": a, "heart_rate": b, "lactate": c if lactate else None, "smo2": o}
            for (a, b, c), o in zip(STAGES, oxygen, strict=True)])
    return run


def _report(data, audience=Audience.COACH, **kwargs):
    session = _two_days(data)
    _spiro(session, **kwargs)
    return services.build_draft(session, user=data["user"], audience=audience)


def test_blok_ve_zprave_tabulky_a_graf(lab):  # noqa: F811
    report = _report(lab)
    context = services.report_context(report)
    keys = [b["blok"] for b in context["blocks"]]
    assert keys.index("klicove_tabulka") < keys.index("zony")
    html = services.render_html(report)
    part = html.split("Tréninkové zóny</h2>")[1].split("<h2>")[0]
    assert "Nízká intenzita" in part and "do 180" in part and "180–250" in part
    assert "250–340" in part and "165–195" in part                  # nejvyšší zóna do maxima
    assert "Zóny podle ventilačních prahů (VT1, VT2)." in part
    assert "Seiler a Kjerland 2006" in part
    assert "Práh 2 – laktátový (LT2)" in part and "283 W" in part
    assert "LT1 = laktát 2,0 mmol/l (Kindermann 1979; Heck 1985)" in part
    assert "<svg" in part and "Průběh testu po stupních: laktát, prahy" in part
    assert "Laktát na stupních testu; svislé čárkované čáry jsou prahy" in part
    assert "SmO2" not in part                       # bez SmO2 na stupních o něm zpráva mlčí
    # výsledky testu mají prahy jako běžné ukazatele (vývoj, normy, MDC)
    results = next(b for b in context["results"] if b["protocol"].code == "spiro_ramp")
    assert {r["metric"].code for r in results["rows"]} >= {"vt2_power", "lt2_power"}
    live = web.render(report, context)
    assert "data-karty-zon" in live and "tepy/min" in live
    # klient dostane zóny a graf, tabulku prahů má trenér a lékař
    athlete = services.render_html(readers.variant(report, Audience.ATHLETE))
    part = athlete.split("Tréninkové zóny</h2>")[1].split("<h2>")[0]
    assert "Nízká intenzita" in part and "<svg" in part and "Práh 2 – laktátový (LT2)" not in part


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
    assert prompts.ZONES_RULE in prompts.system_prompt(report.session)


def test_den_bez_zon_nema_blok_ani_fakta(lab):  # noqa: F811
    session = _two_days(lab)
    report = services.build_draft(session, user=lab["user"], audience=Audience.COACH)
    assert "Tréninkové zóny" not in services.render_html(report)
    assert "treninkove_zony" not in narrative.report_facts(report)[1]
    assert prompts.ZONES_RULE not in prompts.system_prompt(session)
    assert not blocks.has_content("zony", services.report_context(report))


def test_skryta_cast_a_otisk_souhrnu(lab):  # noqa: F811
    report = _report(lab)
    before = blocks.facts_signature(blocks.composition_of(report), blocks.report_kind(report))
    hidden = [{**e, "zap": e["blok"] != "zony"} for e in blocks.composition_of(report)]
    assert blocks.has_content("zony", services.report_context(report))
    report.composition = hidden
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
    from apps.core.cestina import maly_zacatek

    assert maly_zacatek("VO2max") == "VO2max" and maly_zacatek("Výkon na LT2") == "výkon na LT2"
    assert maly_zacatek("RSI modified") == "RSI modified"


# --- okysličení svalu (SmO2) -------------------------------------------------------------

def test_smo2_v_tabulce_prahu_v_grafu_a_ve_faktech(lab):  # noqa: F811
    report = _report(lab, smo2=SMO2)
    context = services.report_context(report)
    item = context["zony"][0]
    by_name = {p["nazev"]: p["smo2"] for p in item["prahy"]}
    # VT1 180 W leží mezi stupni 150 W (68 %) a 200 W (63 %); VT2 250 W je přímo stupeň
    assert by_name["Práh 1 – ventilační (VT1)"] == "65"
    assert by_name["Práh 2 – ventilační (VT2)"] == "57"
    # LT2 283 W: mezi 250 W (57 %) a 300 W (49 %)
    assert by_name["Práh 2 – laktátový (LT2)"] == str(round(57 - 8 * (283.33 - 250) / 50))
    assert by_name["Maximum testu"] == "42"        # 340 W mezi 300 W (49 %) a 350 W (40 %)
    assert item["smo2_souhrn"] == {"prvni": "71", "prvni_zatizeni": "100 W", "nejnizsi": "40",
                                   "nejnizsi_zatizeni": "350 W", "klesa": True}
    html = services.render_html(report)
    part = html.split("Tréninkové zóny</h2>")[1].split("<h2>")[0]
    assert "SmO2 (%)</th>" in part
    assert "Okysličení svalu (SmO2): na prvním stupni 71 % (100 W), nejnižší 40 % (350 W)." \
        in part
    assert "U prahů je SmO2 odečtené z hodnot na stupních." in part
    # graf: dva panely nad sebou (ne dvě osy v jednom grafu) a věta, co je na něm
    assert part.count("<svg") == 1
    assert "Laktát (mmol/l)" in part and "Okysličení svalu SmO2 (%)" in part
    assert "Průběh testu po stupních: laktát a okysličení svalu smo2" in part
    assert "Laktát a okysličení svalu (SmO2) na stupních testu" in part
    # portál: sloupec u prahů a hodnoty na stupních čísly (tabulka ke grafu)
    live = web.render(report, context)
    assert "data-stupne-zpravy" in live and "Hodnoty na stupních" in live
    # v portálu úzká podoba grafu (čitelná na telefonu), v tisku široká
    zony_web = live.split("zz-zony")[1]
    assert 'viewBox="0 0 380 ' in zony_web and 'viewBox="0 0 680 ' not in zony_web
    assert 'viewBox="0 0 680 ' in part
    assert "<th>SmO2 (%)</th>" in live and "<td>71</td>" in live and "65 %" in live
    # fakta pro model a kontrolu čísel
    facts = narrative.report_facts(report)[1]["treninkove_zony"][0]
    assert facts["okysliceni_svalu_smo2"] == {"na_prvnim_stupni": "71 % (100 W)",
                                              "nejnizsi": "40 % (350 W)"}
    assert {"prah": "Práh 1 – ventilační (VT1)", "výkon": "180 W", "tep": "142",
            "smo2_procent": "65"} in facts["prahy"]
    assert narrative.unsupported_numbers(report, "SmO2 kleslo ze 71 % na 40 %.") == []
    assert "SmO2" in prompts.ZONES_RULE and "nehodnoť" in prompts.ZONES_RULE


def test_smo2_bez_laktatu_ma_graf_s_jednim_panelem(lab):  # noqa: F811
    report = _report(lab, smo2=SMO2, lactate=False)
    item = services.report_context(report)["zony"][0]
    assert item["laktat"] is False and item["smo2"] is True
    assert "Okysličení svalu SmO2 (%)" in item["graf"] and "Laktát (mmol/l)" not in item["graf"]
    assert item["graf_popis"].startswith("Okysličení svalu (SmO2) na stupních testu")
    html = services.render_html(report)
    part = html.split("Tréninkové zóny</h2>")[1].split("<h2>")[0]
    assert "SmO2 (%)</th>" in part and "Laktát (mmol/l)</th>" not in part
    assert "Laktátové prahy:" not in part


def test_smo2_se_za_zmereny_rozsah_nedopocitava(lab):  # noqa: F811
    session = _two_days(lab)
    run = _spiro(session, stages=False)
    # SmO2 jen na stupních 200–300 W: VT1 180 W a maximum 340 W leží mimo
    zone_data.save_stages(run, [{"load": a, "heart_rate": b, "lactate": c, "smo2": o}
                                for (a, b, c), o in zip(STAGES, [None, None, 63, 57, 49, None],
                                                        strict=True)])
    data = zone_data.run_zones(run)
    by_name = {p["nazev"]: p["smo2"] for p in data["thresholds"]}
    assert by_name["Práh 1 – ventilační (VT1)"] == "" and by_name["Maximum testu"] == ""
    assert by_name["Práh 2 – ventilační (VT2)"] == "57"
    assert data["smo2"]["prvni_zatizeni"] == "200 W" and data["smo2"]["nejnizsi"] == "49"
    report = services.build_draft(session, user=lab["user"], audience=Audience.COACH)
    assert "<td class=\"cislo\">—</td>" in services.render_html(report)


def test_smo2_ktere_neklesa_a_jediny_stupen(lab):  # noqa: F811
    session = _two_days(lab)
    run = _spiro(session, stages=False)
    zone_data.save_stages(run, [{"load": 100, "heart_rate": 120, "lactate": None, "smo2": 55},
                                {"load": 150, "heart_rate": 135, "lactate": None, "smo2": 61}])
    report = services.build_draft(session, user=lab["user"], audience=Audience.COACH)
    assert "nejnižší hodnota 55 % byla na prvním stupni (100 W)" in services.render_html(report)
    zone_data.save_stages(run, [{"load": 100, "heart_rate": 120, "lactate": None, "smo2": 55}])
    data = zone_data.run_zones(run)
    assert data["smo2"] is None and data["has_smo2"] is True
    from apps.reports import zones_report

    assert zones_report.item(data)["graf"] == ""        # jeden bod čarou nespojíš


def _labels_clear(marks) -> bool:
    """Žádný popisek nepřekrývá jiný popisek ve stejném řádku ani čáru jiného prahu."""
    boxes = []
    for mark in marks:
        low = mark["x"] + 4 if mark["side"] == "right" else mark["x"] - 4 - mark["w"]
        boxes.append((low, low + mark["w"], mark["row"]))
    for i, (low, high, row) in enumerate(boxes):
        for j, other in enumerate(marks):
            if i == j:
                continue
            # čára prahu vede od svého popisku dolů: kříží řádky pod ním (nižší číslo)
            if other["row"] >= row and low < other["x"] < high:
                return False
            if boxes[j][2] == row and low < boxes[j][1] and boxes[j][0] < high:
                return False
    return True


def test_popisky_prahu_v_grafu_se_neprekryvaji():
    from apps.reports import svg

    def place(*points, right=662):
        marks = [{"x": float(x), "text": text} for x, text in points]
        return marks, svg._place_marks(marks, 46, right)

    # VT2 265 a LT2 278 jsou těsně u sebe: jeden popisek jde vlevo od čáry, stačí jeden řádek
    marks, rows = place((282, "VT1 190"), (337, "LT1 213"), (460, "VT2 265"), (491, "LT2 278"))
    assert rows == 1 and _labels_clear(marks)
    assert [m["side"] for m in marks] == ["right", "right", "left", "right"]
    # práh u pravého okraje musí mít popisek vlevo – a ten se nesmí překrýt se sousedním
    marks, rows = place((560, "VT2 265"), (640, "LT2 290"))
    assert rows == 1 and _labels_clear(marks)
    assert [m["side"] for m in marks] == ["left", "left"]
    # tři prahy těsně u sebe: druhý řádek, popisek v dolním řádku nekříží čáru z horního
    marks, rows = place((300, "VT1 190"), (320, "LT1 198"), (340, "VT2 206"))
    assert rows == 2 and _labels_clear(marks)
    # čtyři prahy skoro na jednom místě: nic nespadne, řádky se střídají
    marks, rows = place(*[(300 + i * 6, f"LT{i} 200") for i in range(4)])
    assert rows == 2 and all("side" in m for m in marks)
    assert svg._place_marks([], 46, 662) == 0


def test_na_kazdy_text_zon_se_da_kliknout(lab):  # noqa: F811
    """Tabulky prahů, zón a stupňů: číslo vede do zadání testu, ostatní texty jdou přepsat."""
    report = _report(lab, Audience.ATHLETE, smo2=SMO2)
    client = Client()
    client.force_login(lab["user"])
    for pro in Audience.values:
        page = Stranka(client, report, pro)
        for tisk in (False, True):
            assert neklikaci_texty(page.zprava(tisk=tisk)) == [], (pro, tisk)
    okenko = client.get(page.adresa, {"okno": "cislo", "klic": "zony"}).content.decode()
    assert "ze stupňů testu" in okenko and "Otevřít celé měření" in okenko
