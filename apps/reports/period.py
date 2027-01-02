"""
Souhrnná zpráva za období.

Jeden druh zprávy přes víc testovacích dnů klienta: klíčové ukazatele
od prvního k poslednímu měření v období (posouzení proti MDC jako jinde),
nejlepší hodnota v období, hodnoty po měřeních, grafy vývoje, cíle
a doporučení z vydaných zpráv v období i s tím, jak se plnila. Pravidla se
tu znovu nevyhodnocují – nálezy patří ke dnům; souhrn říká, kam se to
za období posunulo.
"""

import logging

from django.db import transaction
from django.utils import timezone

from apps.analytics import compare
from apps.analytics.charts import cz, qualifier_label
from apps.analytics.queries import primary_metric_series
from apps.catalog.models import Direction
from apps.catalog.thresholds import UNSET
from apps.measurements.models import TestSession

from . import blocks, followup, narrative, svg
from .models import Audience, RecommendationReview, Report
from .results import change_verdict, signed

logger = logging.getLogger(__name__)

MAX_SERIES = 12

TITLES = {
    Audience.ATHLETE: "Souhrnná zpráva z funkčního testování za období",
    Audience.COACH: "Souhrnná zpráva za období pro trenéra",
    Audience.CLINICIAN: "Souhrnná zpráva za období pro lékaře / fyzioterapeuta",
}


def sessions_in(subject, date_from, date_to) -> list:
    """Testovací dny v období, které mají hodnoty, od nejstaršího."""
    return list(TestSession.objects.filter(subject=subject, date__gte=date_from, date__lte=date_to,
                                           protocol_runs__trials__measurements__isnull=False)
                .distinct().order_by("date").prefetch_related("protocol_runs__protocol"))


def series_in(subject, date_from, date_to) -> list[dict]:
    """Řady klíčových ukazatelů s body jen z období; na ukazatel jedna (přednostně celek)."""
    chosen = {}
    for s in primary_metric_series(subject, limit_metrics=60, until=date_to):
        points = [(d, v) for d, v in s["points"] if date_from <= d <= date_to]
        if not points:
            continue
        code, side = s["metric"].code, s["qualifiers"]["side"]
        if code not in chosen or (side in ("B", "")
                                  and chosen[code]["qualifiers"]["side"] not in ("B", "")):
            chosen[code] = {**s, "points": points}
    return list(chosen.values())[:MAX_SERIES]


def overview(subject, date_from, date_to, *, goals=None) -> list[dict]:
    """Klíčové ukazatele za období: první a poslední hodnota, změna, nejlepší, cíl."""
    from apps.subjects import goals as goals_module

    if goals is None:
        goals = goals_module.by_metric(goals_module.goals_for(subject, until=date_to, today=date_to))
    rows = []
    for s in series_in(subject, date_from, date_to):
        metric, points = s["metric"], s["points"]
        d = metric.decimals
        (first_day, first), (last_day, last) = points[0], points[-1]
        row = {
            "metric": metric, "label": qualifier_label(s["qualifiers"]), "qualifiers": s["qualifiers"],
            "unit": "" if metric.unit in ("", "-") else metric.unit, "norm": s["norm"],
            "first": first, "first_day": first_day, "first_txt": cz(first, d),
            "last": last, "last_day": last_day, "last_txt": cz(last, d),
            "count": len(points), "points": points, "delta": None, "delta_txt": "",
            "verdict": "", "kind": "", "best": None, "best_txt": "", "best_day": None,
            "goal": goals.get(metric.pk), "mdc": s.get("mdc"), "swc": s.get("swc"),
        }
        if len(points) >= 2:
            row["delta"] = last - first
            row["delta_txt"] = signed(round(last, d) - round(first, d), d)
            row["verdict"], row["kind"] = change_verdict(metric, last - first,
                                                         s.get("mdc", UNSET), s.get("swc"))
        if metric.direction in (Direction.HIGHER, Direction.LOWER):
            pick = max if metric.direction == Direction.HIGHER else min
            best = pick(v for _, v in points)
            row["best"], row["best_txt"] = best, cz(best, d)
            row["best_day"] = max(day for day, v in points if v == best)
        rows.append(row)
    return rows


def matrix(rows, sessions) -> dict:
    """Hodnoty po měřeních: ukazatel × den."""
    dates = [s.date for s in sessions]
    out = []
    for row in rows:
        by_day = dict(row["points"])
        out.append({"metric": row["metric"], "label": row["label"], "unit": row["unit"],
                    "cells": [cz(by_day[day], row["metric"].decimals) if day in by_day else ""
                              for day in dates]})
    return {"dates": dates, "rows": out}


