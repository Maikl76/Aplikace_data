"""
Individuální testování: nový testovací den jednoho klienta.

Než se začne měřit, má být vidět, kdo to je (sport, kategorie, tým), co platí (omezení
zátěže od lékaře, souhlas s testováním), kdy se měřil naposledy a co se bude měřit. Nabídka
produktů, balíčků pro sport a jednotlivých testů je společná s Týmovým testováním
(apps/measurements/selection.py).
"""

from django.urls import reverse

from . import planning, selection


def build(user, subject, *, day, choice_from=None) -> dict:
    """
    Co ukázat při zakládání dne: údaje a upozornění ke klientovi a Co budete měřit?
    ``choice_from`` = parametry s výběrem (odeslaný formulář, odkaz, změna data); když o výběru
    nic neříkají, předvybere se, co se měřilo minule, produkty z karty, nebo balíček sportu.
    """
    from apps.subjects.models import Consent

    offer = selection.Offer(user, sport=subject.sport if subject is not None else None,
                            category=subject.category if subject is not None else "")
    last = planning.last_session(subject, before=day) if subject is not None else None
    choice = (selection.from_params(offer, choice_from, tests="protocols")
              if choice_from is not None else None)
    edited = choice is not None
    if choice is None:
        choice = offer.for_subject(subject, before=day, last=last)
    again = None
    if last is not None and (tests := [p for p in planning.session_protocols(last)
                                       if p.pk in offer.allowed]):
        again = {"tests": [p.pk for p in tests],
                 "products": [k.code for k in last.products.all()],
                 "packages": [last.battery_id] if last.battery_id else []}
    return {"subject": subject, "day": day, "choice": choice, "offer": {**offer.rows(choice), "edited": edited},
            "again": again,
            **(_about(user, subject, day=day, last=last, consent=Consent)
               if subject is not None else {"facts": "", "history": [], "warnings": []})}


def _about(user, subject, *, day, last, consent) -> dict:
    """Klient v jedné větě, poslední měření a plán, upozornění před měřením."""
    from apps.core import access
    from apps.external.models import ExternalExam
    from apps.reports.narrative import plural
    from apps.subjects.retest import plan_for

    from .models import Measurement, TestSession

    facts = [subject.comes_for]
    if subject.category:
        facts.append(f"kategorie {subject.category}")
    if subject.team_id:
        facts.append(f"tým {subject.team.name}")

    history = []
    if last is not None:
        tests = ", ".join(p.name for p in planning.session_protocols(last))
        measured = Measurement.objects.filter(trial__protocol_run__session=last).exists()
        history.append(f"Poslední testovací den {last.date:%d.%m.%Y}"
                       + (f": {tests}" if tests else "")
                       + ("" if measured else " (bez hodnot)") + ".")
    elif TestSession.objects.filter(subject=subject, date__gte=day).exists():
        history.append(f"Před {day:%d.%m.%Y} žádný testovací den.")
    else:
        history.append("Zatím žádný testovací den – tohle bude první měření.")
    plan = plan_for(subject)
    if plan.status not in ("none",):
        history.append(plan.text())

    may_edit = access.can(user, "subjects_edit")
    edit_url = reverse("subject_edit", args=[subject.pk]) if may_edit else ""
    warnings = []
    restriction = ExternalExam.active_restriction_for(subject)
    if restriction is not None:
        full = restriction.load_restriction == ExternalExam.Restriction.FULL
        warnings.append({
            "tone": "bad" if full else "warn",
            "text": (f"Platné omezení zátěže ({restriction.get_load_restriction_display().lower()})"
                     f" z {restriction.date:%d.%m.%Y}, {restriction.provider}"
                     + (f", platí do {restriction.restriction_valid_until:%d.%m.%Y}"
                        if restriction.restriction_valid_until else "") + "."
                     + (f" {restriction.note.rstrip('.')}." if restriction.note else "")
                     + " Před zátěžovými testy (výskoky, sprint, IMTP, Wingate, "
                       "spiroergometrie) ověřte, co lékař dovolil."),
            "url": reverse("subject_detail", args=[subject.pk]) + "#vysetreni",
            "link": "Vyšetření na kartě klienta"})
    if not consent.has(subject, consent.Scope.TESTING):
        warnings.append({
            "tone": "warn",
            "text": "Klient nemá platný souhlas s funkčním testováním – zapište ho "
                    "v údajích klienta.",
            "url": edit_url, "link": "Upravit údaje" if edit_url else ""})
    from apps.core import modules

    if (not subject.sport_id and not subject.products.all()
            and modules.enabled("sporty", user.organization)):
        warnings.append({
            "tone": "accent",
            "text": "Klient nemá zadaný sport, proto se nepředvybere balíček jeho sportu.",
            "url": edit_url, "link": "Doplnit sport" if edit_url else ""})
    existing = TestSession.objects.filter(subject=subject, date=day).first()
    if existing is not None:
        count = existing.protocol_runs.count()
        warnings.append({
            "tone": "accent",
            "text": (f"Na {day:%d.%m.%Y} už testovací den existuje "
                     f"({count} {plural(count, 'test', 'testy', 'testů')}). Nový se nezaloží – "
                     "zaškrtnuté testy, které v něm ještě nejsou, se do něj přidají."),
            "url": reverse("session_detail", args=[existing.pk]), "link": "Otevřít ho"})
    return {"facts": " · ".join(facts), "history": history, "warnings": warnings}
