"""
Komu zpráva půjde – jedna práce pro všechny čtenáře (docs/zpravy.md).

Koncept je jeden: diagnostik napíše, co je hlavní a co má klient dělat, a zaškrtne čtenáře.
Při vydání dostane každý svou zprávu (vlastní číslo, vlastní podoba, vlastní PDF):

- **klient** krátkou: to hlavní, co s tím, klíčové výsledky ve větách,
- **trenér** totéž a tabulku hodnot; předvybraný je, když s ním klient výsledky sdílí,
- **lékař** podrobnou se všemi tabulkami; jen se souhlasem klienta s předáním zprávy.

Text je společný, a proto v něm nesmí být genetika – trenér ji nevidí. Souvislost
s genetikou mají klient a lékař ve vlastní části zprávy.
"""

from __future__ import annotations

import re

from django.db import transaction

from apps.subjects.models import Consent, Sharing

from . import adjust, blocks
from .models import Audience, Report

ORDER = (Audience.ATHLETE, Audience.COACH, Audience.CLINICIAN)
DETAILED = "podrobná podoba"
# co mají zprávy pro jednotlivé čtenáře společné
SHARED = ("organization", "subject", "session", "kind", "period_from", "period_to", "show_name",
          "summary", "summary_generated", "summary_edited", "custom_note", "advice",
          "adjustments", "conclusion", "literature", "llm_model", "generation_note",
          "note_ai_model", "rules_version", "input_fingerprint", "disclaimer", "auto_created",
          "summary_skladba", "summary_facts")
GENETICS = re.compile(r"(?i)\b(genet|genotyp|genom|dna\b|gen(u|y|ů|em|ech|ům)?\b|alel)")


# --- kdo připadá v úvahu -------------------------------------------------------------------

def coaches(subject) -> list[str]:
    """Trenéři, se kterými klient výsledky právě sdílí."""
    return [s.coach.get_full_name() or s.coach.get_username()
            for s in (Sharing.objects.filter(subject=subject, status=Sharing.Status.ACTIVE,
                                             coach__is_active=True)
                      .select_related("coach").order_by("pk"))]


def may_doctor(subject) -> bool:
    return Consent.has(subject, Consent.Scope.REPORT_HANDOVER)


def default(report) -> list[str]:
    """
    Bez výběru: klient, a když sdílí výsledky s trenérem, i trenér. Koncept z doby, kdy se
    psalo pro každého zvlášť, jde i svému čtenáři; kdo už z toho dne zprávu má, novou nedostane.
    """
    out = [Audience.ATHLETE.value] + ([Audience.COACH.value] if coaches(report.subject) else [])
    if report.audience != Audience.ATHLETE:
        out = [report.audience] + [a for a in out if a != report.audience
                                   and valid_for(report, a) is None]
    return clean(out)


def chosen(report) -> list[str]:
    """Komu koncept půjde – uložený výběr, nebo výchozí; v pořadí klient, trenér, lékař."""
    wanted = report.readers or default(report)
    return [a.value for a in ORDER if a.value in wanted]


def clean(values) -> list[str]:
    return [a.value for a in ORDER if a.value in set(values)]


def options(report) -> list[dict]:
    """Zaškrtávací políčka „Komu zpráva půjde“ s tím, co čtenář dostane a co případně chybí."""
    from apps.subjects.accounts import accounts_of

    subject, on = report.subject, chosen(report)
    names, doctor = coaches(subject), may_doctor(subject)
    accounts = accounts_of(subject)
    has_account = bool(accounts["athlete"] or accounts["guardians"])
    period = report.is_period
    detailed = is_detailed(report)
    short = "stejně podrobná jako dosud" if detailed else (
        "co se za období změnilo" if period else "1 až 2 strany")
    return [
        {"value": Audience.ATHLETE.value, "label": "Klient", "on": Audience.ATHLETE in on,
         "note": f"{short}, uvidí ji ve svém účtu" if has_account else
                 f"{short}; účet v aplikaci zatím nemá, zprávu mu předáte vytištěnou",
         "blocked": ""},
        {"value": Audience.COACH.value, "label": "Trenér" + (f" {', '.join(names)}" if names else ""),
         "on": Audience.COACH in on,
         "note": ("totéž a tabulka hodnot navíc" if names else
                  "klient s žádným trenérem výsledky nesdílí, zprávu byste předali sami"),
         "blocked": ""},
        {"value": Audience.CLINICIAN.value, "label": "Lékař nebo fyzioterapeut",
         "on": doctor and Audience.CLINICIAN in on,
         "note": ("podrobná zpráva se všemi tabulkami, předání pak zapíšete" if doctor else
                  "podrobná zpráva se všemi tabulkami; chybí souhlas klienta s předáním"),
         "blocked": "" if doctor else "souhlas"},
    ]


