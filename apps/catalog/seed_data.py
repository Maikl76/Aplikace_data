"""
Výchozí obsah katalogu.

Tohle NENÍ konfigurace aplikace – je to startovní sada, kterou si pak
spravujete v administraci. Kód sem sahá jen při zakládání databáze
(``manage.py seed_catalog``).

MDC a SWC se tu záměrně nevyplňují. Jsou to hodnoty z literatury nebo
z vlastní reliability studie, ne čísla k vymyšlení – a dokud chybí,
analytická vrstva poctivě řekne, že změnu nelze odlišit od šumu měření.
"""

from apps.catalog.models import Direction, TestFamily

# (kód, název, rodina, jednotka, směr, min, max, desetinná místa)
METRICS = [
    # --- force plate ---------------------------------------------------
    # Výška výskoku z impulzu a hybnosti (VALD „Imp-Mom“) – ne z doby letu.
    # Obě metody dávají rozdíl několika cm, takže se nesmí míchat.
    ("cmj_height", "Výška výskoku (CMJ)", TestFamily.FORCE_PLATE, "cm", Direction.HIGHER, 5, 80, 1),
    ("cmj_peak_force", "Koncentrická vrcholová síla (CMJ)", TestFamily.FORCE_PLATE, "N", Direction.HIGHER, 200, 6000, 0),
    ("cmj_rsi_mod", "RSI modified", TestFamily.FORCE_PLATE, "m/s", Direction.HIGHER, 0.05, 1.5, 2),
    ("cmj_peak_power_bm", "Vrcholový výkon / hmotnost (CMJ)", TestFamily.FORCE_PLATE, "W/kg", Direction.HIGHER, 15, 100, 1),
    ("cmj_depth", "Hloubka protipohybu (CMJ)", TestFamily.FORCE_PLATE, "cm", Direction.NEUTRAL, 5, 80, 1),
    ("cmj_contraction_time", "Doba kontrakce (CMJ)", TestFamily.FORCE_PLATE, "ms", Direction.LOWER, 200, 1500, 0),
    ("cmj_ecc_braking_rfd", "Excentrické brzdné RFD (CMJ)", TestFamily.FORCE_PLATE, "N/s", Direction.HIGHER, 100, 30000, 0),
    ("cmj_landing_force", "Vrcholová síla při doskoku (CMJ)", TestFamily.FORCE_PLATE, "N", Direction.NEUTRAL, 300, 20000, 0),
    ("imtp_peak_force", "Vrcholová síla (IMTP)", TestFamily.FORCE_PLATE, "N", Direction.HIGHER, 300, 6000, 0),
    ("imtp_peak_force_bm", "Vrcholová síla / hmotnost (IMTP)", TestFamily.FORCE_PLATE, "N/kg", Direction.HIGHER, 8, 70, 1),
    ("imtp_force_100", "Síla ve 100 ms (IMTP)", TestFamily.FORCE_PLATE, "N", Direction.HIGHER, 0, 5000, 0),
    ("imtp_force_200", "Síla ve 200 ms (IMTP)", TestFamily.FORCE_PLATE, "N", Direction.HIGHER, 0, 5000, 0),
    ("imtp_rfd_100", "RFD 0–100 ms (IMTP)", TestFamily.FORCE_PLATE, "N/s", Direction.HIGHER, -2000, 40000, 0),
    ("imtp_rfd_200", "RFD 0–200 ms (IMTP)", TestFamily.FORCE_PLATE, "N/s", Direction.HIGHER, -2000, 30000, 0),
    ("imtp_time_to_peak", "Čas do vrcholové síly (IMTP)", TestFamily.FORCE_PLATE, "s", Direction.LOWER, 0.1, 10, 2),
    # Dynamic Strength Index = koncentrická vrcholová síla v CMJ ÷ vrcholová
    # síla v IMTP. Nepočítá se ručně – dopočítá ho aplikace (analytics/derived).
    ("dsi", "Dynamic Strength Index (CMJ ÷ IMTP)", TestFamily.FORCE_PLATE, "-", Direction.NEUTRAL, 0.2, 1.6, 2),
    ("sls_cop_area", "Plocha elipsy CoP (stoj na 1 DK)", TestFamily.FORCE_PLATE, "mm²", Direction.LOWER, 50, 30000, 0),
    ("sls_total_excursion", "Celková dráha CoP (stoj na 1 DK)", TestFamily.FORCE_PLATE, "mm", Direction.LOWER, 100, 15000, 0),
    ("sls_mean_velocity", "Průměrná rychlost CoP (stoj na 1 DK)", TestFamily.FORCE_PLATE, "mm/s", Direction.LOWER, 3, 500, 1),
    ("sj_height", "Výška výskoku (SJ)", TestFamily.FORCE_PLATE, "cm", Direction.HIGHER, 5, 80, 1),
    ("sj_peak_power_bm", "Vrcholový výkon / hmotnost (SJ)", TestFamily.FORCE_PLATE, "W/kg", Direction.HIGHER, 15, 100, 1),
    # Eccentric Utilization Ratio = výška CMJ ÷ výška SJ; dopočítá se.
    ("eur", "Eccentric Utilization Ratio (CMJ ÷ SJ)", TestFamily.FORCE_PLATE, "-", Direction.NEUTRAL, 0.7, 1.6, 2),
    # --- Wingate (anaerobní test 30 s) ------------------------------------
    ("wingate_pmax", "Maximální výkon (Wingate)", TestFamily.SPIROERGOMETRY, "W", Direction.HIGHER, 200, 2500, 0),
    ("wingate_pmin", "Minimální výkon (Wingate)", TestFamily.SPIROERGOMETRY, "W", Direction.HIGHER, 50, 1500, 0),
    ("wingate_p5s_max", "Nejvyšší pětivteřinový průměr (Wingate)", TestFamily.SPIROERGOMETRY, "W", Direction.HIGHER, 200, 2500, 1),
    ("wingate_p5s_min", "Nejnižší pětivteřinový průměr (Wingate)", TestFamily.SPIROERGOMETRY, "W", Direction.HIGHER, 50, 1500, 1),
    ("wingate_work", "Celková práce (Wingate)", TestFamily.SPIROERGOMETRY, "kJ", Direction.HIGHER, 3, 60, 1),
    ("wingate_fatigue_index", "Index únavy (Wingate)", TestFamily.SPIROERGOMETRY, "%", Direction.LOWER, 5, 95, 1),
    ("wingate_revolutions", "Počet otáček (Wingate)", TestFamily.SPIROERGOMETRY, "", Direction.HIGHER, 10, 200, 0),
    ("lactate_max", "Laktát maximální", TestFamily.SPIROERGOMETRY, "mmol/l", Direction.NEUTRAL, 1, 30, 1),
    ("hr_max", "Maximální tepová frekvence", TestFamily.SPIROERGOMETRY, "BPM", Direction.NEUTRAL, 100, 230, 0),
    # relativní hodnoty – dopočítají se z hmotnosti (TH) a aktivní hmoty (ATH)
    ("wingate_pmax_th", "Maximální výkon / TH (Wingate)", TestFamily.SPIROERGOMETRY, "W/kg", Direction.HIGHER, 3, 30, 1),
    ("wingate_pmax_ath", "Maximální výkon / ATH (Wingate)", TestFamily.SPIROERGOMETRY, "W/kg", Direction.HIGHER, 3, 35, 1),
    ("wingate_pmin_th", "Minimální výkon / TH (Wingate)", TestFamily.SPIROERGOMETRY, "W/kg", Direction.HIGHER, 1, 20, 1),
    ("wingate_work_th", "Celková práce / TH (Wingate) – anaerobní kapacita", TestFamily.SPIROERGOMETRY, "J/kg", Direction.HIGHER, 50, 700, 0),
    ("wingate_work_ath", "Celková práce / ATH (Wingate)", TestFamily.SPIROERGOMETRY, "J/kg", Direction.HIGHER, 50, 800, 0),
    # --- analýza pohybu (HumanTrak) ------------------------------------
    ("boxlift_hip_flex_lift", "Flexe kyčle při max. flexi kolene – zvedání", TestFamily.FIELD, "°", Direction.NEUTRAL, 0, 180, 1),
    ("boxlift_hip_flex_lower", "Flexe kyčle při max. flexi kolene – pokládání", TestFamily.FIELD, "°", Direction.NEUTRAL, 0, 180, 1),
    ("boxlift_knee_flex_lift", "Max. flexe kolene – zvedání", TestFamily.FIELD, "°", Direction.NEUTRAL, 0, 180, 1),
    ("boxlift_knee_flex_lower", "Max. flexe kolene – pokládání", TestFamily.FIELD, "°", Direction.NEUTRAL, 0, 180, 1),
    ("boxlift_shoulder_flex", "Max. flexe ramene při zakládání", TestFamily.FIELD, "°", Direction.NEUTRAL, 0, 200, 1),
    ("boxlift_trunk_ext", "Max. extenze trupu", TestFamily.FIELD, "°", Direction.NEUTRAL, -60, 90, 1),
    ("boxlift_spine_flex_lift", "Flexe páteře při max. flexi kolene – zvedání", TestFamily.FIELD, "°", Direction.LOWER, -30, 120, 1),
    ("boxlift_spine_flex_lower", "Flexe páteře při max. flexi kolene – pokládání", TestFamily.FIELD, "°", Direction.LOWER, -30, 120, 1),
    ("boxlift_trunk_flex_lift", "Flexe trupu při max. flexi kolene – zvedání", TestFamily.FIELD, "°", Direction.NEUTRAL, -30, 150, 1),
    ("boxlift_trunk_flex_lower", "Flexe trupu při max. flexi kolene – pokládání", TestFamily.FIELD, "°", Direction.NEUTRAL, -30, 150, 1),

    # --- dynamometrie ---------------------------------------------------
    ("shoulder_ir_torque", "Vnitřní rotace ramene – točivý moment", TestFamily.DYNAMOMETRY, "Nm", Direction.HIGHER, 3, 200, 1),
    ("shoulder_er_torque", "Vnější rotace ramene – točivý moment", TestFamily.DYNAMOMETRY, "Nm", Direction.HIGHER, 3, 200, 1),
    ("ir_er_ratio", "Poměr IR/ER", TestFamily.DYNAMOMETRY, "-", Direction.OPTIMAL, 0.3, 2.5, 2),
    ("grip_strength", "Síla stisku ruky", TestFamily.DYNAMOMETRY, "kg", Direction.HIGHER, 5, 100, 1),

    # --- spiroergometrie -------------------------------------------------
    ("vo2max", "VO2max", TestFamily.SPIROERGOMETRY, "ml/kg/min", Direction.HIGHER, 15, 90, 1),
    ("vt2_power", "Výkon na VT2", TestFamily.SPIROERGOMETRY, "W", Direction.HIGHER, 50, 600, 0),
    # Stupňovaný test s tréninkovými zónami (apps/analytics/zone_data.py): hodnoty na
    # ventilačních prahech a na maximu zapíše laborant (ze softwaru spiroergometru),
    # laktátové prahy spočítá aplikace ze stupňů testu. Test na kole a veslařském trenažéru
    # má výkon, test na běžeckém pásu rychlost – podle nastavení zón u testu.
    ("vt1_power", "Výkon na VT1", TestFamily.SPIROERGOMETRY, "W", Direction.HIGHER, 30, 600, 0),
    ("vt1_speed", "Rychlost na VT1", TestFamily.SPIROERGOMETRY, "km/h", Direction.HIGHER,
     3, 30, 1),
    ("vt1_hr", "Tep na VT1", TestFamily.SPIROERGOMETRY, "BPM", Direction.NEUTRAL, 60, 220, 0),
    ("vt2_speed", "Rychlost na VT2", TestFamily.SPIROERGOMETRY, "km/h", Direction.HIGHER,
     4, 35, 1),
    ("vt2_hr", "Tep na VT2", TestFamily.SPIROERGOMETRY, "BPM", Direction.NEUTRAL, 80, 230, 0),
    ("max_power", "Maximální výkon v testu", TestFamily.SPIROERGOMETRY, "W", Direction.HIGHER,
     50, 900, 0),
    ("max_speed", "Maximální rychlost v testu", TestFamily.SPIROERGOMETRY, "km/h",
     Direction.HIGHER, 5, 40, 1),
    ("lt1_power", "Výkon na LT1", TestFamily.SPIROERGOMETRY, "W", Direction.HIGHER, 20, 600, 0),
    ("lt1_speed", "Rychlost na LT1", TestFamily.SPIROERGOMETRY, "km/h", Direction.HIGHER,
     3, 30, 1),
    ("lt1_hr", "Tep na LT1", TestFamily.SPIROERGOMETRY, "BPM", Direction.NEUTRAL, 60, 220, 0),
    ("lt1_lactate", "Laktát na LT1", TestFamily.SPIROERGOMETRY, "mmol/l", Direction.NEUTRAL,
     0.3, 12, 1),
    ("lt2_power", "Výkon na LT2", TestFamily.SPIROERGOMETRY, "W", Direction.HIGHER, 30, 700, 0),
    ("lt2_speed", "Rychlost na LT2", TestFamily.SPIROERGOMETRY, "km/h", Direction.HIGHER,
     4, 35, 1),
    ("lt2_hr", "Tep na LT2", TestFamily.SPIROERGOMETRY, "BPM", Direction.NEUTRAL, 80, 230, 0),
    ("lt2_lactate", "Laktát na LT2", TestFamily.SPIROERGOMETRY, "mmol/l", Direction.NEUTRAL,
     0.5, 15, 1),

    # --- složení těla a antropometrie ------------------------------------
    ("body_mass", "Tělesná hmotnost", TestFamily.BODY_COMPOSITION, "kg", Direction.NEUTRAL, 30, 180, 1),
    ("height", "Tělesná výška", TestFamily.BODY_COMPOSITION, "cm", Direction.NEUTRAL, 120, 230, 0),
    ("lean_mass", "Celková beztuková hmota", TestFamily.BODY_COMPOSITION, "kg", Direction.HIGHER, 20, 100, 1),
    ("body_fat_pct", "Podíl tělesného tuku", TestFamily.BODY_COMPOSITION, "%", Direction.LOWER, 3, 45, 1),
    ("segment_mass", "Hmotnost segmentu", TestFamily.BODY_COMPOSITION, "kg", Direction.NEUTRAL, 0.5, 60, 2),
    ("segment_lean_mass", "Beztuková hmota segmentu", TestFamily.BODY_COMPOSITION, "kg", Direction.HIGHER, 0.3, 55, 2),

    # --- terénní ----------------------------------------------------------
    ("serve_speed", "Rychlost podání", TestFamily.FIELD, "km/h", Direction.HIGHER, 50, 260, 0),
    ("sprint_5m", "Sprint – čas na 5 m", TestFamily.FIELD, "s", Direction.LOWER, 0.7, 3, 2),
    ("sprint_10m", "Sprint – čas na 10 m", TestFamily.FIELD, "s", Direction.LOWER, 1.3, 4, 2),
    ("sprint_30m", "Sprint – čas na 30 m", TestFamily.FIELD, "s", Direction.LOWER, 3, 8, 2),
]

