"""
Týmová zpráva pro trenéra v laboratoři: založení z Týmového přehledu (skupina,
trenér, období), stránka zprávy (souhrn, komentář, vydání, stažení, smazání
konceptu), skladatel a náhledy (tisková podoba a živá verze).

Zakládat a upravovat smí, kdo smí tvořit koncepty zpráv; vydat a stáhnout, kdo
smí vydávat zprávy (middleware). Zprávy jsou v rozsahu sportů účtu.
"""

from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.safestring import mark_safe
from django.views.decorators.clickjacking import xframe_options_sameorigin

from apps.core import access
from apps.core.audit import record
from apps.core.models import AuditLog, Role, User

from . import blocks, services, team
from .models import TeamReport


def reports_for(user):
    """Týmové zprávy v rozsahu sportů účtu."""
    from apps.subjects.models import Sport

    return (TeamReport.objects.for_user(user)
            .filter(battery__sport__in=Sport.objects.for_user(user))
            .select_related("coach", "battery__sport"))


def _get(request, pk) -> TeamReport:
    return get_object_or_404(reports_for(request.user), pk=pk)


@login_required
def team_report_create(request):
    """Nový koncept: skupina (balíček pro sport), trenér a období – z Týmového přehledu."""
    from apps.catalog.models import TestBattery
    from apps.subjects.models import Sport

    if request.method != "POST":
        return redirect("team")
    battery = (TestBattery.objects.filter(sport__in=Sport.objects.for_user(request.user),
                                          pk=request.POST.get("baterie") or 0)
               .select_related("sport").first())
    back = reverse("team") + (f"?baterie={battery.pk}" if battery else "")
    coach = User.objects.filter(organization=request.user.organization, role=Role.COACH,
                                is_active=True, pk=request.POST.get("trener") or 0).first()
    date_from = team.parse_day(request.POST.get("od"))
    date_to = team.parse_day(request.POST.get("do"))
    if battery is None or coach is None or date_from is None or date_to is None:
        messages.error(request, "Vyberte skupinu, trenéra a období (od, do).")
        return redirect(back)
    try:
        report = team.build_draft(battery, coach, date_from=date_from, date_to=date_to,
                                  user=request.user)
    except services.ReportError as exc:
        messages.error(request, str(exc))
        return redirect(back)
    record(request, AuditLog.Action.CREATE, report, tymova_zprava=report.report_number,
           skupina=report.group_label, trener=coach.get_username(),
           sportovci=[s.code for s in report.subjects.all()])
    messages.success(request, f"Týmová zpráva {report.report_number} je připravená ke "
                              "kontrole.")
    return redirect("team_report_detail", pk=report.pk)


@login_required
def team_report_detail(request, pk):
    report = _get(request, pk)
    if request.method == "POST":
        return _detail_post(request, report)
    context = team.context(report, viewer=request.user)
    record(request, AuditLog.Action.VIEW, report, tymova_zprava=report.report_number)
    return render(request, "reports/team_detail.html", {
        "report": report, "data": context["data"], "jmena": context["jmena"],
        "coach_name": context["coach_name"],
        "may_draft": access.can(request.user, "reports_draft"),
        "may_release": access.can(request.user, "reports_release"),
        "composition_text": ", ".join(b["typ"].label for b in context["blocks"]
                                      if b["blok"] not in ("tym_hlavicka", "dolozka")),
        "unsupported": (team_unsupported(report, context["data"]) if report.is_editable
                        else []),
    })


def team_unsupported(report, data) -> list[str]:
    from . import narrative

    return narrative.verify_numbers(report.summary, [], team.facts(data))


def _save_texts(request, report) -> list[str]:
    """Uloží oba texty ze stránky; vrací čísla, která v datech zprávy nejsou."""
    if not report.is_editable:
        raise services.ReportError("Vydanou zprávu nelze upravit.")
    summary = request.POST.get("summary", report.summary).replace("\r\n", "\n").strip()
    report.summary_edited = summary != report.summary_generated.strip()
    report.summary = summary
    report.custom_note = (request.POST.get("custom_note", report.custom_note)
                          .replace("\r\n", "\n").strip())
    report.save(update_fields=["summary", "summary_edited", "custom_note", "updated_at"])
    record(request, AuditLog.Action.UPDATE, report, tymova_zprava=report.report_number,
           upraveno="souhrn a komentář")
    return team_unsupported(report, team.current_data(report))


