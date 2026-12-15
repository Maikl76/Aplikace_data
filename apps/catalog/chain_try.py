"""
Hodnocení sportu → Zkouška na hodnotě (docs/hodnoceni-sportu.md).

Metodik zadá hodnotu ukazatele (a případně minulou) pro smyšleného sportovce sportu
– jen pohlaví, věk a úroveň – a uvidí, co by z ní řekla zpráva:

1. **postavení** – cílové pásmo nároku, jinak norma, která na takového sportovce sedí;
2. **změna** – proti minulé hodnotě s MDC a SWC pro takového sportovce;
3. **pravidla** – která by dala nález (s textem nálezu a doporučení) a proč ostatní ne;
4. **co to znamená pro sport** – schopnost, její důležitost a verdikt (silná stránka,
   na úrovni, rezerva) se směrem tréninku ze schválených poznatků.

Počítá se stejnými funkcemi jako zpráva (reports.results, reports.sport_profile,
rules.engine), jen nad zadanou hodnotou. Nečte nic o sportovcích – jen katalog –
takže funguje i na vnějším vchodu. Genotyp se nezadává: souvislosti s genetikou
se tu nezkouší a hodnocení genetika nemění.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.utils import timezone

from .models import DemandIndicator, ReviewStatus, SportDemand

LIVE_RULES = (ReviewStatus.ACTIVE, ReviewStatus.PROPOSED)


class TryError(ValueError):
    """Zadání zkoušky nejde použít – text pro uživatele."""


@dataclass
class Inputs:
    metric: object
    value: float
    previous: float | None = None
    sex: str = ""
    age: int | None = None
    level: str = ""
    mass: float | None = None       # hmotnost v den měření (podmínka platnosti normy)


def _number(raw: str, what: str, name: str, *, required: bool = False) -> float | None:
    """Číslo z formuláře (desetinná čárka i tečka); ``what`` = „Zadejte …“, ``name`` = „… musí“."""
    raw = (raw or "").strip().replace(",", ".").replace("−", "-")
    if not raw:
        if required:
            raise TryError(f"Zadejte {what}.")
        return None
    try:
        number = float(raw)
    except ValueError:
        raise TryError(f"{name} musí být číslo.") from None
    if number != number or abs(number) > 1e9:
        raise TryError(f"{name} musí být číslo.")
    return number


def read(params, metrics: list) -> Inputs | None:
    """Zadání z adresy stránky (GET); bez ukazatele None (formulář ještě nikdo neodeslal)."""
    from apps.subjects.models import Sex, Subject

    wanted = (params.get("zk_ukazatel") or "").strip()
    if not wanted:
        return None
    metric = next((m for m in metrics if str(m.pk) == wanted), None)
    if metric is None:
        raise TryError("Vyberte ukazatel ze seznamu – zkouška je pro ukazatele tohoto sportu.")
    value = _number(params.get("zk_hodnota"), "hodnotu", "Hodnota", required=True)
    previous = _number(params.get("zk_minule"), "minulou hodnotu", "Minulá hodnota")
    age = _number(params.get("zk_vek"), "věk", "Věk")
    if age is not None and not 5 <= age <= 100:
        raise TryError("Věk zadejte v letech (5–100).")
    mass = _number(params.get("zk_hmotnost"), "hmotnost", "Hmotnost")
    if mass is not None and not 10 <= mass <= 250:
        raise TryError("Hmotnost zadejte v kilogramech (10–250).")
    sex = params.get("zk_pohlavi") or ""
    level = params.get("zk_uroven") or ""
    return Inputs(metric=metric, value=value, previous=previous,
                  sex=sex if sex in (Sex.FEMALE, Sex.MALE) else "",
                  age=int(age) if age is not None else None,
                  level=level if level in Subject.Level.values else "", mass=mass)


def _stand_in(sport, inputs: Inputs, day):
    """Smyšlený sportovec jen pro výběr normy a MDC – neuloží se a nemá identitu."""
    from apps.subjects.models import Sex, Subject

    subject = Subject(organization_id=sport.organization_id, sport=sport,
                      sex=inputs.sex or Sex.OTHER, level=inputs.level,
                      birth_year=(day.year - inputs.age) if inputs.age is not None else None)
    subject._birth_date = None           # žádná identita – nic se nečte
    return subject


def who(inputs: Inputs) -> str:
    """„žena · 17 let · národní úroveň“ – pro koho zkouška počítá."""
    from apps.subjects.models import Subject

    parts = [{"F": "žena", "M": "muž"}.get(inputs.sex, "pohlaví neuvedeno")]
    parts.append(f"{inputs.age} let" if inputs.age is not None else "věk neuveden")
    if inputs.level:
        parts.append(Subject.Level(inputs.level).label.lower())
    if inputs.mass is not None:
        parts.append(f"{inputs.mass:g} kg".replace(".", ","))
    return " · ".join(parts)


def _row(metric, inputs: Inputs, subject, day, own=None) -> dict:
    """
    Řádek výsledku jako ve zprávě (reports.results.protocol_results) pro zadanou hodnotu.
    ``own`` = vlastní data pracoviště (ReferenceIndex) – jen v laboratoři, zvenku nikdy.
    """
    from apps.analytics.charts import cz
    from apps.analytics.services import NEED_PERCENTILES, NEED_SD, find_norm
    from apps.reports.results import change_verdict, signed

    from .thresholds import ThresholdIndex

    d = metric.decimals
    index = ThresholdIndex(metric_ids=[metric.pk])
    mdc = index.mdc(metric, subject, day=day)
    swc = index.swc(metric, subject, day=day)
    row = {"key": (metric.pk, "", "", None, ""), "metric": metric, "value": inputs.value,
           "value_txt": cz(inputs.value, d), "label": "", "mdc": mdc, "swc": swc,
           "qualifiers": {"side": "", "mode": "", "speed": None, "segment": ""},
           "previous_txt": "", "delta_txt": "", "verdict": "", "verdict_kind": "",
           "norm": None, "norm_txt": "", "z_txt": "", "norm_pct": None, "pct_txt": "",
           "own": None, "own_txt": "", "own_pos": ""}
    if inputs.previous is not None:
        delta = inputs.value - inputs.previous
        row["previous_txt"] = cz(inputs.previous, d)
        row["delta_txt"] = signed(round(inputs.value, d) - round(inputs.previous, d), d)
        row["verdict"], row["verdict_kind"] = change_verdict(metric, delta, mdc, swc)
    norm = find_norm(metric, subject, need=NEED_SD, day=day, mass=inputs.mass)
    if norm is not None:
        row["norm"] = norm
        row["norm_txt"] = f"{cz(norm.mean, d)} ± {cz(norm.sd, d)}"
        row["z_txt"] = signed(norm.z_score(inputs.value), 1)
    pct_norm = find_norm(metric, subject, need=NEED_PERCENTILES, day=day, mass=inputs.mass)
    if pct_norm is not None and (position := pct_norm.percentile_position(inputs.value)):
        row["norm_pct"] = pct_norm
        row["pct_txt"] = position["text"]
    if own is not None and (band := own.band_for(subject, metric, row["qualifiers"],
                                                 day=day)) is not None:
        row["own"] = band
        row["own_txt"] = f"P25–P75 {band.range_txt}"
        row["own_pos"] = band.position(inputs.value)["text"]
    return row


def _own_data(user):
    """Vlastní data pracoviště pro zkoušku – jen v laboratoři (zvenku se měření nečtou)."""
    from apps.core import entrance

    org = user.organization
    if org is None or not org.reference_enabled or entrance.is_outer():
        return None
    from apps.analytics.reference import ReferenceIndex

    return ReferenceIndex(org)


def _indicator_for(sport, metric):
    """Ukazatel nároku sportu (platný nárok má přednost před návrhem)."""
    return (DemandIndicator.objects.filter(demand__sport=sport, metric=metric)
            .exclude(demand__status=SportDemand.Status.RETIRED)
            .select_related("demand__ability", "demand__sport")
            .order_by("-demand__status", "-demand__importance").first())


def evaluate(sport, inputs: Inputs, user) -> dict:
    """Co by zpráva řekla o zadané hodnotě – postavení, změna, pravidla, význam pro sport."""
    from apps.reports import sport_profile

    day = timezone.localdate()
    metric = inputs.metric
    subject = _stand_in(sport, inputs, day)
    row = _row(metric, inputs, subject, day, own=_own_data(user))
    unit = sport_profile._unit(metric)

    indicator = _indicator_for(sport, metric)
    judged = sport_profile.judge(row, indicator)
    position = {"standing": judged["standing"], "words": judged["words"],
                "basis": judged["basis"], "kind": judged["kind"],
                "kind_label": sport_profile.BASIS_LABELS.get(judged["kind"], ""),
                "own": (f"{row['own_pos']} – {row['own_txt']}{unit}" if row["own"] else ""),
                "z": f"z = {row['z_txt']} (norma {row['norm_txt']}{unit})" if row["z_txt"] else "",
                "pct": row["pct_txt"],
                "known": judged["standing"] != sport_profile.UNKNOWN}

    change = None
    if inputs.previous is not None:
        mdc, swc = row["mdc"], row["swc"]
        limits = []
        if mdc is not None:
            limits.append(f"MDC {_cz(mdc.value, metric)}{unit}"
                          + (f" ({mdc.label})" if mdc.label else " (obecná)"))
        if swc is not None:
            limits.append(f"SWC {_cz(swc.value, metric, 1)}{unit}")
        change = {"text": f"{row['delta_txt']}{unit} proti minulé hodnotě {row['previous_txt']}"
                          f"{unit} – {row['verdict']}",
                  "kind": row["verdict_kind"], "limits": " · ".join(limits)}

    return {"inputs": inputs, "who": who(inputs), "metric": metric,
            "value_txt": row["value_txt"] + unit, "position": position, "change": change,
            "rules": _rules(sport, inputs, subject, row, day, user),
            "meaning": _meaning(sport, indicator, judged, subject, day)}


def _cz(value, metric, extra: int = 0) -> str:
    return f"{value:.{metric.decimals + extra}f}".replace(".", ",")


# --- pravidla ------------------------------------------------------------------------------------

def _rules(sport, inputs: Inputs, subject, row, day, user) -> dict:
    """Pravidla sportu na ukazatel: která by dala nález, a proč ostatní ne."""
    from django.db.models import Q

    from apps.analytics.services import NEED_SD, NormIndex, find_norm
    from apps.rules import engine, souvislosti
    from apps.rules.models import Rule

    metric = inputs.metric
    rules = (Rule.objects.filter(Q(organization__isnull=True) | Q(organization=user.organization))
             .filter(Q(applies_to_sport__isnull=True) | Q(applies_to_sport=sport))
             .filter(status__in=LIVE_RULES).order_by("-status", "name"))
    entry = {"metric": metric, "value": inputs.value, "side": "", "mode": "", "speed": None,
             "segment": "", "protocol": None, "date": day,
             "mdc": row["mdc"].value if row["mdc"] is not None else None}
    previous = ({row["key"]: {"value": inputs.previous, "date": None}}
                if inputs.previous is not None else {})
    context = engine.trial_context(day, subject, {row["key"]: entry}, previous)
    has_sd = find_norm(metric, subject, need=NEED_SD, day=day, norms=NormIndex(),
                       mass=inputs.mass) is not None

    fired, quiet, other = [], [], 0
    for rule in rules:
        leaves = souvislosti.parts(rule.condition)
        kinds = {k for leaf in leaves for k in ("metric", "change", "z", "asymmetry")
                 if leaf.get(k) == metric.code}
        if not kinds:
            continue
        mine = all(any(leaf.get(k) == metric.code for k in ("metric", "change", "z"))
                   for leaf in leaves)
        if not mine or souvislosti.uses_genetics(rule.condition):
            other += 1               # stranový rozdíl, víc ukazatelů, genotyp – tady ne
            continue
        try:
            matches = engine.evaluate(rule.condition, context)
        except engine.RuleError:
            quiet.append({"rule": rule, "why": "pravidlo je zapsané chybně – opravte ho"})
            continue
        if matches:
            values = matches[0]
            fired.append({"rule": rule, "proposal": rule.status == Rule.Status.PROPOSED,
                          "finding": engine.formatter.format_safe(rule.finding_template,
                                                                  values),
                          "recommendation": engine.formatter.format_safe(
                              rule.recommendation_template, values)
                          if rule.recommendation_template else ""})
            continue
        quiet.append({"rule": rule, "proposal": rule.status == Rule.Status.PROPOSED,
                      "why": _why_not(rule, kinds, inputs, row, has_sd)})
    return {"fired": fired, "quiet": quiet, "other": other}


def _why_not(rule, kinds: set, inputs: Inputs, row, has_sd: bool) -> str:
    if "change" in kinds and inputs.previous is None:
        return "pravidlo na změnu – zadejte minulou hodnotu"
    require = any(leaf.get("require_mdc", True) for leaf in _leaves(rule) if "change" in leaf)
    if "change" in kinds and require and row["mdc"] is None:
        return "chybí MDC – pravidlo na změnu nesedne"
    if "z" in kinds and not has_sd:
        return "chybí norma s průměrem a SD – pravidlo na z-skóre nesedne"
    return "hodnota hranici pravidla nepřekročila"


def _leaves(rule) -> list[dict]:
    from apps.rules import souvislosti

    return souvislosti.parts(rule.condition)


# --- co to znamená pro sport ---------------------------------------------------------------------

def _meaning(sport, indicator, judged: dict, subject, day) -> dict | None:
    """Schopnost, důležitost a verdikt jako v části zprávy „Co to znamená pro váš sport“."""
    from apps.reports import sport_profile

    if indicator is None:
        return None
    demand = indicator.demand
    standing = sport_profile._ability_standing([judged])
    found = sport_profile._insights(sport, [demand.ability], subject, day).get(
        demand.ability_id, {"trenink": [], "naroky": []})
    texts = {
        sport_profile.STRONG: "zpráva by ji ukázala jako silnou stránku",
        sport_profile.AT_LEVEL: "zpráva by řekla, že je na úrovni",
        sport_profile.RESERVE: "zpráva by ji ukázala jako rezervu – rezervy řadí podle "
                               "důležitosti schopnosti a první tři jsou priority",
        sport_profile.NO_BASIS: "zpráva by řekla „nelze posoudit“ – chybí vlastní data, norma "
                                "i cílové pásmo",
    }
    return {"ability": demand.ability.name, "importance": demand.get_importance_display(),
            "standing": standing, "standing_label": sport_profile.STANDING_LABELS[standing],
            "text": texts.get(standing, ""),
            "proposal": demand.status != SportDemand.Status.ACTIVE,
            "why": demand.why.strip() or next((i["text"] for i in found["naroky"]), ""),
            "training": [t["text"] for t in found["trenink"][:sport_profile.MAX_TRAINING]]
            if standing == sport_profile.RESERVE else []}