# Definice protokolů včetně toho, jaké kombinace kvalifikátorů se u nich
# měří. Zadávací formulář se z toho generuje sám – nový protokol se založí
# v administraci a obrazovka pro něj vznikne bez psaní kódu.
PROTOCOLS = {
    "cmj": {
        "name": "Countermovement jump", "family": TestFamily.FORCE_PLATE,
        "device": "VALD ForceDecks", "trials": 3,
        "metrics": [
            {"code": "cmj_height", "sides": ["B"], "primary": True},
            {"code": "cmj_rsi_mod", "sides": ["B"]},
            {"code": "cmj_peak_force", "sides": ["B", "L", "R"]},
            {"code": "cmj_peak_power_bm", "sides": ["B"]},
            {"code": "cmj_depth", "sides": ["B"]},
            {"code": "cmj_contraction_time", "sides": ["B"]},
            {"code": "cmj_ecc_braking_rfd", "sides": ["B"]},
            {"code": "cmj_landing_force", "sides": ["B", "L", "R"]},
            {"code": "body_mass", "sides": ["B"]},
        ],
    },
    "imtp": {
        "name": "Izometrický tah (IMTP)", "family": TestFamily.FORCE_PLATE,
        "device": "VALD ForceDecks", "trials": 3,
        "metrics": [
            {"code": "imtp_peak_force", "sides": ["B", "L", "R"], "primary": True},
            {"code": "imtp_peak_force_bm", "sides": ["B"]},
            {"code": "imtp_force_100", "sides": ["B", "L", "R"]},
            {"code": "imtp_force_200", "sides": ["B", "L", "R"]},
            {"code": "imtp_rfd_100", "sides": ["B", "L", "R"]},
            {"code": "imtp_rfd_200", "sides": ["B", "L", "R"]},
            {"code": "imtp_time_to_peak", "sides": ["B"]},
        ],
    },
    "sj": {
        "name": "Squat jump", "family": TestFamily.FORCE_PLATE,
        "device": "VALD ForceDecks", "trials": 3,
        "metrics": [
            {"code": "sj_height", "sides": ["B"], "primary": True},
            {"code": "sj_peak_power_bm", "sides": ["B"]},
        ],
    },
    "eur": {
        "name": "Eccentric Utilization Ratio", "family": TestFamily.FORCE_PLATE,
        "device": "výpočet z CMJ a SJ", "trials": 1,
        "metrics": [{"code": "eur", "sides": ["B"], "primary": True}],
    },
    "wingate": {
        "name": "Wingate test 30 s", "family": TestFamily.SPIROERGOMETRY,
        "device": "bicyklový ergometr", "trials": 1, "rpe": True,
        "metrics": [
            {"code": "wingate_pmax", "sides": ["B"]},
            {"code": "wingate_pmax_th", "sides": ["B"], "primary": True},
            {"code": "wingate_pmax_ath", "sides": ["B"]},
            {"code": "wingate_p5s_max", "sides": ["B"]},
            {"code": "wingate_pmin", "sides": ["B"]},
            {"code": "wingate_pmin_th", "sides": ["B"]},
            {"code": "wingate_p5s_min", "sides": ["B"]},
            {"code": "wingate_work", "sides": ["B"]},
            {"code": "wingate_work_th", "sides": ["B"], "primary": True},
            {"code": "wingate_work_ath", "sides": ["B"]},
            {"code": "wingate_fatigue_index", "sides": ["B"]},
            {"code": "wingate_revolutions", "sides": ["B"]},
            {"code": "lactate_max", "sides": ["B"]},
            {"code": "hr_max", "sides": ["B"]},
        ],
    },
    "dsi": {
        "name": "Dynamic Strength Index", "family": TestFamily.FORCE_PLATE,
        "device": "výpočet z CMJ a IMTP", "trials": 1,
        "metrics": [
            {"code": "dsi", "sides": ["B"], "primary": True},
        ],
    },
    "sls": {
        "name": "Stoj na jedné noze (SLS)", "family": TestFamily.FORCE_PLATE,
        "device": "VALD ForceDecks", "trials": 2,
        "metrics": [
            {"code": "sls_cop_area", "sides": ["L", "R"], "primary": True},
            {"code": "sls_total_excursion", "sides": ["L", "R"]},
            {"code": "sls_mean_velocity", "sides": ["L", "R"]},
        ],
    },
    "box_lift": {
        "name": "Box lift – nad hlavu", "family": TestFamily.FIELD,
        "device": "VALD HumanTrak", "trials": 1,
        "metrics": [
            {"code": "boxlift_spine_flex_lift", "sides": ["B"], "primary": True},
            {"code": "boxlift_spine_flex_lower", "sides": ["B"]},
            {"code": "boxlift_hip_flex_lift", "sides": ["B"]},
            {"code": "boxlift_hip_flex_lower", "sides": ["B"]},
            {"code": "boxlift_knee_flex_lift", "sides": ["B"]},
            {"code": "boxlift_knee_flex_lower", "sides": ["B"]},
            {"code": "boxlift_trunk_flex_lift", "sides": ["B"]},
            {"code": "boxlift_trunk_flex_lower", "sides": ["B"]},
            {"code": "boxlift_shoulder_flex", "sides": ["B"]},
            {"code": "boxlift_trunk_ext", "sides": ["B"]},
        ],
    },
    "iso_shoulder": {
        "name": "Izokinetika ramene", "family": TestFamily.DYNAMOMETRY,
        "device": "izokinetický dynamometr", "trials": 3,
        "metrics": [
            {"code": "shoulder_ir_torque", "sides": ["L", "R"],
             "modes": ["con", "ecc"], "speeds": [210, 300], "primary": True},
            {"code": "shoulder_er_torque", "sides": ["L", "R"],
             "modes": ["con", "ecc"], "speeds": [210, 300]},
            {"code": "ir_er_ratio", "sides": ["L", "R"], "speeds": [210, 300]},
        ],
    },
    "grip": {
        "name": "Síla stisku ruky", "family": TestFamily.DYNAMOMETRY,
        "device": "ruční dynamometr", "trials": 2,
        "metrics": [
            {"code": "grip_strength", "sides": ["L", "R"], "primary": True},
        ],
    },
    "spiro_ramp": {
        "name": "Spiroergometrie – rampový protokol", "family": TestFamily.SPIROERGOMETRY,
        "device": "spiroergometr", "trials": 1, "rpe": True,
        "metrics": [
            {"code": "vo2max", "sides": ["B"], "primary": True},
            {"code": "vt2_power", "sides": ["B"]},
        ],
    },
    "bodycomp": {
        "name": "Složení těla", "family": TestFamily.BODY_COMPOSITION,
        "device": "DXA / BIA", "trials": 1,
        "metrics": [
            {"code": "body_mass", "sides": ["B"], "primary": True},
            {"code": "height", "sides": ["B"]},
            {"code": "lean_mass", "sides": ["B"]},
            {"code": "body_fat_pct", "sides": ["B"]},
            {"code": "segment_mass", "sides": ["L", "R"],
             "segments": ["paze", "noha", "trup"]},
            {"code": "segment_lean_mass", "sides": ["L", "R"],
             "segments": ["paze", "noha", "trup"]},
        ],
    },
    "sprint30": {
        "name": "Sprint 30 m", "family": TestFamily.FIELD,
        "device": "fotobuňky", "trials": 3, "rest": 180,
        "metrics": [
            {"code": "sprint_5m", "sides": ["B"]},
            {"code": "sprint_10m", "sides": ["B"]},
            {"code": "sprint_30m", "sides": ["B"], "primary": True},
        ],
    },
    "serve": {
        "name": "Rychlost podání", "family": TestFamily.FIELD,
        "device": "radar", "trials": 3,
        "metrics": [
            {"code": "serve_speed", "sides": ["B"], "primary": True},
        ],
    },
}

