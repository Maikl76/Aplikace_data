from datetime import date
from functools import partial
from math import isfinite

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import patch_vary_headers
from django.utils.http import urlencode

from apps.analytics import baseline, charts, compare, overview, queries, reference
from apps.core import access
from apps.core.audit import record
from apps.core.models import AuditLog
from apps.external.models import ExternalExam
from apps.genetics import services as genetics
from apps.measurements.models import TestSession
from apps.reports import body_svg

from . import accounts, goals, retest, search, services
from .models import AccountInvitation, Goal, Sport, Subject

LIST_ROWS = 300       # řádků seznamu najednou, zbytek na kliknutí; hledá a počítá se ve všech


@login_required
def subject_list(request):
    """Seznam klientů. Filtry přes HTMX – vrací se jen výsek tabulky."""
    qs = Subject.objects.for_user(request.user).select_related("sport", "team")
    inactive = qs.filter(is_active=False).count()
    show_inactive = bool(request.GET.get("neaktivni"))
    if not show_inactive:
        qs = qs.filter(is_active=True)
    sport, product = request.GET.get("sport", ""), request.GET.get("produkt", "")
    if sport.isdigit():
        qs = qs.filter(sport_id=sport)
    if product.isdigit():
        qs = qs.filter(products=product)
    q = request.GET.get("q", "").strip()
    subjects = (search.search(request.user, q, limit=None, base=qs) if q
                else search.annotate(qs.order_by("code"), request.user))
    plans = {p.subject.pk: p for p in retest.plans_for(subjects)}
    for s in subjects:
        s.plan = plans.get(s.pk)
    show_due = bool(request.GET.get("na_rade"))
    if show_due:
        subjects = sorted((s for s in subjects if s.plan and s.plan.is_due),
                          key=lambda s: s.plan.due)
    total = len(subjects)
    if not request.GET.get("vse"):
        subjects = subjects[:LIST_ROWS]

    choices = services.choices_for(request.user)
    context = {"subjects": subjects, "q": q, "sports": choices["sports"], "sport_id": sport,
               # jen produkty, na které už někdo přišel
               "products": choices["products"].filter(
                   pk__in=Subject.products.through.objects.filter(
                       subject__in=Subject.objects.for_user(request.user)).values("testkind")),
               "product_id": product, "inactive": inactive, "show_inactive": show_inactive,
               "show_due": show_due, "total": total, "rest": total - len(subjects),
               "filtered": bool(q or sport or product or show_due)}
    if request.headers.get("HX-Request"):
        response = render(request, "subjects/_subject_rows.html", context)
        # filtr zůstane v adrese: Zpět z karty klienta vrátí tentýž výběr
        used = urlencode({k: v for k, v in request.GET.items() if v})
        response["HX-Replace-Url"] = request.path + (f"?{used}" if used else "")
    else:
        # kolik klientů je na řadě, se počítá ze všech, na filtru nezávisí
        response = render(request, "subjects/subject_list.html", {
            **context, "due_count": len(retest.due_plans(request.user)),
            "may_create": services.may_create(request.user)})
    patch_vary_headers(response, ["HX-Request"])       # výsek není celá stránka
    return response


@login_required
def subject_search(request):
    """Našeptávač v horní liště: pár nejlepších shod, nebo naposledy měření."""
    q = request.GET.get("q", "")
    return render(request, "subjects/_search_results.html", {
        "results": search.search(request.user, q, limit=8), "q": q.strip(),
    })


_both_themes = charts.both_themes


