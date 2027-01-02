"""
Data nových bloků zprávy. Všechno se počítá z kontextu zprávy (report_context)
a z dat klienta do dne měření – nic se neodhaduje navíc a nic nehodnotí po
svém: posouzení změn je to samé jako v tabulkách (proti MDC a SWC), nálezy
dávají pravidla. Blok bez dat vrátí None a ve zprávě se neukáže.
"""

from __future__ import annotations

import math
from datetime import timedelta

from apps.analytics.charts import cz
from apps.catalog.models import Direction
from apps.core.cestina import maly_zacatek

from . import results as results_module
from . import svg
from .removed import NOTHING, variant
from .sport_profile import combination


def _unit(metric) -> str:
    return "" if metric.unit in ("", "-") else f" {metric.unit}"


def _name(row) -> str:
    return row["metric"].name + (f" ({row['label']})" if row.get("label") else "")


def _primary_rows(context) -> list[dict]:
    """Klíčové ukazatele dne – jeden řádek na ukazatel a kombinaci (strana, režim…)."""
    return [r for block in context.get("results", []) for r in block["rows"] if r["is_primary"]]


def _date(day) -> str:
    return f"{day.day}. {day.month}. {day.year}"


# --- 3 hlavní zprávy ---------------------------------------------------------------

def highlights(report, context, volby) -> dict | None:
    """
    Nejdůležitější věci ze zprávy na začátek: skutečná zlepšení a zhoršení (nad MDC),
    nález z pravidel, splněný cíl, osobní maximum, stranový rozdíl nad tolerancí.
    Text skládá kód z týchž čísel jako tabulky – nic se nedomýšlí.
    """
    if getattr(report, "is_team", False):
        from . import team

        return team.highlights(context, volby.get("pocet", 3))
    if context.get("period") is not None:
        return _period_highlights(context, volby.get("pocet", 3))
    if context.get("session") is None:
        return None
    items = _day_highlights(context)
    if not items:
        if _day_highlights({**context, **(context.get("everything") or {})}):
            return None                 # co tu stálo, někdo vyřadil – stabilní výsledky nejsou
        items = [{"druh": "stabilni", "nadpis": "Výsledky jsou stabilní",
                  "text": "Změny klíčových ukazatelů jsou v pásmu chyby měření, nebo jde "
                          "o první měření."}]
    return {"items": items[:volby.get("pocet", 3)]}


def _day_highlights(context) -> list[dict]:
    """Co z testovacího dne stojí za vyzdvižení, od nejdůležitějšího; nic = prázdný seznam."""
    rows = _primary_rows(context)
    better = sorted((r for r in rows if r["verdict_kind"] == "better"),
                    key=lambda r: -_strength(r))
    worse = sorted((r for r in rows if r["verdict_kind"] == "worse"), key=lambda r: -_strength(r))
    serious = [f for f in context.get("findings", []) if f.severity in ("high", "medium")]
    mild = [f for f in context.get("findings", []) if f.severity not in ("high", "medium")]
    # závažná souvislost mezi metodikami (vlastní kapitola) – jedna mezi hlavní zprávy
    links = [c for c in context.get("connections") or []
             if c["zavaznost"] in ("high", "medium") and not c.get("potlaceno")]
    goals = [g for g in context.get("goals", []) if g.status == "reached"]
    bests = [r for r in context.get("long_term", [])
             if (b := r["compare"].get("best")) and b.get("is_current")]
    sides = [a for a in context.get("asymmetries", []) if a["exceeds_threshold"]]

    # každý ukazatel nejvýš jednou (zlepšení a zároveň maximum, nález a zhoršení téhož)
    items, mentioned = [], set()

    def fresh(code) -> bool:
        if code in mentioned:
            return False
        if code:
            mentioned.add(code)
        return True

    for f in serious[:1]:
        if fresh(_finding_metric(f)):
            items.append({"druh": "pozor", "nadpis": "Pozor", "text": f.text})
    for c in links[:1]:
        items.append({"druh": "pozor", "nadpis": "Souvislost mezi metodikami", "text": c["text"]})
    for r in better[:1]:
        if fresh(r["metric"].code):
            items.append(_change_item(r, "zlepseni", "Zlepšení"))
    for g in goals[:1]:
        if fresh(g.metric.code):
            items.append({"druh": "cil", "nadpis": f"Cíl splněn: {g.metric.name}",
                          "text": f"Aktuálně {g.current_txt}, cíl byl {g.target_txt}."})
    for r in bests:
        if fresh(r["metric"].code):
            items.append({"druh": "maximum", "nadpis": f"Osobní maximum: {r['metric'].name}",
                          "text": f"{r['value_txt']}{' ' + r['unit'] if r['unit'] else ''} – "
                                  "nejlepší dosud naměřená hodnota."})
            break
    for r in worse:
        if fresh(r["metric"].code):
            items.append(_change_item(r, "zhorseni", "Zhoršení"))
            break
    if sides:
        names = ", ".join(a["metric"].name.lower() for a in sides[:3])
        items.append({"druh": "pozor", "nadpis": "Stranový rozdíl nad tolerancí",
                      "text": f"{len(sides)}× nad ±{cz(context.get('asymmetry_threshold', 10), 0)} %: "
                              f"{names}."})
    for r in better[1:]:
        if fresh(r["metric"].code):
            items.append(_change_item(r, "zlepseni", "Zlepšení"))
    for f in mild[:1]:
        if fresh(_finding_metric(f)):
            items.append({"druh": "info", "nadpis": "Nález", "text": f.text})
    if not items:                       # ukazatel bez „lépe – hůře“ (hmotnost) se skutečně změnil
        items += [_change_item(r, "info", "Skutečná změna") for r in rows
                  if r["verdict_kind"] == "shift"][:1]
    return items


