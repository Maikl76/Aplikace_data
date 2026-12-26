"""
Úpravy zprávy diagnostikem – jen v této zprávě a vždy dohledatelně.

Upravit jde všechno, co čtenář vidí (klikne se na to přímo ve zprávě, docs/zpravy.md). Tady
jsou úpravy textů; chybné **číslo** se opravuje u zdroje (u měření) a koncept si nálezy
přepočte sám (``data_changed``), části zprávy (pořadí, nadpis, skrytí) nese skladba.

- **nález** a **doporučení z pravidla**, **co ukazatel znamená** a **jak test probíhá** –
  skrýt, nebo přepsat (pro všechny zprávy se popis mění v Popisech pro klienta),
- **ukazatel** – nezobrazovat v této zprávě; data zůstávají pro analýzy,
- **věta** a **graf** – cokoliv dalšího ve vykreslené zprávě (apps.reports.markup),
- **to hlavní** a **doporučení mimo pravidla** – vlastní znění pro jednoho čtenáře (společné
  jsou ``Report.summary``, ``Report.advice`` a ``Report.custom_note``).

Úpravy jsou v ``Report.adjustments`` jako ``{druh: {klíč: záznam}}``; záznam má akci (skrýt /
přepsat), nové znění, původní znění, název položky, kdo a kdy, případně důvod. Platí pro
všechny čtenáře, kteří ten text ve zprávě mají; úprava jen pro jednoho má klíč s koncovkou
``@trener`` a má přednost (``for_reader``). Klíč nálezu je kód pravidla s ukazatelem a
upřesněním (strana, režim, rychlost, segment) – po přepočtu nálezů zůstává stejný, a proto
úpravu převezme i nová verze zprávy. Nové znění platí jen, dokud se nezměnilo původní: po
opravě hodnoty by jinak zpráva nesla stará čísla. Zpráva pak ukáže nové znění od aplikace
a přehled úprav řekne, že se úprava neuplatnila.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy

from django.db import transaction
from django.utils import timezone

from .markup import ELEMENT, SENTENCE

NALEZ, DOPORUCENI, TEXT, POPIS, UKAZATEL = "nalez", "doporuceni", "text", "popis", "ukazatel"
VETA, PRVEK, HLAVNI, RADA = SENTENCE, ELEMENT, "hlavni", "rada"
SKRYT, PREPSAT = "skryt", "prepsat"

KINDS = {
    NALEZ: "Nález z pravidla",
    DOPORUCENI: "Doporučení z pravidla",
    TEXT: "Co ukazatel znamená",
    POPIS: "Jak test probíhá",
    UKAZATEL: "Výsledek",
    HLAVNI: "To hlavní",
    RADA: "Doporučení",
    VETA: "Text",
    PRVEK: "Graf",
}
ACTIONS = {NALEZ: (SKRYT, PREPSAT), DOPORUCENI: (SKRYT, PREPSAT), TEXT: (SKRYT, PREPSAT),
           POPIS: (SKRYT, PREPSAT), UKAZATEL: (SKRYT,), HLAVNI: (PREPSAT,),
           RADA: (SKRYT, PREPSAT),
           VETA: (SKRYT, PREPSAT), PRVEK: (SKRYT,)}
ACTION_LABELS = {SKRYT: "nezobrazuje se", PREPSAT: "přepsáno"}
ORDER = (HLAVNI, NALEZ, DOPORUCENI, RADA, UKAZATEL, TEXT, POPIS, VETA, PRVEK)
MAX_TEXT = 4000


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


def _readers() -> set:
    from .models import Audience

    return set(Audience.values)


def split_key(key: str) -> tuple[str, str]:
    """„klíč@trener“ → (klíč, čtenář); společná úprava má čtenáře prázdného."""
    base, _, reader = key.rpartition("@")
    return (base, reader) if base and reader in _readers() else (key, "")


def for_reader(adjustments, audience: str = "") -> dict:
    """
    Úpravy, které platí pro čtenáře: společné, a má-li vlastní, místo nich ty jeho. Bez čtenáře
    jen společné (podklad pro text, který čtou všichni).
    """
    out: dict = {}
    for kind, items in (adjustments or {}).items():
        common, own = {}, {}
        for key, item in (items or {}).items():
            base, reader = split_key(key)
            if not reader:
                common[key] = item
            elif reader == audience:
                own[base] = item
        out[kind] = {**common, **own}
    return out


def has_any(report) -> bool:
    return any(table(report.adjustments, kind) for kind in KINDS)


def same(a, b) -> bool:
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
                and same(item.get("puvodni"), finding.text)):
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
    items: dict[str, dict] = {}
    for finding in findings:
        if finding.suppressed:
            continue
        template = finding.rule.recommendation_template
        if not template:
            continue
        text = formatter.format_safe(template, finding.values)
        key = getattr(finding, "adjust_key", "") or finding_key(finding)
        if text in items:                  # totéž doporučení z víc pravidel: úprava platí pro něj,
            items[text]["keys"].append(key)         # ať ji někdo uložil u kteréhokoli nálezu
            continue
        items[text] = {"druh": DOPORUCENI, "key": key, "keys": [key], "text": text,
                       "original": text, "adjusted": False, "why": finding.text, "hidden": False}
    out = []
    for text, item in items.items():
        found = next((entries[k] for k in item["keys"] if k in entries), None)
        if found and found["akce"] == SKRYT:
            if not with_hidden:
                continue
            item["hidden"] = True
        if found and found["akce"] == PREPSAT and same(found.get("puvodni"), text):
            item.update(text=found["text"], adjusted=True)
        out.append(item)
    return out


def apply_text(adjustments, kind, key, text: str) -> tuple[str, bool]:
    """Popis (co ukazatel znamená, jak test probíhá) – vlastní znění, dokud platí; skrytý prázdný."""
    item = table(adjustments, kind).get(key)
    if item and item["akce"] == SKRYT:
        return "", True
    if item and item["akce"] == PREPSAT and same(item.get("puvodni"), text):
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
        if not shown:
            continue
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
    shown = apply_findings(raw, report.edits)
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
         reason: str = "", label: str = "", user=None, genetic: bool = False,
         only: str = "") -> dict:
    """
    Uloží úpravu (nahradí dřívější úpravu téže položky). Vrací záznam úpravy. ``only`` = jen pro
    jednoho čtenáře. ``genetic`` – položka patří k souvislosti s genetikou: nové znění projde
    stejnou kontrolou nepřípustných výroků jako genetická zpráva.
    """
    if not report.is_editable:
        raise AdjustError("Vydanou zprávu nejde upravit, opravu udělá nová verze.")
    if kind not in KINDS or action not in ACTIONS[kind] or not key:
        raise AdjustError("Tuhle část zprávy takto upravit nejde.")
    if only and only not in _readers():
        raise AdjustError("Takového čtenáře zpráva nemá.")
    text = (text or "").replace("\r\n", "\n").strip()[:MAX_TEXT]
    if action == PREPSAT:
        if not text:
            raise AdjustError("Nové znění je prázdné. Když to nechcete zobrazit, zvolte "
                              "Nezobrazovat.")
        if same(text, original) and not only:
            raise AdjustError("Text je stejný jako původní.")
        if genetic:
            from apps.genetics.report import forbidden_hits

            if hits := forbidden_hits(text):
                raise AdjustError("Souvislost s genetikou: text obsahuje nepřípustný výrok „"
                                  + "“, „".join(hits) + "“. Napište ho jinak.")
    item = {"akce": action, "text": text if action == PREPSAT else "", "puvodni": original,
            "duvod": " ".join((reason or "").split())[:500], "nazev": label[:300],
            "kdo": who(user), "kdy": timezone.localtime().isoformat(timespec="minutes")}
    if only:
        item["jen"] = only
    if genetic:                     # trenér tuhle větu nevidí, kontrola společného textu ji přeskočí
        item["genetika"] = True
    with transaction.atomic():
        # dva diagnostici naráz: každý přidá svou úpravu k té druhé, nepřepíše ji
        data = deepcopy(_locked(report).adjustments or {})
        data.setdefault(kind, {})[f"{key}@{only}" if only else key] = item
        report.adjustments = data
        report.save(update_fields=["adjustments", "updated_at"])
    return item


def _locked(report):
    return type(report).objects.select_for_update().only("adjustments").get(pk=report.pk)


def revert(report, *, kind: str, key: str) -> dict | None:
    """Vrátí původní znění od aplikace. Vrací zrušený záznam (pro audit)."""
    if not report.is_editable:
        raise AdjustError("Vydanou zprávu nejde upravit, opravu udělá nová verze.")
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


def overview(report, *, used=None, audience: str | None = None) -> list[dict]:
    """
    Všechny úpravy zprávy s tím, zda se uplatnily, a proč ne. U vydané zprávy přehled ze snímku
    při vydání (pozdější přepočet ho nemění). ``used`` = úpravy, které se našly ve vykreslené
    zprávě (apps.reports.edits); ``audience`` = jen ty, které platí pro jednoho čtenáře.
    """
    from .models import AUDIENCE_FOR

    if report.snapshot and "upravy" in report.snapshot:
        return list(report.snapshot["upravy"])
    adjustments = report.adjustments or {}
    if not any(table(adjustments, kind) for kind in KINDS):
        return []
    status, out = _status(report, adjustments), []
    for kind in ORDER:
        for key, item in table(adjustments, kind).items():
            base, only = split_key(key)
            if audience is not None and only not in ("", audience):
                continue
            applied, why = status.get((kind, key), (True, ""))
            if used is not None and kind in (VETA, PRVEK) and (kind, base) not in used:
                applied, why = False, "text se mezitím změnil (třeba po opravě hodnoty)"
            out.append({
                "druh": kind, "druh_nazev": KINDS[kind], "klic": key,
                "akce": item["akce"], "akce_nazev": ACTION_LABELS.get(item["akce"], item["akce"]),
                "nazev": item.get("nazev") or base, "puvodni": item.get("puvodni", ""),
                "text": item.get("text", ""), "duvod": item.get("duvod", ""),
                "kdo": item.get("kdo", ""), "kdy": item.get("kdy", ""),
                "jen": AUDIENCE_FOR.get(only, ""), "uplatneno": applied, "proc": why,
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
            finding = current.get(split_key(key)[0])
            if finding is None:
                status[(NALEZ, key)] = (False, "pravidlo tento nález už nevydává (opravená data "
                                               "nebo jiná verze pravidel)")
            elif item["akce"] == PREPSAT and not same(item.get("puvodni"), finding.text):
                status[(NALEZ, key)] = (False, "znění nálezu z pravidla se změnilo (opravená "
                                               "hodnota) – ve zprávě je nové znění z pravidla")
        # doporučení: z nálezů, které ve zprávě jsou, bez úprav doporučení
        shown = apply_findings([f for f in raw], {NALEZ: {
            k: v for k, v in findings_table.items() if v["akce"] == SKRYT}})
        recs = {k: i for i in recommendation_items(shown) for k in i["keys"]}
        for key, item in recs_table.items():
            rec = recs.get(split_key(key)[0])
            if rec is None:
                status[(DOPORUCENI, key)] = (False, "doporučení už ve zprávě není (nález se "
                                                    "nevydal nebo je skrytý)")
            elif item["akce"] == PREPSAT and not same(item.get("puvodni"), rec["original"]):
                status[(DOPORUCENI, key)] = (False, "znění doporučení z pravidla se změnilo – "
                                                    "ve zprávě je nové znění z pravidla")
    from .models import Audience

    for kind in (TEXT, POPIS):
        for key, item in table(adjustments, kind).items():
            base, only = split_key(key)
            texts = {catalog_text(kind, base, a) for a in ([only] if only else Audience.values)}
            if item["akce"] == PREPSAT and not any(same(item.get("puvodni"), t) for t in texts):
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
# Položka zprávy k úpravě (kliknutí ve zprávě)
# ---------------------------------------------------------------------------

def resolve(report, kind: str, key: str, audience: str = "") -> dict | None:
    """
    Co se upravuje – podle dnešního vyhodnocení konceptu, ne podle toho, co poslal prohlížeč:
    název položky a původní znění z pravidla nebo z katalogu. Vrací None, když položka ve
    zprávě není (úpravu pak jde jen vrátit). ``audience`` = čtenář, jehož podoba se upravuje.
    """
    audience = audience or report.audience
    from apps.catalog.models import MetricDef as Metric
    from apps.catalog.models import Protocol

    if kind in (NALEZ, DOPORUCENI):
        from apps.rules.engine import formatter

        from . import souvislosti

        if not report.session_id:
            return None
        # jen nálezy, které tento čtenář vidí (souvislost s genetikou ne trenérovi)
        raw = souvislosti.visible(report.session.findings.select_related("rule"),
                                  report.subject, audience)
        if kind == NALEZ:
            for finding in raw:
                if finding_key(finding) == key:
                    return {"nazev": finding.text, "puvodni": finding.text, "finding": finding,
                            "genetika": souvislosti.is_genetic(finding)}
            return None
        hidden_findings = {k: v for k, v in table(report.adjustments, NALEZ).items()
                           if v["akce"] == SKRYT}
        shown = apply_findings(raw, {NALEZ: hidden_findings})
        for item in recommendation_items(shown):
            if key in item["keys"]:
                # stejné doporučení může vydat i souvislost s genetikou – pak kontrola výroků
                genetic = any(
                    souvislosti.is_genetic(f) for f in shown
                    if not f.suppressed and f.rule.recommendation_template
                    and formatter.format_safe(f.rule.recommendation_template, f.values)
                    == item["original"])
                return {"nazev": item["original"], "puvodni": item["original"],
                        "genetika": genetic}
        return None
    if kind == TEXT:
        metric = Metric.objects.filter(code=key).first()
        text = catalog_text(TEXT, key, audience)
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