def recommendations_in(subject, date_from, date_to, *, audience=None) -> list[dict]:
    """Vydané zprávy z měření v období, jejich doporučení a poslední posouzení plnění."""
    reports = (Report.objects.filter(subject=subject, kind=Report.Kind.TESTING,
                                     status=Report.Status.RELEASED, session__date__gte=date_from,
                                     session__date__lte=date_to)
               .select_related("session").order_by("session__date", "audience"))
    by_session = {}
    for report in reports:      # jedna zpráva na den; přednost má zpráva pro téhož čtenáře
        current = by_session.get(report.session_id)
        if current is None or (audience and report.audience == audience
                               and current.audience != audience):
            by_session[report.session_id] = report
    out = []
    for report in by_session.values():
        items = followup.items(report)
        if not items:
            continue
        reviews = {}
        for review in (RecommendationReview.objects.filter(report=report)
                       .select_related("session").order_by("session__date")):
            reviews[review.index] = review
        rows = []
        for item in items:
            review = reviews.get(item["index"])
            rows.append({"text": item["text"], "status": review.status if review else "",
                         "label": review.get_status_display() if review else "",
                         "note": review.note if review else "",
                         "reviewed_on": review.session.date if review else None})
        out.append({"report": report, "date": report.session.date, "rows": rows})
    return out


# ---------------------------------------------------------------------------
# Fakta a text
# ---------------------------------------------------------------------------

def facts(report, *, all_blocks: bool = False) -> dict:
    """
    Fakta pro model a pro kontrolu čísel – vše zaokrouhlené tak, jak se smí objevit v textu.
    Jen z bloků, které v souhrnu jsou; ``all_blocks`` = všechna (návrh skladby modelem).
    """
    from . import adjust
    from . import facts as facts_module

    subject = report.subject
    date_from, date_to = report.period_from, report.period_to
    sessions = sessions_in(subject, date_from, date_to)
    hidden = adjust.hidden_metrics(report.edits)     # vyřazené z téhle zprávy
    metrics, removed = [], []
    for row in overview(subject, date_from, date_to):
        metric, d = row["metric"], row["metric"].decimals
        item = {"metrika": metric.name, "upresneni": facts_module._qualifiers(row["qualifiers"]),
                "jednotka": metric.unit,
                "prvni": {"datum": row["first_day"].strftime("%d. %m. %Y"),
                          "hodnota": round(row["first"], d)},
                "posledni": {"datum": row["last_day"].strftime("%d. %m. %Y"),
                             "hodnota": round(row["last"], d)},
                "pocet_mereni": row["count"]}
        if row["delta"] is not None:
            item["zmena"] = round(round(row["last"], d) - round(row["first"], d), d)
            item["posouzeni"] = facts_module._assessment(metric, row["delta"])
        if row["best"] is not None:
            item["nejlepsi"] = {"hodnota": round(row["best"], d),
                                "datum": row["best_day"].strftime("%d. %m. %Y")}
        (removed if row["metric"].code in hidden else metrics).append(item)
    goals = []
    from apps.subjects import goals as goals_module

    for p in goals_module.goals_for(subject, until=date_to, today=date_to):
        if p.current is None or p.metric.code in hidden:
            continue
        d = p.metric.decimals
        item = {"metrika": p.metric.name, "jednotka": p.metric.unit, "cil": round(p.target, d),
                "aktualni": round(p.current, d), "zbyva": p.remaining_shown,
                "posouzeni": p.verdict()}
        if p.goal.due_date:
            item["do"] = p.goal.due_date.strftime("%d. %m. %Y")
        if p.reached_on:
            item["splneno"] = p.reached_on.strftime("%d. %m. %Y")
        goals.append(item)
    recommendations = []
    for block in recommendations_in(subject, date_from, date_to, audience=report.audience):
        for row in block["rows"]:
            recommendations.append({"zprava": block["report"].report_number,
                                    "datum": block["date"].strftime("%d. %m. %Y"),
                                    "text": row["text"],
                                    "plneni": row["label"] if row["status"] else "neposouzeno"})
    data = {
        "ctenar": facts_module.READERS,
        "druh": "souhrn za období",
        "klient": {"kod": subject.code,
                   "sport": str(subject.sport) if subject.sport_id else "neuvedeno",
                   "pohlavi": subject.get_sex_display().lower(), "vek": subject.age_on(date_to),
                   "uroven": subject.get_level_display().lower()},
        "obdobi": {"od": date_from.strftime("%d. %m. %Y"), "do": date_to.strftime("%d. %m. %Y"),
                   "pocet_mereni": len(sessions),
                   "dny_mereni": [s.date.strftime("%d. %m. %Y") for s in sessions],
                   "testy": sorted({run.protocol.name for s in sessions
                                    for run in s.protocol_runs.all()})},
        "klicove_ukazatele": metrics,
        "cile": goals,
        "doporuceni_v_obdobi": recommendations,
    }
    if not narrative.holds_for_all(metrics, removed, "posouzeni"):
        data[narrative.NAMES_ONLY] = narrative.NAMES_ONLY_TEXT
    # model (a kontrola čísel) jen z bloků, které v souhrnu jsou
    if all_blocks:
        return data
    return blocks.filter_facts(data, report.composition, kind=blocks.PERIOD)


