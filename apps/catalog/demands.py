"""
Nároky sportu – zápis a přehled pro stránku Metodika testování → Další nastavení → Nároky sportu.

Nárok sportu říká, která schopnost ve sportu rozhoduje, jak moc, proč a kterými ukazateli
se měří (případně s cílovým pásmem). Zpráva z toho sestaví část „Co to znamená pro váš
sport“ (apps.reports.sport_profile). Nároky spravuje **metodik sportu** (sport v rozsahu
účtu a nastavení sportů) nebo správce; do zpráv jdou až **schválené** (stav platí).

Ukazatele se k nové schopnosti předvyplní z ukazatelů, které k ní patří (seznam
v seed_data.ABILITIES) a které se ve sportu opravdu měří (testy v balíčcích pro sport).
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import protocol_setup
from .models import Ability, DemandIndicator, MetricDef, Norm, SportDemand

Status = SportDemand.Status
MAX_INDICATORS = 6          # ukazatelů u jedné schopnosti (zpráva ukáže nejvýš čtyři řádky)
MAX_WHY = 400


def may_edit(user, sport) -> bool:
    """Nároky sportu spravuje správce, nebo metodik toho sportu."""
    from apps.core import access

    if sport is None:
        return False
    if access.manage(user):
        return True
    return protocol_setup.can_edit_sports(user) and access.sport_allowed(user, sport.pk)


def abilities(organization):
    """Schopnosti, které pracoviště vidí: sdílené a vlastní."""
    return (Ability.objects.filter(is_active=True)
            .filter(Q(organization__isnull=True) | Q(organization=organization))
            .order_by("order", "name"))


def battery_metric_ids(sport) -> set[int]:
    """Ukazatele, které se ve sportu měří – z testů v balíčcích pro sport."""
    return set(MetricDef.objects.filter(
        protocol_metrics__protocol__battery_items__battery__sport=sport)
        .values_list("pk", flat=True))


def seed_codes(ability) -> list[str]:
    """Ukazatele, které k schopnosti patří podle podkladů aplikace (kódy, v pořadí)."""
    from .seed_data import ABILITIES

    return next((list(codes) for code, _, _, codes in ABILITIES if code == ability.code), [])


def suggested_metrics(ability, sport) -> list[MetricDef]:
    """Ukazatele k předvyplnění: patří k schopnosti a ve sportu se měří."""
    codes = seed_codes(ability)
    measured = battery_metric_ids(sport)
    found = {m.code: m for m in protocol_setup.available_metrics(sport.organization)
             .filter(code__in=codes) if m.pk in measured}
    return [found[code] for code in codes if code in found]


def _person(user) -> str:
    return user.get_full_name() if user is not None else ""


@transaction.atomic
def propose(sport, ability, *, user, importance=SportDemand.Importance.IMPORTANT,
            why: str = "") -> SportDemand:
    """Nový návrh nároku s předvyplněnými ukazateli (jen těmi, které se ve sportu měří)."""
    demand = SportDemand.objects.create(
        sport=sport, ability=ability, importance=importance, why=why.strip()[:MAX_WHY],
        status=Status.PROPOSED, proposed_by=user, proposed_by_name=_person(user))
    for order, metric in enumerate(suggested_metrics(ability, sport)[:MAX_INDICATORS]):
        DemandIndicator.objects.create(demand=demand, metric=metric, order=order)
    return demand


def missing_abilities(sport):
    """Schopnosti, které sport ještě nemá."""
    taken = SportDemand.objects.filter(sport=sport).values_list("ability_id", flat=True)
    return abilities(sport.organization).exclude(pk__in=list(taken))


def from_battery(sport) -> list[Ability]:
    """Schopnosti, které jdou navrhnout podle balíčku: mají ukazatel, který se ve sportu měří."""
    return [a for a in missing_abilities(sport) if suggested_metrics(a, sport)]


def propose_from_battery(sport, *, user) -> list[SportDemand]:
    return [propose(sport, ability, user=user) for ability in from_battery(sport)]


def _number(raw):
    # „1 250,5“ i s pevnou mezerou (tak číslo vypíše šablona) → 1250.5
    raw = "".join((raw or "").split()).replace(",", ".").replace("−", "-")
    return float(raw) if raw else None


@transaction.atomic
def save(demand, post, *, organization) -> list[str]:
    """
    Uloží formulář nároku: důležitost, proč, poznámku, cílová pásma ukazatelů, odebrané
    a nový ukazatel. Vrací chyby (při chybě se neuloží nic).
    """
    errors = []
    try:
        importance = int(post.get("importance") or demand.importance)
    except ValueError:
        importance = None
    if importance not in SportDemand.Importance.values:
        errors.append("Vyberte důležitost schopnosti.")

    def band(prefix, label):
        try:
            low, high = _number(post.get(f"od_{prefix}")), _number(post.get(f"do_{prefix}"))
        except ValueError:
            errors.append(f"{label}: cílové pásmo zadejte jako čísla (např. 0,60 a 0,80).")
            return None, None
        if low is not None and high is not None and low >= high:
            errors.append(f"{label}: cílové pásmo „od“ musí být menší než „do“.")
        return low, high

    updates, removed = [], []
    for item in demand.indicators.select_related("metric"):
        if post.get(f"odebrat_{item.pk}"):
            removed.append(item)
            continue
        low, high = band(item.pk, item.metric.name)
        updates.append((item, low, high,
                        " ".join((post.get(f"zdroj_{item.pk}") or "").split())[:300]))
    new_metric = None
    if raw := (post.get("novy_ukazatel") or "").strip():
        new_metric = protocol_setup.available_metrics(organization).filter(pk=raw).first() \
            if raw.isdigit() else None
        if new_metric is None:
            errors.append("Vybraný ukazatel v katalogu není.")
        elif any(item.metric_id == new_metric.pk for item, *_ in updates):
            errors.append(f"{new_metric.name} už u schopnosti je.")
            new_metric = None
        elif len(updates) >= MAX_INDICATORS:
            errors.append(f"U jedné schopnosti je nejvýš {MAX_INDICATORS} ukazatelů.")
            new_metric = None
    new_low, new_high = band("novy", new_metric.name) if new_metric else (None, None)
    if errors:
        transaction.set_rollback(True)
        return errors

    demand.importance = importance
    demand.why = " ".join((post.get("why") or "").split())[:MAX_WHY]
    demand.note = (post.get("note") or "").strip()[:1000]
    demand.rests_on = [code for code in other_abilities(demand) if code in post.getlist("stoji_na")]
    demand.save(update_fields=["importance", "why", "note", "rests_on", "updated_at"])
    for item in removed:
        item.delete()
    for item, low, high, source in updates:
        item.target_low, item.target_high = low, high
        item.target_source = source if (low is not None or high is not None) else ""
        item.save(update_fields=["target_low", "target_high", "target_source"])
    if new_metric is not None:
        DemandIndicator.objects.create(
            demand=demand, metric=new_metric, target_low=new_low, target_high=new_high,
            target_source=" ".join((post.get("zdroj_novy") or "").split())[:300]
            if (new_low is not None or new_high is not None) else "",
            order=max((item.order for item, *_ in updates), default=-1) + 1)
    return []


def other_abilities(demand) -> dict[str, str]:
    """{kód: název} ostatních schopností sportu – na kterých z nich tahle může stát."""
    return dict(SportDemand.objects.filter(sport=demand.sport).exclude(pk=demand.pk)
                .exclude(status=Status.RETIRED).values_list("ability__code", "ability__name"))


def approve(demand, *, user) -> str:
    """Návrh nebo vyřazený nárok začne platit; bez ukazatele ne. Vrací chybu, nebo ""."""
    if not demand.indicators.exists():
        return (f"{demand.ability.name}: přidejte aspoň jeden ukazatel – bez něj zpráva nemá "
                "podle čeho schopnost posoudit.")
    demand.status = Status.ACTIVE
    demand.decided_by, demand.decided_by_name = user, _person(user)
    demand.decided_at = timezone.now()
    demand.save(update_fields=["status", "decided_by", "decided_by_name", "decided_at",
                               "updated_at"])
    return ""


def retire(demand, *, user) -> None:
    demand.status = Status.RETIRED
    demand.decided_by, demand.decided_by_name = user, _person(user)
    demand.decided_at = timezone.now()
    demand.save(update_fields=["status", "decided_by", "decided_by_name", "decided_at",
                               "updated_at"])


# --- přehled pro stránku --------------------------------------------------------------

def rows(sport) -> list[dict]:
    """
    Nároky sportu pro stránku: platné, návrhy, vyřazené – u každého ukazatele, zda se ve
    sportu měří a o co se postavení opře (cílové pásmo, norma, nebo zatím nic).
    """
    demands = list(SportDemand.objects.filter(sport=sport).select_related("ability")
                   .prefetch_related("indicators__metric"))
    measured = battery_metric_ids(sport)
    metric_ids = {i.metric_id for d in demands for i in d.indicators.all()}
    norms: dict[int, int] = {}
    for metric_id in (Norm.objects.filter(metric_id__in=metric_ids, status=Norm.Status.ACTIVE)
                      .filter(Q(organization__isnull=True) | Q(organization=sport.organization))
                      .filter(Q(sport__isnull=True) | Q(sport=sport))
                      .values_list("metric_id", flat=True)):
        norms[metric_id] = norms.get(metric_id, 0) + 1
    order = {Status.ACTIVE: 0, Status.PROPOSED: 1, Status.RETIRED: 2}
    out = []
    for demand in sorted(demands, key=lambda d: (order[d.status], -d.importance,
                                                 d.ability.order, d.ability.name)):
        indicators = []
        for item in demand.indicators.all():
            if item.has_target:
                basis, kind = f"cílové pásmo {item.target_label}", "pasmo"
            elif norms.get(item.metric_id):
                basis, kind = f"norma ({norms[item.metric_id]})", "norma"
            else:
                basis, kind = "bez pásma i normy – postavení nepůjde posoudit", "nic"
            indicators.append({"item": item, "metric": item.metric, "basis": basis,
                               "basis_kind": kind, "measured": item.metric_id in measured})
        out.append({"demand": demand, "indicators": indicators,
                    "others": [(d.ability.code, d.ability.name, d.ability.code in demand.rests_on)
                               for d in demands if d is not demand and d.status != Status.RETIRED],
                    "no_basis": sum(i["basis_kind"] == "nic" for i in indicators),
                    "not_measured": sum(not i["measured"] for i in indicators)})
    return out


def overview(sports) -> list[dict]:
    """Přehled sportů bez vybraného sportu: kolik nároků platí a kolik čeká."""
    counts: dict = {}
    for sport_id, status in SportDemand.objects.filter(sport__in=sports).values_list(
            "sport_id", "status"):
        counts.setdefault(sport_id, {s: 0 for s in Status.values})[status] += 1
    return [{"sport": sport,
             "active": counts.get(sport.pk, {}).get(Status.ACTIVE, 0),
             "proposed": counts.get(sport.pk, {}).get(Status.PROPOSED, 0)}
            for sport in sports]