# --- podoba zprávy pro čtenáře ----------------------------------------------------------------

def kind_of(report) -> str:
    return blocks.PERIOD if report.is_period else blocks.TESTING


def composition(report, audience: str) -> tuple[list[dict], str]:
    """Skladba pro čtenáře: upravená u konceptu, jinak podle šablony nebo výchozí."""
    if audience == report.audience and report.composition:
        return blocks.normalize(report.composition, kind_of(report)), report.composition_source
    own = (report.reader_compositions or {}).get(audience)
    if own:
        return blocks.normalize(own.get("skladba"), kind_of(report)), own.get("podle", "")
    return template_composition(report, audience)


def template_composition(report, audience: str) -> tuple[list[dict], str]:
    from apps.measurements import selection

    return blocks.composition_for(
        report.organization, kind_of(report), audience, report.subject.sport,
        products=selection.session_products(report.session) if report.session_id else ())


def title(report, audience: str) -> str:
    from . import period, services

    return (period.TITLES if report.is_period else services.TITLES)[audience]


def variant(report, audience: str) -> Report:
    """
    Zpráva pro jiného čtenáře téhož konceptu – neuložená kopie pro náhled a pro vydání.
    Pro hlavního čtenáře konceptu je to koncept sám.
    """
    if audience == report.audience or not report.is_editable or report.is_genetic:
        return report
    out = Report(**{name: getattr(report, name) for name in SHARED}, audience=audience,
                 title=title(report, audience), report_number=report.report_number,
                 created_at=report.created_at)
    out.composition, out.composition_source = composition(report, audience)
    # To hlavní, které někdo přepsal jen pro tohoto čtenáře
    if own := adjust.table(out.edits, adjust.HLAVNI).get("text"):
        out.summary, out.own_summary = own["text"], True
    return out


def own_texts(report) -> list[str]:
    """Čtenáři, kteří mají To hlavní napsané jinak než ostatní."""
    keys = adjust.table(report.adjustments, adjust.HLAVNI)
    return [a.value for a in ORDER if a.value != report.audience and f"text@{a.value}" in keys]


def is_detailed(report) -> bool:
    return report.composition_source.startswith(DETAILED)      # i s upravenými částmi


def set_detailed(report, on: bool, *, save: bool = True) -> bool:
    """
    Podrobná podoba (všechny tabulky a grafy) i pro klienta a trenéra. Vrací, zda se změnila.
    ``save=False`` jen pro náhled.
    """
    if on == is_detailed(report):
        return False
    others = dict(report.reader_compositions or {})
    for audience in (Audience.ATHLETE.value, Audience.COACH.value):
        others.pop(audience, None)
        if on and audience != report.audience:
            others[audience] = {"skladba": blocks.preset(kind_of(report), "vychozi"),
                                "podle": DETAILED}
    if on:
        report.composition = blocks.preset(kind_of(report), "vychozi")
        report.composition_source = DETAILED
    else:
        report.composition, report.composition_source = template_composition(report,
                                                                             report.audience)
    report.reader_compositions = others
    if save:
        report.save(update_fields=["composition", "composition_source", "reader_compositions",
                                   "updated_at"])
    return True


# --- tentýž den nebo období ---------------------------------------------------------------------

def same_source(report):
    """Zprávy z téhož testovacího dne (nebo za totéž období), pro kteréhokoli čtenáře."""
    qs = Report.objects.filter(kind=report.kind, subject=report.subject)
    if report.is_genetic:
        qs = qs.filter(genetic_sample=report.genetic_sample)
    elif report.is_period:
        qs = qs.filter(period_from=report.period_from, period_to=report.period_to)
    else:
        qs = qs.filter(session=report.session)
    return qs.exclude(pk=report.pk) if report.pk else qs


