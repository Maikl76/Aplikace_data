"""
Postava klienta: co se kde na těle měřilo a jak se to mění.

Postava je neutrální ilustrace – její tvar se podle čísel nemění (žádné
„tloustnutí“ ani „hubnutí“), mění se jen barvy a popisky. Na postavu patří jen
ukazatele s místem na těle: oblast u metriky (``MetricDef.body_region``) nebo
segment složení těla (paže, noha, trup). Celkové ukazatele (VO2max, sprint,
výška výskoku) zůstávají v grafech vedle – na postavě by místo nic neříkalo.

Vrstvy (všechno z dat, nic se nezadává ručně):

* **Co se měřilo** – kde a kdy naposledy;
* **Strany** – rozdíl levé a pravé strany v procentech silnější strany, stejný
  výpočet a práh jako tabulka asymetrií ve zprávě;
* **Změny** – proti minulému (a když je nastavené, i proti výchozímu) měření,
  posouzené proti MDC: bez MDC se o zlepšení ani zhoršení nemluví;
* **Složení těla** – segmenty (paže, nohy, trup) z posledního měření složení;
* **Omezení zátěže** – jen v laboratoři (účet s přístupem k vyšetřením): kde platí
  omezení od lékaře. Do zprávy ani trenérovi nejde – sdílení s trenérem se týká
  výsledků, ne zdravotních údajů.

Strany: měření dominantní / nedominantní strany se převede podle dominantní strany
klienta; oboustranná hodnota ukazatele končetiny patří oběma stranám.
"""

import unicodedata
from collections import defaultdict
from dataclasses import dataclass

from django.db.models import Q

from apps.catalog.models import BodyRegion, Direction
from apps.measurements.models import Measurement, Side, canonical_side

from .charts import cz, qualifier_label
from .queries import _primary_protocols, canonical_protocol
from .services import asymmetry_index

# Oblasti se stranou; ostatní (hlava, trup, záda) jsou na postavě uprostřed.
SIDED = {BodyRegion.SHOULDER, BodyRegion.ARM, BodyRegion.FOREARM, BodyRegion.HIP,
         BodyRegion.LEG, BodyRegion.THIGH, BodyRegion.KNEE, BodyRegion.SHANK,
         BodyRegion.ANKLE}
SEGMENT_REGIONS = {"paze": BodyRegion.ARM, "noha": BodyRegion.LEG, "trup": BodyRegion.TRUNK,
                   "ruka": BodyRegion.FOREARM, "dk": BodyRegion.LEG, "hk": BodyRegion.ARM}
SIDE_WORDS = {"L": "levá", "R": "pravá"}

# Co znamená barva na postavě – stejné slovo v legendě, popisku i tabulce.
KINDS = {
    "recent": "měřeno v posledním měření",
    "older": "měřeno dřív",
    "warn": "rozdíl stran nad práh",
    "pair": "rozdíl stran do prahu",
    "better": "zlepšení nad chybu měření",
    "worse": "zhoršení nad chybu měření",
    "shift": "posun nad chybu měření (ukazatel bez žádoucího směru)",
    "noise": "v pásmu chyby měření",
    "unknown": "nelze posoudit – není určená chyba měření",
    "plain": "změna (bez posouzení – MDC je vypnuté)",
    "value": "naměřená hodnota",
    "restriction": "platí omezení zátěže",
}
# Pořadí důležitosti, když na jedno místo připadne víc stavů (první vyhrává).
PRECEDENCE = ["restriction", "warn", "worse", "better", "shift", "value", "recent", "pair",
              "plain", "noise", "unknown", "older"]


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower())
                   if not unicodedata.combining(c)).strip()


def region_of(metric, segment: str = "") -> str:
    """Oblast těla ukazatele: u segmentu podle segmentu, jinak podle metriky; jinak ''."""
    seg = _plain(segment or "")
    if seg:
        if seg in SEGMENT_REGIONS:
            return SEGMENT_REGIONS[seg]
        for value, label in BodyRegion.choices:   # vlastní segment pojmenovaný jako oblast
            if seg in (value, _plain(label), _plain(label).split(" ")[0]):
                return value
        return ""
    return metric.body_region or ""


