"""
Tréninkové zóny ve zprávě (blok „Tréninkové zóny“): prahy, zóny a laktátová křivka z testů
dne, které zóny počítají (apps/analytics/zone_data.py). Data jsou čistý JSON, takže je vydaná
zpráva uloží do snímku – pozdější změna nastavení zón ji nezmění.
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
    return {
        "test": data["protocol"].name,
        "zatizeni": data["load_label"], "jednotka": data["unit"], "rychlost": data["speed"],
        "prahy": data["thresholds"], "laktat": lactate,
        "metody": data["lt_methods"] if lactate else {},
        "zdroje_metod": data["lt_sources"] if lactate else {},
        "poznamky": [n for n in data["lactate"].notes if n.startswith(READER_NOTES)],
        "zony": data["zones"], "zony_podle": data["zones_from_text"],
        "poznamka": data["zones_note"], "zdroj": data["source"] if data["zones"] else "",
        "chybi": "" if data["zones"] else data["zones_missing"],
        "graf": str(svg.lactate_svg(chart(data))) if lactate else "",
    }


def chart(data: dict) -> dict:
    """Podklad grafu laktátové křivky (apps/reports/svg.py: lactate_svg)."""
    marks = []
    for kind, source in (("vt", data["vt"]), ("lt", data["lt"])):
        for key, label in (("prah1", "1"), ("prah2", "2")):
            point = source.get(key)
            if point is not None and point.load is not None:
                marks.append({"nazev": f"{kind.upper()}{label}", "zatizeni": point.load,
                              "typ": kind})
    return {
        "stupne": z.series(data["stages"], "lactate"),
        "krivka": data["lactate"].curve,
        "prahy": marks,
        "pasma": data["zone_bounds"],
        "jednotka": data["unit"], "nazev_zatizeni": data["load_label"],
        "desetinna": z.LOADS[data["load"]]["decimals"],
    }


def facts(items: list[dict]) -> list[dict]:
    """Prahy a zóny pro jazykový model – čísla přesně tak, jak je ukazuje zpráva."""
    out = []
    for entry in items:
        unit = entry["jednotka"]
        fact = {
            "test": entry["test"],
            "prahy": [{"prah": t["nazev"], entry["zatizeni"]: t["zatizeni"],
                       **({"tempo_min_km": t["tempo"]} if t["tempo"] else {}),
                       "tep": t["tep"], **({"laktat_mmol_l": t["laktat"]} if t["laktat"] else {})}
                      for t in entry["prahy"]],
        }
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
