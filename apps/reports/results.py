"""
Výsledky testovacího dne pro zprávu.

Zpráva musí obsahovat všechno, co se naměřilo – ne jen to, co spustilo
pravidlo. Tady se to skládá: po protokolech, v pořadí z katalogu,
s hodnotou dne, jednotlivými pokusy, změnou proti minulému měření
a srovnáním s normou.

Hodnota dne je průměr platných pokusů (stejně jako v pravidlech a na kartě
klienta), takže tabulka, graf i nález mluví o tomtéž čísle.
"""

from collections import defaultdict

from django.utils import timezone

from apps.analytics import queries
from apps.analytics.charts import cz, qualifier_label
from apps.analytics.queries import _combo_order
from apps.analytics.services import NEED_PERCENTILES, NEED_SD, NormIndex, find_norm
from apps.catalog.models import Direction
from apps.catalog.thresholds import UNSET, mdc_on, resolve, swc_value
from apps.measurements.models import Measurement, canonical_side

from .removed import REAL, Removed, variant

ASYMMETRY_THRESHOLD_PCT = 10.0


def _key(m) -> tuple:
    return (m.metric.code, canonical_side(m.side), m.mode, m.speed, m.segment)


def change_verdict(metric, delta: float, mdc=UNSET, swc=None) -> tuple[str, str]:
    """
    Slovní posouzení změny a její druh pro barevné označení.

    Bez MDC se o zlepšení ani zhoršení nemluví – změna může být jen šum.
    ``mdc`` je hodnota, která platí pro klienta (skupina podle sportu, věku,
    strany, testu); bez ní obecná hodnota ukazatele. ``swc`` (také pro
    klienta) doplní u skutečné změny, zda je prakticky významná, nebo malá;
    bez něj se praktická významnost neposuzuje.
    """
    if round(delta, metric.decimals) == 0:
        return "beze změny", "noise"
    if not mdc_on(mdc):
        # MDC vypnuté (Co aplikace ukazuje): jen o kolik a kterým směrem, bez posouzení
        return ("vyšší" if delta > 0 else "nižší"), "plain"
    mdc = resolve(metric, mdc)
    if mdc is None:
        return "nelze posoudit (není určená chyba měření)", "unknown"
    if abs(delta) < mdc:
        return "v pásmu chyby měření", "noise"
    if metric.direction == Direction.HIGHER:
        text, kind = ("zlepšení", "better") if delta > 0 else ("zhoršení", "worse")
    elif metric.direction == Direction.LOWER:
        text, kind = ("zlepšení", "better") if delta < 0 else ("zhoršení", "worse")
    else:
        text, kind = "skutečný posun", "shift"
    return text + practical(delta, swc, masculine=kind == "shift"), kind


def practical(delta: float, swc, *, masculine: bool = False) -> str:
    """„, prakticky významné“ / „, ale prakticky malé (pod SWC)“ – jen se SWC pro klienta."""
    swc = swc_value(swc)
    if swc is None:
        return ""
    if abs(delta) >= swc:
        return ", prakticky významný" if masculine else ", prakticky významné"
    return ", ale prakticky malý (pod SWC)" if masculine else ", ale prakticky malé (pod SWC)"


def signed(value: float, decimals: int) -> str:
    if round(value, decimals) == 0:
        return cz(0, decimals)
    return f"{'+' if value > 0 else '−'}{cz(abs(value), decimals)}"


def _run_values(run) -> tuple[dict, dict]:
    """Průměry platných pokusů jednoho provedení: {klíč: [hodnoty]}, {klíč: metrika}."""
    buckets = defaultdict(list)
    metrics = {}
    for m in (Measurement.objects.counted()
              .filter(trial__protocol_run=run)
              .select_related("metric", "trial").order_by("trial__number")):
        buckets[_key(m)].append(m.value)
        metrics[_key(m)] = m.metric
    return buckets, metrics


def trial_cv(values: list[float]) -> float | None:
    """Variační koeficient pokusů v % (výběrová SD / průměr). Pro 1 pokus nic."""
    if len(values) < 2:
        return None
    mean = sum(values) / len(values)
    if mean == 0:
        return None
    variance = sum((v - mean) ** 2 for v in values) / (len(values) - 1)
    return abs(variance ** 0.5 / mean * 100)


ODS_ORDER = [("vysledek", "Výsledek", "co klient dokázal"),
             ("pricina", "Příčina", "co výsledek pohání"),
             ("strategie", "Strategie", "jak skok provedl")]