def compose(data: dict) -> str:
    """
    To hlavní za období ze šablony – bez jazykového modelu, jen z faktů podle skladby;
    řádek = věta, stejně neutrálně jako u zprávy z měření (narrative.compose).
    """
    period = data["obdobi"]
    n = period["pocet_mereni"]
    lines = [f"Za období od {period['od']} do {period['do']}: {n} "
             f"{narrative.plural(n, 'měření', 'měření', 'měření')}."]
    metrics = [{**m, "zmena_posouzeni": m.get("posouzeni")}
               for m in data.get("klicove_ukazatele") or [] if "zmena" in m]
    lines += narrative.changes(metrics, since="od prvního k poslednímu měření",
                               level="na úrovni prvního měření",
                               names_only=narrative.NAMES_ONLY in data)
    lines += [narrative.goal_sentence(c) for c in (data.get("cile") or [])[:2]]
    return "\n".join(lines[:narrative.MAX_LINES])


def compose_report(report, *, model=None) -> narrative.Composition:
    """Text souhrnu: model, když je zapnutý a nenapíše číslo bez opory; jinak šablona."""
    from . import llm, prompts

    data = facts(report)
    fallback = compose(data)
    if not llm.is_enabled():
        return narrative.Composition(text=fallback, source="šablona", facts=data)
    try:
        draft = narrative.generate(
            None, [], data, model=model,
            system=prompts.period_system_prompt(report.organization))
    except llm.LLMError as exc:
        logger.warning("Model se pro souhrn %s nepoužil: %s", report.subject.code, exc)
        return narrative.Composition(text=fallback, source="šablona", facts=data,
                                     note=f"Jazykový model se nepoužil: {exc}")
    if not draft.problems:
        return narrative.Composition(
            text=draft.text, source=draft.model, facts=data,
            note=(f"Text sestavil model {draft.model} za {draft.seconds:.0f} s"
                  + (" (na druhý pokus)." if draft.attempts == 2 else ".")))
    reason = f"obsahoval čísla, která v datech nejsou ({', '.join(draft.problems[:5])})"
    return narrative.Composition(
        text=fallback, source="šablona", facts=data,
        note=f"Text od modelu {draft.model} byl odmítnut: {reason}. Použil se text z výsledků.")


# ---------------------------------------------------------------------------
# Koncept a podklad pro zobrazení
# ---------------------------------------------------------------------------

@transaction.atomic
def build_draft(subject, *, date_from, date_to, user, audience=None, model=None,
                supersedes=None) -> Report:
    """Koncept souhrnu za období; potřebuje aspoň dvě měření s hodnotami."""
    from django.conf import settings

    from . import adjust, llm, services

    if audience not in Audience.values:
        audience = supersedes.audience if supersedes else Audience.ATHLETE
    if date_from > date_to:
        raise services.ReportError("Období: datum „od“ musí být před datem „do“.")
    sessions = sessions_in(subject, date_from, date_to)
    if len(sessions) < 2:
        raise services.ReportError(
            f"V období {date_from:%d.%m.%Y} – {date_to:%d.%m.%Y} má klient "
            f"{len(sessions)} měření s hodnotami; souhrn za období potřebuje aspoň dvě.")
    type(subject.organization).objects.select_for_update().get(pk=subject.organization_id)

    report = Report(
        organization=subject.organization, subject=subject, kind=Report.Kind.PERIOD,
        period_from=date_from, period_to=date_to,
        report_number=services.next_report_number(subject.organization),
        version=(supersedes.version + 1) if supersedes else 1, supersedes=supersedes,
        audience=audience, show_name=supersedes.show_name if supersedes else False,
        title=TITLES[audience], literature=[],
    )
    # skladba dřív než text: model dostane fakta jen z bloků, které v souhrnu budou
    if supersedes is not None and supersedes.composition:
        report.composition = blocks.normalize(supersedes.composition, blocks.PERIOD)
        report.composition_source = supersedes.composition_source
    else:
        report.composition, report.composition_source = blocks.composition_for(
            subject.organization, blocks.PERIOD, audience, subject.sport)
    report.summary_skladba = blocks.facts_signature(report.composition, blocks.PERIOD)
    # nová verze převezme úpravy opravované zprávy (skryté ukazatele, vlastní popisy)
    report.adjustments = adjust.carry_over(supersedes)
    background = llm.is_enabled() and settings.LLM_BACKGROUND
    if background:
        data = facts(report)
        composition = narrative.Composition(text=compose(data), source="šablona", facts=data)
    else:
        composition = compose_report(report, model=model)
    if problems := narrative.verify_numbers(composition.text, [], composition.facts):
        raise services.ReportError(
            f"Text souhrnu obsahuje čísla bez opory ve výsledcích: {', '.join(problems)}.")
    report.summary = report.summary_generated = composition.text
    report.summary_facts = adjust.facts_fingerprint(composition.facts)
    report.llm_model, report.generation_note = composition.source, composition.note
    report.input_fingerprint = report.compute_fingerprint({
        "subject": subject.code, "od": date_from.isoformat(), "do": date_to.isoformat(),
        "sessions": [s.pk for s in sessions]})
    own_text = services.carry_texts(report, supersedes)
    if background and not own_text:
        services._mark_writing(report, model)
    report.save()
    if background and not own_text:
        services._start_writing(report, model, rewrite=False)
    return report


