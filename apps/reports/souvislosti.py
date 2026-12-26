"""
Souvislosti mezi metodikami ve zprávě z testování (rozhodnutí 12/2026).

Nález pravidla, které spojuje víc metodik (apps.rules.souvislosti), nese v hodnotách
příznak ``_souvislost`` a „co se sešlo“ (``_casti``: metodika, test, ukazatel, hodnota,
datum). Ve zprávě má vlastní kapitolu – co se sešlo, co z toho plyne (text nálezu),
další krok (doporučení pravidla) a zdroje (články pravidla) – místo řádku mezi nálezy.

Souvislost s genetikou (``_genetika``) uvidí jen čtenář, který smí genetiku: klient
nebo lékař s platným souhlasem a s vydanou genetickou zprávou pro téhož čtenáře
(genetics.report.released_for). Trenér jen souvislosti bez genetiky. Jazykový model
dostane schválený text souvislosti a části bez genotypu – genotypy samotné ne.
"""

from __future__ import annotations


def _values(finding) -> dict:
    return getattr(finding, "values", None) or {}


def is_connection(finding) -> bool:
    return bool(_values(finding).get("_souvislost"))


def is_genetic(finding) -> bool:
    return bool(_values(finding).get("_genetika"))


def genetics_allowed(subject, audience) -> bool:
    """Smí tento čtenář vidět souvislosti s genetikou?"""
    from apps.genetics.report import released_for

    return released_for(subject, audience) is not None


def visible(findings, subject, audience) -> list:
    """Nálezy pro čtenáře: souvislosti s genetikou jen tomu, kdo smí genetiku."""
    findings = list(findings)
    if not any(is_genetic(f) for f in findings) or genetics_allowed(subject, audience):
        return findings
    return [f for f in findings if not is_genetic(f)]


def split(findings) -> tuple[list, list]:
    """(běžné nálezy, souvislosti mezi metodikami) – v původním pořadí."""
    findings = list(findings)
    return ([f for f in findings if not is_connection(f)],
            [f for f in findings if is_connection(f)])


def parts(finding, *, genetics: bool = True) -> list[dict]:
    """Co se sešlo; bez genotypu (``genetics=False``) pro jazykový model."""
    out = [p for p in _values(finding).get("_casti") or [] if isinstance(p, dict)]
    return out if genetics else [p for p in out if not p.get("genetika")]


def part_text(part: dict) -> str:
    """„Spiroergometrie – VO2max: 41,2 ml/kg/min (3. 3. 2026)“."""
    head = " – ".join(x for x in (part.get("metodika"), part.get("co")) if x)
    tail = f" ({part['datum']})" if part.get("datum") else ""
    return f"{head}: {part.get('hodnota', '')}{tail}".strip()


def facts(findings, adjustments=None) -> list[dict]:
    """
    Souvislosti pro jazykový model: co se sešlo bez genotypu, schválený text (co z toho
    plyne, s úpravami zprávy) a další krok. U souvislosti s genetikou věta, že měření
    má přednost před genotypem. Genotypy samotné model nedostane.
    """
    from . import adjust

    active = [f for f in findings if not f.suppressed]
    connections = [f for f in active if is_connection(f)]
    if not connections:
        return []
    recs = adjust.recommendation_items(active, adjustments)
    out = []
    for f, item in zip(connections, items(connections, recs, []), strict=True):
        entry = {"co_se_seslo": [part_text(p) for p in parts(f, genetics=False)],
                 "co_z_toho_plyne": item["text"]}
        if item["doporuceni"]:
            entry["dalsi_krok"] = item["doporuceni"]
        if item["genetika"]:
            from apps.genetics.report import MEASUREMENT_NOTE

            entry["navazuje_na_geneticke_vysetreni"] = MEASUREMENT_NOTE
        out.append(entry)
    return out


def has_genetic(findings) -> bool:
    return any(is_connection(f) and is_genetic(f) for f in findings)


