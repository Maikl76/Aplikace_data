"""
Genetická zpráva: deterministické sestavení z toho, co potvrdil garant.

Dvě podoby z jednoho obsahu (``compose``):

- klient dostane krátkou zprávu (``brief``): u každého genu téma, výsledek, co znamená, co se
  z něj poznat nedá a co s tím; společná doporučení jednou a měření podle jeho cíle. Bez zdrojů,
  verzí karet a tabulek;
- lékař dostane podrobnou zprávu: cíl klienta a podklady → přehled genotypů → výsledky podle
  oblastí → doporučení s důvody → co doplnit nebo změřit → omezení a očíslované zdroje.

Zpráva říká jen to, na co garant oblasti odpověděl (apps/genetics/answers.py): otázka bez platné
odpovědi se prostě vynechá, gen bez významu výsledku se uvede jako neinterpretovaný. Neověřená
věta (``[OVĚŘIT]``) se nedostane ani k lékaři.

Měření z testování: u oblasti se zapnutými hodnotami (Domain.show_measurements) zpráva pro lékaře
uvede hodnotu s testem, datem a kvalitou, normu jen s referenčním souborem; u vypnuté jen to,
které výsledky jsou k dispozici. Měření k doplnění se nabízí podle cíle klienta
(Recommendation.goals), ne jen proto, že varianta je v panelu.

Co tu platí bez výjimky: doporučení nese důvod; při rozporu se nic nevybírá – jde to k odbornému
posouzení; žádné genetické skóre; naměřená výkonnost se uvádí vedle genotypu, nikdy jako jeho
potvrzení. Jazykový model smí napsat jen spojovací souhrn zprávy pro lékaře a ten se kontroluje
proti nepřípustným výrokům i číslům.
"""

import hashlib
import json
import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from apps.analytics import queries
from apps.analytics.services import NEED_SD, NormIndex, find_norm
from apps.catalog import thresholds
from apps.measurements import questionnaires
from apps.measurements.models import Measurement, ProtocolRun, TestSession
from apps.reports import results
from apps.reports.models import Audience, Report
from apps.rules import engine
from apps.rules.engine import RuleError

from . import answers as gene_answers
from . import clients, crypto, notation, wording
from . import services as genetics
from .models import ContextScenario, ForbiddenStatement, Genotype, Recommendation
from .seed import QUESTIONNAIRE_CODE

logger = logging.getLogger(__name__)

TITLE = "Zpráva z genetického vyšetření"
SERIES = "FTG"
AUDIENCES = (Audience.ATHLETE, Audience.CLINICIAN)
DISCLAIMER = (
    "Výsledek genetického vyšetření je dílčí biologická informace. Neurčuje aktuální "
    "výkonnost, vhodný sport, účinek doplňků stravy ani riziko poranění a nenahrazuje měření "
    "ani posouzení zdravotního stavu lékařem. Každé doporučení platí jen v uvedeném kontextu "
    "a s uvedeným důvodem."
)
LIMITATIONS = [
    "Zpráva popisuje jednotlivé varianty zvlášť; genetické skóre neexistuje a varianty se "
    "nesčítají.",
    "Odpovědi v dotazníku jsou zkušenost klienta; genetický účinek nepotvrzují ani nevyvracejí.",
    "Naměřená výkonnost není potvrzením genetické příčiny; měření a genotyp se uvádějí vedle sebe.",
    "Populační asociace z literatury neříkají, jak se varianta projeví u konkrétního člověka.",
]
EMPTY = ("Zpráva by byla prázdná: u žádného z testovaných genů garant zatím nepotvrdil, co "
         "výsledek znamená (Genetika → Geny).")
# Proč zpráva o genu mlčí: na výsledku není, laboratoř ho ještě nedočetla, garant nepotvrdil text.
NO_RESULT, WAITS, NO_TEXT = "chybi", "ceka", "text"
MEASUREMENT_MONTHS = 12
KIND_ORDER = [k for k, _ in Recommendation.Kind.choices]
MAX_WORDS = 160
CAFFEINE_KEY = "kofein_mg_kg"
MEASUREMENT_NOTE = ("Měření popisuje aktuální stav klienta a má přednost před genotypem; "
                    "genotyp nepotvrzuje ani nevysvětluje.")
MODE_NOTE = {
    "hodnoty": "Měření z testování jsou u oblastí uvedena vedle genotypu (test, datum, kvalita; "
               "norma jen s referenčním souborem). Naměřená výkonnost není potvrzením genetické "
               "příčiny.",
    "dostupnost": "Fenotypová měření se v této zprávě nevyhodnocují; u oblastí je jen uvedeno, "
                  "které výsledky z testování jsou k dispozici.",
    "smisene": "U části oblastí jsou uvedeny hodnoty měření (test, datum, kvalita; norma jen "
               "s referenčním souborem), u ostatních jen to, které výsledky jsou k dispozici. "
               "Naměřená výkonnost není potvrzením genetické příčiny.",
}


class GeneticsReportError(Exception):
    """Zprávu nejde sestavit nebo vydat – uživatel se musí dozvědět proč."""


# --- sestavení obsahu -------------------------------------------------------------

def _norm(text: str) -> str:
    return " ".join((text or "").replace("„", "").replace("“", "").replace('"', "")
                    .lower().split()).rstrip(".")


def _value(number, metric) -> str:
    text = f"{number:.{metric.decimals}f}".replace(".", ",")
    unit = metric.unit if metric.unit and metric.unit != "-" else ""
    return f"{text} {unit}".strip()


def _availability(subject, protocol) -> dict | None:
    """Má klient z posledního roku výsledek testu? Jen hodnoty, bez výkladu."""
    from apps.analytics import queries
    from apps.measurements.models import ProtocolRun

    since = timezone.localdate() - timedelta(days=30 * MEASUREMENT_MONTHS)
    run = (ProtocolRun.objects.filter(session__subject=subject, protocol=protocol,
                                      is_primary=True, session__date__gte=since)
           .select_related("session").order_by("-session__date", "-pk").first())
    if run is None:
        return None
    primary = set(protocol.protocol_metrics.filter(is_primary=True)
                  .values_list("metric__code", flat=True))
    rows = [f"{entry['metric'].name} {_value(entry['value'], entry['metric'])}"
            for key, entry in queries.session_metric_values(run.session).items()
            if entry["protocol"] == protocol.code and key[0] in primary]
    return {"date": run.session.date.isoformat(),
            "date_txt": run.session.date.strftime("%d.%m.%Y"), "values": rows}


def _window(until):
    return until - timedelta(days=30 * MEASUREMENT_MONTHS)