def _period_highlights(context, count: int) -> dict | None:
    """Hlavní zprávy souhrnu za období: skutečné změny od prvního k poslednímu měření a cíle."""
    items = _period_items(context)
    if not items:
        if _period_items({**context, **(context.get("everything") or {})}):
            return None
        items = [{"druh": "stabilni", "nadpis": "Výsledky za období jsou stabilní",
                  "text": "Změny klíčových ukazatelů od prvního k poslednímu měření v období "
                          "jsou v pásmu chyby měření, nebo je v období jen jedno měření."}]
    return {"items": items[:count]}


def _period_items(context) -> list[dict]:
    rows = context.get("overview") or []

    def strength(row) -> float:
        mdc = row.get("mdc")
        mdc = getattr(mdc, "value", mdc)
        return abs(row["delta"] or 0) / float(mdc) if mdc else 0.0

    better = sorted((r for r in rows if r["kind"] == "better"), key=lambda r: -strength(r))
    worse = sorted((r for r in rows if r["kind"] == "worse"), key=lambda r: -strength(r))
    goals = [g for g in context.get("goals", []) if g.status == "reached"]
    items, mentioned = [], set()

    def change(row, druh, label):
        unit = f" {row['unit']}" if row["unit"] else ""
        return {"druh": druh, "nadpis": f"{label} za období: {_name(row)}",
                "text": f"{row['first_txt']}{unit} ({_date(row['first_day'])}) → "
                        f"{row['last_txt']}{unit} ({_date(row['last_day'])}), změna "
                        f"{row['delta_txt']}{unit} – {row['verdict']}."}

    for row in better[:1]:
        mentioned.add(row["metric"].code)
        items.append(change(row, "zlepseni", "Zlepšení"))
    for g in goals[:1]:
        if g.metric.code not in mentioned:
            mentioned.add(g.metric.code)
            items.append({"druh": "cil", "nadpis": f"Cíl splněn: {g.metric.name}",
                          "text": f"Aktuálně {g.current_txt}, cíl byl {g.target_txt}."})
    for row in worse[:1]:
        if row["metric"].code not in mentioned:
            mentioned.add(row["metric"].code)
            items.append(change(row, "zhorseni", "Zhoršení"))
    for row in better[1:] + worse[1:]:
        if row["metric"].code not in mentioned:
            mentioned.add(row["metric"].code)
            items.append(change(row, "zlepseni" if row["kind"] == "better" else "zhorseni",
                                "Zlepšení" if row["kind"] == "better" else "Zhoršení"))
    if not items:
        items += [change(r, "info", "Skutečná změna") for r in rows if r["kind"] == "shift"][:1]
    return items


def _finding_metric(finding) -> str:
    """Ukazatel, o kterém nález je (podmínka pravidla); u snímku vydané zprávy neznámý."""
    rule = getattr(finding, "rule", None)
    condition = getattr(rule, "condition", None) or {}
    return condition.get("metric", "") if isinstance(condition, dict) else ""


def _strength(row) -> float:
    """Jak velká je změna proti MDC (bez MDC podle velikosti změny v procentech)."""
    try:
        delta = abs(float(row["delta_txt"].replace(",", ".").replace("−", "-").replace("+", "")))
    except (ValueError, AttributeError):
        return 0
    mdc = getattr(row.get("mdc"), "value", row.get("mdc"))   # Threshold, nebo číslo
    if mdc:
        return delta / float(mdc)
    return delta / abs(row["value"]) if row.get("value") else 0


def _change_item(row, druh, label) -> dict:
    unit = _unit(row["metric"])
    when = f" ({_date(row['previous_date'])})" if row.get("previous_date") else ""
    return {"druh": druh, "nadpis": f"{label}: {_name(row)}",
            "text": f"{row['value_txt']}{unit}; minule {row['previous_txt']}{unit}{when}, "
                    f"změna {row['delta_txt']}{unit} – {row['verdict']}."}


