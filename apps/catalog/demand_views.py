"""
Sport → Na čem záleží: které schopnosti rozhodují, jak moc, proč a čím se měří.

Ukládání formulářů druhého kroku stránky sportu (sport_views.py). Číst smí každý z laboratoře,
měnit metodik sportu nebo správce (apps.catalog.demands.may_edit). Co je schválené (stav platí),
jde hned do konceptů zpráv; vydané zprávy se nemění.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from apps.core.audit import record
from apps.core.models import AuditLog

from . import demand_seeds, demands, protocol_setup
from .models import SportDemand
from .sport_state import DEMANDS, sport_url
from .threshold_views import context_for

DENIED = "Nároky sportu nastavuje metodik toho sportu nebo správce."


def _url(sport, anchor="") -> str:
    return sport_url(sport, DEMANDS, anchor)


def _denied(request):
    return render(request, "core/odepreno.html", {"duvod": DENIED}, status=403)


def _post(request, sport):
    user = request.user
    if not demands.may_edit(user, sport):
        return _denied(request)
    action = request.POST.get("akce", "")
    if action == "podklady":
        counts = demand_seeds.load(sport, user=user)
        if counts["demands"] or counts["insights"]:
            record(request, AuditLog.Action.CREATE, sport, nastaveni="naroky_sportu",
                   podklady=True, naroky=counts["demands"], poznatky=counts["insights"])
            messages.success(
                request, f"Z podkladů aplikace načteno jako návrh: schopností {counts['demands']}, "
                         f"poznatků z článků {counts['insights']}. Zkontrolujte je a schvalte.")
        else:
            messages.info(request, "Podklady aplikace už nic nového nenabízejí.")
        return redirect(_url(sport, "naroky"))
    if action == "navrhnout":
        created = demands.propose_from_battery(sport, user=user)
        for demand in created:
            record(request, AuditLog.Action.CREATE, demand, sport=sport.name,
                   schopnost=demand.ability.name, navrh="podle balíčku")
        if created:
            messages.success(request, f"Schopnosti navržené podle testů v balíčku: {len(created)} "
                                      "– u každé nastavte důležitost a schvalte ji.")
        else:
            messages.info(request, "Podle testů v balíčku už není co navrhnout.")
        return redirect(_url(sport, "naroky"))
    if action == "pridat":
        ability = demands.missing_abilities(sport).filter(
            pk=request.POST.get("ability") or 0).first()
        if ability is None:
            messages.error(request, "Vyberte schopnost, kterou sport ještě nemá.")
            return redirect(_url(sport, "pridat"))
        try:
            importance = int(request.POST.get("importance") or 0)
        except ValueError:
            importance = 0
        if importance not in SportDemand.Importance.values:
            importance = SportDemand.Importance.IMPORTANT
        demand = demands.propose(sport, ability, user=user, importance=importance)
        record(request, AuditLog.Action.CREATE, demand, sport=sport.name,
               schopnost=ability.name)
        if demand.indicators.exists():
            messages.success(request, f"{ability.name} přidána jako návrh – zkontrolujte "
                                      "ukazatele a schvalte ji.")
        else:
            messages.warning(request, f"{ability.name} přidána, ale žádný její obvyklý ukazatel "
                                      f"se v balíčcích pro {sport.phrase} neměří – vyberte "
                                      "ukazatel ručně, nebo doplňte test do balíčku.")
        return redirect(_url(sport, f"narok-{demand.pk}"))

    demand = SportDemand.objects.filter(sport=sport, pk=request.POST.get("narok") or 0).first()
    if demand is None:
        messages.error(request, "Nárok už neexistuje.")
        return redirect(_url(sport, "naroky"))
    name = demand.ability.name
    if action == "smazat":
        if demand.is_active:
            messages.error(request, f"{name}: platný nárok nejdřív vyřaďte.")
        else:
            record(request, AuditLog.Action.DELETE, demand, sport=sport.name, schopnost=name)
            demand.delete()
            messages.success(request, f"{name}: návrh smazán.")
        return redirect(_url(sport, "naroky"))
    if action == "vyradit":
        demands.retire(demand, user=user)
        record(request, AuditLog.Action.UPDATE, demand, sport=sport.name, schopnost=name,
               stav="vyřazeno")
        messages.success(request, f"{name} vyřazena, v nových zprávách už nebude.")
        return redirect(_url(sport, "naroky"))
    if action in ("ulozit", "schvalit"):
        errors = demands.save(demand, request.POST, organization=user.organization)
        if errors:
            for error in errors:
                messages.error(request, f"{name}: {error}")
            return redirect(_url(sport, f"narok-{demand.pk}"))
        demand.refresh_from_db()
        if action == "schvalit":
            if error := demands.approve(demand, user=user):
                messages.error(request, error)
                return redirect(_url(sport, f"narok-{demand.pk}"))
            messages.success(request, f"{name}: schváleno, platí pro nové zprávy "
                                      f"({sport.name}).")
        else:
            messages.success(request, f"{name}: uloženo.")
        record(request, AuditLog.Action.UPDATE, demand, sport=sport.name, schopnost=name,
               dulezitost=demand.get_importance_display(), stav=demand.get_status_display(),
               ukazatele=[i.metric.code for i in demand.indicators.select_related("metric")])
        if action == "schvalit":            # rovnou na další návrh, který čeká
            waiting = [r["demand"] for r in demands.rows(sport)
                       if r["demand"].status == SportDemand.Status.PROPOSED]
            return redirect(_url(sport, f"narok-{waiting[0].pk}" if waiting else "naroky"))
        return redirect(_url(sport, f"narok-{demand.pk}"))
    messages.error(request, "Neznámá akce.")
    return redirect(_url(sport))


@login_required
def sport_demands(request):
    """Uloží formulář nároků; otevřená adresa (dřív stránka Nároky sportu) vede ke sportu."""
    sport = context_for(request, part="naroky")["sport"]
    if request.method == "POST" and sport is not None:
        return _post(request, sport)
    return redirect(_url(sport) if sport is not None else "sport_list")


def page(user, sport) -> dict:
    """Druhý krok stránky sportu: schopnosti s výsledky a co jde přidat."""
    items = demands.rows(sport)
    measured = demands.battery_metric_ids(sport)
    metrics = list(protocol_setup.available_metrics(user.organization))
    may_edit = demands.may_edit(user, sport)
    from apps.evidence import insights

    found = insights.for_sport(sport)
    for row in items:                 # schválené poznatky z článků ke schopnosti (i obecné)
        row["insights"] = found["approved"].get(row["demand"].ability_id, [])
    return {
        "rows": items, "may_edit": may_edit, "importances": SportDemand.Importance.choices,
        "proposed": [r for r in items if r["demand"].status == SportDemand.Status.PROPOSED],
        "missing": list(demands.missing_abilities(sport)),
        "from_battery": demands.from_battery(sport) if may_edit else [],
        # ukazatele k výběru: nejdřív ty, které se ve sportu měří
        "metrics_measured": [m for m in metrics if m.pk in measured],
        "metrics_other": [m for m in metrics if m.pk not in measured],
        "max_indicators": demands.MAX_INDICATORS,
        # připravený návrh z repozitáře (katalog/naroky) – nabídne se, nenačítá se sám
        "seed": demand_seeds.pending(sport) if may_edit else None,
    }
