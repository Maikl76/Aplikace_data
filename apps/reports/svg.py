"""
Grafy do zprávy jako statické SVG.

Karta sportovce kreslí grafy v prohlížeči (plotly.js). Zpráva ale musí
vypadat stejně na obrazovce, na papíře i v PDF – a WeasyPrint JavaScript
nespouští. Proto se tu grafy skládají přímo jako SVG na serveru.

Pravidla jsou stejná jako u grafů na kartě (apps.analytics.charts): stejná
paleta, osa pokrývá aspoň trojnásobek MDC, norma je šedé pásmo za čarou,
číslo jen u krajních bodů, překročení prahu hlásí i text, ne jen barva.
Najetí myší na bod ukáže hodnotu (element <title>).
"""

import math

from django.utils.html import escape
from django.utils.safestring import mark_safe

from apps.analytics.charts import PALETTE, STATUS_WARNING, _trend_subtitle, _y_range, cz

C = PALETTE["light"]
FONT = 'system-ui, -apple-system, &quot;Segoe UI&quot;, sans-serif'


def nice_ticks(low: float, high: float, count: int = 4) -> list[float]:
    """Kulaté hodnoty na ose (1, 2, 2,5, 5 × 10^n)."""
    span = high - low
    if span <= 0:
        return [low]
    raw = span / count
    magnitude = 10 ** math.floor(math.log10(raw))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw)
    start = math.ceil(low / step) * step
    ticks = []
    value = start
    while value <= high + step * 1e-9:
        ticks.append(round(value, 10))
        value += step
    return ticks


def _tick_decimals(ticks: list[float]) -> int:
    for d in range(0, 4):
        if all(abs(t * 10**d - round(t * 10**d)) < 1e-6 for t in ticks):
            return d
    return 3


def _text(x, y, content, *, size=11, color=None, anchor="start", weight="normal") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color or C["muted"]}" '
            f'text-anchor="{anchor}" font-weight="{weight}">{escape(content)}</text>')