@login_required
def subject_detail(request, pk):
    """Karta klienta – srdce aplikace: hlavní čísla, trendy, historie, zprávy."""
    subject = get_object_or_404(Subject.objects.for_user(request.user)
                                .select_related("sport", "team"), pk=pk)
    record(request, AuditLog.Action.VIEW, subject, subject_code=subject.code)

    sessions = list(
        TestSession.objects.filter(subject=subject)
        .prefetch_related("protocol_runs__protocol", "reports")
        .annotate(hodnot=Count("protocol_runs__trials__measurements"))
        .order_by("-date")
    )
    for session in sessions:
        session.protokoly = sorted({run.protocol.name for run in session.protocol_runs.all()})
    # „Poslední měření“ = poslední den, kdy se něco naměřilo; den jen
    # naplánovaný podle balíčku (zatím prázdný) se nepočítá.
    measured = [s for s in sessions if s.hodnot]

    goal_progress = goals.goals_for(subject)
    goals_by_metric = goals.by_metric(goal_progress)
    # Interní reference laboratoře jen tady, v laboratoři – portál ani zpráva je nedostanou.
    reference_index = reference.ReferenceIndex(subject.organization)
    trends = overview.trend_specs(subject, goals=goals_by_metric, reference=reference_index)
    posledni, asymetrie = queries.latest_asymmetries(subject)

    from apps.core.steps import next_step

    from .steps import subject_steps

    accounts_info = accounts.accounts_of(subject) if _may_edit(request.user) else None
    sharings_list = [_with_coach_label(sh) for sh in subject.sharings.select_related("coach")]
    may_see_exams = access.can(request.user, "exams")
    exams = list(subject.external_exams.order_by("-date", "-pk")) if may_see_exams else []
    plan = retest.plan_for(subject)
    steps = subject_steps(subject, sessions=sessions, accounts=accounts_info,
                          sharings=sharings_list, may_edit=_may_edit(request.user), exams=exams,
                          plan=plan, goals=goal_progress)
    if not may_see_exams:   # bez přístupu k vyšetřením krok nenabízet
        steps = [s for s in steps if s["title"] != "Externí vyšetření"]
        for n, s in enumerate(steps, start=1):
            s["n"] = n

    return render(request, "subjects/subject_detail.html", {
        "steps": steps, "next_step": next_step(steps),
        "subject": subject,
        "display_name": subject.display_for(request.user),
        "sessions": sessions,
        "last_session": measured[0] if measured else None,
        # zopakovat jde den, který už proběhl – dokud dnešní den neexistuje
        "repeat_session": next((s for s in sessions if s.date < timezone.localdate()
                                and s.protocol_runs.all()), None)
        if not any(s.date == timezone.localdate() for s in sessions) else None,
        "tiles": overview.kpi_tiles(subject, goals=goals_by_metric, reference=reference_index),
        "goals": goal_progress,
        "goal_metrics": goals.metric_choices(subject) if _may_edit(request.user) else [],
        "external_exams": exams, "may_edit": _may_edit(request.user),
        "may_see_exams": may_see_exams,
        "plan": plan, "reminders": list(subject.retest_reminders.all()[:3]),
        "baseline_text": baseline.describe(subject),
        "baseline_days": [s.date for s in measured],
        "email_enabled": bool(settings.EMAIL_HOST),
        # Stejná logika jako v pravidlech: karta nesmí tvrdit něco jiného než zpráva.
        "restriction": ExternalExam.active_restriction_for(subject),
        "accounts": accounts_info,
        "sharings": sharings_list,
        "coaches": [_with_coach_label(c) for c in accounts.coaches(subject.organization)],
        "reports": subject.reports.order_by("-created_at")[:10],
        # souhrn za období: výchozí od začátku sezóny (nebo rok zpět) do dneška;
        # jiné zaměření sezónu nemá – rok zpět
        "period_from": (min(compare.season_line(timezone.localdate(), subject.sport)
                            or timezone.localdate(), compare.months_before(timezone.localdate()))
                        if measured else timezone.localdate()),
        "period_to": timezone.localdate(),
        "genetika": genetics.summary_for(subject, request.user),
        "trends": trends,
        # postava: omezení zátěže jen účtu s přístupem k vyšetřením (jako tabulka vyšetření)
        "postava": body_svg.figure(subject, restriction=may_see_exams),
        "asymetrie_chart": (_both_themes(lambda theme: charts.asymmetry_chart(asymetrie, theme=theme))
                            if asymetrie else None),
        "asymetrie_rows": asymetrie,
        "asymetrie_session": posledni,
        "ma_strany": queries.has_side_data(subject),
    })


