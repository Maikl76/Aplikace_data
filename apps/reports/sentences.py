"""
Klíčový výsledek ve větách (docs/metodika.md).

Metodik u výsledku odpovídá na čtyři otázky a každá odpověď je ve zprávě jedna věta:

1. co to číslo znamená (popis pro klienta),
2. je to hodně, nebo málo (všechna zvolená srovnání – článek, vlastní hodnoty, naši klienti),
3. je změna skutečná (chyba měření),
4. na co upozornit a co doporučit – to jsou části zprávy Nálezy a Doporučení.

Věty 1–3 stojí nad tabulkou testu (blok Výsledky testů, volba „Výsledky ve větách“) a na
kartě výsledku v portálu. Tytéž funkce skládají ukázku zprávy při nastavování výsledku
(apps/catalog/result_views.py), takže metodik vidí přesně to, co klient dostane.

„Běžné rozmezí“ je prostřední polovina srovnávací skupiny (25.–75. percentil) – stejné
hranice, podle kterých se určuje postavení (apps/reports/sport_profile.py).
"""

from __future__ import annotations

from apps.analytics.charts import cz
from apps.catalog.models import Direction
from apps.catalog.thresholds import swc_value
from apps.core.cestina import maly_zacatek

LOW, HIGH = 25, 75
MIDDLE_SD = 0.6745                    # 25. a 75. percentil normálního rozdělení = ± 0,6745 SD
MAX_ROWS = 4                          # vět u jednoho testu (izokinetika má i osm kombinací)


def unit_of(metric) -> str:
    return "" if metric.unit in ("", "-") else f" {metric.unit}"


# --- 2. je to hodně, nebo málo -------------------------------------------------------------------

def group_phrase(norm) -> str:
    """
    Pro koho norma platí, za slovo „pro“: „ženy 18–30 let, tenis“, „skupinu 15–19 let“.
    Režim a rychlost věta neopakuje – stojí u hodnoty, ke které patří.
    """
    who = ({"F": "dívky", "M": "chlapce"} if norm.is_youth
           else {"F": "ženy", "M": "muže"}).get(norm.sex, "")
    rest = []
    if norm.sport_id:
        rest.append(maly_zacatek(norm.sport.name))
    if norm.level:
        rest.append(norm.get_level_display().lower())
    if norm.side:
        rest.append(norm.get_side_display().lower() + " strana")
    if norm.has_mass:
        rest.append(norm.mass_label)
    if not who and not norm.age_label and not rest:
        return "srovnávací skupinu"
    head = " ".join(filter(None, [who or "skupinu", norm.age_label]))
    if not rest:
        return head
    return head + (" " if head == "skupinu" else ", ") + ", ".join(rest)


def _value_at(points, wanted: float) -> float | None:
    """Hodnota v daném percentilu mezi těmi, které zdroj uvádí (lineárně); mimo ně None."""
    for (p1, v1), (p2, v2) in zip(points, points[1:], strict=False):
        if p1 <= wanted <= p2:
            return v1 + (v2 - v1) * (wanted - p1) / (p2 - p1)
    return None


def middle_half(item) -> tuple[float, float] | None:
    """Prostřední polovina srovnávací skupiny (25.–75. percentil), když ji norma dovolí určit."""
    if item.get("norm_pct") is not None:
        points = item["norm_pct"].percentile_points()
        low, high = _value_at(points, LOW), _value_at(points, HIGH)
        if low is not None and high is not None:
            return low, high
        if item.get("norm") is None:
            return None
    norm = item.get("norm")
    if norm is None:
        return None
    return norm.mean - MIDDLE_SD * norm.sd, norm.mean + MIDDLE_SD * norm.sd


def _where(metric, place: int) -> str:
    """Slovy, kde hodnota proti běžnému rozmezí leží: place −1 pod, 0 uvnitř, 1 nad."""
    if place == 0:
        return "v běžném rozmezí"
    if metric.direction == Direction.LOWER:
        return "lepší než běžné rozmezí" if place < 0 else "horší než běžné rozmezí"
    return "pod běžným rozmezím" if place < 0 else "nad běžným rozmezím"


def _first_upper(text: str) -> str:
    return text[:1].upper() + text[1:]