def trend_svg(metric, points, *, norm=None, goal=None, season_from=None, baseline=None,
              mdc=None) -> str:
    """
    Vývoj jedné metriky v čase; poslední bod je měření, o kterém je zpráva.
    ``goal`` je čárkovaná čára cíle, ``season_from`` tečkovaná svislá čára
    začátku sezóny (jen když leží uvnitř zobrazeného období). ``baseline``
    (datum, hodnota) je výchozí měření: od jeho dne modré pásmo ± MDC
    a čárkovaná čára výchozí hodnoty. ``mdc`` = hodnota pro sportovce
    (řada ji nese); bez ní obecná hodnota ukazatele.
    """
    from apps.catalog.thresholds import UNSET, resolve

    mdc = resolve(metric, UNSET if mdc is None else mdc)
    width, height = 340, 180
    left, right, top, bottom = 46, 16, 20, 28
    plot_w, plot_h = width - left - right, height - top - bottom

    values = [v for _, v in points]
    with_goal = values + ([goal] if goal is not None else [])
    if baseline is not None and not points[0][0] <= baseline[0] < points[-1][0]:
        baseline = None
    if baseline is not None and mdc:
        with_goal += [baseline[1] - mdc, baseline[1] + mdc]
    low, high = _y_range(metric, with_goal, norm) or [min(with_goal) - 1, max(with_goal) + 1]

    first, last = points[0][0], points[-1][0]
    days = max((last - first).days, 1)

    def x(day):
        return left + (day - first).days / days * plot_w

    def y(value):
        return top + (high - value) / (high - low) * plot_h

    parts = [f'<rect x="0" y="0" width="{width}" height="{height}" fill="{C["surface"]}"/>']

    # mřížka a popisky osy y
    ticks = [t for t in nice_ticks(low, high) if low <= t <= high]
    decimals = _tick_decimals(ticks)
    for t in ticks:
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{y(t):.1f}" y2="{y(t):.1f}" '
                     f'stroke="{C["grid"]}" stroke-width="1"/>')
        parts.append(_text(left - 6, y(t) + 4, cz(t, decimals), size=10, anchor="end"))

    # norma: pásmo průměr ± SD a tečkovaný průměr – kontext, ne série
    if norm is not None and norm.mean is not None and norm.sd:
        band_top = y(min(norm.mean + norm.sd, high))
        band_bottom = y(max(norm.mean - norm.sd, low))
        parts.append(f'<rect x="{left}" y="{band_top:.1f}" width="{plot_w}" '
                     f'height="{band_bottom - band_top:.1f}" fill="{C["band"]}"/>')
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{y(norm.mean):.1f}" '
                     f'y2="{y(norm.mean):.1f}" stroke="{C["muted"]}" stroke-width="1" '
                     f'stroke-dasharray="2 3"/>')

    unit = f" {metric.unit}" if metric.unit and metric.unit != "-" else ""
    # výchozí měření: pásmo ± MDC od jeho dne a čárkovaná výchozí hodnota
    if baseline is not None:
        base_day, base = baseline
        x0 = x(base_day)
        if mdc:
            band_top, band_bottom = y(min(base + mdc, high)), y(max(base - mdc, low))
            parts.append(f'<rect x="{x0:.1f}" y="{band_top:.1f}" width="{width - right - x0:.1f}" '
                         f'height="{band_bottom - band_top:.1f}" fill="{C["baseline_band"]}"/>')
        parts.append(f'<line x1="{x0:.1f}" x2="{width - right}" y1="{y(base):.1f}" '
                     f'y2="{y(base):.1f}" stroke="{C["series_1"]}" stroke-width="1" '
                     f'stroke-dasharray="4 3"/>')
        parts.append(_text(x0 + 3, y(base) + 12, "výchozí ± MDC" if mdc else "výchozí",
                           size=9, color=C["series_1"]))
    # cíl: čárkovaná čára s popiskem vpravo
    if goal is not None and low <= goal <= high:
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{y(goal):.1f}" '
                     f'y2="{y(goal):.1f}" stroke="{C["text_secondary"]}" stroke-width="1.2" '
                     f'stroke-dasharray="5 3"/>')
        parts.append(_text(width - right, y(goal) - 4, f"cíl {cz(goal, metric.decimals)}{unit}",
                           size=10, color=C["text_secondary"], anchor="end"))
    # začátek sezóny: tečkovaná svislá čára
    if season_from is not None and first < season_from <= last:
        parts.append(f'<line x1="{x(season_from):.1f}" x2="{x(season_from):.1f}" y1="{top}" '
                     f'y2="{top + plot_h}" stroke="{C["muted"]}" stroke-width="1" '
                     f'stroke-dasharray="2 3"/>')
        # popisek dole u osy, aby se nepotkal s popiskem cíle nahoře
        parts.append(_text(x(season_from) + 3, top + plot_h - 5, "začátek sezóny", size=9,
                           color=C["muted"]))

    # osa x: data měření
    parts.append(f'<line x1="{left}" x2="{width - right}" y1="{top + plot_h}" '
                 f'y2="{top + plot_h}" stroke="{C["axis"]}" stroke-width="1"/>')
    shown = points if len(points) <= 5 else [points[0], points[-1]]
    label_w, taken = 46, []          # přibližná šířka „17.11.26“ písmem 10; už nakreslené popisky
    # Krajní data mají přednost; prostřední se ukáže, jen když se s žádným nepotká
    # (dvě měření pár dnů po sobě by jinak dala nečitelné „17.03.12.26“).
    ordered = [shown[0], shown[-1], *shown[1:-1]] if len(shown) > 1 else list(shown)
    for day, _ in ordered:
        cx = x(day)
        if day == first and len(points) > 1:
            lo, hi, anchor = cx, cx + label_w, "start"
        elif day == last and len(points) > 1:
            lo, hi, anchor = cx - label_w, cx, "end"
        else:
            lo, hi, anchor = cx - label_w / 2, cx + label_w / 2, "middle"
        if any(lo < other_hi + 4 and other_lo < hi + 4 for other_lo, other_hi in taken):
            continue
        taken.append((lo, hi))
        parts.append(_text(cx, height - 8, day.strftime("%d.%m.%y"), size=10, anchor=anchor))

    # řada
    path = " ".join(f"{'M' if i == 0 else 'L'}{x(d):.1f},{y(v):.1f}"
                    for i, (d, v) in enumerate(points))
    parts.append(f'<path d="{path}" fill="none" stroke="{C["series_1"]}" stroke-width="2" '
                 f'stroke-linejoin="round" stroke-linecap="round"/>')
    for i, (d, v) in enumerate(points):
        is_last = i == len(points) - 1
        parts.append(
            f'<circle cx="{x(d):.1f}" cy="{y(v):.1f}" r="{5 if is_last else 4}" '
            f'fill="{C["series_1"]}" stroke="{C["surface"]}" stroke-width="2">'
            f'<title>{d.strftime("%d.%m.%Y")}: {escape(cz(v, metric.decimals))}{escape(unit)}'
            f'</title></circle>'
        )
        if i in (0, len(points) - 1):
            anchor = "start" if i == 0 else "end"
            parts.append(_text(x(d) + (4 if i == 0 else -4), y(v) - 9, cz(v, metric.decimals),
                               size=11, color=C["text_secondary"], anchor=anchor,
                               weight="600" if is_last else "normal"))

    return _svg(width, height, parts, label=f"Vývoj: {metric.name}")