# ---------------------------------------------------------------------------
# Mapování sloupců původního Excelu na kanonické metriky.
#
# Tohle je celá teze nového modelu na jednom místě. Osm sloupců
#
#     Vnitrni rotace koncentricka (210°/s)
#     Vnejsi rotace koncentricka (210°/s)
#     Vnitrni rotace excentricka (210°/s)
#     ... a totéž pro 300°/s
#
# jsou ve skutečnosti DVĚ metriky × dva režimy × dvě rychlosti. Jakmile
# jsou režim a rychlost pole a ne text v názvu, stačí dvě definice metrik
# místo osmi – a analytika (asymetrie, trend, srovnání s normou) funguje
# na všechny kombinace bez jediného ifu navíc.
#
# POZNÁMKA KE STRANĚ: původní formát stranu vůbec nerozlišoval. Proto se
# importuje side="" (neurčeno) a z historických dat NELZE spočítat
# asymetrii. Nová měření už stranu nesou.
# ---------------------------------------------------------------------------

LEGACY_COLUMN_MAP = {
    # sloupec: (protokol, metrika, strana, režim, rychlost, segment)
    "Vnitrni rotace koncentricka (210°/s)": ("iso_shoulder", "shoulder_ir_torque", "", "con", 210.0, ""),
    "Vnejsi rotace koncentricka (210°/s)":  ("iso_shoulder", "shoulder_er_torque", "", "con", 210.0, ""),
    "Vnitrni rotace excentricka (210°/s)":  ("iso_shoulder", "shoulder_ir_torque", "", "ecc", 210.0, ""),
    "Vnejsi rotace excentricka (210°/s)":   ("iso_shoulder", "shoulder_er_torque", "", "ecc", 210.0, ""),
    "Vnitrni rotace koncentricka (300°/s)": ("iso_shoulder", "shoulder_ir_torque", "", "con", 300.0, ""),
    "Vnejsi rotace koncentricka (300°/s)":  ("iso_shoulder", "shoulder_er_torque", "", "con", 300.0, ""),
    "Vnitrni rotace excentricka (300°/s)":  ("iso_shoulder", "shoulder_ir_torque", "", "ecc", 300.0, ""),
    "Vnejsi rotace excentricka (300°/s)":   ("iso_shoulder", "shoulder_er_torque", "", "ecc", 300.0, ""),

    "IR/ER (210°/s)": ("iso_shoulder", "ir_er_ratio", "", "", 210.0, ""),
    "IR/ER (300°/s)": ("iso_shoulder", "ir_er_ratio", "", "", 300.0, ""),

    "Sila uchopu":    ("grip", "grip_strength", "", "", None, ""),
    "Rychlost podani": ("serve", "serve_speed", "", "", None, ""),

    # Segmentální složení těla – segment a strana jsou kvalifikátory,
    # takže "Dominantni paze" a "Dominantni noha" sdílejí jednu metriku.
    "Dominantni paze":             ("bodycomp", "segment_mass", "D", "", None, "paze"),
    "Dominantni paze - beztukova": ("bodycomp", "segment_lean_mass", "D", "", None, "paze"),
    "Dominantni noha":             ("bodycomp", "segment_mass", "D", "", None, "noha"),
    "Dominantni noha - beztukova": ("bodycomp", "segment_lean_mass", "D", "", None, "noha"),
    "Trupova hmotnost":            ("bodycomp", "segment_mass", "", "", None, "trup"),
    # Překlep "betukovy" je v původních datech; mapujeme obě varianty.
    "Trup - betukovy":             ("bodycomp", "segment_lean_mass", "", "", None, "trup"),
    "Trup - beztukovy":            ("bodycomp", "segment_lean_mass", "", "", None, "trup"),

    "Beztukova hmota": ("bodycomp", "lean_mass", "", "", None, ""),
    "Telesny tuk":     ("bodycomp", "body_fat_pct", "", "", None, ""),
    "Hmotnost":        ("bodycomp", "body_mass", "", "", None, ""),
    "Vyska":           ("bodycomp", "height", "", "", None, ""),
}

