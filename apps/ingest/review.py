"""
Otázky k souboru: Kdo to je? Kdy se měřilo? Sedí hodnoty?

Ptá se jen na to, co aplikace neví. Když je jasné všechno (klienty jistě poznala, dny i čísla
sedí), není se na co ptát a soubor se uloží hned (``process``). Stejné pravidlo platí pro ruční
nahrání i pro sledovanou složku; uložení jde vrátit zpět (undo.py).
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.utils import timezone

from apps.core.cestina import datum, maly_zacatek
from apps.core.sqlite import chunks
from apps.measurements import unusual
from apps.measurements.models import Measurement, ProtocolRun
from apps.subjects.models import Sport, Subject

from . import matching, services
from .matching import NEW, SKIP, Person
from .models import ImportBatch, StagedMeasurement

OLDEST = date(2005, 1, 1)      # dřív už laboratoř neměřila – přístroj má špatné hodiny
NEAR_DAYS = 3                  # o kolik dní se může lišit naplánované testování
FILE, OTHER = "soubor", "jiny"
BULK_FROM = unusual.BULK_FROM


@dataclass
class DayQuestion:
    """Den, který nesedí: chybí, ještě nebyl, je podezřele starý, nebo není ten naplánovaný."""

    day: date | None
    reason: str
    options: list[tuple[str, str]] = field(default_factory=list)     # (hodnota, popisek)
    choice: str = ""
    other: str = ""                     # „jiný den“ zapsaný ručně
    keys: set = field(default_factory=set)           # koho v souboru se to týká
    error: str = ""

    @property
    def name(self) -> str:
        return f"den_{self.day.isoformat() if self.day else 'bez'}"


@dataclass
class ValueRow:
    """Číslo mimo obvyklé rozmezí u jedné osoby (všechny pokusy téhož ukazatele)."""

    key: str
    person: Person
    label: str
    values: list[str] = field(default_factory=list)
    keep: bool = False

    @property
    def name(self) -> str:
        return f"cislo_{self.key}"


@dataclass
class ValueGroup:
    metric: object
    rows: list[ValueRow] = field(default_factory=list)
    keep: bool = False                  # hromadná odpověď (od BULK_FROM řádků)

    @property
    def span(self) -> str:
        return unusual.span_text(self.metric)

    @property
    def bulk(self) -> bool:
        return len(self.rows) >= BULK_FROM

    @property
    def name(self) -> str:
        return f"cisla_{self.metric.pk}"


@dataclass
class Review:
    """Všechno, co ukazuje kontrola souboru; ``clear`` = není se na co ptát."""

    batch: ImportBatch
    people: list[Person]
    days: list[DayQuestion]
    values: list[ValueGroup]
    file_days: list[date]
    new_allowed: bool = True            # smí účet importem zakládat klienty?
    sports: list = field(default_factory=list)
    sport: str = ""
    errors: dict = field(default_factory=dict)       # {klíč osoby nebo pole: věta}
    problem: str = ""                                # celý soubor uložit nejde (rozsah účtu)

    @property
    def asked(self) -> list[Person]:
        return [p for p in self.people if not p.sure or p.outside]

    @property
    def known(self) -> list[Person]:
        return [p for p in self.people if p.sure and not p.outside]

    @property
    def clear(self) -> bool:
        return bool(self.people) and not (
            self.asked or self.days or self.values or self.problem
            or (self.batch.summary or {}).get("vraceno"))

    @property
    def headline(self) -> str:
        """Proč soubor čeká – jednou větou do seznamu."""
        from apps.reports.narrative import plural

        parts = []
        if n := len(self.asked):
            parts.append(f"{n} {plural(n, 'klienta', 'klienty', 'klientů')} neznám")
        if self.days:
            parts.append("den měření nesedí" if any(q.day for q in self.days)
                         else "chybí den měření")
        if n := sum(len(g.rows) for g in self.values):
            parts.append(f"{n} {plural(n, 'číslo', 'čísla', 'čísel')} nesedí")
        if not parts and (self.batch.summary or {}).get("vraceno"):
            parts.append("vráceno zpět")
        return ", ".join(parts) or "zkontrolovat a uložit"


# --- sestavení otázek ---------------------------------------------------------------------

def build(batch, user, *, today: date | None = None) -> Review:
    from apps.core import access

    today = today or timezone.localdate()
    target = (batch.summary or {}).get("cil") or {}
    people = matching.people(batch, user)
    limited = access.scope(user) is not None
    for person in people:
        if limited and person.choice == NEW:
            person.choice = ""                    # účet s rozsahem importem klienty nezakládá
        if person.outside:
            person.choice = SKIP
    stored = _stored_runs(batch)
    review = Review(
        batch=batch, people=people,
        days=_day_questions(batch, people, target, stored, today),
        values=_value_questions(batch, people, stored),
        file_days=sorted(set(batch.staged.exclude(session_date=None)
                             .values_list("session_date", flat=True))),
        new_allowed=not limited, sports=list(Sport.objects.for_user(user)))
    review.sport = str(_common_sport(people, target) or "")
    if not people:
        review.problem = "V souboru nejsou žádné hodnoty, které by šlo uložit."
    return review


def _stored_runs(batch) -> dict[str, int]:
    """Testy ze souboru, které už v aplikaci jsou: {označení ve zdroji: číslo testu}."""
    refs = {}
    for some in chunks((batch.summary or {}).get("runs") or {}):
        refs.update(ProtocolRun.objects.filter(
            session__organization=batch.organization,
            external_ref__in=some).values_list("external_ref", "pk"))
    return refs


def _common_sport(people, target):
    """Sport pro nové klienty: ten, který má většina poznaných ze stejného souboru."""
    sports = Counter(p.subject.sport_id for p in people if p.subject and p.subject.sport_id)
    if not sports and target.get("subjects"):
        sports = Counter(Subject.objects.filter(pk__in=target["subjects"][:200])
                         .exclude(sport=None).values_list("sport_id", flat=True))
    return sports.most_common(1)[0][0] if sports else None


def _iso(text) -> date | None:
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        return None


def _day_questions(batch, people, target, stored, today) -> list[DayQuestion]:
    """Jen testy, které v aplikaci ještě nejsou – u ostatních je den dávno rozhodnutý."""
    planned = _iso(target.get("den"))
    found: dict = defaultdict(lambda: {"keys": set(), "protocols": set()})
    for run_key, key, day, protocol in batch.staged.exclude(protocol=None).order_by().values_list(
            "run_key", "subject_key", "session_date", "protocol").distinct():
        if run_key and run_key in stored:
            continue
        found[day]["keys"].add(key)
        found[day]["protocols"].add(protocol)
    out = []
    if None in found:
        out.append(DayQuestion(
            day=None, reason="V souboru chybí den měření.", keys=found[None]["keys"],
            options=[(d.isoformat(), datum(d) + note) for d, note in _days_without(planned, today)],
            choice=(planned or today).isoformat()))
    dated = {day for day in found if day}
    for day in sorted(dated):
        if day > today:
            question = DayQuestion(day=day, keys=found[day]["keys"],
                                   reason=f"V souboru je {datum(day)}, to ještě nebylo.")
        elif day < OLDEST:
            question = DayQuestion(day=day, keys=found[day]["keys"], reason=(
                f"V souboru je {datum(day)}. Nejspíš má přístroj špatně nastavené hodiny."))
            question.options.append((FILE, "Je to správně"))
        else:
            continue
        swapped = _swapped(day)
        if planned and planned != day:
            question.options.insert(0, (planned.isoformat(), f"{datum(planned)}, odkud nahráváte"))
            question.choice = planned.isoformat()
        elif swapped and OLDEST <= swapped <= today and day > today:
            question.options.insert(0, (swapped.isoformat(),
                                        f"{datum(swapped)} (prohozený den a měsíc)"))
        out.append(question)
    if out:
        return out
    if planned and dated and planned not in dated:
        out.append(_other_day(planned, sorted(dated), "Nahráváte k testování"))
    elif not planned and len(dated) == 1:
        (day,) = dated
        if other := _planned_nearby(people, day, found[day]["protocols"]):
            out.append(_other_day(other, [day], "Testování je naplánované na"))
    return out


def _days_without(planned, today) -> list[tuple[date, str]]:
    days = [(planned, ", odkud nahráváte")] if planned else []
    if planned != today:
        days.append((today, " (dnes)"))
    return days


def _swapped(day: date) -> date | None:
    try:
        return date(day.year, day.day, day.month)
    except ValueError:
        return None


def _other_day(planned: date, days: list[date], intro: str) -> DayQuestion:
    """Naplánovaný a skutečný den se liší. U víc dnů v souboru není co přepsat, jen upozornit."""
    if len(days) > 1:
        return DayQuestion(
            day=days[0], choice=FILE,
            reason=f"{intro} {datum(planned)}, ale z toho dne v souboru nic není.",
            options=[(FILE, "Uložit podle dnů v souboru")])
    return DayQuestion(
        day=days[0], reason=f"{intro} {datum(planned)}, v souboru je {datum(days[0])}.",
        options=[(planned.isoformat(), datum(planned)), (FILE, f"{datum(days[0])} podle souboru")])


def _planned_nearby(people, day: date, protocols: set) -> date | None:
    """
    Všichni poznaní klienti mají stejný test založený na jiný blízký den a ``day`` nikdo: nejspíš
    jde o totéž testování a liší se jen datum v přístroji.
    """
    subjects = {p.subject.pk for p in people if p.sure and p.subject}
    if not subjects:
        return None
    runs = (ProtocolRun.objects.filter(
        session__subject__in=subjects, protocol__in=protocols, external_ref="",
        trials__measurements__isnull=True,
        session__date__range=(day - timedelta(days=NEAR_DAYS), day + timedelta(days=NEAR_DAYS)))
        .values_list("session__subject", "session__date").distinct())
    days = defaultdict(set)
    for subject, planned in runs:
        days[planned].add(subject)
    if day in days or len(days) != 1:
        return None
    (other, waiting), = days.items()
    return other if waiting == subjects else None


def _value_questions(batch, people, stored) -> list[ValueGroup]:
    """Čísla mimo obvyklé rozmezí, o kterých ještě nikdo nerozhodl, po ukazatelích."""
    from apps.reports.results import qualifier_label

    by_key = {p.key: p for p in people}
    rows = list(batch.staged.filter(flag=StagedMeasurement.Flag.OUT_OF_RANGE, protocol__isnull=False)
                .select_related("metric").order_by("metric__name", "row_number", "trial_number"))
    decided = _decided(rows, stored)
    groups: dict[int, ValueGroup] = {}
    found: dict[str, ValueRow] = {}
    for row in rows:
        if row.pk in decided or row.subject_key not in by_key:
            continue
        key = services.value_key(row)
        if key not in found:
            found[key] = ValueRow(
                key=key, person=by_key[row.subject_key],
                label=qualifier_label({"side": row.side, "mode": row.mode, "speed": row.speed,
                                       "segment": row.segment}))
            groups.setdefault(row.metric_id, ValueGroup(metric=row.metric)).rows.append(found[key])
        unit = f" {row.metric.unit}" if row.metric.unit and row.metric.unit != "-" else ""
        found[key].values.append(unusual.number(row.value, row.metric.decimals) + unit)
    return list(groups.values())


def _decided(rows, stored) -> set[int]:
    """Řádky, jejichž číslo už v aplikaci je a někdo o něm rozhodl – znovu se neptá."""
    runs = {stored[r.run_key] for r in rows if r.run_key in stored}
    values = {}
    for some in chunks(runs):
        for m in (Measurement.objects.filter(trial__protocol_run__in=some)
                  .exclude(quality__in=Measurement.WAITING).select_related("trial")):
            values[(m.trial.protocol_run_id, m.trial.number, m.metric_id, m.side, m.mode, m.speed,
                    m.segment)] = m
    out = set()
    for r in rows:
        m = values.get((stored.get(r.run_key), r.trial_number, r.metric_id, r.side, r.mode,
                        r.speed, r.segment))
        if m is not None and (m.value == r.value or m.note == unusual.EDITED):
            out.add(r.pk)
    return out


# --- odpovědi ---------------------------------------------------------------------------------

def answer(review: Review, post, user) -> bool:
    """
    Doplní do kontroly odpovědi z formuláře. Vrací True, když je odpovězeno všechno; jinak jsou
    v ``errors`` věty, co chybí, a nic se neuloží.
    """
    only = post.get("jen_cil") and ((review.batch.summary or {}).get("cil") or {}).get("subject")
    for person in review.people:
        choice = post.get(f"kdo_{person.key}", person.choice)
        if choice == OTHER:
            choice = post.get(f"klient_{person.key}", "")
        person.choice = choice
    if only:
        _keep_only(review, only)
    allowed = {s.pk: s for s in Subject.objects.for_user(user).filter(
        organization=review.batch.organization,
        pk__in=[p.choice for p in review.people if p.choice.isdigit()])}
    owners: dict[int, Person] = {}
    for person in review.people:
        if person.choice.isdigit():
            subject = allowed.get(int(person.choice))
            if subject is None:
                review.errors[person.key] = "Vyberte klienta ze seznamu."
                continue
            if _different(person, owners.get(subject.pk)):
                review.errors[person.key] = (f"Stejného klienta má i {owners[subject.pk].hint}. "
                                             "Dva různí lidé nemůžou být jeden klient.")
                continue
            owners.setdefault(subject.pk, person)
            person.subject = subject
        elif person.choice == NEW and not review.new_allowed:
            review.errors[person.key] = ("Nového klienta založí jen účet s přístupem ke všem "
                                         "sportům. Vyberte klienta, nebo osobu vynechte.")
        elif person.choice not in (NEW, SKIP):
            review.errors[person.key] = "Vyberte, kdo to je."
    review.sport = post.get("sport", review.sport)
    _answer_days(review, post)
    _answer_values(review, post)
    if all(p.choice == SKIP for p in review.people):
        review.errors["vse"] = "Všechny osoby jsou vynechané, není co uložit. Soubor můžete zahodit."
    return not review.errors


def _keep_only(review, subject_id) -> None:
    """„Uložit jen tohoto klienta“: ostatní ze souboru se vynechají."""
    mine = [p for p in review.people if p.choice == str(subject_id)
            or (p.subject is not None and p.subject.pk == subject_id)]
    if not mine:
        return                            # koho myslí, musí nejdřív říct odpověď u otázky Kdo to je?
    for person in review.people:
        if person not in mine:
            person.choice = SKIP


def _different(person, other) -> bool:
    """Dvě osoby ze souboru u jednoho klienta: v pořádku, jen když se jmenují (skoro) stejně."""
    if other is None or not person.words or not other.words:
        return False
    return matching.similarity(person.words, other.words) < matching.SIMILAR


def _answer_days(review, post) -> None:
    today = timezone.localdate()
    skipped = {p.key for p in review.people if p.choice == SKIP}
    for question in review.days:
        if question.keys and question.keys <= skipped:
            question.choice = FILE            # týká se jen vynechaných – není na co odpovídat
            continue
        question.choice = post.get(question.name, question.choice)
        question.other = post.get(f"{question.name}_jiny", question.other)
        if question.choice == OTHER:
            day = _iso(question.other)
            if day is None:
                question.error = "Vyplňte den měření."
            elif day > today:
                question.error = "Tenhle den ještě nebyl."
        elif question.choice != FILE and _iso(question.choice) is None:
            question.error = "Vyberte den měření."
        if question.error:
            review.errors[question.name] = question.error


def _answer_values(review, post) -> None:
    for group in review.values:
        group.keep = post.get(group.name) == "ano"
        for row in group.rows:
            row.keep = group.keep if group.bulk else post.get(row.name) == "ano"


def save(review: Review, user) -> dict:
    """Uloží soubor podle odpovědí (nebo rovnou, když se nebylo na co ptát)."""
    batch = review.batch
    services.apply_assignments(batch, {p.key: p.choice for p in review.people}, user)
    if problem := services.scope_problem(batch, user):
        raise services.ImportError_(problem)
    days, default = {}, None
    for question in review.days:
        picked = question.other if question.choice == OTHER else question.choice
        if question.day is None:
            default = _iso(picked)
        elif question.choice != FILE and (day := _iso(picked)):
            days[question.day] = day
    sport = next((s for s in review.sports if str(s.pk) == review.sport), None)
    return services.commit_batch(
        batch, user=user, default_date=default, days=days, sport=sport,
        decisions={row.key: row.keep for group in review.values for row in group.rows})


# --- co se uloží ---------------------------------------------------------------------------------

TESTS_SHOWN = 3


def preview(review: Review) -> list[dict]:
    """
    Vedle otázek: co se komu uloží – test a jeho klíčový ukazatel tak, jak se objeví ve
    výsledcích (hodnota dne z pokusů, bez čísel, která nesedí).
    """
    batch = review.batch
    key_metrics = _key_metrics(batch)
    unstable = {(u.get("sportovec"), u.get("metrika"))
                for u in (batch.summary or {}).get("nestabilni_pokusy") or []}
    tests: dict[str, dict] = defaultdict(dict)
    for row in (batch.staged.filter(protocol__isnull=False, metric__isnull=False)
                .select_related("metric", "protocol").order_by("row_number", "trial_number")):
        test = tests[row.subject_key].setdefault(
            (row.run_key, row.protocol_id),
            {"name": row.protocol.name, "metric": None, "values": [], "wrong": False})
        if row.metric_id != key_metrics.get(row.protocol_id) or row.side not in ("", "B"):
            continue
        test["metric"] = row.metric
        if row.flag == StagedMeasurement.Flag.OUT_OF_RANGE:
            test["wrong"] = True
        else:
            test["values"].append(row.value)
    out = []
    for person in review.people:
        lines = [_line(test, (person.hint, test["metric"].name) in unstable
                       if test["metric"] else False) for test in tests[person.key].values()]
        out.append({"person": person, "lines": lines[:TESTS_SHOWN],
                    "more": max(0, len(lines) - TESTS_SHOWN)})
    return out


def _key_metrics(batch) -> dict[int, int]:
    """Test → jeho klíčový ukazatel, který v souboru je."""
    from apps.catalog.models import ProtocolMetric

    present = set(batch.staged.exclude(metric=None).order_by()
                  .values_list("protocol", "metric").distinct())
    out = {}
    for protocol, metric in (ProtocolMetric.objects.filter(
            protocol__in={p for p, _ in present}).order_by("-is_primary", "order", "pk")
            .values_list("protocol", "metric")):
        if (protocol, metric) in present:
            out.setdefault(protocol, metric)
    return out


def _line(test: dict, unstable: bool) -> str:
    metric = test["metric"]
    if metric is None:
        return test["name"]
    unit = f" {metric.unit}" if metric.unit and metric.unit != "-" else ""
    if not test["values"]:
        return (f"{test['name']}: {maly_zacatek(metric.name)} nesedí" if test["wrong"]
                else test["name"])
    value = unusual.number(metric.day_value(test["values"]), metric.decimals)
    return (f"{test['name']}: {value}{unit}"
            + (", jedno číslo nesedí" if test["wrong"] else "")
            + (", pokusy se hodně liší" if unstable else ""))


def process(batch, user) -> tuple[Review | None, dict | None]:
    """
    Přečtený soubor: když je jasný, rovnou ho uloží. Vrací (kontrola, výsledek uložení) – výsledek
    je None, když soubor čeká na odpověď.
    """
    if batch.status != ImportBatch.Status.PARSED:
        return None, None
    review = build(batch, user)
    if review.clear:
        return review, save(review, user)
    remember(review)
    return review, None


def remember(review: Review) -> None:
    """Do seznamu Čeká na vás: proč soubor čeká (počítat to pro každý řádek znovu je drahé)."""
    batch = review.batch
    if (batch.summary or {}).get("ceka") != review.headline:
        batch.summary = {**(batch.summary or {}), "ceka": review.headline}
        batch.save(update_fields=["summary"])
