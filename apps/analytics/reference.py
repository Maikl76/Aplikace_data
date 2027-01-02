"""
Interní referenční hodnoty laboratoře.

Z vlastních měření pracoviště: pro klíčový ukazatel a skupinu klientů
(sport, pohlaví, věkové pásmo, případně úroveň) medián a pásmo P25–P75
z poslední hodnoty dne každého klienta.

Jak se skupiny tvoří, určují pravidla (catalog.ReferenceRule): obecná pravidla
pracoviště (nastavuje správce), nebo vlastní pravidla sportu (nastavuje metodik
toho sportu) – věková pásma, věk přesně nebo podle ročníku, co s malou
skupinou, rozlišení úrovně, stáří hodnot a minimum skupiny (jen vyšší než
minimum pracoviště, nejméně REFERENCE_MIN_FLOOR).

Věk se bere v den měření – u klientů ve skupině i u klienta, jehož hodnotu
srovnáváme: výsledek naměřený v 17 letech se srovnává se sedmnáctiletými, i když
je klienti dnes 18. Mládež do 18 let se ve výchozím nastavení s dospělými
nemíchá: malá věková skupina dospělých se sloučí do skupiny „dospělí“, mládež
pásmo nedostane.

Nemá zdroj a nejde citovat jako norma, ale o postavení hodnoty rozhoduje jako
první (docs/postaveni.md): ve zprávě srovnání v tabulce výsledků a v části Co to
znamená pro váš sport (vlastní data → norma → cílové pásmo). V laboratoři je
i v dlaždicích a grafech na kartě klienta a v týmovém přehledu. Z koho se počítá, určuje
nastavení pracoviště: výchozí jsou jen klienti s platným souhlasem se
sekundárním použitím pro výzkum; správce může přepnout na všechny aktivní
klienty, pokud to souhlasy pracoviště pokrývají.
"""

import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass

from django.utils import timezone

from apps.catalog.models import (
    ADULT_AGE,
    REFERENCE_MIN_CEILING,
    REFERENCE_MIN_FLOOR,
    Direction,
    MetricDef,
    Protocol,
    ProtocolMetric,
    ReferenceRule,
)
from apps.core.models import Organization
from apps.core.steps import step
from apps.measurements.models import Measurement, canonical_side
from apps.subjects.models import Consent, Sex, Sport, Subject

from .charts import cz, qualifier_label

MIN_SUBJECTS_FLOOR = REFERENCE_MIN_FLOOR
MIN_SUBJECTS_CEILING = REFERENCE_MIN_CEILING
SEX_LABEL = {Sex.FEMALE: "ženy", Sex.MALE: "muži"}
LEVEL_LABEL = {value: label.lower() for value, label in Subject.Level.choices}
LEVEL_ORDER = {value: i for i, value in enumerate(Subject.Level.values)}
SmallGroup = ReferenceRule.SmallGroup

# Sloučené skupiny pro malý počet klientů (v přehledu za věkovými pásmy).
ADULTS = f"dospělí ({ADULT_AGE}+)"
YOUTH = f"mládež do {ADULT_AGE} let"
ALL_AGES = "všechny věky"
POOLS = (ADULTS, YOUTH, ALL_AGES)