# Sloupce, které nejsou měřením – popisují osobu nebo návštěvu.
LEGACY_IDENTITY_COLUMNS = ["Jmeno", "Prijmeni", "Narozen"]
LEGACY_META_COLUMNS = ["Identifikace", "Vek", "DatumMereni", "Pohlavi", "Sport"]


# ---------------------------------------------------------------------------
# PŘÍKLADY PRAVIDEL
#
# Pozor: prahy níže jsou ILUSTRATIVNÍ, aby bylo na čem ukázat, jak pravidla
# fungují. NEJSOU to ověřené klinické hodnoty a nemají u sebe citace.
#
# Před použitím na reálných sportovcích je potřeba u každého pravidla:
#   1. ověřit práh v literatuře nebo z vlastních dat,
#   2. připojit citace (rules.RuleArticle),
#   3. rozhodnout, pro který sport a populaci platí.
#
# Dokud se to nestane, nechte je neaktivní (is_active = False) – tak se
# zakládají.
# ---------------------------------------------------------------------------

EXAMPLE_RULES = [
    {
        "code": "ir_er_pomer",
        "name": "PŘÍKLAD: poměr IR/ER pod doporučenou hodnotou",
        "condition": {"metric": "ir_er_ratio", "op": "<", "value": 1.0,
                      "where": {"speed": 210}},
        "contraindication": {"load_restriction": True},
        "severity": "medium",
        "finding_template": (
            "Poměr vnitřní a vnější rotace ramene {value_txt} při {speed_txt} °/s "
            "je pod orientační hodnotou {threshold_txt}."
        ),
        "recommendation_template": (
            "Zvážit posílení zevních rotátorů ramene. Práh i postup je třeba "
            "ověřit proti literatuře pro daný sport."
        ),
    },
    {
        "code": "asymetrie",
        "name": "PŘÍKLAD: stranová asymetrie nad prahem",
        "condition": {"asymmetry": "*", "op": ">", "value": 10},
        "contraindication": {"load_restriction": True},
        "severity": "medium",
        "finding_template": (
            "{metric}: rozdíl mezi stranami {index_txt} % "
            "(levá {left_txt}, pravá {right_txt} {unit}), silnější je {silnejsi} "
            "strana. Překračuje orientační práh {threshold_txt} %."
        ),
        "recommendation_template": (
            "Zvážit jednostranné zatížení slabší strany a kontrolní měření."
        ),
    },
    {
        "code": "pokles_vysky_vyskoku",
        "name": "PŘÍKLAD: pokles výšky výskoku nad chybu měření",
        "condition": {"change": "cmj_height", "op": "<", "value": 0,
                      "require_mdc": True},
        "severity": "high",
        "finding_template": (
            "Výška výskoku klesla o {delta_txt} {unit} proti minulému měření "
            "(z {predchozi} na {value_txt}). Změna přesahuje nejmenší "
            "detekovatelnou změnu {mdc_txt} {unit}, nejde tedy o šum měření."
        ),
        "recommendation_template": (
            "Prověřit tréninkové zatížení a regeneraci, zvážit kontrolní měření."
        ),
    },
    {
        "code": "vo2max_pod_normou",
        "name": "PŘÍKLAD: VO2max pod normou",
        "condition": {"z": "vo2max", "op": "<", "value": -1.0},
        "severity": "low",
        "finding_template": (
            "VO2max {value_txt} {unit} odpovídá z-skóre {z} vůči normě "
            "(průměr {norma} {unit}, zdroj: {citace})."
        ),
        "recommendation_template": (
            "Zvážit zařazení rozvoje aerobní kapacity."
        ),
    },
    {
        "code": "pripravenost_cervena",
        "name": "PŘÍKLAD: semafor připravenosti červený",
        "condition": {"readiness": "*", "op": ">=", "value": 4},
        "contraindication": {},
        "severity": "medium",
        "finding_template": (
            "Semafor připravenosti je červený: {pocet} signálů ({signaly}); výkon se "
            "posuzuje proti {proti}."
        ),
        "recommendation_template": (
            "Dnes snížit objem a intenzitu zátěže, zaměřit se na regeneraci (spánek, příjem "
            "energie a tekutin) a připravenost ověřit dalším měřením. Prahy semaforu je "
            "třeba ověřit pro daný sport a skupinu."
        ),
    },
    {
        "code": "pripravenost_oranzova",
        "name": "PŘÍKLAD: semafor připravenosti oranžový",
        "condition": {"all": [{"readiness": "*", "op": ">=", "value": 2},
                              {"readiness": "*", "op": "<=", "value": 3}]},
        "contraindication": {},
        "severity": "low",
        "finding_template": "Semafor připravenosti je oranžový: {pocet} signály ({signaly}).",
        "recommendation_template": (
            "Zátěž podle plánu s průběžnou kontrolou; při dalším zhoršení ji snížit."
        ),
    },
]


