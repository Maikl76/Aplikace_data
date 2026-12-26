"""
Oprava naměřeného čísla přímo ze zprávy (docs/zpravy.md).

Klik na číslo ukáže pokusy, ze kterých vzniklo. Oprava se zapíše u měření (audit „původně →
nově“ s důvodem), platí tedy i na kartě klienta a v grafech, a zpráva se přepočte. Číslo, které
aplikace dopočítává (poměr, W/kg, práh), řekne, z čeho vzniklo, a nabídne opravit to.
"""

from __future__ import annotations

from django.db import transaction
from django.urls import reverse

from apps.core import access
from apps.core.audit import record
from apps.core.models import AuditLog

from .markup import CLIENT

ZONES = "zony"                              # čísla ze stupňů testu


class CorrectionError(Exception):
    """Oprava nejde uložit; text chyby se ukáže v okénku."""


def _runs(report):
    """Provedení testů, ze kterých zpráva bere hodnoty."""
    from apps.measurements.models import ProtocolRun

    runs = ProtocolRun.objects.select_related("protocol", "session")
    if getattr(report, "is_team", False) or report.is_genetic:
        return runs.none()
    if report.is_period:
        return runs.filter(session__subject=report.subject, session__date__gte=report.period_from,
                           session__date__lte=report.period_to)
    return runs.filter(session_id=report.session_id)


def panel(report, user, *, metric: str, run: str = "") -> dict:
    """Co okénko ukáže: pokusy k opravě, z čeho je číslo dopočítané, nebo kde se opravuje."""
    from apps.analytics.derived import DERIVED, REF_PREFIX
    from apps.analytics.zone_data import COMPUTED
    from apps.catalog.models import MetricDef

    out = {"nadpis": "", "vysvetleni": "", "volby": [], "odkaz": None, "rows": [], "trials": [],
           "run": None, "ukazatel": "", "smi": access.can(user, "measure")}
    if metric == CLIENT:
        return {**out, "nadpis": "Hodnoty klienta",
                "vysvetleni": "Čísla v týmové zprávě jsou z měření klientů. Opravíte je u měření, "
                              "zpráva se pak přepočte sama.",
                "odkaz": {"url": reverse("subject_detail", args=[int(run)]),
                          "popis": "Otevřít kartu klienta"} if run.isdigit() else None}
    if metric in COMPUTED or metric == ZONES:
        found = _runs(report).filter(stages__isnull=False).order_by("-session__date").first()
        return {**out, "nadpis": "Prahy a tréninkové zóny",
                "vysvetleni": "Prahy a zóny aplikace počítá ze stupňů testu. Opravíte je v zadání "
                              "testu, zpráva se pak přepočte sama.",
                "odkaz": _entry_link(report, found, "") if found is not None else None}
    definition = MetricDef.objects.filter(code=metric).order_by("organization").first()
    if definition is None:
        return {**out, "nadpis": "Číslo",
                "vysvetleni": "Tohle číslo aplikace dopočítává z naměřených hodnot. Když nesedí, "
                              "klikněte na výsledek, ze kterého vychází."}
    out.update(nadpis=definition.name, ukazatel=metric)
    measured = (_runs(report).filter(trials__measurements__metric__code=metric)
                .exclude(external_ref__startswith=REF_PREFIX)
                .order_by("-session__date", "-is_primary", "started_at", "pk").distinct())
    spec = next((d for d in DERIVED if d["metric"] == metric), None)
    if spec is not None:
        sources = [_choice(report, code) for code, _ in (spec["numerator"], spec["denominator"])]
        return {**out, "vysvetleni": "Tohle číslo aplikace počítá z jiných. Opravte to, které "
                                     "nesedí:", "volby": [c for c in sources if c]}
    chosen = measured.filter(pk=int(run)).first() if str(run).isdigit() else None
    if chosen is None:
        days = list(measured)
        if len({r.session_id for r in days}) > 1:       # souhrn za období: které měření
            first: dict = {}
            for r in days:
                first.setdefault(r.session_id, r)
            return {**out, "vysvetleni": "Které měření opravit?", "volby": [
                {"popis": f"{r.session.date.day}. {r.session.date.month}. {r.session.date.year}",
                 "metrika": metric, "beh": r.pk} for r in first.values()]}
        chosen = days[0] if days else None
    if chosen is None:
        return {**out, "vysvetleni": "Tahle hodnota není z měření v téhle zprávě, opravit ji tu "
                                     "nejde."}
    return {**out, **_form(report, chosen, metric)}


def _form(report, run, metric: str) -> dict:
    from apps.measurements.forms import build_grid
    from apps.measurements.trials import trial_states

    rows = [r for r in build_grid(run) if r["metric"].code == metric]
    for row in rows:
        for cell in row["cells"]:
            cell["text"] = cell["value"].replace(".", ",")
    if not rows:
        return {"vysvetleni": "Hodnotu opravíte v zadání testu, zpráva se pak přepočte sama.",
                "odkaz": _entry_link(report, run, metric)}
    trials = trial_states(run)
    note = rows[0]["metric"].trial_rule_note
    return {"run": run, "rows": rows, "trials": trials, "odkaz": _entry_link(report, run, metric),
            "vysvetleni": "" if len(trials) < 2 else
            f"Zpráva ukazuje {note or 'průměr platných pokusů'}."}