# --- krátká zpráva: co s tím, klíčové výsledky, tabulka hodnot, co příště ----------------

def what_to_do(report, context, volby) -> dict | None:
    """
    Co s tím: vybraná doporučení a vlastní text. Důvod (nález z pravidla) stojí u doporučení
    jen tehdy, když ho neříká text To hlavní – nic se neopakuje, ale ani neztratí. Stejně tu
    zůstane nález bez doporučení a doporučení nevydané kvůli zdravotnímu omezení.
    """
    from . import advice

    said = report.summary or ""
    items, reasons = [], set()
    for i in context.get("recommendation_items") or []:
        why = i.get("why") or ""
        reasons.add(why)
        items.append({"text": i["text"], "why": "" if why and why in said else why,
                      "druh": i.get("druh", "doporuceni"), "klic": i.get("key", ""),
                      "adjusted": i.get("adjusted", False)})
    items += [{"text": i["text"], "why": "", "druh": i["druh"], "klic": i["key"],
               "adjusted": i["adjusted"]} for i in advice.own_items(report)]
    notes = [{"text": f.text, "key": getattr(f, "adjust_key", ""),
              "adjusted": getattr(f, "adjusted", False)}
             for f in context.get("findings") or []
             if f.text not in said and f.text not in reasons]
    held = [{"text": f.text, "why": f.suppressed_reason, "key": getattr(f, "adjust_key", "")}
            for f in context.get("suppressed") or []]
    if not (items or notes or held):
        return None
    return {"items": items, "notes": notes, "held": held}


def short_rows(block) -> list[dict]:
    """
    Řádky testu do krátké zprávy: klíčové ukazatele; test, který žádný nemá, celý. Výsledek
    vyřazený ze zprávy svoje místo neuvolní – jiný se místo něj neukáže.
    """
    return [r for r in block["short"] if not r.get("removed")]


class _Reworded(str):
    """Popis ukazatele, který si pamatuje, že ho u zprávy někdo přepsal."""

    def __new__(cls, text, adjusted=False):
        obj = super().__new__(cls, text)
        obj.adjusted = adjusted
        return obj


SIDES = {"L": "levá", "R": "pravá"}
MIN_SPARK = 3                       # vývoj čárou až od tří měření


def _one_combination(rows, telling) -> list[dict]:
    """
    Ukazatel měřený ve víc režimech a rychlostech má jednu kartu: kombinaci, o které zpráva
    mluví, jinak první. Ostatní jsou v tabulce všech hodnot. Vybírá se i z vyřazených, aby
    se místo vyřazené karty neukázala jiná.
    """
    lead = next((r for r in rows if combination(r) in telling), rows[0])
    return [r for r in rows if combination(r) == combination(lead)]


def _change(row, *, side: str = "") -> dict:
    from . import sentences

    text = sentences.change(row)
    if side:
        text = f"{side.capitalize()}: {text[:1].lower()}{text[1:]}"
    return {"text": text, "kind": row.get("verdict_kind") or ""}


def _development(context, row) -> list[float]:
    """Hodnoty vývoje do minigrafu – až od tří měření (dvě řekne věta o změně)."""
    q = row["qualifiers"]
    points = (context.get("trend_points") or {}).get(
        (row["metric"].pk, q["side"], q["mode"], q["speed"], q["segment"])) or []
    return [value for _, value in points] if len(points) >= MIN_SPARK else []


def _compared(rows, bands: dict) -> list[str]:
    """Srovnání pro každou stranu, která ho má; stejné věty obou stran jen jednou."""
    from . import sentences

    told = {}
    for r in rows:
        side = r["qualifiers"]["side"]
        words = bands.get((*combination(r), side))
        told[SIDES.get(side, "")] = sentences.comparisons(r) or (
            [f"{words[:1].upper()}{words[1:]}."] if words else [])
    if len(rows) < 2 or len({tuple(texts) for texts in told.values()}) == 1:
        return next(iter(told.values()))
    return [f"{side.capitalize()}: {maly_zacatek(text)}"
            for side, texts in told.items() for text in texts]


