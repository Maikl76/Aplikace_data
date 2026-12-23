"""Výpočet laktátových prahů a tréninkových zón (apps/analytics/zones.py) – bez databáze."""

import math

import pytest

from apps.analytics import zones as z

LOADS = [100, 150, 200, 250, 300, 350]
HR = [120, 135, 150, 165, 180, 192]


def stages(lactates, loads=LOADS, hrs=HR):
    return [z.Stage(load=x, hr=h, lactate=la) for x, h, la in zip(loads, hrs, lactates, strict=True)]


def setup(lt1=(z.FIXED, 2.0), lt2=(z.FIXED, 4.0), **extra):
    out = z.default_setup()
    out["lt1"] = {"metoda": lt1[0], "hodnota": lt1[1]}
    out["lt2"] = {"metoda": lt2[0], "hodnota": lt2[1]}
    out.update(extra)
    return out


def cubic(x):
    """Laktát přesně na kubické křivce – Dmax jde spočítat i ručně."""
    return 1 + 2e-7 * (x - 100) ** 3


# --- laktátové prahy ---------------------------------------------------------------------

def test_pevne_hodnoty_2_a_4_mmol_linearne_mezi_stupni():
    result = z.lactate_thresholds(stages([1.2, 1.4, 1.9, 2.8, 4.6, 7.5]), setup())
    # 2,0 mmol/l mezi 200 W (1,9) a 250 W (2,8); 4,0 mmol/l mezi 250 W (2,8) a 300 W (4,6)
    assert result.lt1.load == pytest.approx(200 + 0.1 * 50 / 0.9)
    assert result.lt2.load == pytest.approx(250 + 1.2 * 50 / 1.8)
    assert result.lt1.lactate == 2.0 and result.lt2.lactate == 4.0
    # tep odečtený z průběhu tepu ve stupních
    assert result.lt1.hr == pytest.approx(150 + 15 * (result.lt1.load - 200) / 50)
    assert result.lt2.hr == pytest.approx(165 + 15 * (result.lt2.load - 250) / 50)
    assert result.notes == [] and result.curve == []


def test_hleda_se_od_nejnizsiho_laktatu_po_poklesu_na_zacatku():
    result = z.lactate_thresholds(stages([2.2, 1.5, 1.4, 1.8, 2.6, 4.5]), setup())
    assert result.lt1.load == pytest.approx(250 + 0.2 * 50 / 0.8)
    # laktát po rozcvičení krátce vyskočí (2,3 na 2. stupni) – práh je až za nejnižší hodnotou
    spike = z.lactate_thresholds(stages([1.6, 2.3, 1.4, 1.8, 2.6, 4.5]), setup())
    assert spike.lt1.load == pytest.approx(250 + 0.2 * 50 / 0.8)


def test_prah_ktery_test_nedosahl_ma_vysvetleni():
    result = z.lactate_thresholds(stages([1.0, 1.2, 1.6, 2.2, 2.9, 3.5]), setup())
    assert result.lt1 is not None and result.lt2 is None
    assert result.notes == ["Práh 2 (LT2) (laktát 4,0 mmol/l): laktát nedosáhl 4,0 mmol/l."]
    high = z.lactate_thresholds(stages([4.2, 4.5, 5.0, 6.0, 7.0, 8.0]), setup())
    assert high.lt1 is None and "po celý test nad 2,0 mmol/l" in high.notes[0]


def test_vychozi_hodnota_plus_1_mmol():
    result = z.lactate_thresholds(stages([1.6, 1.4, 1.9, 2.8, 4.6, 7.5]),
                                  setup(lt1=(z.BASELINE, 1.0)))
    # nejnižší 1,4 → 2,4 mmol/l mezi 200 W (1,9) a 250 W (2,8)
    assert result.lt1.load == pytest.approx(200 + 0.5 * 50 / 0.9)
    assert result.lt1.lactate == pytest.approx(2.4)


def test_dmax_souhlasi_s_rucnim_vypoctem():
    result = z.lactate_thresholds(stages([cubic(x) for x in LOADS]), setup(lt2=(z.DMAX, None)))
    # přímka mezi konci křivky má sklon (f(350) − f(100)) / 250; tečna křivky je s ní
    # rovnoběžná v bodě, kde 6e-7 · (x − 100)² = sklon
    slope = (cubic(350) - cubic(100)) / 250
    expected = 100 + math.sqrt(slope / 6e-7)
    assert result.lt2.load == pytest.approx(expected, abs=0.05)
    assert result.lt2.lactate == pytest.approx(cubic(expected), abs=0.01)
    assert len(result.curve) == 61                  # proložená křivka pro graf


