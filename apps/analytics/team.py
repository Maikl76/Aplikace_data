"""
Týmový přehled: sportovci × klíčové ukazatele baterie testů.

Každá buňka nese dvě informace, které se nesmí plést:

* **změna proti minulému měření** téhož sportovce – posuzuje se proti MDC
  stejně jako ve zprávě (šipka a slovo),
* **postavení v týmu** – o kolik směrodatných odchylek je poslední hodnota
  nad nebo pod průměrem skupiny, s ohledem na to, zda je u ukazatele
  lepší vyšší, nebo nižší hodnota (barva pozadí).

Postavení v týmu je jen orientační: srovnává se to, co skupina naposledy
naměřila, a při malém počtu sportovců nic neříká – proto se počítá až
od MIN_GROUP hodnot.

Třetí, volitelná informace je **interní reference laboratoře** (pásmo
P25–P75 ze sportovců pracoviště téhož sportu, pohlaví a věku v den měření;
skupiny podle pravidel sportu, viz reference.py): v popisku buňky, kde
v pásmu hodnota leží, a v patičce pásmo nejčastější skupiny. Jen pro
orientaci, nikdy do zprávy.
"""

import statistics
from collections import defaultdict

from apps.catalog.models import Direction
from apps.measurements.models import Measurement, canonical_side

from .charts import cz, qualifier_label

MIN_GROUP = 4
# Hodnota starší než tohle se v přehledu tlumí – už nemusí platit.
STALE_DAYS = 120


def columns_for(protocols) -> list[dict]:
    """
    Sloupce přehledu: klíčové metriky protokolů baterie.

    U oboustranných metrik jeden sloupec (celek), u čistě stranových dva
    (L, P). Z víc režimů a rychlostí se bere první – přehled má být
    na jednu obrazovku, podrobnosti jsou na kartě sportovce.
    """
    cols = []
    for protocol in protocols:
        for pm in (protocol.protocol_metrics.filter(is_primary=True)
                   .select_related("metric").order_by("order")):
            mode = pm.modes[0] if pm.modes else ""
            speed = float(pm.speeds[0]) if pm.speeds else None
            segment = pm.segments[0] if pm.segments else ""
            sides = ["B"] if (not pm.sides or "B" in pm.sides) else [
                s for s in ("L", "R") if s in pm.sides]
            for side in sides:
                qualifiers = {"side": side if side != "B" else "", "mode": mode,
                              "speed": speed, "segment": segment}
                cols.append({
                    "protocol": protocol, "metric": pm.metric, "side": side,
                    "mode": mode, "speed": speed, "segment": segment,
                    "label": qualifier_label(qualifiers),
                    "unit": "" if pm.metric.unit in ("", "-") else pm.metric.unit,
                })
    return cols


def _key(protocol_id, metric_id, side, mode, speed, segment):
    # Oboustranná hodnota bývá uložená jako „B“ i bez strany – je to totéž.
    # Test je součást klíče: hmotnost z plošiny nepatří do sloupce složení těla.
    return (protocol_id, metric_id, canonical_side(side), mode or "",
            float(speed) if speed is not None else None, segment or "")


AGAINST = {"minule": "minulému měření", "vychozi": "výchozímu měření"}


