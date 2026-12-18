"""
Text zprávy – třetí vrstva doporučení.

Rozdělení rolí:

* **pravidla** (apps.rules) vyrobí nálezy a VŠECHNA čísla
* **evidence** (apps.rules.evidence) k nim přiloží citace
* **tahle vrstva** z toho složí souvislý text

Výchozí implementace skládá text ze šablon nálezů – je deterministická
a nepotřebuje nic vnějšího. Jazykový model se dá připojit na stejné
rozhraní (``compose``), ale platí pro něj tvrdé pravidlo: **nesmí počítat
ani přidat číslo, které nedostal**. Proto je tu ``verify_numbers`` – po
generování se text strojově zkontroluje proti hodnotám z nálezů.

Před připojením modelu ověřte, co smíte posílat ven: sportovci v datech
vystupují pod pseudonymem, ale zdravotní údaje to jsou pořád.
"""

import json
import logging
import re
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# Čísla v českém i strojovém zápisu: 12, 12,5, 12.5, -3,2, +0,9.
# Číslo nesmí navazovat na písmeno ani na spojovník po písmenu – „FTVS-0007“
# je kód, ne záporná sedmička, a „VO2max“ není dvojka.
NUMBER = re.compile(r"(?<![\w-])[-−+]?\d+(?:[.,]\d+)?")

# Čísla, která smí v textu být vždycky – roky, pořadová čísla, procenta
# prahů se do povolených hodnot doplňují z nálezů.
ALWAYS_ALLOWED = {0, 1, 2, 3, 100}


def plural(count: int, one: str, few: str, many: str) -> str:
    """České skloňování po číslovce: 1 zdroj, 2 zdroje, 5 zdrojů."""
    if count == 1:
        return one
    if 2 <= count <= 4:
        return few
    return many