def trend_caption(metric, points) -> str:
    return _trend_subtitle(metric, [v for _, v in points])


def asymmetry_svg(rows, *, threshold_pct: float) -> str:
    """
    Rozdíl stran v procentech – společná míra pro všechny metriky.
    Směr nese poloha vůči nule, barvou se hlásí jen překročení prahu.
    """
    label_w, width = 230, 680
    row_h, top, bottom = 34, 10, 40
    height = top + row_h * len(rows) + bottom
    plot_left, plot_right = label_w + 10, width - 50
    plot_w = plot_right - plot_left
    center = plot_left + plot_w / 2

    # tolerance nesmí zabrat celou šířku, jinak z ní není poznat pásmo
    reach = max(max(abs(r["index_pct"]) for r in rows) * 1.15, threshold_pct * 1.6)
    ticks = [t for t in nice_ticks(0, reach, 3) if t > 0]
    reach = max(reach, ticks[-1] if ticks else reach)

    def x(pct):
        return center + pct / reach * (plot_w / 2)

    plot_bottom = top + row_h * len(rows)
    parts = [f'<rect x="0" y="0" width="{width}" height="{height}" fill="{C["surface"]}"/>']

    # pásmo tolerance – co je uvnitř, není nález
    parts.append(f'<rect x="{x(-threshold_pct):.1f}" y="{top}" '
                 f'width="{x(threshold_pct) - x(-threshold_pct):.1f}" '
                 f'height="{plot_bottom - top}" fill="{C["band"]}"/>')
    for t in ticks:
        for sign in (-1, 1):
            parts.append(f'<line x1="{x(sign * t):.1f}" x2="{x(sign * t):.1f}" y1="{top}" '
                         f'y2="{plot_bottom}" stroke="{C["grid"]}" stroke-width="1"/>')
            parts.append(_text(x(sign * t), plot_bottom + 14, f"{cz(t, _tick_decimals(ticks))} %",
                               size=10, anchor="middle"))
    parts.append(f'<line x1="{center:.1f}" x2="{center:.1f}" y1="{top}" y2="{plot_bottom}" '
                 f'stroke="{C["axis"]}" stroke-width="1"/>')
    parts.append(_text(center - 8, height - 6, "← vyšší vpravo", size=10, anchor="end"))
    parts.append(_text(center + 8, height - 6, "vyšší vlevo →", size=10))

    for i, r in enumerate(rows):
        mid = top + row_h * i + row_h / 2
        pct = r["index_pct"]
        over = abs(pct) > threshold_pct
        color = STATUS_WARNING if over else C["series_1"]

        name = r["metric"].name
        parts.append(_text(label_w, mid - (2 if r["label"] else -4), name, size=11,
                           color=C["text_primary"], anchor="end"))
        if r["label"]:
            parts.append(_text(label_w, mid + 11, r["label"], size=10, anchor="end"))

        # sloupec: rovný u nuly, zaoblený na konci s hodnotou
        bar_h, radius = 12, 4
        x0, x1 = center, x(pct)
        length = abs(x1 - x0)
        rr = min(radius, length / 2)
        y0 = mid - bar_h / 2
        if pct >= 0:
            d = (f"M{x0:.1f},{y0:.1f} H{x1 - rr:.1f} Q{x1:.1f},{y0:.1f} {x1:.1f},{y0 + rr:.1f} "
                 f"V{y0 + bar_h - rr:.1f} Q{x1:.1f},{y0 + bar_h:.1f} {x1 - rr:.1f},{y0 + bar_h:.1f} "
                 f"H{x0:.1f} Z")
        else:
            d = (f"M{x0:.1f},{y0:.1f} H{x1 + rr:.1f} Q{x1:.1f},{y0:.1f} {x1:.1f},{y0 + rr:.1f} "
                 f"V{y0 + bar_h - rr:.1f} Q{x1:.1f},{y0 + bar_h:.1f} {x1 + rr:.1f},{y0 + bar_h:.1f} "
                 f"H{x0:.1f} Z")
        tooltip = (f"{name}{' · ' + r['label'] if r['label'] else ''}: levá {r['left_txt']}, "
                   f"pravá {r['right_txt']}, rozdíl {r['index_txt']} %")
        parts.append(f'<path d="{d}" fill="{color}"><title>{escape(tooltip)}</title></path>')

        value = f"{r['index_txt']} %" + (" ▲" if over else "")
        if pct >= 0:
            parts.append(_text(x1 + 6, mid + 4, value, size=11, color=C["text_secondary"]))
        else:
            parts.append(_text(x1 - 6, mid + 4, value, size=11, color=C["text_secondary"],
                               anchor="end"))

    return _svg(width, height, parts, label="Stranové rozdíly")


