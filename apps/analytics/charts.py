"""
Grafy na kartě klienta.

Figura se skládá v Pythonu jako obyčejný slovník a do prohlížeče jde jako
JSON, kde ji vykreslí plotly.js. Python tedy nepotřebuje knihovnu plotly –
jen umět popsat, co se má nakreslit.

Barvy pocházejí z validované palety (kontrola na odlišitelnost při barvosleposti
a na kontrast vůči podkladu proběhla pro oba režimy). Identitu nikdy nenese
jen barva: série mají přímé popisky a překročený práh se hlásí textem
a značkou, ne červenou barvou.
"""

from dataclasses import dataclass

from apps.catalog.models import Direction
from apps.catalog.thresholds import UNSET, mdc_on, metric_mdc, resolve

# Slot 1 a 2 kategorické palety. Tmavý režim je samostatně nakrokovaný,
# ne automaticky zesvětlený – až aplikace dostane přepínač, použije se.
PALETTE = {
    "light": {
        "series_1": "#2a78d6",   # modrá – aktuální klient / levá strana
        "series_2": "#eb6834",   # oranžová – pravá strana
        "surface": "#fcfcfb",
        "text_primary": "#0b0b0b",
        "text_secondary": "#52514e",
        "muted": "#898781",
        "grid": "#e1e0d9",
        "axis": "#c3c2b7",
        "band": "rgba(137,135,129,0.14)",
        "baseline_band": "rgba(42,120,214,0.10)",
    },
    "dark": {
        "series_1": "#3987e5",
        "series_2": "#d95926",
        "surface": "#1a1a19",
        "text_primary": "#ffffff",
        "text_secondary": "#c3c2b7",
        "muted": "#898781",
        "grid": "#2c2c2a",
        "axis": "#383835",
        "band": "rgba(137,135,129,0.20)",
        "baseline_band": "rgba(57,135,229,0.16)",
    },
}

# Stavová barva je vyhrazená – nikdy neslouží jako „další série“.
# Doprovází ji značka a text v tabulce, aby stav nenesla jen barva.
STATUS_WARNING = "#fab219"

FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'


def cz(value: float, decimals: int = 2) -> str:
    """Číslo s desetinnou čárkou – pro popisky, které skládáme sami."""
    return f"{value:.{decimals}f}".replace(".", ",")


@dataclass
class ChartSpec:
    """Hotová figura pro plotly.js plus popisky, které patří vedle grafu."""

    element_id: str
    figure: dict
    title: str
    subtitle: str = ""
    note: str = ""
    figure_dark: dict | None = None   # táž figura v barvách tmavého režimu
    klic: str = ""                    # ukazatel a upřesnění – graf jde ve zprávě skrýt


def both_themes(build):
    """Graf pro světlý i tmavý režim – prohlížeč si vybere podle přepínače."""
    spec = build("light")
    spec.figure_dark = build("dark").figure
    return spec


def _base_layout(colors: dict, *, height: int, y_title: str = "") -> dict:
    return {
        "height": height,
        "margin": {"l": 56, "r": 16, "t": 8, "b": 40},
        # Průhledné pozadí: graf leží na kartě, jejíž barvu určuje vzhled
        # aplikace (světlý / tmavý režim).
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(0,0,0,0)",
        "font": {"family": FONT, "size": 12, "color": colors["text_secondary"]},
        # České oddělovače: desetinná čárka, tisíce mezerou. Bez tohohle
        # by graf psal 9.8 a tabulka vedle něj 9,8.
        "separators": ", ",
        "hovermode": "x unified",
        "showlegend": False,
        "xaxis": {
            "showgrid": False,
            "linecolor": colors["axis"],
            "tickcolor": colors["axis"],
            "tickfont": {"color": colors["muted"]},
        },
        "yaxis": {
            "title": {"text": y_title, "font": {"color": colors["muted"], "size": 11}},
            "gridcolor": colors["grid"],
            "zeroline": False,
            "linecolor": colors["axis"],
            "tickfont": {"color": colors["muted"]},
        },
    }


