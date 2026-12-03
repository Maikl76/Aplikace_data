"""
Postava jako statické SVG – stejná kresba na kartě sportovce, v portálu trenéra
i ve zprávě (PDF z WeasyPrintu JavaScript nespouští).

Schematická neutrální postava z jednoduchých tvarů, pohled zezadu: levá strana
sportovce je vlevo (není potřeba přepočítávat zrcadlově) a jsou vidět záda.
Tvar se podle čísel nemění. Barvu nese stav místa (``body_map.KINDS``) a vedle
barvy je vždy i text – popisek s vodicí čarou a ``<title>`` při najetí myší.

Barvy: atributy ``fill``/``stroke`` jsou pro PDF (světlé); v aplikaci je přebíjí
třídy ``pm-*`` z app.css (proměnné motivu, takže i tmavý režim).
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


def body_svg(layer: dict | None, *, labels: bool = True, caption: bool = True) -> str:
    """Postava s vrstvou z ``body_map`` (stav místa → barva, popisky). Bez vrstvy prázdná."""
    states = (layer or {}).get("states", {})
    parts = []
    # stav tvaru: nejdůležitější z míst, která tvar pokrývají
    shape_state = {}
    for place, state in states.items():
        for shape in PLACE_SHAPES.get(place, []):
            old = shape_state.get(shape)
            if old is None or PRECEDENCE.index(state["kind"]) < PRECEDENCE.index(old[1]["kind"]):
                shape_state[shape] = (place, state)
    for shape in ORDER:
        place, state = shape_state.get(shape, (SHAPE_PLACE[shape], None))
        kind = state["kind"] if state else "base"
        title = state["title"] if state and state.get("title") else ""
        parts.append(f'<g {_attrs(kind)} data-oblast="{escape(place)}">'
                     + (f"<title>{escape(title)}</title>" if title else "")
                     + "".join(SHAPES[shape]) + "</g>")

    if labels:
        columns = {"left": [], "right": []}
        for place, state in states.items():
            if state.get("label") and place in ANCHORS:
                columns[_column(place)].append({"place": place, "state": state,
                                                "anchor": ANCHORS[place]})
        for side, items in columns.items():
            _layout(items)
            for item in items:
                text, kind = item["state"]["label"], item["state"]["kind"]
                size = 10 if _text_width(text, 10) <= 86 else 9
                width = _text_width(text, size) + 12
                y = item["y"]
                x0 = LEFT_EDGE - width if side == "left" else RIGHT_EDGE
                edge = LEFT_EDGE if side == "left" else RIGHT_EDGE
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
    if caption:
        parts.append(f'<text x="138" y="418" font-size="12" font-weight="600" fill="{MUTED}" '
                     f'text-anchor="middle" class="pm-muted">L</text>'
                     f'<text x="222" y="418" font-size="12" font-weight="600" fill="{MUTED}" '
                     f'text-anchor="middle" class="pm-muted">P</text>'
                     f'<text x="180" y="434" font-size="10" fill="{MUTED}" text-anchor="middle" '
                     f'class="pm-muted">pohled zezadu – levá strana je vlevo</text>')
    title = (layer or {}).get("title", "Postava")
    summary = "; ".join(f"{s['title']}" for s in states.values() if s.get("title"))[:900]
    aria = escape(f"Postava – {title}" + (f": {summary}" if summary else ""))
    return mark_safe(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" width="100%" '
        f'class="postava-svg" role="img" aria-label="{aria}" font-family="{FONT}">'
        f"<title>{aria}</title>" + "".join(parts) + "</svg>")


def legend(layer: dict | None) -> list[dict]:
    """Položky legendy vrstvy: barva (pro PDF i třída pro aplikaci) a text."""
    out = []
    for kind, text in (layer or {}).get("legend", []):
        fill, stroke = COLORS.get(kind, COLORS["base"])
        out.append({"kind": kind, "text": text or KINDS.get(kind, ""), "fill": fill,
                    "stroke": stroke})
    return out


def figure(subject, *, session_date=None, restriction: bool = False,
           layers: tuple[str, ...] | None = None) -> dict:
    """
    Postava pro stránku nebo zprávu: vrstvy z ``body_map.build`` doplněné o SVG
    a legendu. ``layers`` = jen tyto vrstvy (podle kódu, v daném pořadí).
    """
    from apps.analytics import body_map

    data = body_map.build(subject, session_date=session_date, restriction=restriction)
    chosen = data["layers"]
    if layers is not None:
        by_code = {layer["code"]: layer for layer in chosen}
        chosen = [by_code[code] for code in layers if code in by_code]
    for layer in chosen:
        layer["svg"] = body_svg(layer)
        layer["legenda"] = legend(layer)
        for row in layer["rows"]:
            row["places_attr"] = " ".join(row["places"])
    places = {place for layer in chosen for place in layer["states"]} | {
        place for layer in chosen for row in layer["rows"] for place in row["places"]}
    data["layers"] = chosen
    data["place_labels"] = {place: body_map.place_label(place) for place in places}
    return data
