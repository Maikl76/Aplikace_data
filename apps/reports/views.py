from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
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

    from . import blocks, readers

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
        "hidden_parts": [] if report.is_genetic else blocks.hidden_with_reason(report),
        "composition_text": ("" if report.is_genetic else blocks.summary_text(
            blocks.composition_of(report))),
        "live_version": bool(report.rendered_web) and not report.is_genetic
        and report.audience != Audience.CLINICIAN,
        "ratings": Report.Rating.choices, "can_manage_ai": can_manage_ai(request.user),
        "history": report.model_trials.order_by("-created_at")[:6]})


EDITED = "(upraveno u zprávy)"


def _compose_rows(composition, context, *, report, missing=()):
    """Řádky skladatele: blok, zapnutí, volby s hodnotami, jestli chce důvod a jestli má obsah."""
    from . import block_data, blocks

    missing_ids = {e["id"] for e in missing}
    choices = None
    rows = []
    for entry in composition:
        block = blocks.BLOCKS[entry["blok"]]
        content = bool(blocks.block_content(entry, report, context))
        if block.key == "vlastni_graf" and choices is None:
            choices = block_data.metric_choices(report)
        rows.append({**entry, "typ": block,
                     "options": [(o, entry["volby"].get(o.key, o.default)) for o in block.options],
                     "needs_reason": block.mandatory == blocks.WITH_REASON,
                     "has_content": content,
                     "note": "" if content else blocks.EMPTY_NOTES.get(block.key, ""),
                     "metric_choices": choices if block.key == "vlastni_graf" else (),
                     "missing": entry["id"] in missing_ids})
    return rows


@login_required
def report_compose(request, pk):
    """
    Skladba zprávy: které bloky, v jakém pořadí a s jakými volbami. Vlevo bloky,
    vpravo náhled. Hlavička a doložka jsou vždy; nálezy a doporučení z pravidel
    jde skrýt jen s důvodem, který zůstane ve skladbě a v auditu.
    """
    from . import readers

    draft = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if draft.is_genetic:
        messages.info(request, "Genetická zpráva má pevnou podobu ze schválených karet.")
        return redirect("report_detail", pk=pk)
    # skladba pro dalšího čtenáře téhož konceptu (?pro=trener) – jinak pro hlavního
    audience = request.GET.get("pro") if request.GET.get("pro") in Audience.values else ""
    report = readers.variant(draft, audience) if audience else draft
    other = f"?pro={audience}" if report is not draft else ""
    urls = {
        "compose": reverse("report_compose", args=[pk]) + other,
        "detail": reverse("report_detail", args=[pk]),
        "preview": reverse("report_preview", args=[pk]) + other,
        "readers": [(a.value, a.label, f"?pro={a.value}", a.value == report.audience)
                    for a in readers.ORDER] if draft.is_editable else [],
    }
    if report is draft and _may_adjust(request, draft):
        # náhled vpravo v režimu úprav: u částí zprávy odkazy „upravit“ (jen tady)
        urls["preview_edit"] = urls["preview"] + "?upravy=1"
    return compose_page(request, report, services.report_context(report), urls=urls,
                        audit={"subject_code": draft.subject.code}, draft=draft)


