"""
Neobvyklá čísla: hodnota mimo obvyklé rozmezí ukazatele se nepočítá, dokud ji někdo nepotvrdí.

Bez tohoto pravidla by jedno chybné číslo z přístroje (výskok 330 cm) udělalo ve zprávě „nové
osobní maximum“. Rozhoduje člověk jedním kliknutím:

- **Je to správně** – hodnota je ověřená a počítá se,
- **Nepočítat** – zůstane v datech, ale do výsledků, srovnání ani zpráv nejde.

Číslo se nikdy nemaže. Platí to stejně pro import, ruční zadání i hodnoty, které už v aplikaci
jsou. Co se počítá, určuje jediné místo: ``Measurement.objects.counted()``.
"""

from dataclasses import dataclass, field

from django.db.models import Q

from apps.core.sqlite import chunks

from .models import Measurement, TestSession

Quality = Measurement.Quality
BULK_FROM = 4          # od kolika řádků téhož ukazatele jde rozhodnout najednou
EDITED = "opraveno ručně"    # poznámka u čísla z přístroje, které někdo přepsal (import ho nechá)


def quality_of(metric, value: float, *, keep: str = "") -> str:
    """
    Kvalita zapisované hodnoty. ``keep`` = dosavadní kvalita téhož čísla: rozhodnutí člověka
    (ověřená, nepočítá se) platí dál, dokud se číslo nezmění.
    """
    if keep in (Quality.CONFIRMED, Quality.EXCLUDED):
        return keep
    return Quality.OK if metric.is_plausible(value) else Quality.OUT_OF_RANGE


def span_text(metric) -> str:
    """„5 až 80 cm“ – obvyklé rozmezí ukazatele."""
    unit = f" {metric.unit}" if metric.unit and metric.unit != "-" else ""
    low, high = metric.plausible_min, metric.plausible_max
    if low is not None and high is not None:
        return f"{number(low)} až {number(high)}{unit}"
    if low is not None:
        return f"od {number(low)}{unit}"
    return f"do {number(high)}{unit}" if high is not None else ""


def number(value: float, decimals: int | None = None) -> str:
    """Číslo česky: 34,3; bez zbytečných nul, tisíce s mezerou."""
    text = f"{value:,.{decimals}f}" if decimals is not None else f"{value:,.6g}"
    if decimals is None and "e" in text:
        text = f"{value:,.0f}"
    return text.replace(",", "\u00a0").replace(".", ",")


@dataclass
class Row:
    """Jeden ukazatel jednoho testu (strana, režim…), jehož čísla nesedí."""

    metric: object
    label: str                      # levá, koncentricky 60°/s…
    subject: object
    session: object
    run: object
    values: list[str] = field(default_factory=list)
    ids: list[int] = field(default_factory=list)
    name: str = ""

    @property
    def key(self) -> str:
        return "-".join(str(pk) for pk in self.ids)


@dataclass
class Group:
    """Všechna nesedící čísla jednoho ukazatele; od BULK_FROM řádků jde rozhodnout najednou."""

    metric: object
    rows: list[Row] = field(default_factory=list)
    edit_url: str = ""              # kde se mění obvyklé rozmezí (jen kdo test nastavuje)

    @property
    def span(self) -> str:
        return span_text(self.metric)

    @property
    def bulk(self) -> bool:
        return len(self.rows) >= BULK_FROM

    @property
    def key(self) -> str:
        return "-".join(row.key for row in self.rows)


def refresh() -> int:
    """
    Srovná čísla v aplikaci s dnešním obvyklým rozmezím ukazatelů: co do něj patří, počítá se bez
    ptaní; co do něj nepatří (rozmezí někdo doplnil nebo zúžil až po měření), čeká na potvrzení.
    Co rozhodl nebo opravil člověk, platí dál. Dopočítaných ukazatelů (DSI…) se to netýká, není
    na nich co opravit. Vrací, kolika hodnot se to týkalo.
    """
    from apps.analytics.derived import DERIVED_METRICS
    from apps.catalog.models import MetricDef

    changed, sessions = 0, set()
    waiting = Measurement.objects.filter(quality=Quality.OUT_OF_RANGE).values("metric_id")
    for metric in MetricDef.objects.filter(Q(pk__in=waiting) | Q(plausible_min__isnull=False)
                                           | Q(plausible_max__isnull=False)).exclude(
            code__in=DERIVED_METRICS):
        inside = Q()
        if metric.plausible_min is not None:
            inside &= Q(value__gte=metric.plausible_min)
        if metric.plausible_max is not None:
            inside &= Q(value__lte=metric.plausible_max)
        values = Measurement.objects.filter(metric=metric)
        moves = [(values.filter(inside, quality=Quality.OUT_OF_RANGE), Quality.OK)]
        if inside:
            moves.append((values.filter(~inside, quality=Quality.OK), Quality.OUT_OF_RANGE))
        for found, quality in moves:
            days = set(found.values_list("trial__protocol_run__session_id", flat=True))
            if days:
                changed += found.update(quality=quality)
                sessions |= days
    _recount(sessions)
    return changed