def context(report) -> dict:
    """Podklad pro náhled, PDF i stránku zprávy (stejné klíče jako zpráva z měření)."""
    from apps.subjects import goals as goals_module

    from . import adjust, services

    subject = report.subject
    date_from, date_to = report.period_from, report.period_to
    sessions = sessions_in(subject, date_from, date_to)
    # ukazatele vyřazené z téhle zprávy (úpravy) – ani v přehledu, grafech, matici, cílech
    hidden = adjust.hidden_metrics(report.edits)
    all_goals = goals_module.goals_for(subject, until=date_to, today=date_to)
    progress = [p for p in all_goals if p.metric.code not in hidden]
    all_rows = overview(subject, date_from, date_to, goals=goals_module.by_metric(progress))
    charts = 0
    for place, row in enumerate(all_rows):     # místa i s vyřazenými: jiný místo nich nepřibude
        row["place"], row["chart_place"] = place, charts
        charts += len(row["points"]) >= 2
    rows = [r for r in all_rows if r["metric"].code not in hidden]
    season_from = compare.season_line(date_to, subject.sport)
    trends = [{
        "title": r["metric"].name, "label": r["label"], "unit": r["metric"].unit,
        "svg": svg.trend_svg(r["metric"], r["points"], norm=r["norm"],
                             goal=r["goal"].target if r["goal"] else None, season_from=season_from,
                             mdc=r.get("mdc")),
        "caption": svg.trend_caption(r["metric"], r["points"], r["mdc"]), "norm": r["norm"],
        "metric": r["metric"], "klic": f"{r['metric'].code}|{r['label']}",
        "place": r["chart_place"],
    } for r in rows if len(r["points"]) >= 2]
    from .results import norm_sources

    sources = norm_sources(trends=trends)
    texts = adjust.metric_texts([r["metric"] for r in rows], report.audience, report.edits)
    context = {
        "report": report, "session": None, "subject": subject,
        "display_name": services.subject_name(report), "age": subject.age_on(date_to),
        "genetic_context": None, "findings": [], "suppressed": [],
        "recommendations": list((report.snapshot or {}).get("recommendations") or []),
        "recommendation_items": [], "advice_rules": [],
        "short": blocks.is_short(blocks.composition_of(report)),
        "citations": [], "population_warnings": [], "generated_at": timezone.now(),
        "results": [], "trends": trends, "asymmetries": [], "asymmetry_threshold": 0,
        "period": {"from": date_from, "to": date_to, "sessions": sessions,
                   "protocols": sorted({run.protocol.name for s in sessions
                                        for run in s.protocol_runs.all()})},
        "overview": rows, "matrix": matrix(rows, sessions),
        "goals": [p for p in progress if p.current is not None],
        "period_recommendations": recommendations_in(subject, date_from, date_to,
                                                     audience=report.audience),
        "season_phrase": compare.season_phrase(subject.sport), "metric_texts": texts,
        "season_shown": compare.has_season(subject.sport), "norm_sources": sources,
        "hidden_metrics": hidden, "adjusted": bool(adjust.by_hand(report)),
        # i s vyřazenými: obecnou větu zpráva napíše, jen když platí i s nimi
        "everything": {"overview": all_rows, "trends": [r for r in all_rows
                                                        if len(r["points"]) >= 2],
                       "goals": [p for p in all_goals if p.current is not None]},
    }
    context["hidden_parts"] = blocks.hidden_with_reason(report)
    services.add_advice(report, context)
    context["blocks"] = blocks.instances(report, context)
    return context