def _cards(request, subjects):
    """Kartičky s QR kódem: naskenováním se otevře dnešní testování klienta."""
    from apps.measurements import questionnaires

    subjects = search.label(subjects, request.user, subject=lambda s: s)
    for s in subjects:
        s.qr = questionnaires.qr_svg(
            request.build_absolute_uri(reverse("subject_today", args=[s.pk])))
    return render(request, "subjects/qr_cards.html", {
        "subjects": subjects, "reachable": questionnaires.reachable_from_phone(request)})


@login_required
def subject_qr(request, pk):
    subject = get_object_or_404(Subject.objects.for_user(request.user), pk=pk)
    return _cards(request, [subject])


@login_required
def team_qr(request):
    from apps.catalog.models import TestBattery

    battery = get_object_or_404(TestBattery.objects.filter(
        sport__in=Sport.objects.for_user(request.user)), pk=request.GET.get("baterie"))
    subjects = Subject.objects.for_user(request.user).filter(sport=battery.sport, is_active=True)
    if battery.category:
        subjects = subjects.filter(category__iexact=battery.category)
    return _cards(request, list(subjects.order_by("code")))


@login_required
def subject_today(request, pk):
    """
    Cíl QR kódu z kartičky: dnešní testovací den klienta. Když ještě neexistuje, nabídne ho
    založit – se stejným předvybraným výběrem jako Individuální testování.
    """
    from django.utils import timezone

    from apps.measurements import planning, selection

    subject = get_object_or_404(Subject.objects.for_user(request.user), pk=pk)
    today = timezone.localdate()
    session = TestSession.objects.filter(subject=subject, date=today).first()
    if session:
        return redirect("session_detail", pk=session.pk)
    offer = selection.Offer(request.user, sport=subject.sport, category=subject.category)
    choice = offer.for_subject(subject, before=today)
    if request.method == "POST":
        session = TestSession.objects.create(organization=subject.organization,
                                             subject=subject, date=today,
                                             operator=request.user, battery=choice.package)
        session.products.set(choice.products)
        planning.ensure_runs(session, choice.tests)
        return redirect("session_detail", pk=session.pk)
    search.label([subject], request.user, subject=lambda s: s)
    return render(request, "subjects/today_confirm.html", {
        "subject": subject, "today": today, "choice": choice})


# --- ruční založení a úprava -------------------------------------------------------

def _may_edit(user) -> bool:
    """Klienta zakládá a upravuje účet s oprávněním (přístup účtu: klienti)."""
    return access.can(user, "subjects_edit")


def _form_page(request, form, subject=None, duplicates=None):
    from django.conf import settings

    categories = sorted(set(Subject.objects.for_user(request.user).exclude(category="")
                            .values_list("category", flat=True)))
    return render(request, "subjects/subject_form.html", {
        "form": form, "subject": subject, "duplicates": duplicates or {},
        "categories": categories, "has_key": bool(settings.IDENTITY_ENCRYPTION_KEY),
        "to_session": subject is None and _to_session(request),
        "display_name": subject.display_for(request.user) if subject else "",
        "may_manage": _may_manage(request.user),
        "blockers": services.blockers(subject) if subject else [],
        "empty_days": subject.sessions.count() if subject else 0,
        "dokumenty": subject.consents.exclude(document="") if subject else [],
    })


@login_required
def consent_document(request, pk):
    """
    Podepsaný souhlas. Soubor nese jméno a podpis, takže ho aplikace nedává
    jako obyčejnou adresu /media/…, ale jen tomu, kdo smí vidět jméno,
    a se záznamem v auditu – stejně jako PDF zprávy.
    """
    from pathlib import Path

    from django.http import FileResponse, Http404

    from .models import Consent

    consent = get_object_or_404(
        Consent.objects.filter(subject__in=Subject.objects.for_user(request.user))
        .select_related("subject"), pk=pk)
    if not (request.user.sees_identity or request.user.is_superuser):
        return render(request, "core/odepreno.html", {
            "duvod": "Podepsaný souhlas smí otevřít jen správce nebo laborant."}, status=403)
    if not consent.document:
        raise Http404("Souhlas nemá přiložený dokument.")
    try:
        handle = consent.document.open("rb")
    except FileNotFoundError as exc:
        raise Http404("Soubor dokumentu na disku chybí.") from exc
    record(request, AuditLog.Action.EXPORT, consent, subject_code=consent.subject.code,
           rozsah=consent.scope)
    return FileResponse(handle, filename=Path(consent.document.name).name)