def _latest_session(subject, until, *, metric=None):
    """Poslední testovací den z posledního roku s platným měřením (daného ukazatele)."""
    values = Measurement.objects.counted().filter(
        trial__protocol_run__session=OuterRef("pk"), trial__protocol_run__is_primary=True)
    if metric is not None:
        values = values.filter(metric=metric)
    return (TestSession.objects.filter(Exists(values), subject=subject, date__lte=until,
                                       date__gte=_window(until))
            .order_by("-date", "-pk").first())


def _norm_words(z: float, metric) -> str:
    from apps.reports.facts import _norm_words as words

    return words(z, metric)


def _trials(count: int) -> str:
    return (f"{count} platný pokus" if count == 1 else
            f"{count} platné pokusy" if 2 <= count <= 4 else f"{count} platných pokusů")


def _run_info(session, protocol_code, metric, cache) -> dict:
    """Test (protokol a verze) a kvalita měření ukazatele v daném dni."""
    key = ("run", session.pk, protocol_code, metric.pk)
    if key in cache:
        return cache[key]
    run = (ProtocolRun.objects.filter(session=session, protocol__code=protocol_code,
                                      is_primary=True)
           .select_related("protocol").order_by("pk").first())
    info = {"test": "", "kvalita": ""}
    if run is not None:
        info["test"] = f"{run.protocol.name} (v{run.protocol.version})"
        rows = Measurement.objects.counted().filter(trial__protocol_run=run, metric=metric)
        parts = [_trials(rows.values("trial").distinct().count())]
        qualities = set(rows.values_list("quality", flat=True))
        if Measurement.Quality.MANUAL in qualities:
            parts.append("ručně upraveno")
        if Measurement.Quality.CONFIRMED in qualities:
            parts.append("neobvyklá hodnota, ověřená")
        info["kvalita"] = ", ".join(parts)
    cache[key] = info
    return info


def _available(subject, domain, *, until) -> list[dict]:
    """Které výsledky oblasti z posledního roku jsou k dispozici – bez hodnot a bez výkladu."""
    out, seen = [], set()
    for metric in domain.metrics.filter(is_active=True):
        session = _latest_session(subject, until, metric=metric)
        if session is None:
            continue
        runs = (ProtocolRun.objects.filter(
            Exists(Measurement.objects.counted().filter(trial__protocol_run=OuterRef("pk"),
                                                        metric=metric)),
            session=session, is_primary=True).select_related("protocol"))
        for run in runs:
            if (run.protocol_id, session.pk) in seen:
                continue
            seen.add((run.protocol_id, session.pk))
            out.append({"test": run.protocol.name, "datum": session.date.strftime("%d.%m.%Y"),
                        "iso": session.date.isoformat()})
    out.sort(key=lambda r: (r["test"], r["iso"]))
    return out


def _phenotype(subject, domain, *, until, norms, cache) -> list[dict]:
    """
    Měření oblasti: poslední hodnota každého ukazatele oblasti s testem,
    datem a kvalitou, norma slovy jen se zdrojem referenčního souboru a změna
    proti minulému měření podle MDC. Bez výkladu vůči genotypu.
    """
    rows = []
    for metric in domain.metrics.filter(is_active=True).order_by("name"):
        session = _latest_session(subject, until, metric=metric)
        if session is None:
            continue
        values = cache.setdefault(("values", session.pk), queries.session_metric_values(session))
        previous = cache.setdefault(("previous", session.pk),
                                    queries.previous_session_values(session))
        for key, entry in values.items():
            if key[0] != metric.code:
                continue
            value = entry["value"]
            row = {"ukazatel": metric.name,
                   "upresneni": results.qualifier_label({"side": entry["side"], "mode": entry["mode"],
                                                         "speed": entry["speed"],
                                                         "segment": entry["segment"]}),
                   "hodnota": _value(value, metric), "datum": session.date.strftime("%d.%m.%Y"),
                   "norma": "", "norma_zdroj": "", "norma_plati_pro": "", "zmena": "", "zmena_kod": "",
                   **_run_info(session, entry["protocol"], metric, cache)}
            norm = find_norm(metric, subject, side=entry["side"], mode=entry["mode"],
                             speed=entry["speed"], protocol=entry["protocol"], day=session.date,
                             norms=norms, need=NEED_SD)
            if (norm is not None and norm.source_citation.strip()
                    and (z := norm.z_score(value)) is not None):
                row["norma"] = _norm_words(z, metric)
                row["norma_zdroj"] = norm.source_citation.strip() + (
                    f", n = {norm.sample_size}" if norm.sample_size else "")
                if not norm.is_general:
                    row["norma_plati_pro"] = norm.scope_label
            prev = previous.get(key)
            if prev is not None:
                where = {"side": entry["side"], "mode": entry["mode"], "speed": entry["speed"],
                         "protocol": entry["protocol"], "day": session.date}
                mdc = norms.thresholds.mdc(metric, subject, **where)
                swc = norms.thresholds.swc(metric, subject, **where)
                verdict, kind = results.change_verdict(metric, value - prev["value"], mdc, swc)
                row["zmena"] = (f"{verdict} (minule {_value(prev['value'], metric)}, "
                                f"{prev['date'].strftime('%d.%m.%Y')})")
                row["zmena_kod"] = kind
            rows.append(row)
    return rows


def _fatigue(subject, until) -> list[dict]:
    """Subjektivní únava v testovacích dnech a RPE po testech – jak je klient uvedl."""
    rows = []
    sessions = (TestSession.objects.filter(subject=subject, date__lte=until, date__gte=_window(until))
                .order_by("-date", "-pk")[:5])
    for session in sessions:
        rpe = [f"{a['value']:g}" for item in questionnaires.summary(session)
               if item["questionnaire"].code == questionnaires.RPE
               for a in item["answers"] if a["value"] is not None]
        if session.fatigue_rating or rpe:
            rows.append({"datum": session.date.strftime("%d.%m.%Y"),
                         "unava": session.fatigue_rating, "rpe": rpe})
    return rows


def _dose(run) -> float:
    try:
        return float((run.conditions or {}).get(CAFFEINE_KEY) or 0)
    except (TypeError, ValueError):
        return 0.0