# ---------------------------------------------------------------------------
# Profily importu z přístrojů: typ testu v exportu → protokol, sloupec → metrika.
#
# U ForceDecks se zadává souhrnný sloupec; varianty „(Left)“ a „(Right)“
# adaptér najde sám a uloží jako levou a pravou stranu. Třetí položka je
# násobek (hloubka protipohybu je v exportu záporná), nepovinná čtvrtá
# říká, zda importovat i strany (u časů rozdíl stran nic neříká).
# ---------------------------------------------------------------------------
IMPORT_PROFILES = [
    ("vald_forcedecks", "Countermovement Jump", "cmj", [
        ("Jump Height (Imp-Mom) [cm]", "cmj_height", 1),
        ("RSI-modified (Imp-Mom) [m/s]", "cmj_rsi_mod", 1),
        ("Concentric Peak Force [N]", "cmj_peak_force", 1),
        ("Peak Power / BM [W/kg]", "cmj_peak_power_bm", 1),
        ("Countermovement Depth [cm]", "cmj_depth", -1),
        ("Contraction Time [ms]", "cmj_contraction_time", 1),
        ("Eccentric Braking RFD [N/s]", "cmj_ecc_braking_rfd", 1),
        ("Peak Landing Force [N]", "cmj_landing_force", 1),
        ("Body Weight [kg]", "body_mass", 1),
    ]),
    ("vald_forcedecks", "Isometric Mid-Thigh Pull", "imtp", [
        ("Peak Vertical Force [N]", "imtp_peak_force", 1),
        ("Peak Vertical Force / BM [N/kg]", "imtp_peak_force_bm", 1),
        ("Force at 100ms [N]", "imtp_force_100", 1),
        ("Force at 200ms [N]", "imtp_force_200", 1),
        ("RFD - 100ms [N/s]", "imtp_rfd_100", 1),
        ("RFD - 200ms [N/s]", "imtp_rfd_200", 1),
        ("Start Time to Peak Force [s]", "imtp_time_to_peak", 1, False),
    ]),
    ("vald_forcedecks", "Squat Jump", "sj", [
        ("Jump Height (Imp-Mom) [cm]", "sj_height", 1),
        ("Peak Power / BM [W/kg]", "sj_peak_power_bm", 1),
    ]),
    ("vald_forcedecks", "Single Leg Stand", "sls", [
        ("Area of CoP Ellipse [mm sq]", "sls_cop_area", 1),
        ("Total Excursion [mm]", "sls_total_excursion", 1),
        ("Mean Velocity [mm/s]", "sls_mean_velocity", 1),
    ]),
    ("vald_humantrak", "Box Lift - Overhead", "box_lift", [
        ("Hip Flexion at Peak Knee Flexion During Lift[°]", "boxlift_hip_flex_lift", 1),
        ("Hip Flexion at Peak Knee Flexion During Lower[°]", "boxlift_hip_flex_lower", 1),
        ("Peak Knee Flexion During Lift[°]", "boxlift_knee_flex_lift", 1),
        ("Peak Knee Flexion During Lower[°]", "boxlift_knee_flex_lower", 1),
        ("Peak Shoulder Flexion During Place[°]", "boxlift_shoulder_flex", 1),
        ("Peak Trunk Extension[°]", "boxlift_trunk_ext", 1),
        ("Spinal Flexion at Peak Knee Flexion During Lift[°]", "boxlift_spine_flex_lift", 1),
        ("Spinal Flexion at Peak Knee Flexion During Lower[°]", "boxlift_spine_flex_lower", 1),
        ("Trunk Flexion at Peak Knee Flexion During Lift[°]", "boxlift_trunk_flex_lift", 1),
        ("Trunk Flexion at Peak Knee Flexion During Lower[°]", "boxlift_trunk_flex_lower", 1),
    ]),
]