def _check(request, form, organization, subject=None):
    """Formulář je v pořádku a duplicity jsou buď žádné, nebo potvrzené."""
    from . import services

    if not form.is_valid():
        return None
    data = form.cleaned_data
    exact, same_name = services.find_duplicates(
        organization, data["first_name"], data["last_name"], data["birth_date"],
        exclude=subject)
    search.label(exact + same_name, request.user, subject=lambda s: s)
    if exact and not data.get("confirm_duplicate"):
        return {"exact": exact, "same_name": same_name}
    return {"same_name": same_name} if same_name else {}


def _same_name_note(request, duplicates):
    from django.contrib import messages

    if others := duplicates.get("same_name"):
        messages.warning(request, "Pozor, stejné jméno (s jiným datem narození) má i "
                         + ", ".join(f"{s.jmeno} {s.code}" for s in others)
                         + ". Při importu je rozliší datum narození nebo ID z přístroje.")


@login_required
def subject_new(request):
    from django.conf import settings
    from django.contrib import messages

    from apps.booking import services as booking

    from .forms import SubjectForm

    if not _may_edit(request.user):
        messages.error(request, "Klienta zakládá laborant nebo správce.")
        return redirect("subject_list")
    if not request.user.sees_identity:
        # Založení znamená zadat jméno a kontrola duplicit by prozradila, kdo už v databázi je.
        messages.error(request, "Nového klienta zakládá účet s oprávněním Jména klientů "
                                "(zadává se jméno a hlídají se duplicity podle jména). Přístup "
                                "nastavuje správce v Nastavení → Kolegové.")
        return redirect("subject_list")
    organization = request.user.organization or booking.organization()
    if organization is None:
        messages.error(request, "Účet nemá přiřazené pracoviště – v administraci "
                                "u uživatele vyberte organizaci.")
        return redirect("subject_list")
    may_add_sport = access.may_add_sport(request.user)
    form = SubjectForm(request.POST or None, **services.choices_for(request.user),
                       initial=services.preset_for(request.user), new_sport=may_add_sport,
                       visible=partial(access.would_see, request.user))
    if request.method == "POST":
        if not settings.IDENTITY_ENCRYPTION_KEY:
            messages.error(request, "Chybí šifrovací klíč – jméno nejde uložit. Spusťte "
                                    "aplikaci přes spustit.bat, klíč se doplní sám.")
            return _form_page(request, form)
        duplicates = _check(request, form, organization)
        if duplicates is not None and "exact" not in duplicates:
            subject = services.create_subject(organization, form.cleaned_data)
            record(request, AuditLog.Action.CREATE, subject, subject_code=subject.code)
            messages.success(request, f"Klient založen pod kódem {subject.code}.")
            _same_name_note(request, duplicates)
            if _to_session(request):
                # přišel z formuláře testovacího dne – vrátit tam, klient už vybraný
                return redirect(f"{reverse('session_create')}?klient={subject.pk}")
            return redirect("subject_detail", pk=subject.pk)
        return _form_page(request, form, duplicates=duplicates)
    if sport := request.GET.get("sport"):
        form.initial["sport"] = sport
    if product := request.GET.get("produkt"):
        form.initial["products"] = [product]
    return _form_page(request, form)


def _to_session(request) -> bool:
    """Nový klient se zakládá cestou k testovacímu dni (odkaz ve formuláři dne, průvodce)."""
    return request.GET.get("zpet") == "mereni" and access.can(request.user, "measure")