def compose_page(request, report, context, *, urls: dict, audit: dict, draft=None):
    """
    Skladatel pro zprávu klienta i týmovou zprávu: řádky bloků vlevo, náhled
    vpravo; uložit, přidat, odebrat, vrátit ze šablony, návrh od modelu. ``draft`` =
    koncept, ke kterému podoba pro dalšího čtenáře (``report``) patří.
    """
    draft = draft or report
    from . import blocks, proposal

    kind = blocks.report_kind(report)
    composition = blocks.composition_of(report)
    missing = []
    if request.method == "POST":
        if not report.is_editable:
            messages.error(request, "Vydaná zpráva se nemění, opravu udělá nová verze.")
            return redirect(urls["compose"])
        if draft.is_writing:
            messages.error(request, "Model právě píše text. Části upravte, až dopíše.")
            return redirect(urls["compose"])
        action = request.POST.get("akce", "ulozit")
        if action.startswith("navrh") and draft is report and not getattr(report, "is_team",
                                                                          False):
            return _proposal_action(request, report, action)
        source = report.composition_source
        if action == "vychozi":
            sport = (report.battery.sport if getattr(report, "is_team", False) and report.battery
                     else getattr(getattr(report, "subject", None), "sport", None))
            session = getattr(report, "session", None)
            products = []
            if session is not None and kind == blocks.TESTING:
                from apps.measurements import selection

                products = selection.session_products(session)
            new, source = blocks.composition_for(report.organization, kind, report.audience,
                                                 sport, products=products)
        else:
            new = blocks.from_post(request.POST, kind)
            if action == "pridat":
                new = blocks.add(new, request.POST.get("novy", ""), kind)
            elif action.startswith("odebrat:"):
                new = blocks.remove(new, action.split(":", 1)[1], kind)
        missing = blocks.missing_reasons(new, context)
        if missing:
            # neuložit, ale ukázat rozpracovanou skladbu s chybějícím důvodem
            messages.error(request, blocks.reasons_error(missing))
            composition = new
        else:
            if action != "vychozi" and new != composition and source and EDITED not in source:
                source = f"{source} {EDITED}"
            report.composition, report.composition_source = new, source
            if draft is report:
                report.save(update_fields=["composition", "composition_source", "updated_at"])
            else:
                draft.reader_compositions = {**(draft.reader_compositions or {}), report.audience: {
                    "skladba": new, "podle": source}}
                draft.save(update_fields=["reader_compositions", "updated_at"])
            hidden = [f"{h['nazev']}: {h['duvod']}" for h in blocks.hidden_with_reason(report)]
            record(request, AuditLog.Action.UPDATE, draft, **audit,
                   skladba=blocks.summary_text(new), skryto=hidden)
            messages.success(request, "Uloženo. Náhled vpravo ukazuje novou podobu."
                             if action != "vychozi" else f"Vráceno: {source}.")
            if not getattr(report, "is_team", False):
                for warning in blocks.mentions_hidden(report, context):
                    messages.warning(request, warning)
                for label, numbers in proposal.caption_problems(new, report, context):
                    messages.warning(request, f"{label}: věta pod grafem obsahuje čísla, která "
                                              f"nejsou ve výsledcích ({', '.join(numbers)}) – "
                                              f"zkontrolujte ji.")
            return redirect(urls["compose"])
    present = {e["blok"] for e in composition}
    library = [(group, [b for b in items if b.multiple or b.key not in present])
               for group, items in blocks.library(kind)]
    team_report = getattr(report, "is_team", False)
    return render(request, "reports/compose.html", {
        "report_pk": draft.pk, "adjustments": [] if team_report else adjust.by_hand(draft),
        "report": report, "subject": getattr(report, "subject", None),
        "session": report.session, "urls": urls,
        "rows": _compose_rows(composition, context, report=report, missing=missing),
        "library": [(g, items) for g, items in library if items],
        "editable": draft.is_editable and not draft.is_writing,
        "may_open": True if team_report else services.may_open(report, request.user),
        "proposal": None if team_report or draft is not report
        else proposal.for_page(report, context),
        "proposal_allowed": (not team_report and draft is report and report.is_editable
                             and not report.is_writing
                             and llm.is_enabled()
                             and (report.session_id is not None or report.is_period)),
        "summary_state": "" if team_report else services.summary_state(report),
    })


def _proposal_action(request, report, action):
    """Návrh skladby od modelu: požádat, přijmout, zahodit (skladbu mění jen přijetí)."""
    from . import blocks, proposal

    url = reverse("report_compose", args=[report.pk])
    try:
        if action == "navrhnout":
            proposal.start(report, user=request.user)
        elif action == "navrh_prijmout":
            new = proposal.accept(report, user=request.user)
        elif action == "navrh_zahodit":
            proposal.discard(report, user=request.user)
        else:
            return redirect(url)
    except services.ReportError as exc:
        messages.error(request, str(exc))
        return redirect(url)
    data = report.composition_proposal or {}
    if action == "navrhnout":
        record(request, AuditLog.Action.UPDATE, report, subject_code=report.subject.code,
               navrh_skladby=data.get("model", ""))
        if data.get("stav") == proposal.FAILED:
            messages.error(request, f"Návrh se nepovedl: {data.get('chyba', '')}")
        elif data.get("stav") == proposal.DONE:
            messages.success(request, "Návrh je hotový. Projděte důvody a přijměte ho, nebo "
                                      "zahoďte.")
        else:
            messages.info(request, "Model navrhuje části zprávy. Stránku můžete zavřít, návrh "
                                   "se tu objeví. Zpráva se nezmění, dokud ho nepřijmete.")
    elif action == "navrh_prijmout":
        record(request, AuditLog.Action.UPDATE, report, subject_code=report.subject.code,
               skladba=blocks.summary_text(new), prijat_navrh=data.get("model", ""))
        messages.success(request, "Návrh platí. Části můžete dál upravovat.")
    else:
        record(request, AuditLog.Action.UPDATE, report, subject_code=report.subject.code,
               zahozen_navrh=data.get("model", ""))
        messages.info(request, "Návrh je zahozený, zpráva zůstala, jak byla.")
    return redirect(url)


