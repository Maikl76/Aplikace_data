"""
Živá verze zprávy v portálu (zpráva z testování i souhrn za období) – tytéž bloky
jako tisková zpráva, ale pro telefon:
karty místo širokých tabulek, interaktivní grafy (plotly.js, jako na kartě
klienta), vysvětlivky na dotek a u každé změny „šum, nebo skutečná změna“
(změna proti pásmu chyby měření ±MDC).

Při vydání se vykreslí a zmrazí (Report.rendered_web) stejně jako tisková
podoba – pozdější oprava dat, pravidel ani knihovny ji nezmění. PDF zůstává
formálním dokumentem; portál nabízí obojí.
"""

from __future__ import annotations

from django.template.loader import render_to_string

from . import sentences, svg
from .removed import NOTHING
from .results import qualifier_label

# bloky s vlastní podobou pro web; ostatní se ukážou v tiskové podobě v kartě
WEB_TEMPLATES = {"hlavicka", "hlavni", "co_s_tim", "vysledky_karty", "klicove_tabulka", "priste",
                 "hlavni_zpravy", "souhrn", "naroky", "vysledky", "vyvoj", "citace", "qr",
                 "dolozka", "obdobi_hlavicka", "obdobi_vyvoj", "tym_hlavicka", "zony"}


def _number(text) -> float | None:
    """„+3,6“, „−0,8“ → číslo (zobrazený rozdíl z tabulky)."""
    try:
        return float(str(text).replace("\xa0", "").replace(" ", "").replace("−", "-")
                     .replace("+", "").replace(",", "."))
    except (TypeError, ValueError):
        return None


def instances(report, context) -> list[dict]:
    out = []
    for b in context.get("blocks", []):
        item = dict(b)
        item["web_sablona"] = (f"reports/bloky_web/{b['blok']}.html" if b["blok"] in WEB_TEMPLATES
                               else "reports/bloky_web/_obecny.html")
        if b["blok"] == "vysledky":
            item["web"] = result_cards(context, b["volby"])
        elif b["blok"] == "vyvoj":
            item["web"] = trend_charts(report, context, b["volby"])
        elif b["blok"] == "obdobi_vyvoj":
            item["web"] = period_trend_charts(report, context, b["volby"])
        out.append(item)
    return out


def result_cards(context, volby) -> list[dict]:
    """Karty klíčových ukazatelů po testech: hodnota, změna, šum/skutečná změna, co znamená."""
    texts = dict(context.get("metric_texts") or [])
    reworded = {t.key for t in context.get("metric_texts") or [] if t.adjusted}
    tests = []
    for block in context.get("results") or []:
        rows = [r for r in block["rows"] if r["is_primary"]]
        if not rows:
            continue
        items = []
        for r in rows:
            metric = r["metric"]
            mdc = getattr(r.get("mdc"), "value", r.get("mdc"))
            delta = _number(r["delta_txt"]) if r.get("delta_txt") else None
            unit = "" if metric.unit in ("", "-") else metric.unit
            items.append({
                "name": metric.name + (f" ({r['label']})" if r.get("label") else ""),
                "code": metric.code, "label": r.get("label") or "", "run": block["run"].pk,
                "variant": r["variant"],
                "value_txt": r["value_txt"], "unit": unit,
                "previous_txt": r["previous_txt"], "previous_date": r["previous_date"],
                "delta_txt": r["delta_txt"], "verdict": r["verdict"],
                "verdict_kind": r["verdict_kind"],
                "noise": (svg.noise_svg(delta, float(mdc), verdict_kind=r["verdict_kind"],
                                        unit=unit, decimals=metric.decimals)
                          if mdc and delta is not None else ""),
                "mdc_txt": (svg.cz(float(mdc), metric.decimals) if mdc else ""),
                # všechna zvolená srovnání větou (článek, hodnoty laboratoře, naši klienti)
                "comparisons": sentences.comparisons(r),
                "own": r.get("own") is not None,
                "text": texts.get(metric.name, ""), "text_adjusted": metric.code in reworded,
            })
        tests.append({"protocol": block["protocol"], "items": items,
                      "kapitola": block.get("kapitola", "")})
    return tests


def trend_charts(report, context, volby) -> list:
    """Interaktivní grafy vývoje klíčových ukazatelů (světlý i tmavý režim)."""
    from apps.analytics import charts, compare
    from apps.analytics.overview import baseline_point
    from apps.analytics.services import NormIndex
    from apps.subjects import goals as goals_module

    from . import results

    session = context.get("session")
    if session is None or not volby.get("grafy", True):
        return []
    subject = session.subject
    by_metric = goals_module.by_metric(
        goals_module.goals_for(subject, until=session.date, today=session.date))
    season_from = compare.season_line(session.date, subject.sport)
    specs, hidden = [], context.get("hidden_metrics") or NOTHING
    for s in results.trend_series(session, norms=NormIndex())[:volby.get("max_grafu", 8)]:
        if hidden.covers(s["metric"], s["qualifiers"]):          # vyřazený ze zprávy
            continue
        progress = by_metric.get(s["metric"].pk)
        goal = (progress.target if progress is not None
                and s["qualifiers"].get("side") in ("B", "") else None)

        def build(theme, s=s, goal=goal):
            return charts.trend_chart(s["metric"], s["points"], qualifiers=s["qualifiers"],
                                      norm=s["norm"], goal=goal, season_from=season_from,
                                      baseline=baseline_point(subject, s["points"]),
                                      theme=theme, mdc=s.get("mdc"))

        specs.append(charts.both_themes(build))
        specs[-1].klic = f"{s['metric'].code}|{qualifier_label(s['qualifiers'])}"
    return specs


def period_trend_charts(report, context, volby) -> list:
    """Souhrn za období: interaktivní grafy klíčových ukazatelů s body jen z období."""
    from apps.analytics import charts, compare

    limit = volby.get("max_grafu", 12)
    rows = [r for r in context.get("overview") or []
            if len(r["points"]) >= 2 and r.get("chart_place", 0) < limit]
    season_from = compare.season_line(report.period_to, report.subject.sport)
    specs = []
    for row in rows:
        def build(theme, row=row):
            return charts.trend_chart(row["metric"], row["points"], qualifiers=row["qualifiers"],
                                      norm=row["norm"],
                                      goal=row["goal"].target if row["goal"] else None,
                                      season_from=season_from, theme=theme, mdc=row.get("mdc"))

        specs.append(charts.both_themes(build))
        specs[-1].klic = f"{row['metric'].code}|{row['label']}"
    return specs


def render(report, context) -> str:
    """HTML živé verze (bez obalu stránky) – vkládá se do stránky portálu."""
    return draw(report, context).html


def draw(report, context, *, editing: bool = False):
    """Živá verze s úpravami zprávy; ``editing`` = k úpravám na stránce zprávy."""
    from . import edits

    html = render_to_string("reports/web.html", {**context,
                                                 "web_blocks": instances(report, context)})
    return edits.dress(html, report, context, editing=editing)