@login_required
def subject_edit(request, pk):
    from django.conf import settings
    from django.contrib import messages

    from .forms import SubjectForm

    subject = get_object_or_404(Subject.objects.for_user(request.user), pk=pk)
    if not _may_edit(request.user):
        messages.error(request, "Údaje klienta upravuje laborant nebo správce.")
        return redirect("subject_detail", pk=pk)
    # Bez oprávnění ke jménům se identita (jméno, narození, kontakty) nedešifruje ani nemění.
    identity = request.user.sees_identity
    if identity and not settings.IDENTITY_ENCRYPTION_KEY:
        messages.error(request, "Chybí šifrovací klíč – jméno nejde přečíst ani uložit.")
        return redirect("subject_detail", pk=pk)
    # klient vedený jen pod kódem (import bez jmen) jméno mít nemusí; když se vyplní, platí celé
    unnamed = identity and not services.has_name(subject)
    options = {**services.choices_for(request.user, subject), "identity": identity,
               "unnamed": unnamed, "new_sport": access.may_add_sport(request.user)}
    if request.method == "POST":
        form = SubjectForm(request.POST, **options,
                           visible=partial(access.would_see, request.user))
        if not identity or (unnamed and form.is_valid() and not form.cleaned_data["last_name"]):
            if form.is_valid():
                services.update_profile(subject, form.cleaned_data)
                record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code)
                messages.success(request, "Údaje uloženy.")
                return redirect("subject_detail", pk=subject.pk)
            return _form_page(request, form, subject)
        duplicates = _check(request, form, subject.organization, subject)
        if duplicates is not None and "exact" not in duplicates:
            services.update_subject(subject, form.cleaned_data)
            record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code)
            messages.success(request, "Údaje uloženy.")
            _same_name_note(request, duplicates)
            return redirect("subject_detail", pk=subject.pk)
        return _form_page(request, form, subject, duplicates)
    if identity:
        record(request, AuditLog.Action.VIEW, subject, subject_code=subject.code, identita=True)
    form = SubjectForm(initial=services.initial(subject, identity=identity), **options)
    return _form_page(request, form, subject)


def _may_manage(user) -> bool:
    """Smazat a anonymizovat klienta smí jen správce."""
    from apps.core.models import Role

    return user.is_superuser or getattr(user, "role", "") == Role.ADMIN


@login_required
def subject_action(request, pk):
    """Deaktivace, smazání a anonymizace (výmaz osobních údajů) klienta."""
    from django.contrib import messages

    from . import services

    subject = get_object_or_404(Subject.objects.for_user(request.user), pk=pk)
    if request.method != "POST":
        return redirect("subject_edit", pk=pk)
    action = request.POST.get("akce", "")
    if action in ("deaktivovat", "aktivovat"):
        if not _may_edit(request.user):
            messages.error(request, "Klienta deaktivuje laborant nebo správce.")
            return redirect("subject_detail", pk=pk)
        services.set_active(subject, action == "aktivovat")
        record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code,
               akce=action)
        messages.success(request, f"Klient {subject.code} "
                                  + ("je znovu aktivní." if action == "aktivovat" else
                                     "je deaktivovaný – nenabízí se ve výběrech, data zůstala."))
        return redirect("subject_detail", pk=pk)

    if action not in ("smazat", "anonymizovat"):
        return redirect("subject_edit", pk=pk)
    if not _may_manage(request.user):
        messages.error(request, "Smazat nebo anonymizovat klienta smí jen správce.")
        return redirect("subject_edit", pk=pk)
    if request.POST.get("potvrzeni", "").strip().upper() != subject.code.upper():
        messages.error(request, f"Pro potvrzení opište kód klienta ({subject.code}).")
        return redirect(reverse("subject_edit", args=[pk]) + "#dalsi-akce")
    code = subject.code
    try:
        if action == "smazat":
            record(request, AuditLog.Action.DELETE, subject, subject_code=code)
            services.delete_subject(subject)
            messages.success(request, f"Klient {code} smazán.")
            return redirect("subject_list")
        done = services.anonymize(subject)
    except services.SubjectError as exc:
        messages.error(request, str(exc))
        return redirect("subject_edit", pk=pk)
    record(request, AuditLog.Action.DELETE, subject, subject_code=code, anonymizace=done)
    messages.success(request, f"Osobní údaje klienta {code} vymazány"
                              + (f" ({', '.join(done)})" if done else "")
                              + ". Měření a zprávy zůstaly pod kódem.")
    return redirect("subject_detail", pk=pk)


