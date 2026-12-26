from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin

from apps.core.audit import record
from apps.core.models import AuditLog
from apps.subjects.models import Consent

from . import adjust, llm, notify, services
from .models import Audience, Report, ReportDelivery


@login_required
def report_period_create(request, subject_pk):
    """Souhrn za období z karty klienta: od, do. Komu půjde, se zaškrtne na stránce zprávy."""
    from datetime import date

    from apps.subjects.models import Subject

    from . import period
    from .ai_models import is_offered

    subject = get_object_or_404(Subject.objects.for_user(request.user), pk=subject_pk)
    back = reverse("subject_detail", args=[subject.pk]) + "#zpravy"
    if request.method != "POST":
        return redirect(back)
    try:
        date_from = date.fromisoformat(request.POST.get("od", "").strip())
        date_to = date.fromisoformat(request.POST.get("do", "").strip())
    except ValueError:
        messages.error(request, "Zadejte období jako dvě data (od – do).")
        return redirect(back)
    model = request.POST.get("model", "").strip()
    try:
        report = period.build_draft(subject, date_from=date_from, date_to=date_to,
                                    user=request.user, audience=request.POST.get("pro") or None,
                                    model=model if model and is_offered(model) else None)
    except services.ReportError as exc:
        messages.error(request, str(exc))
        return redirect(back)
    record(request, AuditLog.Action.CREATE, report, subject_code=subject.code,
           obdobi=f"{date_from}–{date_to}")
    return redirect("report_detail", pk=report.pk)


@login_required
def report_detail(request, pk):
    """Stránka zprávy: rozepsaná = tři otázky (edit_views), vydaná = co kdo dostal."""
    report = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if report.is_editable:
        from . import edit_views

        try:
            return edit_views.edit(request, report)
        except Exception as exc:  # genetická zpráva bez klíče nebo vzorku – stránka musí říct proč
            from apps.genetics.report import GeneticsReportError

            if not isinstance(exc, GeneticsReportError):
                raise
            messages.error(request, str(exc))
            return redirect("genetics_subject", pk=report.subject_id)
    return _released(request, report)


def _released(request, report):
    """Vydaná zpráva: komu šla, PDF a předání, oprava; podrobnosti až po rozkliknutí."""
    from apps.core import access
    from apps.subjects.search import label

    from . import blocks, edits, readers

    record(request, AuditLog.Action.VIEW, report, subject_code=report.subject.code)
    family = [report, *readers.same_source(report).filter(
        status__in=(Report.Status.RELEASED, Report.Status.WITHDRAWN)).select_related("opened_by")]
    order = [a.value for a in readers.ORDER]
    family.sort(key=lambda r: (order.index(r.audience), -r.version, -r.pk))
    label(family, request.user)
    draft = next(iter(readers.other_drafts(report)), None)
    newer = report.superseded_by.exclude(status=Report.Status.DRAFT).order_by("-pk").first()
    return render(request, "reports/report_released.html", {
        "report": report, "subject": report.subject, "session": report.session,
        "family": family, "draft": draft, "newer": newer,
        "may_open": services.may_open(report, request.user),
        "may_release": access.can(request.user, "reports_release"),
        "may_draft": access.can(request.user, "reports_draft"),
        "has_consent": Consent.has(report.subject, Consent.Scope.REPORT_HANDOVER),
        "channels": ReportDelivery.Channel.choices, "notice": notify.notice(report),
        "may_notify": access.can(request.user, "reports_release") and notify.can_notify(report),
        "adjustments": [] if report.is_genetic else adjust.overview(report),
        # že část skryl člověk na stránce zprávy, je zřejmé; důvod ukázat jen vlastní (starší zprávy)
        "hidden_parts": [] if report.is_genetic else [
            {**part, "duvod": "" if part["duvod"] == edits.REASON else part["duvod"]}
            for part in blocks.hidden_with_reason(report)],
        "composition_text": ("" if report.is_genetic else blocks.summary_text(
            blocks.composition_of(report))),
        "live_version": bool(report.rendered_web) and not report.is_genetic
        and report.audience != Audience.CLINICIAN,
        "ratings": Report.Rating.choices, "can_manage_ai": can_manage_ai(request.user),
        "history": report.model_trials.order_by("-created_at")[:6]})


