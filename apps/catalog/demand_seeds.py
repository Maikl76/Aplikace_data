"""
Podklady aplikace pro nároky sportu – soubory katalog/naroky/*.json.

Pro některé sporty je v repozitáři připravený **návrh**: které schopnosti sport vyžaduje
(s důležitostí, větou proč a ukazateli) a poznatky z článků knihovny s doslovnou větou ze
zdroje. Nic z toho se nenačítá samo – na stránce Nároky sportu je nabídne tlačítko a načtou
se jako **návrhy**: důležitost, věty i poznatky zkontroluje a schválí metodik sportu.

Načtení jen doplňuje, co chybí: schopnost, kterou sport už má (v jakémkoli stavu), ani
poznatek, který z článku pro tu schopnost už je (i zamítnutý), se nezakládá znovu.
Cílová pásma podklady neobsahují – čísla si laboratoř doplní sama, nebo platí normy.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.db import transaction

from . import demands, protocol_setup
from .models import DemandIndicator, SportDemand

FOLDER = Path(settings.BASE_DIR) / "katalog" / "naroky"
FORMAT = "naroky/1"
PROPOSER = "podklady aplikace"


@lru_cache(maxsize=1)
def _files() -> tuple[dict, ...]:
    out = []
    for path in sorted(FOLDER.glob("*.json")) if FOLDER.is_dir() else []:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("format") == FORMAT:
            out.append(data)
    return tuple(out)


def for_sport(sport) -> dict | None:
    """Podklady pro sport (podle kódu nebo názvu), nebo None."""
    code, name = sport.code.lower(), sport.name.strip().lower()
    for data in _files():
        target = data.get("sport") or {}
        names = [str(n).strip().lower() for n in target.get("names") or []]
        if code == str(target.get("code") or "").lower() or name in names:
            return data
    return None


def _article(key: dict):
    from apps.evidence.management.commands.nacist_clanky import find_existing

    return find_existing({"doi": key.get("doi"), "pmid": key.get("pmid"),
                          "title": key.get("title") or "", "year": key.get("year")})


def _missing(sport, data) -> tuple[list, list]:
    """Co z podkladů sport ještě nemá: (nároky, poznatky s nalezeným článkem a schopností)."""
    from apps.evidence.models import Insight

    abilities = {a.code: a for a in demands.abilities(sport.organization)}
    taken = set(SportDemand.objects.filter(sport=sport).values_list("ability__code", flat=True))
    new_demands = [(abilities[item["schopnost"]], item) for item in data.get("naroky", [])
                   if item["schopnost"] in abilities and item["schopnost"] not in taken]
    new_insights = []
    for item in data.get("poznatky", []):
        if item.get("druh") not in Insight.Kind.values:
            continue
        ability = abilities.get(item["schopnost"])
        article = _article(item["clanek"]) if ability is not None else None
        if article is None:
            continue
        if Insight.objects.filter(article=article, kind=item["druh"], ability=ability,
                                  sport=sport).exists():
            continue
        new_insights.append((article, ability, item))
    return new_demands, new_insights


def pending(sport) -> dict | None:
    """Kolik návrhů podklady pro sport nabízejí (None = žádné podklady nebo nic nového)."""
    data = for_sport(sport)
    if data is None:
        return None
    new_demands, new_insights = _missing(sport, data)
    if not new_demands and not new_insights:
        return None
    return {"demands": len(new_demands), "insights": len(new_insights),
            "popis": data.get("popis", "")}


@transaction.atomic
def load(sport, *, user=None) -> dict:
    """Načte chybějící návrhy z podkladů. Vrací počty {"demands", "insights"}."""
    from apps.evidence import insights as insight_rules
    from apps.evidence.models import Insight

    data = for_sport(sport)
    if data is None:
        return {"demands": 0, "insights": 0}
    new_demands, new_insights = _missing(sport, data)
    metrics = {m.code: m for m in protocol_setup.available_metrics(sport.organization)}
    importances = set(SportDemand.Importance.values)
    for ability, item in new_demands:
        importance = item.get("dulezitost")
        demand = SportDemand.objects.create(
            sport=sport, ability=ability, why=str(item.get("proc") or "")[:demands.MAX_WHY],
            importance=importance if importance in importances
            else SportDemand.Importance.IMPORTANT,
            status=SportDemand.Status.PROPOSED, proposed_by=user, proposed_by_name=PROPOSER)
        codes = [c for c in item.get("ukazatele") or [] if c in metrics]
        for order, code in enumerate(codes[:demands.MAX_INDICATORS]):
            DemandIndicator.objects.create(demand=demand, metric=metrics[code], order=order)
    for article, ability, item in new_insights:
        insight = Insight(
            article=article, kind=item["druh"], sport=sport, ability=ability,
            statement=str(item.get("zjisteni") or "")[:insight_rules.MAX_STATEMENT],
            client_text=str(item.get("pro_klienta") or "")[:insight_rules.MAX_CLIENT],
            quote=str(item.get("citace") or "")[:insight_rules.MAX_QUOTE],
            status=Insight.Status.PROPOSED, source=Insight.Source.SEED,
            proposed_by_name=PROPOSER)
        insight.quote_verified = insight_rules.verify_quote(insight)
        insight.save()
    return {"demands": len(new_demands), "insights": len(new_insights)}
