"""
Portál klienta a zákonného zástupce: vlastní výsledky, zprávy pro
klienta, dotazníky, souhlasy a sdílení s trenérem, kdo se na data díval.

Klient je subjektem údajů – má nárok na všechno o sobě, včetně toho,
kdo si jeho data zobrazil. Laboratoř tu nic nezadává; portál jen čte
a mění souhlasy.
"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.contrib.auth.views import PasswordChangeView
from django.db.models import Count
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone

from apps.analytics import overview, queries
from apps.analytics.compare import has_season, season_phrase
from apps.core import history
from apps.core.audit import record
from apps.core.models import AuditLog, Role
from apps.measurements import questionnaires
from apps.measurements.models import QuestionnaireResponse, TestSession
from apps.reports import body_svg, followup
from apps.reports import notify as report_notify
from apps.reports.models import Audience, Report
from apps.subjects import accounts, goals
from apps.subjects.access import subjects_for
from apps.subjects.models import Sharing
from apps.subjects.search import measured_days

from .forms import RegistrationForm


def _role_required(*roles):
    """Jen účty daných rolí (správce se podívat může)."""
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(request, *args, **kwargs):
            if request.user.role not in roles and not request.user.is_superuser:
                return redirect("dashboard")
            return view(request, *args, **kwargs)
        return wrapper
    return decorator


athlete_required = _role_required(Role.ATHLETE)
coach_required = _role_required(Role.COACH)
portal_required = _role_required(Role.ATHLETE, Role.COACH)


def _subject(request, pk):
    subject = get_object_or_404(subjects_for(request.user), pk=pk)
    subject.jmeno = subject.display_for(request.user)
    return subject


def _subjects(request):
    rows = list(subjects_for(request.user).filter(is_active=True)
                .annotate(**measured_days()).order_by("code"))
    for s in rows:
        s.jmeno = s.display_for(request.user)
        s.cekajici = s.sharings.filter(status=Sharing.Status.REQUESTED).count()
    return rows


@athlete_required
def home(request):
    rows = _subjects(request)
    if len(rows) == 1:
        return redirect("portal_subject", pk=rows[0].pk)
    return render(request, "portal/home.html", {"subjects": rows})


@athlete_required
def consents_home(request):
    rows = _subjects(request)
    if len(rows) == 1:
        return redirect("portal_consents", pk=rows[0].pk)
    return render(request, "portal/home.html", {"subjects": rows, "souhlasy": True})


def _tests_text(sessions) -> list:
    """Testy, které klient absolvoval a mají popis pro klienta (Jak testy probíhají)."""
    protocols = {run.protocol.pk: run.protocol for s in sessions for run in s.protocol_runs.all()}
    return sorted((p for p in protocols.values() if p.athlete_text), key=lambda p: p.name)


@athlete_required
def subject(request, pk):
    subject = _subject(request, pk)
    record(request, AuditLog.Action.VIEW, subject, subject_code=subject.code)
    sessions = list(TestSession.objects.filter(subject=subject)
                    .prefetch_related("protocol_runs__protocol")
                    .annotate(hodnot=Count("protocol_runs__trials__measurements"))
                    .order_by("-date"))
    for s in sessions:
        s.protokoly = sorted({run.protocol.name for run in s.protocol_runs.all()})
    goal_progress = goals.goals_for(subject)
    goals_by_metric = goals.by_metric(goal_progress)
    trends = overview.trend_specs(subject, goals=goals_by_metric)
    reports = (Report.objects.filter(subject=subject, status=Report.Status.RELEASED,
                                     audience=Audience.ATHLETE)
               .select_related("session").order_by("-released_at"))
    today = timezone.localdate()
    from apps.core.steps import next_step

    from .steps import athlete_steps

    today_session = TestSession.objects.filter(subject=subject, date=today).first()
    pending = (subject.sharings.filter(status=Sharing.Status.REQUESTED)
               .select_related("coach"))
    steps = athlete_steps(subject, pending=pending, today_session=today_session,
                          reports=reports, sessions=sessions)
    from apps.booking import services as booking
    from apps.subjects import retest

    return render(request, "portal/subject.html", {
        "steps": steps, "next_step": next_step(steps),
        "subject": subject, "plan": retest.plan_for(subject),
        "booking_url": reverse("booking_form") if booking.enabled() else "",
        "tiles": overview.kpi_tiles(subject, goals=goals_by_metric),
        "goals": goal_progress, "tests": _tests_text(sessions),
        "doporuceni": followup.latest_for_portal(subject, Audience.ATHLETE),
        "season_month": season_phrase(subject.sport, case="v") if subject.sport_id else "",
        "season_shown": has_season(subject.sport),
        "trends": trends,
        "sessions": sessions,
        "reports": reports,
        "today_session": today_session,
        "pending": pending,
        "subjects_count": subjects_for(request.user).count(),
    })


def _released_report(subject, report_pk):
    return get_object_or_404(Report, pk=report_pk, subject=subject,
                             status=Report.Status.RELEASED, audience=Audience.ATHLETE)


def _live_or_print_html(request, report, *, live, printed, back_url, pdf_url=""):
    """Týmová zpráva: živá verze, nebo (?tisk=1) tisková podoba – obě vykreslené až teď
    ze zmrazených dat, se jmény podle toho, kdo čte."""
    from django.utils.safestring import mark_safe

    if request.GET.get("tisk"):
        from apps.reports.services import screen_html

        return HttpResponse(screen_html(printed(), back_url=request.path,
                                        back_label="Zpět na zprávu", pdf_url=pdf_url))
    return render(request, "portal/report_live.html", {
        "report": report, "obsah": mark_safe(live()),  # noqa: S308 – naše šablona
        "back_url": back_url, "pdf_url": pdf_url})


def _live_or_print(request, report, *, back_url, pdf_url):
    """
    Živá verze (telefon, interaktivní grafy) zmrazená při vydání; ``?tisk=1``
    nebo starší zpráva bez živé verze = tisková podoba jako dřív.
    """
    from django.utils.safestring import mark_safe

    from apps.reports.services import render_html, screen_html

    if report.rendered_web and not request.GET.get("tisk"):
        return render(request, "portal/report_live.html", {
            "report": report, "obsah": mark_safe(report.rendered_web),  # noqa: S308 – naše šablona
            "back_url": back_url, "pdf_url": pdf_url})
    # tisková podoba: u zprávy s živou verzí se z ní jde zpět na živou verzi, jinak
    # (genetická zpráva, starší zpráva) rovnou do portálu
    if report.rendered_web:
        back_url, label = request.path, "Zpět na zprávu"
    else:
        label = "Zpět"
    return HttpResponse(screen_html(render_html(report), back_url=back_url, back_label=label,
                                    pdf_url=pdf_url if report.pdf else ""))


@athlete_required
def report(request, pk, report_pk):
    subject = _subject(request, pk)
    report = _released_report(subject, report_pk)
    report_notify.mark_opened(report, request.user)
    record(request, AuditLog.Action.VIEW, report, subject_code=subject.code)
    return _live_or_print(request, report,
                          back_url=reverse("portal_subject", args=[subject.pk]),
                          pdf_url=reverse("portal_report_pdf", args=[subject.pk, report.pk]))


@athlete_required
def report_pdf(request, pk, report_pk):
    subject = _subject(request, pk)
    report = _released_report(subject, report_pk)
    report_notify.mark_opened(report, request.user)
    if not report.pdf:
        raise Http404("Zpráva nemá PDF.")
    record(request, AuditLog.Action.EXPORT, report, subject_code=subject.code)
    return FileResponse(report.pdf.open("rb"), as_attachment=True,
                        filename=f"{report.report_number}.pdf")


@athlete_required
def questionnaire(request, pk):
    """Dotazník (RPE) k dnešnímu měření – stejný formulář jako přes QR."""
    subject = _subject(request, pk)
    session = TestSession.objects.filter(subject=subject, date=timezone.localdate()).first()
    rpe = questionnaires.questionnaire(questionnaires.RPE, subject.organization)
    if session is None or rpe is None:
        messages.info(request, "Dnes nemáte žádné měření, ke kterému by se dotazník vyplňoval.")
        return redirect("portal_subject", pk=pk)
    run = session.protocol_runs.filter(protocol__rpe_after=True).order_by("pk").last()
    return redirect("questionnaire_fill", token=questionnaires.make_token(session, rpe, run))


@athlete_required
def consents(request, pk):
    subject = _subject(request, pk)
    if request.method == "POST":
        _consent_action(request, subject)
        anchor = "#genetika" if request.POST.get("akce", "").startswith("genetika") else ""
        return redirect(reverse("portal_consents", args=[pk]) + anchor)
    sharings = list(subject.sharings.select_related("coach").order_by("-created_at"))
    for s in sharings:
        s.trener = accounts.coach_label(s.coach)
    used = {s.coach_id for s in sharings if s.status in (Sharing.Status.ACTIVE,
                                                        Sharing.Status.REQUESTED)}
    available = [c for c in accounts.coaches(subject.organization) if c.pk not in used]
    for c in available:
        c.label = accounts.coach_label(c)
    audit = list(AuditLog.objects.filter(subject_code=subject.code)
                 .exclude(user=request.user).select_related("user")
                 .order_by("-timestamp")[:40])
    for entry in audit:
        entry.co = history.noun(entry)
    from apps.genetics import clients as genetic_clients
    from apps.genetics import services as genetics

    return render(request, "portal/consents.html", {
        "subject": subject,
        "genetika": genetics.consent_state(subject),
        "genetika_dotaznik": questionnaires.latest(subject, "genetika"),
        "genetika_cile": genetic_clients.goal_options(),
        "genetika_cil": genetic_clients.goal_code(subject),
        "consents": subject.consents.order_by("-granted_on"),
        "sharings": sharings,
        "coaches": available,
        "audit": audit,
        "subjects_count": subjects_for(request.user).count(),
    })


def _consent_action(request, subject):
    action = request.POST.get("akce")
    if action in ("genetika_udelit", "genetika_odvolat"):
        _genetics_consent(request, subject, action)
        return
    if action == "genetika_cil":
        _genetics_goal(request, subject)
        return
    if action == "sdilet":
        coach = accounts.coaches(subject.organization).filter(
            pk=request.POST.get("trener") or 0).first()
        if coach is None:
            messages.error(request, "Vyberte trenéra ze seznamu.")
            return
        accounts.start_sharing(subject, coach, by=request.user)
        record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code,
               sdileni="zapnuto", trener=coach.get_username())
        messages.success(request, f"Výsledky sdílíte s trenérem {accounts.coach_label(coach)}. "
                                  "Kdykoli to tady můžete odvolat.")
        return
    sharing = subject.sharings.filter(pk=request.POST.get("sdileni")).select_related("coach").first()
    if sharing is None:
        return
    label = accounts.coach_label(sharing.coach)
    if action == "potvrdit" and sharing.status == Sharing.Status.REQUESTED:
        accounts.confirm_sharing(sharing, by=request.user)
        messages.success(request, f"Sdílení s trenérem {label} je potvrzené.")
    elif action == "odmitnout" and sharing.status == Sharing.Status.REQUESTED:
        accounts.decline_sharing(sharing, by=request.user)
        messages.info(request, f"Žádost trenéra {label} jste odmítli.")
    elif action == "odvolat" and sharing.status == Sharing.Status.ACTIVE:
        accounts.revoke_sharing(sharing, by=request.user)
        messages.info(request, f"Sdílení s trenérem {label} je odvolané – od teď vaše "
                               "výsledky nevidí.")
    else:
        return
    record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code,
           sdileni=action, trener=sharing.coach.get_username())


@athlete_required
def genetics_questionnaire(request, pk):
    """Celý dotazník genetiky je nepovinný; vyplňuje ho klient sám, jen s platným souhlasem."""
    from apps.genetics import clients as genetic_clients
    from apps.genetics import seed
    from apps.genetics import services as genetics

    subject = _subject(request, pk)
    if not genetics.consent_state(subject).valid:
        messages.warning(request, "Dotazník je k dispozici po udělení souhlasu s genetickými daty.")
        return redirect("portal_consents", pk=pk)
    form = questionnaires.questionnaire(seed.QUESTIONNAIRE_CODE, subject.organization)
    if form is None:
        messages.error(request, "Dotazník zatím není připravený.")
        return redirect("portal_consents", pk=pk)
    previous = questionnaires.latest(subject, seed.QUESTIONNAIRE_CODE)
    if request.method == "POST":
        values = questionnaires.parse_answers(form, request.POST)
        response = questionnaires.save_standalone(
            subject, form, values, source=QuestionnaireResponse.Source.SUBJECT)
        genetic_clients.goal_from(response)
        record(request, AuditLog.Action.UPDATE, response, subject_code=subject.code,
               dotaznik=form.code)
        messages.success(request, "Děkujeme, dotazník je uložený.")
        return redirect("portal_consents", pk=pk)
    return render(request, "measurements/questionnaire_form.html", {
        "questionnaire": form, "subject": subject, "previous": previous, "optional": True,
        "sections": questionnaires.sections(form, previous),
        "back_url": reverse("portal_consents", args=[subject.pk]),
        "back_label": "Souhlasy a sdílení",
        "subjects_count": subjects_for(request.user).count(),
    })


def _genetics_goal(request, subject):
    """Hlavní cíl – jediná otázka, kterou genetická zpráva od klienta potřebuje."""
    from apps.genetics import clients as genetic_clients
    from apps.genetics import services as genetics

    if not genetics.consent_state(subject).valid:
        messages.warning(request, "Cíl jde zapsat až po udělení souhlasu s genetickými daty.")
        return
    try:
        genetic_clients.set_goal(subject, request.POST.get("cil", ""), by=request.user)
    except ValueError as exc:
        messages.error(request, str(exc))
        return
    record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code, genetika="cil")
    messages.success(request, "Děkujeme, váš cíl je zapsaný. Zpráva podle něj navrhne, co má "
                              "smysl doměřit.")


def _genetics_consent(request, subject, action):
    """Souhlas s genetikou dává a odvolává klient sám – jen dospělý."""
    from apps.genetics import services as genetics

    try:
        if action == "genetika_udelit":
            genetics.grant_consent(subject, by=request.user, note="uděleno v účtu klienta")
            messages.success(request, "Souhlas s genetickými daty je udělený. Kdykoli ho tady "
                                      "můžete odvolat, uložené výsledky se pak smažou.")
        else:
            genetics.revoke_consent(subject, by=request.user)
            messages.info(request, "Souhlas je odvolaný a uložené genotypy jsou smazané. "
                                   "Už vydané zprávy zůstávají.")
    except ValueError as exc:
        messages.error(request, str(exc))
        return
    record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code,
           souhlas="genetika", akce=action)


# v relaci: přihlášení odkazem z e‑mailu – typicky po zapomenutém hesle
LINK_LOGIN = "prihlaseni_odkazem"


class AccountView(PasswordChangeView):
    template_name = "portal/account.html"
    success_url = reverse_lazy("portal_account")
    form_class = PasswordChangeForm

    def get_form_class(self):
        # Po přihlášení odkazem z e‑mailu se staré heslo nevyžaduje: odkaz dokládá, že e‑mail
        # patří majiteli účtu, stejně jako u běžné obnovy hesla. Jinak staré heslo a nové.
        return SetPasswordForm if self.request.session.get(LINK_LOGIN) else PasswordChangeForm

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        for field in form.fields.values():
            field.widget.attrs["class"] = "input mt-1"
        return form

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs),
                "bez_stareho": bool(self.request.session.get(LINK_LOGIN))}

    def form_valid(self, form):
        response = super().form_valid(form)
        self.request.session.pop(LINK_LOGIN, None)       # příště už se starým heslem
        messages.success(self.request, "Heslo je změněné.")
        return response


account = portal_required(AccountView.as_view())


# --- trenér ------------------------------------------------------------------

def _coach_subject(request, pk):
    subject = get_object_or_404(subjects_for(request.user).filter(is_active=True), pk=pk)
    subject.jmeno = subject.display_for(request.user)
    return subject


@coach_required
def coach_home(request):
    """Moji klienti: jen ti, kdo sdílení potvrdili. Žádost o další podle kódu."""
    from apps.analytics.team import columns_for, team_table
    from apps.measurements.planning import battery_for

    if request.method == "POST":
        _coach_request(request)
        return redirect("coach_home")

    rows = list(subjects_for(request.user).filter(is_active=True)
                .annotate(**measured_days()).order_by("code"))
    from apps.subjects import retest

    plans = {p.subject.pk: p for p in retest.plans_for(rows)}
    for s in rows:
        s.jmeno = s.display_for(request.user)
        s.plan = plans.get(s.pk)
    rows.sort(key=lambda s: s.jmeno.lower())
    pending = (Sharing.objects.filter(coach=request.user, status=Sharing.Status.REQUESTED)
               .select_related("subject").order_by("-created_at"))

    # Týmový přehled po balíčcích: klienti téhož sportu vedle sebe.
    tables = []
    by_battery = {}
    for s in rows:
        battery = battery_for(s)
        if battery is not None:
            by_battery.setdefault(battery.pk, (battery, []))[1].append(s)
    for battery, members in by_battery.values():
        columns = columns_for(battery.protocols())
        if columns:
            table = team_table(members, columns, today=timezone.localdate())
            tables.append({"battery": battery, "columns": columns, "rows": table["rows"],
                           "summary": list(zip(columns, table["summary"], strict=True))})
    from apps.core.steps import next_step

    from .steps import coach_steps

    steps = coach_steps(rows, pending, tables)
    from apps.reports import team as team_reports
    from apps.reports.models import TeamReport

    team_list = [r for r in TeamReport.objects.filter(coach=request.user,
                                                      status=TeamReport.Status.RELEASED)
                 .order_by("-released_at")[:12]
                 if team_reports.coach_may_open(r, request.user)]
    return render(request, "portal/coach_home.html", {
        "subjects": rows, "pending": pending, "tables": tables,
        "steps": steps, "next_step": next_step(steps), "team_reports": team_list,
    })


def _coach_request(request):
    from apps.subjects.models import Subject

    code = (request.POST.get("kod") or "").strip().upper()
    subject = Subject.objects.filter(organization=request.user.organization, code=code,
                                     is_active=True).first()
    if subject is None:
        messages.error(request, f"Klient s kódem „{code}“ tu není. Kód má na své QR kartě "
                                "a ve svém účtu.")
        return
    sharing = accounts.request_sharing(subject, request.user, by=request.user)
    record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code,
           sdileni="zadost-trener")
    if sharing.status == Sharing.Status.ACTIVE:
        messages.info(request, f"Klient {code} s vámi výsledky už sdílí.")
    else:
        messages.success(request, f"Žádost odeslána. Klient {code} ji uvidí ve svém účtu; "
                                  "výsledky uvidíte, až ji potvrdí.")


@coach_required
def coach_subject(request, pk):
    subject = _coach_subject(request, pk)
    record(request, AuditLog.Action.VIEW, subject, subject_code=subject.code)
    sessions = list(TestSession.objects.filter(subject=subject)
                    .prefetch_related("protocol_runs__protocol")
                    .annotate(hodnot=Count("protocol_runs__trials__measurements"))
                    .order_by("-date"))
    for s in sessions:
        s.protokoly = sorted({run.protocol.name for run in s.protocol_runs.all()})
    goal_progress = goals.goals_for(subject)
    goals_by_metric = goals.by_metric(goal_progress)
    trends = overview.trend_specs(subject, goals=goals_by_metric)
    posledni, asymetrie = queries.latest_asymmetries(subject)
    reports = (Report.objects.filter(subject=subject, status=Report.Status.RELEASED,
                                     audience=Audience.COACH)
               .select_related("session").order_by("-released_at"))
    sharing = Sharing.objects.filter(subject=subject, coach=request.user).first()
    return render(request, "portal/coach_subject.html", {
        "subject": subject, "tiles": overview.kpi_tiles(subject, goals=goals_by_metric),
        "goals": goal_progress, "tests": _tests_text(sessions),
        "doporuceni": followup.latest_for_portal(subject, Audience.COACH),
        "season_month": season_phrase(subject.sport, case="v") if subject.sport_id else "",
        "season_shown": has_season(subject.sport),
        "trends": trends,
        "sessions": sessions, "reports": reports, "asymetrie": asymetrie,
        "asymetrie_session": posledni, "sharing": sharing,
        # postava bez omezení zátěže – sdílení s trenérem se týká výsledků, ne zdraví
        "postava": body_svg.figure(subject),
    })


def _coach_report(subject, report_pk):
    return get_object_or_404(Report, pk=report_pk, subject=subject,
                             status=Report.Status.RELEASED, audience=Audience.COACH)


@coach_required
def coach_report(request, pk, report_pk):
    subject = _coach_subject(request, pk)
    report = _coach_report(subject, report_pk)
    report_notify.mark_opened(report, request.user)
    record(request, AuditLog.Action.VIEW, report, subject_code=subject.code)
    return _live_or_print(request, report,
                          back_url=reverse("coach_subject", args=[subject.pk]),
                          pdf_url=reverse("coach_report_pdf", args=[subject.pk, report.pk]))


@coach_required
def coach_team_report(request, pk):
    """Týmová zpráva pro trenéra – jen adresát, jen vydaná, jen dokud všichni sdílejí."""
    from apps.reports import team_views

    return team_views.coach_view(request, pk)


@coach_required
def coach_report_pdf(request, pk, report_pk):
    subject = _coach_subject(request, pk)
    report = _coach_report(subject, report_pk)
    report_notify.mark_opened(report, request.user)
    if not report.pdf:
        raise Http404("Zpráva nemá PDF.")
    record(request, AuditLog.Action.EXPORT, report, subject_code=subject.code)
    return FileResponse(report.pdf.open("rb"), as_attachment=True,
                        filename=f"{report.report_number}.pdf")


def register(request, token):
    """
    Založení účtu z pozvánky (odkaz nebo QR od laboratoře). Přihlášený
    účet klienta pozvánku jen přijme – rodič tak přidá druhé dítě.
    """
    invitation = accounts.valid_invitation(token)
    if invitation is None:
        return render(request, "portal/register.html", {"invalid": True}, status=410)

    if request.user.is_authenticated:
        if request.user.role != Role.ATHLETE:
            messages.warning(request, "Pozvánka je pro účet klienta. Odhlaste se "
                                      "z pracovního účtu a otevřete ji znovu.")
            return redirect("dashboard")
        if request.method == "POST" and request.POST.get("akce") == "prijmout":
            try:
                subject = accounts.accept_invitation(invitation, request.user)
            except accounts.AccountError as exc:
                messages.error(request, str(exc))
                return redirect("portal_home")
            messages.success(request, f"Klient {subject.code} je připojený k vašemu účtu.")
            return redirect("portal_subject", pk=subject.pk)
        return render(request, "portal/register.html", {"invitation": invitation,
                                                        "attach": True})

    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            user = accounts.register(invitation, email=form.cleaned_data["email"],
                                     password=form.cleaned_data["password1"])
        except accounts.AccountError as exc:
            form.add_error("email", str(exc))
        else:
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            messages.success(request, "Účet je založený. Vítejte.")
            return redirect("portal_home")
    return render(request, "portal/register.html", {"invitation": invitation, "form": form})


def portal_home_url(user) -> str:
    """Kam patří účet po přihlášení."""
    if user.role == Role.ATHLETE:
        return reverse("portal_home")
    if user.role == Role.COACH:
        return reverse("coach_home")
    return reverse("dashboard")


# --- přihlášení odkazem na e‑mail ------------------------------------------------

LINK_REQUESTS_PER_HOUR = 5


def email_link_request(request):
    """
    Druhá cesta k účtu: klient nebo rodič zadá e‑mail. Má‑li účet, dostane
    odkaz pro přihlášení; má‑li laboratoř jen jeho kontakt, dostane pozvánku.
    Odpověď je vždy stejná, aby nešlo zkoušet, které adresy laboratoř zná.
    """
    from django.conf import settings
    from django.core.cache import cache

    enabled = bool(settings.EMAIL_HOST)
    sent = False
    if request.method == "POST" and enabled:
        key = f"odkaz:{request.META.get('REMOTE_ADDR', '')}"
        if cache.get(key, 0) >= LINK_REQUESTS_PER_HOUR:
            messages.error(request, "Příliš mnoho pokusů. Zkuste to za hodinu, nebo "
                                    "požádejte laboratoř o pozvánku.")
            return redirect("email_link_request")
        cache.set(key, cache.get(key, 0) + 1, 60 * 60)
        email = (request.POST.get("email") or "").strip().lower()
        if email:
            accounts.send_email_link(
                email,
                login_url=lambda t: request.build_absolute_uri(reverse("email_link", args=[t])),
                register_url=lambda t: request.build_absolute_uri(
                    reverse("portal_register", args=[t])))
            sent = True
    return render(request, "registration/odkaz.html", {"enabled": enabled, "sent": sent})


def email_link(request, token):
    user = accounts.user_from_login_link(token)
    if user is None:
        return render(request, "registration/odkaz.html", {"invalid": True}, status=410)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    request.session[LINK_LOGIN] = True
    messages.info(request, "Jste přihlášeni odkazem z e‑mailu. Zapomněli jste heslo? Na stránce "
                           "Účet si teď nastavíte nové – staré k tomu nepotřebujete.")
    return redirect("portal_home")