def _caffeine(subject, until) -> list[dict]:
    """
    Pokus s kofeinem: provedení testu s dávkou kofeinu (podmínka kofein_mg_kg)
    proti nejbližšímu provedení téhož testu bez kofeinu. Jen klíčové ukazatele
    testu, změna posouzená podle MDC – bez vztahu ke genotypu.
    """
    runs = list(ProtocolRun.objects.filter(session__subject=subject, session__date__lte=until,
                                           session__date__gte=_window(until))
                .select_related("protocol", "session").order_by("session__date", "pk"))
    out = []
    for run in runs:
        dose = _dose(run)
        if not dose:
            continue
        controls = [r for r in runs if r.protocol_id == run.protocol_id and not _dose(r)]
        if not controls:
            continue
        control = min(controls, key=lambda r: (abs((r.session.date - run.session.date).days), r.pk))
        rows = _compare_runs(run, control)
        if rows:
            out.append({"test": run.protocol.name, "davka": dose,
                        "s_kofeinem": run.session.date.strftime("%d.%m.%Y"),
                        "bez": control.session.date.strftime("%d.%m.%Y"), "rozdily": rows})
    return out


def _compare_runs(run, control) -> list[dict]:
    primary = set(run.protocol.protocol_metrics.filter(is_primary=True)
                  .values_list("metric__code", flat=True))
    values, metrics = results._run_values(run)
    base, _ = results._run_values(control)
    rows = []
    for key, trials in values.items():
        metric = metrics[key]
        if metric.code not in primary or key not in base:
            continue
        value, before = metric.day_value(trials), metric.day_value(base[key])
        mdc = thresholds.mdc_for(metric, run.session.subject, side=key[1], mode=key[2],
                                 speed=key[3], protocol=run.protocol, day=run.session.date)
        verdict, kind = results.change_verdict(metric, value - before, mdc)
        unit = metric.unit if metric.unit and metric.unit != "-" else ""
        rows.append({"ukazatel": metric.name, "s_kofeinem": _value(value, metric),
                     "bez": _value(before, metric),
                     "rozdil": f"{results.signed(value - before, metric.decimals)} {unit}".strip(),
                     "posouzeni": verdict, "kod": kind})
    return rows


def _goal(answers: dict, subject, chosen: str | None = None) -> dict:
    """
    Cíl klienta: poslední odpověď na jedinou otázku, kterou zpráva potřebuje (u klienta
    genetiky), jinak z dotazníku; sport a zaměření z dotazníku, jinak z karty klienta.
    """
    out = {}
    for code, label in (("hlavni_sport", "sport"), ("zamereni", "zamereni"), ("cil", "cil"),
                        ("cil_upresneni", "upresneni")):
        answer = answers.get(code)
        if answer is not None and answer.is_answered and answer.display():
            out[label] = answer.display()
    answer = answers.get("cil")
    if answer is not None and answer.is_answered and answer.choices:
        out["kod"] = answer.choices[0]
    code = clients.goal_code(subject) if chosen is None else chosen
    if code and code != out.get("kod"):
        out.pop("upresneni", None)            # upřesnění patřilo k jinému cíli
        out["kod"], out["cil"] = code, dict(clients.goal_options()).get(code, code)
    if "sport" not in out and subject.sport_id:
        out["sport"] = subject.sport.name
    return out


def questionnaire_fingerprint(questionnaire) -> str:
    """Verze dotazníku: otisk otázek (kód, znění, druh, možnosti) – mění se s každou úpravou."""
    rows = [[q.code, q.section, q.text, q.kind, q.options, q.help_text, q.unit, q.scale_min,
             q.scale_max] for q in questionnaire.questions.order_by("order", "pk")]
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False, sort_keys=True)
                          .encode("utf-8")).hexdigest()[:10]


def _questionnaire(response) -> dict | None:
    if response is None:
        return None
    sections = []
    for section in questionnaires.sections(response.questionnaire, response):
        rows = [{"otazka": item["question"].text, "odpoved": item["answer"].display()}
                for item in section["questions"]
                if item["answer"] is not None and item["answer"].state != "missing"]
        if rows:
            sections.append({"oddil": section["name"], "odpovedi": rows})
    return {"nazev": response.questionnaire.name, "vyplneno": response.created_at.isoformat(),
            "vyplneno_txt": response.created_at.strftime("%d.%m.%Y"),
            "zdroj": response.get_source_display(), "oddily": sections,
            "otisk": questionnaire_fingerprint(response.questionnaire)}


def _context_for(card, genotype: str, answers: dict, measurement=None) -> list[dict]:
    """
    Aktivní scénáře: z dotazníku ty, které spouští odpověď klienta; s měřením
    ty, jejichž podmínka (zápis jako u pravidel) sedí na poslední testovací den.
    """
    out = []
    scenarios = (card.scenarios.filter(is_active=True).select_related("question")
                 .prefetch_related("texts"))
    for scenario in scenarios:
        text = next((t.text for t in scenario.texts.all() if t.genotype == genotype), "")
        text = wording.client(wording.confirmed(text, drop=True))
        if not text:
            continue
        if scenario.kind == ContextScenario.Kind.QUESTIONNAIRE:
            if scenario.question_id is None:
                continue
            answer = answers.get(scenario.question.code)
            if scenario.matches(answer):
                out.append({"zdroj": "z dotazníku", "otazka": scenario.question.text,
                            "odpoved": answer.display(), "text": text})
        elif scenario.kind == ContextScenario.Kind.MEASUREMENT and measurement and scenario.condition:
            try:
                matched = engine.evaluate(scenario.condition, measurement["context"])
            except RuleError as exc:
                logger.warning("Scénář %s: %s", scenario.pk, exc)
                continue
            if matched:
                out.append({"zdroj": f"z měření {measurement['datum']}", "otazka": scenario.statement,
                            "odpoved": "", "text": text})
    return out


def _recommendation(rec, variant, genotype_label, text: str) -> dict:
    return {"druh": rec.get_kind_display(), "druh_kod": rec.kind, "text": text,
            "duvod": rec.get_basis_display(), "duvod_kod": rec.basis,
            "klic": rec.merge_key, "varianta": variant.label, "genotyp": genotype_label,
            "test": rec.protocol.name if rec.protocol_id else "",
            "test_kod": rec.protocol.code if rec.protocol_id else "",
            "cile": list(rec.goals or []), "hodnoty": variant.domain.show_measurements}


