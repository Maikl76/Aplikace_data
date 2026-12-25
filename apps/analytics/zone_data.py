"""
Tréninkové zóny a prahy u testu a testovacího dne – data z databáze (výpočet v zones.py).

- **nastavení u testu** (``Protocol.zones``): ``setup_of``; ``enable`` uloží nastavení
  a doplní testu ukazatele prahů (Výkon na VT1, Tep na VT1…);
- **stupně testu** (``Stage``) a laktátové prahy z nich, uložené jako běžné ukazatele
  (Výkon na LT2…), takže na ně platí normy, MDC, vývoj v čase i pravidla: ``save_stages``,
  ``recompute``;
- **co ukázat** u testu ve dni, ve zprávě a v portálu: ``run_zones``, ``session_zones``.

Hodnoty ventilačních prahů a maxima zapisuje laborant do mřížky testu (ze softwaru
spiroergometru); laktátové prahy počítá aplikace a v mřížce se nezadávají.
"""

from __future__ import annotations

from . import zones as z

# ukazatele zatížení podle druhu testu (kolo a veslo = výkon, běžecký pás = rychlost)
LOAD_CODES = {
    z.POWER: {"vt1": "vt1_power", "vt2": "vt2_power", "max": "max_power",
              "lt1": "lt1_power", "lt2": "lt2_power"},
    z.SPEED: {"vt1": "vt1_speed", "vt2": "vt2_speed", "max": "max_speed",
              "lt1": "lt1_speed", "lt2": "lt2_speed"},
}
HR_CODES = {"vt1": "vt1_hr", "vt2": "vt2_hr", "max": "hr_max", "lt1": "lt1_hr", "lt2": "lt2_hr"}
LACTATE_CODES = {"lt1": "lt1_lactate", "lt2": "lt2_lactate"}
# vypočtené ze stupňů: nezadávají se v mřížce, do vyplněnosti testu se nepočítají
COMPUTED = frozenset({"lt1_power", "lt1_speed", "lt1_hr", "lt1_lactate",
                      "lt2_power", "lt2_speed", "lt2_hr", "lt2_lactate"})
# na maximu testu se nic nepočítá; když ho přístroj nedá, test je hotový i bez něj
OPTIONAL = frozenset({"max_power", "max_speed", "hr_max"})
NOTE = "vypočteno ze stupňů"
MISSING = {z.VENTILATORY: "ventilační prahy", z.LACTATE: "laktátové prahy"}
STAGE_LIMITS = {"heart_rate": (30, 250), "lactate": (0.1, 30), "smo2": (0, 100)}
LOAD_LIMITS = {z.POWER: (0, 2000), z.SPEED: (0, 40)}
MAX_STAGES = 30


def entered_codes(load: str) -> list[str]:
    """Ukazatele, které laborant zapíše do mřížky: VT1, VT2 a maximum (zatížení a tep)."""
    codes = LOAD_CODES[load]
    return [codes["vt1"], HR_CODES["vt1"], codes["vt2"], HR_CODES["vt2"],
            codes["max"], HR_CODES["max"]]


def computed_codes(load: str) -> list[str]:
    codes = LOAD_CODES[load]
    return [codes["lt1"], HR_CODES["lt1"], LACTATE_CODES["lt1"],
            codes["lt2"], HR_CODES["lt2"], LACTATE_CODES["lt2"]]


def setup_of(protocol) -> dict | None:
    """Platné nastavení zón testu; None = test zóny nepočítá."""
    if protocol is None or not protocol.zones:
        return None
    return z.validate(protocol.zones)[0]


def shared_metric(code: str):
    """Sdílený ukazatel prahu; chybí-li (katalog ještě nedoplněný), založí se podle výchozí sady."""
    from apps.catalog.models import MetricDef
    from apps.catalog.seed_data import METRICS

    metric = MetricDef.objects.filter(code=code, organization=None).first()
    if metric is not None:
        return metric
    spec = next(m for m in METRICS if m[0] == code)
    _, name, family, unit, direction, low, high, decimals = spec
    return MetricDef.objects.create(code=code, organization=None, name=name, family=family,
                                    unit=unit, direction=direction, plausible_min=low,
                                    plausible_max=high, decimals=decimals)