@dataclass
class Band:
    """Pásmo jedné skupiny: P25–P75 a medián z poslední hodnoty dne každého klienta."""

    metric: MetricDef
    qualifiers: dict
    sport_name: str
    sex: str
    level: str              # "" = úroveň se nerozlišuje
    age_band: str           # věkové pásmo, nebo sloučená skupina (dospělí, mládež, všechny věky)
    n: int
    p25: float
    p50: float
    p75: float

    @property
    def group_text(self) -> str:
        parts = [self.sport_name, SEX_LABEL.get(self.sex, self.sex)]
        if self.level:
            parts.append(LEVEL_LABEL.get(self.level, self.level))
        parts.append(self.age_band or ALL_AGES)
        return " · ".join(parts)

    @property
    def range_txt(self) -> str:
        d = self.metric.decimals
        return f"{cz(self.p25, d)}–{cz(self.p75, d)}"

    @property
    def median_txt(self) -> str:
        return cz(self.p50, self.metric.decimals)

    @property
    def text(self) -> str:
        return f"{self.range_txt} (medián {self.median_txt}) · {self.group_text} · n = {self.n}"

    def position(self, value: float) -> dict:
        """Kde hodnota leží vůči pásmu: slovy a stupeň (top / low / far / "") podle směru."""
        d = self.metric.decimals
        v = round(value, d)
        if v > round(self.p75, d):
            where, above = "nad P75", True
        elif v < round(self.p25, d):
            where, above = "pod P25", False
        else:
            return {"text": "v pásmu P25–P75", "tier": ""}
        if self.metric.direction == Direction.HIGHER:
            tier = "top" if above else "low"
        elif self.metric.direction == Direction.LOWER:
            tier = "low" if above else "top"
        else:
            tier = "far"
        return {"text": where, "tier": tier}


NO_SPORT = "bez sportu"          # klienti testovaní podle produktů bez sportu – vlastní skupina


def _quartiles(values: list[float]) -> tuple[float, float, float]:
    p25, p50, p75 = statistics.quantiles(values, n=4, method="inclusive")
    return p25, p50, p75


def pool_keys(rule: ReferenceRule, age) -> list[tuple[int, str]]:
    """
    Skupiny, do kterých hodnota patří, v pořadí, v jakém se zkouší: věkové pásmo,
    pak sloučená skupina pro malý počet podle pravidla. (pořadí v přehledu, klíč)

    Sloučená skupina, která by měla stejné klienty jako pásmo samo (pásmo
    „18 a více let“ a skupina „dospělí“), se vynechá.
    """
    bands = rule.bands()
    if not rule.bounds:                       # věk se nerozlišuje – jedna skupina pro všechny
        return [(0, bands[0][2])]
    out = []
    band = rule.band_of(age)
    if band is not None:
        out.append((bands.index(band), band[2]))
    small = rule.small_group
    pool = None
    if small == SmallGroup.ALL:
        pool = ALL_AGES
    elif age is not None and small in (SmallGroup.ADULTS, SmallGroup.SEPARATE):
        if age >= ADULT_AGE:
            pool = None if band and band[:2] == (ADULT_AGE, None) else ADULTS
        elif small == SmallGroup.SEPARATE:
            pool = None if band and band[:2] == (None, ADULT_AGE - 1) else YOUTH
    if pool is not None:
        out.append((100 + POOLS.index(pool), pool))
    return out


