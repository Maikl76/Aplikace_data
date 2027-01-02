"""
Generování a vydávání zprávy.

Zpráva vzniká ve třech krocích a jen ten poslední je nevratný:

1. **koncept** – vyhodnotí se pravidla, připojí evidence, složí text
2. **vydání** – vědomý krok s potvrzením; od té chvíle se zpráva needituje
3. **předání** – záznam o tom, co komu kdy odešlo

Vydanou zprávu nelze změnit ani smazat: jakmile ji převezme poskytovatel
zdravotních služeb, stává se součástí jeho dokumentace. Oprava se proto
řeší vydáním nové verze, která tu starou nahrazuje.

Smazat jde jen koncept (``delete_draft``). Zprávu vydanou omylem lze
stáhnout z oběhu (``withdraw``): zmizí z portálu, v archivu laboratoře
zůstane s důvodem. Z dokumentace příjemce ji to neodstraní.
"""

import json
import logging

from django.core.files.base import ContentFile
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from apps.analytics.services import NormIndex
from apps.rules import engine, evidence
from apps.subjects.models import Consent

from . import adjust, blocks, narrative, prompts, results, souvislosti, svg
from .models import Audience, ModelTrial, Report, ReportDelivery, ReportSeries

logger = logging.getLogger(__name__)


class ReportError(Exception):
    """Zprávu nelze vydat nebo předat – uživatel se musí dozvědět proč."""


def next_report_number(organization, series: str = "FT") -> str:
    year = timezone.localdate().year
    prefix = f"{series}-{year}-"
    last = (Report.objects.filter(organization=organization,
                                  report_number__startswith=prefix)
            .order_by("-report_number").values_list("report_number", flat=True).first())
    counter = int(last.rsplit("-", 1)[1]) if last else 0
    # Číslo smazaného konceptu se už nepřidělí (burn_number): jedno číslo
    # nesmí nikdy označovat dva různé dokumenty.
    used = (ReportSeries.objects.filter(organization=organization, prefix=prefix)
            .values_list("last", flat=True).first()) or 0
    return f"{prefix}{max(counter, used) + 1:04d}"


def burn_number(organization_id, report_number: str) -> None:
    """Číslo smazané zprávy se už nepoužije – zapíše se jako použité v řadě."""
    prefix, _, tail = (report_number or "").rpartition("-")
    if not prefix or not tail.isdigit() or organization_id is None:
        return
    series, _ = ReportSeries.objects.get_or_create(organization_id=organization_id,
                                                   prefix=f"{prefix}-")
    if int(tail) > series.last:
        series.last = int(tail)
        series.save(update_fields=["last"])


@transaction.atomic
def build_draft(session, *, user, supersedes: Report | None = None,
                audience: str | None = None, model: str | None = None) -> Report:
    """
    Vyhodnotí pravidla a složí koncept zprávy.

    Koncept je jeden pro všechny čtenáře (apps.reports.readers); ``audience`` je jeho hlavní
    čtenář, bez zadání klient. Nová verze vydané zprávy převezme, co k ní napsal člověk:
    vlastní znění textu, doporučení, komentář, úpravy i komu šla.

    Je-li zapnutý model a psaní na pozadí, zpráva vznikne hned s textem ze šablony a model ho
    přepíše, až dopíše (stránka na něj nečeká).
    """
    from django.conf import settings

    from . import llm

    if audience not in Audience.values:
        audience = supersedes.audience if supersedes else Audience.ATHLETE
    # Číslo zprávy se bere z posledního vydaného; dva koncepty naráz by si
    # ho mohly vzít stejné. Řádek organizace se proto na dobu transakce zamkne
    # (PostgreSQL; SQLite zapisuje vždy jen jeden).
    type(session.organization).objects.select_for_update().get(pk=session.organization_id)
    findings = engine.evaluate_session(session)
    # nová verze převezme úpravy opravované zprávy; text čtou všichni, vychází tedy jen z těch
    # společných
    carried = adjust.carry_over(supersedes)
    adjustments = adjust.for_reader(carried)
    # souvislost s genetikou jen čtenáři, který smí genetiku (klient, lékař)
    shown = adjust.apply_findings(souvislosti.visible(findings, session.subject, audience),
                                  adjustments)
    citations = evidence.report_citations(session, shown)
    # text čtou všichni čtenáři, i trenér: souvislost s genetikou do něj nesmí
    told = [f for f in shown if not souvislosti.is_genetic(f)]
    # skladba dřív než text: model dostane fakta jen z bloků, které ve zprávě budou
    if supersedes is not None and supersedes.composition:
        skladba = blocks.normalize(supersedes.composition)
        skladba_podle = supersedes.composition_source
    else:
        from apps.measurements import selection

        skladba, skladba_podle = blocks.composition_for(
            session.organization, blocks.TESTING, audience, session.subject.sport,
            products=selection.session_products(session))
    background = llm.is_enabled() and settings.LLM_BACKGROUND
    if background:
        from . import facts as facts_module

        facts = facts_module.build(session, told, citations, composition=skladba,
                                   adjustments=adjustments)
        composition = narrative.Composition(
            text=narrative.compose(session, told, citations, facts), source="šablona",
            facts=facts)
    else:
        composition = narrative.compose_report(session, told, citations, model=model,
                                               composition=skladba, adjustments=adjustments)
    text = composition.text

    # Poslední pojistka: kontrola čísel nad finálním textem, proti týmž
    # datům, která dostal model. Kdyby kontrolovala méně dat než model
    # viděl, odmítla by i správný text zmiňující třeba věk nebo datum.
    if problems := narrative.verify_numbers(text, shown, composition.facts):
        logger.error("Zpráva pro %s obsahuje nepodložená čísla: %s",
                     session.subject.code, problems)
        raise ReportError(
            f"Text zprávy obsahuje čísla bez opory v nálezech: {', '.join(problems)}. "
            f"Zpráva se nevydá, dokud se to nevyřeší."
        )

    report = Report(
        organization=session.organization,
        subject=session.subject,
        session=session,
        report_number=next_report_number(session.organization),
        version=(supersedes.version + 1) if supersedes else 1,
        supersedes=supersedes,
        audience=audience,
        show_name=supersedes.show_name if supersedes else False,
        title=TITLES[audience],
        summary=text,
        summary_generated=text,
        rules_version=_rules_fingerprint(findings),
        llm_model=composition.source,
        generation_note=composition.note,
        literature=[c["article"].pk for c in citations],
    )
    # skladba: nová verze převezme skladbu opravované zprávy, jinak podle šablony
    report.composition, report.composition_source = skladba, skladba_podle
    report.summary_skladba = blocks.facts_signature(skladba)
    report.adjustments = carried
    # závěr pro sport, který diagnostik u opravované zprávy upravil, přejde do nové verze
    # (jako ostatní úpravy; „Sestavit znovu z dat“ ho vrátí k výpočtu)
    if supersedes is not None and supersedes.conclusion:
        report.conclusion = supersedes.conclusion
    report.summary_facts = adjust.facts_fingerprint(composition.facts)
    report.input_fingerprint = report.compute_fingerprint(_inputs(session, findings))
    own_text = carry_texts(report, supersedes)
    if background and not own_text:
        _mark_writing(report, model)
    report.save()
    if background and not own_text:
        _start_writing(report, model, rewrite=False)
    return report