def ods_summary(rows, removed=()) -> dict | None:
    """
    Výsledek – příčina – strategie (ODS). Jen souhrnné hodnoty (ne strany)
    a jen když protokol nějaké metriky s rolí má (typicky CMJ). ``removed`` = výsledky,
    které někdo ze zprávy vyřadil: nejmenují se, jen kvůli nim text netvrdí víc, než platí.
    """
    groups = _ods_groups(rows)
    if not any(groups.values()):
        return None
    return {
        "groups": [{"role": role, "title": title, "hint": hint, "rows": groups[role]}
                   for role, title, hint in ODS_ORDER if groups[role]],
        "text": ods_interpretation(groups, _ods_groups(removed)),
    }


def _ods_groups(rows) -> dict[str, list]:
    groups = {role: [] for role, _, _ in ODS_ORDER}
    for row in rows:
        role = row["metric"].ods_role
        if role in groups and row["qualifiers"]["side"] in ("B", ""):
            groups[role].append(row)
    return groups


def _names(rows) -> str:
    from apps.core.cestina import maly_zacatek

    return ", ".join(maly_zacatek(r["metric"].name.replace(" (CMJ)", "")) for r in rows)


def ods_interpretation(groups: dict, removed: dict | None = None) -> str:
    """
    Proč se výsledek změnil – jen z toho, co se skutečně (nad MDC) změnilo.
    U metrik bez MDC se nic netvrdí, jen se řekne, že to posoudit nejde. „Nezměnilo se“ stojí
    v textu, jen když to platí i pro vyřazené (``removed``); jinak o tom text mlčí.
    """
    gone = {role: {r["verdict_kind"] for r in (removed or {}).get(role, [])} - {""}
            for role in groups}
    outcome = [r for r in groups["vysledek"] if r["verdict_kind"] in REAL]
    drivers = [r for r in groups["pricina"] if r["verdict_kind"] in REAL]
    strategy = [r for r in groups["strategie"] if r["verdict_kind"] in REAL]
    unknown = [r for r in groups["pricina"] + groups["strategie"]
               if r["verdict_kind"] == "unknown"]
    has_previous = any(r["verdict"] for rows in groups.values() for r in rows)
    if not has_previous:
        return ("" if any(gone.values())
                else "První měření – vysvětlení změn bude možné po dalším testování.")

    unjudged = [r for r in groups["vysledek"] if r["verdict_kind"] in ("unknown", "plain")]
    if not outcome and unjudged:
        # bez určené chyby měření se netvrdí ani změna, ani že se výsledek nezměnil
        moved = ", ".join(f"{name} o {r['delta_txt'].lstrip('+−')}"
                          f"{'' if r['metric'].unit in ('', '-') else ' ' + r['metric'].unit} "
                          f"{'víc' if r['delta_txt'].startswith('+') else 'míň'}"
                          for r in unjudged for name in [_names([r])])
        text = f"Proti minulému měření: {moved}."
        if any(r["verdict_kind"] == "unknown" for r in unjudged):
            text += " Jestli je to skutečná změna, zatím nejde říct – není určená chyba měření."
        if drivers or strategy:
            text += (" Skutečně se změnil způsob provedení nebo hnací síla ("
                     + _names(drivers + strategy) + ").")
        return text
    if not outcome and gone["vysledek"] - {"noise"}:
        return (f"Skutečně se změnil způsob provedení nebo hnací síla "
                f"({_names(drivers + strategy)})." if drivers or strategy else "")
    if not outcome:
        text = "Výsledek skoku se proti minulému měření prokazatelně nezměnil."
        if drivers or strategy:
            text += (" Změnil se ale způsob provedení nebo hnací síla ("
                     + _names(drivers + strategy) + ") – stejného výsledku dosáhl jinak.")
        return text

    text = f"Skutečná změna výsledku ({_names(outcome)})."
    if drivers:
        text += f" Souvisí se změnou hnacích ukazatelů: {_names(drivers)}."
    if strategy:
        text += f" Změnila se i strategie skoku: {_names(strategy)}."
    if (not drivers and not strategy and (groups["pricina"] or groups["strategie"])
            and not (gone["pricina"] | gone["strategie"]) & REAL):
        text += (" U hnacích a strategických ukazatelů se prokazatelná změna nenašla"
                 + (" (část z nich nemá stanovenou MDC)." if unknown else "."))
    return text


def _time(run) -> str:
    return timezone.localtime(run.started_at).strftime("%H:%M") if run.started_at else ""