def pending(user, *, session=None, run=None) -> list[Group]:
    """Čísla, která čekají na rozhodnutí, po ukazatelích – jen klienti, které účet vidí."""
    from apps.reports.results import qualifier_label

    waiting = Measurement.objects.unusual()
    if run is not None:
        waiting = waiting.filter(trial__protocol_run=run)
    elif session is not None:
        waiting = waiting.filter(trial__protocol_run__session=session)
    else:
        waiting = waiting.filter(
            trial__protocol_run__session__in=TestSession.objects.for_user(user))
    rows: dict[tuple, Row] = {}
    for m in (waiting.select_related("metric", "trial__protocol_run__protocol",
                                     "trial__protocol_run__session__subject__sport")
              .order_by("metric__name", "-trial__protocol_run__session__date",
                        "trial__protocol_run_id", "side", "mode", "speed", "segment",
                        "trial__number")):
        test = m.trial.protocol_run
        key = (test.pk, m.metric_id, m.side, m.mode, m.speed, m.segment)
        if key not in rows:
            rows[key] = Row(metric=m.metric, run=test, session=test.session,
                            subject=test.session.subject,
                            label=qualifier_label({"side": m.side, "mode": m.mode,
                                                   "speed": m.speed, "segment": m.segment}))
        unit = f" {m.metric.unit}" if m.metric.unit and m.metric.unit != "-" else ""
        rows[key].values.append(number(m.value, m.metric.decimals) + unit)
        rows[key].ids.append(m.pk)
    _add_names(rows.values(), user)
    groups: dict[int, Group] = {}
    for row in rows.values():
        groups.setdefault(row.metric.pk, Group(metric=row.metric)).rows.append(row)
    return list(groups.values())


def _add_names(rows, user) -> None:
    from apps.subjects.search import names_for

    names = names_for({row.subject for row in rows}, user)
    for row in rows:
        row.name = names.get(row.subject.pk) or row.subject.code


def count(user, *, session=None) -> int:
    """Kolik čísel čeká na rozhodnutí (jen klienti, které účet vidí)."""
    waiting = Measurement.objects.unusual()
    if session is not None:
        return waiting.filter(trial__protocol_run__session=session).count()
    return waiting.filter(
        trial__protocol_run__session__in=TestSession.objects.for_user(user)).count()


def decide(ids, *, correct: bool, user) -> tuple[int, list]:
    """
    Rozhodnutí o číslech: ``correct`` = je to správně, počítat; jinak nepočítat. Jen hodnoty
    klientů, které účet vidí. Vrací počet hodnot a testovací dny, kterých se to týká; odvozené
    ukazatele a rozepsané zprávy se přepočítají.
    """
    count, sessions = 0, set()
    for some in chunks(ids):
        found = dict(Measurement.objects.filter(
            pk__in=some, quality__in=Measurement.NOT_COUNTED,
            trial__protocol_run__session__in=TestSession.objects.for_user(user))
            .values_list("pk", "trial__protocol_run__session_id"))
        count += Measurement.objects.filter(pk__in=found).update(
            quality=Quality.CONFIRMED if correct else Quality.EXCLUDED)
        sessions |= set(found.values())
    return count, _recount(sessions, user=user)


def _recount(session_ids, *, user=None) -> list:
    """Přepočítá odvozené ukazatele a rozepsané zprávy dnů, kde se změnilo, co se počítá."""
    from apps.analytics.derived import recompute
    from apps.reports import auto, services

    sessions = [session for some in chunks(session_ids)
                for session in TestSession.objects.filter(pk__in=some)
                .select_related("subject", "organization").order_by("-date", "pk")]
    for session in sessions:
        recompute(session)
        services.data_changed(session)
        if user is not None:
            auto.ensure_draft(session, user=user)
    return sessions