def compose(session, findings, citations, facts: dict | None = None) -> str:
    """
    Souvislý text ze strukturovaných nálezů a klíčových výsledků – bez
    jazykového modelu. Doporučení v něm nejsou: zpráva je má ve vlastní části.
    """
    from . import souvislosti

    if facts is None:
        from . import facts as facts_module
        facts = facts_module.build(session, findings, citations)

    regular, linked = souvislosti.split(findings)
    active = [f for f in regular if not f.suppressed]
    suppressed = [f for f in findings if f.suppressed]

    parts = []
    if not active and not suppressed and not linked:
        parts.append(
            "Ve výsledcích testování nebyl nalezen žádný stav, který by podle "
            "platných pravidel vyžadoval doporučení."
        )
    elif active:
        parts.append("Zjištěné nálezy:\n" + "\n".join(f"• {f.text}" for f in active))
    # souvislosti mezi metodikami – jen když jsou ve zprávě (fakta bez skrytého bloku)
    if connections := facts.get("souvislosti"):
        parts.append("Souvislosti mezi metodikami (podrobně v samostatné části zprávy):\n"
                     + "\n".join(f"• {c['co_z_toho_plyne']}" for c in connections))

    # Souhrn vypíše jen skutečné změny; ostatní klíčové ukazatele shrne
    # jménem (bez počtu – číslo, které není ve faktech, by kontrola odmítla).
    klicove = facts.get("klicove_metriky", [])
    skutecne = [m for m in klicove if "přesahující chybu" in m.get("zmena_posouzeni", "")]
    if skutecne:
        parts.append("Změny proti minulému měření, které přesahují chybu měření:\n"
                     + "\n".join(_metric_line(m) for m in skutecne))
    if v_chybe := _names(m for m in klicove if "v pásmu chyby" in m.get("zmena_posouzeni", "")):
        parts.append(f"{'U ostatních' if skutecne else 'U'} klíčových ukazatelů "
                     f"({v_chybe}) je změna v pásmu chyby měření.")
    if bez_mdc := _names(m for m in klicove if "nelze posoudit" in m.get("zmena_posouzeni", "")):
        parts.append("Změnu zatím nelze posoudit, protože laboratoř u ukazatele nemá určenou "
                     f"chybu měření: {bez_mdc}.")
    if jen := [m for m in klicove if m.get("zmena_posouzeni", "").startswith("jen změna")]:
        parts.append("Změny proti minulému měření:\n"
                     + "\n".join(_metric_line(m, judged=False) for m in jen))
    if nove := _names(m for m in klicove if "zmena" not in m):
        parts.append(f"Poprvé měřeno: {nove}.")

    # dlouhodobě: proti výchozímu měření, od začátku sezóny, nové osobní maximum, cíle
    if vychozi := [m for m in klicove if isinstance(m.get("proti_vychozimu_mereni"), dict)]:
        b = vychozi[0]["proti_vychozimu_mereni"]
        parts.append(f"Proti výchozímu měření {b['vychozi_mereni']}"
                     + (f" ({b['popis']})" if b.get("popis") else "") + ":\n"
                     + "\n".join(_baseline_line(m) for m in vychozi))
    if sezona := [m for m in klicove if isinstance(m.get("od_zacatku_sezony"), dict)]:
        parts.append("Od začátku sezóny:\n" + "\n".join(_season_line(m) for m in sezona))
    nova = [m for m in klicove if str(m.get("osobni_maximum", {}).get("stav", "")).startswith("nov")]
    if nova:
        rekordy = all(m["osobni_maximum"]["stav"].startswith("nový") for m in nova)
        parts.append(f"{'Nový osobní rekord' if rekordy else 'Nové osobní maximum'}: {_names(nova)}.")
    if cile := facts.get("cile"):
        parts.append("Cíle:\n" + "\n".join(_goal_line(c) for c in cile))
    if minule := facts.get("doporuceni_z_minula"):
        parts.append(f"Doporučení z minulé zprávy {minule[0]['zprava']} ({minule[0]['vydano']}) "
                     "a jejich plnění:\n" + "\n".join(
                         f"• {m['text']} – {m['plneni']}"
                         + (f" ({m['poznamka']})" if m.get("poznamka") else "") for m in minule))

    if over := [a for a in facts.get("asymetrie", []) if a["nad_prahem"]]:
        prah = over[0]["prah_procent"]
        parts.append(
            f"Stranový rozdíl nad {prah} %:\n" + "\n".join(
                f"• {a['metrika']}{' (' + a['upresneni'] + ')' if a['upresneni'] else ''}: "
                f"{_cz(a['rozdil_procent'])} %, vyšší hodnota {a['vyssi_hodnota']}"
                for a in over)
        )

    if suppressed:
        parts.append(
            "Následující nálezy nevedly k doporučení kvůli zdravotnímu omezení:\n"
            + "\n".join(f"• {f.text} ({f.suppressed_reason})" for f in suppressed)
        )

    if facts.get("profil_sportu"):
        parts.append("Co výsledky znamenají pro sport – silné stránky, rezervy a priority na další "
                     "období – je v samostatné části zprávy.")
    parts.append("Úplné výsledky všech testů jsou v tabulkách níže.")

    # doporučení z faktů: bez skrytých (úpravy zprávy) a jen když část Doporučení ve zprávě je
    if facts.get("doporuceni_z_pravidel"):
        parts.append("Doporučení jsou uvedena v samostatné části zprávy.")

    # Články k tématům jsou podklad pro model; šablona cituje jen ty k nálezům – a jen
    # ve zprávě pro lékaře (sportovec a trenér zdroje ve zprávě nemají).
    citations = [c for c in citations if c.get("kind", "pravidlo") == "pravidlo"]
    if citations and str(facts.get("ctenar", "")).startswith("lékař"):
        pocet = len(citations)
        parts.append(
            f"Doporučení se opírají o {pocet} "
            f"{plural(pocet, 'citovaný zdroj', 'citované zdroje', 'citovaných zdrojů')} "
            f"{'uvedený' if pocet == 1 else 'uvedené'} v závěru zprávy."
        )
    return "\n\n".join(parts)


def _cz(value) -> str:
    """Číslo z faktů tak, jak tam je – jen s desetinnou čárkou."""
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return text.replace(".", ",").replace("-", "−")


def _names(metrics) -> str:
    """Názvy metrik bez opakování (jedna metrika má často víc kombinací)."""
    seen = []
    for m in metrics:
        if m["metrika"] not in seen:
            seen.append(m["metrika"])
    return ", ".join(_lower_first(name) for name in seen)


