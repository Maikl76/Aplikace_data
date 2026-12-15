"""
Postava jako statické SVG – stejná kresba na kartě sportovce, v portálu trenéra
i ve zprávě (PDF z WeasyPrintu JavaScript nespouští).

Podklad podle pohlaví sportovce: ilustrace muže nebo ženy (``FIGURES``,
obrázky ve static/img/postava) s průsvitnými značkami stavů; neuvedené pohlaví
→ neutrální kresba z jednoduchých tvarů. Pohled zezadu: levá strana sportovce
je vlevo (není potřeba přepočítávat zrcadlově) a jsou vidět záda. Tvar se podle
čísel nemění. Barvu nese stav místa (``body_map.KINDS``) a vedle barvy je vždy
i text – popisek s vodicí čarou a ``<title>`` při najetí myší.

Barvy: atributy ``fill``/``stroke`` jsou pro PDF (světlé); v aplikaci je přebíjí
třídy ``pm-*`` a ``pmo-*`` z app.css (proměnné motivu, takže i tmavý režim).
"""

import math

from django.utils.html import escape
from django.utils.safestring import mark_safe

from apps.analytics.body_map import KINDS, PRECEDENCE

WIDTH, HEIGHT = 360, 440
TEXT, MUTED = "#1f2329", "#6b7079"
FONT = 'system-ui, -apple-system, &quot;Segoe UI&quot;, sans-serif'

COLORS = {
    "base": ("#eef0f3", "#c9ccd3"),
    "older": ("#e8f0fb", "#9dbbe3"),
    "recent": ("#cfe1f7", "#2a78d6"),
    "value": ("#cfe1f7", "#2a78d6"),
    "pair": ("#e2e5ea", "#8d939e"),
    "noise": ("#e2e5ea", "#8d939e"),
    "unknown": ("#f1f2f4", "#a5aab3"),
    "plain": ("#e2e5ea", "#8d939e"),
    "better": ("#cdeedb", "#1f8a4c"),
    "shift": ("#dbe8fb", "#2a78d6"),
    "warn": ("#fde6b5", "#b7791f"),
    "worse": ("#fde6b5", "#b7791f"),
    "restriction": ("#f9d3cf", "#c2372f"),
}


def _taper(p1, r1, p2, r2) -> str:
    """Končetina: úsečka se zaoblenými konci, na jednom konci širší."""
    (x1, y1), (x2, y2) = p1, p2
    length = math.hypot(x2 - x1, y2 - y1)
    nx, ny = -(y2 - y1) / length, (x2 - x1) / length
    a1, b1 = (x1 + nx * r1, y1 + ny * r1), (x1 - nx * r1, y1 - ny * r1)
    a2, b2 = (x2 + nx * r2, y2 + ny * r2), (x2 - nx * r2, y2 - ny * r2)
    return (f'<path d="M{a1[0]:.1f},{a1[1]:.1f} L{a2[0]:.1f},{a2[1]:.1f} '
            f'A{r2},{r2} 0 0 0 {b2[0]:.1f},{b2[1]:.1f} L{b1[0]:.1f},{b1[1]:.1f} '
            f'A{r1},{r1} 0 0 0 {a1[0]:.1f},{a1[1]:.1f} Z"/>')


def _ellipse(cx, cy, rx, ry) -> str:
    return f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}"/>'


def _mirror(x: float) -> float:
    return 2 * 180 - x


def _limb(side: str, p1, r1, p2, r2) -> str:
    if side == "R":
        p1, p2 = (_mirror(p1[0]), p1[1]), (_mirror(p2[0]), p2[1])
    return _taper(p1, r1, p2, r2)


def _ell(side: str, cx, cy, rx, ry) -> str:
    return _ellipse(_mirror(cx) if side == "R" else cx, cy, rx, ry)