def carry_texts(report, source) -> bool:
    """
    Co k vydané zprávě napsal nebo vybral člověk, přejde do nové verze: doporučení, vlastní
    text, komu zpráva šla a text To hlavní, když ho upravil. Vrací, zda text převzala – pak ho
    šablona ani model nepřepíše; jestli sedí na dnešní data, pozná stránka zprávy (otisk).
    """
    if source is None:
        return False
    from . import readers

    report.custom_note, report.advice = source.custom_note, source.advice
    report.note_ai_model, report.advice_offer = source.note_ai_model, source.advice_offer or {}
    report.reader_compositions = dict(source.reader_compositions or {})
    report.readers = readers.clean([source.audience, *(
        readers.same_source(source).filter(status=Report.Status.RELEASED)
        .values_list("audience", flat=True))])
    if not source.summary_edited:
        return False
    report.summary, report.summary_edited = source.summary, True
    report.llm_model, report.generation_note = source.llm_model, ""
    if source.summary_facts:
        report.summary_facts = source.summary_facts
    return True


def data_changed(session) -> list[Report]:
    """
    Hodnoty testovacího dne se změnily (oprava, smazání, neplatný pokus, import).

    Nálezy se přepočtou, má-li den koncept zprávy nebo už vyhodnocené nálezy:
    koncept je čte živě, takže hned ukáže nové nálezy i výsledky; souhrn, který
    vznikl ze starších dat, se na stránce zprávy označí (summary_state). Vydané
    zprávy mají nálezy ve snímku a nezmění se – opravu do nich dostane nová verze.
    Vrací koncepty, kterých se změna týká.
    """
    drafts = list(Report.objects.filter(session=session, status=Report.Status.DRAFT)
                  .exclude(kind=Report.Kind.GENETICS))
    if not drafts and not session.findings.exists():
        return []
    findings = engine.evaluate_session(session)
    for report in drafts:
        report.rules_version = _rules_fingerprint(findings)
        report.input_fingerprint = report.compute_fingerprint(_inputs(session, findings))
        report.save(update_fields=["rules_version", "input_fingerprint", "updated_at"])
    return drafts


# ---------------------------------------------------------------------------
# Psaní souhrnu modelem (na pozadí) a přepsání jiným modelem
# ---------------------------------------------------------------------------

def _mark_writing(report, model):
    from .ai_models import default_model

    report.writing = Report.Writing.RUNNING
    report.writing_model = model or default_model()
    report.writing_started_at = timezone.now()


def _start_writing(report, model, *, rewrite: bool):
    """Na pozadí ve vlákně; bez LLM_BACKGROUND (testy) hned."""
    from django.conf import settings

    if not settings.LLM_BACKGROUND:
        write_summary(report.pk, model, rewrite=rewrite)
        return
    import threading

    def run():
        from django.db import connection

        try:
            write_summary(report.pk, model, rewrite=rewrite)
        except Exception as exc:  # nic nesmí nechat zprávu viset ve stavu „píše“
            logger.exception("Psaní souhrnu zprávy %s selhalo", report.pk)
            Report.objects.filter(pk=report.pk).update(
                writing=Report.Writing.NONE,
                generation_note=f"Psaní souhrnu selhalo: {exc}"[:500])
        finally:
            connection.close()

    transaction.on_commit(lambda: threading.Thread(target=run, daemon=True).start())


def write_summary(report_pk, model, *, rewrite: bool) -> Report:
    """
    Model napíše souhrn zprávy. Při přepsání (``rewrite``) se dosavadní text
    uloží do historie zprávy a nahradí se jen tehdy, když model uspěje –
    jinak zůstane, jak byl, a do poznámky se zapíše proč.
    """
    report = Report.objects.select_related("session", "subject").get(pk=report_pk)
    before, signature = report.summary, ""
    if report.is_genetic:
        from apps.genetics import report as genetics_report

        composition = genetics_report.compose_summary(report, model=model)
    elif report.is_period:
        from . import period

        signature = blocks.facts_signature(report.composition, blocks.PERIOD)
        composition = period.compose_report(report, model=model)
    else:
        findings, citations = adjust.text_findings(report)
        signature = blocks.facts_signature(report.composition)
        composition = narrative.compose_report(report.session, findings, citations, model=model,
                                               composition=report.composition,
                                               adjustments=report.common_edits)
    report.refresh_from_db()
    if not report.is_editable:
        return report
    failed = composition.source == "šablona"
    if report.summary != before:
        # diagnostik mezitím psal sám – jeho text platí a text od modelu zůstane v historii
        if not failed:
            ModelTrial.objects.create(report=report, audience=report.audience,
                                      model=composition.source, text=composition.text)
        report.writing = Report.Writing.NONE
        report.save(update_fields=["writing"])
        return report
    if rewrite and failed:
        report.generation_note = (f"Přepsání se nepovedlo, souhrn zůstal: "
                                  f"{composition.note}")[:1000]
    else:
        if rewrite:
            ModelTrial.objects.create(
                report=report, audience=report.audience,
                model=report.llm_model + (" – upraveno diagnostikem"
                                          if report.summary_edited else ""),
                text=report.summary)
        fields = dict(summary=composition.text, summary_generated=composition.text,
                      summary_edited=False, llm_model=composition.source,
                      generation_note=composition.note, summary_skladba=signature,
                      summary_facts=adjust.facts_fingerprint(composition.facts))
        _replace_text(report, fields, step=rewrite)
    report.writing = Report.Writing.NONE
    report.save(update_fields=["generation_note", "writing"])
    return report


def _replace_text(report, fields: dict, *, step: bool) -> None:
    """Nový text zprávy; přepsání (``step``) jde na stránce zprávy vrátit o krok zpět."""
    from contextlib import nullcontext

    from . import edits

    with edits.step(report) if step else nullcontext():
        for name, value in fields.items():
            setattr(report, name, value)
        report.save(update_fields=list(fields))


def rebuild_summary(report, *, step: bool = True) -> None:
    """
    Souhrn znovu ze šablony podle dnešní skladby – bez jazykového modelu (třeba na
    serveru, kde model neběží). Dosavadní text zůstane v historii zprávy; čísla
    projdou stejnou kontrolou jako vždy.
    """
    if not report.is_editable:
        raise ReportError("Vydanou zprávu nelze upravit – vytvořte novou verzi.")
    if report.is_writing:
        raise ReportError("Model právě píše souhrn – počkejte, až dopíše.")
    if report.is_genetic or (report.session is None and not report.is_period):
        raise ReportError("Šablonou jde souhrn sestavit znovu u zprávy z testovacího dne "
                          "a u souhrnu za období.")
    fields = _from_results(report)
    ModelTrial.objects.create(
        report=report, audience=report.audience,
        model=report.llm_model + (" – upraveno diagnostikem" if report.summary_edited else ""),
        text=report.summary)
    _replace_text(report, fields, step=step)


def _from_results(report) -> dict:
    """Text zprávy složený aplikací z dnešních výsledků a částí – pole k uložení."""
    from . import facts as facts_module

    if report.is_period:
        from . import period

        findings, facts = [], period.facts(report)
        text = period.compose(facts)
    else:
        findings, citations = adjust.text_findings(report)
        facts = facts_module.build(report.session, findings, citations,
                                   composition=report.composition,
                                   adjustments=report.common_edits)
        text = narrative.compose(report.session, findings, citations, facts)
    if problems := narrative.verify_numbers(text, findings, facts):
        raise ReportError(f"Sestavený text obsahuje čísla bez opory v datech: "
                          f"{', '.join(problems)}.")
    return dict(
        summary=text, summary_generated=text, summary_edited=False, llm_model=TEMPLATE,
        generation_note="Text sestaven znovu z dnešních výsledků a částí zprávy.",
        summary_skladba=blocks.facts_signature(report.composition, blocks.report_kind(report)),
        summary_facts=adjust.facts_fingerprint(facts))


TEMPLATE = "šablona"               # text složila aplikace z výsledků, ne jazykový model


