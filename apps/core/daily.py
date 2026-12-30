"""
Denní postup laboratoře pro Přehled: kdo dnes přijde, hodnoty, kontrola,
zprávy, předání. Počítá se z dat dne – nic se neodškrtává ručně.
"""

from django.urls import reverse
from django.utils import timezone

from apps.reports.narrative import plural

from .steps import step

MAX_SESSIONS_FOR_CHECK = 40  # nad tolik dnů se nestabilní pokusy nepočítají (drahé)


def daily_steps(user, today=None, *, waits=None) -> list[dict]:
    """``waits`` = už spočtené čekající zprávy (apps.reports.waiting.count)."""
    from apps.measurements.models import Measurement, TestSession
    from apps.measurements.planning import DERIVED_PROTOCOLS
    from apps.measurements.questionnaires import RPE
    from apps.measurements.steps import suspicious_text
    from apps.reports import waiting
    from apps.reports.models import Audience, Report
    from apps.reports.results import protocol_results
    from apps.subjects.models import Consent

    today = today or timezone.localdate()
    sessions = list(TestSession.objects.for_user(user).filter(date=today)
                    .select_related("subject")
                    .prefetch_related("protocol_runs__protocol", "protocol_runs__trials",
                                      "responses__questionnaire"))
    runs = [(s, r) for s in sessions for r in s.protocol_runs.all()
            if r.protocol.code not in DERIVED_PROTOCOLS]
    without_values = [(s, r) for s, r in runs if not r.trials.all()]
    measured = [(s, r) for s, r in runs if r.trials.all()]
    rpe_missing = [(s, r) for s, r in measured if r.protocol.rpe_after and not any(
        resp.protocol_run_id == r.pk and resp.questionnaire.code == RPE
        for resp in s.responses.all())]
    unusual = (Measurement.objects.unusual().filter(trial__protocol_run__session__in=sessions)
               if sessions else Measurement.objects.none())
    suspicious = unusual.count()
    unstable = 0
    issue_session = None
    if sessions and len(sessions) <= MAX_SESSIONS_FOR_CHECK:
        for s in sessions:
            rows = [row for block in protocol_results(s) for row in block["unstable"]]
            if rows:
                unstable += len(rows)
                issue_session = issue_session or s
    if issue_session is None and rpe_missing:
        issue_session = rpe_missing[0][0]
    if issue_session is None and suspicious:
        wrong = unusual.values_list("trial__protocol_run__session_id", flat=True).first()
        issue_session = next(s for s in sessions if s.pk == wrong)

    reports = Report.objects.for_user(user)
    waits = waits or waiting.count(user)     # stejný seznam jako Zprávy → K vydání
    undelivered = [r for r in reports.filter(status=Report.Status.RELEASED,
                                             audience=Audience.CLINICIAN,
                                             deliveries__isnull=True).select_related("subject")
                   if Consent.has(r.subject, Consent.Scope.REPORT_HANDOVER)]

    checks = []
    if unstable:
        checks.append(f"{unstable}× nestabilní pokusy")
    if suspicious:
        checks.append(suspicious_text(suspicious))
    if rpe_missing:
        checks.append(f"{len(rpe_missing)}× chybí RPE po zátěžovém testu")
    from apps.core import access
    from apps.subjects import retest

    due = retest.due_plans(user, today=today)
    overdue = [p for p in due if p.status == "overdue"]
    may_measure = access.can(user, "measure")   # metodik a výzkumník hodnoty nezadávají
    return [
        step(1, "Kdo dnes přijde", bool(sessions),
             (f"{len(sessions)} {plural(len(sessions), 'testovací den', 'testovací dny', 'testovacích dnů')}."
              if sessions else
              "Dnes není založený žádný testovací den. Založte ho ze skupiny, nebo vznikne sám "
              "z exportu přístroje."),
             url=reverse("today"), button="Týmové testování"),
        step(2, "Hodnoty", not without_values,
             (f"{len(without_values)} "
              f"{plural(len(without_values), 'test čeká', 'testy čekají', 'testů čeká')}"
              " na hodnoty – zadejte je u přístroje, nebo "
              "nahrajte export." if without_values else "Všechny dnešní testy mají hodnoty."),
             url=((reverse("session_detail", args=[without_values[0][0].pk]) if without_values
                   else reverse("import_list")) if may_measure else ""),
             button="Zadat nebo nahrát" if may_measure else "",
             count=len(without_values) or None),
        step(3, "Kontrola", not checks,
             ("; ".join(checks) + ". Pokud je klient ještě v laboratoři, test zopakujte."
              if checks else "Nic k zopakování ani k doplnění."),
             url=reverse("session_detail", args=[issue_session.pk]) if issue_session
             else reverse("session_list"),
             button="Zkontrolovat", count=(unstable + suspicious + len(rpe_missing)) or None),
        step(4, "Zprávy", not waits["all"],
             (f"Na zprávu čeká {waits['all']}"
              + (f", připravených k vydání: {waits['ready']}." if waits["ready"] else
                 "; všem ještě chybí hodnoty.")
              if waits["all"] else "Na zprávu nikdo nečeká."),
             url=reverse("report_list"), button="Zkontrolovat a vydat",
             count=waits["all"] or None),
        step(5, "Předání", not undelivered,
             (f"Zprávy pro lékaře, u kterých chybí záznam o předání: {len(undelivered)}."
              if undelivered else "Žádná zpráva nečeká na předání."),
             url=(reverse("report_detail", args=[undelivered[0].pk]) if undelivered
                  else reverse("report_list")),
             button="Zaznamenat předání", count=len(undelivered) or None),
        step(6, "Na řadě", not due,
             (f"{len(due)} {plural(len(due), 'klient má', 'klienti mají', 'klientů má')} termín "
              "dalšího měření do 30 dnů"
              + (f", {len(overdue)} už prošel" if overdue else "") + "." if due
              else "Nikdo nemá termín dalšího měření do 30 dnů."),
             url=reverse("subject_list") + "?na_rade=1", button="Kdo je na řadě",
             optional=True, count=len(due) or None),
    ]