def team_table(subjects, columns, *, today, reference=None, against: str = "minule",
               until=None) -> dict:
    """
    Řádky (sportovec a buňky) a souhrn sloupců (průměr, SD, počet).
    S ``reference`` (ReferenceIndex) navíc postavení vůči internímu pásmu
    v buňkách a pásmo nejčastější skupiny v souhrnu sloupce.

    ``against`` říká, s čím se změna v buňce srovnává: „minule“ s předchozím
    měřením, „vychozi“ s výchozím měřením sportovce (kdo ho nemá, nebo se ten
    den ukazatel neměřil, je bez posouzení). ``until`` = jen měření do toho dne
    (týmová zpráva za období).
    """
    from apps.catalog.thresholds import ThresholdIndex
    from apps.reports.results import change_verdict, signed

    from .overview import VERDICTS

    # patička: pásmo nejčastější skupiny týmu – přes jejího sportovce, stejně jako u buňky
    representative = reference.representative(subjects) if reference is not None else None
    # MDC pro každého sportovce zvlášť (skupina podle sportu, věku, strany, testu)
    thresholds = ThresholdIndex(metric_ids={c["metric"].pk for c in columns})

    wanted = {_key(c["protocol"].pk, c["metric"].pk, c["side"], c["mode"], c["speed"],
                   c["segment"]): i
              for i, c in enumerate(columns)}
    # (sportovec, sloupec) -> {den: [hodnoty]}
    days = defaultdict(lambda: defaultdict(list))
    measurements = (Measurement.objects
                    .filter(trial__protocol_run__session__subject__in=subjects,
                            trial__protocol_run__is_primary=True, trial__is_valid=True,
                            trial__protocol_run__protocol__in={c["protocol"].pk
                                                               for c in columns},
                            metric__in={c["metric"].pk for c in columns})
                    .filter(**({"trial__protocol_run__session__date__lte": until}
                               if until is not None else {}))
                    .order_by("trial__number")
                    .values_list("trial__protocol_run__session__subject_id",
                                 "trial__protocol_run__session__date",
                                 "trial__protocol_run__protocol_id",
                                 "metric_id", "side", "mode", "speed", "segment", "value"))
    for subject_id, day, protocol_id, metric_id, side, mode, speed, segment, value in measurements:
        index = wanted.get(_key(protocol_id, metric_id, side, mode, speed, segment))
        if index is not None:
            days[(subject_id, index)][day].append(value)

    rows = []
    for subject in subjects:
        cells = []
        for index, col in enumerate(columns):
            metric = col["metric"]
            history = sorted((d, metric.day_value(v))
                             for d, v in days[(subject.pk, index)].items())
            if not history:
                cells.append(None)
                continue
            day, value = history[-1]
            cell = {"value": value, "value_txt": cz(value, metric.decimals), "date": day,
                    "stale": (today - day).days > STALE_DAYS, "verdict": None, "z": None,
                    "reference": None}
            if reference is not None:
                band = reference.band_for(subject, metric, _qualifiers(col), day=day)
                if band is not None:
                    cell["reference"] = {"band": band, "position": band.position(value)}
            if against == "vychozi":
                base_day = subject.baseline_date
                before = next(((d, v) for d, v in history if d == base_day), None)
                if before is not None and before[0] == day:
                    cell["is_baseline"] = True
                    before = None
            else:
                before = history[-2] if len(history) >= 2 else None
            if before is not None:
                delta = round(value, metric.decimals) - round(before[1], metric.decimals)
                mdc = thresholds.mdc(metric, subject, side=col["side"], mode=col["mode"],
                                     speed=col["speed"], protocol=col["protocol"], day=day)
                text, kind = change_verdict(metric, value - before[1], mdc)
                css, icon, _ = VERDICTS.get(kind, VERDICTS["noise"])
                cell["verdict"] = {"css": css, "icon": icon, "text": text, "kind": kind,
                                   "delta_txt": signed(delta, metric.decimals),
                                   "previous_date": before[0]}
            cells.append(cell)
        rows.append({"subject": subject, "cells": cells,
                     "measured": sum(c is not None for c in cells),
                     "worse": sum(1 for c in cells if c and c["verdict"]
                                  and c["verdict"]["kind"] == "worse")})

    summary = []
    for index, col in enumerate(columns):
        values = [r["cells"][index]["value"] for r in rows if r["cells"][index]]
        info = {"n": len(values), "mean_txt": "", "sd_txt": "", "ref": None}
        if representative is not None:
            info["ref"] = reference.band_for(representative, col["metric"], _qualifiers(col))
        if len(values) >= 2:
            mean, sd = statistics.fmean(values), statistics.stdev(values)
            d = col["metric"].decimals
            info.update(mean_txt=cz(mean, d), sd_txt=cz(sd, d))
            if len(values) >= MIN_GROUP and sd > 0:
                _rank(rows, index, col["metric"], mean, sd)
        summary.append(info)
    return {"rows": rows, "summary": summary}


def _qualifiers(col) -> dict:
    return {"side": col["side"] if col["side"] != "B" else "", "mode": col["mode"],
            "speed": col["speed"], "segment": col["segment"]}


def _rank(rows, index, metric, mean, sd):
    """Postavení v týmu: z-skóre otočené tak, aby kladné bylo vždy „lépe“."""
    sign = {Direction.HIGHER: 1, Direction.LOWER: -1}.get(metric.direction)
    for row in rows:
        cell = row["cells"][index]
        if not cell:
            continue
        z = (cell["value"] - mean) / sd
        cell["z"] = z
        if sign is None:  # optimum / neutrální: bez hodnocení lépe–hůře
            cell["tier"] = "far" if abs(z) >= 1.5 else ""
        else:
            good = z * sign
            cell["tier"] = ("top" if good >= 1 else "low" if good <= -1 else "")
        cell["z_txt"] = f"{'+' if z > 0 else '−' if z < 0 else ''}{cz(abs(z), 1)}"