# ---------------------------------------------------------------------------
# Doplňkové vlastnosti metrik. Zakládají se jen tam, kde zatím nic není –
# úpravy v administraci se nepřepisují.
#
# ods: role v systému Outcome–Driver–Strategy (co sportovec dokázal / co to
#      pohání / jak pohyb provedl).
# cv:  orientační horní mez rozptylu pokusů téhož dne (variační koeficient
#      v %). Vyšší rozptyl = pokus stojí za zopakování. Hodnoty jsou
#      výchozí nastavení laboratoře, ne normy – upravte podle zkušenosti.
# ---------------------------------------------------------------------------
# Kde se ukazatel ukáže na postavě (MetricDef.body_region). Jen ukazatele s místem
# na těle: končetiny měřené po stranách, rameno, předloktí, klouby z box liftu.
# Segmenty složení těla určuje segment (paže, noha, trup), ne tahle tabulka.
BODY_REGIONS = {
    "cmj_landing_force": "noha", "cmj_peak_force": "noha",
    "imtp_peak_force": "noha", "imtp_force_100": "noha", "imtp_force_200": "noha",
    "imtp_rfd_100": "noha", "imtp_rfd_200": "noha",
    "sls_cop_area": "noha", "sls_mean_velocity": "noha", "sls_total_excursion": "noha",
    "grip_strength": "predlokti",
    "shoulder_ir_torque": "rameno", "shoulder_er_torque": "rameno", "ir_er_ratio": "rameno",
    "boxlift_shoulder_flex": "rameno",
    "boxlift_hip_flex_lift": "kycel", "boxlift_hip_flex_lower": "kycel",
    "boxlift_knee_flex_lift": "koleno", "boxlift_knee_flex_lower": "koleno",
    "boxlift_spine_flex_lift": "zada", "boxlift_spine_flex_lower": "zada",
    "boxlift_trunk_ext": "zada", "boxlift_trunk_flex_lift": "zada",
    "boxlift_trunk_flex_lower": "zada",
}

METRIC_EXTRAS = {
    "cmj_height": {"ods": "vysledek", "cv": 10},
    "cmj_rsi_mod": {"ods": "vysledek", "cv": 10},
    "cmj_peak_force": {"ods": "pricina", "cv": 10},
    "cmj_peak_power_bm": {"ods": "pricina", "cv": 10},
    "cmj_ecc_braking_rfd": {"ods": "pricina"},
    "cmj_depth": {"ods": "strategie"},
    "cmj_contraction_time": {"ods": "strategie"},
    "imtp_peak_force": {"cv": 10},
    # rule: hodnota dne z pokusů – u sprintu a stisku se bere nejlepší pokus
    "grip_strength": {"rule": "nejlepsi"},
    "serve_speed": {"rule": "nejlepsi"},
    "sprint_5m": {"rule": "nejlepsi"},
    "sprint_10m": {"rule": "nejlepsi"},
    "sprint_30m": {"rule": "nejlepsi"},
}


# Dotazníky, které vyplňuje sportovec: RPE po testu a ranní připravenost
# k testovacímu dni (semafor). Další se přidají v Nastavení → Dotazníky.
# U otázky může být „signal“ (operátor, práh, slovy) – odpověď za prahem
# je jeden signál semaforu připravenosti.
QUESTIONNAIRES = [
    {
        "code": "rpe",
        "name": "RPE – vnímané úsilí (CR-10)",
        "description": "Vyberte číslo, které nejlépe odpovídá celkovému úsilí.",
        "questions": [
            {
                "code": "rpe", "text": "Jak náročné to pro vás bylo?",
                "min": 0, "max": 10,
                # Borgova škála CR-10 v úpravě Fostera (session RPE).
                "anchors": {"0": "klid", "1": "velmi, velmi lehké", "2": "lehké",
                            "3": "středně těžké", "4": "poněkud těžké", "5": "těžké",
                            "7": "velmi těžké", "10": "maximální"},
            },
        ],
    },
    {
        "code": "ranni",
        "name": "Ranní připravenost",
        "description": "Vyplňte ráno před testováním nebo tréninkem. Odpovídejte podle "
                       "toho, jak se cítíte právě teď.",
        "questions": [
            {
                "code": "spanek_h", "kind": "number", "unit": "h",
                "text": "Kolik hodin jste dnes v noci spali?",
                "help": "Přibližně, např. 7,5.",
                "signal": ("<", 6, "málo spánku"),
            },
            {
                # Karolinská škála ospalosti (Åkerstedt a Gillberg 1990), 1–9.
                "code": "kss", "text": "Jak ospalý/á se teď cítíte?", "min": 1, "max": 9,
                "anchors": {"1": "velmi bdělý/á", "3": "bdělý/á",
                            "5": "ani bdělý/á, ani ospalý/á",
                            "7": "ospalý/á, ale bez potíží zůstat vzhůru",
                            "9": "velmi ospalý/á, bojuji se spánkem"},
                "signal": (">=", 7, "ospalost"),
            },
            {
                "code": "unava", "text": "Jak velkou únavu teď cítíte?", "min": 0, "max": 10,
                "anchors": {"0": "žádná", "5": "střední", "10": "maximální"},
                "signal": (">=", 7, "únava"),
            },
            {
                "code": "bolest_svalu", "text": "Jak velkou bolest svalů teď cítíte?",
                "min": 1, "max": 5,
                "anchors": {"1": "žádná", "2": "mírná", "3": "střední", "4": "silná",
                            "5": "velmi silná"},
                "signal": (">=", 4, "bolest svalů"),
            },
        ],
    },
]


