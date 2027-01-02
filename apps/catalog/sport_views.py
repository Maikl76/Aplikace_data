"""
Stránka sportu: čtyři kroky, každý na jedné obrazovce, a vedle nich ukázka zprávy
(docs/metodika.md). Adresa ``/sporty/<pk>/?krok=2``.

Tady se jen čte. Co se na stránce změní, uloží pohled své části (balíček battery_views, nároky
demand_views, hodnoty result_views, poznatky evidence.insight_views) a vrátí se sem.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from apps.core import access, modules
from apps.subjects.models import Sport

from . import answers, battery_views, demand_views, demands, result_preview, sport_preview
from . import sport_state as state_of
from .models import ChangeThreshold
from .thresholds import user_sports


def _tests(user, sport, state) -> dict:
    batteries = battery_views.with_choices(user, sport.batteries.prefetch_related(
        "items__protocol"))
    return {"baterie": batteries, "ma_obecnou": any(not b.category for b in batteries)}


def _demands(user, sport, state) -> dict:
    return demand_views.page(user, sport)


def _values(user, sport, state) -> dict:
    """Výsledky, které se ve sportu měří: co má sport vlastní a co chybí."""
    from apps.analytics.charts import cz

    mdc = {t.metric_id: t for t in ChangeThreshold.objects.filter(
        sport=sport, kind=ChangeThreshold.Kind.MDC, status=ChangeThreshold.Status.ACTIVE)
        .select_related("metric").order_by("pk") if t.specificity == 1}

    def words(result, key) -> str:
        value = mdc.get(result.metric.pk) if key == answers.CHANGE else None
        unit = "" if result.metric.unit in ("", "-") else f" {result.metric.unit}"
        return {answers.COMPARE: "srovnání", answers.ALERT: "upozornění"}.get(key) or (
            "chyba měření" + (f" {cz(value.value, result.metric.decimals)}{unit}" if value else ""))

    def rows(results) -> list[dict]:
        out = []
        for r in results:
            todo = state_of.missing(r)
            first = next(iter(r.waiting), todo[0].key if todo else "")
            band = ["cílové pásmo"] if r.metric.pk in state.bands else []
            out.append({"metric": r.metric, "own": band + [words(r, key) for key in r.own],
                        "waiting": r.waiting, "missing": todo,
                        "url": answers.result_url(r.metric, first, sport=sport)})
        return out

    return {"vysledky": rows(state.results), "dalsi_vysledky": rows(state.extra)}


def _training(user, sport, state) -> dict:
    """Poznatky z článků: návrhy ke schválení a pak po schopnostech, co je schválené."""
    from apps.evidence import insight_views
    from apps.evidence.models import Insight

    missing = {a.pk for a in state_of.training_missing(state)}
    abilities = {d.ability_id: d.ability for d in state.demands}
    shown = [i for found in state.insights.values() for i in found
             # obecné poznatky ke schopnosti, na které ve sportu nezáleží, sem nepatří
             if i.ability_id in abilities or i.sport_id == sport.pk]
    context = insight_views.cards(user, shown, insight_views._sports(user))
    waiting, approved = [], {}
    for item in context.pop("items"):
        insight = item["insight"]
        if insight.status == Insight.Status.PROPOSED:
            waiting.append(item)
        else:
            approved.setdefault(insight.ability_id, []).append(item)
    groups = [{"ability": ability, "missing": pk in missing,
               "rady": [i for i in approved.get(pk, []) if i["insight"].is_training],
               "proc": [i for i in approved.get(pk, []) if not i["insight"].is_training]}
              for pk, ability in abilities.items()]
    for group in groups:
        group["s_planem"] = sum(1 for i in group["rady"] if i["insight"].plan)
    return {**context, "navrhy": waiting, "schopnosti": groups, "zpet_sport": sport,
            "ostatni": [i for pk, found in approved.items() if pk not in abilities for i in found]}


PARTS = {state_of.TESTS: _tests, state_of.DEMANDS: _demands, state_of.VALUES: _values,
         state_of.TRAINING: _training}


@login_required
def moved(request):
    """Dřívější seznamy norem, MDC, popisů a odpovědností: u sportu jeho hodnoty, jinak produkty."""
    wanted = request.GET.get("pro") or ""
    sport = next((s for s in user_sports(request.user) if str(s.pk) == wanted), None)
    return redirect(state_of.sport_url(sport, state_of.VALUES) if sport else "products")


@login_required
def sport_detail(request, pk):
    from apps.analytics.compare import MONTHS_LOCATIVE

    user, org = request.user, request.user.organization
    sport = get_object_or_404(Sport.objects.for_user(user), pk=pk)
    if org is None:
        messages.error(request, "Účet nemá pracoviště, přiřadí ho správce serveru.")
        return redirect("workplace")
    state = state_of.sport(user, sport)
    step = request.GET.get("krok") or ""
    step = step if step in state.todo else state.step
    keys = list(state.todo)
    after = keys[keys.index(step) + 1:]
    context = {
        "sport": sport, "state": state, "step": step, "muze": demands.may_edit(user, sport),
        "steps_nav": [{"key": key, "n": n, "title": state_of.TITLES[key],
                       "done": not state.todo[key], "current": key == step}
                      for n, key in enumerate(keys, start=1)],
        "dalsi_krok": after[0] if after else "",
        "hodnoceni": modules.used("hodnoceni", sport, org),
        "nepouziva_se": [m.label for m in modules.MODULES
                         if m.key != "mdc" and not modules.used(m.key, sport, org)],
        "kinds": Sport.Kind.choices, "months": list(enumerate(MONTHS_LOCATIVE, start=1)),
        "may_add_sport": access.may_add_sport(user), **PARTS[step](user, sport, state)}
    if state_of.DEMANDS in state.todo:
        context["ukazka"] = sport_preview.build(sport, user)
    elif shown := state.next_result or next(iter(state.results), None):
        context["preview"] = result_preview.build(shown.metric, user, sport=sport)
    return render(request, "catalog/sport.html", context)