def protocol_results(session, *, norms=None, hidden=()) -> list[dict]:
    """
    Tabulky výsledků po protokolech.

    Když se protokol ten den měřil víckrát (před a po zátěži), hlavní
    tabulka je z prvního měření a opakovaná jsou pod ní v kompaktní
    tabulce vedle sebe – aby šlo porovnat „před“ a „po“ na jeden pohled.

    ``hidden`` = ukazatele, jednotlivá měření a testy, které někdo z téhle zprávy vyřadil
    (apps.reports.removed). V tabulkách (``rows``) nejsou, jsou zvlášť v ``removed_rows``.
    Řádky do krátké zprávy (``short``) o nich vědí (``removed``), aby se místo vyřazeného
    klíčového výsledku neukázaly jiné. Test, ze kterého nic nezbylo, je ``removed`` a zpráva
    ho neukáže.
    """
    subject = session.subject
    norms = norms if norms is not None else NormIndex()
    hidden = hidden if isinstance(hidden, Removed) else Removed(hidden)
    blocks = []

    runs = list(session.protocol_runs.select_related("protocol")
                .prefetch_related("protocol__protocol_metrics"))
    runs.sort(key=lambda r: (r.protocol.name, not r.is_primary,
                             r.started_at or r.created_at))
    by_protocol: dict[int, list] = defaultdict(list)
    for run in runs:
        by_protocol[run.protocol_id].append(run)

    for protocol_runs in by_protocol.values():
        run, repeats = protocol_runs[0], protocol_runs[1:]
        # „Minule“ = minulé měření TÉHOŽ testu: hmotnost z plošiny se srovnává
        # s hmotností z plošiny, ne se složením těla.
        previous = queries.previous_session_values(session, protocol=run.protocol)
        order = {pm.metric_id: pm.order for pm in run.protocol.protocol_metrics.all()}
        primary = {pm.metric_id for pm in run.protocol.protocol_metrics.all() if pm.is_primary}

        trials = list(run.trials.all())
        if not trials and not repeats:
            continue  # naplánovaný, ale neměřený test do zprávy nepatří
        invalid = [t for t in trials if not t.is_valid]
        buckets, metrics = _run_values(run)

        rows, removed = [], []
        for key, values in buckets.items():
            metric = metrics[key]
            _, side, mode, speed, segment = key
            qualifiers = {"side": side, "mode": mode, "speed": speed, "segment": segment}
            d = metric.decimals
            value = metric.day_value(values)
            cv = trial_cv(values)
            where = {"side": side, "mode": mode, "speed": speed, "protocol": run.protocol,
                     "day": session.date}
            mdc = norms.thresholds.mdc(metric, subject, **where)
            swc = norms.thresholds.swc(metric, subject, **where)
            row = {
                "key": key,
                "mdc": mdc,
                "swc": swc,
                "cv": cv,
                "cv_txt": cz(cv, 1) if cv is not None else "",
                "cv_warn": (cv is not None and metric.trial_cv_limit is not None
                            and cv > metric.trial_cv_limit),
                "metric": metric,
                "qualifiers": qualifiers,
                "label": qualifier_label(qualifiers),
                "variant": variant(qualifiers),
                "is_primary": metric.pk in primary,
                "value": value,
                "value_txt": cz(value, d),
                "trials_txt": " · ".join(cz(v, d) for v in values) if len(values) > 1 else "",
                "n": len(values),
                "previous_txt": "",
                "previous_date": None,
                "delta_txt": "",
                "verdict": "",
                "verdict_kind": "",
                **NO_COMPARISON,       # srovnání doplní compare()
            }

            if (before := previous.get(key)) is not None:
                delta = value - before["value"]
                row["previous_txt"] = cz(before["value"], d)
                row["previous_date"] = before["date"]
                # zobrazený rozdíl = rozdíl zobrazených hodnot, aby seděl při kontrole
                row["delta_txt"] = signed(round(value, d) - round(before["value"], d), d)
                row["verdict"], row["verdict_kind"] = change_verdict(metric, delta, mdc, swc)

            compare(row, subject, session.date, norms, protocol=run.protocol)
            if hidden.covers(metric, qualifiers) or run.protocol.code in hidden.tests:
                removed.append({**row, "removed": True})
            else:
                rows.append(row)

        def position(row, order=order):
            return order.get(row["metric"].pk, 999), row["metric"].name, _combo_order(row)

        rows.sort(key=position)
        everything = sorted(rows + removed, key=position)
        # do krátké zprávy klíčové ukazatele; test, který žádný nemá, celý
        short = [r for r in everything if r["is_primary"]] or everything
        if removed and not rows:
            blocks.append({"protocol": run.protocol, "run": run, "rows": [], "short": short,
                           "removed_rows": removed, "unstable": [], "ods": None,
                           "removed": True})
            continue
        # Název metriky jen u prvního řádku skupiny – izokinetika má jednu
        # metriku v osmi kombinacích a opakovaný název by tabulku zahltil.
        for i, row in enumerate(rows):
            row["first_of_metric"] = i == 0 or rows[i - 1]["metric"].pk != row["metric"].pk

        rpe = rpe_for_run(run)
        blocks.append({
            "protocol": run.protocol,
            "run": run,
            "rpe_txt": (f"RPE {rpe.value:g}/{rpe.question.scale_max}"
                        + (f" ({rpe.question.label(rpe.value)})"
                           if rpe.question.label(rpe.value) else "")) if rpe else "",
            "ods": ods_summary(rows, removed),
            "unstable": [r for r in rows if r["cv_warn"]],
            "time": _time(run),
            "conditions": _conditions_text(run.conditions),
            "rows": rows,
            "short": short,
            "removed_rows": removed,
            "removed": False,
            "trials": len(trials),
            "invalid": invalid,
            "note": run.note,
            "repeats": _repeat_table(run, rows, repeats) if repeats else None,
        })
    return blocks