# --- grafy nových bloků zprávy (profil, skupina, sloupce, dva ukazatele) ------------

def _wrap(label: str, width: int = 18) -> list[str]:
    """Popisek na nejvýš dva řádky (dlouhé názvy ukazatelů)."""
    words, lines, line = label.split(), [], ""
    for word in words:
        if line and len(line) + 1 + len(word) > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    lines.append(line)
    if len(lines) > 2:
        lines = [lines[0], " ".join(lines[1:])[: width - 1] + "…"]
    return lines


def radar_svg(axes) -> str:
    """
    Profil sportovce: paprsek = klíčový ukazatel, vzdálenost od středu =
    postavení v percentilech (vně = lepší, u „čím méně, tím lépe“ obráceně).
    Kruhy P25, P50, P75; prostřední polovina srovnávací skupiny je šedé mezikruží.
    """
    width, height, cx, cy, radius = 560, 430, 280, 215, 150
    n = len(axes)

    def point(index, value):
        angle = -math.pi / 2 + 2 * math.pi * index / n
        r = radius * max(0.0, min(100.0, value)) / 100
        return cx + r * math.cos(angle), cy + r * math.sin(angle)

    parts = [f'<rect x="0" y="0" width="{width}" height="{height}" fill="{C["surface"]}"/>']
    # pásmo P25–P75 (běžné pro srovnávací skupinu)
    outer = " ".join(f"{x:.1f},{y:.1f}" for x, y in (point(i, 75) for i in range(n)))
    inner = " ".join(f"{x:.1f},{y:.1f}" for x, y in (point(i, 25) for i in range(n)))
    parts.append(f'<path d="M{outer.replace(" ", " L")} Z M{inner.replace(" ", " L")} Z" '
                 f'fill="{C["band"]}" fill-rule="evenodd"/>')
    for ring in (25, 50, 75, 100):
        ring_points = " ".join(f"{x:.1f},{y:.1f}" for x, y in (point(i, ring) for i in range(n)))
        dash = ' stroke-dasharray="3 3"' if ring == 50 else ""
        parts.append(f'<polygon points="{ring_points}" fill="none" stroke="{C["grid"]}" '
                     f'stroke-width="1"{dash}/>')
    for ring in (25, 50, 75):
        x, y = point(0, ring)
        parts.append(_text(x + 4, y + 3, f"P{ring}", size=9))
    for i, axis in enumerate(axes):
        x, y = point(i, 100)
        parts.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" '
                     f'stroke="{C["axis"]}" stroke-width="1"/>')
        lx, ly = point(i, 116)
        anchor = "middle" if abs(lx - cx) < 20 else ("start" if lx > cx else "end")
        for j, line in enumerate(_wrap(axis["label"])):
            parts.append(_text(lx, ly + j * 12 - (6 if ly < cy - 20 else 0), line, size=11,
                               color=C["text_primary"], anchor=anchor))
    shape = " ".join(f"{x:.1f},{y:.1f}" for x, y in (point(i, a["value"])
                                                     for i, a in enumerate(axes)))
    parts.append(f'<polygon points="{shape}" fill="{C["series_1"]}" fill-opacity="0.18" '
                 f'stroke="{C["series_1"]}" stroke-width="2"/>')
    for i, axis in enumerate(axes):
        x, y = point(i, axis["value"])
        tooltip = f"{axis['label']}: {axis['value_txt']} – P{cz(axis['raw'], 0)} ({axis['source']})"
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.5" fill="{C["series_1"]}">'
                     f'<title>{escape(tooltip)}</title></circle>')
    parts.append(_text(width - 8, height - 8, "vně = lepší · šedé = P25–P75", size=10,
                       anchor="end"))
    return _svg(width, height, parts, label="Profil sportovce")


def percentile_bars_svg(axes) -> str:
    """Profil se dvěma ukazateli a méně: vodorovné pruhy 0–100 s pásmem P25–P75."""
    label_w, width, row_h, top = 220, 680, 30, 10
    height = top + row_h * len(axes) + 26
    left, right = label_w + 10, width - 70

    def x(value):
        return left + (right - left) * max(0.0, min(100.0, value)) / 100

    parts = [f'<rect x="0" y="0" width="{width}" height="{height}" fill="{C["surface"]}"/>',
             f'<rect x="{x(25):.1f}" y="{top}" width="{x(75) - x(25):.1f}" '
             f'height="{row_h * len(axes)}" fill="{C["band"]}"/>']
    for t in (0, 25, 50, 75, 100):
        parts.append(_text(x(t), top + row_h * len(axes) + 14, f"P{t}" if t else "0", size=10,
                           anchor="middle"))
    for i, axis in enumerate(axes):
        mid = top + row_h * i + row_h / 2
        parts.append(_text(label_w, mid + 4, axis["label"], size=11, color=C["text_primary"],
                           anchor="end"))
        parts.append(f'<line x1="{left}" x2="{right}" y1="{mid:.1f}" y2="{mid:.1f}" '
                     f'stroke="{C["grid"]}" stroke-width="6" stroke-linecap="round"/>')
        tooltip = f"{axis['label']}: {axis['value_txt']} – P{cz(axis['raw'], 0)}"
        parts.append(f'<circle cx="{x(axis["value"]):.1f}" cy="{mid:.1f}" r="6" '
                     f'fill="{C["series_1"]}"><title>{escape(tooltip)}</title></circle>')
        parts.append(_text(right + 8, mid + 4, axis["value_txt"], size=11,
                           color=C["text_secondary"]))
    return _svg(width, height, parts, label="Postavení v percentilech")