def qualifier_label(qualifiers: dict | None) -> str:
    """Čitelný popisek kvalifikátorů, např. „levá · koncentricky · 210°/s“."""
    if not qualifiers:
        return ""
    from apps.measurements.models import Mode, Side

    bits = []
    if segment := qualifiers.get("segment"):
        bits.append(segment)
    side = qualifiers.get("side")
    if side and side != Side.BILATERAL:
        bits.append(Side(side).label.lower())
    if mode := qualifiers.get("mode"):
        bits.append(Mode(mode).label.lower())
    if (speed := qualifiers.get("speed")) is not None:
        bits.append(f"{speed:g}°/s")
    return " · ".join(bits)


def _element_id(prefix: str, metric, qualifiers: dict | None) -> str:
    """
    Unikátní id figury. Jedna metrika má víc řad (strana, režim, rychlost),
    takže samotný kód metriky nestačí – dva divy se stejným id by se
    vykreslily přes sebe.
    """
    q = qualifiers or {}
    speed = "" if q.get("speed") is None else f"{q['speed']:g}"
    parts = [prefix, metric.code, q.get("side", ""), q.get("mode", ""),
             speed, q.get("segment", "")]
    return "-".join(p for p in parts if p)


def trend_chart(metric, points, *, qualifiers=None, norm=None, goal=None, season_from=None,
                band=None, baseline=None, theme: str = "light", mdc=None) -> ChartSpec:
    """
    Vývoj jedné metriky v čase proti normě.

    ``points`` je seznam (datum, hodnota) seřazený od nejstaršího.
    Norma se kreslí jako pásmo průměr ± SD za čarou – je to kontext,
    ne druhá série, takže zůstává neutrálně šedá a nesoupeří o pozornost.
    ``goal`` (cílová hodnota) je čárkovaná vodorovná čára s popiskem,
    ``season_from`` (datum) tečkovaná svislá čára „začátek sezóny“.
    ``band`` je interní reference laboratoře (apps/analytics/reference.Band):
    kreslí se stejně šedě jako norma, ale jen když není norma s průměrem ± SD
    (ta se kreslí jako pásmo) – dvě pásma přes sebe by nešla číst. Patří jen do laboratoře, ne do zprávy.
    ``baseline`` (datum, hodnota) je výchozí měření: od jeho dne čárkovaná
    čára a modré pásmo ± MDC – bod uvnitř pásma se od výchozího neliší víc
    než chyba měření.
    """
    colors = PALETTE[theme]
    dates = [d.isoformat() for d, _ in points]
    values = [v for _, v in points]
    unit = f" {metric.unit}" if metric.unit else ""

    traces = []
    note = ""
    shapes, annotations = [], []

    if goal is not None:
        traces.append({
            "type": "scatter", "x": [dates[0], dates[-1]], "y": [goal, goal], "mode": "lines",
            "line": {"color": colors["text_secondary"], "width": 1.5, "dash": "dash"},
            "hovertemplate": f"cíl {cz(goal, metric.decimals)}{unit}<extra></extra>",
            "name": "cíl", "showlegend": False,
        })
        annotations.append({
            "x": dates[-1], "y": goal, "xanchor": "right", "yanchor": "bottom", "showarrow": False,
            "text": f"cíl {cz(goal, metric.decimals)}{unit}",
            "font": {"size": 11, "color": colors["text_secondary"]},
        })
    if season_from is not None and len(points) > 1 and points[0][0] < season_from <= points[-1][0]:
        shapes.append({
            "type": "line", "xref": "x", "yref": "paper", "x0": season_from.isoformat(),
            "x1": season_from.isoformat(), "y0": 0, "y1": 1,
            "line": {"color": colors["muted"], "width": 1, "dash": "dot"},
        })
        annotations.append({
            "x": season_from.isoformat(), "y": 1, "xref": "x", "yref": "paper", "xanchor": "left",
            "yanchor": "top", "showarrow": False, "text": "začátek sezóny",
            "font": {"size": 10, "color": colors["muted"]},
        })

    if norm is not None and norm.mean is not None and norm.sd:
        low, high = norm.mean - norm.sd, norm.mean + norm.sd
        traces.append({
            "type": "scatter", "x": dates + dates[::-1],
            "y": [high] * len(dates) + [low] * len(dates),
            "mode": "lines", "fill": "toself", "fillcolor": colors["band"],
            "line": {"width": 0}, "hoverinfo": "skip",
            "name": "pásmo normy", "showlegend": False,
        })
        traces.append({
            "type": "scatter", "x": dates, "y": [norm.mean] * len(dates),
            "mode": "lines",
            "line": {"color": colors["muted"], "width": 1, "dash": "dot"},
            "hovertemplate": f"norma {cz(norm.mean, metric.decimals)}{unit}<extra></extra>",
            "name": "norma",
        })
        note = f"Pásmo = průměr ± SD normy. Zdroj: {norm.source_citation}"
    elif band is not None:
        traces.append({
            "type": "scatter", "x": dates + dates[::-1],
            "y": [band.p75] * len(dates) + [band.p25] * len(dates),
            "mode": "lines", "fill": "toself", "fillcolor": colors["band"],
            "line": {"width": 0}, "hoverinfo": "skip",
            "name": "interní pásmo", "showlegend": False,
        })
        traces.append({
            "type": "scatter", "x": dates, "y": [band.p50] * len(dates),
            "mode": "lines",
            "line": {"color": colors["muted"], "width": 1, "dash": "dot"},
            "hovertemplate": f"medián laboratoře {band.median_txt}{unit}<extra></extra>",
            "name": "medián laboratoře",
        })
        note = (f"Šedé pásmo = interní reference laboratoře (P25–P75, tečkovaně medián): "
                f"{band.group_text}, n = {band.n}. Jen pro orientaci, necitovatelné.")

    base_extent = []
    if baseline is not None and points[0][0] <= baseline[0] < points[-1][0]:
        base_day, base = baseline[0].isoformat(), baseline[1]
        span = [base_day, dates[-1]]
        # MDC pro klienta (řada ji nese), jinak obecná hodnota ukazatele
        band_mdc = (mdc.value if hasattr(mdc, "value")
                    else (mdc if mdc is not None else metric_mdc(metric)))
        if band_mdc:
            low, high = base - band_mdc, base + band_mdc
            base_extent = [low, high]
            traces.append({
                "type": "scatter", "x": span + span[::-1], "y": [high, high, low, low],
                "mode": "lines", "fill": "toself", "fillcolor": colors["baseline_band"],
                "line": {"width": 0}, "hoverinfo": "skip",
                "name": "výchozí ± MDC", "showlegend": False,
            })
        traces.append({
            "type": "scatter", "x": span, "y": [base, base], "mode": "lines",
            "line": {"color": colors["series_1"], "width": 1, "dash": "dash"},
            "hovertemplate": f"výchozí měření {cz(base, metric.decimals)}{unit}<extra></extra>",
            "name": "výchozí měření", "showlegend": False,
        })
        annotations.append({
            "x": base_day, "y": base, "xanchor": "left", "yanchor": "top", "showarrow": False,
            "text": "výchozí ± MDC" if band_mdc else "výchozí",
            "font": {"size": 10, "color": colors["series_1"]},
        })
        note = (note + " " if note else "") + (
            "Modré pásmo = výchozí měření ± MDC: změna uvnitř pásma je v chybě měření."
            if band_mdc else "Čárkovaně výchozí měření." if not mdc_on(mdc) else
            "Čárkovaně výchozí měření; u ukazatele není určená chyba měření, takže nejde říct, "
            "zda je změna skutečná.")

    traces.append({
        "type": "scatter", "x": dates, "y": values, "mode": "lines+markers+text",
        "line": {"color": colors["series_1"], "width": 2},
        "marker": {"size": 9, "color": colors["series_1"],
                   "line": {"width": 2, "color": colors["surface"]}},
        # Přímý popisek jen u krajních bodů – číslo u každého bodu je šum.
        "text": [_edge_label(i, values, metric) for i in range(len(values))],
        "textposition": "top center",
        "textfont": {"color": colors["text_secondary"], "size": 11},
        "cliponaxis": False,
        "hovertemplate": "%{x}<br>%{y:." + str(metric.decimals) + "f}" + unit + "<extra></extra>",
        "name": metric.name,
    })

    layout = _base_layout(colors, height=240,
                          y_title="" if metric.unit in ("", "-") else metric.unit)
    # Krátké období: den a měsíc, jinak by osa opakovala „09/2026“ pětkrát.
    span_days = (points[-1][0] - points[0][0]).days if len(points) > 1 else 0
    layout["xaxis"]["tickformat"] = "%d.%m." if span_days < 90 else "%m/%Y"
    layout["xaxis"]["nticks"] = 6
    layout["yaxis"]["range"] = _y_range(metric, values + ([goal] if goal is not None else [])
                                        + base_extent, norm, band=band)
    if shapes:
        layout["shapes"] = shapes
    if annotations:
        layout["annotations"] = annotations
    label = qualifier_label(qualifiers)
    return ChartSpec(
        element_id=_element_id("trend", metric, qualifiers),
        figure={"data": traces, "layout": layout},
        title=f"{metric.name} — {label}" if label else metric.name,
        subtitle=trend_subtitle(metric, values, UNSET if mdc is None else mdc),
        note=note,
    )