def place_keys(region: str, side: str, dominant: str = "") -> list[str]:
    """Místa na postavě („noha-L“) pro oblast a stranu měření."""
    if region not in SIDED:
        return [region]
    side = canonical_side(side or "")
    if side in (Side.DOMINANT, Side.NONDOMINANT) and dominant in ("L", "R"):
        other = "R" if dominant == "L" else "L"
        side = dominant if side == Side.DOMINANT else other
    if side in ("L", "R"):
        return [f"{region}-{side}"]
    return [f"{region}-L", f"{region}-R"]


def place_label(place: str) -> str:
    """„dolní končetina (celá) – levá“ – čitelně, i do tabulky pod postavou."""
    region, _, side = place.partition("-")
    label = BodyRegion(region).label
    return f"{label} – {SIDE_WORDS[side]}" if side else label


def day_text(day) -> str:
    return f"{day.day}. {day.month}. {day.year}"


def unit_text(metric) -> str:
    return "" if metric.unit in ("", "-") else f" {metric.unit}"


@dataclass
class Series:
    """Řada hodnot dne jednoho ukazatele s místem na těle (jedna kombinace kvalifikátorů)."""

    metric: object
    side: str
    mode: str
    speed: object
    segment: str
    region: str
    places: list
    points: list                  # [(den, hodnota)] od nejstaršího

    @property
    def what(self) -> str:
        """Název s kvalifikátory; strana jen u místa bez strany (trup: levá polovina)."""
        side = self.side if self.region not in SIDED and self.side in ("L", "R") else ""
        label = qualifier_label({"segment": "", "side": side, "mode": self.mode,
                                 "speed": self.speed})
        return f"{self.metric.name} ({label})" if label else self.metric.name

    def value_at(self, day):
        return next((v for d, v in self.points if d == day), None)

    def text(self, value) -> str:
        return cz(value, self.metric.decimals) + unit_text(self.metric)


def located_series(subject, *, until=None) -> list[Series]:
    """
    Řady ukazatelů s místem na těle do dne ``until`` (včetně). Hodnota dne se bere
    stejně jako na kartě a ve zprávě: z platných pokusů hlavního provedení, z testu,
    kde je ukazatel klíčový (queries.canonical_protocol).
    """
    qs = (Measurement.objects.counted()
          .filter(trial__protocol_run__session__subject=subject,
                  trial__protocol_run__is_primary=True)
          .filter(Q(metric__body_region__gt="") | ~Q(segment=""))
          .select_related("metric", "trial__protocol_run__session",
                          "trial__protocol_run__protocol")
          .order_by("trial__number"))
    if until is not None:
        qs = qs.filter(trial__protocol_run__session__date__lte=until)
    buckets = defaultdict(lambda: defaultdict(dict))
    for m in qs:
        run = m.trial.protocol_run
        key = (m.metric, canonical_side(m.side), m.mode, m.speed, m.segment)
        buckets[key][run.session.date].setdefault(run.protocol, []).append(m.value)
    primary = _primary_protocols()
    dominant = getattr(subject, "dominant_side", "") or ""
    out = []
    for (metric, side, mode, speed, segment), by_date in buckets.items():
        region = region_of(metric, segment)
        if not region:
            continue
        points = sorted(
            (day, metric.day_value(by_protocol[canonical_protocol(by_protocol, metric, primary)]))
            for day, by_protocol in by_date.items())
        out.append(Series(metric, side, mode, speed, segment, region,
                          place_keys(region, side, dominant), points))
    out.sort(key=lambda s: (s.metric.name, s.mode, s.speed or 0, s.segment, s.side))
    return out


def _state(kind: str, label: str = "", title: str = "") -> dict:
    return {"kind": kind, "label": label, "title": title}