def valid_for(report, audience: str) -> Report | None:
    """Platná vydaná zpráva z téhož dne pro čtenáře – nové vydání ji nahradí."""
    return (same_source(report).filter(audience=audience, status=Report.Status.RELEASED)
            .order_by("-version", "-pk").first())


def other_drafts(report) -> list[Report]:
    """Další koncepty z téhož dne (z doby, kdy se pro každého čtenáře psalo zvlášť)."""
    return list(same_source(report).filter(status=Report.Status.DRAFT).order_by("pk"))


# --- vydání -------------------------------------------------------------------------------------

def problems(report, wanted: list[str]) -> list[str]:
    """Proč zprávu těmto čtenářům vydat nejde."""
    out = []
    if not wanted:
        out.append("Vyberte, komu zpráva půjde.")
    if Audience.CLINICIAN in wanted and not may_doctor(report.subject):
        out.append("Lékaři jde zprávu vydat jen se souhlasem klienta s předáním zprávy. Doplňte "
                   "ho na kartě klienta, nebo lékaře odškrtněte.")
    if Audience.COACH in wanted and (hits := genetics_in_text(report)):
        out.append(f"Text zmiňuje genetiku („{'“, „'.join(hits)}“) a četl by ho i trenér, který "
                   "genetiku nevidí. Upravte text, nebo trenéra odškrtněte.")
    return out


def genetics_in_text(report) -> list[str]:
    """Slova o genetice v tom, co by četl trenér – ve společném textu i v úpravách zprávy."""
    from . import edits

    own = adjust.table(report.adjustments, adjust.HLAVNI).get(f"text@{Audience.COACH}")
    text = "\n".join([own["text"] if own else report.summary, report.custom_note,
                      *(a["text"] for a in report.advice or []),
                      *edits.written_texts(report, Audience.COACH)])
    found = []
    for match in GENETICS.finditer(text):
        end = re.compile(r"\w*").match(text, match.end()).end()
        word = text[match.start():end]
        if word.lower() not in (w.lower() for w in found):
            found.append(word)
    return found[:3]


def _become(report, audience: str) -> None:
    """Koncept přejde na jiného hlavního čtenáře (klient odškrtnutý) i s jeho podobou."""
    new, source = composition(report, audience)
    others = dict(report.reader_compositions or {})
    others.pop(audience, None)
    others[report.audience] = {"skladba": report.composition,
                               "podle": report.composition_source}
    # má-li nový hlavní čtenář To hlavní po svém, je to teď text zprávy; ostatním zůstane jejich
    texts = dict(adjust.table(report.adjustments, adjust.HLAVNI))
    if own := texts.pop(f"text@{audience}", None):
        common = {**own, "text": report.summary}
        for other in Audience.values:
            if other != audience:
                texts.setdefault(f"text@{other}", {**common, "jen": other})
        report.summary = own["text"]
        report.adjustments = {**report.adjustments, adjust.HLAVNI: texts}
    report.audience, report.title = audience, title(report, audience)
    report.composition, report.composition_source = new, source
    report.reader_compositions = others


@transaction.atomic
def release(report, wanted, *, user) -> list[Report]:
    """
    Vydá koncept všem zaškrtnutým čtenářům najednou – buď všem, nebo nikomu. Vrací vydané
    zprávy v pořadí klient, trenér, lékař. Kdo už z téhož dne platnou zprávu má, dostane
    novou verzi (nikdy dvě různé platné zprávy z jednoho měření).
    """
    from . import services

    wanted = clean(wanted)
    if report.status != Report.Status.DRAFT:
        raise services.ReportError("Zpráva už je vydaná.")
    if found := problems(report, wanted):
        raise services.ReportError(" ".join(found))
    if wanted[0] != report.audience:
        _become(report, wanted[0])
    report.readers = wanted
    out = [report]
    for audience in wanted[1:]:
        out.append(variant(report, audience))
    old = other_drafts(report)
    for item in out:
        previous = valid_for(item, item.audience)
        if previous is not None and item.supersedes_id != previous.pk:
            item.supersedes, item.version = previous, previous.version + 1
        if item.pk is None:
            item.report_number = services.next_report_number(report.organization)
            item.readers = wanted
        item.save()
        services.release(item, user=user)
    for draft in old:
        services.delete_draft(draft, user=user, by_hand=False)
    return out
