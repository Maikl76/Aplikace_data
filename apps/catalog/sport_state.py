"""
Sport ve čtyřech krocích (docs/metodika.md): co se u něj liší od ostatních a co je na řadě.

1. **Které testy** – balíček, který se klientovi sportu při testování zaškrtne sám;
2. **Na čem záleží** – schopnosti, které ve sportu rozhodují, a čím se měří;
3. **Jiné hodnoty než ostatní** – kde má sport vlastní srovnání, chybu měření nebo upozornění;
4. **Co pomáhá v tréninku** – schválené poznatky z článků ke schopnostem.

Nic z toho není povinné: bez toho zpráva platí tak, jak ji nastavil metodik produktu. Kroky
částí, které se u sportu nepoužívají (Co aplikace ukazuje), chybí. Jedna pravda pro seznam
sportů, stránku sportu i Asistentku; čte se jen nastavení, nic o klientech.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.db.models import Q
from django.urls import reverse

from apps.core import access, modules
from apps.core.cestina import ze

from . import answers
from .models import ChangeThreshold, Norm, ReviewStatus, SportDemand, TestBattery

TESTS, DEMANDS, VALUES, TRAINING = "1", "2", "3", "4"
TITLES = {TESTS: "Které testy", DEMANDS: "Na čem záleží", VALUES: "Jiné hodnoty než ostatní",
          TRAINING: "Co pomáhá v tréninku"}
# co se u sportu hlídá: věta pro klienta je společná a upozornění literatura u všeho nemá
ASKED = (answers.COMPARE, answers.CHANGE)


def sport_url(sport, step: str = "", anchor: str = "") -> str:
    """Stránka sportu na daném kroku."""
    return (reverse("sport_detail", args=[sport.pk]) + (f"?krok={step}" if step else "")
            + (f"#{anchor}" if anchor else ""))


@dataclass
class SportState:
    sport: object
    tests: list = field(default_factory=list)       # testy z balíčků
    demands: list = field(default_factory=list)     # nároky, které platí nebo čekají
    results: list = field(default_factory=list)     # ResultState výsledků, které se ve sportu měří
    extra: list = field(default_factory=list)       # další výsledky, kde má sport vlastní hodnotu
    bands: set = field(default_factory=set)         # výsledky s cílovým pásmem z kroku 2
    insights: dict = field(default_factory=dict)    # {pk schopnosti: [poznatky]} i obecné
    people: list = field(default_factory=list)
    mine: bool = False
    todo: dict = field(default_factory=dict)        # {krok: co v něm zbývá, nebo ""}

    @property
    def ready(self) -> bool:
        return not any(self.todo.values())

    @property
    def started(self) -> bool:
        return bool(self.tests or self.demands or self.extra
                    or any(r.own or r.waiting for r in self.results))

    @property
    def step(self) -> str:
        """Krok na řadě; když je všechno hotové, první."""
        return next((key for key, text in self.todo.items() if text), next(iter(self.todo)))

    @property
    def next_result(self):
        """První výsledek, u kterého čeká návrh nebo něco chybí."""
        return next((r for r in self.results + self.extra if r.waiting), None) or next(
            (r for r in self.results if missing(r)), None)

    @property
    def status(self) -> str:
        """Do seznamu: hotovo · hotové 3 ze 4 kroků · zatím nic."""
        if self.ready:
            return "hotovo"
        if not self.started:
            return "zatím nic"
        done = sum(1 for text in self.todo.values() if not text)
        return f"hotové {done} {ze(len(self.todo))} kroků"


def missing(result) -> list:
    """Otázky, na které zpráva klientovi sportu neodpoví (co se u sportu hlídá, ``ASKED``)."""
    return [q for q in result.missing if q.key in ASKED]


def _waiting(n: int) -> str:
    from apps.reports.narrative import plural

    return f"{n} {plural(n, 'návrh čeká', 'návrhy čekají', 'návrhů čeká')} na schválení."


def sports(user, some=None) -> list[SportState]:
    """Stav sportů v rozsahu účtu (nebo jen ``some``); dotazů je stejně pro jeden i pro dvacet."""
    from apps.evidence.models import Article, Insight
    from apps.subjects.models import Sport

    from .steps import tests_in_use

    org = user.organization
    items = list(Sport.objects.for_user(user).order_by("kind", "name") if some is None else some)
    used = {(key, s.pk): modules.used(key, s, org) for s in items for key in ("sporty", "naroky")}
    states = {s.pk: SportState(s) for s in items}

    measured: dict = {}                                # {sport: {pk: ukazatel}} v pořadí
    own: dict = {s.pk: {} for s in items}
    for battery in TestBattery.objects.filter(sport__in=items).prefetch_related(
            "items__protocol__protocol_metrics__metric"):
        if used["sporty", battery.sport_id]:
            tests = states[battery.sport_id].tests
            tests += [i.protocol for i in battery.items.all() if i.protocol not in tests]
    for demand in (SportDemand.objects.filter(sport__in=items)
                   .exclude(status=SportDemand.Status.RETIRED).select_related("ability")
                   .prefetch_related("indicators__metric")
                   .order_by("-importance", "ability__order", "ability__name")):
        if used["naroky", demand.sport_id]:
            states[demand.sport_id].demands.append(demand)
    everywhere = None
    for state in states.values():
        found = answers.key_results(state.tests) + [
            i.metric for d in state.demands for i in d.indicators.all()]
        if not found:              # bez balíčku se ve sportu měří podle produktů
            everywhere = everywhere or answers.key_results(tests_in_use(user).values())
            found = everywhere
        measured[state.sport.pk] = {m.pk: m for m in found}
    live = (ReviewStatus.ACTIVE, ReviewStatus.PROPOSED)
    for model in (Norm, ChangeThreshold):
        for row in model.objects.filter(sport__in=items, status__in=live,
                                        metric__is_active=True).select_related("metric"):
            if row.metric_id not in measured[row.sport_id]:
                own[row.sport_id][row.metric_id] = row.metric

    known = answers.Answers({pk: m for group in [*measured.values(), *own.values()]
                             for pk, m in group.items()}.values(), org)
    for insight in (Insight.objects.filter(Q(sport__in=items) | Q(sport__isnull=True))
                    .exclude(status=Insight.Status.REJECTED)
                    .exclude(article__status=Article.Status.REJECTED)
                    .select_related("article", "ability", "metric")
                    .order_by("status", "-sport_id", "-created_at")):
        for state in states.values() if insight.sport_id is None else [states[insight.sport_id]]:
            state.insights.setdefault(insight.ability_id, []).append(insight)

    responsibility, admin = access.Responsibility(org), access.manage(user)
    for state in states.values():
        sport = state.sport
        state.results = [known.state(m, sport) for m in measured[sport.pk].values()]
        state.bands = {i.metric_id for d in state.demands if d.status == SportDemand.Status.ACTIVE
                       for i in d.indicators.all() if i.has_target}
        for result in state.results:
            if result.metric.pk in state.bands:     # hodně, nebo málo řekne i cílové pásmo
                result.answers[answers.COMPARE] = True
        state.extra = [known.state(m, sport) for m in own[sport.pk].values()]
        state.people = responsibility.for_sport(sport.pk)
        # správci patří sport, za který nikdo neodpovídá
        state.mine = (not state.people if admin else responsibility.sport_is_mine(user, sport.pk))
        state.todo = {key: text for key, part, text in (
            (TESTS, "sporty", "" if state.tests else "Vyberte testy, které se ve sportu měří."),
            (DEMANDS, "naroky", _demands_todo(state)), (VALUES, "", _values_todo(state)),
            (TRAINING, "naroky", _training_todo(state))) if not part or used[part, sport.pk]}
    return list(states.values())


def sport(user, one) -> SportState:
    return sports(user, [one])[0]


def _demands_todo(state) -> str:
    waiting = sum(1 for d in state.demands if d.status == SportDemand.Status.PROPOSED)
    if waiting:
        return _waiting(waiting)
    return "" if state.demands else "Určete, na čem ve sportu záleží."


def _values_todo(state) -> str:
    if not state.results:
        return "Nejdřív vyberte testy."
    result = state.next_result
    if result is None:
        return ""
    if result.waiting:
        return f"{result.metric.name}: čeká návrh ke schválení."
    return f"{result.metric.name}: {missing(result)[0].title}"


def training_missing(state) -> list:
    """Platné schopnosti, ke kterým zatím žádný schválený poznatek neřekne, co pomáhá."""
    from apps.evidence.models import Article, Insight

    return [d.ability for d in state.demands if d.status == SportDemand.Status.ACTIVE
            and not any(i.kind == Insight.Kind.TRAINING and i.status == Insight.Status.APPROVED
                        and i.article.status == Article.Status.APPROVED
                        for i in state.insights.get(d.ability_id, ()))]


def _training_todo(state) -> str:
    from apps.evidence.models import Insight

    waiting = sum(1 for found in state.insights.values() for i in found
                  if i.status == Insight.Status.PROPOSED and i.sport_id == state.sport.pk)
    if waiting:
        return _waiting(waiting)
    if not any(d.status == SportDemand.Status.ACTIVE for d in state.demands):
        return "Nejdřív určete, na čem ve sportu záleží."
    missing = [a.name for a in training_missing(state)]
    return (f"Zatím chybí u: {', '.join(missing[:3])}{' a dalších' if len(missing) > 3 else ''}."
            if missing else "")