def follow_results(report) -> bool:
    """
    Text, který složila aplikace a nikdo do něj nesáhl, jde s výsledky: když někdo ze zprávy
    vyřadí výsledek (nebo ho vrátí či opraví), text se složí znovu a o vyřazeném už nemluví.
    Text člověka a od AI zůstane, stránka u něj jen řekne, že je starší než výsledky.
    Vrací, zda se text změnil.
    """
    untouched = not report.summary_edited and report.summary == report.summary_generated
    if not untouched or report.llm_model != TEMPLATE or not summary_state(report):
        return False
    before = report.summary
    try:
        _replace_text(report, _from_results(report), step=False)
    except ReportError as exc:                  # text zůstane i s upozorněním, že je starší
        logger.warning("Text zprávy %s zůstal starší: %s", report.report_number, exc)
        return False
    return report.summary != before


SUMMARY_COMPOSITION, SUMMARY_DATA = "skladba", "data"


def summary_state(report, facts=None) -> str:
    """
    Proč souhrn neodpovídá dnešní zprávě: ``"skladba"`` – vznikl z jiné skladby (jiná
    fakta pro model – třeba skryté části, vypnutý vývoj, akční plán s jiným termínem);
    ``"data"`` – vznikl ze starších dat (opravená hodnota, přepočtené nálezy, úpravy
    zprávy); ``""`` – odpovídá. Metodik ho má nechat napsat znovu, nebo upravit.
    Zpráva z doby před otisky upozornění nemá.
    """
    if not report.is_editable or report.is_genetic or report.is_writing:
        return ""
    kind = blocks.report_kind(report)
    if report.summary_skladba and (
            report.summary_skladba != blocks.facts_signature(blocks.composition_of(report), kind)):
        return SUMMARY_COMPOSITION
    if report.summary_facts and report.summary_facts != current_facts_fingerprint(report, facts):
        return SUMMARY_DATA
    return ""


def renew_old_draft(report) -> bool:
    """
    Koncept z doby, kdy se psalo pro každého čtenáře zvlášť (migrace 0024 mu smazala otisky
    textu), dostane při prvním otevření dnešní podobu: krátkou skladbu a krátký text. Co
    napsal nebo upravil člověk, zůstane – vlastní znění textu, skladba upravená u zprávy
    i podle šablony pracoviště. Dřívější text je v historii zprávy. Vrací, zda se něco měnilo.
    """
    from . import advice, readers

    if (report.summary_skladba or not report.is_editable or report.is_genetic
            or report.is_writing or (report.session_id is None and not report.is_period)):
        return False
    if report.composition_source in ("", blocks.DEFAULT_SOURCE, blocks.OLD_DEFAULT_SOURCE):
        report.composition, report.composition_source = readers.template_composition(
            report, report.audience)
    if report.note_pending_review:
        # návrh modelu, který ještě nikdo nezkontroloval, se z textu vrátí do nabídky
        report.advice_offer = {"model": report.note_ai_model,
                               "texty": advice.from_model(report.custom_note)}
        report.custom_note, report.note_ai_model, report.note_pending_review = "", "", False
    report.save(update_fields=["composition", "composition_source", "advice_offer", "custom_note",
                               "note_ai_model", "note_pending_review", "updated_at"])
    if not report.summary_edited:
        try:
            rebuild_summary(report, step=False)
            return True
        except ReportError as exc:              # text zůstane, stránka se otevře i tak
            logger.warning("Koncept %s zůstal s dřívějším textem: %s", report.report_number, exc)
    report.summary_skladba = blocks.facts_signature(report.composition,
                                                    blocks.report_kind(report))
    report.save(update_fields=["summary_skladba"])
    return False


def forbidden_in(report) -> list[str]:
    """Výroky o genetice, které zpráva říct nesmí – stránka na ně upozorní, vydání je odmítne."""
    if report.is_genetic:
        from apps.genetics import report as genetics_report

        return genetics_report.text_problems(report)
    return souvislosti.text_problems(report)


def summary_outdated(report) -> bool:
    return bool(summary_state(report))


def current_facts_fingerprint(report, facts=None) -> str:
    """
    Otisk faktů, ze kterých by souhrn vznikl dnes (stejná fakta, jaká dostane model).
    ``facts`` = už spočtená fakta zprávy (narrative.report_facts), ať se nepočítají dvakrát.
    """
    if report.is_genetic or (report.session_id is None and not report.is_period):
        return ""
    return adjust.facts_fingerprint(facts if facts is not None
                                    else narrative.report_facts(report)[1])


def rewrite_summary(report, *, model: str | None) -> None:
    """Napsat souhrn znovu (jiným) modelem; dosavadní text zůstane v historii."""
    from . import llm

    if not report.is_editable:
        raise ReportError("Vydanou zprávu nelze upravit – vytvořte novou verzi.")
    if not llm.is_enabled():
        raise ReportError("Jazykový model není zapnutý (LLM_ENABLED).")
    if report.is_writing:
        raise ReportError("Model už souhrn píše – počkejte, až dopíše.")
    if report.session is None and not report.is_genetic and not report.is_period:
        raise ReportError("Zpráva nemá testovací den.")
    _mark_writing(report, model)
    report.save(update_fields=["writing", "writing_model", "writing_started_at"])
    _start_writing(report, model, rewrite=True)


def clear_stalled(report) -> bool:
    """Psaní, které se nedokončilo (restart aplikace) – uvolnit zprávu."""
    if not report.writing_stalled:
        return False
    report.writing = Report.Writing.NONE
    report.generation_note = ("Psaní souhrnu modelem se nedokončilo (aplikace se mezitím "
                              "restartovala nebo model neodpověděl). Souhrn zůstal, jak byl.")
    report.save(update_fields=["writing", "generation_note"])
    return True


TITLES = {
    Audience.ATHLETE: "Zpráva z funkčního testování",
    Audience.COACH: "Zpráva z funkčního testování pro trenéra",
    Audience.CLINICIAN: "Zpráva z funkčního testování pro lékaře / fyzioterapeuta",
}


def _rules_fingerprint(findings) -> str:
    """Které verze pravidel zprávu vyrobily – kvůli rekonstrukci."""
    used = sorted({f"{f.rule.code}@{f.rule_version}" for f in findings})
    return ",".join(used)


def _inputs(session, findings) -> dict:
    return {
        "session": session.pk,
        "date": session.date,
        "subject": session.subject.code,
        "findings": sorted((f.rule.code, json.dumps(f.values, sort_keys=True))
                           for f in findings),
    }