# Články k odvozeným ukazatelům. Zakládají se jako NAVRŽENÉ – do zprávy se
# dostanou až po schválení člověkem (Katalog → Články). „metriky“ = témata:
# po schválení je model dostane u každého, komu se DSI měřilo.
SEED_ARTICLES = [
    {
        "doi": "10.3390/sports5040072", "pmid": "29910432", "year": 2017,
        "title": "Influence of Dynamic Strength Index on Countermovement Jump Force-, "
                 "Power-, Velocity-, and Displacement-Time Curves",
        "authors": "McMahon JJ, Jones PA, Dos'Santos T, Comfort P",
        "journal": "Sports (Basel)", "evidence_level": "cross",
        "population_sex": "M", "population_level": "univerzitní sportovci",
        "sample_size": 53,
        "metriky": ["dsi"],
        "key_finding": "Nízké DSI (0,55) × vysoké (0,92): nízké DSI mělo vyšší sílu v IMTP, "
                        "ale větší brzdný impulz v CMJ. Podporuje balistický trénink při "
                        "nízkém a silový při vysokém DSI.",
    },
    {
        "doi": "10.3390/sports6040176", "pmid": "30572561", "year": 2018,
        "title": "Changes in Dynamic Strength Index in Response to Strength Training",
        "authors": "Comfort P, Thomas C, Dos'Santos T, Suchomel TJ, Jones PA, McMahon JJ",
        "journal": "Sports (Basel)", "evidence_level": "cohort",
        "population_sex": "B", "population_level": "univerzitní sportovci",
        "sample_size": 24,
        "metriky": ["dsi"],
        "key_finding": "Čtyři týdny silového tréninku snížily DSI u sportovců s vysokým DSI "
                        "(0,85 → 0,74), u nízkého DSI beze změny.",
        "limitations": "Malý vzorek, krátká intervence (4 týdny).",
    },
    {
        "doi": "10.1123/ijspp.2017-0255", "pmid": "28714767", "year": 2018,
        "title": "Comparison of Methods of Calculating Dynamic Strength Index",
        "authors": "Comfort P, Thomas C, Dos'Santos T, Jones PA, Suchomel TJ, McMahon JJ",
        "journal": "Int J Sports Physiol Perform", "evidence_level": "cross",
        "population_sex": "M", "population_age_min": 16, "population_age_max": 18,
        "population_level": "mládež – fotbal, ragby", "sample_size": 27,
        "metriky": ["dsi"],
        "key_finding": "DSI z CMJ je spolehlivější než ze squat jumpu (CV 3,8–4,6 %).",
    },
]

DSI_RULES = [
    {
        "code": "dsi_nizky",
        "name": "DSI nízký – prostor pro balistický trénink",
        "condition": {"metric": "dsi", "op": "<", "value": 0.60},
        "contraindication": {"load_restriction": True},
        "severity": "low",
        "finding_template": (
            "Dynamic Strength Index {value_txt} je pod orientační hranicí {threshold_txt}: "
            "sportovec v dynamickém pohybu využije jen menší část své maximální síly."
        ),
        "recommendation_template": (
            "Zvážit důraz na balistický a rychlostně-silový trénink (skoky, odhody, "
            "vzpěračské varianty); maximální síla je vůči projevu v pohybu dostatečná."
        ),
        "articles": ["10.3390/sports5040072", "10.1123/ijspp.2017-0255"],
    },
    {
        "code": "dsi_vysoky",
        "name": "DSI vysoký – prostor pro rozvoj maximální síly",
        "condition": {"metric": "dsi", "op": ">", "value": 0.80},
        "contraindication": {"load_restriction": True},
        "severity": "low",
        "finding_template": (
            "Dynamic Strength Index {value_txt} je nad orientační hranicí {threshold_txt}: "
            "sportovec v dynamickém pohybu využívá velkou část své maximální síly."
        ),
        "recommendation_template": (
            "Zvážit důraz na rozvoj maximální síly (těžký silový trénink); v dynamickém "
            "projevu je sportovec vůči své maximální síle dobře využitý."
        ),
        "articles": ["10.3390/sports5040072", "10.3390/sports6040176"],
    },
]


# Schopnosti (pohybové kvality), které testy měří: (kód, název, věta pro klienta, ukazatele,
# které se u schopnosti nabídnou při zakládání nároku sportu). Které schopnosti který sport
# potřebuje a jak moc, říkají nároky sportu – ty jsou know-how pracoviště a tady nejsou.
ABILITIES = [
    ("max-sila", "Maximální síla",
     "Kolik síly dokážete vyvinout, když na rychlosti nezáleží – základ pro všechny rychlé "
     "a silové pohyby.",
     ["imtp_peak_force_bm", "imtp_peak_force"]),
    ("vybusna-sila", "Výbušná síla nohou",
     "Jak rychle a silně se dokážete odrazit – rozhoduje o výskoku, startu a prvních krocích.",
     ["cmj_height", "cmj_peak_power_bm", "sj_height"]),
    ("odrazova-pruznost", "Odrazová pružnost",
     "Jak dobře svaly a šlachy využijí protipohyb – rychlé odrazy, změny směru a doskoky.",
     ["cmj_rsi_mod", "eur"]),
    ("vyuziti-sily", "Využití síly v rychlém pohybu",
     "Jak velkou část své maximální síly dokážete použít v rychlém pohybu.",
     ["dsi"]),
    ("rychlost", "Zrychlení a rychlost",
     "Jak rychle se rozběhnete na krátkou vzdálenost.",
     ["sprint_5m", "sprint_10m", "sprint_30m"]),
    ("vytrvalost", "Vytrvalost",
     "Jak dobře tělo dodává a využívá kyslík – jak dlouho vydržíte vysoké tempo a jak rychle "
     "se mezi zátěžemi zotavíte.",
     ["vo2max", "vt2_power"]),
    ("anaerobni-vykon", "Krátkodobý maximální výkon",
     "Maximální práce v řádu sekund až desítek sekund a schopnost ji opakovat.",
     ["wingate_pmax_th", "wingate_work_th", "wingate_fatigue_index"]),
    ("rameno", "Síla a vyváženost ramene",
     "Síla svalů, které ramenem otáčejí, a jejich vzájemný poměr – výkon úderu nebo hodu "
     "a ochrana ramene.",
     ["shoulder_ir_torque", "shoulder_er_torque", "ir_er_ratio"]),
    ("stisk", "Síla stisku",
     "Síla ruky a předloktí – držení náčiní a přenos síly do něj.",
     ["grip_strength"]),
    ("stabilita", "Rovnováha a stabilita",
     "Jak klidně a jistě stojíte na jedné noze – základ pro změny směru a doskoky.",
     ["sls_cop_area", "sls_mean_velocity"]),
    ("slozeni-tela", "Složení těla",
     "Poměr svalové hmoty a tuku.",
     ["body_fat_pct", "lean_mass"]),
    ("specificky-vykon", "Výkon v testu blízkém sportu",
     "Výsledek testu, který napodobuje výkon přímo ve sportu (úder, hod, podání, čas).",
     ["serve_speed", "cas_vykonu"]),
]