def _card(context, rows, texts: dict, bands: dict) -> dict:
    """Jedna karta: ukazatel (a režim, rychlost…), jeho hodnota a strany, pokud se měřily zvlášť."""
    from apps.analytics.overview import sparkline

    main = next((r for r in rows if r["qualifiers"]["side"] in ("", "B")), None)
    sided = [r for r in rows if r["qualifiers"]["side"] in SIDES]
    lead = main or rows[0]
    metric, unit = lead["metric"], _unit(lead["metric"]).strip()
    label = results_module.qualifier_label({**lead["qualifiers"], "side": ""})
    if main is not None or len(sided) < 2:
        values = [{"side": "" if main is not None else SIDES.get(lead["qualifiers"]["side"], ""),
                   "text": lead["value_txt"]}]
        changes = [_change(lead)]
    else:
        values = [{"side": SIDES[r["qualifiers"]["side"]], "text": r["value_txt"]} for r in sided]
        real = [r for r in sided if r.get("verdict_kind") in ("better", "worse", "shift")]
        changes = ([_change(r, side=SIDES[r["qualifiers"]["side"]]) for r in real]
                   or [_change(lead)])
    # minigraf jen u jedné hodnoty – u dvou stran by nebylo poznat, která se vyvíjela
    course = _development(context, lead) if len(values) == 1 else []
    return {
        "name": metric.name + (f", {label}" if label else ""), "unit": unit, "values": values,
        "sides": (" · ".join(f"{SIDES[r['qualifiers']['side']]} {r['value_txt']}" for r in sided)
                  + (f" {unit}" if unit else "")) if main is not None and sided else "",
        "code": metric.code, "label": label, "variant": variant(lead["qualifiers"], side=False),
        "text": str(texts.get(metric.code, "")),
        "text_adjusted": getattr(texts.get(metric.code), "adjusted", False),
        "comparisons": _compared([lead] if len(values) == 1 else sided, bands),
        "own": lead.get("own") is not None, "changes": changes,
        "spark": sparkline(course), "spark_print": svg.spark_svg(course)}


def key_results(report, context, volby) -> dict | None:
    """Klíčové výsledky jako karty (po produktech, když jich den má víc); zbytek v tabulkách."""
    texts = {getattr(t, "key", ""): _Reworded(t[1], getattr(t, "adjusted", False))
             for t in context.get("metric_texts") or []}
    limit, chapters, count, told = volby.get("nejvys", 12), [], 0, set()
    # kde o postavení rozhodlo cílové pásmo sportu, řekne karta ono
    bands = {tuple(key): words
             for *key, words in (context.get("sport_profile") or {}).get("bands") or []}
    if context.get("period"):
        cards = _period_cards(context, texts, limit)
        return {"title": "Výsledky za období", "chapters": [{"kapitola": "", "items": cards}],
                "matrix": not _has_block(report, "obdobi_hodnoty")} if cards else None
    for block in context.get("results_all") or context.get("results") or []:
        groups: dict[tuple, list] = {}
        for row in block["short"]:
            groups.setdefault((row["metric"].pk, row["qualifiers"]["segment"]), []).append(row)
        for rows in groups.values():
            if count >= limit:
                break
            count += 1                        # počítá se i vyřazený, jiný místo něj nepřibude
            rows = [r for r in _one_combination(rows, block.get("telling") or ())
                    if not r.get("removed")]
            if not rows:
                continue
            code = rows[0]["metric"].code
            card = _card(context, rows, {} if code in told else texts, bands)
            card["run"] = block["run"].pk     # opravit číslo jde kliknutím ve zprávě
            card["anchor"] = f"{block['protocol'].code}|{code}|{card['label']}"
            told.add(code)                    # co ukazatel znamená, stačí říct jednou
            chapter = block.get("kapitola", "")
            if not chapters or chapters[-1]["kapitola"] != chapter:
                chapters.append({"kapitola": chapter, "items": []})
            chapters[-1]["items"].append(card)
    # karty někdo vyřadil: rozklikávací tabulka s ostatními hodnotami zůstane (jen na obrazovce)
    others = count and context.get("results")
    return {"title": "Co jsme naměřili", "chapters": chapters} if chapters or others else None


def _has_block(report, key: str) -> bool:
    """Má zpráva tuhle část, nebo ji někdo vyřadil? (Vyřazená se neukáže ani jinde.)"""
    from . import blocks

    return any(e["blok"] == key and blocks.is_decided(e) for e in blocks.composition_of(report))


def _period_cards(context, texts: dict, limit: int) -> list[dict]:
    """
    Karty souhrnu za období: poslední hodnota a věta, jak se od prvního měření změnila.
    Místa se počítají i s vyřazenými výsledky (``place``), jiný místo nich nepřibude.
    """
    from . import sentences

    def day(value) -> str:
        return f"{value.day}. {value.month}. {value.year}"

    out = []
    for row in context.get("overview") or []:
        if row.get("place", 0) >= limit:
            break
        changes = [{"text": sentences.change({**row, "verdict_kind": row["kind"]},
                                             since=f"Od prvního měření ({day(row['first_day'])})"),
                    "kind": row["kind"]}]
        if row["best_txt"] and row["best_day"] not in (row["last_day"], None):
            changes.append({"text": f"Nejlepší výsledek v období: {row['best_txt']}"
                                    f"{_unit(row['metric'])} ({day(row['best_day'])}).",
                            "kind": ""})
        out.append({"name": _name(row), "code": row["metric"].code,
                    "unit": _unit(row["metric"]).strip(),
                    "values": [{"side": "", "text": row["last_txt"]}],
                    "sides": f"naposledy {day(row['last_day'])}",
                    "text": str(texts.get(row["metric"].code, "")),
                    "text_adjusted": getattr(texts.get(row["metric"].code), "adjusted", False),
                    "anchor": f"{row['metric'].code}|{row.get('label') or ''}",
                    "comparisons": [], "own": False,
                    "changes": changes, "spark": "", "spark_print": "", "run": None})
    return out