def band_rows_svg(items) -> str:
    """
    Postavení ve skupině: šedý pruh = prostřední polovina skupiny (P25–P75),
    svislá čárka = medián, tečka = sportovec. Každý ukazatel má vlastní měřítko.
    """
    label_w, width, row_h, top = 220, 680, 40, 8
    height = top + row_h * len(items) + 8
    left, right = label_w + 14, width - 90
    parts = [f'<rect x="0" y="0" width="{width}" height="{height}" fill="{C["surface"]}"/>']
    for i, item in enumerate(items):
        band, value = item["band"], item["value"]
        low, high = min(band.p25, value), max(band.p75, value)
        pad = (high - low) * 0.25 or abs(high) * 0.1 or 1
        low, high = low - pad, high + pad

        def x(v, low=low, high=high):
            return left + (right - left) * (v - low) / (high - low)

        mid = top + row_h * i + row_h / 2 - 4
        name = item["metric"].name + (f" ({item['label']})" if item["label"] else "")
        parts.append(_text(label_w, mid + 4, name, size=11, color=C["text_primary"],
                           anchor="end"))
        parts.append(f'<line x1="{left}" x2="{right}" y1="{mid:.1f}" y2="{mid:.1f}" '
                     f'stroke="{C["grid"]}" stroke-width="2"/>')
        parts.append(f'<rect x="{x(band.p25):.1f}" y="{mid - 7:.1f}" '
                     f'width="{max(2.0, x(band.p75) - x(band.p25)):.1f}" height="14" rx="3" '
                     f'fill="{C["band"]}" stroke="{C["axis"]}"/>')
        parts.append(f'<line x1="{x(band.p50):.1f}" x2="{x(band.p50):.1f}" y1="{mid - 9:.1f}" '
                     f'y2="{mid + 9:.1f}" stroke="{C["text_secondary"]}" stroke-width="2"/>')
        color = STATUS_WARNING if item["tier"] == "low" else C["series_1"]
        tooltip = (f"{name}: {item['value_txt']} {item['unit']} – {item['position']}; skupina "
                   f"{band.range_txt}, medián {band.median_txt}, n = {band.n}")
        parts.append(f'<circle cx="{x(value):.1f}" cy="{mid:.1f}" r="6" fill="{color}" '
                     f'stroke="#fff" stroke-width="1.5"><title>{escape(tooltip)}</title></circle>')
        parts.append(_text(right + 8, mid + 4, f"{item['value_txt']} {item['unit']}".strip(),
                           size=11, color=C["text_secondary"]))
        parts.append(_text(left, mid + 20, f"skupina {band.range_txt} · medián {band.median_txt}"
                           f" · n = {band.n}", size=9))
    return _svg(width, height, parts, label="Postavení ve skupině")