def enable(protocol, setup: dict) -> list[str]:
    """
    Uloží nastavení zón a doplní testu ukazatele prahů pro jeho zatížení. Ukazatele druhého
    zatížení (výkon ↔ rychlost) odebere, jen když k nim test nemá žádnou hodnotu. Vrací
    názvy přidaných ukazatelů.
    """
    from django.db.models import Max

    from apps.catalog.models import ProtocolMetric
    from apps.core import entrance
    from apps.measurements.models import Measurement

    load = setup["zatizeni"]
    protocol.zones = setup
    protocol.save(update_fields=["zones", "updated_at"])
    order = (protocol.protocol_metrics.aggregate(top=Max("order"))["top"] or 0) + 1
    added = []
    key_codes = {LOAD_CODES[load]["vt2"], LOAD_CODES[load]["lt2"]}
    for code in entered_codes(load) + computed_codes(load):
        metric = shared_metric(code)
        _, created = ProtocolMetric.objects.get_or_create(
            protocol=protocol, metric=metric,
            defaults={"order": order, "sides": ["B"], "is_primary": code in key_codes,
                      "is_optional": code in OPTIONAL})
        if created:
            order += 1
            added.append(metric.name)
    other = z.SPEED if load == z.POWER else z.POWER
    for code in set(LOAD_CODES[other].values()) - set(LOAD_CODES[load].values()):
        # zvenku nejde zjistit, zda ukazatel nemá hodnoty – pak zůstane (opatrnější volba)
        used = entrance.in_use(lambda code=code: Measurement.objects.filter(
            trial__protocol_run__protocol=protocol, metric__code=code).exists())
        if not used:
            protocol.protocol_metrics.filter(metric__code=code).delete()
    return added


def disable(protocol) -> None:
    """Test přestane počítat zóny. Ukazatele a hodnoty zůstanou (data se nemažou)."""
    protocol.zones = None
    protocol.save(update_fields=["zones", "updated_at"])


# --- stupně ---------------------------------------------------------------------------------

def stages_of(run) -> list[z.Stage]:
    return [z.Stage(load=s.load, hr=s.heart_rate, lactate=s.lactate, smo2=s.smo2)
            for s in run.stages.all()]


def parse_stages(rows: list[dict], load: str) -> tuple[list[dict], list[str]]:
    """
    Řádky formuláře stupňů → (stupně, chyby). Prázdný řádek se vynechá; řádek s tepem nebo
    laktátem musí mít zatížení; zatížení musí stoupat; hodnoty v rozumném rozsahu.
    """
    out, errors = [], []
    unit = z.LOADS[load]["unit"]
    for index, row in enumerate(rows, start=1):
        values = {key: z.number(row.get(key)) for key in ("load", "heart_rate", "lactate",
                                                          "smo2")}
        texts = [str(row.get(key) or "").strip() for key in values]
        if not any(texts):
            continue
        for key, text in zip(values, texts, strict=True):
            if text and values[key] is None:
                errors.append(f"Stupeň {index}: „{text}“ není číslo.")
        if values["load"] is None:
            if not any(e.startswith(f"Stupeň {index}:") for e in errors):
                errors.append(f"Stupeň {index}: chybí zatížení ({unit}).")
            continue
        low, high = LOAD_LIMITS[load]
        if not low < values["load"] <= high:
            errors.append(f"Stupeň {index}: zatížení {values['load']:g} {unit} je "
                          "mimo rozumný rozsah – překlep?")
        for key, (low, high) in STAGE_LIMITS.items():
            if values[key] is not None and not low <= values[key] <= high:
                label = {"heart_rate": "tep", "lactate": "laktát", "smo2": "SmO2"}[key]
                errors.append(f"Stupeň {index}: {label} {values[key]:g} je mimo rozumný "
                              "rozsah – překlep?")
        out.append(values)
    if len(out) > MAX_STAGES:
        errors.append(f"Stupňů může být nejvýš {MAX_STAGES}.")
    if not errors and any(b["load"] <= a["load"] for a, b in zip(out, out[1:], strict=False)):
        errors.append("Zatížení musí od prvního stupně stoupat – zkontrolujte pořadí stupňů.")
    return out, errors


