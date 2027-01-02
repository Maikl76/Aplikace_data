"""
Metodika testování → Další nastavení → Hodnocení sportu: jak spolu souvisí nároky sportu, postavení
(cílové pásmo, norma, interní reference), změna (MDC a SWC), pravidla, poznatky
a genetika pro jeden sport (apps/catalog/chain.py, docs/hodnoceni-sportu.md).
"""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.http import require_POST

from apps.core import entrance
from apps.core.audit import record
from apps.core.cestina import ze
from apps.core.models import AuditLog
from apps.core.steps import step
from apps.reports.narrative import plural

from . import chain, chain_fill, chain_try
from .models import SportFill
from .threshold_views import context_for


def questions(data) -> list[dict]:
    """
    Na co zpráva klientovi sportu odpoví: u každé otázky co už umí a kde se doplní zbytek.
    Otázky částí, které se u sportu nepoužívají (Co aplikace ukazuje), chybí.
    """
    s, sport, nxt = data["summary"], data["sport"], data["next"]
    n, waiting = s["metrics"], s["demands_proposed"]

    def question(key, title, done, text, url, button, *, optional=False):
        url = nxt["url"] if nxt["step"] == key and nxt["url"] else url      # rovnou co chybí
        return {**step(0, title, done, text, url=url, button=button, optional=optional),
                "key": key}

    out = []
    if s["demands_used"]:
        count = s["demands"]
        out.append(question(
            "naroky", "Na čem ve sportu záleží?", count > 0,
            (f"Na {count} {plural(count, 'schopnosti', 'schopnostech', 'schopnostech')}."
             if count else "Zatím není určeno.")
            + (f" {waiting} {plural(waiting, 'návrh čeká', 'návrhy čekají', 'návrhů čeká')} "
               "na schválení." if waiting else ""), data["demands_url"], "Nároky sportu"))
    out.append(question(
        "postaveni", "Je to hodně, nebo málo?", n > 0 and s["position"] == n,
        f"Zpráva to řekne u {s['position']} {ze(n)} výsledků." if n else
        "Zatím není co hodnotit.", chain.link("norms_settings", sport=sport), "Normy"))
    if s["change_asked"]:
        out.append(question(
            "zmena", "Je změna skutečná?", s["change"] == s["change_asked"],
            f"Zpráva to pozná u {s['change']} {ze(s['change_asked'])} výsledků.",
            chain.link("mdc_settings", sport=sport), "MDC"))
    out.append(question(
        "pravidla", "Kdy má zpráva upozornit?", s["rules"] > 0 and not s["warnings"],
        (f"Platných upozornění: {s['rules']}." if s["rules"] else
         "Zatím nikdy. Nevadí to, hranice není v literatuře u všeho.")
        + (f" Neukáže se {s['warnings']}, chybí k tomu MDC nebo norma." if s["warnings"] else ""),
        chain.link("rules_settings", sport=sport), "Pravidla", optional=not s["warnings"]))
    if s["demands_used"]:
        out.append(question(
            "poznatky", "Proč na tom záleží a co pomáhá?",
            s["abilities"] > 0 and s["abilities_with_insights"] == s["abilities"],
            f"Větu z článků má {s['abilities_with_insights']} {ze(s['abilities'])} schopností."
            if s["abilities"] else "Nejdřív určete, na čem ve sportu záleží.",
            reverse("insight_list") + "?" + urlencode(
                {"sport": sport.pk, "stav": "vse", "zpet": "hodnoceni"}), "Poznatky"))
    return out


@login_required
def sport_chain(request):
    user = request.user
    if user.organization is None:
        messages.error(request, "Účet nemá pracoviště, přiřadí ho správce serveru.")
        return redirect("workplace")
    context = context_for(request, part="hodnoceni")
    sport = context["sport"] or (context["sports"][0] if context["sports"] else None)
    data = chain.build(sport, user, outer=entrance.is_outer()) if sport is not None else None
    return render(request, "catalog/chain.html", {
        **context, "sport": sport, "tab": "hodnoceni", "data": data,
        "questions": questions(data) if data else [],
        **(_fill_context(sport, user, data) if data else {}),
        **(_try_context(request, sport, data) if data else {}),
    })