def _lower_first(name: str) -> str:
    """
    „Výška výskoku“ → „výška výskoku“, ale „Dynamic Strength Index“, „RSI“ a zkratky
    s velkým písmenem uvnitř („VO2max“) zůstanou.
    """
    words = name.split()
    if not words or any(c.isupper() for c in words[0][1:]) or (
            len(words) > 1 and words[1][:1].isupper()):
        return name
    return name[0].lower() + name[1:]


def _metric_line(m: dict, *, judged: bool = True) -> str:
    unit = f" {m['jednotka']}" if m["jednotka"] and m["jednotka"] != "-" else ""
    name = m["metrika"] + (f" ({m['upresneni']})" if m["upresneni"] else "")
    zmena = m["zmena"]
    sign = "+" if zmena > 0 else ""
    return (f"• {name}: {_cz(m['hodnota'])}{unit}; minule {_cz(m['predchozi_hodnota'])}{unit}, "
            f"změna {sign}{_cz(zmena)}{unit}" + (f" – {m['zmena_posouzeni']}" if judged else ""))


def _season_line(m: dict) -> str:
    unit = f" {m['jednotka']}" if m["jednotka"] and m["jednotka"] != "-" else ""
    name = m["metrika"] + (f" ({m['upresneni']})" if m["upresneni"] else "")
    c = m["od_zacatku_sezony"]
    sign = "+" if c["zmena"] > 0 else ""
    return (f"• {name}: {sign}{_cz(c['zmena'])}{unit} od prvního měření v sezóně "
            f"{c['prvni_mereni']} ({_cz(c['hodnota'])}{unit}) – {c['posouzeni']}")


def _baseline_line(m: dict) -> str:
    unit = f" {m['jednotka']}" if m["jednotka"] and m["jednotka"] != "-" else ""
    name = m["metrika"] + (f" ({m['upresneni']})" if m["upresneni"] else "")
    b = m["proti_vychozimu_mereni"]
    sign = "+" if b["zmena"] > 0 else ""
    pct = (f" ({'+' if b['procent'] > 0 else ''}{_cz(b['procent'])} %)"
           if b.get("procent") not in (None, 0) else "")
    return (f"• {name}: {sign}{_cz(b['zmena'])}{unit}{pct}, výchozí hodnota "
            f"{_cz(b['hodnota'])}{unit} – {b['posouzeni']}")


def _goal_line(c: dict) -> str:
    unit = f" {c['jednotka']}" if c["jednotka"] and c["jednotka"] != "-" else ""
    due = f", do {c['do']}" if c.get("do") else ""
    if c["posouzeni"] == "splněno":
        when = f" {c['splneno']}" if c.get("splneno") else ""
        return (f"• {c['metrika']}: cíl {_cz(c['cil'])}{unit} splněn{when} "
                f"(aktuálně {_cz(c['aktualni'])}{unit})")
    return (f"• {c['metrika']}: cíl {_cz(c['cil'])}{unit}{due}, aktuálně {_cz(c['aktualni'])}{unit}, "
            f"zbývá {_cz(c['zbyva'])}{unit} – {c['posouzeni']}")


def recommendations(findings, adjustments=None) -> list[str]:
    """
    Doporučení z pravidel, bez opakování a bez potlačených nálezů – s úpravami
    zprávy (skrytá a přeformulovaná doporučení, Report.adjustments).
    """
    from . import adjust

    return [item["text"] for item in adjust.recommendation_items(findings, adjustments)]


def _numbers_in(obj, into: set) -> None:
    """Posbírá čísla z libovolně vnořených dat – i z textů v nich."""
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        into.add(round(float(obj), 4))
    elif isinstance(obj, str):
        for raw in NUMBER.findall(obj):
            into.add(round(abs(float(raw.replace("−", "-").replace(",", "."))), 4))
    elif isinstance(obj, dict):
        for value in obj.values():
            _numbers_in(value, into)
    elif isinstance(obj, (list, tuple)):
        for value in obj:
            _numbers_in(value, into)


def allowed_numbers(findings, facts: dict | None = None) -> set:
    """Čísla, která smí text obsahovat: všechno, co vyrobila pravidla a analytika."""
    allowed = set(ALWAYS_ALLOWED)
    for finding in findings:
        _numbers_in(finding.values, allowed)
        _numbers_in(finding.text, allowed)
    if facts is not None:
        _numbers_in(facts, allowed)
    return allowed