@login_required
def report_proposal_status(request, pk):
    """Stav návrhu skladby (HTMX dotaz každých pár sekund); hotovo = obnovit stránku."""
    from . import proposal

    report = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if not proposal.is_running(report):
        response = HttpResponse("")
        response["HX-Refresh"] = "true"
        return response
    return HttpResponse(proposal.elapsed(report))


@login_required
def report_suggest(request, pk):
    """Návrh doporučení od modelu – přibude do nabídky k zaškrtnutí na stránce zprávy."""
    report = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if request.method != "POST":
        return redirect("report_detail", pk=pk)
    try:
        _save_first(request, report)
        draft = services.suggest_recommendations(report)
    except services.ReportError as exc:
        messages.error(request, f"Návrh se nepodařil: {exc}")
        return redirect("report_detail", pk=pk)

    record(request, AuditLog.Action.UPDATE, report, subject_code=report.subject.code,
           navrh_od=draft.model)
    messages.info(request, f"Model {draft.model} navrhl doporučení. Zaškrtněte, která do zprávy "
                           "patří.")
    if draft.unverified_numbers:
        messages.warning(
            request,
            f"Ověřte čísla, která nejsou ve výsledcích: {', '.join(draft.unverified_numbers)} "
            f"(např. dávkování – model je navrhl sám).")
    return redirect(reverse("report_detail", args=[pk]) + "#co-ma-delat")


def _save_first(request, report) -> None:
    """Tlačítko je ve formuláři stránky: nejdřív se uloží, co je napsané a zaškrtnuté."""
    if "formular" in request.POST and report.is_editable:
        from . import edit_views

        edit_views.save_form(request, report)


def _name_blocked(request, report):
    """Zprávu se jménem klienta neotevře role, která jméno vidět nesmí."""
    if services.may_open(report, request.user):
        return None
    messages.warning(request, f"Zpráva {report.report_number} obsahuje jméno klienta – "
                              "otevřít ji může jen správce nebo laborant.")
    return redirect("report_detail", pk=report.pk)


@login_required
@xframe_options_sameorigin          # náhled ve skladateli (iframe na téže adrese)
def report_preview(request, pk):
    """Náhled přesně toho, co čtenář dostane (``pro`` = čtenář rozepsané zprávy)."""
    from . import readers

    report = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if (request.GET.get("podrobna") in ("0", "1") and report.is_editable
            and not report.is_genetic):          # zaškrtnuté na stránce, ale zatím neuložené
        readers.set_detailed(report, request.GET["podrobna"] == "1", save=False)
    if request.GET.get("pro") in Audience.values:
        report = readers.variant(report, request.GET["pro"])
    if blocked := _name_blocked(request, report):
        return blocked
    record(request, AuditLog.Action.VIEW, report, subject_code=report.subject.code)
    if request.GET.get("upravy") and _may_adjust(request, report):
        # režim úprav (náhled ve skladateli): u nálezů, doporučení, popisů a řádků výsledků
        # odkazy „upravit / opravit hodnotu / skrýt“ – nikdy v tisku, vydané zprávě ani portálu
        from django.template.loader import render_to_string

        context = services.report_context(report)
        context["uprava"] = _edit_links(request, report, context)
        return HttpResponse(render_to_string(services.template_for(report), context))
    if (request.GET.get("zive") and not report.is_genetic
            and (report.rendered_web or report.is_editable)):
        # živá verze, jak ji uvidí klient nebo trenér v portálu (vydaná = zmrazená;
        # zpráva vydaná dřív bez živé verze se z dnešních dat nepřepočítá – tisková podoba)
        from django.utils.safestring import mark_safe

        from . import web

        obsah = report.rendered_web or web.render(report, services.report_context(report))
        # jen zpráva sama, bez nabídky a tlačítek aplikace – ukazuje se v rámečku vedle formuláře
        return render(request, "reports/web_frame.html", {
            "report": report, "report_pk": pk, "obsah": mark_safe(obsah)})  # noqa: S308 – naše
    html = services.render_html(report)
    if request.GET.get("okno"):
        # celá zpráva v samostatném okně (ne náhled ve skladateli): lišta Zpět a tisk –
        # z prohlížeče jde zprávu vytisknout nebo uložit jako PDF i tam, kde se PDF nevyrábí
        html = services.screen_html(html, back_url=reverse("report_detail", args=[pk]),
                                    back_label="Zpět na stránku zprávy")
    return HttpResponse(html)