# Tvary postavy (pohled zezadu, osa x = 180; levá strana sportovce vlevo).
SHAPES = {
    "trup": ['<path d="M146,86 Q180,77 214,86 L210,150 Q208,176 204,196 L156,196 '
             'Q152,176 150,150 Z"/>'],
    "zada": ['<rect x="176" y="90" width="8" height="104" rx="4"/>'],
    "hlava": [_ellipse(180, 40, 19, 23), '<rect x="172" y="60" width="16" height="16" rx="5"/>'],
}
for _s in ("L", "R"):
    SHAPES[f"kycel-{_s}"] = [_ell(_s, 166, 214, 16, 18)]
    SHAPES[f"stehno-{_s}"] = [_limb(_s, (166, 232), 15, (164, 300), 11)]
    SHAPES[f"koleno-{_s}"] = [_ell(_s, 164, 312, 11, 11)]
    SHAPES[f"lytko-{_s}"] = [_limb(_s, (164, 324), 11, (166, 384), 7)]
    SHAPES[f"kotnik-{_s}"] = [_ell(_s, 166, 397, 9, 10)]
    SHAPES[f"nadlokti-{_s}"] = [_limb(_s, (133, 104), 11, (124, 160), 9)]
    SHAPES[f"predlokti-{_s}"] = [_limb(_s, (123, 166), 9, (116, 220), 7),
                                 _ell(_s, 115, 234, 8, 11)]
    SHAPES[f"rameno-{_s}"] = [_ell(_s, 137, 93, 14, 14)]

# Pořadí kreslení: ramena a hlava navrchu, páteř přes trup.
ORDER = (["trup", "zada"]
         + [f"{part}-{s}" for part in ("kycel", "stehno", "koleno", "lytko", "kotnik",
                                       "nadlokti", "predlokti", "rameno") for s in ("L", "R")]
         + ["hlava"])

# Které tvary patří místu z body_map.place_keys.
PLACE_SHAPES = {"hlava": ["hlava"], "trup": ["trup"], "zada": ["zada"]}
for _s in ("L", "R"):
    PLACE_SHAPES.update({
        f"rameno-{_s}": [f"rameno-{_s}"],
        f"paze-{_s}": [f"nadlokti-{_s}", f"predlokti-{_s}"],
        f"predlokti-{_s}": [f"predlokti-{_s}"],
        f"kycel-{_s}": [f"kycel-{_s}"],
        f"noha-{_s}": [f"stehno-{_s}", f"koleno-{_s}", f"lytko-{_s}", f"kotnik-{_s}"],
        f"stehno-{_s}": [f"stehno-{_s}"],
        f"koleno-{_s}": [f"koleno-{_s}"],
        f"lytko-{_s}": [f"lytko-{_s}"],
        f"kotnik-{_s}": [f"kotnik-{_s}"],
    })
# Místo, které tvar zastupuje, když na něm nic není (klik na prázdné místo).
SHAPE_PLACE = {shape: shape for shape in ORDER}
for _s in ("L", "R"):
    SHAPE_PLACE[f"nadlokti-{_s}"] = f"paze-{_s}"

# Kam vede vodicí čára popisku (souřadnice levé strany; pravá zrcadlově).
ANCHORS = {"hlava": (180, 38), "trup": (200, 122), "zada": (180, 172)}
_LEFT_ANCHORS = {"rameno": (137, 93), "paze": (128, 134), "predlokti": (119, 200),
                 "kycel": (166, 214), "noha": (165, 262), "stehno": (165, 272),
                 "koleno": (164, 312), "lytko": (165, 352), "kotnik": (166, 397)}
for _part, (_ax, _ay) in _LEFT_ANCHORS.items():
    ANCHORS[f"{_part}-L"] = (_ax, _ay)
    ANCHORS[f"{_part}-R"] = (_mirror(_ax), _ay)

LEFT_EDGE, RIGHT_EDGE = 104, 256        # kde končí popisky vlevo / začínají vpravo
LABEL_H, LABEL_GAP = 15, 3