def _merge(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """
    Sloučení doporučení napříč kartami podle klíče: stejný text = jedno
    doporučení s více důvody; různé texty pod jedním klíčem = rozpor
    k odbornému posouzení. Bez klíče se slučuje jen doslova stejný text.
    """
    groups: dict[str, list[dict]] = {}
    for row in rows:
        key = row["klic"] or f"text:{_norm(row['text'])}"
        groups.setdefault(key, []).append(row)
    merged, conflicts = [], []
    for key, items in groups.items():
        texts = {_norm(i["text"]) for i in items}
        if len(texts) == 1:
            first = items[0]
            by_basis: dict[str, list[str]] = {}
            for i in items:     # stejný důvod jednou, s variantami za ním
                found = by_basis.setdefault(i["duvod"], [])
                if (label := f"{i['varianta']} {i['genotyp']}") not in found:
                    found.append(label)
            merged.append({
                "druh": first["druh"], "druh_kod": first["druh_kod"], "text": first["text"],
                "duvody": [f"{basis}: {', '.join(sorted(labels))}"
                           for basis, labels in sorted(by_basis.items())],
                "varianty": sorted({i["varianta"] for i in items}),
                "slouceno": len(items),
            })
        else:
            conflicts.append({
                "klic": key, "varianty": sorted({i["varianta"] for i in items}),
                "moznosti": [{"varianta": i["varianta"], "genotyp": i["genotyp"],
                              "text": i["text"], "duvod": i["duvod"]} for i in items],
            })
    merged.sort(key=lambda r: (KIND_ORDER.index(r["druh_kod"]), r["text"]))
    return merged, conflicts


def _to_measure(rows: list[dict], subject, goal: dict) -> tuple[list[dict], list[dict]]:
    """
    Co by bylo vhodné změřit – podle cíle klienta, ne jen proto, že varianta
    je v panelu – a zda už výsledek v aplikaci je (bez výkladu). Vrací
    (návrhy, návrhy karet mimo cíl klienta).
    """
    from apps.catalog.models import Protocol

    code = goal.get("kod", "")
    out, outside, seen = [], [], {}
    for row in rows:
        key = (row["test_kod"], _norm(row["text"]))
        if key in seen:
            if row["varianta"] not in seen[key]["varianty"]:
                seen[key]["varianty"].append(row["varianta"])
            continue
        matched = bool(code and row["cile"] and code in row["cile"])
        item = {"text": row["text"], "test": row["test"], "duvod": row["duvod"],
                "varianty": [row["varianta"]], "k_dispozici": None, "hodnoty": row["hodnoty"],
                "pro_cil": goal.get("cil", "") if matched else "",
                "cil_neuveden": bool(row["cile"]) and not code}
        seen[key] = item
        if code and row["cile"] and code not in row["cile"]:
            outside.append(item)
            continue
        if row["test_kod"]:
            protocol = Protocol.objects.filter(code=row["test_kod"]).order_by("-version").first()
            available = _availability(subject, protocol) if protocol else None
            if available is not None and not row["hodnoty"]:
                available = {**available, "values": []}
            item["k_dispozici"] = available
        out.append(item)
    return out, outside


class _Sources:
    """Zdroje karet v jednom číslovaném seznamu: stejná citace jednou, s geny, které ji používají."""

    def __init__(self):
        self.rows: list[dict] = []
        self._by_citation: dict[str, dict] = {}

    def add(self, card) -> dict[str, int]:
        """Přidá zdroje karty a vrátí, které číslo má její štítek („S3“ → 17)."""
        numbers = {}
        for src in card.sources.all():
            citation = src.citation.strip()
            row = self._by_citation.get(_norm(citation))
            if row is None:
                link = src.url if src.url and src.url not in citation else ""
                row = {"cislo": len(self.rows) + 1, "citace": citation, "odkaz": link,
                       "varianty": []}
                self._by_citation[_norm(citation)] = row
                self.rows.append(row)
            if card.variant.label not in row["varianty"]:
                row["varianty"].append(card.variant.label)
            if src.label:
                numbers[src.label] = row["cislo"]
        return numbers


def _evidence(card, numbers: dict) -> list[dict]:
    """Řádky důkazů pro lékaře: jen ověřené věty, zdroje čísly ze seznamu ve zprávě."""
    out = []
    for row in card.evidence.all():
        basis = wording.doctor(row.basis_text, numbers)
        if not basis:
            continue
        found = [str(numbers[label]) for label in wording.LABEL.findall(row.source_labels)
                 if label in numbers]
        out.append({"kod": row.code, "znak": row.trait, "podklad": basis,
                    "pouziti": wording.doctor(row.usage, numbers), "zdroje": ", ".join(found)})
    return out


def compose(sample, response=None, *, audience=Audience.ATHLETE, goal_code: str | None = None) -> dict:
    """
    Obsah zprávy – jediný zdroj pro náhled, PDF, snímek i fakta pro model. ``goal_code`` je
    cíl, který ještě není uložený (náhled ve třetím kroku); None = cíl zapsaný u klienta.
    """
    if not crypto.configured():
        raise GeneticsReportError(crypto.CHYBI)
    subject = sample.subject
    panel = sample.panel
    clinician = audience == Audience.CLINICIAN
    answers = response.answers_by_code() if response is not None else {}
    goal = _goal(answers, subject, goal_code)
    genotypes = {g.variant_id: g for g in sample.genotypes.all()}
    until = timezone.localdate()
    norms = NormIndex()
    cache: dict = {}
    latest = _latest_session(subject, until)
    measurement = None
    if latest is not None:
        measurement = {"context": engine.build_context(latest),
                       "datum": latest.date.strftime("%d.%m.%Y")}

    by_domain: dict = {}
    overview, not_interpreted, rec_rows, measure_rows, forbidden_hits = [], [], [], [], []
    sources = _Sources()
    versions: dict[str, int] = {}
    for item in panel.active_items():
        variant = item.variant
        genotype = genotypes.get(variant.pk)
        card = variant.current_card()
        value = genotype.value if genotype is not None else ""
        row = {"varianta": variant.label, "gen": variant.gene, "rsid": variant.rsid,
               "tema": variant.topic, "oblast": variant.domain.name, "genotyp": value,
               "genotyp_txt": variant.genotype_label(value) if value else "—",
               "kvalita": genotype.get_quality_display() if genotype else "výsledek chybí",
               "karta": f"v{card.version}" if card else "—"}
        overview.append(row)
        if genotype is None:
            not_interpreted.append({**row, "kod": WAITS, "duvod": "výsledek ještě není opsaný"})
            continue
        if genotype.quality != Genotype.Quality.OK or not value:
            not_interpreted.append({**row, "kod": NO_RESULT,
                                    "duvod": "výsledek chybí nebo není jednoznačný "
                                             f"({row['kvalita'].lower()})"})
            continue
        if notation.is_uncertain(item):
            not_interpreted.append({**row, "kod": WAITS, "duvod":
                                    "není potvrzené, podle kterého vlákna DNA laboratoř píše"})
            continue
        valid = gene_answers.valid(card)
        if gene_answers.MEANS not in valid:
            not_interpreted.append({**row, "kod": NO_TEXT,
                                    "duvod": "garant zatím nepotvrdil, co výsledek znamená"})
            continue
        text = card.text_for(value)
        if text is None or not wording.client(text.client_text):
            not_interpreted.append({**row, "kod": NO_TEXT, "duvod": f"karta nemá text pro genotyp "
                                                                    f"{row['genotyp_txt']}"})
            continue
        versions[variant.rsid] = card.version
        numbers = sources.add(card)

        def read(client_text, expert_text="", numbers=numbers) -> str:
            """Znění pro čtenáře: klientovi čisté, lékaři odborné (když je) s čísly zdrojů."""
            if not clinician:
                return wording.client(client_text)
            return wording.doctor(expert_text, numbers) or wording.doctor(client_text, numbers)

        shown = read(text.client_text, text.expert_text)
        does = card.biology_client if gene_answers.DOES in valid else ""
        for hit in genetics.forbidden_in(card, shown):
            forbidden_hits.append(f"{variant.label}: „{hit}“")
        recs = [(r, read(r.text)) for r in card.recommendations.select_related("protocol")
                if r.is_active and (not r.genotype or r.genotype == value)] \
            if gene_answers.ADVICE in valid else []
        rec_dicts = [_recommendation(r, variant, row["genotyp_txt"], rec_text)
                     for r, rec_text in recs if rec_text]
        entry = {
            **row, "text": shown, "biologie": read(does, card.biology_expert),
            "ucinek": wording.doctor(card.effect, numbers) if clinician else "",
            "omezeni": read(card.limitations) if gene_answers.LIMITS in valid else "",
            # populační frekvence jen odborníkovi a jen se zdrojem – klientovi nic neříká
            "frekvence": text.frequency if clinician and variant.frequency_source.strip() else "",
            "frekvence_zdroj": variant.frequency_source if clinician and text.frequency else "",
            "kontext": _context_for(card, value, answers,
                                    measurement if variant.domain.show_measurements else None),
            "doporuceni": [r for r in rec_dicts if r["duvod_kod"] != Recommendation.Basis.MEASUREMENT],
            "dukazy": _evidence(card, numbers) if clinician else [],
        }
        by_domain.setdefault(variant.domain, []).append(entry)
        for r in rec_dicts:
            (measure_rows if r["duvod_kod"] == Recommendation.Basis.MEASUREMENT
             else rec_rows).append(r)

    areas = []
    for domain, items in sorted(by_domain.items(), key=lambda d: (d[0].order, d[0].name)):
        values = domain.show_measurements
        answered = []
        for e in items:
            for k in e["kontext"]:
                pair = {"otazka": k["otazka"], "odpoved": k["odpoved"]}
                if k["zdroj"] == "z dotazníku" and pair not in answered:
                    answered.append(pair)
        areas.append({
            "kod": domain.code, "nazev": domain.name, "popis": domain.description,
            "polozky": items, "hodnoty_mereni": values,
            "nalez": [f"{e['gen']} {e['genotyp_txt']}" for e in items],
            "odpovedi": answered,
            "mereni": (_phenotype(subject, domain, until=until, norms=norms, cache=cache)
                       if values else []),
            "dostupna_mereni": [] if values else _available(subject, domain, until=until),
            "unava": _fatigue(subject, until) if domain.uses_fatigue and values else []})
    modes = {a["hodnoty_mereni"] for a in areas}
    mode = "smisene" if len(modes) > 1 else "hodnoty" if modes == {True} else "dostupnost"
    merged, conflicts = _merge(rec_rows)
    for number, rec in enumerate(merged, start=1):
        rec["cislo"] = number
    to_measure, outside_goal = _to_measure(measure_rows, subject, goal)
    for number, item in enumerate(to_measure, start=1):
        item["cislo"] = number
    for area in areas:
        labels = {e["varianta"] for e in area["polozky"]}
        area["dalsi_krok"] = {
            "doporuceni": [r["cislo"] for r in merged if labels & set(r["varianty"])],
            "k_posouzeni": sum(1 for c in conflicts if labels & set(c["varianty"])),
            "mereni": list(dict.fromkeys(m["test"] or f"návrh č. {m['cislo']}" for m in to_measure
                                         if labels & set(m["varianty"]))),
        }
    caffeine_domain = next((d for d in by_domain if d.code == "kofein"), None)
    caffeine = (_caffeine(subject, until)
                if caffeine_domain is None or caffeine_domain.show_measurements else [])
    limitations = list(LIMITATIONS) + sorted({
        e["omezeni"].strip() for items in by_domain.values() for e in items if e["omezeni"].strip()})
    versions_text = ", ".join(f"{rsid}@v{version}" for rsid, version in sorted(versions.items()))
    content = {
        "ctenar": audience,
        "panel": {"nazev": panel.name, "verze": panel.version, "laborator": sample.provider
                  or panel.provider},
        "vzorek": {"id": sample.pk, "odber": sample.sampled_on.isoformat() if sample.sampled_on else None,
                   "odber_txt": sample.sampled_on.strftime("%d.%m.%Y") if sample.sampled_on else "",
                   "vysledek": sample.reported_on.isoformat() if sample.reported_on else None,
                   "vysledek_txt": sample.reported_on.strftime("%d.%m.%Y") if sample.reported_on else "",
                   "reference": sample.external_reference,
                   "overil": sample.verified_by.get_username() if sample.verified_by_id else "",
                   "overeno": sample.verified_at.isoformat() if sample.verified_at else None},
        "cil": goal,
        "dotaznik": _questionnaire(response),
        "genotypy": overview,
        "oblasti": areas,
        "doporuceni": merged,
        "k_posouzeni": conflicts,
        "co_doplnit": to_measure,
        "mimo_cil": [{"text": m["text"], "test": m["test"], "varianty": m["varianty"]}
                     for m in outside_goal] if clinician else [],
        "kofein": caffeine,
        "mereni_poznamka": MEASUREMENT_NOTE,
        "mereni_rezim": mode,
        "mereni_rezim_text": MODE_NOTE[mode],
        "neinterpretovano": not_interpreted,
        "omezeni": limitations,
        "zdroje": sources.rows,
        "nepripustne_vyroky": forbidden_hits,
        "versions": {"karty": versions, "karty_text": versions_text,
                     "panel": f"{panel.code} v{panel.version}", "vzorek": sample.pk,
                     "dotaznik": response.pk if response is not None else None,
                     "dotaznik_otisk": (questionnaire_fingerprint(response.questionnaire)
                                        if response is not None else ""),
                     "sestaveno": timezone.now().isoformat()},
    }
    if not clinician:
        content["strucne"] = brief(content)
    return content


def brief(content: dict) -> dict:
    """
    Krátká zpráva pro klienta: gen po genu téma → výsledek → co znamená → co s tím. Doporučení,
    které mají stejné dva a víc genů, je jednou na konci; měření jen podle jeho cíle.
    """
    entries = {e["varianta"]: (area["kod"], e)
               for area in content["oblasti"] for e in area["polozky"]}
    trials = [{"test": k["test"], "davka": k["davka"], "radky": [
        f"{r['ukazatel']}: s kofeinem {r['s_kofeinem']}, bez kofeinu {r['bez']} "
        f"({r['posouzeni']})" for r in k["rozdily"]]} for k in content["kofein"]]
    genes = []
    for row in content["genotypy"]:
        if row["varianta"] not in entries:
            continue
        area, e = entries[row["varianta"]]
        genes.append({
            "tema": e["tema"], "gen": e["gen"], "vysledek": e["genotyp_txt"],
            "dela": e["biologie"], "znamena": e["text"], "mez": e["omezeni"],
            "zkusenost": [k["text"] for k in e["kontext"]],
            "pokus": trials if area == "kofein" else [],
            "doporuceni": [r["text"] for r in content["doporuceni"]
                           if r["varianty"] == [e["varianta"]]]})
        if area == "kofein":
            trials = []                       # pokus s kofeinem jen jednou

    def topics(code: str) -> list[str]:
        return [n["tema"] for n in content["neinterpretovano"] if n["kod"] == code]

    return {
        "geny": genes,
        "pro_kazdeho": [r["text"] for r in content["doporuceni"] if len(r["varianty"]) > 1],
        "cil": content["cil"].get("cil", ""),
        "k_cili": [{"text": m["text"], "vysledek_z": (m["k_dispozici"] or {}).get("date_txt", "")}
                   for m in content["co_doplnit"] if not m["cil_neuveden"]],
        "pokus": trials,                      # gen o kofeinu ve zprávě není, výsledek pokusu ano
        "bez_textu": topics(NO_TEXT), "chybi": topics(NO_RESULT), "ceka": topics(WAITS),
    }


# --- souhrn ---------------------------------------------------------------------------

def template_summary(content: dict) -> str:
    """Spojovací souhrn bez modelu: co zpráva obsahuje, oblast po oblasti."""
    areas = content["oblasti"]
    total = len(content["genotypy"])
    lines = [f"Zpráva shrnuje výsledek genetického vyšetření {total} "
             f"{_plural(total, 'varianty', 'variant', 'variant')} v panelu "
             f"„{content['panel']['nazev']}“. U každé varianty uvádí, co o jejím genotypu říká "
             "schválená genová karta, a doporučení s uvedeným důvodem. Genotyp je dílčí "
             "informace; měření a zkušenost klienta mají přednost."]
    for area in areas:
        parts = [f"{e['gen']} {e['genotyp_txt']}" for e in area["polozky"]]
        lines.append(f"• {area['nazev']}: {', '.join(parts)}.")
    if content["neinterpretovano"]:
        lines.append(f"• Bez interpretace: {len(content['neinterpretovano'])} "
                     f"{_plural(len(content['neinterpretovano']), 'varianta', 'varianty', 'variant')} "
                     "(důvod je uveden v části Omezení).")
    if content["co_doplnit"]:
        lines.append("• Zpráva navrhuje doplnit měření – viz část Co doplnit nebo změřit.")
    return "\n".join(lines)


def _plural(count: int, one: str, few: str, many: str) -> str:
    return one if count == 1 else few if 2 <= count <= 4 else many


def facts(content: dict) -> dict:
    """Co dostane model: jen schválené texty a sloučená doporučení, nic k výkladu."""
    return {
        "ctenar": Audience(content["ctenar"]).label.lower(),
        "cil_klienta": content["cil"],
        "oblasti": [{
            "oblast": area["nazev"],
            "mereni": [_measurement_line(r) for r in area.get("mereni", [])],
            "dostupna_mereni": [f"{r['test']} ({r['datum']})"
                                for r in area.get("dostupna_mereni", [])],
            "unava": [f"{r['datum']}: únava {r['unava'] or '—'}/10"
                      + (f", RPE {', '.join(r['rpe'])}" if r["rpe"] else "")
                      for r in area.get("unava", [])],
            "varianty": [{"varianta": e["varianta"], "genotyp": e["genotyp_txt"],
                          "text_karty": e["text"],
                          "kontext": [f"{c['zdroj']}: {c['text']}" for c in e["kontext"]],
                          "doporuceni": [r["text"] for r in e["doporuceni"]]}
                         for e in area["polozky"]],
        } for area in content["oblasti"]],
        "pokus_s_kofeinem": [
            f"{k['test']} ({k['davka']:g} mg/kg, {k['s_kofeinem']} vs. bez kofeinu {k['bez']}): "
            + "; ".join(f"{r['ukazatel']} {r['s_kofeinem']} vs. {r['bez']} – {r['posouzeni']}"
                        for r in k["rozdily"])
            for k in content.get("kofein", [])],
        "poznamka_k_mereni": MEASUREMENT_NOTE,
        "rezim_mereni": content.get("mereni_rezim_text", ""),
        "doporuceni_sloucena": [r["text"] for r in content["doporuceni"]],
        "k_odbornemu_posouzeni": [c["klic"] for c in content["k_posouzeni"]],
        "co_doplnit": [m["text"] for m in content["co_doplnit"]],
        "neinterpretovano": [f"{n['varianta']}: {n['duvod']}" for n in content["neinterpretovano"]],
        "omezeni": content["omezeni"],
    }


def _measurement_line(row: dict) -> str:
    text = row["ukazatel"] + (f" {row['upresneni']}" if row["upresneni"] else "")
    text += f": {row['hodnota']} ({row['datum']}"
    text += f", {row['test']})" if row.get("test") else ")"
    if row["norma"]:
        text += f", {row['norma']}"
    if row["zmena"]:
        text += f", {row['zmena']}"
    return text


FIXED_RULES = """Jsi odborný asistent laboratoře funkční diagnostiky na fakultě tělesné \
výchovy a sportu. Píšeš krátký spojovací souhrn zprávy z genetického vyšetření.

Dostaneš fakta ve formátu JSON. Všechny interpretace genotypů v nich jsou schválené texty \
genových karet. Tvým úkolem je napsat souvislý úvod ke zprávě – ne genotypy vykládat.

Pravidla, která nesmíš porušit:
1. Nepřidávej žádné tvrzení o genech, genotypech, výkonu, riziku, výživě nebo doplňcích, \
které není ve faktech. Nic neodvozuj z kombinace variant.
2. Nikdy nepiš, že měření, výsledek nebo odpověď genotyp „potvrzuje“ nebo „nepotvrzuje“, \
že klient „využívá“ nebo „nevyužívá“ genetický potenciál, že má určitý typ svalových vláken, \
že je „univerzální typ“, že má nebo nemá genetické riziko, ani nedoporučuj sport.
3. Používej jen čísla, která jsou ve faktech, přesně jak tam jsou; nic nepočítej.
4. Neuváděj zdroje ani studie.
5. Zprávu čte lékař nebo fyzioterapeut: o klientovi piš ve třetí osobě. Nepoužívej \
číslované seznamy; na výčet používej odrážky „•“.
6. Nepiš úvodní ani závěrečné fráze o sobě; nepiš doložku – tu zpráva obsahuje zvlášť.
7. Měření (pole mereni, unava, pokus_s_kofeinem) uváděj jen jako aktuální stav; nikdy ne \
jako potvrzení, vysvětlení nebo důsledek genotypu. Pole dostupna_mereni jen říká, které \
výsledky jsou k dispozici – nic z nich nevyvozuj.
Struktura: 2–3 věty, k čemu zpráva je a z čeho vychází (panel, dotazník, cíl klienta), pak \
odrážky po oblastech – u každé jen jedna věta, o čem oblast je, bez výkladu genotypu. \
Rozsah nejvýš 150 slov."""


def _allowed_numbers(content_facts: dict) -> set:
    from apps.reports.narrative import ALWAYS_ALLOWED, _numbers_in

    allowed: set = set(ALWAYS_ALLOWED)
    _numbers_in(content_facts, allowed)
    return allowed


def verify_summary(text: str, content: dict) -> list[str]:
    """Co v souhrnu nesmí být: nepřípustné výroky a čísla bez opory ve faktech."""
    from apps.reports.narrative import NUMBER

    problems = []
    haystack = _norm(text)
    statements = ForbiddenStatement.objects.filter(card__isnull=True) | ForbiddenStatement.objects.filter(
        card__status="approved")
    for statement in statements:
        if _norm(statement.text) and _norm(statement.text) in haystack:
            problems.append(f"nepřípustný výrok „{statement.text}“")
    allowed = _allowed_numbers(facts(content))
    for raw in NUMBER.findall(text):
        number = round(abs(float(raw.replace("−", "-").replace(",", "."))), 4)
        if number not in allowed:
            problems.append(f"číslo {raw}")
    return problems


def compose_summary(report, *, model=None):
    """Souhrn zprávy: modelem, když je zapnutý a text projde kontrolou; jinak šablonou."""
    from apps.reports import llm
    from apps.reports.narrative import Composition

    content = _content(report)
    fallback = template_summary(content)
    data = facts(content)
    if not llm.is_enabled():
        return Composition(text=fallback, source="šablona", facts=data)
    messages = [{"role": "system", "content": FIXED_RULES},
                {"role": "user", "content": "Fakta ze zprávy:\n\n"
                                            + json.dumps(data, ensure_ascii=False, indent=2)}]
    try:
        reply = llm.chat(messages, model=model)
        problems = verify_summary(reply.text, content)
        if problems:
            messages += [{"role": "assistant", "content": reply.text},
                         {"role": "user", "content": "Text porušuje pravidla: "
                                                     + "; ".join(problems)
                                                     + ". Napiš ho znovu bez těchto míst."}]
            reply = llm.chat(messages, model=model)
            problems = verify_summary(reply.text, content)
    except llm.LLMError as exc:
        logger.warning("Model se pro genetickou zprávu %s nepoužil: %s", report.pk, exc)
        return Composition(text=fallback, source="šablona", facts=data,
                           note=f"Jazykový model se nepoužil: {exc}")
    if problems:
        return Composition(text=fallback, source="šablona", facts=data,
                           note=f"Text od modelu {reply.model} byl odmítnut: "
                                f"{'; '.join(problems[:4])}. Použil se text sestavený aplikací.")
    words = len(reply.text.split())
    note = f"Souhrn napsal model {reply.model} za {reply.seconds:.0f} s."
    if words > MAX_WORDS:
        note += f" Je delší, než má být ({words} slov) – zkraťte ho."
    return Composition(text=reply.text.strip(), source=reply.model, facts=data, note=note)


# --- zpráva ---------------------------------------------------------------------------

def _content(report) -> dict:
    if report.snapshot and "genetika" in report.snapshot:
        return report.snapshot["genetika"]
    if report.genetic_sample is None:
        raise GeneticsReportError("Zpráva nemá genetický vzorek.")
    return compose(report.genetic_sample, report.questionnaire_response, audience=report.audience)


def is_brief(report) -> bool:
    """Krátká podoba pro klienta? (Zpráva vydaná před ní má ve snímku jen starší obsah.)"""
    if report.audience != Audience.ATHLETE:
        return False
    return not report.snapshot or "strucne" in report.snapshot.get("genetika", {})


def context(report) -> dict:
    """Podklad pro náhled, PDF i stránku zprávy; vydaná zpráva jde ze snímku."""
    from apps.reports.services import subject_name

    return {
        "report": report, "session": None, "subject": report.subject,
        "display_name": subject_name(report), "age": report.subject.age,
        "content": _content(report), "generated_at": timezone.now(),
        "findings": [], "suppressed": [], "recommendations": [], "citations": [],
        "population_warnings": [], "results": [], "trends": [], "asymmetries": [],
        "asymmetry_threshold": 0,
    }


def forbidden_hits(*texts) -> list[str]:
    """
    Nepřípustné výroky (globální a ze schválených karet) v textech. Stejná kontrola
    platí pro zprávu z testování se souvislostí s genetikou (apps.reports.souvislosti).
    """
    haystacks = [h for h in (_norm(text) for text in texts) if h]
    if not haystacks:
        return []
    statements = (ForbiddenStatement.objects.filter(card__isnull=True)
                  | ForbiddenStatement.objects.filter(card__status="approved"))
    problems = set()
    for statement in statements:
        needle = _norm(statement.text)
        if needle and any(needle in haystack for haystack in haystacks):
            problems.add(statement.text)
    return sorted(problems)


def text_problems(report) -> list[str]:
    """Nepřípustné výroky v textu, který napsal nebo upravil člověk."""
    return forbidden_hits(report.summary, report.custom_note)


def check_release(report) -> None:
    """Co musí platit, aby šla genetická zpráva vydat."""
    from apps.reports.services import ReportError

    sample = report.genetic_sample
    if sample is None or not sample.is_usable:
        raise ReportError("Genetickou zprávu lze vydat jen z ověřeného vzorku.")
    if not genetics.consent_state(report.subject).valid:
        raise ReportError("Klient nemá platný souhlas s genetickými daty – zpráva se nevydá.")
    if problems := text_problems(report):
        raise ReportError("Text zprávy obsahuje nepřípustný výrok: „"
                          + "“, „".join(problems) + "“. Upravte souhrn nebo komentář.")
    content = _content(report)
    if content["nepripustne_vyroky"]:
        raise ReportError("Schválená karta obsahuje nepřípustný výrok: "
                          + "; ".join(content["nepripustne_vyroky"]))
    if not content["oblasti"]:
        raise ReportError(EMPTY)


@transaction.atomic
def build_draft(sample, *, user, audience, supersedes=None, model=None) -> Report:
    """Koncept genetické zprávy z ověřeného vzorku a nejnovějšího dotazníku."""
    from django.conf import settings

    from apps.reports import llm
    from apps.reports import services as report_services

    if audience not in AUDIENCES:
        raise GeneticsReportError("Genetická zpráva je jen pro klienta nebo pro lékaře; "
                                  "trenér genetiku nedostává.")
    if not sample.is_usable:
        raise GeneticsReportError("Zprávu lze sestavit jen z ověřeného vzorku (ověřte "
                                  "příslušnost výsledku).")
    state = genetics.consent_state(sample.subject)
    if not state.valid:
        raise GeneticsReportError("Klient nemá platný souhlas s genetickými daty.")
    if state.blocked_reason:
        raise GeneticsReportError(state.blocked_reason)
    organization = sample.subject.organization
    type(organization).objects.select_for_update().get(pk=organization.pk)
    response = questionnaires.latest(sample.subject, QUESTIONNAIRE_CODE)
    content = compose(sample, response, audience=audience)
    if content["nepripustne_vyroky"]:
        raise GeneticsReportError("Schválená karta obsahuje nepřípustný výrok: "
                                  + "; ".join(content["nepripustne_vyroky"]))
    report = Report(
        organization=organization, subject=sample.subject, session=None,
        kind=Report.Kind.GENETICS, genetic_sample=sample, questionnaire_response=response,
        report_number=report_services.next_report_number(organization, SERIES),
        version=(supersedes.version + 1) if supersedes else 1, supersedes=supersedes,
        audience=audience, show_name=supersedes.show_name if supersedes else False,
        title=TITLE, disclaimer=DISCLAIMER, rules_version=content["versions"]["karty_text"],
        literature=[],
    )
    report.input_fingerprint = report.compute_fingerprint({
        "vzorek": sample.pk, "dotaznik": response.pk if response else None,
        "karty": content["versions"]["karty"], "ctenar": audience, "cil": content["cil"].get("kod"),
        "genotypy": [(g["rsid"], g["genotyp"]) for g in content["genotypy"]],
    })
    if audience == Audience.ATHLETE:
        report.save()        # krátká zpráva pro klienta souhrn nepotřebuje – nic se nepíše
        return report
    background = llm.is_enabled() and settings.LLM_BACKGROUND
    if background:
        text = template_summary(content)
        report.summary = report.summary_generated = text
        report.llm_model = "šablona"
        report_services._mark_writing(report, model)
        report.save()
        report_services._start_writing(report, model, rewrite=False)
        return report
    report.save()
    composition = compose_summary(report, model=model)
    report.summary = report.summary_generated = composition.text
    report.llm_model = composition.source
    report.generation_note = composition.note
    report.save(update_fields=["summary", "summary_generated", "llm_model", "generation_note"])
    return report


def released_for(subject, audience):
    """
    Vydaná genetická zpráva, na kterou smí zpráva z měření pro tohoto čtenáře navázat:
    jen pro klienta nebo lékaře (trenér genetiku nedostává), jen s platným souhlasem
    a jen zpráva pro téhož čtenáře (stejné karty, vzorek, dohledatelnost). Jinak None.
    """
    if audience not in AUDIENCES or not genetics.consent_state(subject).valid:
        return None
    genetic = (Report.objects.filter(subject=subject, kind=Report.Kind.GENETICS,
                                     status=Report.Status.RELEASED, audience=audience)
               .order_by("-released_at").first())
    return genetic if genetic is not None and genetic.snapshot else None


def context_for_testing(report) -> dict | None:
    """
    Souvislost s genetickým vyšetřením pro zprávu z měření: jen pro klienta
    nebo lékaře, jen s platným souhlasem a jen z vydané genetické zprávy pro
    téhož čtenáře (stejné karty, stejný vzorek, stejná dohledatelnost).
    """
    genetic = released_for(report.subject, report.audience)
    if genetic is None:
        return None
    content = genetic.snapshot.get("genetika", {})
    return {
        "cislo": genetic.report_number,
        "vydano": genetic.released_at.strftime("%d.%m.%Y") if genetic.released_at else "",
        "genotypy": _interpreted(content),
        "oblasti": [a["nazev"] for a in content.get("oblasti", [])],
        "veta": MEASUREMENT_NOTE,
    }


def _interpreted(content: dict) -> list[dict]:
    """Genotypy, ke kterým zpráva něco řekla (ostatní nemá smysl připomínat)."""
    silent = {n["varianta"] for n in content.get("neinterpretovano", [])}
    return [g for g in content.get("genotypy", []) if g.get("karta") not in ("—", None, "")
            and g.get("varianta") not in silent]


def machine_readable(report, context: dict) -> dict:
    content = context["content"]
    return {
        "cislo_zpravy": report.report_number,
        "verze": report.version,
        "druh": "geneticke_vysetreni",
        "vydano": report.released_at.isoformat() if report.released_at else None,
        "sportovec": {"kod": report.subject.code, "sport": str(report.subject.sport or "")},
        "panel": content["panel"],
        "genotypy": [{"gen": g["gen"], "rsid": g["rsid"], "genotyp": g["genotyp"],
                      "kvalita": g["kvalita"], "karta": g["karta"]} for g in content["genotypy"]],
        "oblasti": [{"oblast": a["nazev"],
                     "varianty": [{"varianta": e["varianta"], "genotyp": e["genotyp_txt"],
                                   "text": e["text"], "kontext": e["kontext"],
                                   "doporuceni": e["doporuceni"]} for e in a["polozky"]]}
                    for a in content["oblasti"]],
        "doporuceni": content["doporuceni"],
        "k_odbornemu_posouzeni": content["k_posouzeni"],
        "co_doplnit": content["co_doplnit"],
        "mereni": [{"oblast": a["nazev"], "ukazatele": a.get("mereni", []), "unava": a.get("unava", []),
                    "dostupna": a.get("dostupna_mereni", [])}
                   for a in content["oblasti"]],
        "rezim_mereni": content.get("mereni_rezim", ""),
        "pokus_s_kofeinem": content.get("kofein", []),
        "neinterpretovano": content["neinterpretovano"],
        "omezeni": content["omezeni"],
        "zdroje": content["zdroje"],
        "verze_karet": content["versions"]["karty"],
        "verze_dotazniku": content["versions"].get("dotaznik_otisk", ""),
        "dolozka": report.disclaimer,
    }
