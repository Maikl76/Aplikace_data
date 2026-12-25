"""
Klienti genetiky: kdo na co čeká a jedno tlačítko, které ho posune dál.

Cesta má tři kroky: souhlas → výsledek z laboratoře → zpráva. V seznamu je klient, kterého někdo
přidal (``GeneticClient``), i ten, kdo dal genetický souhlas v portálu, má zapsaný výsledek nebo
genetickou zprávu. Zpráva potřebuje jedinou odpověď klienta, jeho hlavní cíl; celý dotazník je
nepovinný a jeho odpověď na stejnou otázku se sem jen propíše.
"""

from dataclasses import dataclass, field

from django.db.models import Prefetch, Q
from django.urls import reverse
from django.utils import timezone

from apps.reports.models import Audience, Report
from apps.subjects.models import Consent, Subject

from . import seed, services
from .models import GeneticClient, GeneticSample

CONSENT, RESULT, REPORT = "souhlas", "vysledek", "zprava"
STEPS = ((CONSENT, "Souhlas"), (RESULT, "Výsledek z laboratoře"), (REPORT, "Zpráva"))
OTHER_GOAL = "jiny"
ADULTS_ONLY = "genetika je jen pro dospělé"


# --- hlavní cíl -----------------------------------------------------------------------------

def goal_options() -> list[tuple[str, str]]:
    """Možnosti hlavního cíle: stejné jako v dotazníku genetiky (otázka „cil“)."""
    from apps.catalog.models import Question

    question = Question.objects.filter(questionnaire__code=seed.QUESTIONNAIRE_CODE,
                                       questionnaire__organization__isnull=True,
                                       code="cil").first()
    rows = [(o["code"], o["label"]) for o in question.options] if question else [
        (code, label) for q in seed.QUESTIONNAIRE["questions"] if q["code"] == "cil"
        for code, label in q["options"]]
    return [(code, "Něco jiného" if code == OTHER_GOAL else label[:1].upper() + label[1:])
            for code, label in rows]


def set_goal(subject, code: str, *, by=None) -> GeneticClient:
    """Zapíše hlavní cíl klienta; neznámá možnost je chyba."""
    if code not in dict(goal_options()):
        raise ValueError("Vyberte jeden z nabízených cílů.")
    client, _ = GeneticClient.objects.get_or_create(subject=subject, defaults={"created_by": by})
    client.goal, client.goal_at = code, timezone.now()
    client.save(update_fields=["goal", "goal_at", "updated_at"])
    return client


def goal_from(response) -> None:
    """Cíl z právě vyplněného dotazníku platí i pro zprávu (poslední odpověď klienta)."""
    answer = response.answers_by_code().get("cil")
    if answer is not None and answer.is_answered and answer.choices:
        if answer.choices[0] in dict(goal_options()):
            set_goal(response.subject, answer.choices[0])


def goal_code(subject) -> str:
    client = GeneticClient.objects.filter(subject=subject).first()
    return client.goal if client is not None else ""


# --- klient a jeho krok ---------------------------------------------------------------------

@dataclass
class Client:
    subject: Subject
    name: str = ""
    marker: GeneticClient | None = None
    consent: Consent | None = None
    revoked: bool = False
    samples: list = field(default_factory=list)
    reports: list = field(default_factory=list)      # genetické zprávy pro klienta

    @property
    def usable(self):
        return next((s for s in self.samples if s.is_usable), None)

    @property
    def received(self):
        """Zapsaný výsledek, u kterého ještě nikdo nepotvrdil, že patří klientovi."""
        return next((s for s in self.samples if s.status == GeneticSample.Status.RECEIVED), None)

    @property
    def released(self):
        return next((r for r in self.reports if r.status == Report.Status.RELEASED), None)

    @property
    def draft(self):
        return next((r for r in self.reports if r.status == Report.Status.DRAFT
                     and self.usable and r.genetic_sample_id == self.usable.pk), None)

    @property
    def blocked(self) -> str:
        """Proč klient nemůže dál (prázdné = může)."""
        age = self.subject.age
        if age is None:
            return "chybí datum narození"
        return "" if age >= services.ADULT_AGE else ADULTS_ONLY

    @property
    def done(self) -> dict:
        return {CONSENT: self.consent is not None, RESULT: self.usable is not None,
                REPORT: self.released is not None}

    @property
    def step(self) -> str:
        return next((key for key, _ in STEPS if not self.done[key]), REPORT)

    @property
    def rank(self) -> int:
        """Pořadí v seznamu: komu chybí nejmíň, je první; hotoví a ukončení na konci."""
        if self.consent is None:
            return 5 if self.revoked else 4 if self.blocked == ADULTS_ONLY else 2
        if self.usable is None:
            return 0 if self.received else 1
        return 0 if self.released is None else 3

    @property
    def waiting(self) -> bool:
        return self.rank < 3

    @property
    def status(self) -> str:
        if self.consent is None:
            return "souhlas odvolaný" if self.revoked else self.blocked or "chybí souhlas"
        if self.usable is None:
            return ("výsledek čeká na potvrzení" if self.received
                    else "čeká na výsledek z laboratoře")
        if self.released is None:
            return "zpráva čeká na vydání" if self.draft else "zbývá vydat zprávu"
        return "zpráva vydaná"

    @property
    def button(self) -> str:
        if self.consent is None:
            if self.revoked or self.blocked == ADULTS_ONLY:
                return "Otevřít"
            return "Doplnit datum" if self.blocked else "Zapsat souhlas"
        if self.usable is None:
            return "Potvrdit výsledek" if self.received else "Opsat výsledek"
        return "Vydat zprávu" if self.released is None else "Otevřít"

    @property
    def url(self) -> str:
        return url(self.subject)


