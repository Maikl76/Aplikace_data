"""
Tréninkové zóny ve zprávě (blok „Tréninkové zóny“): prahy, zóny a graf průběhu testu
(laktát, okysličení svalu SmO2) z testů dne, které zóny počítají
(apps/analytics/zone_data.py). Data jsou čistý JSON, takže je vydaná zpráva uloží do snímku
– pozdější změna nastavení zón ji nezmění.
"""

from __future__ import annotations

from apps.analytics import zone_data
from apps.analytics import zones as z

from . import svg

# poznámky výpočtu, které patří i čtenáři zprávy (proč práh chybí); ostatní jsou pro laboratoř
READER_NOTES = ("Práh 1 (LT1)", "Práh 2 (LT2)")


def for_session(session, *, refresh: bool = True) -> list[dict]:
    """Zóny testů dne pro zprávu. ``refresh`` = nejdřív prahy podle dnešní metody testu."""
    if session is None:
        return []
    if refresh:
        zone_data.refresh_session(session)
    return [item(data) for data in zone_data.session_zones(session)]


def item(data: dict) -> dict:
    lactate = data["has_lactate"]
    drawing = chart(data)
    return {
        "test": data["protocol"].name, "kod": data["protocol"].code,
        "zatizeni": data["load_label"], "jednotka": data["unit"], "rychlost": data["speed"],
        "prahy": data["thresholds"], "laktat": lactate,
        "metody": data["lt_methods"] if lactate else {},
        "zdroje_metod": data["lt_sources"] if lactate else {},
        "poznamky": [n for n in data["lactate"].notes if n.startswith(READER_NOTES)],
        "zony": data["zones"], "zony_podle": data["zones_from_text"],
        "poznamka": data["zones_note"], "zdroj": data["source"] if data["zones"] else "",
        "chybi": "" if data["zones"] else data["zones_missing"],
        # okysličení svalu (SmO2): sloupec u prahů, souhrn a panel v grafu
        "smo2": data["has_smo2"], "smo2_souhrn": data["smo2"],
        "graf": str(svg.stages_svg(drawing)) if drawing["panely"] else "",
        # úzká podoba pro telefon (živá verze v portálu)
        "graf_web": str(svg.stages_svg(drawing, compact=True)) if drawing["panely"] else "",
        "graf_popis": caption(drawing),
        # stupně čísly – tabulka ke grafu (každá hodnota grafu je i v textu)
        "stupne": data["stage_rows"] if drawing["panely"] else [],
    }


def chart(data: dict) -> dict:
    """
    Podklad grafu průběhu testu (apps/reports/svg.py: stages_svg): panel laktátu a panel
    okysličení svalu – každý jen s aspoň dvěma stupni, jinak není co spojit čarou.
    """
    marks = []
    for kind, source in (("vt", data["vt"]), ("lt", data["lt"])):
        for key, label in (("prah1", "1"), ("prah2", "2")):
            point = source.get(key)
            if point is not None and point.load is not None:
                marks.append({"nazev": f"{kind.upper()}{label}", "zatizeni": point.load,
                              "typ": kind})
    panels = []
    lactate = z.series(data["stages"], "lactate")
    if len(lactate) >= 2:
        panels.append({"klic": "laktat", "nazev": "Laktát", "jednotka": "mmol/l",
                       "body": lactate, "krivka": data["lactate"].curve, "barva": "series_1",
                       "od_nuly": True, "minimum": 4.5, "desetinna": 1})
    smo2 = z.series(data["stages"], "smo2")
    if len(smo2) >= 2:
        panels.append({"klic": "smo2", "nazev": "Okysličení svalu SmO2", "jednotka": "%",
                       "body": smo2, "barva": "series_2", "od_nuly": False,
                       "desetinna": 0 if all(float(v).is_integer() for _, v in smo2) else 1})
    return {
        "panely": panels,
        "prahy": marks,
        "pasma": data["zone_bounds"],
        "jednotka": data["unit"], "nazev_zatizeni": data["load_label"],
        "desetinna": z.LOADS[data["load"]]["decimals"],
    }


def caption(drawing: dict) -> str:
    """Věta pod graf: co je na něm vidět (podle toho, které panely a prahy má)."""
    keys = [panel["klic"] for panel in drawing["panely"]]
    if not keys:
        return ""
    what = {("laktat",): "Laktát", ("smo2",): "Okysličení svalu (SmO2)",
            ("laktat", "smo2"): "Laktát a okysličení svalu (SmO2)"}[tuple(keys)]
    out = f"{what} na stupních testu"
    if drawing["prahy"]:
        out += "; svislé čárkované čáry jsou prahy"
    if drawing["pasma"]:
        out += ", střídavé pruhy v pozadí zóny"
    return out + "."


def facts(items: list[dict]) -> list[dict]:
    """Prahy a zóny pro jazykový model – čísla přesně tak, jak je ukazuje zpráva."""
    out = []
    for entry in items:
        unit = entry["jednotka"]
        fact = {
            "test": entry["test"],
            "prahy": [{"prah": t["nazev"], entry["zatizeni"]: t["zatizeni"],
                       **({"tempo_min_km": t["tempo"]} if t["tempo"] else {}),
                       "tep": t["tep"], **({"laktat_mmol_l": t["laktat"]} if t["laktat"] else {}),
                       **({"smo2_procent": t["smo2"]} if t.get("smo2") else {})}
                      for t in entry["prahy"]],
        }
        if summary := entry.get("smo2_souhrn"):
            fact["okysliceni_svalu_smo2"] = {
                "na_prvnim_stupni": f"{summary['prvni']} % ({summary['prvni_zatizeni']})",
                "nejnizsi": f"{summary['nejnizsi']} % ({summary['nejnizsi_zatizeni']})"}
        if entry["zony"]:
            fact["zony_podle"] = entry["zony_podle"]
            fact["zony"] = [{"zona": f"{r['cislo']}. {r['nazev']}", "tep": r["tep"],
                             f"{entry['zatizeni']}_{unit}": r["zatizeni"],
                             **({"tempo_min_km": r["tempo"]} if r["tempo"] else {}),
                             **({"k_cemu": r["text"]} if r["text"] else {})}
                            for r in entry["zony"]]
        if entry["metody"]:
            fact["metody_laktatovych_prahu"] = entry["metody"]
        out.append(fact)
    return out
