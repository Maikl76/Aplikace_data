"""
Čtyři otázky u výsledku a připravenost produktu (docs/metodika.md).

Metodika testování má jediný cíl: aby zpráva o naměřeném čísle klientovi něco řekla. U každého
hlavního výsledku testu (klíčový ukazatel) proto metodik odpovídá na čtyři otázky a každá
odpověď je ve zprávě jedna věta:

1. **Co to číslo znamená?** – popis pro klienta;
2. **Je to hodně, nebo málo?** – srovnání, i víc najednou: hodnoty z článků, vlastní hodnoty
   laboratoře, naši klienti;
3. **Je změna skutečná?** – chyba měření (MDC); s vypnutým MDC se neptá;
4. **Kdy má zpráva upozornit a co doporučit?** – pravidlo, nebo vědomě „bez upozornění“.

Tady se jen počítá, co je zodpovězené, a co je u produktu na řadě – jedna pravda pro seznam
produktů, stránku produktu, Kdo za co odpovídá, Přehled správce i Asistentku. Čte se jen
nastavení, nic o klientech, takže to funguje i na vnějším vchodu.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.db.models import Q
from django.urls import reverse

from apps.core.cestina import ze

from .models import ChangeThreshold, MetricDef, Norm, TestKind

MEANING, COMPARE, CHANGE, ALERT = "popis", "srovnani", "zmena", "upozorneni"


@dataclass(frozen=True)
class Question:
    key: str
    title: str                    # otázka na stránce výsledku
    missing: str                  # co zpráva bez odpovědi neřekne („Zatím neřekne, …“)
    short: str                    # krátce do přehledů


QUESTIONS = (
    Question(MEANING, "Co to číslo znamená?", "co výsledek znamená", "co číslo znamená"),
    Question(COMPARE, "Je to hodně, nebo málo?", "jestli je to hodně, nebo málo",
             "hodně, nebo málo"),
    Question(CHANGE, "Je změna skutečná?", "jestli je změna skutečná", "skutečná změna"),
    Question(ALERT, "Kdy má zpráva upozornit a co doporučit?",
             "na co upozornit a co doporučit", "upozornění a doporučení"),
)
BY_KEY = {q.key: q for q in QUESTIONS}


def questions(organization=None, metric=None) -> list[Question]:
    """
    Otázky, které pracoviště používá (u výsledku ``metric``) – kde se nepoužívá MDC (Co aplikace
    ukazuje), se na změnu neptá.
    """
    from apps.core import modules

    mdc = modules.enabled("mdc", organization) and (metric is None or modules.mdc_asked(metric))
    return [q for q in QUESTIONS if q.key != CHANGE or mdc]


@dataclass
class ResultState:
    """Hlavní výsledek a které otázky má zodpovězené."""

    metric: MetricDef
    answers: dict                 # klíč otázky -> True/False, v pořadí otázek

    @property
    def total(self) -> int:
        return len(self.answers)

    @property
    def done(self) -> int:
        return sum(self.answers.values())

    @property
    def ready(self) -> bool:
        return self.done == self.total

    @property
    def next(self) -> str:
        """První nezodpovězená otázka (klíč), nebo ""."""
        return next((key for key, ok in self.answers.items() if not ok), "")

    @property
    def missing(self) -> list[Question]:
        return [BY_KEY[key] for key, ok in self.answers.items() if not ok]


class Answers:
    """Odpovědi pro víc výsledků najednou – načtené pár dotazy, dál se počítá v paměti."""

    def __init__(self, metrics, organization):
        from apps.rules.models import Rule
        from apps.rules.souvislosti import parts

        self.organization = organization
        self.own_data_on = bool(getattr(organization, "reference_enabled", False))
        ids = [m.pk for m in metrics]
        codes = {m.code for m in metrics}
        self._norms = {n.metric_id for n in Norm.objects.filter(
            metric_id__in=ids, status=Norm.Status.ACTIVE) if n.is_usable}
        self._mdc = set(ChangeThreshold.objects.filter(
            metric_id__in=ids, kind=ChangeThreshold.Kind.MDC,
            status=ChangeThreshold.Status.ACTIVE).values_list("metric_id", flat=True))
        self._alerts = set()
        for condition in Rule.objects.filter(
                Q(organization__isnull=True) | Q(organization=organization),
                status=Rule.Status.ACTIVE).values_list("condition", flat=True):
            for part in parts(condition):
                self._alerts |= {part.get(kind) for kind in ("metric", "change", "z", "asymmetry")
                                 if part.get(kind) in codes}

    def _answered(self, metric, key: str) -> bool:
        if key == MEANING:
            return bool(metric.athlete_text.strip())
        if key == COMPARE:
            return metric.pk in self._norms or bool(metric.own_data and self.own_data_on)
        if key == CHANGE:
            return metric.mdc is not None or metric.pk in self._mdc
        return metric.no_alert or metric.code in self._alerts

    def state(self, metric) -> ResultState:
        return ResultState(metric, {q.key: self._answered(metric, q.key)
                                    for q in questions(self.organization, metric)})


# --- produkt -------------------------------------------------------------------------------------

@dataclass
class ProductState:
    """Produkt: testy, hlavní výsledky s odpověďmi a co je na řadě."""

    kind: TestKind
    tests: list = field(default_factory=list)
    results: list = field(default_factory=list)       # ResultState v pořadí testů
    without_key: list = field(default_factory=list)   # testy bez hlavního výsledku
    people: list = field(default_factory=list)
    mine: bool = False

    @property
    def described(self) -> bool:
        return bool(self.kind.description.strip() and self.kind.output.strip())

    @property
    def total(self) -> int:
        return sum(r.total for r in self.results)

    @property
    def done(self) -> int:
        return sum(r.done for r in self.results)

    @property
    def ready(self) -> bool:
        return (self.described and bool(self.tests) and not self.without_key
                and bool(self.results) and self.done == self.total)

    @property
    def started(self) -> bool:
        return self.described or self.done > 0

    @property
    def step(self) -> int:
        """Který krok produktu je na řadě: 1 pro klienta, 2 testy, 3 výsledky."""
        if not self.described:
            return 1
        return 2 if not self.tests else 3

    @property
    def next_result(self) -> ResultState | None:
        return next((r for r in self.results if not r.ready), None)

    @property
    def next_url(self) -> str:
        """Kam vede jediné hlavní tlačítko produktu."""
        page = reverse("product_detail", args=[self.kind.code])
        if self.step < 3:
            return f"{page}?krok={self.step}"
        if self.without_key or self.next_result is None:
            return f"{page}?krok=3"
        return result_url(self.next_result.metric, self.next_result.next, self.kind)

    @property
    def status(self) -> str:
        """Jedním slovem do seznamu: připraveno · zpráva umí 3 z 8 vět · bez testů."""
        from apps.reports.narrative import plural

        if self.ready:
            return "připraveno"
        if not self.tests:
            return "bez testů"
        if not self.results:
            return "bez hlavního výsledku"
        return (f"zpráva umí {self.done} {ze(self.total)} "
                f"{plural(self.total, 'věty', 'vět', 'vět')}")

    @property
    def tests_text(self) -> str:
        """„2 testy, 3 hlavní výsledky“."""
        from apps.reports.narrative import plural

        tests, results = len(self.tests), len(self.results)
        return (f"{tests} {plural(tests, 'test', 'testy', 'testů')}, "
                f"{results} {plural(results, 'hlavní výsledek', 'hlavní výsledky', 'hlavních výsledků')}")

    @property
    def todo(self) -> str:
        """Co je na řadě jednou větou (Kdo za co odpovídá, Asistentka)."""
        if not self.described:
            return "Doplňte, co klient absolvuje a co dostane."
        if not self.tests:
            return "Vyberte testy, které do produktu patří."
        if self.without_key:
            return f"Vyberte hlavní výsledek testu {self.without_key[0].name}."
        result = self.next_result
        if result is None:
            return ""
        return f"{result.metric.name}: {BY_KEY[result.next].title}"


def result_url(metric, question: str = "", kind=None) -> str:
    """Stránka výsledku na dané otázce; ``kind`` = produkt, ze kterého se přišlo."""
    params = [f"otazka={question}"] if question else []
    if kind is not None:
        params.append(f"produkt={kind.code}")
    return reverse("result_setup", args=[metric.pk]) + ("?" + "&".join(params) if params else "")


def key_results(tests) -> list[MetricDef]:
    """Hlavní výsledky testů (klíčové ukazatele) v pořadí testů, každý jednou."""
    out = {}
    for test in tests:
        for pm in sorted(test.protocol_metrics.all(), key=lambda pm: pm.order):
            if pm.is_primary and pm.metric.is_active:
                out.setdefault(pm.metric_id, pm.metric)
    return list(out.values())


def products(user, *, kinds=None) -> list[ProductState]:
    """Stav produktů pracoviště (nebo jen vybraných ``kinds``) v pořadí, jak se ukazují."""
    from apps.core import access

    from .steps import tests_in_use

    kinds = list(kinds if kinds is not None else TestKind.objects.select_related("parent"))
    usable = tests_in_use(user)
    inside: dict = {}
    for kind_id, protocol_id in TestKind.protocols.through.objects.filter(
            testkind__in=kinds).values_list("testkind_id", "protocol_id"):
        inside.setdefault(kind_id, set()).add(protocol_id)
    responsibility = access.Responsibility(user.organization)
    admin = access.manage(user)
    states = []
    for kind in kinds:
        tests = [p for pk, p in usable.items() if pk in inside.get(kind.pk, ())]
        people = responsibility.for_family(kind.code)
        states.append(ProductState(
            kind, tests=tests, people=people,
            without_key=[t for t in tests
                         if not any(pm.is_primary for pm in t.protocol_metrics.all())],
            # správci patří produkt, za který nikdo neodpovídá
            mine=(not people if admin else responsibility.family_is_mine(user, kind.code))))
    metrics = {m.pk: m for s in states for m in key_results(s.tests)}
    answers = Answers(metrics.values(), user.organization)
    for state in states:
        state.results = [answers.state(m) for m in key_results(state.tests)]
    return states


def product(user, kind) -> ProductState:
    return products(user, kinds=[kind])[0]


def result(user, metric) -> ResultState:
    return Answers([metric], user.organization).state(metric)
