"""
Články → Poznatky z článků: fronta návrhů ke schválení.

Návrhy vznikají třemi cestami – navrhne je model z textu článku (apps.evidence.insight_ai),
přijdou s aktualizací aplikace jako návrhy z podkladů, nebo je někdo zapíše ručně. Do zpráv
jde poznatek až po schválení: pro sport ho schvaluje metodik sportu, obecný správce nebo
metodik se všemi sporty (apps.evidence.insights.may_decide). Číst smí každý z laboratoře.
Poznatky jednoho sportu jsou i na jeho stránce (krok Co pomáhá v tréninku, catalog/sport_views.py)
se stejným formulářem; ``zpet=sport`` po uložení vrátí tam.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode

from apps.core.audit import record
from apps.core.models import AuditLog

from . import insight_ai, insights
from .models import Article, Insight, InsightRun

PER_PAGE = 20
GENERAL = "obecne"
STATUS_FILTERS = (("navrh", "návrhy"), ("schvaleno", "schválené"), ("zamitnuto", "zamítnuté"),
                  ("vse", "všechny"))


def _sports(user):
    from apps.catalog import thresholds

    return list(thresholds.user_sports(user))


def _filters(request, sports) -> dict:
    source = request.POST if request.method == "POST" else request.GET
    sport_raw = (source.get("sport") or "").strip()
    sport = next((s for s in sports if str(s.pk) == sport_raw), None)
    status = source.get("stav") or "navrh"
    kind = source.get("druh") or ""
    article = (source.get("clanek") or "").strip()
    return {
        "sport": sport, "general": sport_raw == GENERAL,
        "status": status if status in dict(STATUS_FILTERS) else "navrh",
        "kind": kind if kind in Insight.Kind.values else "",
        "article": int(article) if article.isdigit() else None,
        "back": source.get("zpet") == "sport",
    }


def _query(filters) -> str:
    params = {}
    if filters["sport"] is not None:
        params["sport"] = filters["sport"].pk
    elif filters["general"]:
        params["sport"] = GENERAL
    if filters["status"] != "navrh":
        params["stav"] = filters["status"]
    if filters["kind"]:
        params["druh"] = filters["kind"]
    if filters["article"]:
        params["clanek"] = filters["article"]
    return urlencode(params)


def _back(filters, anchor="") -> str:
    from apps.catalog.sport_state import TRAINING, sport_url

    if filters["back"] and filters["sport"] is not None:
        return sport_url(filters["sport"], TRAINING, anchor)
    query = _query(filters)
    return (reverse("insight_list") + (f"?{query}" if query else "")
            + (f"#{anchor}" if anchor else ""))


def _can_edit_articles(user) -> bool:
    from .views import can_edit

    return can_edit(user)


def _ability(user, raw):
    from apps.catalog import demands

    return demands.abilities(user.organization).filter(pk=raw).first() if str(raw).isdigit() \
        else None


def _sport_from(post, sports, key="poznatek_sport"):
    """(sport, platná volba?) – prázdná volba = obecný poznatek."""
    raw = (post.get(key) or "").strip()
    if not raw:
        return None, True
    sport = next((s for s in sports if str(s.pk) == raw), None)
    return sport, sport is not None


def _approve(request, insight) -> str:
    """Schválí poznatek; nezařazený článek zařadí, smí-li to účet. Vrací chybu, nebo ""."""
    article = insight.article
    if article.status == Article.Status.SUGGESTED:
        if not _can_edit_articles(request.user):
            return ("Článek ještě není zařazený v knihovně – nejdřív ho zařadí správce nebo "
                    "metodik s úpravou knihovny článků.")
        article.status = Article.Status.APPROVED
        article.save(update_fields=["status", "updated_at"])
        record(request, AuditLog.Action.UPDATE, article, status=article.status,
               duvod="schválen poznatek z článku")
    return insights.approve(insight, user=request.user)


def _post(request, filters, sports):
    user, post = request.user, request.POST
    action = post.get("akce", "")

    if action == "ai":
        from apps.catalog import protocol_setup
        from apps.core import access
        from apps.reports.ai_models import is_offered

        article = Article.objects.filter(pk=post.get("ai_clanek") or 0).first()
        sport, _ = _sport_from(post, sports, "ai_sport")
        allowed = (insights.may_decide(user, sport) if article is None else
                   access.manage(user) or protocol_setup.can_edit_sports(user)
                   or protocol_setup.can_edit(user))
        if not allowed:
            messages.error(request, "Návrhy poznatků spouští metodik nebo správce.")
            return redirect(_back(filters))
        model = (post.get("model") or "").strip()
        try:
            run = insight_ai.start(user=user, article=article,
                                   sport=None if article is not None else sport,
                                   model=model if model and is_offered(model) else None)
        except insight_ai.SuggestError as exc:
            messages.error(request, str(exc))
            return redirect(_back(filters, "ai"))
        record(request, AuditLog.Action.CREATE, run, cil=run.target_label)
        if run.status == InsightRun.Status.RUNNING:
            messages.info(request, f"AI navrhuje poznatky – {run.target_label}. Stránka se po "
                                   "dokončení obnoví sama.")
        elif run.status == InsightRun.Status.FAILED:
            messages.error(request, run.error or "Návrh poznatků se nepodařil.")
        else:
            messages.success(request, "AI dokončila návrhy: " + insight_ai.summary(run))
        return redirect(_back(filters, "ai"))

    if action == "pridat":
        sport, valid = _sport_from(post, sports)
        article = Article.objects.exclude(status=Article.Status.REJECTED).filter(
            pk=post.get("article") or 0).first()
        if not valid or not insights.may_decide(user, sport):
            messages.error(request, "Poznatek pro tento sport zapisuje jeho metodik nebo správce.")
            return redirect(_back(filters, "pridat"))
        if article is None:
            messages.error(request, "Vyberte článek, ze kterého poznatek je.")
            return redirect(_back(filters, "pridat"))
        insight = Insight(article=article, source=Insight.Source.MANUAL,
                          proposed_by_name=user.get_full_name())
        errors = insights.clean(insight, kind=post.get("kind"), sport=sport,
                                ability=_ability(user, post.get("ability")),
                                statement=post.get("statement"),
                                client_text=post.get("client_text"), quote=post.get("quote") or "")
        errors += insights.clean_plan(insight, post, organization=user.organization)
        if errors:
            for error in errors:
                messages.error(request, error)
            return redirect(_back(filters, "pridat"))
        insight.save()
        record(request, AuditLog.Action.CREATE, insight, clanek=str(article))
        messages.success(request, "Poznatek zapsán jako návrh – zkontrolujte ho a schvalte.")
        return redirect(_back({**filters, "status": "navrh"}, f"poznatek-{insight.pk}"))

    insight = insights.visible(user).filter(pk=post.get("poznatek") or 0).first()
    if insight is None:
        messages.error(request, "Poznatek už neexistuje.")
        return redirect(_back(filters))
    anchor = f"poznatek-{insight.pk}"
    if not insights.may_decide(user, insight.sport):
        messages.error(request, "O tomto poznatku rozhoduje metodik sportu nebo správce.")
        return redirect(_back(filters, anchor))

    if action == "smazat":
        if insight.is_approved:
            messages.error(request, "Schválený poznatek nejdřív vraťte mezi návrhy.")
            return redirect(_back(filters, anchor))
        record(request, AuditLog.Action.DELETE, insight, clanek=str(insight.article))
        insight.delete()
        messages.success(request, "Poznatek smazán.")
        return redirect(_back(filters))
    if action == "vratit":
        insights.reopen(insight)
        record(request, AuditLog.Action.UPDATE, insight, stav="návrh")
        messages.success(request, "Poznatek je zpět mezi návrhy – zprávy ho nepoužívají.")
        return redirect(_back({**filters, "status": "navrh"}, anchor))
    if action == "zamitnout":
        insights.reject(insight, user=user, reason=post.get("reason") or "")
        record(request, AuditLog.Action.UPDATE, insight, stav="zamítnuto")
        messages.success(request, "Poznatek zamítnut – model ho z tohoto článku znovu nenavrhne.")
        return redirect(_back(filters))
    if action in ("ulozit", "schvalit"):
        sport, valid = _sport_from(post, sports)
        if not valid or not insights.may_decide(user, sport):
            messages.error(request, "Poznatek jde přiřadit jen sportu, za který odpovídáte.")
            return redirect(_back(filters, anchor))
        errors = insights.clean(insight, kind=post.get("kind"), sport=sport,
                                ability=_ability(user, post.get("ability")),
                                statement=post.get("statement"),
                                client_text=post.get("client_text"), quote=post.get("quote"))
        if "plan" in post:                  # starší otevřená stránka pole nemá – plán zůstane
            errors += insights.clean_plan(insight, post, organization=user.organization)
        if errors:
            for error in errors:
                messages.error(request, error)
            return redirect(_back(filters, anchor))
        insight.save()
        if action == "schvalit":
            if error := _approve(request, insight):
                messages.error(request, error)
                return redirect(_back(filters, anchor))
            messages.success(request, "Poznatek schválen – zprávy ho začnou používat u "
                                      f"schopnosti {insight.ability.name}"
                                      + (f" ({insight.sport.name})." if insight.sport_id
                                         else " (všechny sporty)."))
        elif insight.is_approved and (problem := insights.client_problem(insight.client_text)):
            # úprava schváleného poznatku nesmí do zpráv pustit dávkování
            insights.reopen(insight)
            messages.warning(request, problem + " Poznatek je zpět mezi návrhy.")
        else:
            messages.success(request, "Poznatek uložen.")
        record(request, AuditLog.Action.UPDATE, insight, stav=insight.get_status_display(),
               schopnost=insight.ability.name if insight.ability_id else "")
        return redirect(_back(filters, "" if action == "schvalit" else anchor))
    messages.error(request, "Neznámá akce.")
    return redirect(_back(filters))


def cards(user, found, sports) -> dict:
    """Poznatky s formulářem (evidence/_poznatek.html) a z čeho se v něm vybírá."""
    from apps.catalog import demands

    deciding = {None: insights.may_decide(user, None)}
    for sport in sports:
        deciding[sport.pk] = insights.may_decide(user, sport)
    return {
        "items": [{"insight": insight, "may_decide": deciding.get(insight.sport_id, False),
                   "problem": insights.client_problem(insight.client_text),
                   "article_waiting": insight.article.status == Article.Status.SUGGESTED}
                  for insight in found],
        "decidable": [s for s in sports if deciding[s.pk]], "may_general": deciding[None],
        "may_any": any(deciding.values()), "can_articles": _can_edit_articles(user),
        "kinds": Insight.Kind.choices, "abilities": list(demands.abilities(user.organization)),
        "plan_metrics": insights.plan_metrics(user.organization), "general_key": GENERAL}


@login_required
def insight_list(request):
    from apps.reports import ai_models, llm
    from apps.reports.narrative import plural

    user = request.user
    if user.organization is None:
        messages.error(request, "Účet nemá pracoviště, přiřadí ho správce serveru.")
        return redirect("workplace")
    sports = _sports(user)
    filters = _filters(request, sports)
    if request.method == "POST":
        return _post(request, filters, sports)

    rows = insights.visible(user)
    if filters["sport"] is not None:
        rows = rows.filter(sport=filters["sport"])
    elif filters["general"]:
        rows = rows.filter(sport__isnull=True)
    else:           # účet s výběrem sportů: jen jeho sporty a obecné
        rows = rows.filter(Q(sport__isnull=True) | Q(sport__in=sports))
    if filters["kind"]:
        rows = rows.filter(kind=filters["kind"])
    if filters["article"]:
        rows = rows.filter(article_id=filters["article"])
    totals = {status: 0 for status in Insight.Status.values}
    for status in rows.values_list("status", flat=True):
        totals[status] += 1
    if filters["status"] != "vse":
        rows = rows.filter(status=filters["status"])
    page = Paginator(rows.order_by("status", "sport__name", "ability__order", "-created_at"),
                     PER_PAGE).get_page(request.GET.get("strana"))
    shown = cards(user, page, sports)
    running = [r for r in InsightRun.objects.filter(organization=user.organization,
                                                    status=InsightRun.Status.RUNNING)
               if not insight_ai.stalled(r)]
    article = Article.objects.filter(pk=filters["article"]).first() if filters["article"] else None
    runs = [r for r in insight_ai.recent_runs(user.organization)
            if r.status != InsightRun.Status.RUNNING]
    for run in runs:
        run.summary_text = insight_ai.summary(run)
    return render(request, "evidence/insights.html", {
        **shown, "page": page, "filters": filters, "query": _query(filters), "sports": sports,
        "totals": totals, "status_filters": STATUS_FILTERS, "article": article,
        "articles": (Article.objects.exclude(status=Article.Status.REJECTED)
                     .order_by("-year", "title") if shown["may_any"] else []),
        "llm_enabled": llm.is_enabled(), "ai_reason": insight_ai.unavailable_reason()
        if not insight_ai.available() else "",
        "model_choices": ai_models.choices() if llm.is_enabled() else [],
        "waiting": [(s, f"{n} {plural(n, 'článek', 'články', 'článků')} bez poznatků")
                    for s, n in ((s, len(insight_ai.waiting_articles(s)))
                                 for s in shown["decidable"])],
        "running": running, "runs": runs,
    })


@login_required
def insight_ai_state(request, pk):
    """Stav běhu návrhů (HTMX dotaz každých pár sekund); hotovo → obnovit stránku."""
    run = get_object_or_404(InsightRun, pk=pk, organization=request.user.organization)
    if run.status != run.Status.RUNNING or insight_ai.stalled(run):
        response = HttpResponse("")
        response["HX-Refresh"] = "true"
        return response
    seconds = int((timezone.now() - run.created_at).total_seconds())
    return HttpResponse(f"{seconds // 60} min {seconds % 60:02d} s")