def _may_adjust(request, report) -> bool:
    """Režim úprav jen u konceptu z testování nebo za období a jen s právem upravovat koncepty."""
    from apps.core import access

    return (report.is_editable and not report.is_writing and not report.is_genetic
            and access.can(request.user, "reports_draft"))


def _edit_links(request, report, context) -> dict:
    """Odkazy režimu úprav: úprava části zprávy a oprava hodnoty u zdroje (zadání testu)."""
    from apps.core import access

    can_measure = report.session_id is not None and access.can(request.user, "measure")
    for block in context.get("results") or []:
        run = block["run"]
        derived = (run.external_ref or "").startswith("odvozeno:")   # vypočtené z jiných testů
        block["oprava_url"] = (f"{reverse('run_entry', args=[run.pk])}?oprava={report.pk}"
                               if can_measure and not derived else "")
    # karty klíčových výsledků (krátká zpráva) vznikly dřív než odkazy – doplnit
    fixes = {b["run"].pk: b["oprava_url"] for b in context.get("results") or []}
    for b in context.get("blocks") or []:
        for chapter in (b["data"]["chapters"] if b["blok"] == "vysledky_karty" else ()):
            for card in chapter["items"]:
                card["fix"] = fixes.get(card["run"], "")
    return {"url": reverse("report_adjust", args=[report.pk])}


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


@login_required
def report_writing(request, pk):
    """
    Píše model ještě? Stránka se ptá každých pár sekund (static/js/zprava.js); když dopsal,
    dostane text – sama ho vloží jen tehdy, když do něj mezitím nikdo nepsal.
    """
    report = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if report.is_writing:
        return JsonResponse({"pise": True})
    return JsonResponse({"pise": False, "text": report.summary, "poznamka": report.generation_note})


@login_required
def report_rewrite(request, pk):
    """Napsat souhrn znovu (jiným) modelem – dosavadní text zůstane v historii zprávy."""
    from .ai_models import is_offered, label_for

    report = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if request.method != "POST":
        return redirect("report_detail", pk=pk)
    model = request.POST.get("model", "").strip()
    template = bool(request.POST.get("sablona"))
    try:
        _save_first(request, report)
        if template:
            services.rebuild_summary(report)
        else:
            services.rewrite_summary(report, model=model if model and is_offered(model) else None)
    except services.ReportError as exc:
        messages.error(request, str(exc))
        return redirect("report_detail", pk=pk)
    if template:
        record(request, AuditLog.Action.UPDATE, report, subject_code=report.subject.code,
               souhrn_sablonou=True)
        messages.success(request, "Text je znovu sestavený z výsledků. Předchozí znění zůstalo "
                                  "v historii zprávy.")
        return redirect("report_detail", pk=pk)
    record(request, AuditLog.Action.UPDATE, report, subject_code=report.subject.code,
           prepsat_modelem=report.writing_model)
    report.refresh_from_db()
    if report.is_writing:
        messages.info(request, f"Model {label_for(report.writing_model)} píše nový text. "
                               "Dosavadní znění zůstane v historii zprávy.")
    elif "nepovedlo" in report.generation_note:
        messages.warning(request, report.generation_note)
    else:
        messages.success(request, "Text je napsaný znovu. Předchozí znění zůstalo v historii "
                                  "zprávy.")
    return redirect("report_detail", pk=pk)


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