def _with_coach_label(obj):
    user = obj.coach if hasattr(obj, "coach") else obj
    obj.trener = accounts.coach_label(user)
    return obj


@login_required
def subject_invite(request, pk):
    """Pozvánka k účtu klienta nebo zákonného zástupce – odkaz a QR k předání."""
    subject = get_object_or_404(Subject.objects.for_user(request.user), pk=pk)
    if request.method != "POST" or not _may_edit(request.user):
        return redirect("subject_detail", pk=pk)
    kind = request.POST.get("druh")
    if kind not in AccountInvitation.Kind.values:
        return redirect("subject_detail", pk=pk)
    invitation = accounts.create_invitation(subject, kind, user=request.user)
    record(request, AuditLog.Action.CREATE, invitation, subject_code=subject.code, druh=kind)
    return redirect("subject_invitation", pk=pk, inv_pk=invitation.pk)


@login_required
def subject_baseline(request, pk):
    """
    Výchozí měření klienta: zvolený testovací den s hodnotami, nebo zrušit.
    Další měření se s ním srovnávají proti MDC (zpráva, dlaždice, grafy, týmový
    přehled, pravidla).
    """
    from django.contrib import messages
    from django.utils.http import url_has_allowed_host_and_scheme

    from apps.analytics import baseline

    subject = get_object_or_404(Subject.objects.for_user(request.user), pk=pk)
    back = request.POST.get("zpet", "")
    if not back.startswith("/") or not url_has_allowed_host_and_scheme(
            back, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        back = reverse("subject_detail", args=[pk]) + "#vychozi"
    if request.method != "POST" or not _may_edit(request.user):
        return redirect(back)
    if request.POST.get("akce") == "zrusit":
        baseline.set_baseline(subject, None)
        record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code,
               vychozi_mereni=None)
        messages.success(request, "Výchozí měření je zrušené – srovnává se jen s minulým "
                                  "měřením, sezónou a maximem.")
        return redirect(back)
    try:
        day = date.fromisoformat(request.POST.get("datum", "").strip())
    except ValueError:
        day = None
    if day is None or day not in baseline.measured_days(subject):
        messages.error(request, "Výchozím měřením může být jen testovací den, kdy se něco "
                                "naměřilo.")
        return redirect(back)
    baseline.set_baseline(subject, day, request.POST.get("popis", ""))
    record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code,
           vychozi_mereni=day.isoformat())
    messages.success(request, f"Nastaveno: {baseline.describe(subject)}. Další měření se s ním "
                              "srovnávají proti MDC.")
    return redirect(back)