def _y_range(metric, values: list, norm, band=None) -> list | None:
    """
    Rozsah svislé osy.

    Useknutá osa je nejčastější způsob, jak z grafu udělat lež: kolísání
    v řádu chyby měření vypadá jako dramatický vývoj. Osa proto pokrývá
    aspoň trojnásobek MDC – změna pod chybou měření pak i vypadá malá.
    """
    low, high = min(values), max(values)
    if norm is not None and norm.mean is not None and norm.sd:
        low = min(low, norm.mean - norm.sd)
        high = max(high, norm.mean + norm.sd)
    elif band is not None:
        low, high = min(low, band.p25), max(high, band.p75)

    span = high - low
    minimum_span = (metric_mdc(metric) or 0) * 3
    if span < minimum_span:
        middle = (high + low) / 2
        low, high = middle - minimum_span / 2, middle + minimum_span / 2
        span = minimum_span
    if span == 0:
        return None

    padding = span * 0.18
    return [low - padding, high + padding]


def _edge_label(index: int, values: list, metric) -> str:
    if index not in (0, len(values) - 1):
        return ""
    return cz(values[index], metric.decimals)


def trend_subtitle(metric, values: list, mdc=UNSET) -> str:
    """Slovní shrnutí trendu. Bez MDC se nic netvrdí. ``mdc`` = hodnota pro klienta."""
    if len(values) < 2:
        return "jediné měření – trend zatím nelze posoudit"

    delta = values[-1] - values[0]
    if round(delta, metric.decimals) == 0:
        return "beze změny mezi prvním a posledním měřením"
    unit = "" if metric.unit in ("", "-") else f" {metric.unit}"      # poměr nemá jednotku
    if not mdc_on(mdc):                 # MDC vypnuté (Co aplikace ukazuje) – jen o kolik
        return f"změna {_delta(delta, metric)}{unit} mezi prvním a posledním měřením"
    limit = resolve(metric, mdc)
    if limit is None:
        return (f"změna {_delta(delta, metric)}{unit} – zatím nejde říct, jestli je skutečná "
                f"(u ukazatele není určená chyba měření)")
    if abs(delta) < limit:
        return (f"změna {_delta(delta, metric)}{unit} je v pásmu chyby měření "
                f"(±{cz(limit, metric.decimals)}{unit})")

    if metric.direction == Direction.HIGHER:
        word = "zlepšení" if delta > 0 else "zhoršení"
    elif metric.direction == Direction.LOWER:
        word = "zlepšení" if delta < 0 else "zhoršení"
    else:
        word = "posun"
    return (f"{word} o {cz(abs(delta), metric.decimals)}{unit} "
            f"(víc než chyba měření {cz(limit, metric.decimals)}{unit})")