def url(subject, step: str = "") -> str:
    return reverse("genetics_subject", args=[subject.pk]) + (f"?krok={step}" if step else "")


def _queryset(user):
    genetic_consents = Consent.objects.filter(scope=services.SCOPE).order_by("-granted_on", "-pk")
    return (Subject.objects.for_user(user).select_related("sport", "identity", "genetic_client")
            .prefetch_related(
                Prefetch("consents", queryset=genetic_consents, to_attr="genetic_consents"),
                Prefetch("genetic_samples",
                         queryset=GeneticSample.objects.select_related("panel", "verified_by")
                         .order_by("-created_at", "-pk"), to_attr="samples_by_date"),
                Prefetch("reports", queryset=Report.objects.filter(
                    kind=Report.Kind.GENETICS, audience=Audience.ATHLETE)
                    .order_by("-created_at", "-pk"), to_attr="genetic_reports")))


def _client(subject, names: dict | None = None) -> Client:
    consents = subject.genetic_consents
    return Client(subject=subject, name=(names or {}).get(subject.pk) or subject.code,
                  marker=getattr(subject, "genetic_client", None),
                  consent=next((c for c in consents if c.is_valid), None),
                  revoked=any(c.revoked_on for c in consents),
                  samples=subject.samples_by_date, reports=subject.genetic_reports)


def for_subject(user, subject) -> Client:
    """Jeden klient se vším, co jeho stránka potřebuje."""
    return _client(_queryset(user).get(pk=subject.pk), {subject.pk: subject.display_for(user)})


def clients(user) -> list[Client]:
    """
    Klienti genetiky, které účet vidí: nejdřív ti, komu chybí nejmíň, hotoví na konci. Sportovec
    vyřazený z aktivních (nebo s vymazanými údaji) na nic nečeká; jeho stránka jde otevřít dál.
    """
    from apps.subjects.search import names_for

    qs = _queryset(user).filter(is_active=True).filter(
        Q(genetic_client__isnull=False) | Q(consents__scope=services.SCOPE)
        | Q(genetic_samples__isnull=False) | Q(reports__kind=Report.Kind.GENETICS)).distinct()
    subjects = list(qs)
    names = names_for(Subject.objects.filter(pk__in=[s.pk for s in subjects]), user)
    out = [_client(s, names) for s in subjects]
    return sorted(out, key=lambda c: (c.rank, c.name.lower()))


def candidates(user) -> list[tuple[int, str]]:
    """Koho jde přidat: klienti v rozsahu účtu, kteří v seznamu ještě nejsou."""
    from apps.subjects.search import names_for

    known = {c.subject.pk for c in clients(user)}
    subjects = [s for s in Subject.objects.for_user(user).filter(is_active=True).order_by("code")
                if s.pk not in known]
    names = names_for(Subject.objects.filter(pk__in=[s.pk for s in subjects]), user)
    rows = [(s.pk, f"{names[s.pk]} ({s.code})" if names.get(s.pk) else s.code) for s in subjects]
    return sorted(rows, key=lambda r: r[1].lower())


def add(user, subject) -> Client:
    GeneticClient.objects.get_or_create(subject=subject, defaults={"created_by": user})
    return for_subject(user, subject)


def remove(subject) -> bool:
    """Odebere klienta přidaného omylem – jen dokud u něj nic genetického neleží."""
    if (subject.consents.filter(scope=services.SCOPE).exists()
            or subject.genetic_samples.exists()
            or subject.reports.filter(kind=Report.Kind.GENETICS).exists()):
        return False
    GeneticClient.objects.filter(subject=subject).delete()
    return True
