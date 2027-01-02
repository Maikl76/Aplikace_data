"""
Stránka sportu → Další možnosti → Hodnocení sportu: jak spolu souvisí nároky sportu, postavení
(cílové pásmo, norma, interní reference), změna (MDC a SWC), pravidla, poznatky
a genetika pro jeden sport (apps/catalog/chain.py, docs/hodnoceni-sportu.md).
"""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.core import entrance
from apps.core.audit import record
from apps.core.models import AuditLog
from apps.reports.narrative import plural

from . import chain, chain_fill, chain_try
from .models import SportFill
from .threshold_views import context_for


@login_required
def sport_chain(request):
    user = request.user
    if user.organization is None:
        messages.error(request, "Účet nemá pracoviště, přiřadí ho správce serveru.")
        return redirect("workplace")
    sport = context_for(request, part="hodnoceni")["sport"]
    if sport is None:
        return redirect("sport_list")
    data = chain.build(sport, user, outer=entrance.is_outer())
    return render(request, "catalog/chain.html", {
        "sport": sport, "data": data, **_fill_context(sport, user, data),
        **_try_context(request, sport, data)})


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