def _delta(value: float, metric) -> str:
    return f"{'+' if value > 0 else '−'}{cz(abs(value), metric.decimals)}"


def asymmetry_chart(rows, *, threshold_pct: float = 10.0, limit: int = 10,
                    theme: str = "light") -> ChartSpec:
    """
    Rozdíl mezi stranami v procentech.

    Vynáší se INDEX, ne absolutní hodnoty. Newtony z IMTP, kilogramy
    stisku a bezrozměrný poměr IR/ER na jedné ose znamenají, že je vidět
    jen ta největší veličina a zbytek splyne s nulou. Procentní rozdíl
    je naopak společná míra pro všechny metriky.

    Směr nese poloha vůči nule (vlevo = vyšší hodnota vpravo), ne barva –
    červená by tady znamenala „pravá strana je špatně“, což není pravda.
    Barvou se hlásí jen překročení prahu, a to je navíc napsané v tabulce
    pod grafem.
    """
    colors = PALETTE[theme]
    rows = sorted(rows, key=lambda r: abs(r["index_pct"]), reverse=True)[:limit]
    rows = list(reversed(rows))   # největší odchylka nahoře

    labels = [_row_label(r) for r in rows]
    values = [r["index_pct"] for r in rows]
    over = [abs(v) > threshold_pct for v in values]

    traces = [{
        "type": "bar", "orientation": "h", "y": labels, "x": values,
        "marker": {
            "color": [STATUS_WARNING if flag else colors["series_1"] for flag in over],
            "line": {"width": 2, "color": colors["surface"]},
        },
        "text": [f"{'+' if v > 0 else '−'}{cz(abs(v), 1)} %" for v in values],
        "textposition": "outside",
        "textfont": {"color": colors["text_secondary"], "size": 11},
        "cliponaxis": False,
        "customdata": [[r["left"], r["right"]] for r in rows],
        "hovertemplate": ("levá %{customdata[0]:.2f} · pravá %{customdata[1]:.2f}"
                          "<br>rozdíl %{x:+.1f} %<extra></extra>"),
        "name": "rozdíl L−P",
    }]

    limit_span = max([abs(v) for v in values] + [threshold_pct]) * 1.45
    layout = _base_layout(colors, height=max(190, 40 * len(rows) + 70))
    layout.update({
        "bargap": 0.45,
        "hovermode": "closest",
        "margin": {"l": 210, "r": 40, "t": 16, "b": 42},
        "shapes": [
            # pásmo tolerance – co je uvnitř, není nález
            {"type": "rect", "xref": "x", "yref": "paper",
             "x0": -threshold_pct, "x1": threshold_pct, "y0": 0, "y1": 1,
             "fillcolor": colors["band"], "line": {"width": 0}, "layer": "below"},
            {"type": "line", "xref": "x", "yref": "paper",
             "x0": 0, "x1": 0, "y0": 0, "y1": 1,
             "line": {"color": colors["axis"], "width": 1}},
        ],
    })
    layout["xaxis"].update({
        "title": {"text": "rozdíl levá − pravá (%)",
                  "font": {"color": colors["muted"], "size": 11}},
        "range": [-limit_span, limit_span],
        "gridcolor": colors["grid"], "showgrid": True, "zeroline": False,
        "ticksuffix": " %",
    })
    layout["yaxis"].update({"automargin": True, "gridcolor": "rgba(0,0,0,0)"})

    pocet = sum(over)
    return ChartSpec(
        element_id="asymetrie",
        figure={"data": traces, "layout": layout},
        title="Asymetrie levá / pravá",
        subtitle=(f"{pocet} z {len(rows)} zobrazených nad prahem {threshold_pct:g} %"
                  if rows else "žádná oboustranná měření"),
        note=(f"Šedé pásmo = tolerance ±{cz(threshold_pct, 0)} %. Sloupec vlevo od nuly "
              f"znamená vyšší hodnotu vpravo."),
    )


def _row_label(row) -> str:
    label = qualifier_label(row["qualifiers"])
    return f"{row['metric'].name}<br>{label}" if label else row["metric"].name