def save_stages(run, stages: list[dict]) -> bool:
    """Nahradí stupně testu a přepočítá laktátové prahy. Vrací, zda se něco změnilo."""
    from django.db import transaction

    from apps.measurements.models import Stage

    current = [(s.load, s.heart_rate, s.lactate, s.smo2) for s in run.stages.all()]
    wanted = [(s["load"], s["heart_rate"], s["lactate"], s["smo2"]) for s in stages]
    with transaction.atomic():
        if current != wanted:
            run.stages.all().delete()
            Stage.objects.bulk_create([
                Stage(protocol_run=run, number=i, load=s["load"], heart_rate=s["heart_rate"],
                      lactate=s["lactate"], smo2=s["smo2"])
                for i, s in enumerate(stages, start=1)])
        thresholds_changed = recompute(run)
    return current != wanted or thresholds_changed


def recompute(run, setup: dict | None = None) -> bool:
    """
    Laktátové prahy ze stupňů do ukazatelů (Výkon/Rychlost, Tep a Laktát na LT1 a LT2).
    Práh, který nejde určit, se smaže. Zapisuje jen, co se změnilo; vrací, zda se něco změnilo.
    """
    from apps.measurements import unusual
    from apps.measurements.models import Measurement, Side, Trial

    setup = setup if setup is not None else setup_of(run.protocol)
    if setup is None:
        return False
    load = setup["zatizeni"]
    result = z.lactate_thresholds(stages_of(run), setup)
    wanted = {}
    for key in ("lt1", "lt2"):
        point = getattr(result, key)
        if point is None:
            continue
        note = f"{NOTE}: {z.method_text(setup[key])}"[:255]
        for code, value in ((LOAD_CODES[load][key], point.load), (HR_CODES[key], point.hr),
                            (LACTATE_CODES[key], point.lactate)):
            if value is not None:
                wanted[code] = (value, note)
    existing = {m.metric.code: m for m in Measurement.objects.filter(
        trial__protocol_run=run, metric__code__in=COMPUTED).select_related("metric")}
    changed = False
    for code in COMPUTED:
        stored = existing.get(code)
        if code not in wanted:
            if stored is not None:
                stored.delete()
                changed = True
            continue
        metric = stored.metric if stored is not None else shared_metric(code)
        value, note = round(wanted[code][0], metric.decimals), wanted[code][1]
        # rozhodnutí člověka (potvrzeno, nepočítat) platí dál, dokud se číslo nezmění
        quality = unusual.quality_of(
            metric, value, keep=stored.quality if stored and stored.value == value else "")
        if stored is not None and (stored.value, stored.note, stored.quality) == (value, note,
                                                                                  quality):
            continue
        if stored is not None:
            stored.value, stored.note, stored.quality = value, note, quality
            stored.save(update_fields=["value", "note", "quality"])
        else:
            trial, _ = Trial.objects.get_or_create(protocol_run=run, number=1)
            Measurement.objects.update_or_create(
                trial=trial, metric=metric, side=Side.BILATERAL, mode="", speed=None,
                segment="", defaults={"value": value, "note": note, "quality": quality})
        changed = True
    return changed


def recompute_protocol(protocol) -> int:
    """Přepočítá prahy u všech provedení testu se stupni (po změně metody). Vrací počet změn."""
    from apps.measurements.models import ProtocolRun

    setup = setup_of(protocol)
    runs = ProtocolRun.objects.filter(protocol=protocol, stages__isnull=False).distinct()
    return sum(recompute(run, setup) for run in runs.select_related("protocol"))