def _merge(states: dict, place: str, new: dict) -> None:
    """Na místo připadne důležitější stav (PRECEDENCE)."""
    old = states.get(place)
    if old is None or PRECEDENCE.index(new["kind"]) < PRECEDENCE.index(old["kind"]):
        states[place] = new


def _layer(code, title, intro, states, rows, *, note="", kinds=(), texts=None,
           summary="") -> dict:
    used = {s["kind"] for s in states.values()}
    texts = {**KINDS, **(texts or {})}
    for row in rows:
        row.setdefault("notable", True)
    return {"code": code, "title": title, "intro": intro, "states": states, "rows": rows,
            "note": note, "summary": summary,
            "hidden": sum(1 for row in rows if not row["notable"]),
            "legend": [(k, texts[k]) for k in kinds if k in used]}


# --- vrstvy -------------------------------------------------------------------------------

def measured_layer(series, ref) -> dict | None:
    by_place = defaultdict(list)
    for s in series:
        for place in s.places:
            by_place[place].append(s)
    if not by_place:
        return None
    states, rows = {}, []
    for place, items in sorted(by_place.items(), key=lambda kv: place_label(kv[0])):
        last = max(s.points[-1][0] for s in items)
        names = sorted({s.metric.name for s in items})
        kind = "recent" if ref is not None and last == ref else "older"
        title = f"{place_label(place)}: naposledy {day_text(last)} – {', '.join(names)}"
        # datum u místa jen tam, kde je starší než poslední měření (to je v legendě)
        states[place] = _state(kind, day_text(last) if kind == "older" else "", title)
        rows.append({"places": [place], "where": place_label(place), "what": ", ".join(names),
                     "value": f"naposledy {day_text(last)}", "kind": kind,
                     "note": f"{len(items)} {'řada' if len(items) == 1 else 'řady' if len(items) < 5 else 'řad'} hodnot"})
    return _layer("mereno", "Co se měřilo",
                  "Kde na těle se co měřilo a kdy naposledy. Celkové ukazatele (VO2max, sprint, "
                  "výskok) na postavu nepatří – jsou v grafech.",
                  states, rows, kinds=("recent", "older"),
                  texts={"recent": f"měřeno v posledním měření ({day_text(ref)})" if ref else
                         KINDS["recent"], "older": "měřeno dřív (datum u místa)"})