def removed_rows(blocks) -> list[dict]:
    """Výsledky, které se ten den naměřily, ale někdo je ze zprávy vyřadil."""
    return [row for block in blocks for row in block["removed_rows"]]


# --- srovnání: je to hodně, nebo málo ----------------------------------------------------------
#
# Metodik u výsledku zvolí jednu i víc opor (docs/metodika.md): normu z literatury, vlastní
# hodnoty laboratoře a naše klienty. Zpráva ukáže všechny, které na klienta sedí
# (``comparisons``); o postavení rozhoduje první v pořadí (docs/postaveni.md) – naši
# klienti, pak nejkonkrétnější norma (při shodě ta z literatury).

OWN, NORM, LAB = "nasi", "norma", "laborator"
NO_NORM = {"norm": None, "norm_txt": "", "z_txt": "",      # norma s průměrem ± SD (z-skóre)
           "norm_pct": None, "pct_txt": ""}                # norma s percentily (postavení)
NO_COMPARISON = {**NO_NORM, "own": None, "own_txt": "", "own_pos": "", "comparisons": ()}


def against_norms(metric, value, subject, **where) -> dict | None:
    """
    Srovnání s normou. Každé číslo bere nejkonkrétnější normu, která pro ně má hodnoty:
    z-skóre z normy s průměrem ± SD, postavení z normy s percentily. Bez normy None.
    """
    d, out = metric.decimals, dict(NO_NORM)
    norm = find_norm(metric, subject, need=NEED_SD, **where)
    if norm is not None:
        out.update(norm=norm, norm_txt=f"{cz(norm.mean, d)} ± {cz(norm.sd, d)}",
                   z_txt=signed(norm.z_score(value), 1))
    pct_norm = find_norm(metric, subject, need=NEED_PERCENTILES, **where)
    if pct_norm is not None and (position := pct_norm.percentile_position(value)):
        out.update(norm_pct=pct_norm, pct_txt=position["text"])
    return out if out["norm"] is not None or out["norm_pct"] is not None else None


def compare(row, subject, day, norms, *, protocol=None, **extra) -> None:
    """Doplní řádku srovnání: hlavní normu, naše klienty a seznam všech zvolených opor."""
    metric, value, where = row["metric"], row["value"], dict(row["qualifiers"])
    where.pop("segment", None)
    where.update(protocol=protocol, day=day, norms=norms, **extra)
    row.update(against_norms(metric, value, subject, **where) or NO_NORM)
    own_data(row, subject, day, norms)
    items = []
    if row["own"] is not None:
        items.append({"kind": OWN, **NO_NORM, "own": row["own"], "own_txt": row["own_txt"],
                      "own_pos": row["own_pos"]})
    against = []
    for kind, lab in ((NORM, False), (LAB, True)):
        found = against_norms(metric, value, subject, lab=lab, **where)
        if found is not None:
            against.append({"kind": kind, **found, "own": None})
    against.sort(key=lambda item: -max(n.specificity for n in (item["norm"], item["norm_pct"])
                                       if n is not None))
    row["comparisons"] = items + against