def report_context(report) -> dict:
    """
    Podklad pro náhled i pro PDF – jedno místo, jeden obsah.

    Vydaná zpráva bere nálezy, doporučení a citace ze snímku pořízeného
    při vydání; koncept je počítá živě podle dnešních pravidel a knihovny.
    """
    if report.is_genetic:
        from apps.genetics import report as genetics_report

        return genetics_report.context(report)
    if report.is_period:
        from . import period

        return period.context(report)
    session = report.session
    # nezkrácené seznamy, i s tím, co někdo vyřadil: obecnou větu („výsledky jsou stabilní“,
    # „žádný výsledek nepřekročil hranice“) zpráva napíše, jen když platí i s nimi
    everything = {}
    if report.snapshot:
        (findings, suppressed, recommendations, citations, warnings,
         connections) = _from_snapshot(report.snapshot)
        genetic_context = report.snapshot.get("genetic_context")
    else:
        from apps.genetics import report as genetics_report

        genetic_context = genetics_report.context_for_testing(report)
        findings = list(session.findings.select_related("rule").all()) if session else []
        findings.sort(key=engine.severity_order)
        for finding in findings:          # stejná pole jako snímek – jedna šablona
            finding.severity_label = finding.get_severity_display()
            finding.rule_code = finding.rule.code
        # souvislost s genetikou jen čtenáři, který smí genetiku (klient, lékař)
        findings = souvislosti.visible(findings, report.subject, report.audience)
        regular, links = souvislosti.split(findings)
        everything = {
            "findings": [f for f in regular if not f.suppressed],
            "suppressed": [f for f in regular if f.suppressed],
            "connections": [{"zavaznost": f.severity, "potlaceno": f.suppressed, "text": f.text}
                            for f in links],
            "recommendations": adjust.recommendation_items(findings)}
        # úpravy zprávy: vyřazené nálezy pryč, přeformulované s novým zněním
        findings = adjust.apply_findings(findings, report.edits)
        citations = []
        # zdroje [n] a jejich seznam má jen zpráva pro lékaře; klientovi a trenérovi se
        # neukazují (článek zůstává podkladem pro model a je dohledatelný v laboratoři)
        if session is not None and prompts.cites_sources(report.audience):
            citations = evidence.shown_citations(
                evidence.report_citations(session, findings, frozen=report.literature),
                report.summary, report.custom_note)
        # doporučení ze všech nálezů i souvislostí – v pořadí závažnosti, bez opakování
        # (i ta, která diagnostik nevybral – nabídka na stránce zprávy, apps.reports.advice)
        advice_rules = adjust.recommendation_items(
            [f for f in findings if not f.suppressed and not souvislosti.is_genetic(f)],
            report.edits, with_hidden=True)
        recommendation_items = adjust.recommendation_items(
            [f for f in findings if not f.suppressed], report.edits)
        recommendations = [item["text"] for item in recommendation_items]
        # souvislosti mezi metodikami mají vlastní kapitolu (i s potlačeným doporučením)
        findings, linked = souvislosti.split(findings)
        connections = souvislosti.items(
            linked, recommendation_items, citations,
            genetic_number=(genetic_context or {}).get("cislo", ""))
        suppressed = [f for f in findings if f.suppressed]
        findings = [f for f in findings if not f.suppressed]
        warnings = evidence.population_warnings(citations)
    context = {
        "report": report,
        "session": session,
        "subject": report.subject,
        "genetic_context": genetic_context,
        "display_name": subject_name(report),
        # věk v den měření – zpráva o měření před rokem nesmí uvést dnešní věk
        "age": report.subject.age_on(session.date) if session else report.subject.age,
        "findings": findings,
        "suppressed": suppressed,
        # souvislosti mezi metodikami: co se sešlo, co z toho plyne, další krok, zdroje
        "connections": connections,
        "measurement_note": _measurement_note(),
        "recommendations": recommendations,
        # u konceptu s klíči pro úpravu (režim úprav v náhledu); vydaná zpráva je nemá
        "recommendation_items": (recommendation_items if not report.snapshot
                                 else [{"text": r, "key": ""} for r in recommendations]),
        "citations": citations,
        "population_warnings": warnings,
        "advice_rules": [] if report.snapshot else advice_rules,
        # krátká zpráva (To hlavní na začátku): kapitoly bez čísel, doložka malým písmem
        "short": blocks.is_short(blocks.composition_of(report)),
        "generated_at": timezone.now(),
        "results": [],
        "trends": [],
        "asymmetries": [],
        "asymmetry_threshold": results.ASYMMETRY_THRESHOLD_PCT,
        "everything": everything,
    }
    context["hidden_parts"] = blocks.hidden_with_reason(report)
    # produkty dne: co klient absolvoval a co dostává (vydaná zpráva ze snímku)
    context["produkty"] = (report.snapshot.get("produkty") if report.snapshot
                           else _products(session))
    # tréninkové zóny a prahy zátěžového testu (vydaná zpráva ze snímku; koncept živě,
    # laktátové prahy nejdřív podle dnešní metody testu)
    from . import zones_report

    context["zony"] = (list(report.snapshot.get("zony") or []) if report.snapshot
                       else zones_report.for_session(session))
    if session is None:
        context["blocks"] = blocks.instances(report, context)
        return context

    from apps.analytics import baseline, compare
    from apps.analytics.overview import baseline_point
    from apps.subjects import goals as goals_module

    from . import followup

    context["previous_recommendations"] = followup.state(session)
    norms = NormIndex(own_data=session.organization)    # jednou pro celou zprávu
    # ukazatele a testy vyřazené z téhle zprávy (úpravy) – data zůstávají, jen se neukazují
    hidden = adjust.hidden_metrics(report.edits, session)
    context["hidden_metrics"] = hidden
    context["zony"] = [z for z in context["zony"] if z.get("kod") not in hidden.tests]
    context["adjusted"] = bool(adjust.by_hand(report))     # „části zprávy upravil diagnostik“
    # i s vyřazenými – karty klíčových výsledků podle nich počítají místa (block_data.key_results)
    context["results_all"] = _product_chapters(
        results.protocol_results(session, norms=norms, hidden=hidden), context["produkty"])
    context["results"] = [b for b in context["results_all"] if not b["removed"]]
    everything["results"] = [{**b, "rows": [*b["rows"], *b["removed_rows"]]}
                             for b in context["results_all"]]
    context["conditions"] = results.session_conditions(session)
    context["metric_texts"] = _metric_texts(report, context["results"])
    # klíčové výsledky ve větách: co číslo znamená, je to hodně nebo málo, je změna skutečná
    from . import sentences

    sentences.attach(context["results"], context["metric_texts"])
    # dlouhodobě: od začátku sezóny, osobní maximum, za 12 měsíců; cíle k datu měření
    everything["long_term"] = results.long_term(session, norms=norms)
    context["long_term"] = [r for r in everything["long_term"]
                            if not hidden.covers(r["metric"], r["qualifiers"])]
    context["season_phrase"] = compare.season_phrase(session.subject.sport)
    context["season_shown"] = compare.has_season(session.subject.sport)
    # výchozí měření (začátek studie, před soustředěním) – sloupec v Vývoji v čase
    context["baseline_text"] = baseline.describe(session.subject, case="3")
    context["baseline_shown"] = any(r["compare"]["baseline"] for r in context["long_term"])
    goal_progress = goals_module.goals_for(session.subject, until=session.date, today=session.date)
    everything["goals"] = [p for p in goal_progress if p.current is not None]
    context["goals"] = [p for p in everything["goals"] if p.metric.code not in hidden]
    goals_by = goals_module.by_metric(goal_progress)
    season_from = compare.season_line(session.date, session.subject.sport)

    def goal_of(s):
        progress = goals_by.get(s["metric"].pk)
        return (progress.target if progress is not None
                and s["qualifiers"]["side"] in ("B", "") else None)

    series = results.trend_series(session, norms=norms, limit=50)
    everything["trends"] = series[:results.MAX_TRENDS]
    # body vývoje do karet klíčových výsledků (minigraf)
    context["trend_points"] = {
        (s["metric"].pk, *(s["qualifiers"][k] for k in ("side", "mode", "speed", "segment"))):
        s["points"] for s in series}
    context["trends"] = [
        {
            "title": s["metric"].name,
            "label": results.qualifier_label(s["qualifiers"]),
            "unit": s["metric"].unit,
            "svg": svg.trend_svg(s["metric"], s["points"], norm=s["norm"], goal=goal_of(s),
                                 season_from=season_from,
                                 baseline=baseline_point(session.subject, s["points"]),
                                 mdc=s.get("mdc")),
            "caption": svg.trend_caption(s["metric"], s["points"], s["mdc"]),
            "norm": s["norm"], "metric": s["metric"], "place": place,
            "klic": f"{s['metric'].code}|{results.qualifier_label(s['qualifiers'])}",
        }
        for place, s in enumerate(everything["trends"])
        if not hidden.covers(s["metric"], s["qualifiers"])
    ]
    # normy použité v tabulkách a grafech – zdroje a pro koho platí pod tabulkou
    context["norm_sources"] = results.norm_sources(context["results"], context["trends"])
    # postava k datu měření: změny, strany, složení těla (omezení zátěže do zprávy nejde)
    from . import body_svg

    context["postava"] = body_svg.figure(session.subject, session_date=session.date,
                                         layers=("zmeny", "vychozi", "strany", "slozeni"),
                                         embed=True, exclude=hidden)
    everything["asymmetries"] = results.asymmetries(session)
    asymmetries = [r for r in everything["asymmetries"]
                   if not hidden.covers_sides(r["metric"], r["qualifiers"])]
    context["asymmetries"] = asymmetries
    if asymmetries:
        context["asymmetry_svg"] = svg.asymmetry_svg(
            asymmetries[:12], threshold_pct=results.ASYMMETRY_THRESHOLD_PCT)
    context["asymmetries_over"] = sum(r["exceeds_threshold"] for r in asymmetries)
    # co výsledky znamenají pro sport: vydaná zpráva ze snímku, koncept z dnešních nároků sportu
    from . import sport_profile

    if report.snapshot:
        context["sport_profile"] = report.snapshot.get("profil_sportu")
    else:
        context["sport_profile"] = sport_profile.for_report(report, sport_profile.build(
            session, [r for block in context["results"] for r in block["rows"]], asymmetries,
            removed=results.removed_rows(context["results_all"])))
    sport_profile.add_telling(context["results_all"], context["sport_profile"])
    context["metric_texts"] = _metric_texts(report, context["results"])
    add_advice(report, context)
    # bloky ve skladbě zprávy (zapnuté, s čísly kapitol) – až nad hotovými daty
    context["blocks"] = blocks.instances(report, context)
    return context