def sides_layer(series, *, session_date=None, threshold_pct: float = 10.0) -> dict | None:
    """Rozdíl stran: levá a pravá téhož ukazatele ze stejného dne (posledního společného)."""
    groups = defaultdict(dict)
    for s in series:
        if len(s.places) != 1 or not s.places[0].endswith(("-L", "-R")):
            continue
        side = s.places[0][-1]
        groups[(s.metric, s.mode, s.speed, s.segment, s.region)][side] = s
    states, rows, best = {}, [], {}
    for (metric, _mode, _speed, _segment, region), pair in groups.items():
        if "L" not in pair or "R" not in pair:
            continue
        left_s, right_s = pair["L"], pair["R"]
        common = sorted({d for d, _ in left_s.points} & {d for d, _ in right_s.points})
        if session_date is not None:
            common = [d for d in common if d == session_date]
        if not common:
            continue
        day = common[-1]
        left, right = left_s.value_at(day), right_s.value_at(day)
        index = asymmetry_index(left, right)
        pct = abs(index)
        if metric.direction == Direction.LOWER:      # např. výchylka ve stoji: víc = hůř
            marked, word = ("L" if left > right else "R"), "horší"
        elif metric.direction == Direction.HIGHER:
            marked, word = ("L" if left < right else "R"), "slabší"
        else:
            marked, word = ("L" if left < right else "R"), "nižší"
        over = pct > threshold_pct
        pct_txt = cz(pct, 0) if pct >= 1 else cz(pct, 1)
        what = left_s.what
        for side in ("L", "R"):
            place = f"{region}-{side}"
            if side == marked and over:
                label = f"{word} o {pct_txt} %"
                kind = "warn"
            else:
                label = f"rozdíl {pct_txt} %" if side == marked else ""
                kind = "pair"
            title = (f"{place_label(place)} – {what}: levá {left_s.text(left)}, pravá "
                     f"{right_s.text(right)}, rozdíl {pct_txt} % ({day_text(day)})")
            score = (over and side == marked, pct if side == marked else -1)
            if place not in best or score > best[place][0]:
                best[place] = (score, _state(kind, label, title))
        rows.append({
            "places": [f"{region}-L", f"{region}-R"], "where": BodyRegion(region).label,
            "what": what, "marked": f"{region}-{marked}",
            "value": f"levá {left_s.text(left)} · pravá {right_s.text(right)}",
            "note": (f"{'levá' if marked == 'L' else 'pravá'} {word} o {pct_txt} %"
                     + ("" if over else f" (do {cz(threshold_pct, 0)} %)")),
            "kind": "warn" if over else "pair", "day": day, "pct": pct,
        })
    if not rows:
        return None
    over_counts = defaultdict(int)
    for row in rows:
        if row["kind"] == "warn":
            over_counts[row["marked"]] += 1
    for place, (_, state) in best.items():
        if over_counts.get(place, 0) > 1 and state["kind"] == "warn":
            state["label"] += f" (+{over_counts[place] - 1})"
        states[place] = state
    rows.sort(key=lambda r: (r["kind"] != "warn", -r["pct"]))
    return _layer("strany", "Strany",
                  f"Rozdíl levé a pravé strany v procentech silnější strany; nad "
                  f"{cz(threshold_pct, 0)} % je označený (stejný práh jako ve zprávě). "
                  "Rozdíl ještě není zranění ani jeho příčina – je to podnět k pohledu odborníka.",
                  states, rows, kinds=("warn", "pair"))


