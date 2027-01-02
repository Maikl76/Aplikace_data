"""
Ukázka zprávy u nastavení výsledku (docs/metodika.md): co by zpráva řekla smyšlenému
klientovi, a co zatím ne.

Věty skládají stejné funkce jako zpráva (reports.sentences, reports.results, rules.engine),
takže metodik vidí přesně to, co klient dostane. Smyšlený klient se vybere tak, aby na něj
vybrané hodnoty platily (pohlaví, věk, sport), a hodnota tak, aby bylo vidět i upozornění.
Na stránce výsledku je z toho, pro koho se odpovídá (``sport``). O skutečných klientech se
nečte nic; srovnání s našimi klienty je jen v laboratoři.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import cache

from django.db.models import Q
from django.utils import timezone

from apps.core.cestina import maly_zacatek

from . import answers
from .answers import ALERT, CHANGE, COMPARE, MEANING
from .chain_try import Inputs, own_data_org, result_row, rules_for, stand_in
from .models import ChangeThreshold, Direction, Norm, ReviewStatus

MAX_PEOPLE = 12                    # kolik skupin se zkouší, než se vybere klient do ukázky
ANYONE = object()                  # ukázka produktu: klient kteréhokoli sportu


@dataclass
class Person:
    """Smyšlený klient: pohlaví, věk, sport – a kde se měří (strana, režim, test)."""

    sex: str = "F"
    age: int = 24
    level: str = ""
    mass: float | None = None
    sport: object = None
    qualifiers: dict = field(default_factory=dict)
    protocol: object = None
    norm: object = None

    @property
    def words(self) -> str:
        who = {"F": "klientka", "M": "klient"}.get(self.sex, "klient")
        text = f"{'smyšlená' if self.sex == 'F' else 'smyšlený'} {who}, {self.age} let"
        return text + (f", {self.sport.name.lower()}" if self.sport is not None else "")


def _from_norm(norm) -> Person:
    low, high = norm.age_min, norm.age_max
    age = ((low + high) // 2 if low and high else low + 2 if low else max(high - 2, 5) if high
           else 24)
    masses = [m for m in (norm.mass_min, norm.mass_max) if m is not None]
    return Person(norm.sex or "F", age, norm.level, sum(masses) / len(masses) if masses else None,
                  norm.sport, {"side": norm.side, "mode": norm.mode, "speed": norm.speed},
                  norm.protocol, norm)


def _from_group(group: dict) -> Person:
    from apps.subjects.models import Sport

    sport = Sport.objects.filter(pk=group["sport_id"]).first() if group["sport_id"] else None
    return Person(group["sex"], group["age"], group["level"], None, sport, group["qualifiers"])


def _with_own_value(metric) -> set:
    """Sporty (pk), které u výsledku mají vlastní normu nebo chybu měření."""
    return {pk for model in (Norm, ChangeThreshold) for pk in model.objects.filter(
        metric=metric, status=ReviewStatus.ACTIVE, sport__isnull=False)
        .values_list("sport_id", flat=True)}


def _worse(metric, value: float, step: float) -> float:
    """O ``step`` horší hodnota (u ukazatele bez směru nižší)."""
    return value + step if metric.direction == Direction.LOWER else value - step


def _value(metric, rules, norm, mdc) -> float:
    """Hodnota do ukázky: taková, u které se ukáže upozornění; jinak běžná."""
    from apps.rules import simple

    small = 10 ** -metric.decimals
    for rule in rules:
        s = rule.sentence
        if s.kind == simple.METRIC and s.op != simple.WORSE:
            step = max(abs(s.value) * 0.05, small)
            return s.value - step if s.op in ("<", "<=") else s.value + step
    alert = any(r.sentence.op == simple.WORSE for r in rules)
    if norm is not None and norm.has_sd:
        return _worse(metric, norm.mean, norm.sd * (1.0 if alert else 0.4))
    if norm is not None:
        points = dict(norm.percentile_points())
        return points.get(50) or sum(points.values()) / len(points)
    if metric.plausible_min is not None and metric.plausible_max is not None:
        return metric.plausible_min + 0.35 * (metric.plausible_max - metric.plausible_min)
    return mdc * 12 if mdc else 10.0


def _previous(metric, value: float, mdc) -> float:
    """Minulá hodnota: změna větší než chyba měření, ať je věta o skutečné změně vidět."""
    small = 10 ** -metric.decimals
    step = max(1.35 * mdc, mdc + small) if mdc else max(abs(value) * 0.1, small)
    return _worse(metric, value, -step)


def build(metric, user, *, state=None, current: str = "", sport=ANYONE) -> dict:
    """
    Ukázka: hodnota smyšleného klienta a ke každé otázce věta (věty) zprávy, nebo co zpráva
    zatím neřekne. ``current`` = otázka, kterou metodik právě nastavuje (zvýrazní se).
    ``sport`` = klient tohoto sportu, None = klient, pro kterého platí jen společné hodnoty.
    """
    from apps.analytics.services import NormIndex
    from apps.core import modules
    from apps.reports import sentences
    from apps.rules import simple
    from apps.subjects.models import Sport

    from . import thresholds
    from .threshold_views import sport_value

    org, day = user.organization, timezone.localdate()
    scope = None if sport is ANYONE else sport
    state = state or answers.result(user, metric, scope)
    rules = [r for r in simple.about(metric, org, statuses=("platna",)) if r.sentence is not None
             and r.applies_to_sport_id in (None, getattr(scope, "pk", None))]
    index = NormIndex(own_data=own_data_org(user), own_metrics=[metric.pk])

    people = [_from_norm(n) for n in Norm.objects.filter(
        Q(organization__isnull=True) | Q(organization=org), metric=metric,
        status=Norm.Status.ACTIVE).select_related("sport", "protocol").order_by("sport_id", "pk")
        if n.is_usable and (sport is ANYONE or n.sport_id in (None, getattr(sport, "pk", None)))]
    people.sort(key=lambda p: p.sport is None and scope is not None)     # hodnoty sportu první
    people = [replace(p, sport=scope or p.sport) for p in people[:MAX_PEOPLE]]
    own = getattr(index, "own", None)
    if own is not None and metric.own_data is not False:
        group = own.largest(metric, scope)
        # klient sportu s vlastní hodnotou by místo společné ukázal tu jeho
        if group is not None and group["n"] >= group["min"] and not (
                sport is None and group["sport_id"] in _with_own_value(metric)):
            people.append(_from_group(group))
    people = people or [Person(sport=scope)]
    # MDC jen pro vybrané sporty: ukázkový klient je z nich, jinak by změnu neposoudila
    only = modules.mdc_only()
    if sport is ANYONE and only is not None and metric.pk in only.asked - only.metrics:
        sport = Sport.objects.filter(pk__in=only.sports).first()
        people = [replace(p, sport=p.sport or sport) for p in people]

    @cache
    def mdc_for(sport):
        return thresholds.value(sport_value(metric, "mdc", sport)
                                or thresholds.general(metric, "mdc"))

    def row_for(person: Person):
        mdc = mdc_for(person.sport)
        value = round(_value(metric, rules, person.norm, mdc), metric.decimals)
        inputs = Inputs(metric, value, round(_previous(metric, value, mdc), metric.decimals),
                        person.sex, person.age, person.level, person.mass)
        subject = stand_in(getattr(org, "pk", None), person.sport, inputs, day)
        return inputs, subject, result_row(metric, inputs, subject, day, norms=index,
                                           qualifiers=person.qualifiers,
                                           protocol=person.protocol)

    # klient, u kterého je vidět nejvíc zvolených srovnání (při shodě první)
    tried = [(person, *row_for(person)) for person in people]
    person, inputs, subject, row = max(tried, key=lambda t: len(t[3]["comparisons"]))
    fired = rules_for(person.sport, inputs, subject, row, day, user)["fired"]

    texts = {MEANING: [metric.athlete_text.strip()], COMPARE: sentences.comparisons(row),
             CHANGE: [sentences.change(row)], ALERT: _alerts(metric, fired, rules)}
    if not texts[COMPARE] and state.answers.get(COMPARE):
        texts[COMPARE] = ["Srovnání s našimi klienty se ukáže samo, až jich bude dost."
                          if metric.own_data else
                          "Srovnání se ukáže u klientů, pro které vybrané hodnoty platí."]
    lines = [{"key": q.key, "answered": state.answers[q.key], "current": q.key == current,
              "texts": [t for t in texts[q.key] if t] if state.answers[q.key] else [],
              "missing": q.missing} for q in answers.questions(org, metric, scope)]
    unit = sentences.unit_of(metric)
    return {"who": person.words, "metric": metric, "value": row["value_txt"] + unit,
            "previous": row["previous_txt"] + unit, "lines": lines, "state": state}


def _alerts(metric, fired: list, rules: list) -> list[str]:
    """Upozornění a doporučení pro ukázkovou hodnotu; vědomé „bez upozornění“ slovy."""
    from apps.rules import simple

    if metric.no_alert and not rules:
        return ["Bez upozornění."]
    out = []
    for item in fired:
        if not item["proposal"]:
            out.append(" ".join(filter(None, ["Upozornění:", item["finding"],
                                              item["recommendation"]])))
    if not out:                       # stranový rozdíl a změna se na jedné hodnotě neukážou
        for rule in rules[:1]:
            out.append(f"Upozorní, když {maly_zacatek(metric.name)} "
                       f"{simple.words(metric, rule.sentence)}. {rule.recommendation_template}")
    return out or ["Upozorní podle pravidel výsledku."]