def add_advice(report, context: dict) -> None:
    """
    Vybraná doporučení mimo pravidla (priorita sportu, minulá zpráva, návrh modelu) k těm
    z pravidel – pro všechny podoby zprávy stejně. Prioritu, kterou zpráva vypisuje v části
    Co to znamená pro váš sport, podruhé neopakuje a obecnou radu z pravidla vedle cíle s plánem
    ke stejnému výsledku taky ne. Vydaná zpráva je má ve snímku.
    """
    if report.snapshot:
        return
    from . import advice

    shown = {e["blok"] for e in blocks.composition_of(report) if e["zap"]}
    texts = [a for a in advice.chosen(report, context)
             if not (a["zdroj"] == advice.PRIORITY and "naroky" in shown)]
    planned = advice.planned_results(report, context)
    context["recommendation_items"] = [i for i in context["recommendation_items"]
                                       if not advice.replaced_by(i, planned)]
    context["recommendations"] = [i["text"] for i in context["recommendation_items"]]
    known = set(context["recommendations"])
    for item in advice.for_reader(texts, report.edits):
        if item["text"] and item["text"] not in known:
            known.add(item["text"])
            context["recommendations"].append(item["text"])
            context["recommendation_items"].append(item)


def _products(session) -> list[dict]:
    """Produkty dne pro zprávu (apps/measurements/selection.py: report_products)."""
    if session is None:
        return []
    from apps.measurements import selection

    return selection.report_products(session)


def _product_chapters(blocks_, products) -> list:
    """
    Výsledky testů po kapitolách za produkt: víc produktů v jednom dni = jedna společná
    zpráva, testy každého produktu pod jeho názvem (``kapitola``), ostatní testy na konci.
    S jedním produktem (nebo bez produktů) zůstane pořadí i podoba beze změny.
    """
    if not products or len(products) < 2:
        return blocks_
    owner = {}
    for index, product in enumerate(products):
        for code in product.get("testy") or []:
            owner.setdefault(code, (index, product["nazev"]))
    other = (len(products), "Další testy")
    ordered = sorted(enumerate(blocks_), key=lambda pair: (
        owner.get(pair[1]["protocol"].code, other)[0], pair[0]))
    return [{**block, "kapitola": owner.get(block["protocol"].code, other)[1]}
            for _, block in ordered]


def _measurement_note() -> str:
    """„Měření má přednost před genotypem…“ – u souvislosti s genetikou, jako v genetické zprávě."""
    from apps.genetics.report import MEASUREMENT_NOTE

    return MEASUREMENT_NOTE


def _metric_texts(report, blocks) -> list[tuple[str, str]]:
    """
    Co klíčové ukazatele znamenají – pro klienta, nebo pro trenéra; lékaři nic.
    S vlastním zněním této zprávy (úpravy), jinak z Popisů pro klienta.
    """
    from .sport_profile import combination

    metrics = [row["metric"] for block in blocks for row in block["rows"]
               if row["is_primary"] or combination(row) in block.get("telling", ())]
    return adjust.metric_texts(metrics, report.audience, report.edits)


def _snapshot(context: dict) -> dict:
    """Nálezy, doporučení a citace tak, jak šly do vydané zprávy (do JSON)."""
    def finding(f):
        return {"text": f.text, "severity": f.severity, "severity_label": f.severity_label,
                "rule_code": f.rule_code, "rule_version": f.rule_version,
                "suppressed": f.suppressed, "suppressed_reason": f.suppressed_reason,
                "values": f.values}

    return {
        "findings": [finding(f) for f in context["findings"]],
        "suppressed": [finding(f) for f in context["suppressed"]],
        "recommendations": list(context["recommendations"]),
        "citations": [{"number": c["number"], "article": str(c["article"]), "kind": c["kind"],
                       "population_matches": c["population_matches"],
                       "title": c["article"].title, "doi": c["article"].doi,
                       "year": c["article"].year}
                      for c in context["citations"]],
        "population_warnings": list(context["population_warnings"]),
        "genetic_context": context.get("genetic_context"),
        # profil vůči nárokům sportu a závěr tak, jak šly do zprávy (slovník, už bez objektů)
        "profil_sportu": context.get("sport_profile"),
        # položky kapitoly Souvislosti mezi metodikami (JSON už jsou)
        "connections": list(context.get("connections") or []),
        # co klient absolvoval a co dostává – texty produktů, jak byly při vydání
        "produkty": list(context.get("produkty") or []),
        # prahy a tréninkové zóny (i graf), jak šly do zprávy
        "zony": list(context.get("zony") or []),
    }


def _from_snapshot(snapshot: dict) -> tuple:
    from types import SimpleNamespace

    findings = [SimpleNamespace(**f) for f in snapshot.get("findings", [])]
    suppressed = [SimpleNamespace(**f) for f in snapshot.get("suppressed", [])]
    return (findings, suppressed, list(snapshot.get("recommendations", [])),
            list(snapshot.get("citations", [])), list(snapshot.get("population_warnings", [])),
            list(snapshot.get("connections", [])))


def subject_name(report) -> str:
    """Jméno klienta do zprávy – jen když to zpráva výslovně má a jméno je uložené."""
    from django.conf import settings

    if not report.show_name or not settings.IDENTITY_ENCRYPTION_KEY:
        return ""
    identity = getattr(report.subject, "identity", None)
    if identity is None:
        return ""
    try:
        return identity.full_name
    except Exception:   # jiný klíč, poškozený záznam – radši bez jména než pád
        logger.warning("Jméno klienta %s se nepodařilo přečíst.", report.subject.code)
        return ""


def may_open(report, user) -> bool:
    """Zprávu se jménem otevře jen ten, kdo jméno smí vidět."""
    return not report.show_name or user.sees_identity or user.is_superuser


def render_html(report) -> str:
    """
    Podoba zprávy. Vydaná zpráva se ukazuje ze snímku pořízeného při
    vydání – pozdější oprava dat nebo pravidel ji nesmí potichu změnit.
    """
    if report.rendered_html:
        return report.rendered_html
    return draw(report, report_context(report)).html