def changes_layer(series, *, subject, session_date=None, basis: str = "minule") -> dict | None:
    """Změna poslední hodnoty proti minulému, nebo výchozímu měření, posouzená proti MDC."""
    from apps.catalog.thresholds import ThresholdIndex
    from apps.reports.results import change_verdict, signed

    baseline = getattr(subject, "baseline_date", None)
    # MDC pro klienta (skupina podle sportu, věku, strany), jinak obecná
    thresholds = ThresholdIndex(metric_ids={s.metric.pk for s in series})
    if basis == "vychozi" and baseline is None:
        return None
    per_place = defaultdict(list)
    rows = []
    for s in series:
        if session_date is not None:
            current = (session_date, s.value_at(session_date))
            if current[1] is None:
                continue
        else:
            current = s.points[-1]
        if basis == "vychozi":
            base_value = s.value_at(baseline)
            before = (baseline, base_value) if base_value is not None and baseline < current[0] \
                else None
        else:
            earlier = [p for p in s.points if p[0] < current[0]]
            before = earlier[-1] if earlier else None
        if before is None:
            continue
        d = s.metric.decimals
        delta = current[1] - before[1]
        mdc = thresholds.mdc(s.metric, subject, side=s.side, mode=s.mode, speed=s.speed,
                             day=current[0])
        text, kind = change_verdict(s.metric, delta, mdc)
        shown = signed(round(current[1], d) - round(before[1], d), d) + unit_text(s.metric)
        for place in s.places:
            per_place[place].append((kind, s, text))
        rows.append({
            "places": list(s.places),
            "where": (place_label(s.places[0]) if len(s.places) == 1
                      else BodyRegion(s.region).label + " – obě strany"),
            "what": s.what, "kind": kind, "notable": kind in ("better", "worse", "shift"),
            "value": f"{s.text(current[1])} ({day_text(current[0])})",
            "note": f"{shown} proti {day_text(before[0])}: {text}",
        })
    if not rows:
        return None
    arrows = {"better": "↑", "worse": "↓", "shift": "↕"}
    words = {"better": "zlepšení", "worse": "zhoršení", "shift": "posun"}
    states = {}
    for place, items in per_place.items():
        kinds = [k for k, _, _ in items]
        top = min(kinds, key=PRECEDENCE.index)
        notable = {k: kinds.count(k) for k in ("better", "worse", "shift") if k in kinds}
        if sum(notable.values()) == 1:
            label = f"{arrows[top]} {words[top]}"
        elif notable:
            label = " ".join(f"{arrows[k]}{n}" for k, n in notable.items())
        else:
            label = ""        # beze změny / bez MDC nese barva a legenda – postava bez šumu
        title = place_label(place) + ": " + "; ".join(f"{s.what} – {text}" for _, s, text in items)
        states[place] = _state(top, label, title)
    rows.sort(key=lambda r: (PRECEDENCE.index(r["kind"]), r["where"]))
    counts = {k: sum(1 for r in rows if r["kind"] == k) for k in ("better", "worse", "shift")}
    summary = ", ".join(f"{n} {word}" for n, word in (
        (counts["better"], "zlepšení"), (counts["worse"], "zhoršení"),
        (counts["shift"], "posun")) if n) or "žádná změna nad chybu měření"
    from apps.catalog.thresholds import mdc_on

    if not mdc_on():                # MDC vypnuté (Co aplikace ukazuje) – jen o kolik
        changed = sum(1 for r in rows if r["kind"] == "plain")
        summary = f"změněno {changed}" if changed else "beze změny"
    if basis == "vychozi":
        title, intro = "Proti výchozímu", (
            f"Poslední hodnota proti výchozímu měření ({day_text(baseline)}). "
            + ("Zlepšení a zhoršení jen tam, kde změna přesahuje chybu měření (MDC)."
               if mdc_on() else "Ukazuje se jen, o kolik se hodnota změnila."))
    else:
        title, intro = "Změny", (
            "Poslední hodnota proti minulému měření téhož ukazatele. "
            + ("Zlepšení a zhoršení jen tam, kde změna přesahuje chybu měření (MDC); bez MDC "
               "se o změně nemluví." if mdc_on() else
               "Ukazuje se jen, o kolik se hodnota změnila."))
    return _layer("vychozi" if basis == "vychozi" else "zmeny", title, intro, states, rows,
                  kinds=("worse", "better", "shift", "noise", "unknown") if mdc_on()
                  else ("plain", "noise"),
                  summary=f"{summary} (z {len(rows)} ukazatelů)")


def composition_layer(series, *, session_date=None) -> dict | None:
    """Segmenty složení těla (paže, nohy, trup) z posledního dne, kdy se měřily."""
    segment_series = [s for s in series if s.segment]
    if not segment_series:
        return None
    day = session_date or max(s.points[-1][0] for s in segment_series)
    items = [(s, s.value_at(day)) for s in segment_series]
    items = [(s, v) for s, v in items if v is not None]
    if not items:
        return None
    primary = _primary_protocols()
    per_place = defaultdict(list)
    for s, value in items:
        for place in s.places:
            per_place[place].append((s, value))
    states, rows = {}, []
    for place, values in per_place.items():
        values.sort(key=lambda sv: (not primary.get(sv[0].metric.pk), sv[0].metric.name,
                                    sv[0].side))
        lead, lead_value = values[0]
        title = place_label(place) + ": " + "; ".join(
            f"{s.what} {s.text(v)}" for s, v in values) + f" ({day_text(day)})"
        halves = [(s, v) for s, v in values if s.metric == lead.metric and s.side in ("L", "R")]
        if "-" not in place and len(halves) == 2:     # trup měřený po polovinách: „L / P“
            left = next(v for s, v in halves if s.side == "L")
            right = next(v for s, v in halves if s.side == "R")
            label = (f"{cz(left, lead.metric.decimals)} / {cz(right, lead.metric.decimals)}"
                     f"{unit_text(lead.metric)}")
        else:
            label = lead.text(lead_value)
        states[place] = _state("value", label, title)
        for s, value in values:
            rows.append({"places": [place], "where": place_label(place), "what": s.what,
                         "value": s.text(value), "note": day_text(day), "kind": "value"})
    rows.sort(key=lambda r: (r["what"], r["where"]))
    return _layer("slozeni", "Složení těla",
                  f"Segmenty z měření složení těla {day_text(day)}. Postava se podle čísel "
                  "nemění – jen ukazuje, kde hodnota je.",
                  states, rows, kinds=("value",))