def _column(place: str) -> str:
    if place.endswith("-L") or place == "zada":
        return "left"
    return "right"


def _text_width(text: str, size: float) -> float:
    return sum(size * (0.62 if c in "↑↓↕≈" else 0.53 if c.isupper() else 0.5)
               for c in text)


def _layout(labels: list[dict]) -> None:
    """Popisky ve sloupci pod sebe bez překryvu, co nejblíž svému místu."""
    labels.sort(key=lambda item: item["anchor"][1])
    step = LABEL_H + LABEL_GAP
    prev = -math.inf
    for item in labels:
        item["y"] = max(item["anchor"][1], prev + step)
        prev = item["y"]
    bottom = HEIGHT - 34
    nxt = math.inf
    for item in reversed(labels):
        item["y"] = min(item["y"], bottom, nxt - step)
        nxt = item["y"]
    for item in labels:
        item["y"] = max(item["y"], 12)


def _attrs(kind: str) -> str:
    fill, stroke = COLORS.get(kind, COLORS["base"])
    dash = ' stroke-dasharray="3 2"' if kind == "unknown" else ""
    return f'class="pm pm-{kind}" fill="{fill}" stroke="{stroke}" stroke-width="1.2"{dash}'


def _shape_states(states: dict) -> dict:
    """Stav tvaru: nejdůležitější z míst, která tvar pokrývají → {tvar: (místo, stav)}."""
    shape_state = {}
    for place, state in states.items():
        for shape in PLACE_SHAPES.get(place, []):
            old = shape_state.get(shape)
            if old is None or PRECEDENCE.index(state["kind"]) < PRECEDENCE.index(old[1]["kind"]):
                shape_state[shape] = (place, state)
    return shape_state


def _labels(states: dict, anchors: dict, *, left_edge: float, right_edge: float) -> list[str]:
    """Popisky ve dvou sloupcích s vodicí čarou k místu na postavě."""
    parts = []
    columns = {"left": [], "right": []}
    for place, state in states.items():
        if state.get("label") and place in anchors:
            columns[_column(place)].append({"place": place, "state": state,
                                            "anchor": anchors[place]})
    for side, items in columns.items():
        _layout(items)
        for item in items:
            text, kind = item["state"]["label"], item["state"]["kind"]
            size = 10 if _text_width(text, 10) <= 86 else 9
            width = _text_width(text, size) + 12
            y = item["y"]
            x0 = left_edge - width if side == "left" else right_edge
            edge = left_edge if side == "left" else right_edge
            ax, ay = item["anchor"]
            fill, stroke = COLORS.get(kind, COLORS["base"])
            parts.append(
                f'<g class="pm-popisek" data-oblast="{escape(item["place"])}">'
                f'<line x1="{edge:.1f}" y1="{y:.1f}" x2="{ax:.1f}" y2="{ay:.1f}" '
                f'stroke="{MUTED}" stroke-width="0.8" class="pm-vodici"/>'
                f'<circle cx="{ax:.1f}" cy="{ay:.1f}" r="2" fill="{MUTED}" class="pm-bod"/>'
                f'<rect x="{x0:.1f}" y="{y - LABEL_H / 2:.1f}" width="{width:.1f}" '
                f'height="{LABEL_H}" rx="7.5" class="pm-stitek pm-{kind}" fill="{fill}" '
                f'stroke="{stroke}" stroke-width="1"/>'
                f'<text x="{x0 + width / 2:.1f}" y="{y + 3.5:.1f}" font-size="{size}" '
                f'text-anchor="middle" fill="{TEXT}" class="pm-text">{escape(text)}</text>'
                "</g>")
    return parts