def key_table(report, context, volby) -> dict | None:
    """Klíčové ukazatele v jedné tabulce i se stranami – pro trenéra."""
    rows = [{**r, "name": _name(r), "unit": _unit(r["metric"]).strip(), "run_pk": block["run"].pk,
             "anchor": f"{block['protocol'].code}|{r['metric'].code}|{r.get('label') or ''}"}
            for block in context.get("results") or [] for r in short_rows(block)]
    return {"rows": rows} if rows else None


def next_time(report, context, volby) -> dict | None:
    """Kdy přijít příště (plán klienta nebo balíčku pro sport) a kde klient najde své výsledky."""
    from apps.subjects import accounts, retest

    from .models import Audience

    day = context["session"].date if context.get("session") else report.period_to
    plan = retest.plan_for(report.subject)
    latest = plan.last_date is None or day is None or plan.last_date <= day
    planned = plan.planned if latest and plan.planned and plan.planned > day else None
    due = plan.due if latest and planned is None and plan.due and plan.due > day else None
    account = False
    if report.audience == Audience.ATHLETE:
        who = accounts.accounts_of(report.subject)
        account = bool(who["athlete"] or who["guardians"])
    if not (planned or due or account):
        return None
    return {"planned": planned, "due": due, "account": account}


# --- profil klienta ----------------------------------------------------------------

def _normal_percentile(z: float) -> float:
    return 50 * (1 + math.erf(z / math.sqrt(2)))


def percentile_of(row) -> tuple[float, str] | None:
    """
    Postavení hodnoty v percentilech normy: z percentilů, které zdroj uvádí
    (mezi nimi lineárně), jinak přibližně z průměru a SD. (percentil, zdroj).
    """
    value = row.get("value")
    if value is None:
        return None
    pct_norm = row.get("norm_pct")
    if pct_norm is not None:
        points = pct_norm.percentile_points()
        if points:
            if value <= points[0][1]:
                return max(1.0, float(points[0][0]) / 2), "percentily normy"
            if value >= points[-1][1]:
                return min(99.0, (points[-1][0] + 100) / 2), "percentily normy"
            for (p1, v1), (p2, v2) in zip(points, points[1:], strict=False):
                if v1 <= value <= v2 and v2 != v1:
                    return p1 + (p2 - p1) * (value - v1) / (v2 - v1), "percentily normy"
    norm = row.get("norm")
    if norm is not None and (z := norm.z_score(value)) is not None:
        return max(1.0, min(99.0, _normal_percentile(z))), "průměr ± SD normy (přibližně)"
    return None


def _better_outward(row, percentile: float) -> float | None:
    direction = row["metric"].direction
    if direction == Direction.HIGHER:
        return percentile
    if direction == Direction.LOWER:
        return 100 - percentile
    return None                                  # bez žádoucího směru do profilu nepatří


def profile_axes(rows, *, against="norma", report=None, context=None) -> list[dict]:
    axes = []
    index = _reference_index(report) if against == "skupina" else None
    for row in rows:
        if row["qualifiers"].get("side") not in ("", "B", None):
            continue
        if against == "skupina":
            if index is None:
                return []
            band = index.band_for(report.subject, row["metric"], row["qualifiers"],
                                  day=context["session"].date)
            if band is None:
                continue
            pct = _quartile_mid(band, row["value"])
            source = f"skupina {band.group_text}, n = {band.n}"
            position = f"{int(pct // 25) + 1}. čtvrtina skupiny"
        else:
            found = percentile_of(row)
            if found is None:
                continue
            pct, source = found
            position = (f"{'≈ ' if 'přibližně' in source else ''}P{round(pct)}")
        shown = _better_outward(row, pct)
        if shown is None:
            continue
        axes.append({"label": row["metric"].name, "value": round(shown, 1), "raw": round(pct, 1),
                     "value_txt": f"{row['value_txt']}{_unit(row['metric'])}",
                     "source": source, "position": position, "metric": row["metric"]})
    return axes