def draw(report, context: dict, *, editing: bool = False):
    """Tisková podoba s úpravami zprávy; ``editing`` = k úpravám na stránce zprávy."""
    from . import edits

    return edits.dress(render_to_string(template_for(report), context), report, context,
                       editing=editing)


# Tisková podoba na obrazovce klienta: bez šířky pro telefon by ji mobil vykreslil jako
# zmenšenou A4 (písmo kolem 5 px). Lišta se netiskne; široké tabulky se na telefonu
# posouvají ve svém rámečku, aby se do strany nehýbala celá stránka.
_SCREEN_HEAD = """  <meta name="viewport" content="width=device-width, initial-scale=1">
  <style>
    .lista-obrazovka { display: flex; flex-wrap: wrap; gap: 2mm; align-items: center;
                       margin: 0 0 6mm; padding-bottom: 3mm; border-bottom: 1px solid #e1e0d9; }
    .lista-obrazovka a { color: #0b0b0b; text-decoration: none; font-size: 10pt;
                         border: 1px solid #c3c2b7; border-radius: 2mm; padding: 1.5mm 3mm; }
    .lista-obrazovka a:hover { background: #f0efec; }
    .lista-obrazovka .mezera { flex: 1; }
    @media print { .lista-obrazovka { display: none; } }
    @media screen and (max-width: 640px) {
      body { margin: 4mm auto; }
      .ods { grid-template-columns: 1fr; }
      .posuv { overflow-x: auto; }
      .posuv.siroka > table { min-width: 150mm; }
    }
  </style>
  <script>
    document.addEventListener("DOMContentLoaded", function () {
      document.querySelectorAll("table.vysledky").forEach(function (t) {
        var d = document.createElement("div");
        d.className = "posuv";
        t.parentNode.insertBefore(d, t);
        d.appendChild(t);
        // tabulka, která se nevejde ani s úzkými sloupci, dostane pohodlnou šířku a posouvá se
        if (t.offsetWidth > d.clientWidth + 1) d.className += " siroka";
      });
    });
  </script>
"""


def screen_html(html: str, *, back_url: str = "", back_label: str = "Zpět",
                pdf_url: str = "") -> str:
    """
    Tisková podoba zprávy pro obrazovku klienta (portál, telefon). Zmrazené HTML se
    nemění ani neukládá – jen se při zobrazení doplní šířka pro telefon a lišta
    „Zpět / Vytisknout nebo uložit jako PDF“, která se netiskne.
    """
    from django.utils.html import format_html

    bar = ['<div class="lista-obrazovka">']
    if back_url:
        bar.append(format_html('<a href="{}">← {}</a>', back_url, back_label))
    bar.append('<span class="mezera"></span>')
    if pdf_url:
        bar.append(format_html('<a href="{}">Stáhnout PDF</a>', pdf_url))
    bar.append('<a href="#" onclick="window.print();return false">'
               'Vytisknout nebo uložit jako PDF</a></div>\n')
    html = html.replace("</head>", _SCREEN_HEAD + "</head>", 1)
    return html.replace("<body>", "<body>\n" + "".join(bar), 1)


def template_for(report) -> str:
    if report.is_genetic:
        # klient krátkou zprávu, lékař podrobnou; dřív vydané zprávy zůstanou, jak byly
        from apps.genetics.report import is_brief

        return "genetics/report_client.html" if is_brief(report) else "genetics/report.html"
    return "reports/report.html"          # zpráva z měření i souhrn za období = bloky


def render_pdf(report) -> bytes | None:
    """
    PDF z téhož HTML. Když WeasyPrint chybí, zpráva zůstane v HTML –
    lepší než tvrdit, že se PDF vyrobilo.
    """
    try:
        from weasyprint import HTML
    except ImportError:
        logger.warning("WeasyPrint není nainstalován, PDF se nevygenerovalo.")
        return None
    return HTML(string=render_html(report)).write_pdf()


@transaction.atomic
def release(report, *, user) -> Report:
    """Vydání. Od téhle chvíle se zpráva needituje."""
    if report.status != Report.Status.DRAFT:
        raise ReportError("Zpráva už je vydaná.")
    if report.is_writing:
        # vydává se text, který diagnostik vidí; model už do vydané zprávy nic nezapíše
        report.writing = Report.Writing.NONE
    if (report.audience == Audience.CLINICIAN
            and not Consent.has(report.subject, Consent.Scope.REPORT_HANDOVER)):
        raise ReportError(
            "Zprávu pro lékaře lze vydat jen se souhlasem klienta s předáním zprávy "
            "poskytovateli zdravotních služeb. Doplňte ho na kartě klienta.")
    if report.note_pending_review:
        raise ReportError("Návrh doporučení od jazykového modelu ještě nikdo nezkontroloval. "
                          "Otevřete zprávu, vyberte, co z něj platí, a vydejte ji znovu.")

    if report.is_genetic:
        from apps.genetics import report as genetics_report

        genetics_report.check_release(report)
    elif problems := souvislosti.text_problems(report):
        raise ReportError(
            "Zpráva má souvislost s genetikou a text obsahuje nepřípustný výrok: „"
            + "“, „".join(problems) + "“. Upravte text, doporučení nebo znění souvislosti "
            "(stejná kontrola jako u genetické zprávy).")

    report.status = Report.Status.RELEASED
    report.released_at = timezone.now()
    report.released_by = user
    context = report_context(report)
    printed = draw(report, context)
    report.rendered_html, used = printed.html, set(printed.used)
    if not report.is_genetic:
        # živá verze pro portál (telefon, interaktivní grafy) – zmrazená stejně jako tisková
        from . import web

        live = web.draw(report, context)
        report.rendered_web = live.html
        used |= live.used
    if report.is_genetic:
        report.snapshot = {"genetika": context["content"]}
        report.rules_version = context["content"]["versions"]["karty_text"]
    else:
        # úpravy zprávy tak, jak se při vydání uplatnily (přehled na stránce zprávy, příloha)
        report.snapshot = {**_snapshot(context), "upravy": adjust.overview(
            report, used=used, audience=report.audience)}
    report.edit_steps = []

    if pdf := render_pdf(report):
        report.pdf.save(f"{report.report_number}.pdf", ContentFile(pdf), save=False)

    data = json.dumps(_machine_readable(report, context), ensure_ascii=False, indent=2)
    report.data_json.save(f"{report.report_number}.json",
                          ContentFile(data.encode()), save=False)
    report.save()

    if report.supersedes_id:
        # jen platnou vydanou zprávu; stažená z oběhu zůstane staženou
        Report.objects.filter(pk=report.supersedes_id, status=Report.Status.RELEASED).update(
            status=Report.Status.SUPERSEDED)
    return report