def verify_numbers(text: str, findings, facts: dict | None = None) -> list[str]:
    """
    Zkontroluje, že text neobsahuje čísla, která nepocházejí z dat.

    Pojistka pro text, který píše jazykový model. Vrací seznam nepodložených
    čísel – prázdný seznam znamená, že je text v pořádku.
    """
    return unsupported_in(text, allowed_numbers(findings, facts))


def unsupported_in(text: str, allowed: set) -> list[str]:
    """Čísla v textu, která v množině povolených čísel nejsou (viz allowed_numbers)."""
    problems = []
    for raw in NUMBER.findall(text or ""):
        value = float(raw.replace("−", "-").replace(",", "."))
        if round(value, 4) in allowed or round(abs(value), 4) in allowed:
            continue
        problems.append(raw)
    return problems


# ---------------------------------------------------------------------------
# Jazykový model
# ---------------------------------------------------------------------------

CITATION = re.compile(r"\s*\[\d+(?:\s*[,;–-]\s*\d+)*\]")


def without_citations(text: str) -> str:
    """Text bez odkazů na zdroje [1], [2, 3] – zpráva pro sportovce a trenéra je nemá."""
    return re.sub(r"[ \t]+([.,;:])", r"\1", CITATION.sub("", text or ""))


@dataclass
class Composition:
    text: str
    source: str                # název modelu, nebo "šablona"
    note: str = ""             # proč se model nepoužil, pokud se nepoužil
    facts: dict | None = None  # co model dostal – stejná data platí pro kontrolu čísel


@dataclass
class Draft:
    """Jeden pokus modelu o text – i neúspěšný (kvůli porovnání modelů)."""

    text: str
    model: str
    seconds: float
    problems: list[str]
    attempts: int
    # nepřípustné výroky (jen zpráva se souvislostí s genetikou – stejně jako genetická zpráva)
    forbidden: list[str] = field(default_factory=list)


def generate(session, findings, facts, *, audience, model=None, exclude_report=None,
             system=None) -> Draft:
    """
    Text od modelu pro danou variantu zprávy. Když napíše číslo, které
    ve faktech není, dostane jednu šanci text opravit. Výjimku LLMError
    nechává projít – co s ní, rozhodne volající. ``system`` nahradí pokyny
    (souhrn za období nemá testovací den).
    """
    from . import llm, prompts

    messages = [
        {"role": "system", "content": system or prompts.system_prompt(
            session, audience, exclude_report=exclude_report)},
        {"role": "user", "content":
            "Fakta z testování:\n\n" + json.dumps(facts, ensure_ascii=False, indent=2)},
    ]
    from . import souvislosti

    seconds = 0.0
    for attempt in (1, 2):
        reply = llm.chat(messages, model=model)
        seconds += reply.seconds
        if not prompts.cites_sources(audience):
            # kdyby model přesto odkázal na zdroj číslem, ve zprávě by vedlo nikam
            reply.text = without_citations(reply.text)
        problems = verify_numbers(reply.text, findings, facts)
        # souvislost s genetikou: žádný nepřípustný výrok (stejná kontrola jako genetická zpráva)
        forbidden = souvislosti.forbidden(findings, reply.text)
        if not (problems or forbidden) or attempt == 2:
            return Draft(text=reply.text, model=reply.model, seconds=seconds,
                         problems=problems, attempts=attempt, forbidden=forbidden)
        logger.warning("Model %s napsal čísla bez opory v datech: %s, nepřípustné výroky: %s "
                       "(pokus %s).", reply.model, problems, forbidden, attempt)
        # Malé modely občas něco dopočítají; napodruhé to obvykle opraví.
        fixes = []
        if problems:
            fixes.append(f"Text obsahuje čísla, která ve faktech nejsou: {', '.join(problems)}. "
                         "Použij jen čísla, která jsou ve faktech, přesně jak tam jsou. "
                         "Nic nepočítej.")
        if forbidden:
            fixes.append("Text obsahuje nepřípustný výrok o genetice: „"
                         + "“, „".join(forbidden) + "“. Tento výrok ani jeho obdobu nepoužij; "
                         "měření má přednost před genotypem.")
        messages = messages + [
            {"role": "assistant", "content": reply.text},
            {"role": "user", "content": " ".join(fixes) + " Napiš text znovu."},
        ]
    raise AssertionError("nedosažitelné")