class ReferenceIndex:
    """
    Interní reference pracoviště spočítané najednou: jeden dotaz na měření
    klíčových ukazatelů, pak slovníky. Skupina = (ukazatel, kvalifikátory,
    sport, pohlaví, úroveň, věkové pásmo nebo sloučená skupina); každá hodnota
    je ve svém pásmu a podle pravidel sportu i ve sloučené skupině, na kterou se
    padá při malém počtu.

    ``override`` = {pk sportu nebo None: ReferenceRule} – náhled neuložených
    pravidel (None = obecná pravidla). ``only`` = jen tyto ukazatele (pk) – stránka
    jednoho výsledku nečte měření všech.
    """

    def __init__(self, organization, *, today=None, override=None, only=None):
        self.organization = organization
        self.only = None if only is None else set(only)
        self.today = today or timezone.localdate()
        self.enabled = bool(organization is not None and organization.reference_enabled)
        self.source = (organization.reference_source if organization is not None
                       else Organization.ReferenceSource.RESEARCH)
        self.general, self.rules = self._stored_rules(organization)
        for sport_id, rule in (override or {}).items():
            if sport_id is None:
                self.general = rule
            else:
                self.rules[sport_id] = rule
        self.min_subjects = self.general.effective_min(organization)
        self.candidates = 0     # aktivních klientů pracoviště
        self.included = 0       # kolik z nich do výpočtu vstupuje (souhlasy)
        self.candidates_by_sport: Counter = Counter()
        self.included_by_sport: Counter = Counter()
        self.metrics: dict[int, MetricDef] = {}
        self._groups = None
        self._order: dict = {}
        self._pool_of: dict = defaultdict(set)    # sloučená skupina -> věkové skupiny jejích členů
        self._pool_always: set = set()            # sloučená skupina klientů bez známého věku
        self._bands: dict = {}
        self._sports: dict[int, str] = {}

    @staticmethod
    def _stored_rules(organization):
        general, rules = None, {}
        if organization is not None:
            for rule in ReferenceRule.objects.filter(organization=organization):
                if rule.sport_id is None:
                    general = rule
                else:
                    rules[rule.sport_id] = rule
        return general or ReferenceRule(organization=organization), rules

    @property
    def source_label(self) -> str:
        return Organization.ReferenceSource(self.source).label

    def _sport_name(self, sport_id) -> str:
        return NO_SPORT if sport_id is None else self._sports.get(sport_id, "?")

    def rule_for(self, sport_id) -> ReferenceRule:
        """Pravidla sportu: vlastní, jinak obecná pravidla pracoviště."""
        return self.rules.get(sport_id) or self.general

    def min_for(self, sport_id) -> int:
        return self.rule_for(sport_id).effective_min(self.organization)

    def _cutoff(self, rule):
        """Nejstarší den, jehož hodnota se ještě počítá (pravidlo „stáří hodnot“), nebo None."""
        if not rule.max_years:
            return None
        year = self.today.year - rule.max_years
        try:
            return self.today.replace(year=year)
        except ValueError:                    # 29. února
            return self.today.replace(year=year, day=28)

    # --- data ---------------------------------------------------------------------

    def subjects(self) -> dict[int, Subject]:
        rows = list(Subject.objects.filter(organization=self.organization, is_active=True)
                    .select_related("sport"))
        self.candidates = len(rows)
        self.candidates_by_sport = Counter(s.sport_id for s in rows)
        if self.source == Organization.ReferenceSource.RESEARCH:
            consented = {c.subject_id for c in Consent.objects.filter(
                subject__in=rows, scope=Consent.Scope.RESEARCH) if c.is_valid}
            rows = [s for s in rows if s.pk in consented]
        self.included = len(rows)
        self.included_by_sport = Counter(s.sport_id for s in rows)
        return {s.pk: s for s in rows}

    def _load(self):
        if self._groups is not None:
            return
        self._groups = defaultdict(list)
        self._sports = dict(Sport.objects.filter(organization=self.organization)
                            .values_list("pk", "name"))
        subjects = self.subjects()
        if not self.enabled or not subjects:
            return
        primary: dict[int, set[int]] = defaultdict(set)   # ukazatel -> testy, kde je klíčový
        for metric_id, protocol_id in (ProtocolMetric.objects.filter(is_primary=True)
                                       .values_list("metric_id", "protocol_id")):
            if self.only is None or metric_id in self.only:
                primary[metric_id].add(protocol_id)
        if not primary:
            return
        codes = dict(Protocol.objects.values_list("pk", "code"))
        rows = (Measurement.objects.counted()
                .filter(trial__protocol_run__session__subject__in=list(subjects),
                        trial__protocol_run__is_primary=True,
                        metric__in=list(primary))
                .order_by("trial__number")
                .values_list("trial__protocol_run__session__subject_id",
                             "trial__protocol_run__session__date",
                             "trial__protocol_run__protocol_id",
                             "metric_id", "side", "mode", "speed", "segment", "value"))
        # (klient, ukazatel, kvalifikátory) -> den -> test -> hodnoty pokusů
        buckets = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
        for subject_id, day, protocol_id, metric_id, side, mode, speed, segment, value in rows:
            key = (subject_id, metric_id, canonical_side(side), mode or "", speed, segment or "")
            buckets[key][day][protocol_id].append(value)
        self.metrics = MetricDef.objects.in_bulk({k[1] for k in buckets})
        ages: dict = {}
        for (subject_id, metric_id, side, mode, speed, segment), by_day in buckets.items():
            subject = subjects[subject_id]
            if subject.sex not in SEX_LABEL:
                continue                      # klient bez sportu má vlastní skupinu „bez sportu“
            rule = self.rule_for(subject.sport_id)
            if not rule.enabled:
                continue
            day = max(by_day)                     # poslední hodnota dne klienta
            cutoff = self._cutoff(rule)
            if cutoff is not None and day < cutoff:
                continue                          # starší, než pravidla sportu připouštějí
            by_protocol = by_day[day]
            protocol_id = min(by_protocol, key=lambda p: (
                p not in primary.get(metric_id, ()), codes.get(p, ""), p))
            value = self.metrics[metric_id].day_value(by_protocol[protocol_id])
            age_key = (subject_id, day, rule.age_mode)
            if age_key not in ages:
                ages[age_key] = rule.age_of(subject, day)     # věk v den měření
            level = subject.level if rule.by_level else ""
            base = (metric_id, side, mode, speed, segment, subject.sport_id, subject.sex, level)
            keys = pool_keys(rule, ages[age_key])
            for order, label in keys:
                self._groups[base + (label,)].append(value)
                self._order[base + (label,)] = order
            if keys and keys[-1][1] in POOLS:
                pool = base + (keys[-1][1],)
                if len(keys) == 2:
                    self._pool_of[pool].add(base + (keys[0][1],))
                else:
                    self._pool_always.add(pool)

    def _needed(self, key) -> bool:
        """
        Má skupina smysl ukazovat? Věková ano; sloučená jen tehdy, když se na ni
        opravdu padá – některá věková skupina jejích členů nemá dost klientů.
        """
        if key[-1] not in POOLS or key in self._pool_always:
            return True
        minimum = self.min_for(key[5])
        return any(len(self._groups.get(group, ())) < minimum for group in self._pool_of[key])

    @staticmethod
    def _key(metric, qualifiers, sport_id, sex, level, label):
        q = qualifiers or {}
        return (metric.pk, canonical_side(q.get("side") or ""), q.get("mode") or "",
                q.get("speed"), q.get("segment") or "", sport_id, sex, level, label)

    # --- použití -------------------------------------------------------------------

    def band(self, metric, qualifiers, sport_id, sex, level, label) -> Band | None:
        """Pásmo skupiny, má-li dost klientů (minimum podle pravidel sportu); jinak None."""
        self._load()
        key = self._key(metric, qualifiers, sport_id, sex, level, label)
        if key not in self._bands:
            values = self._groups.get(key, [])
            band = None
            if len(values) >= self.min_for(sport_id):
                p25, p50, p75 = _quartiles(values)
                band = Band(metric, dict(qualifiers or {}), self._sport_name(sport_id),
                            sex, level, label, len(values), p25, p50, p75)
            self._bands[key] = band
        return self._bands[key]

    def band_for(self, subject, metric, qualifiers=None, *, day=None) -> Band | None:
        """
        Pásmo pro hodnotu klienta naměřenou v den ``day`` (bez něj dnes): skupina
        podle jeho sportu, pohlaví, úrovně a věku v ten den; při malém počtu sloučená
        skupina podle pravidel sportu (mládež ve výchozím nastavení žádnou).
        """
        if not self.enabled or subject.sex not in SEX_LABEL:
            return None
        rule = self.rule_for(subject.sport_id)
        if not rule.enabled:
            return None
        day = day or self.today
        cutoff = self._cutoff(rule)
        if cutoff is not None and day < cutoff:
            return None                           # tak starou hodnotu pravidla nesrovnávají
        level = subject.level if rule.by_level else ""
        for _, label in pool_keys(rule, rule.age_of(subject, day)):
            band = self.band(metric, qualifiers, subject.sport_id, subject.sex, level, label)
            if band is not None:
                return band
        return None

    def largest(self, metric, sport=None) -> dict | None:
        """
        Nejpočetnější skupina ukazatele (případně jen ve ``sport``): kolik má lidí, kolik jich je
        potřeba a koho popisuje (sport, pohlaví, úroveň, věk uprostřed pásma) – pro nastavení
        výsledku a jeho ukázku.
        """
        self._load()
        keys = [k for k in self._groups if k[0] == metric.pk
                and (sport is None or k[5] == sport.pk)]
        if not keys:
            return None
        key = max(keys, key=lambda k: (len(self._groups[k]) >= self.min_for(k[5]),
                                       len(self._groups[k]), k[-1] not in POOLS))
        _, side, mode, speed, segment, sport_id, sex, level, label = key
        rule = self.rule_for(sport_id)
        low, high = next(((lo, hi) for lo, hi, text in rule.bands() if text == label),
                         {ADULTS: (ADULT_AGE, None), YOUTH: (None, ADULT_AGE - 1)}.get(
                             label, (None, None)))
        age = ((low + high) // 2 if low and high else low + 5 if low else high - 2 if high
               else 24)
        return {"n": len(self._groups[key]), "min": self.min_for(sport_id),
                "sport_id": sport_id, "sex": sex, "level": level, "age": age,
                "qualifiers": {"side": "" if side == "B" else side, "mode": mode,
                               "speed": speed, "segment": segment}}

    def representative(self, subjects):
        """
        Klient nejčastější skupiny (sport, pohlaví, úroveň, věkové pásmo dnes) – pro
        patičku týmového přehledu; pásmo pro něj jde stejnou cestou jako u buňky.
        """
        groups: dict = defaultdict(list)
        for subject in subjects:
            if subject.sex not in SEX_LABEL:
                continue
            rule = self.rule_for(subject.sport_id)
            if not rule.enabled:
                continue
            level = subject.level if rule.by_level else ""
            label = rule.band_label(rule.age_of(subject, self.today))
            groups[(subject.sport_id, subject.sex, level, label)].append(subject)
        if not groups:
            return None
        return max(groups.values(), key=len)[0]

    # --- přehled pro nastavení -----------------------------------------------------

    def overview(self, sport_ids=None) -> list[dict]:
        """
        Skupiny sportů ``sport_ids`` (None = všech) s počtem klientů. P25, medián
        a P75 jen u skupin, které se používají: z čísel malé skupiny by šly dopočítat
        hodnoty jednotlivých klientů.
        """
        self._load()
        rows = []
        for key, values in self._groups.items():
            metric_id, side, mode, speed, segment, sport_id, sex, level, label = key
            if sport_ids is not None and sport_id not in sport_ids or not self._needed(key):
                continue
            metric = self.metrics[metric_id]
            qualifiers = {"side": "" if side == "B" else side, "mode": mode, "speed": speed,
                          "segment": segment}
            n = len(values)
            minimum = self.min_for(sport_id)
            ok = n >= minimum
            quartiles = _quartiles(values) if ok else None
            d = metric.decimals
            sport_name = self._sport_name(sport_id)
            rows.append({
                "metric": metric, "label": qualifier_label(qualifiers),
                "sport": sport_name, "sport_id": sport_id, "own_rules": sport_id in self.rules,
                "sex": SEX_LABEL.get(sex, sex), "level": LEVEL_LABEL.get(level, ""),
                "age_band": label, "pool": label in POOLS, "n": n, "ok": ok, "min": minimum,
                "p25": cz(quartiles[0], d) if quartiles else "",
                "p50": cz(quartiles[1], d) if quartiles else "",
                "p75": cz(quartiles[2], d) if quartiles else "",
                "_order": (metric.name, qualifier_label(qualifiers), sport_name, sex,
                           LEVEL_ORDER.get(level, -1), self._order.get(key, 999)),
            })
        rows.sort(key=lambda r: r["_order"])
        return rows

    def summary(self, sport_ids=None) -> dict:
        """Počty pro kroky: skupiny (použitelné), klienti ve výpočtu – za sporty ``sport_ids``."""
        self._load()
        groups = usable = 0
        for key, values in self._groups.items():
            sport_id = key[5]
            if sport_ids is not None and sport_id not in sport_ids or not self._needed(key):
                continue
            groups += 1
            usable += len(values) >= self.min_for(sport_id)
        if sport_ids is None:
            included, candidates = self.included, self.candidates
        else:
            included = sum(self.included_by_sport[s] for s in sport_ids)
            candidates = sum(self.candidates_by_sport[s] for s in sport_ids)
        ids = list(sport_ids or [])
        minimum = self.min_for(ids[0]) if len(ids) == 1 else self.min_subjects
        return {"groups": groups, "usable": usable, "included": included,
                "candidates": candidates, "min": minimum}