def restriction_layer(subject) -> dict | None:
    """Kde platí omezení zátěže od lékaře (jen v laboratoři; do zprávy ani trenérovi nejde)."""
    from apps.external.models import ExternalExam

    exam = ExternalExam.active_restriction_for(subject)
    if exam is None:
        return None
    until = (f" do {day_text(exam.restriction_valid_until)}"
             if exam.restriction_valid_until else "")
    what = f"{exam.get_load_restriction_display()} z {day_text(exam.date)}{until}"
    states, note = {}, ""
    if exam.body_region:
        for place in place_keys(exam.body_region, exam.body_side or "B"):
            states[place] = _state("restriction", "omezení", f"{place_label(place)}: {what}")
    else:
        note = ("Platí omezení zátěže, ale není u něj uvedené, kterou část těla se týká – "
                "doplňte to v záznamu vyšetření (Kde omezit).")
    rows = [{"places": list(states), "where": exam.place or "neuvedeno",
             "what": "Omezení zátěže", "value": what, "note": exam.note, "kind": "restriction"}]
    return _layer("omezeni", "Omezení zátěže",
                  "Platné omezení zátěže od lékaře – jen provozní údaj, žádná diagnóza. Vidí ho "
                  "jen laboratoř; do zprávy ani trenérovi nejde.",
                  states, rows, note=note, kinds=("restriction",))


def build(subject, *, session_date=None, restriction: bool = False,
          threshold_pct: float | None = None, exclude=()) -> dict:
    """
    Všechny vrstvy postavy. ``session_date`` = postava k testovacímu dni (zpráva):
    jen měření do toho dne, strany a změny z toho dne. Bez něj stav k dnešku (karta
    klienta, portál trenéra). ``restriction`` přidá vrstvu omezení zátěže, ``exclude``
    vynechá výsledky vyřazené ze zprávy (apps.reports.removed.Removed).
    """
    if threshold_pct is None:
        from apps.reports.results import ASYMMETRY_THRESHOLD_PCT

        threshold_pct = ASYMMETRY_THRESHOLD_PCT
    series = located_series(subject, until=session_date)
    if exclude:                 # co někdo ze zprávy vyřadil (apps.reports.removed)
        series = [s for s in series if not exclude.covers(s.metric, {
            "side": s.side, "mode": s.mode, "speed": s.speed, "segment": s.segment})]
    ref = session_date or max((s.points[-1][0] for s in series), default=None)
    layers = [
        changes_layer(series, subject=subject, session_date=session_date),
        sides_layer(series, session_date=session_date, threshold_pct=threshold_pct),
        composition_layer(series, session_date=session_date),
        changes_layer(series, subject=subject, session_date=session_date, basis="vychozi"),
        measured_layer(series, ref),
    ]
    if restriction:
        layers.insert(0, restriction_layer(subject))
    layers = [layer for layer in layers if layer is not None]
    notes = []
    if any(s.side in (Side.DOMINANT, Side.NONDOMINANT) for s in series) and not getattr(
            subject, "dominant_side", ""):
        notes.append("Část měření je zapsaná jako dominantní / nedominantní strana a klient "
                     "nemá zapsanou dominantní stranu – na postavě jsou na obou stranách. "
                     "Doplňte ji v Upravit klienta.")
    return {"layers": layers, "has_data": bool(series), "as_of": ref, "notes": notes,
            "threshold": threshold_pct}