def _detail_post(request, report):
    action = request.POST.get("akce", "")
    url = reverse("team_report_detail", args=[report.pk])
    try:
        if action == "ulozit":
            problems = _save_texts(request, report)
            if problems:
                messages.warning(request, "V textu jsou čísla, která v datech zprávy nejsou: "
                                          f"{', '.join(problems)}. Zkontrolujte je.")
            else:
                messages.success(request, "Uloženo.")
        elif action == "smazat":
            number = report.report_number
            team.delete_draft(report)
            record(request, AuditLog.Action.DELETE, report, tymova_zprava=number)
            messages.success(request, f"Rozepsaná zpráva {number} je smazaná.")
            return redirect("report_list")
        else:
            return redirect(url)
    except services.ReportError as exc:
        messages.error(request, str(exc))
    return redirect(url)


@login_required
def team_report_release(request, pk):
    report = _get(request, pk)
    if request.method != "POST":
        return redirect("team_report_detail", pk=pk)
    try:
        # tlačítko je ve stejném formuláři jako texty – nejdřív se uloží, co je napsané
        if "summary" in request.POST:
            _save_texts(request, report)
        team.release(report, user=request.user)
    except services.ReportError as exc:
        messages.error(request, str(exc))
        return redirect("team_report_detail", pk=pk)
    record(request, AuditLog.Action.UPDATE, report, tymova_zprava=report.report_number,
           vydano=True, sportovci=[s.code for s in report.subjects.all()])
    messages.success(request, f"Týmová zpráva {report.report_number} je vydaná. Trenér ji uvidí "
                              "ve svém účtu.")
    return redirect("team_report_detail", pk=pk)


@login_required
def team_report_withdraw(request, pk):
    report = _get(request, pk)
    if request.method != "POST":
        return redirect("team_report_detail", pk=pk)
    try:
        team.withdraw(report, user=request.user, reason=request.POST.get("duvod", ""))
    except services.ReportError as exc:
        messages.error(request, str(exc))
        return redirect("team_report_detail", pk=pk)
    record(request, AuditLog.Action.UPDATE, report, tymova_zprava=report.report_number,
           stazeno=report.withdrawn_reason)
    messages.success(request, "Zpráva stažena z oběhu – trenér ji v portálu už neuvidí.")
    return redirect("team_report_detail", pk=pk)


@login_required
@xframe_options_sameorigin          # náhled ve skladateli (iframe na téže adrese)
def team_report_preview(request, pk):
    """Tisková podoba (?zive=1 živá verze, jak ji uvidí trenér) – jména podle čtenáře."""
    report = _get(request, pk)
    record(request, AuditLog.Action.VIEW, report, tymova_zprava=report.report_number)
    if request.GET.get("zive"):
        return render(request, "reports/web_frame.html", {
            "report": report,
            "obsah": mark_safe(team.render_web(report, viewer=request.user))})  # noqa: S308
    html = team.render_html(report, viewer=request.user)
    if request.GET.get("okno"):
        # samostatné okno (ne náhled ve skladateli): lišta Zpět a tisk / uložení jako PDF
        html = services.screen_html(html, back_url=reverse("team_report_detail", args=[report.pk]),
                                    back_label="Zpět na stránku zprávy")
    return HttpResponse(html)


@login_required
def team_report_compose(request, pk):
    """Skladba týmové zprávy – stejný skladatel jako u zprávy klienta."""
    from .views import compose_page

    report = _get(request, pk)
    context = team.context(report, viewer=request.user)
    return compose_page(request, report, context, urls={
        "compose": reverse("team_report_compose", args=[report.pk]),
        "detail": reverse("team_report_detail", args=[report.pk]),
        "preview": reverse("team_report_preview", args=[report.pk]),
    }, audit={"tymova_zprava": report.report_number})


def default_period(today=None) -> tuple:
    """Výchozí období nové týmové zprávy: posledních 90 dnů."""
    today = today or timezone.localdate()
    return today - timedelta(days=90), today


def kind_ok(report) -> bool:
    return blocks.report_kind(report) == blocks.TEAM


def coach_view(request, pk):
    """Portál trenéra: vydaná týmová zpráva jen pro adresáta, dokud všichni sdílejí."""
    from apps.portal.views import _live_or_print_html

    report = get_object_or_404(TeamReport.objects.select_related("coach"), pk=pk,
                               coach=request.user, status=TeamReport.Status.RELEASED)
    if not team.coach_may_open(report, request.user):
        raise Http404("Zpráva už není k dispozici – někdo z klientů ve zprávě sdílení "
                      "ukončil. O novou zprávu požádejte laboratoř.")
    if report.opened_at is None:
        TeamReport.objects.filter(pk=report.pk, opened_at__isnull=True).update(
            opened_at=timezone.now())
    record(request, AuditLog.Action.VIEW, report, tymova_zprava=report.report_number)
    return _live_or_print_html(
        request, report,
        live=lambda: team.render_web(report, viewer=request.user),
        printed=lambda: team.render_html(report, viewer=request.user),
        back_url=reverse("coach_home"))