def test_modifikovana_dmax_zacina_pred_prvnim_vzestupem_o_vic_nez_0_4():
    values = [cubic(x) for x in LOADS]               # 1,0 · 1,03 · 1,2 · 1,68 · 2,6 · 4,13
    result = z.lactate_thresholds(stages(values), setup(lt2=(z.MOD_DMAX, None)))
    # první vzestup o víc než 0,4 mmol/l je 200 → 250 W, přímka tedy jde od 200 W
    slope = (cubic(350) - cubic(200)) / 150
    expected = 100 + math.sqrt(slope / 6e-7)
    assert result.lt2.load == pytest.approx(expected, abs=0.05)


def test_dmax_bez_ctyr_stupnu_nebo_bez_vzestupu_neurci_prah():
    few = z.lactate_thresholds(stages([1.0, 2.0, 5.0], LOADS[:3], HR[:3]),
                               setup(lt2=(z.DMAX, None)))
    assert few.lt2 is None and "aspoň 4 stupně" in few.notes[0]
    flat = z.lactate_thresholds(stages([1.0, 1.2, 1.4, 1.6, 1.8, 2.0]),
                                setup(lt2=(z.MOD_DMAX, None)))
    assert flat.lt2 is None and "nestoupl o víc než 0,4" in flat.notes[-1]


def test_zatizeni_musi_stoupat_a_prah_1_pod_prahem_2():
    wrong = [z.Stage(load=x, lactate=la) for x, la in [(100, 1), (200, 2), (150, 3), (300, 5)]]
    result = z.lactate_thresholds(wrong, setup())
    assert result.lt1 is None and result.lt2 is None and "musí od prvního stupně stoupat" in \
        result.notes[0]
    crossed = z.lactate_thresholds(stages([1.2, 1.4, 1.9, 2.8, 4.6, 7.5]),
                                   setup(lt1=(z.FIXED, 4.5), lt2=(z.FIXED, 4.0)))
    assert "Práh 1 vyšel na stejném nebo vyšším zatížení" in crossed.notes[-1]


def test_bez_laktatu_nic_a_jeden_stupen_s_vysvetlenim():
    assert z.lactate_thresholds([z.Stage(load=100, hr=120)], setup()).notes == []
    one = z.lactate_thresholds([z.Stage(load=100, lactate=1.0), z.Stage(load=150)], setup())
    assert one.lt1 is None and "jen u jednoho stupně" in one.notes[0]


# --- zóny --------------------------------------------------------------------------------

VT = {"prah1": z.Point(180, 142), "prah2": z.Point(250, 165), "max": z.Point(320, 190)}


def test_tri_zony_podle_prahu_s_tepem_na_prazich():
    zones, why = z.zone_table(z.default_setup(), VT, z.hr_points_of(anchors=VT))
    assert why == ""
    rows = z.zone_rows(zones, z.POWER)
    assert [(r["nazev"], r["zatizeni"], r["tep"]) for r in rows] == [
        ("Nízká intenzita", "do 180", "do 142"),
        ("Střední intenzita", "180–250", "142–165"),
        ("Vysoká intenzita", "250–320", "165–190"),
    ]


def test_procenta_prahu_a_tep_z_prubehu_tepu():
    custom = z.default_setup()
    custom["zony"] = [
        {"nazev": "Regenerace", "do": {"kotva": "prah1", "procent": 80}, "text": ""},
        {"nazev": "Základ", "do": {"kotva": "prah1", "procent": 100}, "text": ""},
        {"nazev": "Tempo", "do": {"kotva": "prah2", "procent": 95}, "text": ""},
        {"nazev": "Práh", "do": {"kotva": "prah2", "procent": 105}, "text": ""},
        {"nazev": "Maximum", "do": None, "text": ""},
    ]
    zones, why = z.zone_table(custom, VT, z.hr_points_of(anchors=VT))
    assert why == ""
    assert [round(zone.high.load, 1) for zone in zones[:4]] == [144.0, 180.0, 237.5, 262.5]
    slope = (165 - 142) / (250 - 180)
    # pod prahem 1 tep pokračuje přímkou VT1–VT2; mezi prahy lineárně
    assert zones[0].high.hr == pytest.approx(142 - slope * 36)
    assert zones[2].high.hr == pytest.approx(142 + slope * 57.5)
    assert zones[1].high.hr == 142                   # 100 % = tep na prahu
    assert zones[4].high.load == 320                 # nejvyšší zóna do maxima testu


def test_zony_nejdou_bez_prahu_nebo_kdyz_se_prekryvaji():
    assert z.zone_table(z.default_setup(), {"prah2": VT["prah2"]}, [])[1] == "chybí práh 1"
    crossed = {"prah1": z.Point(250, 160), "prah2": z.Point(240, 165)}
    zones, why = z.zone_table(z.default_setup(), crossed, [])
    assert zones == [] and "překrývají" in why


