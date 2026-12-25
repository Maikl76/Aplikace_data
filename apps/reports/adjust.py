"""
Úpravy zprávy diagnostikem – jen v této zprávě a vždy dohledatelně.

Chybné **číslo** se tady neopravuje: opraví se u zdroje (zadání hodnot, odkaz
„Opravit hodnotu“ přímo ze zprávy) a koncept si nálezy přepočte sám
(``data_changed``). Tady se upravuje to, co ze správných dat vyrobila aplikace:

- **nález z pravidla** – skrýt, nebo přeformulovat (s důvodem),
- **doporučení z pravidla** – skrýt, nebo přeformulovat (s důvodem),
- **co ukazatel znamená** a **jak test probíhá** – vlastní znění jen v této zprávě
  (pro všechny zprávy se popis mění v Popisech pro klienta),
- **ukazatel** – nezobrazovat v této zprávě (s důvodem); data zůstávají pro analýzy.

Úpravy jsou v ``Report.adjustments`` jako ``{druh: {klíč: záznam}}``; záznam má
akci (skrýt / přeformulovat), nové znění, původní znění, důvod, název položky,
kdo a kdy. Klíč nálezu je kód pravidla s ukazatelem a upřesněním (strana, režim,
rychlost, segment) – po přepočtu nálezů zůstává stejný, a proto úpravu převezme
i nová verze zprávy. Nové znění platí jen, dokud se nezměnilo původní: po opravě
hodnoty by jinak zpráva nesla stará čísla. Zpráva pak ukáže nové znění z pravidla
a přehled úprav řekne, že se úprava neuplatnila a proč.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy

from django.db import transaction
from django.utils import timezone

NALEZ, DOPORUCENI, TEXT, POPIS, UKAZATEL = "nalez", "doporuceni", "text", "popis", "ukazatel"
SKRYT, PREPSAT = "skryt", "prepsat"

KINDS = {
    NALEZ: "Nález z pravidla",
    DOPORUCENI: "Doporučení z pravidla",
    TEXT: "Co ukazatel znamená",
    POPIS: "Jak test probíhá",
    UKAZATEL: "Ukazatel",
}
ACTIONS = {NALEZ: (SKRYT, PREPSAT), DOPORUCENI: (SKRYT, PREPSAT), TEXT: (PREPSAT,),
           POPIS: (PREPSAT,), UKAZATEL: (SKRYT,)}
ACTION_LABELS = {SKRYT: "skryto", PREPSAT: "přeformulováno"}
# u nálezů, doporučení a skrytých ukazatelů je důvod povinný; u popisů nepovinný
REASON_REQUIRED = (NALEZ, DOPORUCENI, UKAZATEL)
MIN_REASON = 5
ORDER = (NALEZ, DOPORUCENI, UKAZATEL, TEXT, POPIS)


class AdjustError(Exception):
    pass


# ---------------------------------------------------------------------------
# Klíče a čtení úprav
# ---------------------------------------------------------------------------

def _plain(value) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value)


def finding_key(finding) -> str:
    """
    Klíč nálezu, který přežije přepočet: pravidlo + ukazatel (otázka) a upřesnění.
    Jedno pravidlo může vydat víc nálezů (vlevo a vpravo) – každý má svůj klíč.
    """
    code = getattr(finding, "rule_code", "") or finding.rule.code
    values = getattr(finding, "values", None) or {}
    bits = [code]
    names = ("metric_code" if values.get("metric_code") else "metric", "otazka",
             "side", "mode", "speed", "segment")
    for name in names:
        value = values.get(name)
        if value not in (None, ""):
            bits.append(f"{name}={_plain(value)}")
    return "|".join(bits)


def table(adjustments, kind) -> dict:
    return (adjustments or {}).get(kind) or {}


def entry(report, kind, key) -> dict | None:
    return table(report.adjustments, kind).get(key)


def has_any(report) -> bool:
    return any(table(report.adjustments, kind) for kind in KINDS)


def _same(a, b) -> bool:
    """Stejné znění – bez ohledu na mezery a zalomení."""
    return " ".join((a or "").split()) == " ".join((b or "").split())


def hidden_metrics(adjustments) -> set[str]:
    """Kódy ukazatelů, které se v této zprávě nezobrazují."""
    return set(table(adjustments, UKAZATEL))


# ---------------------------------------------------------------------------
# Použití úprav na obsah zprávy
# ---------------------------------------------------------------------------

def apply_findings(findings, adjustments) -> list:
    """
    Nálezy po úpravách: skryté vypadnou, přeformulované mají nové znění. Mění se
    jen objekty v paměti – nález v databázi zůstává, jak ho vyrobilo pravidlo.
    """
    entries = table(adjustments, NALEZ)
    out = []
    for finding in findings:
        key = finding_key(finding)
        finding.adjust_key = key
        item = entries.get(key)
        if item and item["akce"] == SKRYT:
            continue
        if (item and item["akce"] == PREPSAT and not getattr(finding, "adjusted", False)
                and _same(item.get("puvodni"), finding.text)):
            finding.original_text, finding.text = finding.text, item["text"]
            finding.adjusted = True
        out.append(finding)
    return out


def recommendation_items(findings, adjustments=None, *, with_hidden: bool = False) -> list[dict]:
    """
    Doporučení z pravidel bez opakování a bez potlačených nálezů – s klíčem (klíč
    nálezu, ze kterého doporučení vzešlo jako první), s nálezem jako důvodem a s úpravami
    této zprávy. Skrytý nález své doporučení nevydá; vydá ho jiný nález se stejným
    doporučením. ``with_hidden`` = i doporučení skrytá v této zprávě (nabídka k zaškrtnutí).
    """
    from apps.rules.engine import formatter

    entries = table(adjustments, DOPORUCENI)
    out, seen = [], set()
    for finding in findings:
        if finding.suppressed:
            continue
        template = finding.rule.recommendation_template
        if not template:
            continue
        text = formatter.format_safe(template, finding.values)
        if text in seen:
            continue
        seen.add(text)
        key = getattr(finding, "adjust_key", "") or finding_key(finding)
        item = {"key": key, "text": text, "original": text, "adjusted": False,
                "why": finding.text, "hidden": False}
        found = entries.get(key)
        if found and found["akce"] == SKRYT:
            if not with_hidden:
                continue
            item["hidden"] = True
        if found and found["akce"] == PREPSAT and _same(found.get("puvodni"), text):
            item.update(text=found["text"], adjusted=True)
        out.append(item)
    return out


def apply_text(adjustments, kind, key, text: str) -> tuple[str, bool]:
    """Popis (co ukazatel znamená, jak test probíhá) – vlastní znění, dokud platí."""
    item = table(adjustments, kind).get(key)
    if item and item["akce"] == PREPSAT and _same(item.get("puvodni"), text):
        return item["text"], True
    return text, False


class Text(tuple):
    """(název, text) jako dřív – navíc klíč pro úpravu a příznak upraveného znění."""

    def __new__(cls, name, text, *, key="", adjusted=False):
        obj = super().__new__(cls, (name, text))
        obj.key, obj.adjusted = key, adjusted
        return obj


def metric_texts(metrics, audience, adjustments=None) -> list[Text]:
    """
    Co ukazatele znamenají – pro klienta, nebo pro trenéra (lékař nedostane nic),
    v pořadí ukazatelů a s vlastním zněním této zprávy.
    """
    from .models import Audience

    if audience == Audience.CLINICIAN:
        return []
    out, seen = [], set()
    for metric in metrics:
        if metric.pk in seen:
            continue
        text = (metric.athlete_text if audience == Audience.ATHLETE
                else metric.coach_text or metric.athlete_text)
        if not text:
            continue
        seen.add(metric.pk)
        shown, adjusted = apply_text(adjustments, TEXT, metric.code, text)
        out.append(Text(metric.name, shown, key=metric.code, adjusted=adjusted))
    return out


def catalog_text(kind, key, audience) -> str:
    """Popis z katalogu (Popisy pro klienta), ke kterému se úprava vztahuje."""
    from apps.catalog.models import MetricDef as Metric
    from apps.catalog.models import Protocol

    from .models import Audience

    if kind == TEXT:
        metric = Metric.objects.filter(code=key).first()
        if metric is None:
            return ""
        return (metric.athlete_text if audience == Audience.ATHLETE
                else metric.coach_text or metric.athlete_text) or ""
    if kind == POPIS:
        protocol = Protocol.objects.filter(code=key).first()
        return (protocol.athlete_text or "") if protocol else ""
    return ""


def filter_facts(facts: dict, adjustments) -> dict:
    """
    Fakta pro model bez ukazatelů skrytých v této zprávě – o tom, co čtenář
    neuvidí, model nic nenapíše. Fakta nesou název ukazatele, ne kód.
    """
    hidden = hidden_metrics(adjustments)
    if not hidden or not facts:
        return facts
    from apps.catalog.models import MetricDef as Metric

    names = set(Metric.objects.filter(code__in=hidden).values_list("name", flat=True))
    names |= {item.get("nazev", "") for item in table(adjustments, UKAZATEL).values()}
    for key in ("klicove_metriky", "klicove_ukazatele", "vyvoj", "asymetrie", "cile"):
        if isinstance(facts.get(key), list):
            facts[key] = [i for i in facts[key] if i.get("metrika") not in names]
    if isinstance(ods := facts.get("cmj_ods"), dict):
        for role, items in ods.items():
            if isinstance(items, list):
                ods[role] = [i for i in items if i.get("metrika") not in names]
    return facts


def facts_fingerprint(facts) -> str:
    """Otisk faktů pro souhrn – když se změní, souhrn je ze starších dat."""
    if facts is None:
        return ""
    data = json.dumps(facts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(data.encode()).hexdigest()[:16]


def findings_and_citations(report, findings=None) -> tuple[list, list]:
    """
    Nálezy testovacího dne po úpravách této zprávy a články ke zprávě. Články
    k nálezům se berou jen ke zobrazeným nálezům – skrytý nález necituje.
    """
    from apps.rules import evidence

    from . import souvislosti

    session = report.session
    raw = list(session.findings.select_related("rule")) if findings is None else findings
    # souvislost s genetikou jen čtenáři, který smí genetiku (klient, lékař)
    raw = souvislosti.visible(raw, report.subject, report.audience)
    shown = apply_findings(raw, report.adjustments)
    return shown, evidence.report_citations(session, shown, frozen=report.literature)


def text_findings(report) -> tuple[list, list]:
    """
    Nálezy a články pro společný text zprávy (To hlavní): bez souvislostí s genetikou – text
    čte i trenér, který genetiku nevidí. Klient a lékař ji mají ve vlastní části zprávy.
    """
    from . import souvislosti

    findings, citations = findings_and_citations(report)
    return [f for f in findings if not souvislosti.is_genetic(f)], citations


# ---------------------------------------------------------------------------
# Uložení a vrácení úpravy
# ---------------------------------------------------------------------------

def who(user) -> str:
    if user is None:
        return ""
    return user.get_full_name() or user.get_username()


def save(report, *, kind: str, key: str, action: str, text: str = "", original: str = "",
         reason: str = "", label: str = "", user=None, genetic: bool = False) -> dict:
    """
    Uloží úpravu (nahradí dřívější úpravu téže položky). Vrací záznam úpravy.
    ``genetic`` – položka patří k souvislosti s genetikou: nové znění projde stejnou
    kontrolou nepřípustných výroků jako genetická zpráva.
    """
    if not report.is_editable:
        raise AdjustError("Vydanou zprávu nelze upravit – vytvořte novou verzi.")
    if report.is_writing:
        raise AdjustError("Model právě píše souhrn – zprávu upravte, až dopíše.")
    if kind not in KINDS or action not in ACTIONS[kind] or not key:
        raise AdjustError("Tuhle část zprávy takto upravit nejde.")
    reason = " ".join((reason or "").split())[:500]
    if kind in REASON_REQUIRED and len(reason) < MIN_REASON:
        raise AdjustError("Uveďte důvod (aspoň pár slov) – zůstane u zprávy v přehledu úprav "
                          "a v auditu.")
    text = (text or "").replace("\r\n", "\n").strip()[:4000]
    if action == PREPSAT:
        if not text:
            raise AdjustError("Nové znění je prázdné. Chcete-li část nezobrazit, zvolte Skrýt.")
        if _same(text, original):
            raise AdjustError("Nové znění je stejné jako původní – není co uložit.")
        if genetic:
            from apps.genetics.report import forbidden_hits

            if hits := forbidden_hits(text):
                raise AdjustError("Souvislost s genetikou: nové znění obsahuje nepřípustný "
                                  "výrok „" + "“, „".join(hits) + "“. Napište ho jinak.")
    item = {"akce": action, "text": text if action == PREPSAT else "", "puvodni": original,
            "duvod": reason, "nazev": label[:300], "kdo": who(user),
            "kdy": timezone.localtime().isoformat(timespec="minutes")}
    with transaction.atomic():
        # dva diagnostici naráz: každý přidá svou úpravu k té druhé, nepřepíše ji
        data = deepcopy(_locked(report).adjustments or {})
        data.setdefault(kind, {})[key] = item
        report.adjustments = data
        report.save(update_fields=["adjustments", "updated_at"])
    return item


def _locked(report):
    return type(report).objects.select_for_update().only("adjustments").get(pk=report.pk)


def revert(report, *, kind: str, key: str) -> dict | None:
    """Vrátí část do podoby z pravidla nebo katalogu. Vrací zrušený záznam (pro audit)."""
    if not report.is_editable:
        raise AdjustError("Vydanou zprávu nelze upravit – vytvořte novou verzi.")
    if report.is_writing:
        raise AdjustError("Model právě píše souhrn – zprávu upravte, až dopíše.")
    with transaction.atomic():
        data = deepcopy(_locked(report).adjustments or {})
        item = (data.get(kind) or {}).pop(key, None)
        if item is None:
            return None
        if not data.get(kind):
            data.pop(kind, None)
        report.adjustments = data
        report.save(update_fields=["adjustments", "updated_at"])
    return item


def carry_over(source) -> dict:
    """Úpravy pro novou verzi zprávy – uplatní se tam, kde položka a původní znění sedí."""
    return deepcopy(getattr(source, "adjustments", None) or {})


# ---------------------------------------------------------------------------
# Přehled úprav (stránka zprávy, strojově čitelná příloha, snímek při vydání)
# ---------------------------------------------------------------------------

# důvod u doporučení, které diagnostik jen odškrtl na stránce zprávy (apps.reports.advice)
NOT_CHOSEN = "nevybráno na stránce zprávy"


def by_hand(report) -> list[dict]:
    """
    Úpravy částí zprávy, bez doporučení jen odškrtnutých na stránce zprávy – ta se vracejí
    zase zaškrtnutím. Podle nich zpráva uvádí, že ji diagnostik upravil.
    """
    return [u for u in overview(report)
            if not (u["druh"] == DOPORUCENI and u["duvod"] == NOT_CHOSEN)]


def overview(report) -> list[dict]:
    """
    Všechny úpravy zprávy s tím, zda se uplatnily, a proč ne. U vydané zprávy
    přehled ze snímku při vydání (pozdější přepočet ho nemění).
    """
    if report.snapshot and "upravy" in report.snapshot:
        return list(report.snapshot["upravy"])
    adjustments = report.adjustments or {}
    if not any(table(adjustments, kind) for kind in KINDS):
        return []
    status = _status(report, adjustments)
    out = []
    for kind in ORDER:
        for key, item in table(adjustments, kind).items():
            applied, why = status.get((kind, key), (True, ""))
            out.append({
                "druh": kind, "druh_nazev": KINDS[kind], "klic": key,
                "akce": item["akce"], "akce_nazev": ACTION_LABELS.get(item["akce"], item["akce"]),
                "nazev": item.get("nazev") or key, "puvodni": item.get("puvodni", ""),
                "text": item.get("text", ""), "duvod": item.get("duvod", ""),
                "kdo": item.get("kdo", ""), "kdy": item.get("kdy", ""),
                "uplatneno": applied, "proc": why,
            })
    return out


def _status(report, adjustments) -> dict:
    """{(druh, klíč): (uplatněno, proč ne)} podle dnešního vyhodnocení konceptu."""
    status = {}
    findings_table, recs_table = table(adjustments, NALEZ), table(adjustments, DOPORUCENI)
    if (findings_table or recs_table) and report.session_id:
        raw = list(report.session.findings.select_related("rule"))
        current = {finding_key(f): f for f in raw}
        for key, item in findings_table.items():
            finding = current.get(key)
            if finding is None:
                status[(NALEZ, key)] = (False, "pravidlo tento nález už nevydává (opravená data "
                                               "nebo jiná verze pravidel)")
            elif item["akce"] == PREPSAT and not _same(item.get("puvodni"), finding.text):
                status[(NALEZ, key)] = (False, "znění nálezu z pravidla se změnilo (opravená "
                                               "hodnota) – ve zprávě je nové znění z pravidla")
        # doporučení: z nálezů, které ve zprávě jsou, bez úprav doporučení
        shown = apply_findings([f for f in raw], {NALEZ: {
            k: v for k, v in findings_table.items() if v["akce"] == SKRYT}})
        recs = {i["key"]: i for i in recommendation_items(shown)}
        for key, item in recs_table.items():
            rec = recs.get(key)
            if rec is None:
                status[(DOPORUCENI, key)] = (False, "doporučení už ve zprávě není (nález se "
                                                    "nevydal nebo je skrytý)")
            elif item["akce"] == PREPSAT and not _same(item.get("puvodni"), rec["original"]):
                status[(DOPORUCENI, key)] = (False, "znění doporučení z pravidla se změnilo – "
                                                    "ve zprávě je nové znění z pravidla")
    for kind in (TEXT, POPIS):
        for key, item in table(adjustments, kind).items():
            if not _same(item.get("puvodni"), catalog_text(kind, key, report.audience)):
                status[(kind, key)] = (False, "popis v Popisech pro klienta se mezitím změnil – "
                                              "ve zprávě je nový popis")
    return status


def machine_readable(report) -> list[dict]:
    """Úpravy do strojově čitelné přílohy."""
    return [{"druh": i["druh"], "polozka": i["nazev"], "akce": i["akce"],
             "puvodni": i["puvodni"], "nove": i["text"], "duvod": i["duvod"],
             "upravil": i["kdo"], "kdy": i["kdy"], "uplatneno": i["uplatneno"]}
            for i in overview(report)]


# ---------------------------------------------------------------------------
# Položka zprávy k úpravě (stránka Upravit část zprávy)
# ---------------------------------------------------------------------------

def resolve(report, kind: str, key: str) -> dict | None:
    """
    Co se upravuje – podle dnešního vyhodnocení konceptu, ne podle formuláře:
    název položky, původní znění z pravidla / katalogu a co jde udělat. Vrací
    None, když položka ve zprávě není (úpravu pak jde jen vrátit).
    """
    from apps.catalog.models import MetricDef as Metric
    from apps.catalog.models import Protocol

    if kind in (NALEZ, DOPORUCENI):
        from apps.rules.engine import formatter

        from . import souvislosti

        if not report.session_id:
            return None
        # jen nálezy, které tento čtenář vidí (souvislost s genetikou ne trenérovi)
        raw = souvislosti.visible(report.session.findings.select_related("rule"),
                                  report.subject, report.audience)
        if kind == NALEZ:
            for finding in raw:
                if finding_key(finding) == key:
                    what = "souvislost" if souvislosti.is_connection(finding) else ""
                    return {"nazev": f"{finding.rule.name or finding.rule.code} "
                                     f"(pravidlo {finding.rule.code}"
                                     + (f", {what})" if what else ")"),
                            "puvodni": finding.text, "finding": finding,
                            "genetika": souvislosti.is_genetic(finding)}
            return None
        hidden_findings = {k: v for k, v in table(report.adjustments, NALEZ).items()
                           if v["akce"] == SKRYT}
        shown = apply_findings(raw, {NALEZ: hidden_findings})
        for item in recommendation_items(shown):
            if item["key"] == key:
                code = key.split("|", 1)[0]
                # stejné doporučení může vydat i souvislost s genetikou – pak kontrola výroků
                genetic = any(
                    souvislosti.is_genetic(f) for f in shown
                    if not f.suppressed and f.rule.recommendation_template
                    and formatter.format_safe(f.rule.recommendation_template, f.values)
                    == item["original"])
                return {"nazev": f"doporučení z pravidla {code}", "puvodni": item["original"],
                        "genetika": genetic}
        return None
    if kind == TEXT:
        metric = Metric.objects.filter(code=key).first()
        text = catalog_text(TEXT, key, report.audience)
        if metric is None or not text:
            return None
        return {"nazev": metric.name, "puvodni": text, "metric": metric}
    if kind == POPIS:
        protocol = Protocol.objects.filter(code=key).first()
        if protocol is None or not protocol.athlete_text:
            return None
        return {"nazev": protocol.name, "puvodni": protocol.athlete_text, "protocol": protocol}
    if kind == UKAZATEL:
        metric = Metric.objects.filter(code=key).first()
        if metric is None:
            return None
        return {"nazev": metric.name, "puvodni": "", "metric": metric}
    return None


def allowed_numbers(report, kind: str, key: str) -> set:
    """
    Čísla, která smí nové znění obsahovat: z výsledků, z pravidel (i z původního
    znění nálezu) a z faktů zprávy – bez dosavadní úpravy této položky, aby se
    dříve vepsané číslo nepotvrdilo samo sebou.
    """
    from apps.rules import evidence

    from . import facts as facts_module
    from . import narrative

    allowed = set(narrative.ALWAYS_ALLOWED)
    if not report.session_id:
        return allowed
    from . import souvislosti

    adjustments = deepcopy(report.adjustments or {})
    (adjustments.get(kind) or {}).pop(key, None)
    raw = souvislosti.visible(report.session.findings.select_related("rule"),
                              report.subject, report.audience)
    for finding in raw:                       # původní znění a hodnoty z pravidel
        narrative._numbers_in(finding.values, allowed)
        narrative._numbers_in(finding.text, allowed)
    shown = apply_findings(raw, adjustments)
    citations = evidence.report_citations(report.session, shown, frozen=report.literature)
    facts = facts_module.build(report.session, shown, citations,
                               composition=report.composition, adjustments=adjustments)
    narrative._numbers_in(facts, allowed)
    return allowed


def correction_url(report, metric_code: str) -> str:
    """
    Odkaz „Opravit hodnotu“: zadávání testu dne, ve kterém se ukazatel měřil,
    s důvodem opravy a návratem do zprávy. Prázdný, když ukazatel nejde ručně
    opravit (vypočtený z jiných testů) nebo se ten den neměřil.
    """
    from django.urls import reverse

    from apps.measurements.models import ProtocolRun

    if not report.session_id or not metric_code:
        return ""
    run = (ProtocolRun.objects.filter(session_id=report.session_id,
                                      trials__measurements__metric__code=metric_code)
           .exclude(external_ref__startswith="odvozeno:")
           .order_by("-is_primary", "started_at", "pk").first())
    if run is None:
        return ""
    return (reverse("run_entry", args=[run.pk])
            + f"?oprava={report.pk}&ukazatel={metric_code}#u-{metric_code}")