def _choice(report, code: str) -> dict | None:
    from apps.catalog.models import MetricDef

    metric = MetricDef.objects.filter(code=code).order_by("organization").first()
    return {"popis": metric.name, "metrika": code, "beh": ""} if metric is not None else None


def _entry_link(report, run, metric: str) -> dict:
    query = f"?oprava={report.pk}" if report.session_id == run.session_id else ""
    anchor = f"&ukazatel={metric}#u-{metric}" if metric and query else ""
    return {"url": reverse("run_entry", args=[run.pk]) + query + anchor,
            "popis": "Otevřít celé měření"}


# --- uložení a krok zpět ------------------------------------------------------------------------------

def save(request, report) -> dict:
    """
    Uloží opravu z okénka. Vrací {"zprava": …, "nesedi": bool}; nic nezměněného neukládá.
    """
    from apps.measurements.forms import parse_field_name, parse_value
    from apps.measurements.views import ReasonMissing, _save_grid

    from . import edits, services

    if not access.can(request.user, "measure"):
        raise CorrectionError("Naměřené hodnoty smí opravit jen ten, kdo zadává měření.")
    metric = request.POST.get("metrika", "")
    pk = request.POST.get("beh", "")
    run = _runs(report).filter(pk=int(pk)).first() if pk.isdigit() else None
    if run is None:
        raise CorrectionError("Tohle měření do zprávy nepatří.")
    reason = " ".join(request.POST.get("duvod_opravy", "").split())[:500]
    for name, raw in request.POST.items():
        if parse_field_name(name) and raw.strip() and parse_value(raw) is None:
            raise CorrectionError(f"„{raw.strip()}“ není číslo.")
    before = state(run, metric)
    try:
        with transaction.atomic():
            result = _save_grid(request, run, reason=reason, require_reason=True, report=report)
    except ReasonMissing:
        raise CorrectionError("Napište krátce proč, zapíše se to k měření.") from None
    if not result.changed:
        return {"zprava": "Nic se nezměnilo.", "nesedi": False}
    services.data_changed(run.session)
    report.refresh_from_db()
    with edits.step(report, numbers=before):
        pass
    if result.flagged:
        return {"zprava": "Číslo je neobvyklé, proto se zatím nepočítá. Opravte ho, nebo "
                          "potvrďte, že je správně.", "nesedi": True}
    return {"zprava": "Opraveno u měření. Zpráva se přepočetla, přečtěte ještě její text.",
            "nesedi": False}


def state(run, metric: str) -> dict:
    """Hodnoty ukazatele a platnost pokusů před opravou – aby šel udělat krok zpět."""
    from apps.measurements.models import Measurement

    fields = ("value", "quality", "note", "side", "mode", "speed", "segment")
    values = [{**{f: getattr(m, f) for f in fields}, "pokus": m.trial.number}
              for m in Measurement.objects.filter(trial__protocol_run=run, metric__code=metric)
              .select_related("trial")]
    trials = [{"pokus": t.number, "platny": t.is_valid, "duvod": t.invalid_reason}
              for t in run.trials.all()]
    return {"beh": run.pk, "ukazatel": metric, "hodnoty": values, "pokusy": trials}


@transaction.atomic
def restore(report, before: dict, *, request=None) -> None:
    """Krok zpět po opravě čísla: hodnoty a platnost pokusů, jak byly (i to jde do auditu)."""
    from apps.analytics.derived import recompute
    from apps.catalog.models import MetricDef
    from apps.measurements.models import Measurement, Trial

    from . import services

    run = _runs(report).filter(pk=before.get("beh")).first()
    metric = MetricDef.objects.filter(code=before.get("ukazatel", "")).order_by(
        "organization").first()
    if run is None or metric is None:
        return
    now = state(run, metric.code)
    trials = {t.number: t for t in run.trials.all()}
    for item in before["pokusy"]:
        if (trial := trials.get(item["pokus"])) is not None:
            trial.is_valid, trial.invalid_reason = item["platny"], item["duvod"]
            trial.save()
    Measurement.objects.filter(trial__protocol_run=run, metric=metric).delete()
    for item in before["hodnoty"]:
        values = {k: v for k, v in item.items() if k != "pokus"}
        trial = trials.get(item["pokus"]) or Trial.objects.create(protocol_run=run,
                                                                  number=item["pokus"])
        Measurement.objects.create(trial=trial, metric=metric, **values)
    recompute(run.session)
    services.data_changed(run.session)
    report.refresh_from_db()
    if request is not None:
        record(request, AuditLog.Action.UPDATE, run, subject_code=run.session.subject.code,
               zmeny=[{"co": metric.name, "puvodne": _short(now), "nove": _short(before)}],
               duvod_opravy="krok zpět na stránce zprávy", oprava_ze_zpravy=report.report_number)


def _short(values: dict) -> str:
    return ", ".join(f"{v['pokus']}. pokus {v['value']:g}" for v in
                     sorted(values["hodnoty"], key=lambda v: v["pokus"]))[:300] or "bez hodnot"