def recompute_all() -> int:
    """Přepočítá prahy u všech testů se stupni (příkaz prepocitat_odvozene při startu)."""
    from apps.measurements.models import ProtocolRun

    runs = (ProtocolRun.objects.filter(stages__isnull=False, protocol__zones__isnull=False)
            .distinct().select_related("protocol"))
    return sum(recompute(run) for run in runs)


# --- co ukázat ------------------------------------------------------------------------------

def _day_values(run) -> dict:
    """Hodnoty dne ukazatelů provedení bez kvalifikátorů (platné pokusy, pravidlo metriky)."""
    from apps.measurements.models import Measurement

    by_code, metrics = {}, {}
    for m in (Measurement.objects.counted().filter(trial__protocol_run=run, mode="", speed=None,
                                                   segment="", side__in=("", "B"))
              .select_related("metric").order_by("trial__number")):
        by_code.setdefault(m.metric.code, []).append(m.value)
        metrics[m.metric.code] = m.metric
    return {code: metrics[code].day_value(values) for code, values in by_code.items()}


def _point(values: dict, load: str, key: str) -> z.Point | None:
    value = values.get(LOAD_CODES[load][key])
    hr = values.get(HR_CODES[key])
    if value is None and hr is None:
        return None
    return z.Point(load=value, hr=hr, lactate=values.get(LACTATE_CODES.get(key, "")))


def _threshold_row(label: str, point: z.Point | None, load: str, *, lactate: bool,
                   smo2_points=()) -> dict:
    return {
        "nazev": label,
        "zatizeni": z.load_text(point.load, load) if point else "",
        "tempo": (z.pace_text(point.load) if point and load == z.SPEED else ""),
        "tep": z.hr_text(point.hr) if point else "",
        "laktat": z.lactate_text(point.lactate) if point and lactate else "",
        # okysličení svalu na prahu: odečtené ze stupňů, jen uvnitř změřeného rozsahu
        "smo2": z.smo2_text(z.inside(list(smo2_points), point.load)) if point else "",
    }


def _stage_rows(stages, load: str) -> list[dict]:
    """Stupně testu čísly, jak je ukáže zpráva (tabulka ke grafu)."""
    return [{"zatizeni": z.load_text(s.load, load, unit=False), "tep": z.hr_text(s.hr),
             "laktat": z.lactate_text(s.lactate), "smo2": z.smo2_text(s.smo2)}
            for s in stages]


def _smo2_summary(stages, load: str) -> dict | None:
    """SmO2 na prvním stupni a nejnižší hodnota – texty do zprávy; bez SmO2 None."""
    summary = z.smo2_summary(stages)
    if summary is None:
        return None
    (first_load, first), (low_load, lowest) = summary["first"], summary["lowest"]
    return {"prvni": z.smo2_text(first), "prvni_zatizeni": z.load_text(first_load, load),
            "nejnizsi": z.smo2_text(lowest), "nejnizsi_zatizeni": z.load_text(low_load, load),
            # nejnižší hodnota hned na prvním stupni = SmO2 v testu neklesalo
            "klesa": low_load > first_load}