def rules_text(index: ReferenceIndex, sport=None) -> str:
    """Pravidla sportu (nebo obecná) jednou větou – pro kroky a přehled."""
    rule = index.rule_for(sport.pk) if sport is not None else index.general
    if sport is None:
        who = "Obecná pravidla pracoviště"
    elif sport.pk in index.rules:
        who = f"Vlastní pravidla – {sport.name}"
    else:
        who = f"{sport.name}: obecná pravidla pracoviště"
    parts = [f"věk {rule.bands_text}"
             + (" (podle ročníku)" if rule.age_mode == ReferenceRule.AgeMode.BIRTH_YEAR else ""),
             f"malá skupina: {rule.small_group_short}"]
    if rule.by_level:
        parts.append("rozlišuje se úroveň")
    if rule.max_years:
        parts.append(f"hodnoty nejvýš {rule.max_years} let staré")
    parts.append(f"skupina od {rule.effective_min(index.organization)} klientů")
    if not rule.enabled:
        parts.append("u klientů sportu se neukazuje")
    return f"{who}: " + "; ".join(parts) + "."


def reference_steps(index: ReferenceIndex, *, sport=None, sport_ids=None) -> list[dict]:
    """Kroky interních referencí: zdroj dat (souhlasy), pravidla skupin, skupiny, použití."""
    s = index.summary(sport_ids)
    rule = index.rule_for(sport.pk) if sport is not None else index.general
    research = index.source == Organization.ReferenceSource.RESEARCH
    enough = s["included"] >= s["min"]
    whose = f" ({sport.phrase})" if sport is not None else ""
    source_text = (f"{s['included']} z {s['candidates']} aktivních klientů{whose} vstupuje do "
                   f"výpočtu ({index.source_label}).")
    if research and not enough:
        source_text += (" Platný souhlas s výzkumem má málo klientů: buď souhlasy doplňte, "
                        "nebo správce přepne na všechny aktivní klienty, pokud to souhlasy "
                        "pracoviště pokrývají.")
    if not index.enabled:
        use = step(4, "Použití", False, "Srovnání je pro celé pracoviště vypnuté – "
                   "v grafech ani v týmovém přehledu se neukazují.",
                   url="#pracoviste", button="Nastavit", optional=True, admin_only=True)
    elif not rule.enabled:
        use = step(4, "Použití", False, f"Pro {sport.phrase} jsou interní reference vypnuté "
                   "(pravidla sportu).", url="#pravidla", button="Pravidla", optional=True)
    else:
        use = step(4, "Použití", True,
                   "Vlastní data rozhodují o postavení hodnoty jako první – ve zprávě "
                   "(srovnání v tabulce výsledků i v části Co to znamená pro váš sport), "
                   "jinak norma. Pásmo P25–P75 je i v dlaždicích a grafech na kartě "
                   "klienta (v grafu jen tam, kde pro klienta není norma s průměrem ± SD) "
                   "a v týmovém přehledu.",
                   url="#pracoviste", button="Nastavit", optional=True, admin_only=True)
    return [
        step(1, "Zdroj dat", enough, source_text, url="#pracoviste", button="Nastavit",
             admin_only=True),
        step(2, "Pravidla skupin", True, rules_text(index, sport), url="#pravidla",
             button="Pravidla", optional=True),
        step(3, "Skupiny", s["usable"] > 0,
             (f"{s['usable']} z {s['groups']} skupin má aspoň {s['min']} klientů – jen ty se "
              "použijí." if s["groups"] else
              "Zatím žádné měření klíčových ukazatelů u klientů, kteří do výpočtu vstupují."),
             url="#skupiny", button="Ke skupinám", count=(s["groups"] - s["usable"]) or None),
        use,
    ]