@login_required
def report_moved(request, pk):
    """Dřívější stránky Části zprávy a Upravit část: dnes se klikne přímo ve zprávě."""
    return redirect("report_detail", pk=pk)


def _name_blocked(request, report):
    """Zprávu se jménem klienta neotevře role, která jméno vidět nesmí."""
    if services.may_open(report, request.user):
        return None
    messages.warning(request, f"Zpráva {report.report_number} obsahuje jméno klienta – "
                              "otevřít ji může jen správce nebo laborant.")
    return redirect("report_detail", pk=report.pk)


@login_required
@xframe_options_sameorigin          # náhled vedle formuláře (iframe na téže adrese)
def report_preview(request, pk):
    """
    Náhled přesně toho, co čtenář dostane (``pro`` = čtenář rozepsané zprávy). Na stránce
    zprávy se do něj dá klikat (``upravy``), nikdy v tisku, ve vydané zprávě ani v portálu.
    """
    from . import readers, web

    report = saved = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if request.GET.get("pro") in Audience.values:
        report = readers.variant(saved, request.GET["pro"])       # neuložená kopie
    if blocked := _name_blocked(request, saved):
        return blocked
    _viewed(request, saved)
    editing = may_click(request, report)
    if (request.GET.get("zive") and not report.is_genetic
            and (report.rendered_web or report.is_editable)):
        # živá verze, jak ji uvidí klient nebo trenér v portálu (vydaná = zmrazená;
        # zpráva vydaná dřív bez živé verze se z dnešních dat nepřepočítá – tisková podoba)
        shown = report.rendered_web or web.draw(report, services.report_context(report),
                                                editing=editing).html
        return live_frame(request, report, shown, editing=editing)
    if editing:
        return HttpResponse(clickable_print(
            services.draw(report, services.report_context(report), editing=True).html))
    html = services.render_html(report)
    if request.GET.get("okno"):
        # celá zpráva v samostatném okně: lišta Zpět a tisk – z prohlížeče jde zprávu
        # vytisknout nebo uložit jako PDF i tam, kde se PDF nevyrábí
        html = services.screen_html(html, back_url=reverse("report_detail", args=[pk]),
                                    back_label="Zpět na stránku zprávy")
    return HttpResponse(html)


def may_click(request, report) -> bool:
    """Úpravy kliknutím jen u rozepsané zprávy a jen s právem zprávy připravovat."""
    from apps.core import access

    return bool(request.GET.get("upravy") and report.is_editable
                and not getattr(report, "is_genetic", False)
                and access.can(request.user, "reports_draft"))


def live_frame(request, report, html: str, *, editing: bool = False):
    """Jen zpráva sama, bez nabídky a tlačítek aplikace – ukazuje se v rámečku na stránce."""
    from django.utils.safestring import mark_safe

    return render(request, "reports/web_frame.html", {
        "report": report, "obsah": mark_safe(html), "upravy": editing})  # noqa: S308 – naše


def clickable_print(html: str) -> str:
    """Tisková podoba k úpravám: přidá styl okének (na papír ani do PDF se nedostane)."""
    from apps.core.templatetags.ui import static_v

    style = f'<link rel="stylesheet" href="{static_v("css/zprava-uprava.css")}">'
    return html.replace("</head>", style + "</head>", 1).replace(
        "<body>", '<body class="u-tisk">', 1)


def _viewed(request, report) -> None:
    """Zápis o prohlédnutí. Náhled se po každé úpravě obnovuje sám – znovu se nezapisuje."""
    if request.GET.get("obnova") and AuditLog.objects.filter(
            user=request.user, action=AuditLog.Action.VIEW, object_type="Report",
            object_id=str(report.pk),
            timestamp__gte=timezone.now() - timedelta(hours=12)).exists():
        return
    record(request, AuditLog.Action.VIEW, report, subject_code=report.subject.code)


@login_required
def report_notify(request, pk):
    """Upozornění e‑mailem znovu – třeba až klient dostane účet, nebo trenér sdílení."""
    report = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if request.method != "POST":
        return redirect("report_detail", pk=pk)
    if report.status != Report.Status.RELEASED or report.audience == Audience.CLINICIAN:
        messages.error(request, "Upozornit jde jen u vydané zprávy pro klienta nebo trenéra.")
        return redirect("report_detail", pk=pk)
    sent = notify.notify_released(report, base_url=request.build_absolute_uri("/"))
    if sent:
        record(request, AuditLog.Action.UPDATE, report, subject_code=report.subject.code,
               upozorneni=sent)
        messages.success(request, f"Upozornění odešlo ({sent} "
                                  f"{'adresa' if sent == 1 else 'adresy' if sent < 5 else 'adres'}).")
    else:
        messages.error(request, notify.notice(report))
    return redirect("report_detail", pk=pk)