@transaction.atomic
def delete_draft(report, *, user=None, by_hand: bool = True) -> dict:
    """
    Smazání konceptu – zprávy, která nikdy nebyla vydaná.

    S konceptem zmizí jeho text, úpravy a historie přepisů modelem. Měření,
    dotazník ani genetický vzorek se nedotknou; je-li koncept novou verzí
    vydané zprávy, ta platí dál a den odložený není. Číslo se už nepřidělí (``burn_number`` po
    smazání) a testovací den si zapamatuje, že koncept smazal člověk – sám
    už nevznikne a mezi čekajícími se neukáže (Odložené), ručně ho založit jde.
    ``by_hand=False`` = koncept nahradila společná zpráva, den odložený není.
    Vrací údaje pro záznam v auditu.
    """
    from apps.measurements.models import TestSession

    current = Report.objects.select_for_update().filter(pk=report.pk).first()
    if current is None:
        raise ReportError("Zpráva už neexistuje.")
    if current.status != Report.Status.DRAFT:
        raise ReportError("Smazat jde jen rozepsaná zpráva. Vydaná zůstává v archivu, "
                          "vydanou omylem jde stáhnout z oběhu.")
    if current.is_writing and by_hand:
        raise ReportError("Model právě píše text. Zprávu smažte, až dopíše.")
    info = {"cislo": current.report_number, "verze": current.version,
            "pro": current.audience, "druh": current.kind,
            "vznikl_sam": current.auto_created}
    if current.session_id:
        info["mereni"] = str(current.session.date)
        if by_hand and not current.supersedes_id:
            TestSession.objects.filter(pk=current.session_id).update(draft_deleted=True)
    for stored in (current.pdf, current.data_json):
        if stored:
            stored.delete(save=False)
    current.delete()
    return info


@transaction.atomic
def withdraw(report, *, user, reason: str) -> Report:
    """
    Stažení vydané zprávy z oběhu (vydána omylem, chybný obsah).

    Zpráva zůstává v archivu laboratoře se stavem „Stažena z oběhu“,
    s důvodem a s tím, kdo ji stáhl; klient ani trenér ji v portálu
    neuvidí a jako vzor pro model se nepoužije. Z dokumentace příjemce,
    kterému už byla předána, ji stažení neodstraní – toho informuje laboratoř.
    """
    reason = " ".join((reason or "").split())
    if report.status == Report.Status.DRAFT:
        raise ReportError("Zpráva ještě není vydaná, stáhnout z oběhu nejde. Můžete ji smazat.")
    if report.status != Report.Status.RELEASED:
        raise ReportError("Stáhnout z oběhu lze jen platnou vydanou zprávu.")
    if len(reason) < 5:
        raise ReportError("Uveďte důvod stažení (aspoň pár slov) – zůstane u zprávy v archivu.")
    report.status = Report.Status.WITHDRAWN
    report.withdrawn_at = timezone.now()
    report.withdrawn_by = user
    report.withdrawn_reason = reason[:500]
    report.is_example = False
    report.in_test_set = False
    report.save(update_fields=["status", "withdrawn_at", "withdrawn_by", "withdrawn_reason",
                               "is_example", "in_test_set"])
    return report


def _profile_data(context: dict) -> dict | None:
    """Profil vůči nárokům sportu pro strojově čitelnou přílohu – jak je ve zprávě."""
    profile = context.get("sport_profile")
    if not profile or not any(b["blok"] == "naroky" for b in context.get("blocks") or []):
        return None
    return {
        "sport": profile["sport"],
        "schopnosti": [
            {"schopnost": row["ability"], "dulezitost": row["importance_label"],
             "postaveni": row["standing_label"],
             "ukazatele": [{"ukazatel": i["name"], "kod": i["metric"],
                            "hodnota": i["value_txt"], "jednotka": i["unit"],
                            "postaveni": i["words"]} for i in row["indicators"]],
             "nemereno": row["not_measured"]}
            for row in profile["abilities"]],
        "priority": profile["priorities"],
        "zaver": profile["parts"],
        "zaver_upravil_diagnostik": bool(profile.get("edited")),
    }


def _zones_data(report, context: dict) -> list[dict] | None:
    """Prahy a zóny do strojově čitelné přílohy – jen když je blok ve zprávě zapnutý."""
    from . import zones_report

    on = {e["blok"] for e in blocks.composition_of(report) if e["zap"]}
    if not context.get("zony") or "zony" not in on:
        return None
    return zones_report.facts(context["zony"])


def _machine_readable(report, context: dict | None = None) -> dict:
    """
    Strojově čitelná příloha vedle PDF.

    Když ji přijímající systém neumí, nic se neděje. Když jednou umět
    bude, načte si hodnoty rovnou – a nemusíme kvůli tomu měnit formát
    zprávy ani jednat o rozhraní předem.
    """
    if context is None:
        context = report_context(report)
    if report.is_genetic:
        from apps.genetics import report as genetics_report

        return genetics_report.machine_readable(report, context)

    def cite(c):
        article = c["article"]
        if isinstance(article, str):          # ze snímku vydané zprávy
            return {"nazev": c.get("title", article), "doi": c.get("doi", ""),
                    "rok": c.get("year")}
        return {"nazev": article.title, "doi": article.doi, "rok": article.year}

    return {
        "cislo_zpravy": report.report_number,
        "verze": report.version,
        "vydano": report.released_at.isoformat() if report.released_at else None,
        "sportovec": {"kod": report.subject.code, "sport": str(report.subject.sport or "")},
        "mereni": {"datum": report.session.date.isoformat()} if report.session else None,
        "obdobi": ({"od": report.period_from.isoformat(), "do": report.period_to.isoformat()}
                   if report.is_period else None),
        "vysledky": results.machine_readable(context["results"]),
        "nalezy": [
            {"pravidlo": f.rule_code, "verze_pravidla": f.rule_version,
             "zavaznost": f.severity, "text": f.text,
             "hodnoty": {k: v for k, v in (f.values or {}).items() if not k.startswith("_")}}
            for f in context["findings"]
        ],
        # souvislosti mezi metodikami: co se sešlo (metodika, test, ukazatel, hodnota, datum),
        # co z toho plyne, další krok a zdroje [n]
        "souvislosti": [
            {"pravidlo": c["pravidlo"], "verze_pravidla": c["verze"],
             "zavaznost": c["zavaznost"], "genetika": c["genetika"],
             "co_se_seslo": [{k: p.get(k, "") for k in ("metodika", "test", "co", "hodnota",
                                                         "datum")} for p in c["casti"]],
             "co_z_toho_plyne": c["text"], "dalsi_krok": c["doporuceni"],
             **({"doporuceni_nevydano": c["duvod_potlaceni"]} if c.get("potlaceno") else {}),
             "zdroje": c["zdroje"]}
            for c in context.get("connections") or []
        ],
        "potlacene_nalezy": [
            {"pravidlo": f.rule_code, "text": f.text, "duvod": f.suppressed_reason}
            for f in context["suppressed"]
        ],
        "citace": [
            {"cislo": c["number"], **cite(c), "populace_odpovida": c["population_matches"]}
            for c in context["citations"]
        ],
        "doporuceni": context["recommendations"],
        # co výsledky znamenají pro sport (jen když zpráva tu část má)
        "profil_sportu": _profile_data(context),
        # prahy a tréninkové zóny ze zátěžového testu (jen den s testem se zónami)
        "treninkove_zony": _zones_data(report, context),
        # úpravy diagnostika jen v této zprávě: co, původní a nové znění, důvod, kdo a kdy
        "upravy": adjust.machine_readable(report),
        # skladba zprávy: bloky v pořadí, u skrytých povinných částí i kde je někdo skryl
        "skladba": ([{"blok": e["blok"], "zapnuto": e["zap"], "volby": e["volby"],
                      **({"duvod_skryti": e["duvod"]} if not e["zap"] and e["duvod"] else {})}
                     for e in blocks.composition_of(report)]
                    if not report.is_genetic else None),
        "dolozka": report.disclaimer,
    }


@transaction.atomic
def deliver(report, *, recipient, channel, user, note="") -> ReportDelivery:
    """
    Předání poskytovateli zdravotních služeb.

    Bez platného souhlasu se zpráva nepředá. Je to jediné místo, kde data
    opouštějí FTVS, takže se tady kontroluje, ne až někde v šabloně.
    """
    if report.status != Report.Status.RELEASED:
        raise ReportError("Předat lze jen vydanou zprávu.")

    if not Consent.has(report.subject, Consent.Scope.REPORT_HANDOVER):
        raise ReportError(
            f"Klient {report.subject.code} nemá platný souhlas s předáním "
            f"zprávy poskytovateli zdravotních služeb. Zpráva se nepředá."
        )

    return ReportDelivery.objects.create(
        report=report, recipient=recipient, channel=channel,
        delivered_at=timezone.now(), delivered_by=user,
        consent_verified=True, note=note,
    )


