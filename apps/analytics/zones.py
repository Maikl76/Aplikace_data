"""
Tréninkové zóny a prahy ze stupňovaného zátěžového testu (docs/zony.md).

Jen výpočet, bez databáze (data testu čte a ukládá ``apps.analytics.zone_data``):

- **laktátové prahy** ze stupňů testu (zatížení a laktát) metodou, kterou u testu vybere
  metodik: pevná hodnota laktátu (2 a 4 mmol/l; Kindermann 1979, Heck 1985), výchozí
  hodnota + X mmol/l (Coyle 1983: +1 mmol/l), Dmax (Cheng 1992) a modifikovaná Dmax
  (Bishop 1998);
- **zóny** z prahů: horní hranice zóny je procento zatížení na prahu 1, na prahu 2 nebo na
  maximu testu; tep na hranici je u 100 % tep na prahu, jinak se odečte z průběhu tepu
  v testu (lineárně mezi změřenými body);
- **tempo** (min/km) u testů na rychlost;
- **okysličení svalu (SmO2)** u prahů: odečtené ze stupňů testu, jen uvnitř změřeného
  rozsahu.

Prahy a zóny počítá program, ne jazykový model: model je ve zprávě jen popisuje a kontrola
čísel ho nepustí k číslu, které tady nevzniklo.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .charts import cz

# --- nastavení zón u testu (Protocol.zones) ----------------------------------------------

POWER, SPEED = "vykon", "rychlost"
LOADS = {
    POWER: {"label": "výkon", "unit": "W", "decimals": 0},
    SPEED: {"label": "rychlost", "unit": "km/h", "decimals": 1},
}
VENTILATORY, LACTATE = "ventilacni", "laktatove"
SOURCES = {VENTILATORY: "ventilačních prahů (VT1, VT2)",
           LACTATE: "laktátových prahů (LT1, LT2)"}

FIXED, BASELINE, DMAX, MOD_DMAX = "pevna", "vychozi", "dmax", "mdmax"
METHODS = {
    FIXED: "pevná hodnota laktátu",
    BASELINE: "výchozí hodnota laktátu + X mmol/l",
    DMAX: "Dmax",
    MOD_DMAX: "modifikovaná Dmax",
}
METHOD_SOURCES = {
    FIXED: "Kindermann 1979; Heck 1985",
    BASELINE: "Coyle 1983",
    DMAX: "Cheng 1992",
    MOD_DMAX: "Bishop 1998",
}
LT1_METHODS = (FIXED, BASELINE)
LT2_METHODS = (FIXED, DMAX, MOD_DMAX)
# hodnota metody: pevná koncentrace laktátu, nebo o kolik nad výchozí hodnotou (mmol/l)
VALUE_RANGE = {FIXED: (0.5, 12.0), BASELINE: (0.1, 3.0)}
DEFAULT_VALUES = {("lt1", FIXED): 2.0, ("lt2", FIXED): 4.0, ("lt1", BASELINE): 1.0}
MIN_CURVE_POINTS = 4       # kubická křivka (Dmax) potřebuje aspoň 4 stupně s laktátem
MOD_DMAX_RISE = 0.4        # modifikovaná Dmax: první vzestup o víc než 0,4 mmol/l (Bishop 1998)

ANCHORS = ("prah1", "prah2", "max")
ANCHOR_LABELS = {"prah1": "prahu 1", "prah2": "prahu 2", "max": "maxima testu"}
ANCHOR_NAMES = {"prah1": "práh 1", "prah2": "práh 2", "max": "maximum testu"}
MAX_ZONES = 7
PERCENT_RANGE = (30.0, 150.0)

DEFAULT_ZONES = (
    {"nazev": "Nízká intenzita", "do": {"kotva": "prah1", "procent": 100.0},
     "text": "Pod prvním prahem: dlouhé klidné tréninky a regenerace."},
    {"nazev": "Střední intenzita", "do": {"kotva": "prah2", "procent": 100.0},
     "text": "Mezi prahy: tempový trénink."},
    {"nazev": "Vysoká intenzita", "do": None,
     "text": "Nad druhým prahem: intervaly vysoké intenzity."},
)
DEFAULT_SOURCE = "Tři zóny ohraničené prvním a druhým prahem (Seiler a Kjerland 2006)."


def default_setup(load: str | None = POWER) -> dict:
    """Výchozí nastavení: 3 zóny podle ventilačních prahů, laktátové prahy 2 a 4 mmol/l."""
    return {
        "zatizeni": load if load in LOADS else POWER,
        "prahy": VENTILATORY,
        "lt1": {"metoda": FIXED, "hodnota": DEFAULT_VALUES[("lt1", FIXED)]},
        "lt2": {"metoda": FIXED, "hodnota": DEFAULT_VALUES[("lt2", FIXED)]},
        "zony": [{"nazev": z["nazev"], "do": dict(z["do"]) if z["do"] else None,
                  "text": z["text"]} for z in DEFAULT_ZONES],
        "zdroj": DEFAULT_SOURCE,
    }


def number(raw) -> float | None:
    """„2,5“ i „2.5“ → 2.5; prázdné nebo nesmysl → None."""
    if raw is None or isinstance(raw, bool):
        return None
    try:
        value = float(str(raw).replace(",", ".").replace("\xa0", "").replace(" ", ""))
    except (TypeError, ValueError):
        return None
    return value if value == value and abs(value) != float("inf") else None


def _text(raw, limit: int) -> str:
    return " ".join(str(raw or "").split())[:limit]


def validate(raw) -> tuple[dict, list[str]]:
    """
    Nastavení zón z formuláře nebo z přenosu katalogu → (platné nastavení, chyby).

    Neplatná část se v nastavení nahradí výchozí hodnotou, takže výsledek jde vždy použít;
    formulář ale ukáže chyby a uloží až nastavení bez chyb.
    """
    raw = raw if isinstance(raw, dict) else {}
    errors = []
    setup = default_setup(raw.get("zatizeni"))
    setup["prahy"] = raw.get("prahy") if raw.get("prahy") in SOURCES else VENTILATORY

    for key, allowed in (("lt1", LT1_METHODS), ("lt2", LT2_METHODS)):
        entry = raw.get(key)
        if not isinstance(entry, dict):
            continue                     # metoda neuvedená = výchozí (starší přenos, nová volba)
        method = entry.get("metoda") if entry.get("metoda") in allowed else setup[key]["metoda"]
        value = None
        if method in VALUE_RANGE:
            value = number(entry.get("hodnota"))
            low, high = VALUE_RANGE[method]
            if value is None or not low <= value <= high:
                errors.append(f"{ANCHOR_NAMES['prah' + key[-1]].capitalize()} z laktátu: "
                              f"hodnota musí být mezi {cz(low, 1)} a {cz(high, 1)} mmol/l.")
                value = DEFAULT_VALUES[(key, method)]
            value = round(value, 2)
        setup[key] = {"metoda": method, "hodnota": value}
    if (setup["lt1"]["metoda"] == FIXED and setup["lt2"]["metoda"] == FIXED
            and setup["lt1"]["hodnota"] >= setup["lt2"]["hodnota"]):
        errors.append("Práh 1 z laktátu musí mít nižší hodnotu než práh 2.")

    entries = raw.get("zony") if isinstance(raw.get("zony"), list) else None
    if entries is not None:
        zones = [e for e in entries if isinstance(e, dict)]
        if len(zones) > MAX_ZONES:
            errors.append(f"Zón může být nejvýš {MAX_ZONES}.")
            zones = zones[:MAX_ZONES]
        if len(zones) < 2:
            errors.append("Zóny potřebují aspoň dvě zóny – jinak nic nerozdělují.")
        else:
            cleaned, zone_errors = _validate_zones(zones)
            errors += zone_errors
            if not zone_errors:
                setup["zony"] = cleaned
    if "zdroj" in raw:
        setup["zdroj"] = _text(raw.get("zdroj"), 300)
    return setup, errors


def _validate_zones(zones: list[dict]) -> tuple[list[dict], list[str]]:
    errors, cleaned = [], []
    for index, entry in enumerate(zones, start=1):
        name = _text(entry.get("nazev"), 60)
        if not name:
            errors.append(f"Zóna {index}: chybí název.")
        bound = None
        if index < len(zones):           # poslední zóna nemá horní hranici
            raw_bound = entry.get("do") if isinstance(entry.get("do"), dict) else {}
            anchor = raw_bound.get("kotva")
            percent = number(raw_bound.get("procent"))
            low, high = PERCENT_RANGE
            if anchor not in ANCHORS:
                errors.append(f"Zóna {index}: vyberte, ke kterému prahu se hranice vztahuje.")
            elif percent is None or not low <= percent <= high:
                errors.append(f"Zóna {index}: horní hranice musí být {low:g}–{high:g} % "
                              f"{ANCHOR_LABELS[anchor]}.")
            else:
                bound = {"kotva": anchor, "procent": round(percent, 1)}
        cleaned.append({"nazev": name, "do": bound, "text": _text(entry.get("text"), 200)})
    if errors:
        return cleaned, errors
    for index, (first, second) in enumerate(zip(cleaned[:-2], cleaned[1:-1], strict=True), start=1):
        a, b = first["do"], second["do"]
        rank_a, rank_b = ANCHORS.index(a["kotva"]), ANCHORS.index(b["kotva"])
        if rank_b < rank_a or (rank_a == rank_b and b["procent"] <= a["procent"]):
            errors.append(f"Zóna {index + 1}: horní hranice musí být výš než u zóny {index} "
                          "(zóny jdou od nejnižší intenzity).")
    return cleaned, errors


def method_text(entry: dict) -> str:
    """„laktát 4,0 mmol/l“, „výchozí hodnota + 1,0 mmol/l“, „modifikovaná Dmax“."""
    method, value = entry.get("metoda"), entry.get("hodnota")
    if method == FIXED and value is not None:
        return f"laktát {cz(value, 1)} mmol/l"
    if method == BASELINE and value is not None:
        return f"výchozí hodnota laktátu + {cz(value, 1)} mmol/l"
    return METHODS.get(method, "")


def bound_text(bound: dict | None) -> str:
    """„100 % prahu 1“ – horní hranice zóny slovy; poslední zóna „bez horní hranice“."""
    if not bound:
        return "bez horní hranice"
    return f"{cz(bound['procent'], 0 if float(bound['procent']).is_integer() else 1)} % " \
           f"{ANCHOR_LABELS[bound['kotva']]}"


# --- laktátové prahy ze stupňů ------------------------------------------------------------

@dataclass(frozen=True)
class Stage:
    """Jeden stupeň testu: zatížení (W nebo km/h), tep, laktát, okysličení svalu (SmO2 %)."""

    load: float
    hr: float | None = None
    lactate: float | None = None
    smo2: float | None = None


@dataclass
class Point:
    """Práh, maximum nebo hranice zóny: zatížení, tep a (u laktátových prahů) laktát."""

    load: float | None
    hr: float | None = None
    lactate: float | None = None


@dataclass
class LactateResult:
    lt1: Point | None = None
    lt2: Point | None = None
    notes: list[str] = field(default_factory=list)       # proč některý práh chybí
    curve: list[tuple[float, float]] = field(default_factory=list)   # proložená křivka


def series(stages, attr: str) -> list[tuple[float, float]]:
    """(zatížení, hodnota) stupňů, které hodnotu mají, podle zatížení; stejné zatížení průměrem."""
    by_load: dict[float, list[float]] = {}
    for stage in stages:
        value = getattr(stage, attr)
        if value is not None and stage.load is not None:
            by_load.setdefault(float(stage.load), []).append(float(value))
    return [(load, sum(values) / len(values)) for load, values in sorted(by_load.items())]


def loads_rise(stages) -> bool:
    """Zatížení stupňů v pořadí stoupá (stejné nebo nižší zatížení = chyba v zápisu)."""
    loads = [s.load for s in stages]
    return all(b > a for a, b in zip(loads, loads[1:], strict=False))


def interpolate(points: list[tuple[float, float]], x: float) -> float | None:
    """
    Hodnota v ``x`` lineárně mezi body (seřazenými podle x); mimo rozsah z krajních dvou
    bodů (průběh tepu se zatížením je ve stupňovaném testu téměř přímka).
    """
    if not points:
        return None
    if len(points) == 1:
        return points[0][1] if abs(points[0][0] - x) < 1e-9 else None
    for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
        if x0 <= x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    (x0, y0), (x1, y1) = points[:2] if x < points[0][0] else points[-2:]
    return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def inside(points: list[tuple[float, float]], x: float | None) -> float | None:
    """
    Hodnota v ``x`` lineárně mezi body, ale jen uvnitř změřeného rozsahu – mimo něj None.
    Pro okysličení svalu (SmO2): jeho průběh přímka není, takže se za krajní stupně
    nedopočítává.
    """
    if not points or x is None:
        return None
    if x < points[0][0] - 1e-9 or x > points[-1][0] + 1e-9:
        return None
    if len(points) == 1:
        return points[0][1]
    return interpolate(points, min(max(x, points[0][0]), points[-1][0]))


def smo2_summary(stages) -> dict | None:
    """
    Okysličení svalu v testu: (zatížení, SmO2) na prvním stupni a nejnižší hodnota
    (při shodě ta na nižším zatížení). Méně než dva stupně se SmO2 = None.
    """
    points = series(stages, "smo2")
    if len(points) < 2:
        return None
    return {"first": points[0], "lowest": min(points, key=lambda point: point[1])}


def _crossing(points, level: float) -> tuple[float | None, str]:
    """
    Zatížení, při kterém laktát poprvé dosáhne ``level`` – lineárně mezi stupni, hledá se od
    nejnižší hodnoty dál (laktát na začátku testu často nejdřív klesne).
    """
    lowest = min(range(len(points)), key=lambda i: points[i][1])
    if points[lowest][1] >= level:
        return None, f"laktát byl po celý test nad {cz(level, 1)} mmol/l"
    for i in range(lowest + 1, len(points)):
        x1, y1 = points[i]
        if y1 >= level:
            x0, y0 = points[i - 1]
            return x0 + (level - y0) * (x1 - x0) / (y1 - y0), ""
    return None, f"laktát nedosáhl {cz(level, 1)} mmol/l"


def _solve(matrix: list[list[float]], rhs: list[float]) -> list[float] | None:
    """Soustava lineárních rovnic Gaussovou eliminací s výběrem hlavního prvku."""
    n = len(rhs)
    a = [row[:] + [rhs[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-12:
            return None
        a[col], a[pivot] = a[pivot], a[col]
        for r in range(col + 1, n):
            factor = a[r][col] / a[col][col]
            for c in range(col, n + 1):
                a[r][c] -= factor * a[col][c]
    out = [0.0] * n
    for r in range(n - 1, -1, -1):
        out[r] = (a[r][n] - sum(a[r][c] * out[c] for c in range(r + 1, n))) / a[r][r]
    return out


def cubic_fit(points: list[tuple[float, float]]):
    """
    Kubický polynom metodou nejmenších čtverců (jako u Dmax) – vrací funkci f(zatížení).
    Zatížení se kvůli přesnosti převede na −1…1. Bez řešení (méně než 4 různá zatížení) None.
    """
    if len(points) < MIN_CURVE_POINTS:
        return None
    xs = [x for x, _ in points]
    mean = sum(xs) / len(xs)
    scale = max(abs(x - mean) for x in xs) or 1.0
    us = [(x - mean) / scale for x in xs]
    size = 4
    normal = [[sum(u ** (j + k) for u in us) for k in range(size)] for j in range(size)]
    right = [sum(y * u ** j for u, (_, y) in zip(us, points, strict=True)) for j in range(size)]
    coefficients = _solve(normal, right)
    if coefficients is None:
        return None

    def curve(x: float) -> float:
        u = (x - mean) / scale
        return sum(c * u ** j for j, c in enumerate(coefficients))

    return curve


def _farthest(curve, start: tuple[float, float], end: tuple[float, float]) -> float | None:
    """
    Zatížení, kde je křivka nejdál pod přímkou start–end (Dmax). Kolmá vzdálenost od pevné
    přímky je svislý rozdíl krát stálé číslo, takže stačí hledat největší svislý rozdíl –
    a výsledek nezávisí na měřítku os (W proti mmol/l).
    """
    (xa, ya), (xb, yb) = start, end
    if xb <= xa:
        return None
    slope = (yb - ya) / (xb - xa)

    def gap(x):
        return ya + slope * (x - xa) - curve(x)

    steps = 2000
    best, best_gap = None, 0.0
    for k in range(1, steps):
        x = xa + (xb - xa) * k / steps
        if (g := gap(x)) > best_gap:
            best, best_gap = x, g
    if best is None:
        return None
    # zpřesnění zlatým řezem kolem nejlepšího kroku
    low, high = max(xa, best - (xb - xa) / steps), min(xb, best + (xb - xa) / steps)
    ratio = (5 ** 0.5 - 1) / 2
    for _ in range(40):
        left, right = high - ratio * (high - low), low + ratio * (high - low)
        if gap(left) > gap(right):
            high = right
        else:
            low = left
    return (low + high) / 2


def lactate_thresholds(stages, setup: dict) -> LactateResult:
    """Laktátové prahy LT1 a LT2 ze stupňů testu podle metod v nastavení zón."""
    result = LactateResult()
    stages = list(stages)
    points = series(stages, "lactate")
    if not points:
        return result
    if not loads_rise(stages):
        result.notes.append("Zatížení stupňů musí od prvního stupně stoupat – zkontrolujte "
                            "pořadí a hodnoty stupňů.")
        return result
    if len(points) < 2:
        result.notes.append("Laktát je zapsaný jen u jednoho stupně – prahy z něj nejdou určit.")
        return result
    hr_points = series(stages, "hr")
    curve = cubic_fit(points)
    for key in ("lt1", "lt2"):
        method, value = setup[key]["metoda"], setup[key]["hodnota"]
        name = "Práh 1 (LT1)" if key == "lt1" else "Práh 2 (LT2)"
        load, lactate, why = None, None, ""
        if method in (FIXED, BASELINE):
            level = value if method == FIXED else min(y for _, y in points) + value
            load, why = _crossing(points, level)
            lactate = level
        elif curve is None:
            why = f"metoda {METHODS[method]} potřebuje aspoň {MIN_CURVE_POINTS} stupně s laktátem"
        else:
            if method == DMAX:            # přímka mezi konci proložené křivky (Cheng 1992)
                start = (points[0][0], curve(points[0][0]))
                end = (points[-1][0], curve(points[-1][0]))
            else:                         # od stupně před prvním vzestupem o > 0,4 mmol/l
                rise = next((i for i in range(len(points) - 1)
                             if round(points[i + 1][1] - points[i][1], 3) > MOD_DMAX_RISE), None)
                start = points[rise] if rise is not None else None
                end = points[-1]
                if start is None or start == end:
                    why = (f"laktát mezi stupni nikde nestoupl o víc než "
                           f"{cz(MOD_DMAX_RISE, 1)} mmol/l")
            if not why:
                load = _farthest(curve, start, end)
                if load is None:
                    why = "laktátová křivka se neohýbá nahoru (žádný bod pod přímkou)"
                else:
                    lactate = curve(load)
        if load is None:
            result.notes.append(f"{name} ({method_text(setup[key])}): {why}.")
            continue
        setattr(result, key, Point(load=load, hr=interpolate(hr_points, load)
                                   if hr_points else None, lactate=lactate))
    if result.lt1 and result.lt2 and result.lt1.load >= result.lt2.load:
        result.notes.append("Práh 1 vyšel na stejném nebo vyšším zatížení než práh 2 – "
                            "zkontrolujte stupně nebo metody prahů.")
    # proložená křivka jen do grafu metod, které na ní práh hledají (Dmax)
    if curve is not None and {setup["lt1"]["metoda"], setup["lt2"]["metoda"]} & {DMAX, MOD_DMAX}:
        first, last = points[0][0], points[-1][0]
        result.curve = [(first + (last - first) * k / 60, curve(first + (last - first) * k / 60))
                        for k in range(61)]
    return result


# --- zóny ----------------------------------------------------------------------------------

@dataclass
class Zone:
    number: int
    name: str
    text: str
    low: Point | None          # dolní hranice (None = od klidu)
    high: Point | None         # horní hranice (None = bez horní hranice)


def zone_table(setup: dict, anchors: dict, hr_points) -> tuple[list[Zone], str]:
    """
    Zóny z prahů: (zóny, proč nejdou spočítat).

    ``anchors`` = {"prah1": Point, "prah2": Point, "max": Point} – jen to, co je změřené.
    Hranice zóny = procento zatížení na kotvě; tep na hranici je u 100 % tep na kotvě, jinak
    se odečte z průběhu tepu v testu (``hr_points`` = [(zatížení, tep)]).
    """
    bounds = []
    for zone in setup["zony"][:-1]:
        anchor = anchors.get(zone["do"]["kotva"])
        if anchor is None or anchor.load is None:
            return [], f"chybí {ANCHOR_NAMES[zone['do']['kotva']]}"
        percent = zone["do"]["procent"]
        load = anchor.load * percent / 100
        hr = anchor.hr if abs(percent - 100) < 1e-9 else interpolate(hr_points, load)
        bounds.append(Point(load=load, hr=hr))
    loads = [b.load for b in bounds]
    if any(b <= a for a, b in zip(loads, loads[1:], strict=False)):
        return [], ("hranice zón se překrývají – práh 1 je u sportovce příliš blízko prahu 2, "
                    "nebo nad ním")
    top = anchors.get("max")
    if top is not None and (top.load is None or (loads and top.load <= loads[-1])):
        top = None
    zones = []
    for index, zone in enumerate(setup["zony"]):
        low = bounds[index - 1] if index > 0 else None
        high = bounds[index] if index < len(bounds) else top
        zones.append(Zone(index + 1, zone["nazev"], zone["text"], low, high))
    return zones, ""


def hr_points_of(stages=(), anchors=None) -> list[tuple[float, float]]:
    """Průběh tepu v testu: stupně a body prahů a maxima, které mají zatížení i tep."""
    pairs = [Stage(load=s.load, hr=s.hr) for s in stages if s.load is not None]
    for point in (anchors or {}).values():
        if point is not None and point.load is not None and point.hr is not None:
            pairs.append(Stage(load=point.load, hr=point.hr))
    return series(pairs, "hr")


# --- texty pro zprávu ---------------------------------------------------------------------

def load_text(value: float | None, load: str, *, unit: bool = True) -> str:
    if value is None:
        return ""
    spec = LOADS[load]
    out = cz(round(value, spec["decimals"]), spec["decimals"])
    return f"{out} {spec['unit']}" if unit else out


def hr_text(value: float | None) -> str:
    return "" if value is None else f"{round(value):d}"


def lactate_text(value: float | None) -> str:
    return "" if value is None else cz(round(value, 1), 1)


def smo2_text(value: float | None) -> str:
    """Okysličení svalu v celých procentech (přesnější údaj senzor ani odečtení nedává)."""
    return "" if value is None else f"{round(value):d}"


def pace_text(speed: float | None) -> str:
    """Rychlost (km/h) → tempo „m:ss“ na kilometr."""
    if not speed or speed <= 0:
        return ""
    seconds = round(3600 / speed)
    return f"{seconds // 60}:{seconds % 60:02d}"


def _range(low: str, high: str, *, first: str = "do", last: str = "nad") -> str:
    if low and high:
        return f"{low}–{high}"
    if high:
        return f"{first} {high}"
    if low:
        return f"{last} {low}"
    return ""


def zone_rows(zones: list[Zone], load: str) -> list[dict]:
    """Řádky tabulky zón: zatížení, tep a u rychlosti tempo – čísla tak, jak je ukáže zpráva."""
    rows = []
    for zone in zones:
        low, high = zone.low, zone.high
        row = {
            "cislo": zone.number, "nazev": zone.name, "text": zone.text,
            "zatizeni": _range(load_text(low.load, load, unit=False) if low else "",
                               load_text(high.load, load, unit=False) if high else ""),
            "tep": _range(hr_text(low.hr) if low else "", hr_text(high.hr) if high else ""),
            "tempo": "",
        }
        if load == SPEED:
            # rychlejší = kratší čas na kilometr: horní hranice rychlosti je rychlejší tempo
            fast = pace_text(high.load) if high else ""
            slow = pace_text(low.load) if low else ""
            if fast and slow:
                row["tempo"] = f"{fast}–{slow}"
            elif fast:
                row["tempo"] = f"pomaleji než {fast}"
            elif slow:
                row["tempo"] = f"rychleji než {slow}"
        rows.append(row)
    return rows