def forbidden(findings, *texts) -> list[str]:
    """
    Nepřípustné výroky v textech (stejná kontrola jako u genetické zprávy) – jen když
    je mezi nálezy zprávy souvislost s genetikou.
    """
    if not has_genetic(findings):
        return []
    from apps.genetics.report import forbidden_hits

    return forbidden_hits(*texts)


def text_problems(report) -> list[str]:
    """
    Nepřípustné výroky ve zprávě z testování, která má souvislost s genetikou: souhrn,
    komentář, znění souvislostí a jejich další kroky (s úpravami zprávy). Zpráva
    s nepřípustným výrokem se nevydá – stejně jako genetická zpráva.
    """
    if report.is_genetic or report.is_period or not report.session_id:
        return []
    from . import adjust, edits

    findings, _ = adjust.findings_and_citations(report)
    if not has_genetic(findings):
        return []
    active = [f for f in findings if not f.suppressed]
    recs = adjust.recommendation_items(active, report.edits)
    linked = [f for f in findings if is_connection(f) and is_genetic(f)]
    texts = [report.summary, report.custom_note, *(a["text"] for a in report.advice or []),
             *edits.written_texts(report)]
    # závěr pro sport jen napsaný celý ručně – sestavený z dat genetiku neobsahuje
    from . import sport_profile

    if edited := sport_profile.edited_parts(report):
        texts.append(sport_profile.parts_text(edited))
    for item in items(linked, recs, []):
        texts += [item["text"], item["doporuceni"]]
    return forbidden(findings, *texts)


def _reader_parts(finding, genetic_number: str) -> list[dict]:
    """
    Části pro čtenáře: u genotypu odkaz na genetickou zprávu, kterou má právě tento
    čtenář (genotyp je ze stejného vzorku; pravidlo ho čte z poslední vydané zprávy).
    """
    out = []
    for part in parts(finding):
        if part.get("genetika") and genetic_number and part.get("zprava") != genetic_number:
            card = f", karta {part['karta']}" if part.get("karta") else ""
            part = {**part, "zprava": genetic_number,
                    "test": f"genetická zpráva {genetic_number}{card}"}
        out.append(part)
    return out


def items(connections, recommendation_items, citations, *, genetic_number: str = "") -> list[dict]:
    """
    Položky kapitoly pro šablonu (a pro snímek při vydání – jen JSON): co se sešlo,
    co z toho plyne (text nálezu), další krok (doporučení s úpravami této zprávy;
    u potlačeného nálezu důvod, proč nevzniklo) a zdroje [n] (články pravidla).
    ``genetic_number`` = číslo genetické zprávy čtenáře (genetic_context).
    """
    from apps.rules.engine import formatter

    by_key = {i["key"]: i for i in recommendation_items}
    by_original = {i["original"]: i for i in recommendation_items}
    out = []
    for f in connections:
        key = getattr(f, "adjust_key", "")
        rule = getattr(f, "rule", None)
        rec = None
        if not f.suppressed:
            rec = by_key.get(key)
            if rec is None and rule is not None and rule.recommendation_template:
                # stejné doporučení vydal dřív jiný nález – v seznamu je pod jeho klíčem
                rec = by_original.get(formatter.format_safe(rule.recommendation_template,
                                                            f.values))
        sources = sorted(c["number"] for c in citations
                         if any(x is f for x in c.get("findings") or ()))
        out.append({
            "klic": key, "text": f.text, "upraveno": bool(getattr(f, "adjusted", False)),
            "zavaznost": f.severity,
            "zavaznost_nazev": getattr(f, "severity_label", "") or f.get_severity_display(),
            "pravidlo": getattr(f, "rule_code", "") or (rule.code if rule else ""),
            "verze": f.rule_version, "genetika": is_genetic(f),
            "casti": _reader_parts(f, genetic_number),
            "doporuceni": rec["text"] if rec else "",
            "doporuceni_klic": rec["key"] if rec else "",
            "doporuceni_upraveno": bool(rec and rec.get("adjusted")),
            "potlaceno": bool(f.suppressed), "duvod_potlaceni": f.suppressed_reason or "",
            "zdroje": sources,
        })
    return out