def team_strip_svg(items) -> str:
    """
    Rozložení týmu: u každého ukazatele tečka = jeden sportovec (hodnota v období),
    šedý pruh = prostřední polovina týmu (P25–P75), svislá čárka = medián. Bez jmen –
    kdo je kde, ukazuje tabulka týmu. Každý ukazatel má vlastní měřítko.
    """
    label_w, width, row_h, top = 220, 680, 46, 8
    height = top + row_h * len(items) + 6
    left, right = label_w + 14, width - 30
    parts = [f'<rect x="0" y="0" width="{width}" height="{height}" fill="{C["surface"]}"/>']
    for i, item in enumerate(items):
        values = item["values"]
        low, high = min(values), max(values)
        pad = (high - low) * 0.15 or abs(high) * 0.1 or 1
        low, high = low - pad, high + pad

        def x(v, low=low, high=high):
            return left + (right - left) * (v - low) / (high - low)

        mid = top + row_h * i + row_h / 2 - 7
        name = item["nazev"] + (f" ({item['upresneni']})" if item.get("upresneni") else "")
        parts.append(_text(label_w, mid + 4, name, size=11, color=C["text_primary"],
                           anchor="end"))
        parts.append(f'<line x1="{left}" x2="{right}" y1="{mid:.1f}" y2="{mid:.1f}" '
                     f'stroke="{C["grid"]}" stroke-width="2"/>')
        if item.get("p25") is not None:
            parts.append(f'<rect x="{x(item["p25"]):.1f}" y="{mid - 8:.1f}" '
                         f'width="{max(2.0, x(item["p75"]) - x(item["p25"])):.1f}" height="16" '
                         f'rx="3" fill="{C["band"]}" stroke="{C["axis"]}"/>')
        parts.append(f'<line x1="{x(item["median"]):.1f}" x2="{x(item["median"]):.1f}" '
                     f'y1="{mid - 10:.1f}" y2="{mid + 10:.1f}" stroke="{C["text_secondary"]}" '
                     f'stroke-width="2"/>')
        for j, value in enumerate(sorted(values)):
            dy = ((j % 3) - 1) * 3            # tečky se stejnou hodnotou se nepřekryjí úplně
            parts.append(f'<circle cx="{x(value):.1f}" cy="{mid + dy:.1f}" r="5" '
                         f'fill="{C["series_1"]}" fill-opacity="0.75" stroke="#fff" '
                         f'stroke-width="1"/>')
        unit = f" {item['jednotka']}" if item.get("jednotka") else ""
        parts.append(_text(left, mid + 22, f"medián {item['median_txt']}{unit}"
                           + (f" · prostřední polovina {item['range_txt']}{unit}"
                              if item.get("range_txt") else "") + f" · n = {item['n']}", size=9))
    return _svg(width, height, parts, label="Rozložení týmu")


def compare_bars_svg(groups) -> str:
    """Sloupce u každého ukazatele: dnes, minule, výchozí, maximum (vlastní měřítko)."""
    label_w, width, bar_h, gap = 220, 680, 16, 6
    rows = sum(len(g["bars"]) for g in groups)
    height = 10 + rows * (bar_h + gap) + len(groups) * 22
    left, right = label_w + 10, width - 90
    parts = [f'<rect x="0" y="0" width="{width}" height="{height}" fill="{C["surface"]}"/>']
    y = 10
    for group in groups:
        metric = group["metric"]
        top_value = max(abs(v) for _, v in group["bars"]) or 1
        parts.append(_text(left, y + 10, metric.name + (f" ({metric.unit})"
                           if metric.unit not in ("", "-") else ""), size=11,
                           color=C["text_primary"], weight="600"))
        y += 18
        for i, (label, value) in enumerate(group["bars"]):
            w = (right - left) * abs(value) / (top_value * 1.05)
            color = C["series_1"] if i == 0 else C["axis"]
            parts.append(_text(label_w, y + bar_h - 4, label, size=10, anchor="end"))
            parts.append(f'<rect x="{left}" y="{y:.1f}" width="{w:.1f}" height="{bar_h}" rx="3" '
                         f'fill="{color}"><title>{escape(label)}: {cz(value, metric.decimals)}'
                         f'</title></rect>')
            parts.append(_text(left + w + 6, y + bar_h - 4, cz(value, metric.decimals), size=10,
                               color=C["text_secondary"]))
            y += bar_h + gap
        y += 4
    return _svg(width, height, parts, label="Srovnání hodnot")