def comparison(row, item) -> str:
    """Jedno srovnání jednou větou – „V běžném rozmezí pro ženy 18–30 let (28,2–34,2 cm).“"""
    from .block_data import percentile_of
    from .results import LAB, OWN

    metric, value = row["metric"], row["value"]
    unit, d = unit_of(metric), metric.decimals
    if item["kind"] == OWN:
        band = item["own"]
        shown = round(value, d)
        place = 1 if shown > round(band.p75, d) else -1 if shown < round(band.p25, d) else 0
        group = band.group_text.replace(" · ", ", ")
        return (f"Mezi našimi klienty {_where(metric, place)} "
                f"({group}; {band.range_txt}{unit}, n = {band.n}).")
    found = percentile_of({"value": value, "norm": item["norm"], "norm_pct": item["norm_pct"]})
    if found is None:
        return ""
    place = -1 if found[0] < LOW else 1 if found[0] > HIGH else 0
    norm = item["norm_pct"] or item["norm"]
    text = f"{_where(metric, place)} pro {group_phrase(norm)}"
    if (span := middle_half(item)) is not None:
        text += f" ({cz(span[0], d)}–{cz(span[1], d)}{unit})"
    if item["kind"] == LAB:
        return f"Podle hodnot naší laboratoře {text}."
    return _first_upper(text) + "."


def comparisons(row) -> list[str]:
    return [text for item in row.get("comparisons") or () if (text := comparison(row, item))]


# --- 3. je změna skutečná ------------------------------------------------------------------------

LAST = "Proti minulému měření"


def change(row, *, since: str = LAST) -> str:
    """
    Změna proti minulému měření jednou větou; bez minulého měření, že je první. ``since`` =
    s čím jiným se srovnává (souhrn za období: s prvním měřením v něm).
    """
    metric, kind = row["metric"], row.get("verdict_kind") or ""
    if not row.get("delta_txt"):
        return ("První měření, změna bude vidět příště." if since == LAST else
                "V období je jediné měření.")
    unit, d = unit_of(metric), metric.decimals
    delta = row["delta_txt"]
    size = delta.lstrip("+−") + unit
    limit = getattr(row.get("mdc"), "value", row.get("mdc"))
    limit = f"chyba měření {cz(limit, d)}{unit}" if limit is not None else "chyba měření"
    if round(_number(delta), d) == 0:
        return "Stejně jako minule." if since == LAST else f"{since} beze změny."
    if kind == "noise":
        return f"{since} bez skutečné změny (rozdíl {size} je menší než {limit})."
    if kind in ("better", "worse", "shift"):
        word = {"better": "skutečné zlepšení", "worse": "skutečné zhoršení",
                "shift": "skutečná změna"}[kind]
        amount = size if kind != "shift" else f"{delta}{unit}"
        text = f"{since} {word} o {amount} (víc než {limit})."
        if (swc := swc_value(row.get("swc"))) is not None:
            text += (" Změna je i prakticky významná." if abs(_number(delta)) >= swc
                     else " Prakticky je ale malá.")
        return text
    text = f"{since} o {size} {'více' if delta.startswith('+') else 'méně'}."
    if kind == "unknown":
        text += " Jestli je to skutečná změna, zatím nejde říct."
    return text


def _number(text: str) -> float:
    return float(text.replace("−", "-").replace("+", "").replace(",", "."))


# --- věty ke zprávě ------------------------------------------------------------------------------

def attach(blocks, texts) -> None:
    """
    Doplní klíčovým řádkům výsledků věty: ``sentences`` = {„vyznam“ (položka popisu pro
    klienta i s klíčem pro úpravu ve zprávě), „srovnani“, „zmena“}. ``texts`` = popisy pro
    klienta (services._metric_texts) – u lékaře prázdné, věta o významu pak není.
    """
    meaning = {getattr(t, "key", ""): t for t in texts}
    for block in blocks:
        shown, told = 0, set()
        for row in block["rows"]:
            row["sentences"] = None
            if not row.get("is_primary") or shown >= MAX_ROWS:
                continue
            shown += 1
            code = row["metric"].code
            row["sentences"] = {
                "vyznam": meaning.get(code) if code not in told else None,
                "srovnani": comparisons(row), "zmena": change(row)}
            told.add(code)


def of(row, *, meaning: str = "") -> list[str]:
    """Věty 1–3 za sebou (ukázka při nastavování výsledku); prázdné se vynechají."""
    return [t for t in [meaning.strip(), *comparisons(row), change(row)] if t]