@login_required
def subject_retest(request, pk):
    """Plán opakování u klienta: podle balíčku, vlastní interval, konkrétní termín; připomínka hned."""
    from django.contrib import messages

    subject = get_object_or_404(Subject.objects.for_user(request.user), pk=pk)
    back = reverse("subject_detail", args=[pk]) + "#plan"
    if request.method != "POST" or not _may_edit(request.user):
        return redirect(back)
    if request.POST.get("akce") == "pripomenout":
        plan = retest.plan_for(subject)
        if plan.due is None:
            messages.error(request, "Bez termínu dalšího měření není co připomínat – nastavte "
                                    "interval u balíčku pro sport, nebo plán u klienta.")
            return redirect(back)
        link = retest.booking_link(request.build_absolute_uri("/"))
        sent = retest.remind(plan, user=request.user, booking_url=link, manual=True)
        if sent is not None:
            record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code,
                   akce="pripominka_mereni")
            messages.success(request, f"Připomínka dalšího měření odešla ({sent.recipients} "
                                      f"{'adresa' if sent.recipients == 1 else 'adresy'}).")
        elif not settings.EMAIL_HOST:
            messages.error(request, "Poštovní server není nastavený (EMAIL_HOST v .env) – "
                                    "připomínku předejte sami.")
        else:
            messages.error(request, "Klient nemá uložený e‑mail ani zástupce s účtem; "
                                    "doplňte kontakt v Upravit údaje.")
        return redirect(back)
    mode = request.POST.get("rezim", "baterie")
    try:
        if mode == "vlastni":
            weeks = int(request.POST.get("tydny", "").strip() or 0)
            if not 1 <= weeks <= 104:
                raise ValueError
            subject.retest_weeks, subject.next_test_date = weeks, None
        elif mode == "datum":
            day = date.fromisoformat(request.POST.get("datum", "").strip())
            if day < timezone.localdate():
                messages.error(request, "Termín dalšího měření je v minulosti. Plán se nezměnil.")
                return redirect(back)
            subject.next_test_date = day
        else:
            subject.retest_weeks, subject.next_test_date = None, None
    except ValueError:
        messages.error(request, "Interval zadejte v týdnech (1 až 104), termín jako datum. "
                                "Plán se nezměnil.")
        return redirect(back)
    subject.save(update_fields=["retest_weeks", "next_test_date", "updated_at"])
    record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code, plan=mode)
    messages.success(request, "Plán opakování je uložený. " + retest.plan_for(subject).text())
    return redirect(back)


@login_required
def subject_goal(request, pk):
    """Nový cíl klíčového ukazatele: cílová hodnota, dokdy, poznámka."""
    from django.contrib import messages

    subject = get_object_or_404(Subject.objects.for_user(request.user), pk=pk)
    back = reverse("subject_detail", args=[pk]) + "#cile"
    if request.method != "POST" or not _may_edit(request.user):
        return redirect(back)
    choices = {m.pk: m for m in goals.metric_choices(subject)}
    try:
        metric = choices[int(request.POST.get("metrika", ""))]
        target = float(request.POST.get("cil", "").strip().replace(",", ".").replace(" ", ""))
        if not isfinite(target):
            raise ValueError
        raw = request.POST.get("do", "").strip()
        due = date.fromisoformat(raw) if raw else None
    except (KeyError, ValueError):
        messages.error(request, "Vyberte klíčový ukazatel a zadejte cílovou hodnotu jako číslo "
                                "(dokdy jako datum).")
        return redirect(back)
    if due is not None and due < timezone.localdate():
        messages.error(request, "Termín cíle je v minulosti. Vyberte den, dokdy se má splnit.")
        return redirect(back)
    if not metric.is_plausible(target):
        messages.error(request, f"Cíl {target:g} je mimo obvyklé rozmezí ukazatele {metric.name}.")
        return redirect(back)
    if Goal.objects.filter(subject=subject, metric=metric, is_active=True).exists():
        messages.error(request, f"Ukazatel {metric.name} už cíl má – nejdřív ho zrušte.")
        return redirect(back)
    goal = goals.create(subject, metric, target, due_date=due,
                        note=request.POST.get("poznamka", "").strip(), user=request.user)
    record(request, AuditLog.Action.CREATE, goal, subject_code=subject.code, ukazatel=metric.code,
           cil=target)
    progress = goals.Progress(goal, goals.series_for(subject, metric))
    messages.success(request, f"Cíl uložen: {metric.name} {progress.target_txt}. {progress.text()}")
    return redirect(back)


@login_required
def subject_goal_delete(request, pk, gpk):
    """Zrušení cíle – zůstane v databázi jako neplatný, kvůli historii."""
    from django.contrib import messages

    subject = get_object_or_404(Subject.objects.for_user(request.user), pk=pk)
    back = reverse("subject_detail", args=[pk]) + "#cile"
    if request.method == "POST" and _may_edit(request.user):
        goal = get_object_or_404(Goal, pk=gpk, subject=subject)
        goal.is_active = False
        goal.save(update_fields=["is_active", "updated_at"])
        record(request, AuditLog.Action.DELETE, goal, subject_code=subject.code)
        messages.success(request, f"Cíl {goal.metric.name} zrušen.")
    return redirect(back)