def save_edits(report, *, summary: str, custom_note: str,
               show_name: bool | None = None) -> list[str]:
    """
    Úpravy textu diagnostikem. Vrací čísla, která v textu nemají oporu
    v datech – jako upozornění. Člověka neblokujeme: může opravit překlep
    modelu nebo doplnit údaj, který aplikace nezná; za text odpovídá on.

    ``show_name`` (jméno klienta ve zprávě) se mění jen, když je dáno –
    pohled ho předává jen od uživatelů, kteří jméno smějí vidět.
    """
    if not report.is_editable:
        raise ReportError("Vydanou zprávu nelze upravit – vytvořte novou verzi.")

    summary = summary.replace("\r\n", "\n").strip()
    custom_note = custom_note.replace("\r\n", "\n").strip()
    if not report.summary_generated:          # zprávy z doby před touto funkcí
        report.summary_generated = report.summary
    reviewed = (summary != report.summary.strip() and report.summary_skladba
                and not report.is_genetic)
    report.summary = summary
    report.summary_edited = summary != report.summary_generated.strip()
    report.custom_note = custom_note
    report.note_pending_review = False
    fields = ["summary", "summary_generated", "summary_edited", "custom_note",
              "note_pending_review"]
    if reviewed:
        # metodik souhrn po změně skladby nebo dat přepsal sám – upozornění zmizí
        report.summary_skladba = blocks.facts_signature(blocks.composition_of(report),
                                                        blocks.report_kind(report))
        fields.append("summary_skladba")
        if report.summary_facts:
            report.summary_facts = current_facts_fingerprint(report)
            fields.append("summary_facts")
    if show_name is not None:
        report.show_name = bool(show_name)
        fields.append("show_name")
    report.save(update_fields=fields)
    return narrative.unsupported_numbers(report, summary)


def suggest_recommendations(report) -> narrative.RecommendationDraft:
    """
    Návrh doporučení od modelu – jen nabídka k zaškrtnutí (apps.reports.advice). Do zprávy se
    dostane, až když si ho diagnostik vybere.
    """
    from . import llm

    if not report.is_editable:
        raise ReportError("Vydanou zprávu nelze upravit – vytvořte novou verzi.")
    if report.is_genetic:
        raise ReportError("Doporučení v genetické zprávě jsou jen ze schválených karet; "
                          "vlastní komentář napište ručně.")
    if not llm.is_enabled():
        raise ReportError("Jazykový model není zapnutý (LLM_ENABLED).")
    try:
        draft = narrative.draft_recommendations(report)
    except llm.LLMError as exc:
        raise ReportError(str(exc)) from exc

    from . import advice

    report.advice_offer = {"model": draft.model, "texty": advice.from_model(draft.text)}
    report.save(update_fields=["advice_offer", "updated_at"])
    return draft


def supersede(report, *, user) -> Report:
    """Oprava vydané zprávy = nová verze, ne přepis té staré."""
    if report.is_genetic:
        from apps.genetics import report as genetics_report

        if report.genetic_sample is None:
            raise ReportError("Zpráva už nemá genetický vzorek – novou verzi nelze sestavit.")
        return genetics_report.build_draft(report.genetic_sample, user=user,
                                           audience=report.audience, supersedes=report)
    if report.is_period:
        from . import period

        return period.build_draft(report.subject, date_from=report.period_from,
                                  date_to=report.period_to, user=user,
                                  audience=report.audience, supersedes=report)
    if report.session is None:
        raise ReportError("Zprávu bez testovacího dne nelze přegenerovat.")
    return build_draft(report.session, user=user, supersedes=report)


# ---------------------------------------------------------------------------
# Zpětná vazba a porovnání modelů
# ---------------------------------------------------------------------------

def rate(report, *, rating: str, note: str = "") -> None:
    if rating not in Report.Rating.values and rating != "":
        raise ReportError("Neznámé hodnocení.")
    report.ai_rating = rating
    report.ai_rating_note = note.strip()[:300]
    report.save(update_fields=["ai_rating", "ai_rating_note"])


def set_flags(report, *, example: bool | None = None, test_set: bool | None = None) -> None:
    """Vzorová zpráva a zkušební sada – jen u vydaných zpráv (text už zkontroloval člověk)."""
    if report.status in (Report.Status.DRAFT, Report.Status.WITHDRAWN) and (example or test_set):
        raise ReportError("Jako vzor nebo do zkušební sady lze dát jen vydanou zprávu "
                          "(ne koncept ani zprávu staženou z oběhu).")
    fields = []
    if example is not None:
        report.is_example = example
        fields.append("is_example")
    if test_set is not None:
        report.in_test_set = test_set
        fields.append("in_test_set")
    report.save(update_fields=fields)


def try_model(report, *, model: str | None, user) -> ModelTrial:
    """
    Zkušební text pro zprávu ze zkušební sady – jiným modelem nebo s novými
    pokyny. Nic ve zprávě nemění; vzorem pro sebe sama zpráva není.
    """
    from . import llm

    if report.session is None:
        raise ReportError("Zpráva nemá testovací den.")
    session = report.session
    findings, facts = narrative.report_facts(report)
    trial = ModelTrial(report=report, model=model or "", audience=report.audience,
                       created_by=user)
    try:
        draft = narrative.generate(session, findings, facts, model=model or None,
                                   exclude_report=report)
    except llm.LLMError as exc:
        trial.error = str(exc)[:300]
        trial.model = trial.model or "(výchozí)"
    else:
        trial.model, trial.text = draft.model, draft.text
        trial.seconds = draft.seconds
        trial.problems = draft.problems + [f"nepřípustný výrok „{hit}“"
                                           for hit in draft.forbidden]
    trial.save()
    return trial


def quality_stats(organization) -> dict:
    """Jak si model vede: hodnocení, kolik textu se přepisuje, odmítnuté texty."""
    from collections import Counter, defaultdict

    reports = list(Report.objects.filter(organization=organization)
                   .exclude(llm_model="").order_by("-created_at")[:500])
    by_model = defaultdict(lambda: {"zprav": 0, "prepis": [], "hodnoceni": Counter()})
    rejected = unavailable = total = 0
    for r in reports:
        if r.ai_rating and r.written_by_model:
            by_model[r.llm_model]["hodnoceni"][r.ai_rating] += 1
        if r.readers and r.audience != r.readers[0]:
            continue                    # týž text vydaný dalšímu čtenáři se nepočítá znovu
        total += 1
        if not r.written_by_model:
            rejected += "odmítnut" in r.generation_note
            unavailable += "nepoužil" in r.generation_note
            continue
        row = by_model[r.llm_model]
        row["zprav"] += 1
        if r.status != Report.Status.DRAFT and (share := r.rewrite_share) is not None:
            row["prepis"].append(share)
    rows = []
    for model, row in sorted(by_model.items()):
        rows.append({
            "model": model, "zprav": row["zprav"],
            "prepis_pct": (round(100 * sum(row["prepis"]) / len(row["prepis"]))
                           if row["prepis"] else None),
            "hodnoceni": [(row["hodnoceni"].get(v, 0), label)
                          for v, label in Report.Rating.choices],
        })
    notes = [r for r in reports if r.ai_rating_note][:15]
    return {"rows": rows, "odmitnuto": rejected, "nedostupny": unavailable,
            "celkem": total, "poznamky": notes}
