"""
Ukázka na stránce sportu: co by zpráva řekla smyšlenému klientovi v části „Co to znamená pro
váš sport“ (docs/metodika.md).

Počítají ji stejné funkce jako zprávu (reports.results, reports.sport_profile), jen nad
smyšlenými hodnotami: nejdůležitější schopnost, kterou jde posoudit, je rezervou a další silnou
stránkou, aby bylo vidět obojí i cíl a plán. Srovnání s našimi klienty je jen v laboratoři.
"""

from __future__ import annotations

from types import SimpleNamespace

from django.db.models import Q
from django.utils import timezone

from .chain_try import Inputs, own_data_org, result_row, stand_in
from .models import Direction, Norm, SportDemand
from .result_preview import Person, _from_norm
from .sport_state import DEMANDS, TRAINING, VALUES

LABELS = (("silne", "Silné stránky"), ("rezervy", "Kde je rezerva"))


def _fits(norm, person: Person) -> bool:
    return (norm.sex in ("", person.sex)
            and (norm.age_min or 0) <= person.age <= (norm.age_max or 200))


def _band(row, item) -> tuple | None:
    """Běžné rozmezí výsledku ve stejném pořadí, v jakém o postavení rozhoduje zpráva."""
    from apps.reports import sentences

    if row["own"] is not None:
        return row["own"].p25, row["own"].p75
    return sentences.middle_half(row) or (
        (item.target_low, item.target_high) if item.has_target else None)


def _value(metric, band: tuple, better: int) -> float:
    """Hodnota o kousek horší (−1), uvnitř (0), nebo lepší (1) než běžné rozmezí."""
    low, high = band
    width = high - low if None not in band else abs(high if low is None else low) / 2 or 1.0
    place = -better if metric.direction == Direction.LOWER else better
    if metric.direction not in (Direction.HIGHER, Direction.LOWER):
        place = min(place, 0) if low is not None else -place     # mimo pásmo je vždycky rezerva
    if place < 0 and low is not None:
        value = low - width / 5
    elif place > 0 and high is not None:
        value = high + width / 5
    elif None in band:
        value = low + width / 5 if high is None else high - width / 5
    else:
        value = (low + high) / 2
    return round(value, metric.decimals)


def build(sport, user) -> dict:
    """Pro koho ukázka je a její řádky: věta zprávy, nebo co zpráva zatím neřekne."""
    from apps.analytics.services import NormIndex
    from apps.reports import sport_profile

    org, day = user.organization, timezone.localdate()
    demands = list(SportDemand.objects.filter(sport=sport, status=SportDemand.Status.ACTIVE)
                   .select_related("ability").prefetch_related("indicators__metric"))
    metrics = [i.metric_id for d in demands for i in d.indicators.all()]
    norms = sorted((n for n in Norm.objects.filter(
        Q(organization__isnull=True) | Q(organization=org), Q(sport__isnull=True) | Q(sport=sport),
        metric__in=metrics, status=Norm.Status.ACTIVE).select_related("sport", "protocol")
        .order_by("pk") if n.is_usable), key=lambda n: n.sport_id is None)
    # klient, na kterého sedí hodnoty co nejvíc výsledků
    person = max((_from_norm(n) for n in norms), default=Person(), key=lambda p: len(
        {n.metric_id for n in norms if _fits(n, p)}))
    person.sport = sport
    index = NormIndex(own_data=own_data_org(user), own_metrics=metrics)
    subject = stand_in(getattr(org, "pk", None), sport,
                       Inputs(None, 0, None, person.sex, person.age, person.level, person.mass), day)

    def row_for(item, value=0.0):
        norm = next((n for n in norms if n.metric_id == item.metric_id and _fits(n, person)), None)
        where = {k: getattr(norm, k) for k in ("side", "mode", "speed")} if norm else None
        inputs = Inputs(item.metric, value, None, person.sex, person.age, person.level, person.mass)
        return result_row(item.metric, inputs, subject, day, norms=index, qualifiers=where,
                          protocol=norm.protocol if norm else None)

    rows, better = {}, [-1, 1]
    for demand in demands:
        bands = [(item, _band(row_for(item), item)) for item in demand.indicators.all()
                 if item.metric_id not in rows]
        place = better.pop(0) if better and any(band for _, band in bands) else 0
        for item, band in bands:
            if band:
                rows[item.metric_id] = row_for(item, _value(item.metric, band, place))
    profile = sport_profile.build(SimpleNamespace(subject=subject, organization=org, date=day),
                                  rows=list(rows.values()), asymmetries=[])
    return {"who": person.words, "is_sport": sport.is_sport, "lines": _lines(demands, profile)}


def _lines(demands: list, profile: dict | None) -> list[dict]:
    if not demands or profile is None:
        return [{"steps": (DEMANDS,), "missing": "v čem je klient silný a kde má rezervu"}]
    parts = profile["parts"]
    out = [{"steps": (DEMANDS, VALUES), "label": label, "text": text}
           for key, label in LABELS for text in parts[key][:1]]
    if not out:
        return [{"steps": (VALUES,), "missing": "v čem je klient silný a kde má rezervu, "
                                                "protože k výsledkům chybí srovnání"}]
    out += [{"steps": (TRAINING,), "label": "Priority na další období", "text": text}
            for text in parts["priority"][:1]]
    first = next((a for a in profile["abilities"] if a["ability"] in profile["priorities"][:1]),
                 None)
    if first is not None and not first["training"]:
        out.append({"steps": (TRAINING,), "missing": "co v tréninku pomáhá"})
    return out