def test_bez_maxima_je_posledni_zona_otevrena():
    zones, _ = z.zone_table(z.default_setup(), {k: VT[k] for k in ("prah1", "prah2")}, [])
    assert z.zone_rows(zones, z.POWER)[-1]["zatizeni"] == "nad 250"


def test_rychlost_ma_i_tempo_na_kilometr():
    anchors = {"prah1": z.Point(10.0, 150), "prah2": z.Point(13.0, 172), "max": z.Point(16.0, 195)}
    zones, _ = z.zone_table(z.default_setup(z.SPEED), anchors, [])
    rows = z.zone_rows(zones, z.SPEED)
    assert [r["zatizeni"] for r in rows] == ["do 10,0", "10,0–13,0", "13,0–16,0"]
    assert [r["tempo"] for r in rows] == ["pomaleji než 6:00", "4:37–6:00", "3:45–4:37"]
    assert z.pace_text(12.0) == "5:00" and z.load_text(12.04, z.SPEED) == "12,0 km/h"


# --- nastavení ---------------------------------------------------------------------------

def test_vychozi_nastaveni_je_platne_a_texty_metod():
    value, errors = z.validate(z.default_setup(z.SPEED))
    assert errors == [] and value == z.default_setup(z.SPEED)
    assert z.method_text({"metoda": z.FIXED, "hodnota": 4.0}) == "laktát 4,0 mmol/l"
    assert z.method_text({"metoda": z.MOD_DMAX, "hodnota": None}) == "modifikovaná Dmax"
    assert z.bound_text({"kotva": "prah2", "procent": 95.0}) == "95 % prahu 2"
    assert z.bound_text(None) == "bez horní hranice"


def test_chyby_nastaveni():
    raw = z.default_setup()
    raw["lt1"] = {"metoda": z.FIXED, "hodnota": "4,5"}
    raw["zony"] = [
        {"nazev": "A", "do": {"kotva": "prah2", "procent": "90"}},
        {"nazev": "", "do": {"kotva": "prah1", "procent": "100"}},
        {"nazev": "C", "do": {"kotva": "prah2", "procent": "500"}},
        {"nazev": "D"},
    ]
    value, errors = z.validate(raw)
    assert "Práh 1 z laktátu musí mít nižší hodnotu než práh 2." in errors
    assert "Zóna 2: chybí název." in errors
    assert "Zóna 3: horní hranice musí být 30–150 % prahu 2." in errors
    assert value["zony"] == z.default_setup()["zony"]      # chybné zóny se neuloží
    order = z.default_setup()
    order["zony"][0]["do"] = {"kotva": "prah2", "procent": 100}
    order["zony"][1]["do"] = {"kotva": "prah1", "procent": 100}
    assert any("musí být výš než u zóny 1" in e for e in z.validate(order)[1])
    assert z.validate({"zony": [{"nazev": "jen jedna"}]})[1] == [
        "Zóny potřebují aspoň dvě zóny – jinak nic nerozdělují."]
    many = {"zony": [{"nazev": str(i), "do": {"kotva": "prah1", "procent": 40 + i}}
                     for i in range(9)]}
    assert "Zón může být nejvýš 7." in z.validate(many)[1]


def test_cisla_s_carkou_a_horni_hranice_posledni_zony_se_zahodi():
    raw = z.default_setup()
    raw["lt2"] = {"metoda": z.FIXED, "hodnota": "3,5"}
    raw["zony"][-1]["do"] = {"kotva": "max", "procent": 100}
    value, errors = z.validate(raw)
    assert errors == [] and value["lt2"]["hodnota"] == 3.5 and value["zony"][-1]["do"] is None
    assert z.number("1,5") == 1.5 and z.number("x") is None and z.number(None) is None


# --- okysličení svalu (SmO2) -------------------------------------------------------------

def test_smo2_se_odecita_jen_uvnitr_zmereneho_rozsahu():
    points = [(100.0, 70.0), (200.0, 60.0), (300.0, 40.0)]
    assert z.inside(points, 150) == 65 and z.inside(points, 300) == 40
    assert z.inside(points, 99) is None and z.inside(points, 301) is None
    assert z.inside([], 150) is None and z.inside(points, None) is None
    assert z.inside([(100.0, 70.0)], 100) == 70
    assert z.smo2_text(64.6) == "65" and z.smo2_text(None) == ""


def test_souhrn_smo2_prvni_stupen_a_nejnizsi_hodnota():
    steps = [z.Stage(load=x, smo2=o) for x, o in ((100, 71), (150, 68), (200, 49), (250, 49))]
    assert z.smo2_summary(steps) == {"first": (100.0, 71.0), "lowest": (200.0, 49.0)}
    assert z.smo2_summary(steps[:1]) is None
    assert z.smo2_summary([z.Stage(load=100, hr=120)]) is None
