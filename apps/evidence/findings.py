"""
Co jsme v článku našli – a co s tím (Články → článek, docs/clanky.md, docs/metodika.md).

AI při zpracování článku vypíše čísla a zjištění s doslovnou větou, kterou aplikace ověřila
v textu (``Article.ai_podklady``). Tady se z nich stávají **nálezy**: každý odpovídá na jednu
ze čtyř otázek u výsledku (apps/catalog/answers.py) a metodik u něj řekne *Použít*, *Upravit*
nebo *Nepoužít*. Vedle nich může zapsat **vlastní informaci** – to, co AI v článku nenašla.

| nález v článku | otázka u výsledku | co z něj po *Použít* vznikne |
|---|---|---|
| hodnoty skupiny (průměr ± SD, percentily) | Je to hodně, nebo málo? | norma |
| chyba měření (MDC, SEM, typická chyba) | Je změna skutečná? | MDC |
| hranice (pod 30 cm častější zranění) | Kdy má zpráva upozornit? | pravidlo |
| co funguje v tréninku | Co doporučit? | věta doporučení v pravidle |
| proč na tom záleží | Co to číslo znamená? | věta v popisu pro klienta |

Kdo za výsledek odpovídá (thresholds.may_decide, rules.rights), tomu *Použít* hned platí
a u záznamu je, kdo, kdy a podle které věty rozhodl. Od ostatních je to návrh, který čeká na
odpovědného metodika u výsledku. *Vrátit* záznam zase vyřadí (historie zůstane).

Rozhodnutí se pamatují v ``Article.nalezy``; klíč nálezu je otisk jeho obsahu, takže nové
zpracování téhož článku rozhodnutí neztratí.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.catalog.answers import ALERT, BY_KEY, CHANGE, COMPARE, MEANING
from apps.catalog.models import ChangeThreshold, Direction, MetricDef, Norm

from .models import Article

GROUPS, RELIABILITY, LIMITS, INSIGHTS = ("referencni_hodnoty", "spolehlivost", "prahy",
                                         "poznatky")
USED, PROPOSED, UNUSED = "pouzito", "navrh", "nepouzito"
STATE_LABELS = {USED: "použito", PROPOSED: "navrženo", UNUSED: "nepoužito"}
OWN_LABEL = "vaše informace"
MAX_SENTENCE, MAX_QUOTE, MAX_NOTE = 300, 1200, 500

# druh vlastní informace: klíč, popisek, část, do které patří (poznámka zůstane u článku)
OWN_KINDS = (
    ("srovnani", "Hodnoty skupiny – je to hodně, nebo málo", GROUPS),
    ("zmena", "Chyba měření – je změna skutečná", RELIABILITY),
    ("hranice", "Hranice – kdy má zpráva upozornit", LIMITS),
    ("doporuceni", "Co doporučit", INSIGHTS),
    ("vyznam", "Co číslo znamená (věta pro klienta)", INSIGHTS),
    ("poznamka", "Poznámka k článku (jen pro laboratoř)", ""),
)


class FindingError(ValueError):
    """Nález teď nejde použít – důvod pro uživatele."""


# --- nález -----------------------------------------------------------------------------------------

@dataclass
class Found:
    """Jedna věc z článku: co říká, čeho se týká, na kterou otázku odpovídá a co s ní je."""

    article: Article
    key: str
    part: str
    item: dict                             # hodnoty, jak se použijí (už po úpravě člověkem)
    question: str
    title: str = ""
    quote: str = ""
    metric: MetricDef | None = None
    sport: object = None                   # sport z článku, když ho katalog zná
    problem: str = ""                      # proč nejde použít (prázdné = jde)
    notes: list = field(default_factory=list)
    own: bool = False                      # doplnil člověk
    state: str = ""                        # "", pouzito, navrh, nepouzito
    who: str = ""
    when: datetime | None = None
    record: object = None                  # norma, MDC nebo pravidlo, které z nálezu vzniklo

    @property
    def question_label(self) -> str:
        if self.part == INSIGHTS and self.question == ALERT:
            return "Co doporučit"
        return BY_KEY[self.question].title

    @property
    def open(self) -> bool:
        """Čeká na rozhodnutí člověka?"""
        return not self.state

    @property
    def ready(self) -> bool:
        """Jde použít jedním kliknutím?"""
        return self.open and self.metric is not None and not self.problem

    @property
    def state_label(self) -> str:
        return STATE_LABELS.get(self.state, "")

    @property
    def kind(self) -> str:
        """Druh formuláře pro úpravu (klíč z OWN_KINDS)."""
        if self.part == INSIGHTS:
            return "vyznam" if self.question == MEANING else "doporuceni"
        return {GROUPS: "srovnani", RELIABILITY: "zmena", LIMITS: "hranice"}[self.part]


def question_of(part: str, item: dict) -> str:
    if part == INSIGHTS:
        return MEANING if item.get("druh") == "naroky" else ALERT
    return {GROUPS: COMPARE, RELIABILITY: CHANGE, LIMITS: ALERT}[part]


_KEY_FIELDS = ("velicina", "skupina", "prumer", "sd", "percentily", "statistika", "hodnota",
               "druh", "operator", "prah", "zjisteni", "pro_klienta", "citace")


def key_of(part: str, item: dict) -> str:
    """Otisk nálezu – stejný i po novém zpracování téhož článku."""
    data = {k: item[k] for k in _KEY_FIELDS if item.get(k) not in (None, "", {}, [])}
    text = json.dumps([part, data], ensure_ascii=False, sort_keys=True)
    return part[:3] + "-" + hashlib.sha1(text.encode()).hexdigest()[:10]


# --- slova ------------------------------------------------------------------------------------------

def cz(value) -> str:
    return "" if value is None else f"{value:g}".replace(".", ",")


def _upper(text: str) -> str:
    return text[:1].upper() + text[1:]


def _plain(text, limit: int = MAX_SENTENCE) -> str:
    return " ".join(str(text or "").split())[:limit]


def ages(low, high) -> str:
    if low and high:
        return f"{low}–{high} let"
    return f"od {low} let" if low else f"do {high} let" if high else ""


def group_words(item: dict, sport=None) -> str:
    """„ženy 18–30 let, tenis“ – pro koho hodnoty platí; bez údajů slova z článku."""
    sex = {"F": "ženy", "M": "muži"}.get(item.get("pohlavi") or "", "")
    head = " ".join(filter(None, [sex, ages(item.get("vek_od"), item.get("vek_do"))]))
    more = [sport.name.lower() if sport is not None else item.get("sport") or "",
            item.get("uroven") or ""]
    if item.get("hmotnost_od") or item.get("hmotnost_do"):
        more.append("hmotnost " + "–".join(cz(item.get(k)) or "?" for k in
                                           ("hmotnost_od", "hmotnost_do")) + " kg")
    text = ", ".join(filter(None, [head, *more]))
    return text or item.get("skupina") or "všichni"


def _unit(metric, item) -> str:
    unit = metric.unit if metric is not None else item.get("jednotka") or ""
    return "" if unit in ("", "-") else f" {unit}"


def values_words(item: dict, unit: str) -> str:
    if item.get("prumer") is not None:
        spread = f" ± {cz(item['sd'])}" if item.get("sd") else ""
        return f"{cz(item['prumer'])}{spread}{unit}"
    points = item.get("percentily") or {}
    if "25" in points and "75" in points:
        middle = f"medián {cz(points['50'])}, " if "50" in points else ""
        return f"{middle}prostřední polovina {cz(points['25'])}–{cz(points['75'])}{unit}"
    return ", ".join(f"P{k} {cz(v)}" for k, v in points.items()) + unit


OPERATOR_WORDS = {"<": "pod", "<=": "nejvýš", ">": "nad", ">=": "od"}


def _title(part: str, item: dict, metric, sport) -> str:
    unit = _unit(metric, item)
    if part == GROUPS:
        return f"{_upper(group_words(item, sport))}: {values_words(item, unit)}"
    if part == RELIABILITY:
        text = f"Chyba měření {cz(item['mdc'])}{unit}"
        return text + (f" ({item['vypocet']})" if item.get("vypocet") else "")
    if part == LIMITS:
        what = {"asymetrie": "Rozdíl stran ", "zmena": "Změna "}.get(item.get("druh"), "")
        sign = "%" if item.get("druh") == "asymetrie" else unit.strip()
        words = f"{what}{OPERATOR_WORDS.get(item['operator'], item['operator'])} {cz(item['prah'])}"
        text = _upper(words) + (f" {sign}" if sign else "")
        meaning = _plain(item.get("vyznam")).rstrip(".")
        return f"{text}: {meaning[:1].lower() + meaning[1:]}" if meaning else text
    return _plain(item.get("pro_klienta") or item.get("zjisteni"))


# --- výsledek a jednotky ---------------------------------------------------------------------------

@lru_cache(maxsize=4096)
def _fold(text: str) -> str:
    from apps.catalog.norms import _fold as fold

    return fold(text)


def result_choices(user) -> list[MetricDef]:
    """Výsledky, kterých se nález může týkat: hlavní výsledky produktů první, pak ostatní."""
    from apps.catalog.answers import key_results
    from apps.catalog.steps import tests_in_use

    key = key_results(tests_in_use(user).values())
    ids = {m.pk for m in key}
    others = [m for m in MetricDef.objects.filter(
        Q(organization__isnull=True) | Q(organization=user.organization), is_active=True)
        .order_by("name") if m.pk not in ids]
    for metric in key:
        metric.is_key = True
    return key + others


def guess_result(name: str, metrics, linked=()) -> MetricDef | None:
    """
    Výsledek podle názvu veličiny v článku: stejný název, jinak částečná shoda – nejdřív
    ukazatele přiřazené k článku, pak hlavní výsledky (``metrics`` je v tomto pořadí).
    """
    wanted = _fold(name or "")
    if not wanted:
        return None
    ranked = sorted(metrics, key=lambda m: m.pk not in linked)
    for metric in ranked:
        if wanted in (_fold(metric.name), _fold(metric.code.replace("_", " "))):
            return metric
    for metric in ranked:
        own = _fold(metric.name)
        if own and (own in wanted or wanted in own):
            return metric
    return None


def _converted(item: dict, metric, part: str) -> tuple[dict, str, str]:
    """
    Hodnoty v jednotkách ukazatele. Vrací (položka, poznámka, proč nejde použít);
    asymetrie je vždy v procentech, tam se nic nepřevádí.
    """
    from apps.catalog.threshold_ai import _factor, _unit_key

    unit = item.get("jednotka") or ""
    if part == LIMITS and item.get("druh") == "asymetrie":
        return item, "", ""
    if _unit_key(unit) == _unit_key(metric.unit) or not _unit_key(metric.unit):
        return item, "", ""
    if not unit:
        return item, f"jednotka v článku neuvedená, beru {metric.unit}", ""
    factor = _factor(unit, metric.unit)
    if factor is None:
        return item, "", (f"Článek ji uvádí v jednotce „{unit}“, u nás je v „{metric.unit}“ – "
                          "převod neznám. Hodnotu přepište přes Upravit.")
    item = dict(item, jednotka=metric.unit)
    for name in ("prumer", "sd", "prah", "mdc", "te"):
        if isinstance(item.get(name), int | float):
            item[name] = round(item[name] * factor, 6)
    item["percentily"] = {k: round(v * factor, 6)
                          for k, v in (item.get("percentily") or {}).items()}
    return item, f"přepočteno z {unit}", ""


def _reliability(items: list[dict]) -> list[dict]:
    """
    Chyba měření po veličinách a skupinách: MDC přímo z článku, jinak spočítaná ze SEM nebo
    typické chyby (MDC95 = 1,96 × √2 × SEM), případně z ICC a SD. Co na MDC nestačí (samotné
    ICC, CV %), je jen podklad pro zdůvodnění metodiky.
    """
    import math

    groups: dict = {}
    for item in items:
        groups.setdefault((_fold(item.get("velicina") or ""), item.get("populace") or ""),
                          []).append(item)
    out = []
    for rows in groups.values():
        by = {}
        for row in rows:
            by.setdefault(row.get("statistika"), row)
        source = next((by[s] for s in ("MDC", "SEM", "TE") if s in by), None)
        if source is not None and isinstance(source.get("hodnota"), int | float):
            stat, value = source["statistika"], float(source["hodnota"])
            quote = source.get("citace") or ""
            level = (90 if "90" in quote and "95" not in quote else
                     95 if "95" in quote else None)
            if stat == "MDC":
                found = {"mdc": value, "vypocet": "", "te": None, "hladina": level}
            else:
                found = {"mdc": round(1.96 * math.sqrt(2) * value, 3), "te": value, "hladina": 95,
                         "vypocet": f"spočítáno {'ze SEM' if stat == 'SEM' else 'z typické chyby'} "
                                    f"{cz(value)}"}
        elif {"ICC", "SD"} <= set(by) and 0 < float(by["ICC"].get("hodnota") or 0) < 1:
            source = by["SD"]
            sem = float(source["hodnota"]) * math.sqrt(1 - float(by["ICC"]["hodnota"]))
            found = {"mdc": round(1.96 * math.sqrt(2) * sem, 3), "te": round(sem, 3),
                     "hladina": 95, "vypocet": f"spočítáno z ICC {cz(by['ICC']['hodnota'])} a SD "
                                               f"{cz(source['hodnota'])}"}
        else:
            continue
        out.append({**source, **found})
    return out


# --- nálezy článku ---------------------------------------------------------------------------------

def state_of(article) -> dict:
    data = article.nalezy if isinstance(article.nalezy, dict) else {}
    return {"rozhodnuti": dict(data.get("rozhodnuti") or {}),
            "vlastni": list(data.get("vlastni") or []), "hotovo": data.get("hotovo")}


def _raw(article) -> list[tuple[str, dict, bool]]:
    """(část, položka, doplnil člověk?) – nálezy AI a vlastní informace."""
    basis = article.ai_podklady if isinstance(article.ai_podklady, dict) else {}

    def items(part):
        return [i for i in basis.get(part) or [] if isinstance(i, dict) and i.get("citace")]

    rows = [(GROUPS, i, False) for i in items(GROUPS)]
    rows += [(RELIABILITY, i, False) for i in _reliability(items(RELIABILITY))]
    rows += [(LIMITS, i, False) for i in items(LIMITS)
             if i.get("operator") in OPERATOR_WORDS and isinstance(i.get("prah"), int | float)]
    rows += [(INSIGHTS, i, False) for i in items(INSIGHTS)
             if i.get("pro_klienta") or i.get("zjisteni")]
    rows += [(i["cast"], i, True) for i in state_of(article)["vlastni"]
             if isinstance(i, dict) and i.get("cast") in (GROUPS, RELIABILITY, LIMITS, INSIGHTS)]
    return rows


class Catalog:
    """
    Z čeho se vybírá a s čím se nálezy porovnávají: výsledky a sporty pracoviště a záznamy,
    které z článků už vznikly – načtené pár dotazy pro víc článků najednou.
    """

    def __init__(self, user, metrics=None):
        from apps.subjects.models import Sport

        self.user = user
        self.metrics = result_choices(user) if metrics is None else list(metrics)
        self.by_code = {m.code: m for m in self.metrics}
        self.sports = list(Sport.objects.for_user(user).order_by("name"))
        self._norms: dict = {}
        self._thresholds: dict = {}
        self._rules: dict = {}
        self._alerts: list | None = None

    def load(self, articles) -> Catalog:
        """Záznamy, které z článků vznikly (i dřív, přes Normy a MDC): jedním dotazem na druh."""
        from apps.rules.models import Rule

        ids = [a.pk for a in articles]
        for norm in (Norm.objects.filter(article__in=ids).select_related("sport", "metric")
                     .order_by("pk")):
            self._norms.setdefault(norm.article_id, []).append(norm)
        for item in (ChangeThreshold.objects.filter(article__in=ids, kind="mdc")
                     .select_related("sport").order_by("pk")):
            self._thresholds.setdefault(item.article_id, []).append(item)
        for rule in (Rule.objects.filter(rule_articles__article__in=ids)
                     .filter(Q(organization__isnull=True)
                             | Q(organization=self.user.organization))
                     .exclude(status=Rule.Status.REPLACED)
                     .prefetch_related("rule_articles").order_by("pk")):
            for link in rule.rule_articles.all():
                self._rules.setdefault(link.article_id, []).append(rule)
        return self

    def norm(self, article, uid):
        return next((n for n in self._norms.get(article.pk, ()) if str(n.uid) == uid), None)

    def threshold(self, article, uid):
        return next((t for t in self._thresholds.get(article.pk, ()) if str(t.uid) == uid), None)

    def rule(self, article, code):
        return next((r for r in self._rules.get(article.pk, ()) if r.code == code), None)

    def alerts(self) -> list:
        """Platná pravidla pracoviště – hledá se v nich věta doporučení."""
        from apps.rules.models import Rule

        if self._alerts is None:
            self._alerts = list(Rule.objects.filter(
                Q(organization__isnull=True) | Q(organization=self.user.organization),
                status=Rule.Status.ACTIVE))
        return self._alerts


def found_in(article, user, catalog: Catalog | None = None) -> list[Found]:
    """Nálezy článku v pořadí čtyř otázek, s rozhodnutím a tím, co z nich vzniklo."""
    catalog = catalog or Catalog(user).load([article])
    linked = {m.pk for m in article.metrics.all()}
    decided = state_of(article)["rozhodnuti"]
    rows, out = _raw(article), []
    named = [guess_result(i.get("velicina") or "", catalog.metrics, linked) for _, i, _ in rows]
    # poznatek veličinu nemá (jen schopnost) – patří k výsledku, o kterém je zbytek článku
    main = next((m for m in named if m is not None), None) or next(
        (m for m in catalog.metrics if m.pk in linked), None)
    for (part, raw, own), guess in zip(rows, named, strict=True):
        key = raw.get("klic") or key_of(part, raw)
        decision = decided.get(key) or {}
        item = {**raw, **(decision.get("upraveno") or {})}
        chosen = catalog.by_code.get(decision.get("ukazatel") or item.get("ukazatel") or "")
        metric = chosen or guess or (main if part == INSIGHTS else None)
        out.append(_build(article, key, part, item, own, metric, catalog, decision))
    order = {MEANING: 0, COMPARE: 1, CHANGE: 2, ALERT: 3}
    out.sort(key=lambda f: (order[f.question], f.part == INSIGHTS))
    return out


def _build(article, key, part, item, own, metric, catalog, decision) -> Found:
    from apps.catalog.article_norms import guess_sport

    found = Found(article=article, key=key, part=part, item=item, own=own, metric=metric,
                  question=question_of(part, item), quote=item.get("citace") or "")
    if part == GROUPS:
        if "sport_id" in item:                  # sport vybral člověk (0 = všechny)
            found.sport = next((s for s in catalog.sports if s.pk == item["sport_id"]), None)
        else:
            found.sport = guess_sport(" ".join(filter(None, [item.get("sport"),
                                                             item.get("skupina")])),
                                      catalog.sports)
        studied = _plain(item.get("sport"), 60)
        if studied and found.sport is None:
            found.notes.append(f"sport ve studii: {studied}, platí pro všechny klienty")
        if not item.get("sd") and not (item.get("percentily") or {}):
            found.problem = ("Článek neuvádí rozptyl (SD) – bez něj nejde říct, co je ještě "
                             "běžné. Když ho znáte, doplňte ho přes Upravit.")
    if metric is not None and part != INSIGHTS:
        found.item, note, problem = _converted(item, metric, part)
        found.problem = found.problem or problem
        if note:
            found.notes.append(note)
    found.title = _title(part, found.item, metric, found.sport)
    _apply(found, decision, catalog)
    return found


def _apply(found: Found, decision: dict, catalog: Catalog) -> None:
    """
    Co s nálezem je: rozhodnutí člověka a záznam, který z něj vznikl (i dřív mimo tuto stránku).
    Když záznam mezitím někdo vyřadil, nález zase čeká.
    """
    state = decision.get("stav") or ""
    found.who = decision.get("kdo") or ""
    try:
        found.when = datetime.fromisoformat(decision["kdy"])
    except (KeyError, TypeError, ValueError):
        found.when = None
    if state == UNUSED:
        found.state = UNUSED
        return
    if found.part == INSIGHTS:
        if _text_in_use(found, catalog):
            found.state = USED
        return
    if found.metric is None:
        return
    record = _record(found, decision, catalog) or _same_record(found, catalog)
    if record is not None and record.status in (record.Status.ACTIVE, record.Status.PROPOSED):
        found.record = record
        found.state = USED if record.status == record.Status.ACTIVE else PROPOSED
        if not found.who:
            found.who = record.decided_by_name or record.proposed_by_name
            found.when = record.decided_at


def _record(found: Found, decision: dict, catalog: Catalog):
    """Norma, MDC nebo pravidlo podle rozhodnutí (pravidlo v aktuální verzi)."""
    ref = decision.get("id")
    if not ref:
        return None
    return {GROUPS: catalog.norm, RELIABILITY: catalog.threshold,
            LIMITS: catalog.rule}[found.part](found.article, ref)


def _same_record(found: Found, catalog: Catalog):
    """Stejná hodnota ze stejného článku zapsaná jinudy (Normy, MDC, Pravidla)."""
    if found.part == GROUPS:
        wanted = _norm_fields(found)
        return next((n for n in catalog._norms.get(found.article.pk, ())
                     if n.metric_id == found.metric.pk and n.status in _LIVE
                     and n.mean == wanted["mean"] and n.sd == wanted["sd"]
                     and (n.percentiles or {}) == wanted["percentiles"]
                     and (n.sex, n.age_min, n.age_max) == (wanted["sex"], wanted["age_min"],
                                                           wanted["age_max"])), None)
    if found.part == RELIABILITY:
        return next((t for t in catalog._thresholds.get(found.article.pk, ())
                     if t.metric_id == found.metric.pk and t.status in _LIVE
                     and abs(t.value - found.item["mdc"]) < 1e-6), None)
    condition = _condition(found)
    return next((r for r in catalog._rules.get(found.article.pk, ())
                 if r.status in _LIVE and r.condition == condition), None)


def _sentence(found: Found) -> str:
    return _plain(found.item.get("pro_klienta") or found.item.get("zjisteni"))


def _text_in_use(found: Found, catalog: Catalog) -> bool:
    text = _sentence(found)
    if not text or found.metric is None:
        return False
    if found.question == MEANING:
        return text in " ".join(found.metric.athlete_text.split())
    from apps.rules import simple

    return any(text in " ".join(r.recommendation_template.split()) for r in catalog.alerts()
               if simple.concerns(r, found.metric))


_LIVE = (Norm.Status.ACTIVE, Norm.Status.PROPOSED)


# --- použít ------------------------------------------------------------------------------------------

def _person(user) -> str:
    """Celé jméno do záznamu (přenáší se s katalogem – přihlašovací jméno ne)."""
    return user.get_full_name() if user is not None else ""


def _source(article) -> str:
    return f"z článku {article.short_cite}"


def _norm_fields(found: Found) -> dict:
    from apps.catalog.norms import LEVELS, normalize

    item = found.item
    return {"sport": found.sport,
            "sex": item.get("pohlavi") if item.get("pohlavi") in ("F", "M") else "",
            "age_min": item.get("vek_od") or None, "age_max": item.get("vek_do") or None,
            "level": normalize(item.get("uroven") or "", LEVELS) or "",
            "mass_min": item.get("hmotnost_od"), "mass_max": item.get("hmotnost_do"),
            "mean": item.get("prumer") if item.get("sd") else None, "sd": item.get("sd"),
            "percentiles": dict(item.get("percentily") or {}),
            "sample_size": item.get("n") or None}


def group_key(found: Found) -> tuple:
    """Skupina, pro kterou hodnoty platí – pro jednu skupinu platí jen jedny."""
    return Norm(metric=found.metric, **_norm_fields(found)).scope_key


def _condition(found: Found) -> dict:
    from apps.rules import simple

    return simple.condition_of(found.metric, _limit(found))


def _limit(found: Found):
    from apps.rules import simple

    item = found.item
    kind = {"asymetrie": simple.ASYMMETRY, "zmena": simple.CHANGE}.get(item.get("druh"),
                                                                       simple.METRIC)
    return simple.Sentence(item["operator"], item["prah"], kind,
                           item.get("doporuceni") or "", item.get("vyznam") or "")


def _scope(found: Found, sport=None):
    """Pro který sport nález platí: vybraný, u hodnot skupiny i ten z článku."""
    return sport or (found.sport if found.part == GROUPS else None)


def may_decide(user, found: Found, sport=None) -> bool:
    """Platí po Použít hned, nebo je to jen návrh pro odpovědného metodika?"""
    from apps.catalog import thresholds
    from apps.rules import rights

    if found.metric is None:
        return False
    if found.part == LIMITS:
        return rights.may_edit(user, _condition(found), getattr(sport, "pk", None))
    return thresholds.may_decide(user, found.metric, _scope(found, sport))


def replaces(found: Found) -> str:
    """„30,1 ± 4,0 (Smith 2019)“ – platné hodnoty, které by Použít vyměnilo; jinak prázdné."""
    from apps.catalog import norms, thresholds

    if not found.ready:
        return ""
    if found.part == GROUPS:
        draft = Norm(metric=found.metric, **_norm_fields(found))
        current = norms.active_for_scope(draft)
        return f"{current.values_text} ({current.short_source})" if current is not None else ""
    if found.part == RELIABILITY:
        current = thresholds.general(found.metric, "mdc")
        if current is not None and abs(current.value - found.item["mdc"]) > 1e-6:
            return f"{cz(current.value)}{_unit(found.metric, found.item)}"
    return ""


def already_alerts(found: Found, user) -> str:
    """„je menší než 25 cm“ – platné upozornění výsledku na stejnou stranu; hranice by přidala druhé."""
    from apps.rules import simple

    if not found.ready or found.part != LIMITS:
        return ""
    limit = _limit(found)

    def side(sentence):
        if sentence.op == simple.WORSE:
            return "<" if found.metric.direction != Direction.LOWER else ">"
        return sentence.op[:1]

    for rule in simple.about(found.metric, user.organization, statuses=("platna",)):
        if (rule.sentence is not None and rule.applies_to_sport_id is None
                and rule.sentence.kind == limit.kind and side(rule.sentence) == side(limit)):
            return simple.words(found.metric, rule.sentence)
    return ""


@transaction.atomic
def use(found: Found, user, *, sport=None) -> str:
    """
    Nález se použije: kdo za výsledek odpovídá, tomu hned platí, jinak vznikne návrh. Vrací
    větu pro uživatele; co nejde, ohlásí FindingError a nic se nezmění. ``sport`` = jen pro něj.
    """
    if found.metric is None:
        raise FindingError("Vyberte, kterého výsledku se nález týká.")
    if found.problem:
        raise FindingError(found.problem)
    decide = may_decide(user, found, sport)
    if decide:
        accept(found.article, user, metric=found.metric)
    if found.part == GROUPS:
        found.sport = sport or found.sport
        record = _use_group(found, user, decide)
    elif found.part == RELIABILITY:
        record = _use_reliability(found, user, decide, sport)
    elif found.part == LIMITS:
        record = _use_limit(found, user, decide, sport)
    else:
        record = _use_text(found, user, decide)
    found.record, found.state = record, USED if decide else PROPOSED
    ref = getattr(record, "uid", None) or getattr(record, "code", "")
    _decide(found, user, found.state, id=str(ref))
    if decide:
        return f"{found.title} – použito u výsledku {found.metric.name}."
    who = who_decides(user, found.metric, _scope(found, sport))
    return f"{found.title} – navrženo. Rozhodne {who}, který za {found.metric.name} odpovídá."


def who_decides(user, metric, sport=None) -> str:
    from apps.catalog.threshold_views import deciders

    return ", ".join(deciders(user, metric, sport)) or "správce"


def _detail(found: Found) -> str:
    article, bits = found.article, []
    if found.quote:
        bits.append(f"Z článku: „{found.quote}“")
    if found.own:
        bits.append("Zapsáno ručně u článku.")
    if found.item.get("vypocet"):
        bits.append(_upper(found.item["vypocet"]) + ".")
    who = found.item.get("skupina") or found.item.get("populace") or article.population_text()
    if who:
        bits.append(f"Skupina ve studii: {who}.")
    bits.extend(_upper(n) + "." for n in found.notes)
    return "\n".join(bits)[:4000]


def _proposal(found: Found, sport_id):
    """Čekající návrh z nálezu pro stejné klienty – přijme se on, druhý nevzniká."""
    record = found.record if found.state == PROPOSED else None
    scope = getattr(record, "applies_to_sport_id", getattr(record, "sport_id", None))
    return record if scope == sport_id else None


def _use_group(found: Found, user, decide: bool) -> Norm:
    from apps.catalog import article_norms, norms

    article, item = found.article, found.item
    record = _proposal(found, getattr(found.sport, "pk", None))
    if record is None:
        origin = item.get("zdroj") if item.get("zdroj") == article_norms.FROM_TABLE \
            else article_norms.FROM_TEXT
        record = norms.propose(
            found.metric, user=user, organization=user.organization, **_norm_fields(found),
            source_citation=article_norms.citation(article), source_doi=article.doi or "",
            article=article, detail=_detail(found),
            ai={"z_clanku": origin, "klic": found.key, "citace": found.quote,
                "skupina": item.get("skupina") or ""})
    if decide:
        norms.activate(record, user=user, reason=f"Použito {_source(article)}.")
    return record


def _use_reliability(found: Found, user, decide: bool, sport=None) -> ChangeThreshold:
    from apps.catalog import article_norms, thresholds

    article, item = found.article, found.item
    record = _proposal(found, getattr(sport, "pk", None))
    if record is None:
        record = thresholds.propose(
            found.metric, "mdc", user=user, value=float(item["mdc"]), sport=sport,
            typical_error=item.get("te"), mdc_level=item.get("hladina"),
            source_kind=ChangeThreshold.SourceKind.LITERATURE,
            citation=article_norms.citation(article), doi=article.doi or "", article=article,
            detail=_detail(found)[:2000], ai={"klic": found.key, "citace": found.quote})
    if decide:
        thresholds.activate(record, user=user, reason=f"Použito {_source(article)}.")
    return record


def _use_limit(found: Found, user, decide: bool, sport=None):
    from apps.rules import simple, versions

    reason = f"Hranice {_source(found.article)}" + (f": „{found.quote}“" if found.quote else ".")
    if (rule := _proposal(found, getattr(sport, "pk", None))) is not None:
        if decide:
            versions.activate(rule, user=user, reason=reason[:2000])
        return rule
    rule = simple.create(user, found.metric, _limit(found), article=found.article,
                         quote=found.quote, activate=decide, reason=reason[:2000], sport=sport)
    if decide and sport is None:
        clear_no_alert(found.metric)
    return rule


def clear_no_alert(metric) -> None:
    """Výsledek dostal upozornění – vědomé „bez upozornění“ už neplatí."""
    if metric.no_alert:
        metric.no_alert = False
        metric.save(update_fields=["no_alert", "updated_at"])


def _use_text(found: Found, user, decide: bool):
    """Věta do popisu pro klienta, nebo do doporučení u upozornění výsledku."""
    from apps.rules import simple

    metric, text = found.metric, _sentence(found)
    if not text:
        raise FindingError("Doplňte větu, která má být ve zprávě.")
    if not decide:
        raise FindingError(f"Texty zprávy u výsledku {metric.name} mění "
                           f"{who_decides(user, metric)}.")
    if problem := simple.problem_with(text):
        raise FindingError(problem)
    if found.question == MEANING:
        joined = " ".join(filter(None, [metric.athlete_text.strip(), text]))
        metric.athlete_text = joined
        metric.save(update_fields=["athlete_text", "updated_at"])
        return None
    rules = [r for r in simple.about(metric, user.organization, statuses=("platna",))
             if r.sentence is not None and simple.on_worse_side(metric, r.sentence)]
    reason = f"Doporučení {_source(found.article)}."
    if rules:
        for rule in rules:
            simple.add_recommendation(rule, user, text, reason=reason, article=found.article,
                                      quote=found.quote)
        return None
    if not worse_possible(metric):
        raise FindingError(
            "Doporučení se ukáže u upozornění, a výsledek zatím žádné nemá. Nejdřív použijte "
            "hranici nebo hodnoty skupiny, nebo ho doplňte v otázce Kdy má zpráva upozornit.")
    simple.create(user, metric, simple.Sentence(simple.WORSE, None, simple.METRIC, text),
                  article=found.article, quote=found.quote, reason=reason)
    clear_no_alert(metric)
    return None


def worse_possible(metric) -> bool:
    """Jde upozornit na „horší než běžné rozmezí“? (směr je daný a je norma s průměrem a SD)"""
    if metric.direction not in (Direction.HIGHER, Direction.LOWER):
        return False
    return any(n.has_sd for n in Norm.objects.filter(metric=metric, status=Norm.Status.ACTIVE))


# --- nepoužít, vrátit, upravit --------------------------------------------------------------------

def _save(article, data: dict) -> None:
    article.nalezy = data
    article.save(update_fields=["nalezy", "updated_at"])


def _decide(found: Found, user, state: str, **extra) -> None:
    data = state_of(found.article)
    before = data["rozhodnuti"].get(found.key) or {}
    kept = {k: before[k] for k in ("upraveno", "ukazatel") if k in before}
    data["rozhodnuti"][found.key] = {
        **kept, "ukazatel": found.metric.code if found.metric is not None else "",
        "stav": state, "kdo": _person(user), "kdy": timezone.now().isoformat(),
        **{k: v for k, v in extra.items() if v}}
    _save(found.article, data)


def skip(found: Found, user) -> None:
    """Nepoužít: nález už se nenabízí (jde vrátit)."""
    _decide(found, user, UNUSED)
    found.state = UNUSED


@transaction.atomic
def undo(found: Found, user) -> str:
    """
    Vrátit: nález zase čeká na rozhodnutí. Co z něj platilo, se vyřadí (zůstane v historii);
    když vyměnil dřívější hodnoty, platí znovu ty.
    """
    if found.state == USED and not may_decide(user, found):
        raise FindingError(f"O výsledku {found.metric.name} rozhoduje "
                           f"{who_decides(user, found.metric)}.")
    reason = f"Vráceno u článku {found.article.short_cite}."
    if found.state in (USED, PROPOSED):
        if found.part == INSIGHTS:
            _undo_text(found, user, reason)
        elif found.record is not None:
            _undo_record(found, user, reason)
    data = state_of(found.article)
    decision = data["rozhodnuti"].pop(found.key, None) or {}
    if kept := {k: decision[k] for k in ("upraveno", "ukazatel") if k in decision}:
        data["rozhodnuti"][found.key] = kept         # úprava člověka zůstane připravená
    _save(found.article, data)
    found.state, found.record = "", None
    return f"{found.title} – vráceno, zpráva to nepoužívá."


def _undo_record(found: Found, user, reason: str) -> None:
    from apps.catalog import norms, thresholds
    from apps.rules import versions

    record = found.record
    module = {GROUPS: norms, RELIABILITY: thresholds, LIMITS: versions}[found.part]
    if record.status == record.Status.PROPOSED:
        module.reject(record, user=user, reason=reason)
        return
    module.retire(record, user=user, reason=reason)
    if found.part == LIMITS:
        return
    before = (type(record).objects.filter(replaced_by=record, status=record.Status.REPLACED)
              .order_by("-decided_at", "-pk").first())
    if before is not None and module.active_for_scope(*(
            (before,) if found.part == GROUPS
            else (before.metric, before.kind, before.scope_key))) is None:
        before.replaced_by = None
        module.activate(before, user=user, reason=reason)


def _undo_text(found: Found, user, reason: str) -> None:
    from apps.rules import simple

    metric, text = found.metric, _sentence(found)
    if found.question == MEANING:
        metric.athlete_text = " ".join(metric.athlete_text.replace(text, " ").split())
        metric.save(update_fields=["athlete_text", "updated_at"])
        return
    for rule in simple.about(metric, user.organization, statuses=("platna",)):
        simple.remove_recommendation(rule, user, text, reason=reason)


# --- úprava a vlastní informace -------------------------------------------------------------------

def _number(post, name: str, label: str, *, whole: bool = False, required: bool = False):
    raw = (post.get(name) or "").strip().replace(",", ".").replace("−", "-").replace(" ", "")
    if not raw:
        if required:
            raise FindingError(f"Doplňte {label}.")
        return None
    try:
        value = float(raw)
    except ValueError:
        raise FindingError(f"Pole „{label}“ musí být číslo.") from None
    if value != value or abs(value) > 1e9:
        raise FindingError(f"Pole „{label}“ musí být číslo.")
    return int(value) if whole or value.is_integer() else value


def read_group(post) -> dict:
    """Hodnoty skupiny z formuláře (úprava nálezu, vlastní informace, vlastní hodnoty)."""
    low, high = (_number(post, "vek_od", "věk od", whole=True),
                 _number(post, "vek_do", "věk do", whole=True))
    if low and high and low > high:
        raise FindingError("Věk od je větší než věk do.")
    sd = _number(post, "sd", "rozptyl (SD)", required=True)
    if sd <= 0:
        raise FindingError("Rozptyl (SD) musí být větší než nula.")
    sex = post.get("pohlavi") or ""
    return {"pohlavi": sex if sex in ("F", "M") else "", "vek_od": low, "vek_do": high,
            "prumer": _number(post, "prumer", "průměr", required=True), "sd": sd,
            "n": _number(post, "n", "počet lidí", whole=True)}


def read_limit(post) -> dict:
    op = post.get("operator") or ""
    if op not in OPERATOR_WORDS:
        raise FindingError("Vyberte, jestli je hranice „menší než“, nebo „větší než“.")
    return {"operator": op, "prah": _number(post, "prah", "hranici", required=True)}


def _read(part: str, kind: str, post) -> dict:
    """Pole formuláře podle druhu informace → položka nálezu (jen to, co se zadává)."""
    if part == GROUPS:
        item = read_group(post)
        if "sport" in post:
            raw = post.get("sport") or ""
            item["sport_id"] = int(raw) if raw.isdigit() else 0
        return item
    if part == RELIABILITY:
        value = _number(post, "mdc", "chybu měření", required=True)
        if value <= 0:
            raise FindingError("Chyba měření musí být větší než nula.")
        return {"mdc": value, "vypocet": "", "te": None, "hladina": None}
    if part == LIMITS:
        return {**read_limit(post), "doporuceni": _plain(post.get("doporuceni"), 1000)}
    text = _plain(post.get("text"))
    if not text:
        raise FindingError("Napište větu, která má být ve zprávě.")
    return {"pro_klienta": text}


def edit(found: Found, post, catalog: Catalog) -> Found:
    """Upraví nález (výsledek, skupinu, čísla, větu) – použije se pak s těmito hodnotami."""
    metric = next((m for m in catalog.metrics if str(m.pk) == post.get("vysledek")), None)
    if metric is None:
        raise FindingError("Vyberte, kterého výsledku se nález týká.")
    changes = _read(found.part, found.kind, post)
    if found.part != INSIGHTS:
        changes["jednotka"] = metric.unit          # člověk píše v jednotce výsledku
    data = state_of(found.article)
    decision = data["rozhodnuti"].get(found.key) or {}
    decision["upraveno"] = {**(decision.get("upraveno") or {}), **changes}
    decision["ukazatel"] = metric.code
    data["rozhodnuti"][found.key] = decision
    _save(found.article, data)
    return find(found.article, catalog.user, found.key, catalog)


def assign(found: Found, metric, catalog: Catalog) -> Found:
    """Jen vybere výsledek, kterého se nález týká (když ho aplikace nepoznala)."""
    data = state_of(found.article)
    decision = data["rozhodnuti"].get(found.key) or {}
    decision["ukazatel"] = metric.code
    data["rozhodnuti"][found.key] = decision
    _save(found.article, data)
    return find(found.article, catalog.user, found.key, catalog)


def find(article, user, key: str, catalog: Catalog | None = None) -> Found | None:
    return next((f for f in found_in(article, user, catalog) if f.key == key), None)


def add_own(article, post, catalog: Catalog) -> Found | None:
    """
    Vlastní informace k článku: výsledek, druh a hodnoty, volitelně věta z článku. Vrací nález
    (použije ho ``use``), u poznámky pro laboratoř None.
    """
    from .justifications import verify_quote

    kind = next((k for k in OWN_KINDS if k[0] == post.get("druh")), None)
    if kind is None:
        raise FindingError("Vyberte, co chcete doplnit.")
    if kind[0] == "poznamka":
        note = _plain(post.get("text"), MAX_NOTE)
        if not note:
            raise FindingError("Napište poznámku.")
        article.curator_note = "\n".join(filter(None, [article.curator_note.strip(), note]))
        article.save(update_fields=["curator_note", "updated_at"])
        return None
    metric = next((m for m in catalog.metrics if str(m.pk) == post.get("vysledek")), None)
    if metric is None:
        raise FindingError("Vyberte výsledek, kterého se informace týká.")
    part = kind[2]
    item = _read(part, kind[0], post)
    quote = _plain(post.get("citace"), MAX_QUOTE)
    item.update({"cast": part, "ukazatel": metric.code, "velicina": metric.name,
                 "jednotka": metric.unit, "citace": quote,
                 "overeno": bool(quote) and verify_quote(article, quote),
                 "kdo": _person(catalog.user), "kdy": timezone.now().isoformat()})
    if part == INSIGHTS:
        item["druh"] = "naroky" if kind[0] == "vyznam" else "trenink"
    data = state_of(article)
    item["klic"] = "vl-" + hashlib.sha1(
        json.dumps([item, len(data["vlastni"])], ensure_ascii=False).encode()).hexdigest()[:10]
    data["vlastni"].append(item)
    _save(article, data)
    return find(article, catalog.user, item["klic"], catalog)


def remove_own(found: Found, user) -> None:
    """Vlastní informace pryč i s tím, co z ní platilo."""
    if found.state in (USED, PROPOSED):
        undo(found, user)
    data = state_of(found.article)
    data["vlastni"] = [i for i in data["vlastni"] if i.get("klic") != found.key]
    data["rozhodnuti"].pop(found.key, None)
    _save(found.article, data)


# --- článek -------------------------------------------------------------------------------------------

def accept(article, user, *, metric=None) -> bool:
    """
    Použitý článek je zařazený v knihovně: doplní se, co AI vypsala (jen do prázdných polí),
    a článek patří k výsledku, u kterého se použil. Kdo knihovnu neupravuje, článek nemění.
    """
    from . import ai_draft
    from .views import can_edit

    if not can_edit(user):
        return False
    draft = article.ai_draft or {}
    if article.ai_draft_ready and "hlavni_zjisteni" in draft:
        initial, _ = ai_draft.initial_from(draft, article, user.organization)
        for name, value in initial.items():
            if name == "sports":
                article.sports.add(*value)
            elif not getattr(article, name) or name == "title":
                setattr(article, name, value)
    if article.status == Article.Status.SUGGESTED or metric is not None:
        article.status = Article.Status.APPROVED     # i dřív zamítnutý, když se z něj něco použije
    article.save()
    if metric is not None:
        article.metrics.add(metric)
    return True


def finish(article, user) -> None:
    """Hotovo: článek je prošlý – AI návrh se uzavře a článek už nečeká."""
    draft = article.ai_draft or {}
    topics = draft.get("temata") if isinstance(draft.get("temata"), dict) else {}
    if accept(article, user):
        for key, target in (("ukazatele", article.metrics), ("testy", article.protocols)):
            target.add(*[i["pk"] for i in topics.get(key) or [] if i.get("pk")])
        article.ai_draft = None
    data = state_of(article)
    data["hotovo"] = {"kdo": _person(user), "kdy": timezone.now().isoformat()}
    article.nalezy = data
    article.save()


def is_waiting(article) -> bool:
    """
    Čeká přečtený článek na člověka? AI ho zpracovala a nikdo ho ještě neprošel (Hotovo, nebo
    uložení formuláře článku). Navržené články, které nikdo nečetl, jsou jen v knihovně.
    """
    if article.status == Article.Status.REJECTED or state_of(article)["hotovo"]:
        return False
    return article.ai_draft_ready or (article.status == Article.Status.SUGGESTED
                                      and bool(article.ai_podklady))


# --- nálezy k jednomu výsledku (stránka výsledku) ------------------------------------------------

def for_metric(metric, user, *, parts=None) -> list[Found]:
    """
    Nálezy z článků knihovny, které se týkají výsledku – k výběru na stránce výsledku. Bez
    zamítnutých článků a bez nálezů, u kterých metodik řekl Nepoužít.
    """
    articles = list(Article.objects.exclude(status=Article.Status.REJECTED)
                    .filter(Q(ai_podklady__isnull=False) | Q(nalezy__isnull=False))
                    .prefetch_related("metrics").order_by("-year", "title"))
    catalog = Catalog(user).load(articles)
    out = []
    for article in articles:
        out += [f for f in found_in(article, user, catalog)
                if f.metric is not None and f.metric.pk == metric.pk and f.state != UNUSED
                and (parts is None or f.part in parts)]
    return out