def _caption(center: float) -> str:
    return (f'<text x="{center - 42}" y="418" font-size="12" font-weight="600" fill="{MUTED}" '
            f'text-anchor="middle" class="pm-muted">L</text>'
            f'<text x="{center + 42}" y="418" font-size="12" font-weight="600" fill="{MUTED}" '
            f'text-anchor="middle" class="pm-muted">P</text>'
            f'<text x="{center}" y="434" font-size="10" fill="{MUTED}" text-anchor="middle" '
            f'class="pm-muted">pohled zezadu – levá strana je vlevo</text>')


def _wrap(width: float, layer: dict | None, states: dict, parts: list[str], *,
          kind: str) -> str:
    title = (layer or {}).get("title", "Postava")
    summary = "; ".join(f"{s['title']}" for s in states.values() if s.get("title"))[:900]
    aria = escape(f"Postava – {title}" + (f": {summary}" if summary else ""))
    return mark_safe(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {HEIGHT}" width="100%" '
        f'class="postava-svg" data-postava="{kind}" role="img" aria-label="{aria}" '
        f'font-family="{FONT}"><title>{aria}</title>' + "".join(parts) + "</svg>")


def body_svg(layer: dict | None, *, labels: bool = True, caption: bool = True,
             figure: dict | None = None, href: str = "") -> str:
    """
    Postava s vrstvou z ``body_map`` (stav místa → barva, popisky). Bez vrstvy prázdná.
    S ``figure`` (FIGURES) je podkladem obrázek postavy (``href``) a stav nesou
    průsvitné značky přes něj; jinak neutrální kresba z tvarů.
    """
    if figure is not None:
        return _image_svg(layer, figure, href, labels=labels, caption=caption)
    states = (layer or {}).get("states", {})
    parts = []
    shape_state = _shape_states(states)
    for shape in ORDER:
        place, state = shape_state.get(shape, (SHAPE_PLACE[shape], None))
        kind = state["kind"] if state else "base"
        title = state["title"] if state and state.get("title") else ""
        parts.append(f'<g {_attrs(kind)} data-oblast="{escape(place)}">'
                     + (f"<title>{escape(title)}</title>" if title else "")
                     + "".join(SHAPES[shape]) + "</g>")
    if labels:
        parts += _labels(states, ANCHORS, left_edge=LEFT_EDGE, right_edge=RIGHT_EDGE)
    if caption:
        parts.append(_caption(180))
    return _wrap(WIDTH, layer, states, parts, kind="kresba")


# --- postava z obrázku (muž, žena) --------------------------------------------------------
# Podklad: static/img/postava/<soubor>.webp (aplikace, průhledné pozadí) a .jpg (zpráva
# a PDF, bílé pozadí) – postava zezadu, 1000 px vysoká, zesvětlená, aby přes ni vynikly
# barvy stavů. Tvary značek jsou v pixelech obrázku pro levou stranu sportovce (vlevo);
# pravá strana se zrcadlí podle svislé osy obrázku. Typ záznamu: ("e", cx, cy, rx, ry)
# elipsa, ("c", x1, y1, r1, x2, y2, r2) končetina se zaoblenými konci.
IMG_WIDTH, IMG_TOP, IMG_SCALE = 400, 12, 0.4      # obrázek 1000 px → 400 jednotek
IMG_LEFT_EDGE, IMG_RIGHT_EDGE = 104, 296
CENTER_PARTS = ("hlava", "trup", "zada")
FAINT = ("pair", "noise", "unknown", "plain", "older")     # neutrální stavy jen naznačit