@login_required
def report_deliver(request, pk):
    report = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if request.method != "POST":
        return redirect("report_detail", pk=pk)
    try:
        delivery = services.deliver(
            report, recipient=request.POST.get("recipient", "").strip(),
            channel=request.POST.get("channel", ReportDelivery.Channel.SECURE_LINK),
            user=request.user, note=request.POST.get("note", ""),
        )
    except services.ReportError as exc:
        messages.error(request, str(exc))
        return redirect("report_detail", pk=pk)

    record(request, AuditLog.Action.EXPORT, report, subject_code=report.subject.code,
           prijemce=delivery.recipient)
    messages.success(request, f"Předání zaznamenáno: {delivery.recipient}.")
    return redirect("report_detail", pk=pk)


@login_required
def report_supersede(request, pk):
    report = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if request.method != "POST":
        return redirect("report_detail", pk=pk)
    try:
        new_report = services.supersede(report, user=request.user)
    except services.ReportError as exc:
        messages.error(request, str(exc))
        return redirect("report_detail", pk=pk)

    messages.info(request, f"Vznikla nová verze {new_report.report_number}. "
                           f"Původní zpráva zůstává v dokumentaci příjemce.")
    return redirect("report_detail", pk=new_report.pk)


def _after_delete(request, report) -> str:
    """Kam po smazání konceptu: zpět do seznamu, odkud se mazalo, jinak ke zdroji zprávy."""
    from django.utils.http import url_has_allowed_host_and_scheme

    from apps.core import access

    back = request.POST.get("zpet", "")
    if back.startswith("/") and url_has_allowed_host_and_scheme(back, allowed_hosts=None):
        return back
    if report.supersedes_id:                 # zahozená oprava: zpět na zprávu, která platí dál
        return reverse("report_detail", args=[report.supersedes_id])
    if report.session_id:
        return reverse("session_detail", args=[report.session_id]) + "#zpravy"
    if report.is_genetic and access.can(request.user, "genetics"):
        return reverse("genetics_subject", args=[report.subject_id])
    if report.is_period:
        return reverse("subject_detail", args=[report.subject_id]) + "#zpravy"
    return reverse("report_list")


@login_required
def report_delete(request, pk):
    """Smazání konceptu. Vydanou zprávu nesmaže nikdo – tu lze jen stáhnout z oběhu."""
    from django.db import transaction

    report = get_object_or_404(Report.objects.for_user(request.user).select_related(
        "subject", "session", "organization"), pk=pk)
    if request.method != "POST":
        return redirect("report_detail", pk=pk)
    back = _after_delete(request, report)
    try:
        with transaction.atomic():
            info = services.delete_draft(report, user=request.user)
            record(request, AuditLog.Action.DELETE, report, subject_code=report.subject.code,
                   **info)
    except services.ReportError as exc:
        messages.error(request, str(exc))
        return redirect("report_detail", pk=pk)
    messages.success(request, f"Rozepsaná zpráva {info['cislo']} je smazaná. Číslo se už "
                              "nepoužije.")
    return redirect(back)


@login_required
def report_withdraw(request, pk):
    """Stažení vydané zprávy z oběhu – s důvodem; v laboratoři zůstává v archivu."""
    report = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if request.method != "POST":
        return redirect("report_detail", pk=pk)
    try:
        services.withdraw(report, user=request.user, reason=request.POST.get("duvod", ""))
    except services.ReportError as exc:
        messages.error(request, str(exc))
        return redirect(reverse("report_detail", args=[pk]) + "#stazeni")
    record(request, AuditLog.Action.UPDATE, report, subject_code=report.subject.code,
           akce="stazeni_z_obehu", duvod=report.withdrawn_reason)
    recipients = ", ".join(d.recipient for d in report.deliveries.all())
    messages.success(
        request,
        f"Zpráva {report.report_number} je stažená z oběhu. Klient ani trenér ji v portálu "
        "neuvidí; v laboratoři zůstává v archivu."
        + (f" Už byla předána ({recipients}) – příjemce informujte sami, z jeho dokumentace "
           "ji stažení neodstraní." if recipients else ""))
    return redirect("report_detail", pk=pk)