def scatter_svg(metric_x, metric_y, pairs) -> str:
    """Dva ukazatele proti sobě; bod = testovací den, nejnovější zvýrazněný a popsaný."""
    width, height, left, right, top, bottom = 680, 360, 70, 650, 20, 300
    xs, ys = [p[1] for p in pairs], [p[2] for p in pairs]

    def span(values):
        low, high = min(values), max(values)
        pad = (high - low) * 0.15 or abs(high) * 0.05 or 1
        return low - pad, high + pad

    (x0, x1), (y0, y1) = span(xs), span(ys)

    def px(v):
        return left + (right - left) * (v - x0) / (x1 - x0)

    def py(v):
        return bottom - (bottom - top) * (v - y0) / (y1 - y0)

    parts = [f'<rect x="0" y="0" width="{width}" height="{height}" fill="{C["surface"]}"/>']
    xt, yt = nice_ticks(x0, x1, 5), nice_ticks(y0, y1, 4)
    for t in xt:
        parts.append(f'<line x1="{px(t):.1f}" x2="{px(t):.1f}" y1="{top}" y2="{bottom}" '
                     f'stroke="{C["grid"]}"/>')
        parts.append(_text(px(t), bottom + 14, cz(t, _tick_decimals(xt)), size=10,
                           anchor="middle"))
    for t in yt:
        parts.append(f'<line x1="{left}" x2="{right}" y1="{py(t):.1f}" y2="{py(t):.1f}" '
                     f'stroke="{C["grid"]}"/>')
        parts.append(_text(left - 6, py(t) + 3, cz(t, _tick_decimals(yt)), size=10,
                           anchor="end"))
    y_unit = f" ({metric_y.unit})" if metric_y.unit not in ("", "-") else ""
    parts.append(_text((left + right) / 2, height - 22, metric_x.name + (
        f" ({metric_x.unit})" if metric_x.unit not in ("", "-") else ""), size=11,
        color=C["text_primary"], anchor="middle"))
    parts.append(f'<text x="14" y="{(top + bottom) / 2:.1f}" font-size="11" '
                 f'fill="{C["text_primary"]}" text-anchor="middle" '
                 f'transform="rotate(-90 14 {(top + bottom) / 2:.1f})">'
                 f'{escape(metric_y.name + y_unit)}</text>')
    path = " ".join(f"{'M' if i == 0 else 'L'}{px(a):.1f},{py(b):.1f}"
                    for i, (_, a, b) in enumerate(pairs))
    parts.append(f'<path d="{path}" fill="none" stroke="{C["axis"]}" stroke-width="1" '
                 f'stroke-dasharray="3 3"/>')
    for i, (day, a, b) in enumerate(pairs):
        last = i == len(pairs) - 1
        tooltip = (f"{day.day}. {day.month}. {day.year}: {cz(a, metric_x.decimals)} / "
                   f"{cz(b, metric_y.decimals)}")
        parts.append(f'<circle cx="{px(a):.1f}" cy="{py(b):.1f}" r="{6 if last else 4}" '
                     f'fill="{C["series_1"]}" fill-opacity="{1 if last else 0.45}">'
                     f'<title>{escape(tooltip)}</title></circle>')
        if last:
            parts.append(_text(px(a) + 9, py(b) - 7, f"{day.day}. {day.month}. {day.year}",
                               size=10, color=C["text_secondary"]))
    return _svg(width, height, parts, label=f"{metric_x.name} a {metric_y.name}")


def noise_svg(delta: float, mdc: float, *, verdict_kind: str, unit: str = "",
              decimals: int = 1) -> str:
    """
    Šum, nebo skutečná změna: šedé pásmo = chyba měření (±MDC) kolem nuly,
    značka = změna proti minulému měření. Mimo pásmo je změna skutečná.
    """
    width, height, left, right, mid = 320, 46, 10, 310, 18
    reach = max(abs(delta) * 1.25, mdc * 1.6)

    def x(v):
        return left + (right - left) * (v + reach) / (2 * reach)

    color = {"better": C["series_1"], "worse": STATUS_WARNING}.get(verdict_kind, C["muted"])
    unit_txt = f" {unit}" if unit and unit != "-" else ""
    parts = [
        f'<rect x="{x(-mdc):.1f}" y="{mid - 9}" width="{x(mdc) - x(-mdc):.1f}" height="18" '
        f'rx="4" fill="{C["band"]}"/>',
        f'<line x1="{left}" x2="{right}" y1="{mid}" y2="{mid}" stroke="{C["axis"]}"/>',
        f'<line x1="{x(0):.1f}" x2="{x(0):.1f}" y1="{mid - 12}" y2="{mid + 12}" '
        f'stroke="{C["text_secondary"]}" stroke-width="1"/>',
        f'<circle cx="{x(delta):.1f}" cy="{mid}" r="7" fill="{color}" stroke="#fff" '
        f'stroke-width="1.5"><title>změna {escape(cz(delta, decimals))}{escape(unit_txt)}, '
        f'chyba měření ±{escape(cz(mdc, decimals))}{escape(unit_txt)}</title></circle>',
        _text(x(0), height - 4, f"chyba měření ±{cz(mdc, decimals)}{unit_txt}", size=10,
              anchor="middle"),
    ]
    return _svg(width, height, parts, label="Změna proti chybě měření")