def own_data(row, subject, day, norms) -> None:
    """
    Doplní řádku pásmo našich klientů (interní reference), když ho pracoviště má a metodik
    ho u ukazatele nevypnul (MetricDef.own_data).
    """
    index = getattr(norms, "own", None)
    if index is None or row["metric"].own_data is False:
        return
    band = index.band_for(subject, row["metric"], row["qualifiers"], day=day)
    if band is None:
        return
    row["own"] = band
    row["own_txt"] = f"P25–P75 {band.range_txt}"
    row["own_pos"] = band.position(row["value"])["text"]


def norm_sources(blocks=(), trends=()) -> list[dict]:
    """
    Normy použité ve zprávě – pod tabulkou se zdrojem a s tím, pro koho platí.
    Čísla (¹ ²) v pořadí, jak se normy v tabulkách a grafech objeví; řádky
    dostanou norm_ref (průměr ± SD) a pct_ref (percentily), grafy norm_ref.
    """
    numbers, out = {}, []

    def ref(norm, metric):
        if norm is None:
            return None
        if norm.pk not in numbers:
            numbers[norm.pk] = len(out) + 1
            out.append({"n": numbers[norm.pk], "norm": norm, "metric": metric or norm.metric,
                        "scope": norm.scope_label, "source": norm.source_label})
        return numbers[norm.pk]

    for block in blocks:
        for row in block["rows"]:
            for item in row.get("comparisons") or ():
                item["norm_ref"] = ref(item.get("norm"), row["metric"])
                item["pct_ref"] = ref(item.get("norm_pct"), row["metric"])
            row["norm_ref"] = ref(row.get("norm"), row["metric"])
            row["pct_ref"] = ref(row.get("norm_pct"), row["metric"])
    for trend in trends:
        trend["norm_ref"] = ref(trend.get("norm"), trend.get("metric"))
    return out


def rpe_for_run(run):
    from apps.measurements.questionnaires import rpe_for_run as lookup

    return lookup(run)


def session_conditions(session) -> list[tuple[str, str]]:
    """Podmínky dne do hlavičky zprávy: [(popisek, hodnota)]."""
    from apps.measurements import questionnaires

    rows = []
    if session.season_phase:
        rows.append(("Fáze sezóny", session.get_season_phase_display()))
    if session.fatigue_rating:
        rows.append(("Subjektivní únava", f"{session.fatigue_rating}/10"))
    env = []
    if session.temperature_c is not None:
        env.append(f"{cz(session.temperature_c, 1).replace(',0', '')} °C")
    if session.humidity_pct is not None:
        env.append(f"vlhkost {cz(session.humidity_pct, 0)} %")
    if env:
        rows.append(("Prostředí", ", ".join(env)))
    for item in questionnaires.summary(session):
        if item["run"] is not None:
            continue  # RPE po konkrétním testu je u testu
        for a in item["answers"]:
            rows.append((f"{item['questionnaire'].name.split(' – ')[0]} za celý den",
                         f"{a['value_txt']}/{a['max']}" + (f" ({a['label']})" if a["label"] else "")))
    return rows


def _repeat_table(first_run, rows, repeats) -> dict:
    """
    Opakovaná měření téhož dne vedle prvního: řádek = ukazatel, sloupec = čas.
    Změna proti 1. měření se posuzuje proti MDC jako změna mezi dny – po zátěži
    tak zpráva řekne, co je skutečný pokles a co šum.
    """
    columns = [_run_values(r)[0] for r in repeats]
    table = []
    for row in rows:
        metric = row["metric"]
        d = metric.decimals
        cells = []
        for values in columns:
            vals = values.get(row["key"])
            if vals:
                value = metric.day_value(vals)
                verdict, kind = change_verdict(metric, value - row["value"],
                                               row.get("mdc", UNSET), row.get("swc"))
                cells.append({"value_txt": cz(value, d),
                              "delta_txt": signed(round(value, d) - round(row["value"], d), d),
                              "verdict": verdict, "kind": kind,
                              "real": kind in ("better", "worse", "shift")})
            else:
                cells.append(None)
        table.append({"metric": metric, "label": row["label"],
                      "first_of_metric": row["first_of_metric"],
                      "first_txt": row["value_txt"], "cells": cells})
    conditions = [_conditions_text(r.conditions) for r in repeats]
    times = [_time(r) or f"{i}. opakování" for i, r in enumerate(repeats, start=2)]
    return {
        "first_time": _time(first_run),
        "first_conditions": _conditions_text(first_run.conditions),
        "times": times,
        "conditions": conditions,
        "headers": [{"time": t, "conditions": c} for t, c in zip(times, conditions, strict=True)],
        "rows": table,
        "any_real": any(c and c["real"] for r in table for c in r["cells"]),
    }