@login_required
def report_pdf(request, pk):
    report = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if blocked := _name_blocked(request, report):
        return blocked
    if not report.pdf:
        raise Http404("Zpráva nemá vygenerované PDF.")
    record(request, AuditLog.Action.EXPORT, report, subject_code=report.subject.code)
    return HttpResponse(report.pdf.read(), content_type="application/pdf",
                        headers={"Content-Disposition":
                                 f'attachment; filename="{report.report_number}.pdf"'})


def can_manage_ai(user) -> bool:
    """Pokyny pro model a zkušební sadu spravuje správce."""
    from apps.core import access

    return access.manage(user)


@login_required
def report_rate(request, pk):
    """Hodnocení textu od modelu a označení vzoru / zkušební sady."""
    report = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if request.method != "POST":
        return redirect("report_detail", pk=pk)
    try:
        if "hodnoceni" in request.POST:
            services.rate(report, rating=request.POST.get("hodnoceni", ""),
                          note=request.POST.get("poznamka", ""))
            messages.success(request, "Díky – hodnocení pomůže ladit pokyny pro model.")
        if "vzor" in request.POST or "sada" in request.POST:
            if not can_manage_ai(request.user):
                raise services.ReportError("Vzory a zkušební sadu spravuje správce.")
            services.set_flags(
                report,
                example=(request.POST["vzor"] == "1") if "vzor" in request.POST else None,
                test_set=(request.POST["sada"] == "1") if "sada" in request.POST else None)
            messages.success(request, "Uloženo.")
    except services.ReportError as exc:
        messages.error(request, str(exc))
    record(request, AuditLog.Action.UPDATE, report, subject_code=report.subject.code)
    return redirect("report_detail", pk=pk)


@login_required
def ai_settings(request):
    """Umělá inteligence ve zprávách: modely, pokyny, kvalita textů, zkušební sada."""
    from django.conf import settings

    from . import prompts
    from .models import ModelTrial, ReportStyle

    if not can_manage_ai(request.user):
        messages.error(request, "Umělou inteligenci ve zprávách nastavuje správce.")
        return redirect("report_list")
    organization = request.user.organization or getattr(
        Report.objects.for_user(request.user).first(), "organization", None)
    tab = request.GET.get("tab", "modely")

    if request.method == "POST" and request.POST.get("akce", "").startswith("model"):
        _models_post(request)
        return redirect(f"{request.path}?tab=modely")

    if request.method == "POST" and request.POST.get("akce") == "pokyny":
        kind = request.POST.get("kind") or ReportStyle.Kind.SUMMARY
        if kind in ReportStyle.Kind.values and organization is not None:
            text = request.POST.get("instructions", "").replace("\r\n", "\n").strip()
            what = ("Pokyny pro návrh doporučení" if kind == ReportStyle.Kind.RECOMMENDATION
                    else "Pokyny pro text To hlavní")
            if request.POST.get("vychozi") or not text or text == prompts.default_style(kind):
                ReportStyle.objects.filter(organization=organization, kind=kind,
                                           audience=ReportStyle.EVERYONE).delete()
                messages.info(request, f"{what} jsou výchozí.")
            else:
                ReportStyle.objects.update_or_create(
                    organization=organization, audience=ReportStyle.EVERYONE, kind=kind,
                    defaults={"instructions": text, "updated_by": request.user})
                messages.success(request, f"{what} jsou uložené. Platí pro další zprávy.")
        return redirect(f"{request.path}?tab=pokyny#{kind}")

    custom = {(s.audience, s.kind): s
              for s in ReportStyle.objects.filter(organization=organization)}
    styles = [{"kind": kind, "label": kind_label,
               "text": prompts.style_for(organization, kind),
               "custom": custom.get((ReportStyle.EVERYONE, kind))}
              for kind, kind_label in ReportStyle.Kind.choices]
    old_styles = [s for (audience, _), s in sorted(custom.items()) if audience]

    from apps.subjects.search import label as name_label

    test_set = list(Report.objects.for_user(request.user).filter(in_test_set=True)
                    .select_related("subject", "session").order_by("-released_at")[:30])
    name_label(test_set, request.user)
    trials = {}
    for t in ModelTrial.objects.filter(report__in=test_set).order_by("-created_at"):
        trials.setdefault(t.report_id, []).append(t)
    for r in test_set:
        r.trials = trials.get(r.pk, [])[:4]

    from . import ai_models
    from .models import AiModel

    models_available, server_error = [], ""
    if llm.is_enabled():
        try:
            models_available = llm.list_models(timeout=3)
        except llm.LLMError as exc:
            server_error = str(exc)
    saved = {m.name: m for m in AiModel.objects.all()}
    default = ai_models.default_model()
    model_rows = []
    for name in dict.fromkeys([default, *saved, *models_available]):
        row = saved.get(name) or AiModel(name=name, timeout=settings.LLM_TIMEOUT)
        model_rows.append({"m": row, "saved": name in saved, "default": name == default,
                           "on_server": name in models_available})
    from .steps import ai_steps

    stats = services.quality_stats(organization)
    examples = list(Report.objects.for_user(request.user).filter(is_example=True)
                    .select_related("subject__sport").order_by("-released_at")[:30])
    for r in examples:
        r.pouzitelny_vzor = prompts.usable_example(r)
    llm_info = llm.describe()
    steps = ai_steps(llm_enabled=llm.is_enabled(), models_available=models_available,
                     server_error=server_error, styles=styles, examples=examples, stats=stats,
                     test_set=test_set, info=llm_info)
    return render(request, "reports/ai_settings.html", {
        "steps": steps, "tab": tab, "styles": styles, "old_styles": old_styles,
        "llm_info": llm_info,
        "tabs": [("modely", "Modely"), ("pokyny", "Pokyny pro model"),
                 ("kvalita", "Kvalita textů"), ("sada", "Zkušební sada")],
        "model_rows": model_rows, "server_error": server_error,
        "model_choices": ai_models.choices(),
        "ratings_short": [("dobry", "Dobrý"), ("pouzitelny", "Použitelný"),
                          ("prepsano", "Nepoužitelný")], "fixed_rules": prompts.FIXED_RULES,
        "recommendation_rules": prompts.RECOMMENDATION_RULES,
        "stats": stats, "test_set": test_set, "examples": examples,
        "llm_enabled": llm.is_enabled(), "current_model": ai_models.default_model(),
        "models_available": models_available,
    })