@login_required
def subject_account_remove(request, pk):
    """Odpojí účet klienta nebo zákonného zástupce (např. po dosažení plnoletosti)."""
    from django.contrib import messages

    from apps.core.models import User

    subject = get_object_or_404(Subject.objects.for_user(request.user), pk=pk)
    if request.method != "POST" or not _may_edit(request.user):
        return redirect("subject_detail", pk=pk)
    kind = request.POST.get("druh", "")
    user = User.objects.filter(pk=request.POST.get("uzivatel") or 0).first()
    if user is None:
        messages.error(request, "Takový účet tu není.")
        return redirect(reverse("subject_detail", args=[pk]) + "#ucet")
    try:
        deactivated = accounts.unlink(subject, kind, user)
    except accounts.AccountError as exc:
        messages.error(request, str(exc))
        return redirect(reverse("subject_detail", args=[pk]) + "#ucet")
    record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code,
           akce="odebrat_ucet", druh=kind, ucet=user.get_username())
    messages.success(request, f"Účet {user.get_username()} už k klientovi {subject.code} nepatří"
                     + (" a je vypnutý – nezbyl mu žádný klient." if deactivated else "."))
    return redirect(reverse("subject_detail", args=[pk]) + "#ucet")


@login_required
def subject_invitation(request, pk, inv_pk):
    from django.conf import settings

    from apps.measurements.questionnaires import qr_svg

    subject = get_object_or_404(Subject.objects.for_user(request.user), pk=pk)
    if not _may_edit(request.user):
        return redirect("subject_detail", pk=pk)
    invitation = get_object_or_404(subject.invitations, pk=inv_pk)
    url = request.build_absolute_uri(reverse("portal_register", args=[invitation.token]))
    identity = getattr(subject, "identity", None)
    try:
        email = identity.email if identity is not None else ""
    except Exception:  # bez klíče
        email = ""
    if request.method == "POST" and request.POST.get("akce") == "email":
        from django.contrib import messages

        if accounts.send_invitation(invitation, url):
            messages.success(request, f"Pozvánka odeslána na {email}.")
            record(request, AuditLog.Action.UPDATE, invitation, subject_code=subject.code,
                   odeslano="e-mail")
        else:
            messages.error(request, "Pozvánku se nepodařilo odeslat, poštovní server "
                                    "neodpovídá. Zkuste to později, nebo předejte odkaz či QR kód.")
        return redirect("subject_invitation", pk=pk, inv_pk=inv_pk)
    search.label([subject], request.user, subject=lambda s: s)
    return render(request, "subjects/invitation.html", {
        "subject": subject, "invitation": invitation, "url": url, "qr": qr_svg(url),
        "email": email, "can_email": bool(settings.EMAIL_HOST and email),
    })


@login_required
def subject_sharing(request, pk):
    """Laboratoř požádá o sdílení s trenérem; platit začne, až ho klient potvrdí v účtu."""
    from django.contrib import messages

    subject = get_object_or_404(Subject.objects.for_user(request.user), pk=pk)
    if request.method == "POST" and _may_edit(request.user):
        coach = accounts.coaches(subject.organization).filter(
            pk=request.POST.get("trener") or 0).first()
        if coach is None:
            messages.error(request, "Vyberte trenéra ze seznamu.")
        else:
            sharing = accounts.request_sharing(subject, coach, by=request.user)
            record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code,
                   sdileni="zadost", trener=coach.get_username())
            if sharing.status == sharing.Status.ACTIVE:
                messages.info(request, "Sdílení s tímto trenérem už je aktivní.")
            else:
                messages.success(request, f"Žádost o sdílení s trenérem "
                                          f"{accounts.coach_label(coach)} čeká na potvrzení "
                                          f"klienta v jeho účtu.")
    return redirect(f"{reverse('subject_detail', args=[pk])}#ucet")
