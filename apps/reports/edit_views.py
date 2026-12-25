"""
Zprávy v laboratoři (docs/zpravy.md): K vydání, Vydané, Další nastavení a stránka jedné
zprávy se třemi otázkami – Co je hlavní? Co má dělat? Komu zpráva půjde?

Jeden formulář: ať se klikne na Vydat, Uložit nebo na úpravu textu modelem, uloží se
nejdřív všechno, co je napsané a zaškrtnuté. Vydat smí jen účet s oprávněním (adresy
``/vydat/`` hlídá middleware), připravit koncept i ten, kdo vydávat nesmí.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.core import access
from apps.core.audit import record
from apps.core.models import AuditLog
from apps.measurements.models import TestSession

from . import advice, llm, narrative, notify, readers, services, waiting
from .models import Audience, Report

ARCHIVE_ROWS = 200


# --- filtr fronty (odkaz z Týmového testování: jen den a skupina) --------------------------------

def filters_from(params) -> dict:
    out = {}
    try:
        out["day"] = date.fromisoformat(params.get("den") or "")
    except ValueError:
        pass
    if group := (params.get("skupina") or "").strip()[:80]:
        out["group"] = group
    return out


def query(filters: dict) -> str:
    """Filtr do adresy – „?den=2026-12-25&skupina=sport-3“, bez filtru prázdné."""
    pairs = {}
    if filters.get("day"):
        pairs["den"] = filters["day"].isoformat()
    if filters.get("group"):
        pairs["skupina"] = filters["group"]
    return f"?{urlencode(pairs)}" if pairs else ""


# --- K vydání ----------------------------------------------------------------------------------

@login_required
def waiting_list(request):
    """Kdo je změřený a na zprávu ještě čeká – u každého jedno tlačítko."""
    filters = filters_from(request.GET)
    rows = waiting.items(request.user, **filters)
    older = [] if filters else waiting.items(request.user, older=True)
    later = [] if filters else list(waiting.postponed(request.user)[:100])
    group_label = ""
    if filters.get("group"):
        from apps.measurements import selection

        _, group_label, _ = selection.group_subjects(request.user, filters["group"])
    return render(request, "reports/waiting.html", {
        "rows": rows, "first": next((i for i in rows if i.ready), None),
        "older": older, "recent_days": waiting.RECENT_DAYS, "max_rows": waiting.MAX_ROWS,
        "older_total": (waiting.sessions(request.user, older=True).count()
                        if len(older) >= waiting.MAX_ROWS else len(older)),
        "postponed": later, "names": _names(request.user, later),
        "filters": filters, "group_label": group_label, "query": query(filters),
        "may_draft": access.can(request.user, "reports_draft"),
    })


def _names(user, sessions) -> dict:
    from apps.subjects.search import names_for

    subjects = [s.subject for s in sessions]
    names = names_for(subjects, user)
    return {s.pk: names.get(s.pk) or s.code for s in subjects}


@login_required
def postpone(request, session_pk):
    """K tomuto dni zprávu nedělat: den zmizí z K vydání, rozepsaný koncept se smaže."""
    session = get_object_or_404(TestSession.objects.for_user(request.user), pk=session_pk)
    back = reverse("report_list") + query(filters_from(request.POST))
    if request.method != "POST":
        return redirect("report_list")
    try:
        for draft in session.reports.filter(status=Report.Status.DRAFT,
                                            kind=Report.Kind.TESTING):
            info = services.delete_draft(draft, user=request.user)
            record(request, AuditLog.Action.DELETE, draft, subject_code=session.subject.code,
                   **info)
    except services.ReportError as exc:
        messages.error(request, str(exc))
        return redirect(back)
    TestSession.objects.filter(pk=session.pk).update(draft_deleted=True)
    record(request, AuditLog.Action.UPDATE, session, subject_code=session.subject.code,
           zprava="odložena")
    messages.success(request, f"Měření {session.date.day}. {session.date.month}. {session.date.year} "
                              f"({session.subject.code}) je odložené, zpráva se k němu dělat "
                              "nebude. Vrátit ho můžete dole na stránce.")
    return redirect(back)


@login_required
def bring_back(request, session_pk):
    """Odložený den zpátky mezi čekající."""
    session = get_object_or_404(TestSession.objects.for_user(request.user), pk=session_pk)
    if request.method == "POST":
        TestSession.objects.filter(pk=session.pk).update(draft_deleted=False)
        record(request, AuditLog.Action.UPDATE, session, subject_code=session.subject.code,
               zprava="vrácena")
        messages.success(request, "Měření je zpátky mezi čekajícími.")
    return redirect("report_list")


@login_required
def postpone_older(request):
    """Odloží všechna starší měření bez zprávy (rozepsané koncepty nechá být)."""
    if request.method == "POST":
        pks = list(waiting.sessions(request.user, older=True).filter(has_draft=False)
                   .values_list("pk", flat=True))
        TestSession.objects.filter(pk__in=pks).update(draft_deleted=True)
        record(request, AuditLog.Action.UPDATE, request.user, zpravy_odlozeno=len(pks))
        messages.success(request, f"Odloženo: {len(pks)}. Vrátit je můžete po jednom dole na "
                                  "stránce.")
    return redirect("report_list")


# --- Vydané --------------------------------------------------------------------------------------

@login_required
def archive(request):
    """Vydané zprávy s hledáním; nahrazené a stažené jen na přání."""
    from apps.subjects.search import label, search

    from .team_views import reports_for

    text = (request.GET.get("q") or "").strip()
    reader = request.GET.get("pro") if request.GET.get("pro") in Audience.values else ""
    everything = request.GET.get("vse") == "1"
    states = [Report.Status.RELEASED]
    if everything:
        states += [Report.Status.SUPERSEDED, Report.Status.WITHDRAWN]
    found = (Report.objects.for_user(request.user).filter(status__in=states)
             .select_related("subject__sport", "session", "opened_by"))
    team = reports_for(request.user).exclude(status="draft")
    if not everything:
        team = team.filter(status="released")
    if text:
        subjects = [s.pk for s in search(request.user, text, limit=None)]
        found = found.filter(Q(report_number__icontains=text) | Q(subject__in=subjects))
        team = team.filter(Q(report_number__icontains=text) | Q(battery__sport__name__icontains=text))
    if reader:
        found = found.filter(audience=reader)
        if reader != Audience.COACH:
            team = team.none()
    total = found.count()
    rows = label(found.order_by("-released_at", "-pk")[:ARCHIVE_ROWS], request.user)
    return render(request, "reports/archive.html", {
        "rows": rows, "team": list(team.order_by("-released_at", "-pk")[:50]), "q": text,
        "pro": reader, "vse": everything, "more": total > ARCHIVE_ROWS,
        "readers": [(a.value, a.label) for a in readers.ORDER],
        "any": bool(text or reader or everything)})


# --- Další nastavení ---------------------------------------------------------------------------

@login_required
def more(request):
    """Vše, co k běžnému vydávání není potřeba: podoba zpráv, umělá inteligence, texty."""
    from .views import can_manage_ai

    organization = request.user.organization
    return render(request, "reports/more.html", {
        "can_manage_ai": can_manage_ai(request.user), "llm_enabled": llm.is_enabled(),
        "auto_draft": organization.auto_draft if organization else True,
        "is_admin": access.manage(request.user)})


# --- stránka zprávy: tři otázky -------------------------------------------------------------------

def save_form(request, report) -> list[str]:
    """Uloží celý formulář stránky. Vrací čísla v textu, která nejsou ve výsledcích."""
    post = request.POST
    if not report.is_genetic:
        context = services.report_context(report)      # nabídka, ze které se zaškrtávalo
    problems = services.save_edits(
        report, summary=post.get("summary", report.summary),
        custom_note=post.get("custom_note", report.custom_note),
        show_name=(post.get("show_name") == "1") if request.user.sees_identity
        and "jmeno_je" in post else None,
        conclusion=_conclusion(post))
    if not report.is_genetic:
        advice.save(report, post.getlist("rada"), context=context, user=request.user)
        report.readers = readers.clean(post.getlist("komu"))
        report.save(update_fields=["readers", "updated_at"])
        readers.set_detailed(report, post.get("podrobna") == "1")
    record(request, AuditLog.Action.UPDATE, report, subject_code=report.subject.code)
    return list(dict.fromkeys(problems + _conclusion_numbers(report)))


def _conclusion_numbers(report) -> list[str]:
    """Čísla v upraveném závěru pro sport, která nemají oporu ve výsledcích."""
    from .sport_profile import parts_text

    if not report.conclusion or report.is_genetic:
        return []
    return narrative.verify_numbers(parts_text(report.conclusion), *narrative.report_facts(report))


def _conclusion(post) -> dict | None:
    """Závěr pro sport (podrobná zpráva): None = nebyl ve formuláři, {} = znovu z dat."""
    from .sport_profile import PARTS

    if "zaver" not in post:
        return None
    if post.get("zaver_znovu"):
        return {}
    return {key: post.get(f"zaver_{key}", "") for key, _ in PARTS}


def questions(report, numbers) -> list[str]:
    """Na co se stránka před vydáním zeptá – vydat jde i tak, ale vědomě."""
    out = []
    context = services.report_context(report)
    if not report.is_genetic and advice.is_empty(report, context):
        out.append("Zpráva neříká, co má klient dělat. Vyberte nebo napište aspoň jedno "
                   "doporučení.")
    if numbers:
        out.append(f"V textu jsou čísla, která ve výsledcích nejsou: {', '.join(numbers)}. "
                   "Zkontrolujte je.")
    return out


def page(request, report, *, ask=(), status: int = 200):
    """Stránka konceptu: vlevo tři otázky, vpravo zpráva, jak ji čtenář dostane."""
    from apps.subjects.search import label

    label([report], request.user)
    record(request, AuditLog.Action.VIEW, report, subject_code=report.subject.code)
    context = services.report_context(report)
    filters = filters_from(request.POST if request.method == "POST" else request.GET)
    key = waiting.key_of(report)
    may_draft = access.can(request.user, "reports_draft")
    may_release = may_draft and access.can(request.user, "reports_release")
    upcoming = ([] if report.is_genetic or not may_draft
                else waiting.after(request.user, key, **filters))
    chosen = readers.chosen(report) if not report.is_genetic else [report.audience]
    context.update(
        ask=list(ask), filters=filters, query=query(filters), upcoming=len(upcoming),
        may_draft=may_draft, may_release=may_release,
        may_open=services.may_open(report, request.user),
        releasers=[] if may_release else _releasers(request.user),
        reader_options=[] if report.is_genetic else readers.options(report),
        preview_reader=chosen[0] if chosen else report.audience,
        offers=[] if report.is_genetic else advice.offers(report, context),
        missing=waiting.missing_in(report.session) if report.session_id else [],
        other_drafts=[] if report.is_genetic else readers.other_drafts(report),
        detailed=readers.is_detailed(report), llm_enabled=llm.is_enabled(),
        may_show_name=request.user.sees_identity and report.jmeno != report.subject.code,
        summary_state=services.summary_state(report), forbidden=services.forbidden_in(report),
        genetic_link=any(c.get("genetika") for c in context.get("connections") or []),
        model_choices=_models(), conclusion_form=_conclusion_form(context),
        history=report.model_trials.order_by("-created_at")[:6],
        may_measure=access.can(request.user, "measure"))
    if report.is_genetic:
        context.update(genetic_url=reverse("genetics_subject", args=[report.subject_id]),
                       brief=_brief(report))
    return render(request, "reports/report_edit.html", context, status=status)


def _brief(report) -> bool:
    from apps.genetics.report import is_brief

    return is_brief(report)


def _models() -> list:
    from . import ai_models

    return ai_models.choices() if llm.is_enabled() else []


def _conclusion_form(context) -> list:
    """Závěr pro sport k úpravě – jen když ho podrobná zpráva (pro lékaře) bude mít."""
    from .sport_profile import PARTS

    profile = context.get("sport_profile")
    if not profile:
        return []
    return [(key, label, "\n".join(profile["parts"].get(key) or [])) for key, label in PARTS]


def _releasers(user) -> list[str]:
    """Kdo na pracovišti smí vydávat – ať ten, kdo nesmí, ví, za kým jít."""
    from apps.core.models import Role, User

    people = User.objects.filter(organization=user.organization, is_active=True).exclude(
        role__in=(Role.ATHLETE, Role.COACH))
    return [u.get_full_name() or u.get_username() for u in people.order_by("last_name", "username")
            if access.can(u, "reports_release")][:4]


def edit(request, report):
    """GET = stránka, POST = Uložit (vydání má vlastní adresu kvůli oprávnění)."""
    if request.method != "POST":
        if not access.can(request.user, "reports_draft"):     # jen čte (výzkumník)
            return page(request, report)
        if services.clear_stalled(report):
            messages.warning(request, "Model text nedopsal. Zůstal, jak byl.")
        if services.renew_old_draft(report):
            messages.info(request, "Zpráva byla rozepsaná před aktualizací aplikace a dostala "
                                   "novou krátkou podobu. Dřívější text najdete dole ve Víc "
                                   "možností.")
        return page(request, report)
    numbers = save_form(request, report)
    messages.success(request, "Uloženo.")
    if numbers:
        messages.warning(request, "V textu jsou čísla, která ve výsledcích nejsou: "
                         + ", ".join(numbers) + ". Pokud jsou správně, můžete je nechat.")
    filters = filters_from(request.POST)
    if request.POST.get("dalsi") == "1":
        return _go_next(request, report, filters, waiting.key_of(report))
    return redirect(reverse("report_detail", args=[report.pk]) + query(filters))


@login_required
def report_release(request, pk):
    """Uloží, co je na stránce, a vydá zprávu všem zaškrtnutým čtenářům najednou."""
    report = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    if request.method != "POST":
        return redirect("report_detail", pk=pk)
    if not report.is_editable:
        messages.info(request, "Zpráva už je vydaná.")
        return redirect("report_detail", pk=pk)
    from_page, numbers = "formular" in request.POST, []
    filters = filters_from(request.POST)
    try:
        if from_page:
            numbers = save_form(request, report)
        if from_page and not request.POST.get("presto") and (ask := questions(report, numbers)):
            return page(request, report, ask=ask)
        # pořadí ostatních se bere před vydáním – po něm už zpráva v seznamu není
        ahead = [] if report.is_genetic else waiting.after(request.user, waiting.key_of(report),
                                                           **filters)
        if report.is_genetic:
            released = [services.release(report, user=request.user)]
        else:
            released = readers.release(report, readers.chosen(report), user=request.user)
    except services.ReportError as exc:
        messages.error(request, str(exc))
        return redirect(reverse("report_detail", args=[pk]) + query(filters))
    _announce(request, released)
    if request.POST.get("dalsi") == "1":
        return _open_next(request, ahead, filters)
    return redirect("report_detail", pk=released[0].pk)


def _announce(request, released) -> None:
    """Záznam o vydání, e‑maily čtenářům a jedna hláška za všechny."""
    base, sent = request.build_absolute_uri("/"), 0
    for report in released:
        record(request, AuditLog.Action.RELEASE, report, subject_code=report.subject.code)
        sent += notify.notify_released(report, base_url=base)
    from apps.subjects.search import label

    label(released, request.user)
    who = ", ".join(f"{r.get_audience_display().lower().split(' /')[0]} {r.report_number}"
                    for r in released)
    text = f"{released[0].jmeno}: zpráva je vydaná ({who})."
    if sent:
        text += f" Upozornění odešlo na {sent} {narrative.plural(sent, 'adresu', 'adresy', 'adres')}."
    messages.success(request, text)


def _go_next(request, report, filters, key):
    return _open_next(request, waiting.after(request.user, key, **filters), filters)


def _open_next(request, ahead, filters):
    """Otevře další zprávu v pořadí (koncept založí, když ještě není); když není, seznam."""
    for item in ahead:
        try:
            pk = item.report_id or _draft_for(request, item.session_id).pk
        except services.ReportError as exc:
            messages.error(request, f"{item.name}: {exc}")
            continue
        return redirect(reverse("report_detail", args=[pk]) + query(filters))
    messages.info(request, "Další připravená zpráva už není.")
    return redirect(reverse("report_list") + query(filters))


def _draft_for(request, session_pk) -> Report:
    """Koncept testovacího dne: rozepsaný, nebo nový."""
    session = TestSession.objects.for_user(request.user).get(pk=session_pk)
    drafts = list(session.reports.filter(status=Report.Status.DRAFT, kind=Report.Kind.TESTING))
    if drafts:
        return next((d for d in drafts if d.audience == Audience.ATHLETE), drafts[-1])
    report = services.build_draft(session, user=request.user)
    record(request, AuditLog.Action.CREATE, report, subject_code=session.subject.code)
    return report


@login_required
def report_create(request, session_pk):
    """
    Zpráva k testovacímu dni: otevře rozepsaný koncept, nebo ho založí. Vydaná zpráva se
    otevře – oprava se dělá novou verzí, ne druhou zprávou z téhož měření.
    """
    session = get_object_or_404(TestSession.objects.for_user(request.user), pk=session_pk)
    if request.method != "POST":
        return redirect("session_detail", pk=session_pk)
    filters = filters_from(request.POST)
    released = (session.reports.filter(status=Report.Status.RELEASED, kind=Report.Kind.TESTING)
                .order_by("-pk").first())
    if released is not None and not session.reports.filter(
            status=Report.Status.DRAFT, kind=Report.Kind.TESTING).exists():
        messages.info(request, "Zpráva z tohoto dne už je vydaná. Opravu nebo dalšího čtenáře "
                               "přidáte novou verzí.")
        return redirect("report_detail", pk=released.pk)
    try:
        report = _draft_for(request, session.pk)
    except services.ReportError as exc:
        messages.error(request, str(exc))
        return redirect("session_detail", pk=session_pk)
    if session.draft_deleted:
        TestSession.objects.filter(pk=session.pk).update(draft_deleted=False)
    return redirect(reverse("report_detail", args=[report.pk]) + query(filters))