def _quartile_mid(band, value) -> float:
    """Ve které čtvrtině skupiny hodnota leží – střed čtvrtiny (12,5 / 37,5 / 62,5 / 87,5)."""
    if value < band.p25:
        return 12.5
    if value < band.p50:
        return 37.5
    if value <= band.p75:
        return 62.5
    return 87.5


def profile(report, context, volby) -> dict | None:
    against = volby.get("srovnani", "norma")
    axes = profile_axes(_primary_rows(context), against=against, report=report, context=context)
    if not axes:
        return None
    radar = len(axes) >= 3
    chart = svg.radar_svg(axes) if radar else svg.percentile_bars_svg(axes)
    return {"axes": axes, "svg": chart, "skupina": against == "skupina", "radar": radar}


# --- vlastní graf --------------------------------------------------------------------

def _span(report, context=None):
    """(od, do) dat zprávy: den měření (od = celá historie), u souhrnu za období jeho období."""
    if report is None:
        return None
    if getattr(report, "is_period", False) and report.period_to:
        return report.period_from, report.period_to
    session = (context or {}).get("session") or (report.session if report.session_id else None)
    return (None, session.date) if session is not None else None


def metric_choices(report) -> list[tuple[int, str]]:
    """Ukazatele, které má klient změřené do dne zprávy / v období (nabídka vlastního grafu)."""
    span = _span(report)
    if span is None:
        return []
    since, until = span
    from apps.analytics import queries

    series = queries.primary_metric_series(report.subject, limit_metrics=50, until=until)
    if since is not None:
        series = [s for s in series if any(d >= since for d, _ in s["points"])]
    seen, out = set(), []
    for s in series:
        metric = s["metric"]
        if metric.pk not in seen:
            seen.add(metric.pk)
            out.append((metric.pk, metric.name))
    return sorted(out, key=lambda item: item[1])


def custom_chart(report, context, volby) -> dict | None:
    from apps.analytics import queries
    from apps.analytics.overview import baseline_point

    session = context.get("session")
    span = _span(report, context)
    if span is None:
        return None
    since, until = span
    chosen = [int(pk) for pk in volby.get("ukazatele") or [] if str(pk).isdigit()]
    series = queries.primary_metric_series(report.subject, limit_metrics=50, until=until)
    if since is not None:                         # souhrn za období: jen body v období
        series = [{**s, "points": [(d, v) for d, v in s["points"] if d >= since]}
                  for s in series]
    hidden = context.get("hidden_metrics") or NOTHING             # vyřazené z téhle zprávy
    series = [s for s in series if s["points"] and s["qualifiers"].get("side") in ("", "B", None)
              and not hidden.covers(s["metric"], s["qualifiers"])]
    if chosen:
        series = [s for s in series if s["metric"].pk in chosen]
    else:                                         # v šabloně: klíčové ukazatele dne / období
        key = ({r["metric"].pk for r in _primary_rows(context)} if session is not None
               else {r["metric"].pk for r in context.get("overview") or []})
        series = [s for s in series if s["metric"].pk in key][:4]
    if not series:
        return None
    kind, against = volby.get("typ", "vyvoj"), volby.get("srovnani", "norma")
    title = volby.get("nadpis") or "Vlastní graf"
    charts = []
    if kind == "vyvoj":
        for s in series[:6]:
            charts.append({
                "title": s["metric"].name, "unit": s["metric"].unit,
                "svg": svg.trend_svg(s["metric"], s["points"],
                                     norm=s.get("norm") if against == "norma" else None,
                                     baseline=(baseline_point(report.subject, s["points"])
                                               if against == "vychozi" else None),
                                     mdc=s.get("mdc")),
                "caption": svg.trend_caption(s["metric"], s["points"], s["mdc"])})
    elif kind in ("sloupce", "profil") and session is None:
        return None                               # sloupce a profil patří ke dni měření
    elif kind == "sloupce":
        charts.append({"title": "", "unit": "",
                       "svg": svg.compare_bars_svg(_bar_groups(series, session)), "caption": ""})
    elif kind == "profil":
        rows = [r for r in _primary_rows(context)
                if not chosen or r["metric"].pk in chosen]
        axes = profile_axes(rows, against="skupina" if against == "skupina" else "norma",
                            report=report, context=context)
        if not axes:
            return None
        charts.append({"title": "", "unit": "", "caption": "",
                       "svg": svg.radar_svg(axes) if len(axes) >= 3
                       else svg.percentile_bars_svg(axes)})
    elif kind == "dva":
        if len(series) < 2:
            return None
        a, b = series[0], series[1]
        pairs = _paired(a["points"], b["points"])
        if len(pairs) < 2:
            return None
        charts.append({"title": f"{a['metric'].name} × {b['metric'].name}", "unit": "",
                       "svg": svg.scatter_svg(a["metric"], b["metric"], pairs), "caption":
                       "Každý bod je jeden testovací den; nejnovější je zvýrazněný."})
    if not charts:
        return None
    return {"title": title, "popis": volby.get("popis", ""), "charts": charts, "typ": kind}