@login_required
def ai_try(request, pk):
    """Zkušební text pro jednu zprávu ze zkušební sady (HTMX – vrátí řádek)."""
    report = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if request.method != "POST" or not can_manage_ai(request.user):
        return redirect("report_detail", pk=pk)
    if not llm.is_enabled():
        messages.error(request, "Jazykový model není zapnutý (LLM_ENABLED).")
        return redirect("/zpravy/ai/?tab=sada")
    trial = services.try_model(report, model=request.POST.get("model", "").strip(),
                               user=request.user)
    if request.headers.get("HX-Request"):
        return render(request, "reports/_trial.html", {"t": trial})
    return redirect("/zpravy/ai/?tab=sada")


def _models_post(request):
    """Modely v AI zprávách: uložit čekání a název, nastavit výchozí, přidat, odebrat."""
    from .models import AiModel

    action = request.POST.get("akce")
    name = request.POST.get("name", "").strip().removeprefix("LLM_MODEL=").strip()
    if not name or len(name) > 120:
        messages.error(request, "Zadejte název modelu, jak ho uvádí LM Studio / Ollama.")
        return
    if action == "model_smazat":
        AiModel.objects.filter(name=name).delete()
        messages.info(request, f"Model {name} už se nenabízí.")
        return
    try:
        timeout = max(30, min(3600, int(request.POST.get("timeout") or 300)))
    except ValueError:
        timeout = 300
    row, _ = AiModel.objects.get_or_create(name=name, defaults={"timeout": timeout})
    if action in ("model_ulozit", "model_pridat"):
        row.label = request.POST.get("label", row.label).strip()[:80]
        row.timeout = timeout
        row.is_active = bool(request.POST.get("is_active", "on" if action == "model_pridat" else ""))
    if action == "model_vychozi":
        AiModel.objects.exclude(pk=row.pk).update(is_default=False)
        row.is_default = True
        row.is_active = True
        messages.success(request, f"Nové zprávy bude psát {row.display}.")
    else:
        messages.success(request, f"Model {row.display} uložen.")
    row.save()
