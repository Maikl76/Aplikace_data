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

Před připojením modelu ověřte, co smíte posílat ven: klienti v datech
vystupují pod pseudonymem, ale zdravotní údaje to jsou pořád.
"""

import json
import logging
import re
from dataclasses import dataclass, field

from apps.core.cestina import maly_zacatek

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


MAX_LINES = 7                   # vět textu To hlavní – zbytek je ve výsledcích
MAX_FINDINGS = 3
MAX_NAMED = 5                   # ukazatelů v jedné větě
FIRST = "První měření: hodnoty slouží jako výchozí bod pro příště."
# ve faktech, když někdo ze zprávy vyřadil výsledek, kvůli kterému by obecná věta neplatila
NAMES_ONLY = "jak_psat_o_vysledcich"
NAMES_ONLY_TEXT = ("Výsledky jmenuj. Obecné věty o všech nebo o ostatních výsledcích (že se "
                   "nezměnily, že jde o první měření) nepiš.")


def compose(session, findings, citations, facts: dict | None = None) -> str:
    """
    To hlavní – pár krátkých vět ze strukturovaných nálezů a klíčových výsledků, bez
    jazykového modelu; řádek = věta. Text čte klient, trenér i lékař, proto je neutrální
    (nikoho neoslovuje). Doporučení ani tabulky v něm nejsou, ty má zpráva ve svých částech.
    """
    from . import souvislosti

    if facts is None:
        from . import facts as facts_module
        facts = facts_module.build(session, findings, citations)

    regular, _ = souvislosti.split(findings)
    active = [f for f in regular if not f.suppressed]
    serious = [f for f in active if f.severity in ("high", "medium")]
    lines = [_sentence(f.text) for f in (serious or active)[:MAX_FINDINGS]]
    lines += changes(facts.get("klicove_metriky") or [], names_only=NAMES_ONLY in facts)
    lines += _profile(facts.get("profil_sportu"))
    if over := [a for a in facts.get("asymetrie") or [] if a["nad_prahem"]]:
        # u ukazatele měřeného ve víc režimech a rychlostech stačí ten největší rozdíl
        largest = list({a["metrika"]: a for a in reversed(over)}.values())[::-1]
        dominant = {"L": "vlevo", "R": "vpravo"}.get(session.subject.dominant_side)
        names = "; ".join(
            f"{maly_zacatek(a['metrika'])}{', ' + a['upresneni'] if a['upresneni'] else ''} "
            f"{_cz(a['rozdil_procent'])} % (vyšší {a['vyssi_hodnota']}"
            f"{', dominantní strana' if a['vyssi_hodnota'] == dominant else ''})"
            for a in largest[:3])
        lines.append(f"Rozdíl mezi stranami nad {over[0]['prah_procent']} %: {names}.")
    lines += [goal_sentence(c) for c in (facts.get("cile") or [])[:2]]
    if not lines and NAMES_ONLY in facts:                # klíčové výsledky někdo vyřadil
        return f"Testování proběhlo {facts['datum_mereni']}."
    return "\n".join(lines[:MAX_LINES]) or "Naměřené hodnoty jsou níže."


def _sentence(text: str) -> str:
    text = " ".join((text or "").split())
    return text if not text or text[-1] in ".!?" else text + "."


def holds_for_all(shown: list[dict], removed: list[dict], verdict: str) -> bool:
    """
    Platí obecná věta („klíčové výsledky zůstaly na úrovni…“, „první měření“) i s výsledky,
    které někdo ze zprávy vyřadil? ``verdict`` = pod kterým klíčem fakta mají posouzení změny.
    """
    if not shown:
        return not removed                               # nic nezbylo, není o čem mluvit
    if any(m.get(verdict) for m in shown):
        return all("v pásmu chyby" in (m.get(verdict) or "v pásmu chyby") for m in removed)
    return not any(m.get(verdict) for m in removed)


def changes(metrics: list[dict], *, since: str = "proti minulému měření",
            level: str = "na úrovni minulého měření", names_only: bool = False) -> list[str]:
    """
    Skutečné změny, osobní maxima a zbytek jednou větou. ``since``/``level`` = s čím se
    srovnává (souhrn za období: od prvního k poslednímu měření). ``names_only`` = výsledky jen
    jmenovat, obecná věta o všech by po vyřazení některého neplatila (``holds_for_all``).
    """
    kinds: dict[str, list] = {"zlepšení": [], "zhoršení": [], "posun": [], "jen změna": []}
    same, unknown, new = [], [], []
    for m in metrics:
        verdict = m.get("zmena_posouzeni")
        if verdict is None:
            new.append(m)
            continue
        kind = next((k for k in kinds if verdict.startswith(k)), None)
        if kind == "jen změna" or (kind and "přesahující chybu" in verdict):
            kinds[kind].append(m)
        elif "v pásmu chyby" in verdict:
            same.append(m)
        else:
            unknown.append(m)
    lines = [f"{label} {since}: {_amounts(kinds[kind])}."
             for kind, label in (("zlepšení", "Zlepšení"), ("zhoršení", "Zhoršení"),
                                 ("posun", "Skutečná změna"), ("jen změna", "Změna"))
             if kinds[kind]]
    lines += _baseline(metrics)
    # nové maximum jen tehdy, když změna není v chybě měření – text nesmí tvrdit víc než karta
    best = [m for m in metrics if m not in same
            and str((m.get("osobni_maximum") or {}).get("stav", "")).startswith("nov")]
    if best:
        record = any(m["osobni_maximum"]["stav"].startswith("nový") for m in best)
        lines.append(f"{'Nový osobní rekord' if record else 'Nové osobní maximum'}: "
                     f"{_names(best)}.")
    told = {m["metrika"] for group in (*kinds.values(), best) for m in group}
    changed = bool(told)
    if same and not unknown and not names_only:
        lines.append(f"{'Ostatní klíčové' if changed else 'Klíčové'} výsledky zůstaly {level}.")
    elif same:
        lines.append(f"Bez skutečné změny {since}: {_names(same, told)}.")
    if new:
        lines.append(FIRST if len(new) == len(metrics) and not names_only
                     else f"Poprvé měřeno: {_names(new)}.")
    return lines


def _amounts(metrics: list[dict]) -> str:
    """„výška výskoku +3,2 cm; síla stisku ruky, levá +4,2 kg“ – obě strany až bez společné."""
    both = {m["metrika"] for m in metrics if not m["upresneni"]}
    shown = [m for m in metrics if not m["upresneni"] or m["metrika"] not in both]
    out = []
    for m in shown[:MAX_NAMED]:
        unit = f" {m['jednotka']}" if m["jednotka"] and m["jednotka"] != "-" else ""
        name = maly_zacatek(m["metrika"]) + (f", {m['upresneni']}" if m["upresneni"] else "")
        out.append(f"{name} {'+' if m['zmena'] > 0 else ''}{_cz(m['zmena'])}{unit}")
    if len(shown) > MAX_NAMED:
        out.append("další jsou ve výsledcích")
    return "; ".join(out)


def _baseline(metrics: list[dict]) -> list[str]:
    """Skutečné změny proti výchozímu měření (začátek studie, před soustředěním)."""
    real = [(m, b) for m in metrics
            if isinstance(b := m.get("proti_vychozimu_mereni"), dict)
            and "přesahující chybu" in b["posouzeni"]]
    if not real:
        return []
    first = real[0][1]
    note = f" ({first['popis']})" if first.get("popis") else ""
    return [f"Proti výchozímu měření {first['vychozi_mereni']}{note}: "
            + _amounts([{**m, "zmena": b["zmena"]} for m, b in real]) + "."]


def _profile(profile: dict | None) -> list[str]:
    """Silné stránky a rezervy vůči nárokům sportu – jen názvy schopností."""
    if not profile:
        return []
    groups = {"silná stránka": [], "rezerva": []}
    for row in profile.get("schopnosti") or []:
        if row.get("postaveni") in groups:
            groups[row["postaveni"]].append(maly_zacatek(row["schopnost"]))
    return [f"{label}: {', '.join(groups[key])}."
            for key, label in (("silná stránka", "Silné stránky"), ("rezerva", "Rezervy"))
            if groups[key]]


def goal_sentence(c: dict) -> str:
    unit = f" {c['jednotka']}" if c["jednotka"] and c["jednotka"] != "-" else ""
    name = maly_zacatek(c["metrika"])
    if c["posouzeni"] == "splněno":
        return f"Cíl splněn: {name} {_cz(c['cil'])}{unit}."
    due = f" do {c['do']}" if c.get("do") else ""
    return (f"Cíl {name} {_cz(c['cil'])}{unit}{due}: zbývá {_cz(c['zbyva'])}{unit}.")


def _cz(value) -> str:
    """Číslo z faktů tak, jak tam je – jen s desetinnou čárkou."""
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return text.replace(".", ",").replace("-", "−")


def _names(metrics, told=()) -> str:
    """
    Názvy metrik bez opakování (jedna metrika má často víc kombinací). U ukazatele, o kterém
    už text mluvil (``told``), i strana: levá se zlepšila, pravá zůstala stejná.
    """
    seen = []
    for m in metrics:
        name = m["metrika"]
        if name in told and m.get("upresneni"):
            name += f" ({m['upresneni']})"
        if name not in seen:
            seen.append(name)
    return ", ".join(maly_zacatek(name) for name in seen)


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
    """Text bez odkazů na zdroje [1], [2, 3] – zpráva pro klienta a trenéra je nemá."""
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


def generate(session, findings, facts, *, model=None, exclude_report=None, system=None) -> Draft:
    """
    Text od modelu – jeden pro všechny čtenáře zprávy. Když napíše číslo, které
    ve faktech není, dostane jednu šanci text opravit. Výjimku LLMError
    nechává projít – co s ní, rozhodne volající. ``system`` nahradí pokyny
    (souhrn za období nemá testovací den).
    """
    from . import llm, prompts

    messages = [
        {"role": "system", "content": system or prompts.system_prompt(
            session, exclude_report=exclude_report)},
        {"role": "user", "content":
            "Fakta z testování:\n\n" + json.dumps(facts, ensure_ascii=False, indent=2)},
    ]
    from . import souvislosti

    seconds = 0.0
    for attempt in (1, 2):
        reply = llm.chat(messages, model=model)
        seconds += reply.seconds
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


def compose_report(session, findings, citations, *, model=None, composition=None,
                   adjustments=None) -> Composition:
    """
    Text zprávy. Když je model zapnutý, napíše ho model; když selže nebo
    napíše číslo, které nemá oporu v datech, použije se šablona a do
    poznámky se zapíše proč. Zpráva tedy vznikne vždycky – a nikdy
    s číslem, které si model vymyslel.
    """
    from . import facts as facts_module
    from . import llm

    facts = facts_module.build(session, findings, citations, composition=composition,
                               adjustments=adjustments)
    fallback = compose(session, findings, citations, facts)
    if not llm.is_enabled():
        return Composition(text=fallback, source="šablona", facts=facts)

    try:
        draft = generate(session, findings, facts, model=model)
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
        note=f"Text od modelu {draft.model} byl odmítnut: {reason}. Použil se text z výsledků.",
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
        {"role": "system", "content": prompts.recommendation_prompt(report.organization)},
        {"role": "user", "content":
            "Fakta z testování:\n\n" + json.dumps(facts, ensure_ascii=False, indent=2)},
    ])
    text = without_citations(reply.text)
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

    # stejné nálezy, z jakých vznikl text: bez souvislostí s genetikou (čte ho i trenér)
    findings, citations = adjust.text_findings(report)
    return findings, facts_module.build(report.session, findings, citations,
                                        composition=report.composition,
                                        adjustments=report.common_edits)


def report_facts(report):
    """Nálezy a fakta zprávy pro kontrolu čísel – u souhrnu za období fakta z období."""
    if report.is_period:
        from . import period

        return [], period.facts(report)
    return _session_report_facts(report)