FIGURES = {
    "M": {
        "file": "muz-zezadu", "width": 450, "label": "mužská postava",
        "parts": {
            "hlava": [("e", 225, 63, 45, 50)],
            "trup": [("e", 225, 338, 74, 112)],
            "zada": [("c", 225, 200, 9, 225, 455, 9)],
            "rameno": [("e", 108, 255, 30, 30)],
            "nadlokti": [("c", 99, 290, 22, 77, 432, 18)],
            "predlokti": [("c", 74, 452, 18, 50, 525, 13), ("e", 43, 570, 22, 36)],
            "kycel": [("e", 181, 515, 44, 52)],
            "stehno": [("c", 185, 582, 34, 189, 715, 26)],
            "koleno": [("e", 189, 755, 25, 25)],
            "lytko": [("c", 189, 790, 26, 192, 902, 16)],
            "kotnik": [("e", 193, 945, 22, 26)],
        },
        "anchors": {"hlava": (225, 63), "trup": (262, 330), "zada": (225, 400),
                    "rameno": (108, 255), "paze": (88, 360), "predlokti": (58, 505),
                    "kycel": (181, 515), "noha": (186, 650), "stehno": (186, 650),
                    "koleno": (189, 755), "lytko": (190, 845), "kotnik": (193, 945)},
    },
    "F": {
        "file": "zena-zezadu", "width": 435, "label": "ženská postava",
        "parts": {
            "hlava": [("e", 217, 60, 43, 52)],
            "trup": [("e", 217, 330, 70, 108)],
            "zada": [("c", 217, 195, 9, 217, 445, 9)],
            "rameno": [("e", 113, 250, 28, 28)],
            "nadlokti": [("c", 100, 290, 20, 75, 438, 16)],
            "predlokti": [("c", 72, 455, 16, 52, 525, 12), ("e", 41, 565, 21, 34)],
            "kycel": [("e", 174, 500, 44, 52)],
            "stehno": [("c", 174, 575, 34, 178, 715, 25)],
            "koleno": [("e", 178, 755, 24, 24)],
            "lytko": [("c", 178, 790, 24, 182, 900, 15)],
            "kotnik": [("e", 187, 945, 21, 25)],
        },
        "anchors": {"hlava": (217, 60), "trup": (252, 320), "zada": (217, 395),
                    "rameno": (113, 250), "paze": (88, 360), "predlokti": (60, 500),
                    "kycel": (174, 500), "noha": (176, 645), "stehno": (176, 645),
                    "koleno": (178, 755), "lytko": (180, 845), "kotnik": (187, 945)},
    },
}


def figure_for(subject) -> dict | None:
    """Postava z obrázku podle pohlaví sportovce; neuvedené pohlaví → neutrální kresba."""
    return FIGURES.get(getattr(subject, "sex", ""))


def _image_svg(layer, fig, href, *, labels: bool, caption: bool) -> str:
    states = (layer or {}).get("states", {})
    scale, width = IMG_SCALE, fig["width"]
    x0 = IMG_WIDTH / 2 - width * scale / 2

    def pt(x, y):
        return x0 + x * scale, IMG_TOP + y * scale

    def draw(specs, mirror: bool) -> str:
        out = []
        for spec in specs:
            mx = (lambda x: width - x) if mirror else (lambda x: x)
            if spec[0] == "e":
                _, cx, cy, rx, ry = spec
                x, y = pt(mx(cx), cy)
                out.append(_ellipse(round(x, 1), round(y, 1), round(rx * scale, 1),
                                    round(ry * scale, 1)))
            else:
                _, x1, y1, r1, x2, y2, r2 = spec
                out.append(_taper(pt(mx(x1), y1), round(r1 * scale, 1), pt(mx(x2), y2),
                                  round(r2 * scale, 1)))
        return "".join(out)

    shapes, anchors = {}, {}
    for part, specs in fig["parts"].items():
        if part in CENTER_PARTS:
            shapes[part] = draw(specs, False)
        else:
            shapes[f"{part}-L"], shapes[f"{part}-R"] = draw(specs, False), draw(specs, True)
    for part, (x, y) in fig["anchors"].items():
        if part in CENTER_PARTS:
            anchors[part] = pt(x, y)
        else:
            anchors[f"{part}-L"], anchors[f"{part}-R"] = pt(x, y), pt(width - x, y)
    parts = [f'<image href="{escape(href)}" x="{x0:.1f}" y="{IMG_TOP}" '
             f'width="{width * scale:.1f}" height="{1000 * scale:.1f}" '
             f'preserveAspectRatio="none" class="pm-podklad"><title>{fig["label"]} zezadu'
             f'</title></image>']
    shape_state = _shape_states(states)
    for shape in ORDER:
        if shape not in shape_state:
            continue                                # bez dat čistá postava
        place, state = shape_state[shape]
        kind = state["kind"]
        _, stroke = COLORS.get(kind, COLORS["base"])
        dash = ' stroke-dasharray="4 3"' if kind == "unknown" else ""
        title = state.get("title") or ""
        opacity = "0.2" if kind in FAINT else "0.42"
        parts.append(f'<g class="pmo pmo-{kind}" fill="{stroke}" fill-opacity="{opacity}" '
                     f'stroke="{stroke}" stroke-width="1.6"{dash} data-oblast="{escape(place)}">'
                     + (f"<title>{escape(title)}</title>" if title else "")
                     + shapes[shape] + "</g>")
    if labels:
        parts += _labels(states, anchors, left_edge=IMG_LEFT_EDGE, right_edge=IMG_RIGHT_EDGE)
    if caption:
        parts.append(_caption(IMG_WIDTH / 2))
    return _wrap(IMG_WIDTH, layer, states, parts, kind=fig["file"])