def _paired(points_a, points_b) -> list[tuple]:
    b = dict(points_b)
    return [(day, va, b[day]) for day, va in points_a if day in b]


def _bar_groups(series, session) -> list[dict]:
    """Sloupce: dnes, minule, výchozí měření (je-li), osobní maximum."""
    from apps.analytics.compare import best_label

    groups = []
    for s in series[:6]:
        metric, points = s["metric"], s["points"]
        today = points[-1][1] if points[-1][0] == session.date else None
        if today is None:
            continue
        bars = [("dnes", today)]
        if len(points) >= 2:
            bars.append(("minule", points[-2][1]))
        if session.subject.baseline_date:
            base = [v for d, v in points if d == session.subject.baseline_date]
            if base:
                bars.append(("výchozí", base[0]))
        values = [v for _, v in points]
        best = (min(values) if metric.direction == Direction.LOWER else max(values))
        bars.append((best_label(metric), best))
        groups.append({"metric": metric, "bars": bars})
    return groups


# --- připravenost a dotazníky -------------------------------------------------------

def readiness(report, context, volby) -> dict | None:
    from apps.analytics import readiness as readiness_module
    from apps.measurements import questionnaires
    from apps.measurements.models import TestSession

    session = context.get("session")
    if session is None:
        return None
    light = readiness_module.for_session(session) if volby.get("semafor", True) else None
    if light is not None and (hidden := context.get("hidden_metrics")):
        # vyřazený ukazatel se do semaforu počítá dál, jen se nejmenuje
        light = {**light, "signals_txt": readiness_module.signals_text(light["signals"], hidden)}
    table = None
    if volby.get("dotazniky", True):
        days = (TestSession.objects.filter(subject=session.subject, date__lte=session.date)
                .order_by("-date", "-pk")[:volby.get("pocet_dnu", 6)])
        columns, rows = [], {}
        for day in reversed(list(days)):
            answers = [a for item in questionnaires.summary(day) if item["run"] is None
                       for a in item["answers"] if a["value"] is not None]
            if not answers:
                continue
            columns.append(day.date)
            for a in answers:
                key = a["question"].pk
                rows.setdefault(key, {"label": a["question"].text, "max": a["max"], "cells": {}})
                rows[key]["cells"][day.date] = a["value_txt"]
        if columns and rows:
            table = {"columns": columns,
                     "rows": [{**r, "values": [r["cells"].get(d, "—") for d in columns]}
                              for r in rows.values()]}
    if light is None and table is None:
        return None
    return {"semafor": light, "dotazniky": table}


# --- postavení ve skupině (interní reference) ---------------------------------------

def _reference_index(report):
    if report is None or report.organization_id is None:
        return None
    from apps.analytics.reference import ReferenceIndex

    index = ReferenceIndex(report.organization)
    return index if index.enabled else None


def group_position(report, context, volby) -> dict | None:
    """
    Kde klient leží ve své skupině (interní reference): prostřední polovina
    skupiny (P25–P75), medián a počet klientů – nikdy jednotlivci. Skupina
    menší než minimum pracoviště se nepočítá (ReferenceIndex).
    """
    session = context.get("session")
    index = _reference_index(report)
    if session is None or index is None:
        return None
    items = []
    for row in _primary_rows(context):
        band = index.band_for(report.subject, row["metric"], row["qualifiers"], day=session.date)
        if band is None:
            continue
        position = band.position(row["value"])
        items.append({"metric": row["metric"], "label": row.get("label", ""),
                      "value": row["value"], "value_txt": row["value_txt"],
                      "unit": _unit(row["metric"]).strip(), "band": band,
                      "position": position["text"], "tier": position["tier"]})
    if not items:
        return None
    return {"items": items, "svg": svg.band_rows_svg(items)}


# --- kvalita měření -----------------------------------------------------------------

def quality(report, context, volby) -> dict | None:
    blocks = context.get("results") or []
    if not blocks:
        return None
    tests = []
    for block in blocks:
        rows = [r for r in block["rows"] if r["is_primary"] or r["cv_warn"]]
        tests.append({
            "protocol": block["protocol"], "trials": block["trials"], "run": block["run"].pk,
            "invalid": block["invalid"], "conditions": block["conditions"],
            "time": block["time"],
            "rows": [{"name": _name(r), "code": r["metric"].code, "n": r["n"], "cv_txt": r["cv_txt"], "warn": r["cv_warn"],
                      "limit": r["metric"].trial_cv_limit} for r in rows],
        })
    unstable = sum(1 for t in tests for r in t["rows"] if r["warn"])
    return {"tests": tests, "unstable": unstable}


