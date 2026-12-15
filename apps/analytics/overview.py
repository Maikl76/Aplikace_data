"""
Přehled na kartě sportovce: hlavní čísla s trendem a minigrafem.

Jedna dlaždice = jedna klíčová metrika (u metrik se stranami přednostně
celek / obě strany). Stav změny se určuje stejně jako ve zprávě – proti
MDC – a vždy je napsaný slovy, ne jen barvou.
"""

from django.utils.safestring import mark_safe

from apps.catalog.thresholds import UNSET

from .charts import both_themes, cz, qualifier_label, trend_chart
from .compare import compare, season_line
from .queries import primary_metric_series

VERDICTS = {
    # druh: (třída odznaku, ikona, text)
    "better": ("badge-good", "arrow-up", "zlepšení"),
    "worse": ("badge-warn", "arrow-down", "zhoršení"),
    "shift": ("badge-accent", "activity", "skutečný posun"),
    "noise": ("", "minus", "v pásmu chyby"),
    "unknown": ("", "minus", "nelze posoudit"),
    "plain": ("", "activity", "změna"),          # MDC vypnuté – bez posouzení
}


def sparkline(values: list[float], *, width: int = 120, height: int = 36) -> str:
    """Minigraf vývoje. Barvu bere z CSS (třída .spark), takže sedí i v tmavém režimu."""
    if len(values) < 2:
        return ""
    low, high = min(values), max(values)
    span = (high - low) or abs(high) or 1
    pad = 5

    def x(i):
        return pad + i * (width - 2 * pad) / (len(values) - 1)

    def y(v):
        return height - pad - (v - low) / span * (height - 2 * pad)

    path = " ".join(f"{'M' if i == 0 else 'L'}{x(i):.1f},{y(v):.1f}" for i, v in enumerate(values))
    last = len(values) - 1
    return mark_safe(
        f'<svg class="spark" viewBox="0 0 {width} {height}" preserveAspectRatio="none" '
        f'aria-hidden="true"><path d="{path}" fill="none" stroke-width="2" '
        f'stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>'
        f'<circle cx="{x(last):.1f}" cy="{y(values[last]):.1f}" r="3.5" stroke-width="2"/></svg>'
    )


def kpi_tiles(subject, *, limit: int = 6, goals=None, reference=None) -> list[dict]:
    """
    ``goals`` = {pk metriky: postup k cíli}; bez něj se cíle načtou.
    ``reference`` = interní reference pracoviště (ReferenceIndex) – jen pro
    kartu v laboratoři; portál ho nedostane, pásmo je interní.
    """
    from apps.reports.results import change_verdict, signed
    from apps.subjects import goals as goals_module

    if goals is None:
        goals = goals_module.by_metric(goals_module.goals_for(subject))
    series = primary_metric_series(subject, limit_metrics=30)
    # jedna dlaždice na metriku: přednost má celek / oboustranně
    chosen = {}
    for s in series:
        code = s["metric"].code
        side = s["qualifiers"]["side"]
        if code not in chosen or (side in ("B", "") and chosen[code]["qualifiers"]["side"]
                                  not in ("B", "")):
            chosen[code] = s

    tiles = []
    for s in list(chosen.values())[:limit]:
        metric = s["metric"]
        d = metric.decimals
        points = s["points"]
        last_day, last = points[-1]
        tile = {
            "metric": metric,
            "label": qualifier_label(s["qualifiers"]),
            "value_txt": cz(last, d),
            "unit": "" if metric.unit in ("", "-") else metric.unit,
            "date": last_day,
            "count": len(points),
            "spark": sparkline([v for _, v in points[-8:]]),
            "delta_txt": "",
            "verdict": None,
            # srovnání se začátkem sezóny, osobním maximem a za 12 měsíců
            "compare": compare(metric, points, sport=subject.sport,
                               baseline_date=subject.baseline_date,
                               baseline_label=subject.baseline_label, mdc=s.get("mdc"),
                               swc=s.get("swc")),
            # postup k cíli, je-li u ukazatele nastavený
            "goal": goals.get(metric.pk),
            # interní pásmo laboratoře a kde v něm poslední hodnota leží
            "reference": None,
        }
        # pásmo podle věku v den poslední hodnoty, ne podle dnešního
        band = (reference.band_for(subject, metric, s["qualifiers"], day=last_day)
                if reference is not None else None)
        if band is not None:
            tile["reference"] = {"band": band, "position": band.position(last)}
        if len(points) >= 2:
            previous = points[-2][1]
            tile["delta_txt"] = signed(round(last, d) - round(previous, d), d)
            _, kind = change_verdict(metric, last - previous, s.get("mdc") or UNSET,
                                     s.get("swc"))
            css, icon, text = VERDICTS.get(kind, VERDICTS["noise"])
            tile["verdict"] = {"css": css, "icon": icon, "text": text}
        tiles.append(tile)
    return tiles


def baseline_point(subject, points):
    """(datum, hodnota) výchozího měření v řadě, nebo None (nenastaveno, ten den neměřeno)."""
    day = subject.baseline_date
    if day is None:
        return None
    return next(((d, v) for d, v in points if d == day), None)


def trend_specs(subject, *, goals=None, reference=None) -> list:
    """
    Grafy vývoje klíčových ukazatelů s čarou cíle a začátkem sezóny (oba režimy).
    S ``reference`` (jen v laboratoři) dostane graf bez normy šedé interní pásmo.
    """
    from apps.subjects import goals as goals_module

    if goals is None:
        goals = goals_module.by_metric(goals_module.goals_for(subject))
    specs = []
    for s in primary_metric_series(subject):
        progress = goals.get(s["metric"].pk)
        goal = (progress.target if progress is not None
                and s["qualifiers"]["side"] in ("B", "") else None)
        since = season_line(s["points"][-1][0], subject.sport) if len(s["points"]) > 1 else None
        band = (reference.band_for(subject, s["metric"], s["qualifiers"],
                                   day=s["points"][-1][0])
                if reference is not None else None)
        base = baseline_point(subject, s["points"])
        specs.append(both_themes(lambda theme, s=s, goal=goal, since=since, band=band,
                                 base=base: trend_chart(
            s["metric"], s["points"], qualifiers=s["qualifiers"], norm=s["norm"], goal=goal,
            season_from=since, band=band, baseline=base, theme=theme, mdc=s.get("mdc"))))
    return specs