_EMBEDDED: dict[str, str] = {}


def image_href(fig: dict, *, embed: bool) -> str:
    """Podklad postavy: ve zprávě (i PDF) vložený JPG, na stránkách statický WebP."""
    if not embed:
        from django.templatetags.static import static

        return static(f"img/postava/{fig['file']}.webp")
    if fig["file"] not in _EMBEDDED:
        import base64
        from pathlib import Path

        from django.conf import settings

        path = Path(settings.BASE_DIR) / "static" / "img" / "postava" / f"{fig['file']}.jpg"
        _EMBEDDED[fig["file"]] = ("data:image/jpeg;base64,"
                                  + base64.b64encode(path.read_bytes()).decode())
    return _EMBEDDED[fig["file"]]


def legend(layer: dict | None) -> list[dict]:
    """Položky legendy vrstvy: barva (pro PDF i třída pro aplikaci) a text."""
    out = []
    for kind, text in (layer or {}).get("legend", []):
        fill, stroke = COLORS.get(kind, COLORS["base"])
        out.append({"kind": kind, "text": text or KINDS.get(kind, ""), "fill": fill,
                    "stroke": stroke})
    return out


def figure(subject, *, session_date=None, restriction: bool = False,
           layers: tuple[str, ...] | None = None, embed: bool = False, exclude=()) -> dict:
    """
    Postava pro stránku nebo zprávu: vrstvy z ``body_map.build`` doplněné o SVG
    a legendu. ``layers`` = jen tyto vrstvy (podle kódu, v daném pořadí). Postava
    podle pohlaví sportovce (obrázek), neuvedené pohlaví → neutrální kresba;
    ``embed`` = obrázek vložený přímo do SVG (zpráva a PDF).
    """
    from apps.analytics import body_map

    data = body_map.build(subject, session_date=session_date, restriction=restriction,
                          exclude=exclude)
    chosen = data["layers"]
    if layers is not None:
        by_code = {layer["code"]: layer for layer in chosen}
        chosen = [by_code[code] for code in layers if code in by_code]
    fig = figure_for(subject)
    href = image_href(fig, embed=embed) if fig else ""
    for layer in chosen:
        layer["svg"] = body_svg(layer, figure=fig, href=href)
        layer["legenda"] = legend(layer)
        for row in layer["rows"]:
            row["places_attr"] = " ".join(row["places"])
    places = {place for layer in chosen for place in layer["states"]} | {
        place for layer in chosen for row in layer["rows"] for place in row["places"]}
    data["layers"] = chosen
    data["place_labels"] = {place: body_map.place_label(place) for place in places}
    return data