# --- akční plán ---------------------------------------------------------------------

def action_plan(report, context, volby, *, recommendations_chapter=None) -> dict | None:
    session = context.get("session")
    if session is None:
        return None
    weeks = int(volby.get("tydnu") or 0)
    next_date = session.date + timedelta(weeks=weeks) if weeks else None
    focus = []
    if volby.get("zamereni", True):
        for r in _primary_rows(context):
            if r["verdict_kind"] == "worse":
                focus.append(f"{_name(r)}: {r['verdict']} (změna {r['delta_txt']}"
                             f"{_unit(r['metric'])} proti minulému měření)")
            elif r.get("norm") is not None and (z := r["norm"].z_score(r["value"])) is not None:
                if (r["metric"].direction == Direction.HIGHER and z < -1) or (
                        r["metric"].direction == Direction.LOWER and z > 1):
                    focus.append(f"{_name(r)}: {r['value_txt']}{_unit(r['metric'])} – pod "
                                 f"pásmem normy (z = {results_module.signed(z, 1)})")
        for a in context.get("asymmetries", []):
            if a["exceeds_threshold"]:
                focus.append(f"{a['metric'].name}{' (' + a['label'] + ')' if a.get('label') else ''}: "
                             f"stranový rozdíl {a['index_txt']} %")
        for g in context.get("goals", []):
            if g.status != "reached":
                focus.append(f"Cíl {g.metric.name}: {g.target_txt} (zbývá {g.remaining_txt})")
    # doporučení plán nevypisuje – jen odkáže na jejich kapitolu (skrytá zůstanou skrytá)
    recommendations = list(context.get("recommendations") or [])
    previous = context.get("previous_recommendations") if volby.get("minula", True) else None
    if not (next_date or focus or previous):
        return None
    return {"next_date": next_date, "weeks": weeks, "focus": focus[:8],
            "recommendations": recommendations, "chapter": recommendations_chapter,
            "previous": previous}


# --- co to znamená pro sport ---------------------------------------------------------

def sport_demands(report, context, volby) -> dict | None:
    """Profil vůči nárokům sportu a závěr ve čtyřech částech (apps.reports.sport_profile)."""
    return context.get("sport_profile") or None


# --- jak testy probíhají ------------------------------------------------------------

def test_descriptions(report, context, volby) -> dict | None:
    """Jak testy dne probíhají – z Popisů pro klienta, s vlastním zněním této zprávy."""
    from . import adjust

    seen, items = set(), []
    for block in context.get("results") or []:
        protocol = block["protocol"]
        if protocol.pk in seen or not protocol.athlete_text:
            continue
        seen.add(protocol.pk)
        text, adjusted = adjust.apply_text(report.edits, adjust.POPIS,
                                           protocol.code, protocol.athlete_text)
        items.append({"name": protocol.name, "text": text, "key": protocol.code,
                      "adjusted": adjusted})
    return {"items": items} if items else None


# --- QR kód na živou verzi ----------------------------------------------------------

def live_link(report) -> str:
    """Adresa živé verze zprávy v portálu (klient nebo trenér); lékař portál nemá."""
    from django.conf import settings
    from django.urls import reverse

    from .models import Audience

    base = (settings.PUBLIC_BASE_URL or "").rstrip("/")
    if not base or report.pk is None:
        return ""
    if report.audience == Audience.ATHLETE:
        return base + reverse("portal_report", args=[report.subject_id, report.pk])
    if report.audience == Audience.COACH:
        return base + reverse("coach_report", args=[report.subject_id, report.pk])
    return ""


def qr(report, context, volby) -> dict | None:
    from apps.measurements.questionnaires import qr_svg

    url = live_link(report)
    if not url:
        return None
    return {"url": url, "svg": qr_svg(url)}


# --- vlastní text -------------------------------------------------------------------

def free_text(report, context, volby) -> dict | None:
    text = (volby.get("text") or "").strip()
    return {"nadpis": volby.get("nadpis") or "", "text": text} if text else None


# --- týmová zpráva ------------------------------------------------------------------

def team_distribution(report, context, volby) -> dict | None:
    """Rozložení týmu (graf z dat zprávy – u vydané ze zmrazených)."""
    from . import team

    return team.distribution(context, volby)


def products(report, context, volby):
    """Co klient absolvoval a co dostává – produkty dne (ze snímku u vydané zprávy)."""
    items = context.get("produkty") or []
    return {"items": items} if items else None


# --- tréninkové zóny ---------------------------------------------------------------

def zones(report, context, volby) -> list[dict] | None:
    """Prahy a zóny testů dne se zónami (reports/zones_report.py); bez nich blok není."""
    return context.get("zony") or None
