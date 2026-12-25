"""
K vydání – kdo je změřený a na zprávu ještě čeká (docs/zpravy.md).

Nic se nezakládá ručně: seznam se počítá z dat. Čeká

- **testovací den** s aspoň jednou platnou hodnotou, ke kterému ještě žádná zpráva nebyla
  vydaná (nebo má rozepsaný koncept) – i den starý týdny, na který by jinak nikdo nepřišel,
- rozepsaný **souhrn za období** a **týmová zpráva**,
- **genetika**, u které je výsledek zapsaný a zbývá vydat zprávu (jen s přístupem).

Den, ke kterému zpráva nepatří, jde odložit (``TestSession.draft_deleted`` – totéž, jako
když někdo smaže koncept: sám se už nevrátí). ``after`` drží pořadí pro „Vydat a další“.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from django.db.models import Exists, OuterRef, Q
from django.urls import reverse
from django.utils import timezone

from apps.core import access

from .models import Audience, Report

RECENT_DAYS = 60                # starší měření bez zprávy jsou sbalená pod seznamem
MAX_ROWS = 300
MAX_TESTS = 4                   # testů vypsaných u jednoho dne
DAY, PERIOD, GENETICS, TEAM = "den", "obdobi", "genetika", "tym"


@dataclass
class Item:
    """Jeden řádek seznamu: kdo, z čeho, jestli je co vydat a kam vede tlačítko."""

    kind: str
    key: str
    name: str
    day: date
    code: str = ""
    detail: str = ""
    missing: str = ""           # co ve výsledcích chybí (den jde vydat i tak)
    writing: bool = False
    url: str = ""               # prázdné = koncept ještě není, vznikne po kliknutí
    session_id: int | None = None
    report_id: int | None = None
    status: str = ""            # vlastní stav (genetika)
    tests: list = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not (self.missing or self.writing or self.status)

    @property
    def badge(self) -> tuple[str, str]:
        if self.status:
            return "badge-warn", self.status
        if self.missing:
            return "badge-warn", "chybí hodnoty"
        return ("", "model píše text") if self.writing else ("badge-good", "připravená")

    @property
    def button(self) -> str:
        return "Zkontrolovat a vydat" if self.ready else "Otevřít"


def _days(user):
    """Testovací dny s příznaky, jak jsou na tom se zprávou."""
    from apps.measurements.models import Measurement, TestSession

    reports = Report.objects.filter(session=OuterRef("pk"), kind=Report.Kind.TESTING)
    values = Measurement.objects.counted().filter(trial__protocol_run__session=OuterRef("pk"))
    return (TestSession.objects.for_user(user)
            .filter(date__lte=timezone.localdate(), subject__is_active=True)
            .annotate(has_values=Exists(values),
                      has_draft=Exists(reports.filter(status=Report.Status.DRAFT)),
                      has_report=Exists(reports.exclude(status=Report.Status.DRAFT)))
            .select_related("subject__sport"))


def sessions(user, *, day: date | None = None, group: str = "", older: bool | None = None):
    """Dny, které na zprávu čekají; ``older`` = jen starší než RECENT_DAYS (False = jen nové)."""
    found = _days(user).filter(
        Q(has_draft=True) | Q(has_values=True, has_report=False, draft_deleted=False))
    if day is not None:
        found = found.filter(date=day)
    if group:
        from apps.measurements import selection

        subjects, _, _ = selection.group_subjects(user, group)
        found = found.filter(subject__in=subjects)
    if older is not None:
        edge = timezone.localdate() - timedelta(days=RECENT_DAYS)
        found = found.filter(date__lt=edge) if older else found.filter(date__gte=edge)
    return found.order_by("-date", "subject__code")


def postponed(user):
    """Odložené dny: mají hodnoty, zprávu nemají a mít nemají."""
    return _days(user).filter(draft_deleted=True, has_values=True, has_report=False,
                              has_draft=False).order_by("-date", "subject__code")


def items(user, *, day: date | None = None, group: str = "", older: bool | None = False) -> list:
    """
    Řádky seznamu: nahoře připravené, pod nimi ty, kterým něco chybí, vždy od nejnovějších.
    S filtrem na den nebo skupinu (odkaz z Týmového testování) jen dny té skupiny.
    """
    filtered = day is not None or bool(group)
    out = _day_items(user, sessions(user, day=day, group=group,
                                    older=None if filtered else older)[:MAX_ROWS])
    if not filtered and not older:
        out += _period_items(user) + _genetic_items(user) + _team_items(user)
    return sorted(out, key=lambda i: (not i.ready, -i.day.toordinal(), i.name.lower(), i.key))


def _names(user, subjects) -> dict[int, str]:
    from apps.subjects.search import names_for

    subjects = list(subjects)
    names = names_for(subjects, user)
    return {s.pk: names.get(s.pk) or s.code for s in subjects}


def _day_items(user, days) -> list[Item]:
    from apps.measurements import completeness
    from apps.measurements.models import ProtocolRun
    from apps.measurements.planning import DERIVED_PROTOCOLS

    days = list(days)
    if not days:
        return []
    names = _names(user, [s.subject for s in days])
    runs = defaultdict(list)
    for run in completeness.annotate(ProtocolRun.objects.filter(session__in=days)
                                     .exclude(protocol__code__in=DERIVED_PROTOCOLS)
                                     .select_related("protocol").order_by("protocol__name", "pk")):
        runs[run.session_id].append(run)
    drafts = {}
    for report in (Report.objects.filter(session__in=days, status=Report.Status.DRAFT,
                                         kind=Report.Kind.TESTING).order_by("-pk")):
        # víc konceptů z téhož dne (dřív každý čtenář zvlášť): otevře se ten pro klienta
        if report.session_id not in drafts or report.audience == Audience.ATHLETE:
            drafts[report.session_id] = report
    out = []
    for s in days:
        draft = drafts.get(s.pk)
        tests = list(dict.fromkeys(r.protocol.name for r in runs[s.pk]))
        sport = str(s.subject.sport) if s.subject.sport_id else ""
        out.append(Item(
            kind=DAY, key=f"{DAY}:{s.pk}", name=names[s.subject_id], code=s.subject.code,
            day=s.date, detail=sport, tests=tests, missing=missing_text(runs[s.pk]),
            writing=draft is not None and draft.is_writing, session_id=s.pk,
            report_id=draft.pk if draft else None,
            url=reverse("report_detail", args=[draft.pk]) if draft else ""))
    return out


def missing_text(runs) -> str:
    """„Složení těla: chybí 3 hodnoty“ – testy dne, které nejsou vyplněné celé."""
    from apps.measurements import completeness

    from .narrative import plural

    out = []
    for run in runs:
        if run.stav == completeness.EMPTY:
            out.append(f"{run.protocol.name}: bez hodnot")
        elif run.stav == completeness.PARTIAL:
            n, wrong = run.zbyva - run.nesedi, run.nesedi
            parts = []
            if n:
                parts.append(f"chybí {n} {plural(n, 'hodnota', 'hodnoty', 'hodnot')}")
            if wrong:
                parts.append(f"{wrong} {plural(wrong, 'číslo', 'čísla', 'čísel')} nesedí")
            out.append(f"{run.protocol.name}: {', '.join(parts) or 'část hodnot chybí'}")
    return ", ".join(out)


def missing_in(session) -> list:
    """Nevyplněné testy dne (provedení se stavem) – pro upozornění na stránce zprávy."""
    from apps.measurements import completeness
    from apps.measurements.planning import DERIVED_PROTOCOLS

    runs = completeness.annotate(session.protocol_runs.exclude(
        protocol__code__in=DERIVED_PROTOCOLS).select_related("protocol"))
    return [r for r in runs if r.stav != completeness.DONE]


def _period_items(user) -> list[Item]:
    drafts = list(Report.objects.for_user(user).filter(
        kind=Report.Kind.PERIOD, status=Report.Status.DRAFT)
        .select_related("subject__sport").order_by("-pk"))
    names = _names(user, [r.subject for r in drafts])
    out = {}
    for r in drafts:
        source = (r.subject_id, r.period_from, r.period_to)
        if source in out and r.audience != Audience.ATHLETE:
            continue
        out[source] = Item(kind=PERIOD, key=f"{PERIOD}:{r.pk}", name=names[r.subject_id],
                           code=r.subject.code, day=timezone.localtime(r.created_at).date(),
                           detail=f"souhrn za období {r.period_text}", writing=r.is_writing,
                           report_id=r.pk, url=reverse("report_detail", args=[r.pk]))
    return list(out.values())


def _genetic_items(user) -> list[Item]:
    if not access.can(user, "genetics"):
        return []
    from apps.genetics import clients

    out = []
    for c in clients.clients(user):
        if c.usable is None or c.released is not None or c.consent is None:
            continue
        day = timezone.localtime(c.usable.created_at).date()
        out.append(Item(kind=GENETICS, key=f"{GENETICS}:{c.subject.pk}", name=c.name,
                        code=c.subject.code, day=day, detail="genetika", status=c.status,
                        url=clients.url(c.subject, clients.REPORT)))
    for r in (Report.objects.for_user(user).filter(kind=Report.Kind.GENETICS,
                                                   status=Report.Status.DRAFT,
                                                   audience=Audience.CLINICIAN)
              .select_related("subject")):
        out.append(Item(kind=GENETICS, key=f"{GENETICS}-lekar:{r.pk}",
                        name=_names(user, [r.subject])[r.subject_id], code=r.subject.code,
                        day=timezone.localtime(r.created_at).date(),
                        detail="genetika, zpráva pro lékaře", status="rozepsaná",
                        url=reverse("report_detail", args=[r.pk])))
    return out


def _team_items(user) -> list[Item]:
    from .team_views import reports_for

    return [Item(kind=TEAM, key=f"{TEAM}:{r.pk}", name=r.group_label,
                 day=timezone.localtime(r.created_at).date(),
                 detail=f"týmová zpráva pro trenéra, období {r.period_text}",
                 url=reverse("team_report_detail", args=[r.pk]))
            for r in reports_for(user).filter(status="draft")]


# --- Vydat a další ----------------------------------------------------------------------------

def key_of(report) -> str:
    return f"{PERIOD}:{report.pk}" if report.is_period else f"{DAY}:{report.session_id}"


def after(user, key: str, **filters) -> list[Item]:
    """
    Kdo je na řadě po ``key`` – testovací dny a souhrny za období, které jde projít za sebou:
    nejdřív připravené pod ním v seznamu, pak připravené od začátku a nakonec dřívější dny,
    kterým kus výsledků chybí (dnešek se ještě může doměřit, ten se nenabízí).
    """
    today = timezone.localdate()
    everyone = [i for i in items(user, **filters) if i.kind in (DAY, PERIOD) and not i.writing]
    keys = [i.key for i in everyone]
    start = keys.index(key) + 1 if key in keys else 0
    ordered = [i for i in everyone[start:] + everyone[:start] if i.key != key]
    return ([i for i in ordered if i.ready]
            + [i for i in ordered if not i.ready and i.day < today])


def count(user) -> dict:
    """Kolik zpráv čeká a kolik z nich je připravených (denní postup, Asistentka)."""
    found = items(user)
    return {"all": len(found), "ready": sum(1 for i in found if i.ready), "items": found}