CONDITION_LABELS = {"parametry": "", "zatez_kg": "zátěž {} kg",
                    "opakovani": "opakování: {}", "stitky": "štítky: {}",
                    "kofein_mg_kg": "kofein {} mg/kg", "pozice": ""}


def _conditions_text(conditions: dict) -> str:
    """Podmínky testu čitelně: „Exercise Length: 30s · zátěž 20 kg“."""
    parts = []
    for key, value in (conditions or {}).items():
        template = CONDITION_LABELS.get(key, f"{key}: {{}}")
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        parts.append(template.format(value) if template else str(value))
    return " · ".join(parts)


MAX_TRENDS = 8                  # grafů vývoje ve zprávě


def trend_series(session, *, limit: int = MAX_TRENDS, norms=None) -> list[dict]:
    """
    Vývoj klíčových metrik do data tohoto měření (pozdější měření do zprávy
    nepatří). Jen řady, které mají hodnotu z tohoto dne a aspoň jedno
    starší měření – jediný bod není vývoj.
    """
    series = queries.primary_metric_series(session.subject, limit_metrics=50, norms=norms,
                                           until=session.date)
    useful = [s for s in series
              if len(s["points"]) >= 2 and s["points"][-1][0] == session.date]
    return useful[:limit]


def long_term(session, *, norms=None, limit: int = 12) -> list[dict]:
    """
    Dlouhodobé srovnání klíčových ukazatelů dne: proti výchozímu měření (je-li
    nastavené), od začátku sezóny, osobní maximum, vývoj za 12 měsíců. Jen řady,
    které mají hodnotu z tohoto dne a aspoň jedno starší měření.
    """
    from apps.analytics.compare import compare

    out = []
    for s in trend_series(session, limit=limit, norms=norms):
        metric = s["metric"]
        subject = session.subject
        cmp = compare(metric, s["points"], sport=subject.sport,
                      baseline_date=subject.baseline_date, baseline_label=subject.baseline_label,
                      mdc=s.get("mdc", UNSET), swc=s.get("swc"))
        if not (cmp["season"] or cmp["season_first"] or cmp["best"] or cmp["period"]
                or cmp["baseline"]):
            continue
        out.append({
            "metric": metric, "label": qualifier_label(s["qualifiers"]),
            "qualifiers": s["qualifiers"],
            "unit": "" if metric.unit in ("", "-") else metric.unit,
            "value_txt": cz(s["points"][-1][1], metric.decimals), "compare": cmp,
        })
    return out


def asymmetries(session) -> list[dict]:
    rows = queries.session_asymmetries(session, threshold_pct=ASYMMETRY_THRESHOLD_PCT)
    rows.sort(key=lambda r: abs(r["index_pct"]), reverse=True)
    for r in rows:
        d = r["metric"].decimals
        r["label"] = qualifier_label(r["qualifiers"])
        r["left_txt"] = cz(r["left"], d)
        r["right_txt"] = cz(r["right"], d)
        r["index_txt"] = cz(abs(r["index_pct"]), 1)
        r["stronger"] = "levá" if r["index_pct"] > 0 else "pravá"
    return rows


def machine_readable(blocks) -> list[dict]:
    """Výsledky pro strojově čitelnou přílohu – čísla, ne texty."""
    return [
        {
            "protokol": b["protocol"].code,
            "nazev": b["protocol"].name,
            "hodnoty": [
                {
                    "metrika": r["metric"].code,
                    "jednotka": r["metric"].unit,
                    # Oboustranná hodnota je v příloze bez strany – tvar se nemění.
                    "strana": "" if r["qualifiers"]["side"] in ("", "B") else str(r["qualifiers"]["side"]),
                    "rezim": r["qualifiers"]["mode"],
                    "rychlost": r["qualifiers"]["speed"],
                    "segment": r["qualifiers"]["segment"],
                    "hodnota": round(r["value"], r["metric"].decimals),
                    "pocet_pokusu": r["n"],
                }
                for r in b["rows"]
            ],
        }
        for b in blocks
    ]