def run_zones(run) -> dict | None:
    """
    Prahy a zóny jednoho provedení testu: hodnoty prahů (ventilačních i laktátových),
    zóny z prahů podle nastavení, stupně a poznámky. None = test zóny nepočítá, nebo nemá
    žádná data (ani prahy, ani stupně).
    """
    setup = setup_of(run.protocol)
    if setup is None:
        return None
    load = setup["zatizeni"]
    values = _day_values(run)
    stages = stages_of(run)
    vt = {"prah1": _point(values, load, "vt1"), "prah2": _point(values, load, "vt2")}
    lt = {"prah1": _point(values, load, "lt1"), "prah2": _point(values, load, "lt2")}
    top = _point(values, load, "max")
    if not stages and not any([*vt.values(), *lt.values(), top]):
        return None
    lactate = z.lactate_thresholds(stages, setup)

    needed = {zone["do"]["kotva"] for zone in setup["zony"][:-1]}
    sources = {z.VENTILATORY: vt, z.LACTATE: lt}

    def complete(anchors):
        full = {**anchors, "max": top}
        return all(full.get(k) is not None and full[k].load is not None for k in needed)

    preferred = setup["prahy"]
    other = z.LACTATE if preferred == z.VENTILATORY else z.VENTILATORY
    used = (preferred if complete(sources[preferred])
            else other if complete(sources[other]) else preferred)
    anchors = {**sources[used], "max": top}
    zones, why = z.zone_table(setup, anchors, z.hr_points_of(stages, anchors))
    rows = z.zone_rows(zones, load) if zones else []
    note = ""
    if rows and used != preferred:
        note = (f"Zóny jsou podle {z.SOURCES[used]}, protože {MISSING[preferred]} "
                "u tohoto testu chybí.")
    thresholds = []
    smo2_points = z.series(stages, "smo2")
    for label, point in (("Práh 1 – ventilační (VT1)", vt["prah1"]),
                         ("Práh 2 – ventilační (VT2)", vt["prah2"])):
        if point is not None:
            thresholds.append(_threshold_row(label, point, load, lactate=False,
                                             smo2_points=smo2_points))
    for label, point in (("Práh 1 – laktátový (LT1)", lt["prah1"]),
                         ("Práh 2 – laktátový (LT2)", lt["prah2"])):
        if point is not None:
            thresholds.append(_threshold_row(label, point, load, lactate=True,
                                             smo2_points=smo2_points))
    if top is not None:
        thresholds.append(_threshold_row("Maximum testu", top, load, lactate=False,
                                         smo2_points=smo2_points))
    spec = z.LOADS[load]
    return {
        "run": run, "protocol": run.protocol, "setup": setup, "load": load,
        "load_label": spec["label"], "unit": spec["unit"], "speed": load == z.SPEED,
        "stages": stages, "lactate": lactate, "vt": vt, "lt": lt, "max": top,
        "has_lactate": any(s.lactate is not None for s in stages),
        "has_smo2": any(s.smo2 is not None for s in stages),
        # okysličení svalu: souhrn (první stupeň, nejnižší hodnota) a stupně čísly
        "smo2": _smo2_summary(stages, load),
        "stage_rows": _stage_rows(stages, load),
        "lt_methods": {"lt1": z.method_text(setup["lt1"]), "lt2": z.method_text(setup["lt2"])},
        "lt_sources": {key: z.METHOD_SOURCES[setup[key]["metoda"]] for key in ("lt1", "lt2")},
        "thresholds": thresholds,
        "zones": rows, "zones_from": used if rows else "",
        # hranice zón v číslech (graf průběhu testu): (od, do, číslo zóny)
        "zone_bounds": [(zone.low.load if zone.low else None,
                         zone.high.load if zone.high else None, zone.number) for zone in zones],
        "zones_from_text": z.SOURCES[used] if rows else "",
        "zones_missing": "" if rows else why or "chybí prahy",
        "zones_note": note,
        "source": setup.get("zdroj", ""),
    }


def session_zones(session) -> list[dict]:
    """Prahy a zóny testovacího dne: hlavní provedení testů se zónami, která mají data."""
    runs = (session.protocol_runs.filter(is_primary=True, protocol__zones__isnull=False)
            .select_related("protocol").prefetch_related("stages")
            .order_by("started_at", "created_at"))
    return [data for run in runs if (data := run_zones(run)) is not None]


def refresh_session(session) -> bool:
    """Prahy ze stupňů podle dnešního nastavení testu (metodik mohl metodu změnit zvenku)."""
    runs = (session.protocol_runs.filter(protocol__zones__isnull=False, stages__isnull=False)
            .distinct().select_related("protocol"))
    return any([recompute(run) for run in runs])