def compose_report(session, findings, citations, *, audience=None, model=None,
                   composition=None, adjustments=None) -> Composition:
    """
    Text zprávy. Když je model zapnutý, napíše ho model; když selže nebo
    napíše číslo, které nemá oporu v datech, použije se šablona a do
    poznámky se zapíše proč. Zpráva tedy vznikne vždycky – a nikdy
    s číslem, které si model vymyslel.
    """
    from . import facts as facts_module
    from . import llm
    from .models import Audience

    audience = audience or Audience.COACH
    facts = facts_module.build(session, findings, citations, audience=audience,
                               composition=composition, adjustments=adjustments)
    fallback = compose(session, findings, citations, facts)
    if not llm.is_enabled():
        return Composition(text=fallback, source="šablona", facts=facts)

    try:
        draft = generate(session, findings, facts, audience=audience, model=model)
    except llm.LLMError as exc:
        logger.warning("Model se pro %s nepoužil: %s", session.subject.code, exc)
        return Composition(text=fallback, source="šablona", facts=facts,
                           note=f"Jazykový model se nepoužil: {exc}")
    if not draft.problems and not draft.forbidden:
        return Composition(
            text=draft.text, source=draft.model, facts=facts,
            note=(f"Text sestavil model {draft.model} za {draft.seconds:.0f} s"
                  + (" (na druhý pokus)." if draft.attempts == 2 else ".")),
        )
    if draft.forbidden:
        reason = "obsahoval nepřípustný výrok o genetice („" + "“, „".join(draft.forbidden) + "“)"
    else:
        reason = f"obsahoval čísla, která v datech nejsou ({', '.join(draft.problems[:5])})"
    return Composition(
        text=fallback, source="šablona", facts=facts,
        note=f"Text od modelu {draft.model} byl odmítnut: {reason}. Použita šablona.",
    )


# ---------------------------------------------------------------------------
# Návrh doporučení pro diagnostika
# ---------------------------------------------------------------------------

# Pokyny jsou v prompts: pevná pravidla + upravitelné „co a jak navrhovat“
# (AI zprávy → Pokyny pro model).


@dataclass
class RecommendationDraft:
    text: str
    model: str
    seconds: float
    unverified_numbers: list[str]


def draft_recommendations(report) -> RecommendationDraft:
    """
    Návrh doporučení od modelu. Není to text zprávy: jde do komentáře
    diagnostika a zpráva se nevydá, dokud ho člověk neprojde a neuloží.

    Čísla se tu neodmítají – dávkování (3× týdně, 6 týdnů) v datech být
    nemůže. Místo toho se vypíšou, aby je diagnostik ověřil.
    """
    from . import llm, prompts

    findings, facts = report_facts(report)
    reply = llm.chat([
        {"role": "system", "content":
            prompts.recommendation_prompt(report.organization, report.audience)},
        {"role": "user", "content":
            "Fakta z testování:\n\n" + json.dumps(facts, ensure_ascii=False, indent=2)},
    ])
    text = reply.text if prompts.cites_sources(report.audience) else without_citations(reply.text)
    return RecommendationDraft(
        text=text.strip(), model=reply.model, seconds=reply.seconds,
        unverified_numbers=verify_numbers(text, findings, facts),
    )


def unsupported_numbers(report, text: str) -> list[str]:
    """Čísla v textu, která nejsou ve výsledcích – pro upozornění, ne zákaz."""
    if report.session is None:
        return []
    findings, facts = report_facts(report)
    return verify_numbers(text, findings, facts)


def _session_report_facts(report):
    """
    Nálezy a fakta zprávy – s články v pořadí, jaké dostal model u konceptu,
    a s úpravami zprávy (skryté a přeformulované nálezy, skryté ukazatele).
    """
    from . import adjust
    from . import facts as facts_module

    findings, citations = adjust.findings_and_citations(report)
    return findings, facts_module.build(report.session, findings, citations,
                                        audience=report.audience,
                                        composition=report.composition,
                                        adjustments=report.adjustments)


def report_facts(report):
    """Nálezy a fakta zprávy pro kontrolu čísel – u souhrnu za období fakta z období."""
    if report.is_period:
        from . import period

        return [], period.facts(report)
    return _session_report_facts(report)