def _try_context(request, sport, data) -> dict:
    """Zkouška na hodnotě: formulář (GET) a co by zpráva o zadané hodnotě řekla."""
    from apps.subjects.models import Subject

    metrics = list({r["metric"].pk: r["metric"] for r in data["rows"]}.values())
    trial, error = None, ""
    try:
        inputs = chain_try.read(request.GET, metrics)
        if inputs is not None:
            trial = chain_try.evaluate(sport, inputs, request.user)
    except chain_try.TryError as exc:
        error = str(exc)
    return {"try_metrics": metrics, "trial": trial, "trial_error": error,
            "try_levels": Subject.Level.choices,
            "try_form": {k: request.GET.get(k, "") for k in (
                "zk_ukazatel", "zk_hodnota", "zk_minule", "zk_pohlavi", "zk_vek", "zk_uroven",
                "zk_hmotnost")}}


def _fill_context(sport, user, data) -> dict:
    """Doplnit návrhy z knihovny: kdo smí, co by se zkusilo, průběh posledního doplnění."""
    from apps.reports import ai_models

    state = chain_fill.view_state(chain_fill.latest(sport))
    may = chain_fill.may_fill(user, sport)
    ready = may and chain_fill.available()
    preview, notes = chain_fill.plan(data) if ready and not (state and state["running"]) \
        else ([], [])
    counts = {}
    for task in preview:
        counts[task["druh"]] = counts.get(task["druh"], 0) + 1
    return {"fill": state, "may_fill": may, "fill_ready": ready,
            "fill_reason": "" if ready or not may else chain_fill.unavailable_reason(),
            "fill_preview": [(chain_fill.KIND_LABELS[k], n) for k, n in counts.items()],
            "fill_notes": notes,
            "model_choices": ai_models.choices() if ready else []}


@login_required
@require_POST
def sport_chain_fill(request):
    """Doplnit návrhy z knihovny pro sport – úkoly jeden po druhém na pozadí."""
    from apps.reports.ai_models import is_offered
    from apps.reports.narrative import plural

    context = context_for(request, part="hodnoceni")
    sport = context["sport"]
    if sport is None:
        messages.error(request, "Vyberte sport, pro který se mají návrhy doplnit.")
        return redirect("sport_chain")
    url = reverse("sport_chain") + f"?pro={sport.pk}#doplneni"
    model = request.POST.get("model", "").strip()
    try:
        fill = chain_fill.start(sport, request.user, outer=entrance.is_outer(),
                                model=model if is_offered(model) else None)
    except chain_fill.FillError as exc:
        messages.warning(request, str(exc))
        return redirect(url)
    record(request, AuditLog.Action.CREATE, fill, sport=sport.pk, ukolu=len(fill.tasks),
           model=fill.model)
    n = len(fill.tasks)
    if settings.LLM_BACKGROUND:
        messages.info(request, f"AI doplňuje návrhy pro {sport.phrase} ({n} "
                               f"{plural(n, 'úkol', 'úkoly', 'úkolů')}, jeden po druhém) – "
                               "průběh vidíte níže, stránka se po dokončení obnoví sama.")
    else:
        state = chain_fill.view_state(fill)
        messages.info(request, f"Doplňování dokončeno – úkolů: {n}, s návrhem: "
                               f"{state['found']}. Návrhy čekají ve frontách ke schválení.")
    return redirect(url)


@login_required
def sport_chain_fill_state(request, pk):
    """Průběh doplňování (HTMX dotaz); hotovo → obnovit stránku."""
    fill = get_object_or_404(SportFill.objects.select_related("sport"), pk=pk)
    if fill.sport_id not in {s.pk for s in context_for(request, part="hodnoceni")["sports"]}:
        return HttpResponse(status=404)
    chain_fill.latest(fill.sport)                  # nedokončené po restartu se uzavře
    fill.refresh_from_db()
    state = chain_fill.view_state(fill)
    if not state["running"]:
        response = HttpResponse("")
        response["HX-Refresh"] = "true"
        return response
    return render(request, "catalog/_chain_fill_progress.html", {"fill": state})