def lactate_svg(chart: dict) -> str:
    """
    Laktátová křivka stupňovaného testu: laktát na stupních (body spojené čarou), u metody
    Dmax proložená křivka (čárkovaně), svislé čáry prahů (LT plně, VT čárkovaně) a v pozadí
    tréninkové zóny (pásma podle zatížení, číslo zóny nahoře). ``chart`` skládá
    reports/zones_report.py: stupne [(zatížení, laktát)], krivka, prahy, pasma, jednotka.
    """
    width, height = 680, 270
    left, right, top, bottom = 46, 18, 30, 44
    plot_w, plot_h = width - left - right, height - top - bottom
    points = chart["stupne"]
    unit, decimals = chart["jednotka"], chart["desetinna"]
    loads = [x for x, _ in points] + [p["zatizeni"] for p in chart["prahy"]]
    span = (max(loads) - min(loads)) or 1.0
    x_low, x_high = min(loads) - span * 0.04, max(loads) + span * 0.04
    lactates = [y for _, y in points] + [y for _, y in chart.get("krivka") or []]
    y_low, y_high = 0.0, max(max(lactates) * 1.1, 4.5)

    def x(value):
        return left + (value - x_low) / (x_high - x_low) * plot_w

    def y(value):
        return top + (y_high - value) / (y_high - y_low) * plot_h

    parts = [f'<rect x="0" y="0" width="{width}" height="{height}" fill="{C["surface"]}"/>']
    # zóny v pozadí: střídavě pásmo a podklad, číslo zóny nahoře
    for low, high, number in chart.get("pasma") or []:
        start = x(max(low if low is not None else x_low, x_low))
        end = x(min(high if high is not None else x_high, x_high))
        if end <= start:
            continue
        if number % 2:
            parts.append(f'<rect x="{start:.1f}" y="{top}" width="{end - start:.1f}" '
                         f'height="{plot_h}" fill="{C["band"]}"/>')
        parts.append(_text((start + end) / 2, top - 8, f"zóna {number}", size=10,
                           anchor="middle", color=C["text_secondary"]))
    # mřížka a osa y (laktát)
    for t in [t for t in nice_ticks(y_low, y_high) if y_low <= t <= y_high]:
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{y(t):.1f}" y2="{y(t):.1f}" '
                     f'stroke="{C["grid"]}" stroke-width="1"/>')
        parts.append(_text(left - 6, y(t) + 4, cz(t, _tick_decimals([t])), size=10,
                           anchor="end"))
    parts.append(_text(left - 38, top - 8, "laktát (mmol/l)", size=10))
    # osa x (zatížení)
    parts.append(f'<line x1="{left}" x2="{width - right}" y1="{top + plot_h}" '
                 f'y2="{top + plot_h}" stroke="{C["axis"]}" stroke-width="1"/>')
    x_ticks = [t for t in nice_ticks(x_low, x_high, 6) if x_low <= t <= x_high]
    for t in x_ticks:
        parts.append(_text(x(t), top + plot_h + 15, cz(t, _tick_decimals(x_ticks)), size=10,
                           anchor="middle"))
    parts.append(_text(width - right, height - 6, f"{chart['nazev_zatizeni']} ({unit})",
                       size=10, anchor="end"))
    # prahy: laktátové plnou čarou, ventilační čárkovaně; popisky střídavě, ať se nepřekryjí
    for index, mark in enumerate(sorted(chart["prahy"], key=lambda p: p["zatizeni"])):
        cx = x(mark["zatizeni"])
        lactate = mark["typ"] == "lt"
        color = C["series_2"] if lactate else C["text_secondary"]
        dash = "" if lactate else ' stroke-dasharray="5 3"'
        parts.append(f'<line x1="{cx:.1f}" x2="{cx:.1f}" y1="{top}" y2="{top + plot_h}" '
                     f'stroke="{color}" stroke-width="1.5"{dash}/>')
        parts.append(_text(cx + 3, top + 12 + (index % 2) * 13,
                           f"{mark['nazev']} {cz(mark['zatizeni'], decimals)}", size=10,
                           color=color, weight="600"))
    # proložená křivka (Dmax) a laktát na stupních
    if chart.get("krivka"):
        path = " ".join(f"{'M' if i == 0 else 'L'}{x(a):.1f},{y(b):.1f}"
                        for i, (a, b) in enumerate(chart["krivka"]))
        parts.append(f'<path d="{path}" fill="none" stroke="{C["series_1"]}" stroke-width="1.2" '
                     f'stroke-dasharray="4 3"/>')
    path = " ".join(f"{'M' if i == 0 else 'L'}{x(a):.1f},{y(b):.1f}"
                    for i, (a, b) in enumerate(points))
    parts.append(f'<path d="{path}" fill="none" stroke="{C["series_1"]}" stroke-width="2" '
                 f'stroke-linejoin="round"/>')
    for a, b in points:
        parts.append(f'<circle cx="{x(a):.1f}" cy="{y(b):.1f}" r="4" fill="{C["series_1"]}" '
                     f'stroke="{C["surface"]}" stroke-width="2"><title>'
                     f'{escape(cz(a, decimals))} {escape(unit)}: {escape(cz(b, 1))} mmol/l'
                     f'</title></circle>')
    return _svg(width, height, parts, label="Laktátová křivka a tréninkové zóny")


def _svg(width, height, parts, *, label) -> str:
    return mark_safe(
        f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" '
        f'aria-label="{escape(label)}" font-family="{FONT}" '
        f'xmlns="http://www.w3.org/2000/svg">' + "".join(parts) + "</svg>"
    )