# ---------------------------------------------------------------------------
# Co číslo znamená – návrh věty pro klienta (otázka 1 na stránce výsledku,
# docs/metodika.md). Věta se jen nabídne: do zprávy jde, až ji metodik
# potvrdí nebo přepíše. Bez čísel, hodnocení a slibů.
# ---------------------------------------------------------------------------

CLIENT_SENTENCES = {
    "cmj_height": "Jak vysoko vyskočíte z pohupu. Ukazuje výbušnou sílu nohou.",
    "sj_height": "Jak vysoko vyskočíte z podřepu bez pohupu. Ukazuje sílu nohou bez pomoci "
                 "pružnosti svalů a šlach.",
    "cmj_peak_power_bm": "Výkon při výskoku přepočtený na kilogram hmotnosti. Ukazuje, jak "
                         "rychle umíte použít sílu nohou.",
    "sj_peak_power_bm": "Výkon při výskoku z podřepu přepočtený na kilogram hmotnosti. Ukazuje, "
                        "jak rychle umíte použít sílu nohou.",
    "cmj_rsi_mod": "Poměr výšky výskoku a času, který na odraz potřebujete. Ukazuje, jak rychle "
                   "se dokážete odrazit.",
    "imtp_peak_force": "Největší síla, jakou vyvinete tahem proti pevné ose. Ukazuje maximální "
                       "sílu, hlavně nohou a zad.",
    "imtp_peak_force_bm": "Největší síla v tahu přepočtená na kilogram hmotnosti, takže jde "
                          "srovnat i různě těžké lidi.",
    "dsi": "Poměr síly při výskoku k vaší maximální síle. Napovídá, jestli teď víc pomůže "
           "silový, nebo rychlostní trénink.",
    "eur": "Poměr výskoku s pohupem a bez něj. Ukazuje, jak dobře využijete pružnost svalů "
           "a šlach.",
    "sls_cop_area": "Jak velkou plochu opíše vaše těžiště při stoji na jedné noze. Menší plocha "
                    "znamená klidnější stoj.",
    "sls_total_excursion": "Jak dlouhou dráhu opíše vaše těžiště při stoji na jedné noze. "
                           "Kratší dráha znamená klidnější stoj.",
    "sls_mean_velocity": "Jak rychle se při stoji na jedné noze vyrovnáváte. Pomalejší pohyb "
                         "znamená klidnější stoj.",
    "grip_strength": "Jak silně stisknete ruku. Souvisí s celkovou silou těla.",
    "shoulder_ir_torque": "Síla, kterou rameno vytáčí paži dovnitř, třeba při hodu nebo podání.",
    "shoulder_er_torque": "Síla, kterou rameno vytáčí paži ven. Tyto svaly paži brzdí a chrání "
                          "rameno při hodu a podání.",
    "ir_er_ratio": "Poměr síly svalů, které vytáčejí paži dovnitř a ven. Ukazuje, jestli je síla "
                   "kolem ramene vyvážená.",
    "body_mass": "Vaše hmotnost v den měření. Sama nic nehodnotí, přepočítávají se podle ní "
                 "další výsledky.",
    "body_fat_pct": "Jaká část vaší hmotnosti připadá na tuk.",
    "lean_mass": "Kolik vážíte bez tuku. Jsou to hlavně svaly, kosti a voda.",
    "sprint_30m": "Jak rychle zvládnete krátký sprint. Ukazuje zrychlení a rychlost.",
    "sprint_10m": "Jak rychle zvládnete první metry sprintu. Ukazuje start a zrychlení.",
    "sprint_5m": "Jak rychle vyrazíte ze startu. Ukazuje schopnost rychle se rozeběhnout.",
    "serve_speed": "Jak rychle letí míč po vašem podání.",
    "boxlift_spine_flex_lift": "Jak moc se vám ohne páteř při zvedání břemene. Menší ohnutí "
                               "znamená, že víc práce odvedou nohy.",
    "vo2max": "Kolik kyslíku dokáže vaše tělo využít při největší námaze. Je to hlavní ukazatel "
              "vytrvalosti.",
    "hr_max": "Nejvyšší tep, kterého jste v testu dosáhli. Vychází z něj nastavení tréninku.",
    "max_speed": "Nejvyšší rychlost, kterou jste v testu udrželi.",
    "max_power": "Nejvyšší výkon, který jste v testu udrželi.",
    "vt1_speed": "Rychlost, do které zvládnete běžet dlouho a v klidu mluvit.",
    "vt2_speed": "Rychlost, nad kterou už tempo dlouho neudržíte.",
    "vt1_power": "Výkon, do kterého zvládnete šlapat dlouho a v klidu mluvit.",
    "vt2_power": "Výkon, nad kterým už tempo dlouho neudržíte.",
    "vt1_hr": "Tep, do kterého zvládnete cvičit dlouho a v klidu mluvit.",
    "vt2_hr": "Tep, nad kterým už tempo dlouho neudržíte.",
    "lt1_speed": "Rychlost, do které zvládnete běžet dlouho bez větší únavy.",
    "lt2_speed": "Rychlost, nad kterou se začnete rychle unavovat.",
    "lt1_power": "Výkon, do kterého zvládnete šlapat dlouho bez větší únavy.",
    "lt2_power": "Výkon, nad kterým se začnete rychle unavovat.",
    "lt1_hr": "Tep, do kterého zvládnete cvičit dlouho bez větší únavy.",
    "lt2_hr": "Tep, nad kterým se začnete rychle unavovat.",
    "lactate_max": "Kolik laktátu měla krev po největší námaze. Ukazuje, jak naplno svaly "
                   "pracovaly.",
    "wingate_pmax_th": "Nejvyšší výkon v krátkém šlapání naplno, přepočtený na kilogram "
                       "hmotnosti. Ukazuje, jak rychle umíte použít sílu.",
    "wingate_work_th": "Kolik práce odvedete v krátkém šlapání naplno na kilogram hmotnosti. "
                       "Ukazuje, jak dlouho vysoký výkon udržíte.",
    "wingate_fatigue_index": "O kolik výkon během krátkého šlapání naplno klesne. Menší pokles "
                             "znamená, že vysoký výkon udržíte déle.",
}
