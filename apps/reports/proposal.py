"""
Návrh skladby zprávy od jazykového modelu – pro konkrétního sportovce a čtenáře.

Model dostane fakta o sportovci (všechna – jako by ve zprávě byly všechny
bloky), knihovnu bloků s volbami, změřené ukazatele a dosavadní skladbu ze
šablony. Navrhne bloky v pořadí, jejich volby, u každého bloku jednou větou
proč a u bloků s grafem jednu větu pod graf. Návrh skladbu nemění – změní ji,
až když ho metodik ve skladateli přijme (a pak ji může dál upravovat jako
každou skladbu).

Kontroly v kódu – model nic nerozhoduje sám:

- jen bloky z knihovny a jen jejich volby s povolenými hodnotami
  (``Option.clean``); vlastní texty metodika model nepíše a návrh je ponechá;
- povinné části zůstanou zapnuté – skrýt nálezy nebo doporučení smí jen
  metodik s důvodem; volitelný blok bez obsahu v této zprávě se do návrhu
  nedostane;
- ukazatele vlastního grafu jen ze změřených ukazatelů sportovce;
- věta pod grafem (a nadpis vlastního grafu) jen s čísly z faktů a z dat
  bloku – kontrola čísel jako u souhrnu; model dostane jednu šanci text
  opravit, pak se věta zahodí a návrh řekne proč.

Běží na pozadí jako psaní souhrnu; stav je v ``Report.composition_proposal``.
"""

from __future__ import annotations

import dataclasses
import json
import logging

from django.utils import timezone

from . import blocks, narrative
from .models import Report

logger = logging.getLogger(__name__)

RUNNING, DONE, FAILED, ACCEPTED, DISCARDED = "bezi", "hotovo", "chyba", "prijato", "zahozeno"

# vlastní text píše metodik – model ho nenavrhuje a návrh ho ponechá
EXCLUDED = {"text"}
# textové volby, které model smí vyplnit (věty pod grafem jdou zvlášť v poli „popisek“)
TEXT_OPTIONS = {"vlastni_graf": ("nadpis",)}

MAX_REASON = 300
MAX_CAPTION = 300
MAX_AIM = 400

RULES = """Jsi metodik laboratoře funkční diagnostiky na fakultě tělesné výchovy \
a sportu. Navrhuješ, z jakých bloků se složí zpráva pro konkrétního sportovce a čtenáře – \
zpráva z jednoho testovacího dne, nebo souhrn za období (pole druh_zpravy).

Dostaneš JSON: čtenáře, sport, dosavadní skladbu (ze šablony laboratoře), \
knihovnu bloků (klíč, název, popis, povinnost, volby s povolenými hodnotami, \
zda má blok v této zprávě obsah), změřené ukazatele sportovce (pro vlastní graf) \
a fakta z testování. Všechna čísla a hodnocení ve faktech už spočítala pravidla \
laboratoře.

Pravidla, která nesmíš porušit:
1. Použij jen bloky z knihovny (pole blok) a jen jejich volby s povolenými \
hodnotami.
2. Povinné bloky (povinnost „vždy“ nebo „povinný“) dej do návrhu vždy – skrýt \
nálezy nebo doporučení smí jen metodik.
3. Blok, který v této zprávě nemá obsah, nenavrhuj – leda s volbou uvedenou \
v poli obsah_jen_s_volbou.
4. U každého navrženého bloku napiš do pole proc jednu krátkou větu, proč ho do \
zprávy dáváš a proč na toto místo – podle faktů o sportovci a podle čtenáře.
5. Bloky z dosavadní skladby, které vynecháváš, uveď v poli vynechat s jednou \
větou proč.
6. U bloků s grafem (v knihovně mají veta_pod_graf: true) napiš do pole popisek \
jednu větu pod graf pro čtenáře: co je na grafu nejdůležitější. Čísla jen přesně \
z faktů, jak tam jsou – nic nepočítej ani nezaokrouhluj; když si nejsi jistý, \
napiš větu bez čísel. Žádné diagnózy.
7. Vlastní graf navrhni jen tehdy, když čtenáři ukáže něco, co ostatní bloky \
neukážou; ukazatele vybírej jen z pole ukazatele (podle id).
8. Vlastní texty metodika (blok text) zůstanou, jak jsou – nenavrhuj je.
9. Odpověz POUZE objektem JSON bez dalšího textu, v tomto tvaru:
{"zamer": "jedna až dvě věty, na co je zpráva zaměřená",
 "bloky": [{"blok": "hlavicka", "volby": {}, "proc": "…"},
           {"blok": "profil", "volby": {"srovnani": "norma"}, "proc": "…", "popisek": "…"}],
 "vynechat": [{"blok": "kvalita", "proc": "…"}]}
Pořadí v poli bloky je pořadí ve zprávě: hlavička první, doložka poslední."""


class ProposalError(Exception):
    pass


def _name(user) -> str:
    return (user.get_full_name() or user.get_username()) if user is not None else ""


def _sentence(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


# --- stav návrhu ------------------------------------------------------------------

def state(report) -> dict | None:
    """Poslední návrh; nedokončený běh (restart aplikace, model neodpověděl) = chyba."""
    data = report.composition_proposal
    if not data:
        return None
    data = dict(data)
    if data.get("stav") == RUNNING and _stalled(data):
        data.update(stav=FAILED, chyba="Návrh se nedokončil (aplikace se mezitím restartovala "
                                        "nebo model neodpověděl). Zkuste to znovu.")
    return data


def is_running(report) -> bool:
    data = state(report)
    return bool(data) and data.get("stav") == RUNNING


def _stalled(data: dict) -> bool:
    from datetime import datetime

    from .ai_models import timeout_for

    try:
        started = datetime.fromisoformat(data.get("zacatek") or "")
    except ValueError:
        return True
    # až tři dotazy (oprava JSON, oprava čísel) a rezerva
    limit = 3 * timeout_for(data.get("model")) + 120
    return (timezone.now() - started).total_seconds() > limit


def elapsed(report) -> str:
    from datetime import datetime

    data = report.composition_proposal or {}
    try:
        seconds = int((timezone.now() - datetime.fromisoformat(data.get("zacatek") or ""))
                      .total_seconds())
    except ValueError:
        return ""
    return f"{seconds // 60} min {seconds % 60:02d} s"


# --- spuštění na pozadí -------------------------------------------------------------

def start(report, *, user, model: str | None = None) -> None:
    """Požádá model o návrh – na pozadí ve vlákně; bez LLM_BACKGROUND (testy) hned."""
    from django.conf import settings
    from django.db import transaction

    from . import llm
    from .ai_models import default_model
    from .services import ReportError

    if report.is_genetic or (report.session_id is None and not report.is_period):
        raise ReportError("Skladbu navrhne model u zprávy z testovacího dne a u souhrnu "
                          "za období.")
    if not report.is_editable:
        raise ReportError("Vydanou zprávu nelze upravit – vytvořte novou verzi.")
    if report.is_writing:
        raise ReportError("Model právě píše souhrn – o návrh skladby požádejte, až dopíše.")
    if is_running(report):
        raise ReportError("Model už skladbu navrhuje – počkejte, až skončí.")
    if not llm.is_enabled():
        raise ReportError("Jazykový model není zapnutý (LLM_ENABLED).")
    data = {"stav": RUNNING, "model": model or default_model(),
            "zacatek": timezone.now().isoformat(), "kdo": _name(user)}
    Report.objects.filter(pk=report.pk).update(composition_proposal=data)
    report.composition_proposal = data
    if not settings.LLM_BACKGROUND:
        run(report.pk, model)
        report.refresh_from_db(fields=["composition_proposal"])
        return
    import threading

    def work():
        from django.db import connection

        try:
            run(report.pk, model)
        except Exception as exc:  # nic nesmí nechat návrh viset ve stavu „běží“
            logger.exception("Návrh skladby zprávy %s selhal", report.pk)
            _store(report.pk, {**data, "stav": FAILED, "chyba": f"Návrh selhal: {exc}"[:500]})
        finally:
            connection.close()

    transaction.on_commit(lambda: threading.Thread(target=work, daemon=True).start())


def run(report_pk, model: str | None = None) -> None:
    from . import llm

    report = Report.objects.select_related("session", "subject", "organization").get(pk=report_pk)
    data = dict(report.composition_proposal or {})
    try:
        result = propose(report, model=model)
    except (llm.LLMError, ProposalError) as exc:
        data.update(stav=FAILED, chyba=str(exc)[:500])
    else:
        data.update(result, stav=DONE)
    _store(report_pk, data)


def _store(report_pk, data: dict) -> None:
    # jen tohle pole – souhrn a skladbu mezitím může metodik upravovat
    Report.objects.filter(pk=report_pk).update(composition_proposal=data)


# --- dotaz na model -----------------------------------------------------------------

def propose(report, *, model: str | None = None) -> dict:
    """
    Zeptá se modelu a návrh ověří. Špatný JSON nebo věta pod grafem s číslem,
    které ve faktech není = jedna šance na opravu; pak se věta zahodí.
    """
    from . import llm
    from .services import report_context

    context = report_context(report)
    findings, facts = _facts(report)
    messages = [
        {"role": "system", "content": RULES},
        {"role": "user", "content": json.dumps(_payload(report, context, facts),
                                               ensure_ascii=False, indent=2, default=str)},
    ]
    seconds, attempt = 0.0, 0
    while True:
        attempt += 1
        reply = llm.chat(messages, model=model)
        seconds += reply.seconds
        try:
            result = validate(parse(reply.text), report, context, findings, facts)
        except ProposalError as exc:
            if attempt >= 2:
                raise
            messages = messages + [
                {"role": "assistant", "content": reply.text},
                {"role": "user", "content": f"{exc} Odpověz znovu, POUZE platným objektem JSON "
                                            "ve stejném tvaru, bez dalšího textu."}]
            continue
        if result["cisla"] and attempt < 2:
            bad = "; ".join(f"{label}: {', '.join(numbers)}" for label, numbers in result["cisla"])
            logger.warning("Návrh skladby: čísla bez opory ve větách pod grafy (%s).", bad)
            messages = messages + [
                {"role": "assistant", "content": reply.text},
                {"role": "user", "content":
                    f"Věty pod grafy obsahují čísla, která ve faktech nejsou ({bad}). Napiš celý "
                    "JSON znovu; ve větách pod grafy použij jen čísla z faktů, přesně jak tam "
                    "jsou, nebo větu napiš bez čísel. Nic nepočítej."}]
            continue
        break
    result.pop("cisla")
    result.update(model=reply.model, sekund=round(seconds, 1), pokusu=attempt,
                  zaklad=blocks.composition_of(report))
    return result


def _facts(report):
    """
    Nálezy a fakta jako by ve zprávě byly všechny bloky (model vybírá, co ukázat) –
    s úpravami zprávy: skrytý nález ani ukazatel model do skladby nenavrhne.
    """
    from . import adjust
    from . import facts as facts_module

    if report.is_period:
        from . import period

        return [], period.facts(report, all_blocks=True)

    findings, citations = adjust.findings_and_citations(report)
    everything = blocks.normalize(
        [blocks.item(b.key) for b in blocks.available(blocks.report_kind(report))
         if not b.multiple], blocks.report_kind(report))
    return findings, facts_module.build(report.session, findings, citations,
                                        audience=report.audience, composition=everything,
                                        adjustments=report.adjustments)


def _payload(report, context, facts) -> dict:
    from . import block_data
    from .models import Audience

    kind = blocks.report_kind(report)
    current = blocks.composition_of(report)
    return {
        "druh_zpravy": blocks.KIND_LABELS.get(kind, ""),
        "ctenar": Audience(report.audience).label.lower(),
        "sport": str(report.subject.sport) if report.subject.sport_id else "neuvedeno",
        "dosavadni_skladba": {
            "podle": report.composition_source or "výchozí skladba",
            "bloky": [{"blok": e["blok"], "zapnuty": e["zap"], "volby": e["volby"]}
                      for e in current]},
        "knihovna": [_describe(block, report, context) for block in blocks.available(kind)
                     if block.key not in EXCLUDED],
        "ukazatele": [{"id": pk, "nazev": name} for pk, name in block_data.metric_choices(report)],
        "fakta": facts,
    }


def _describe(block, report, context) -> dict:
    entry = {**blocks.item(block.key), "id": f"k-{block.key}"}
    has = bool(blocks.block_content(entry, report, context))
    out = {"blok": block.key, "nazev": block.label, "popis": block.text,
           "povinnost": {blocks.ALWAYS: "vždy", blocks.WITH_REASON: "povinný"}.get(
               block.mandatory, "volitelný"),
           "obsah_v_teto_zprave": has}
    if not has:
        # obsah může být jen s jinou volbou (profil: se skupinou místo s normou)
        with_option = _content_with_option(block, entry, report, context)
        if with_option:
            out["obsah_jen_s_volbou"] = with_option
        elif blocks.EMPTY_NOTES.get(block.key):
            out["proc_bez_obsahu"] = blocks.EMPTY_NOTES[block.key]
    if block.multiple:
        out["vicekrat"] = True
    if block.key in blocks.CAPTIONS:
        out["veta_pod_graf"] = True
    volby = [_describe_option(o) for o in block.options if _model_sets(block.key, o)]
    if volby:
        out["volby"] = volby
    return out


def _content_with_option(block, entry, report, context) -> dict:
    """Hodnoty výběrových voleb, se kterými by blok bez obsahu obsah měl."""
    out = {}
    for option in block.options:
        if option.kind != "choice":
            continue
        values = [value for value, _ in option.choices
                  if value != entry["volby"].get(option.key)
                  and blocks.block_content({**entry, "volby": {**entry["volby"], option.key: value}},
                                           report, context)]
        if values:
            out[option.key] = values
    return out


def _model_sets(block_key: str, option) -> bool:
    """Volby, které model nastavuje (věta pod grafem jde zvlášť, vlastní texty ne)."""
    if option.key == blocks.CAPTIONS.get(block_key):
        return False
    return option.kind not in ("text", "longtext") or option.key in TEXT_OPTIONS.get(block_key, ())


KIND_NAMES = {"bool": "ano/ne", "int": "celé číslo", "choice": "jedna z hodnot",
              "metrics": "seznam id ukazatelů", "text": "krátký text", "longtext": "text"}


def _describe_option(option) -> dict:
    default = list(option.default) if isinstance(option.default, tuple) else option.default
    out = {"klic": option.key, "popis": option.label, "druh": KIND_NAMES[option.kind],
           "vychozi": default}
    if option.kind == "choice":
        out["hodnoty"] = {value: label for value, label in option.choices}
    if option.kind == "int":
        out["min"], out["max"] = option.min, option.max
    return out


def parse(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ProposalError("Model neodpověděl ve formátu JSON.")
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ProposalError("Model odpověděl neplatným JSON.") from exc
    if not isinstance(data, dict) or not isinstance(data.get("bloky"), list):
        raise ProposalError("V odpovědi modelu chybí seznam bloků (pole bloky).")
    return data


# --- kontrola návrhu ----------------------------------------------------------------

def validate(data: dict, report, context, findings, facts) -> dict:
    """
    Návrh modelu → platná skladba s důvody. Vrací {"skladba", "proc" (id bloku →
    věta), "vynechat", "zamer", "poznamky" (co aplikace opravila), "cisla"
    (věty pod grafy s čísly bez opory – už zahozené)}.
    """
    from . import block_data

    kind = blocks.report_kind(report)
    library = {b.key: b for b in blocks.available(kind) if b.key not in EXCLUDED}
    metric_ids = {pk for pk, _ in block_data.metric_choices(report)}
    notes, items, reasons, seen = [], [], {}, set()
    for raw in data.get("bloky") or []:
        if not isinstance(raw, dict):
            continue
        key = str(raw.get("blok") or "").strip()
        block = library.get(key)
        if block is None:
            if key not in EXCLUDED:
                notes.append(f"Blok „{key[:40]}“ v knihovně není – vynechán.")
            continue
        if key in seen and not block.multiple:
            continue
        seen.add(key)
        entry = {"id": f"n{len(items) + 1}", "blok": key, "zap": True,
                 "volby": block.clean_options(_options(block, raw.get("volby"), metric_ids)),
                 "duvod": ""}
        if not block.mandatory and not blocks.block_content(entry, report, context):
            notes.append(f"{block.label}: v této zprávě nemá obsah – vynechán.")
            continue
        if caption := blocks.CAPTIONS.get(key):
            entry["volby"][caption] = _sentence(raw.get("popisek"), MAX_CAPTION)
        reasons[entry["id"]] = _sentence(raw.get("proc"), MAX_REASON)
        items.append(entry)
    if not items:
        raise ProposalError("Model nenavrhl žádný blok z knihovny.")
    current = blocks.composition_of(report)
    own = [e for e in current if e["blok"] in EXCLUDED]
    composition = blocks.normalize(_keep_own_texts(items, own), kind)
    own_ids = {e["id"] for e in own}
    for entry in composition:
        if entry["id"] not in reasons:
            reasons[entry["id"]] = ("Vlastní text metodika – návrh ho ponechává."
                                    if entry["id"] in own_ids
                                    else "Povinná část zprávy – doplnila aplikace.")
    problems = caption_problems(composition, report, context, findings, facts, drop=True)
    for label, numbers in problems:
        notes.append(f"{label}: věta pod grafem zahozena – čísla {', '.join(numbers)} nejsou "
                     f"ve výsledcích.")
    present = {e["blok"] for e in composition}
    omitted = []
    for raw in data.get("vynechat") or []:
        if not isinstance(raw, dict):
            continue
        key = str(raw.get("blok") or "").strip()
        block = blocks.BLOCKS.get(key)
        if block is None or key in {o["blok"] for o in omitted}:
            continue
        if block.mandatory:
            notes.append(f"{block.label}: povinná část – zůstává (skrýt ji smí jen metodik "
                         f"s důvodem).")
            continue
        if key not in present:
            omitted.append({"blok": key, "nazev": block.label,
                            "proc": _sentence(raw.get("proc"), MAX_REASON)})
    return {"skladba": composition, "proc": reasons, "vynechat": omitted,
            "zamer": _sentence(data.get("zamer"), MAX_AIM), "poznamky": notes,
            "cisla": problems}


def _options(block, raw, metric_ids: set) -> dict:
    """Jen volby, které model smí nastavit; ukazatele jen ze změřených u sportovce."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for option in block.options:
        if option.key not in raw or not _model_sets(block.key, option):
            continue
        value = raw[option.key]
        if option.kind == "metrics":
            values = value if isinstance(value, (list, tuple)) else [value]
            value = [v for v in values if str(v).strip().isdigit() and int(v) in metric_ids]
        out[option.key] = value
    return out


def _keep_own_texts(items: list[dict], own: list[dict]) -> list[dict]:
    """Vlastní texty metodika z dosavadní skladby zůstanou (před citovanými zdroji)."""
    out = list(items)
    for entry in own:
        tail = next((i for i, e in enumerate(out) if e["blok"] in ("citace", "dolozka")),
                    len(out))
        out.insert(tail, dict(entry))
    return out


# --- kontrola čísel ve větách pod grafy ---------------------------------------------

SKIP_KEYS = {"svg", "figure", "figure_dark", "element_id"}


def caption_problems(composition, report, context, findings=None, facts=None, *,
                     drop: bool = False) -> list[tuple[str, list[str]]]:
    """
    Věty pod grafy (a nadpis vlastního grafu) s čísly, která nejsou ve faktech
    zprávy ani v datech bloku. ``drop`` = takovou větu rovnou zahodit (návrh
    modelu); u textu metodika jen upozornění.
    """
    if report.session_id is None and not report.is_period:
        return []
    if findings is None:
        findings, facts = narrative.report_facts(report)
    allowed = narrative.allowed_numbers(
        findings, blocks.filter_facts(facts, composition, report.session,
                                      kind=blocks.report_kind(report)))
    out = []
    for entry in composition:
        keys = []
        caption = blocks.CAPTIONS.get(entry["blok"])
        if caption and entry["volby"].get(caption):
            keys.append(caption)
        if entry["blok"] == "vlastni_graf" and entry["volby"].get("nadpis"):
            keys.append("nadpis")
        if not keys:
            continue
        numbers = set(allowed)
        _data_numbers(_block_data(entry, report, context), numbers)
        label = blocks.BLOCKS[entry["blok"]].label
        for key in keys:
            bad = narrative.unsupported_in(entry["volby"][key], numbers)
            if not bad:
                continue
            out.append((label if key != "nadpis" else f"{label} (nadpis)", bad))
            if drop:
                option = next(o for o in blocks.BLOCKS[entry["blok"]].options if o.key == key)
                entry["volby"][key] = option.default
    return out


def _block_data(entry, report, context):
    """Data, ze kterých blok kreslí graf – jejich čísla smí věta pod grafem použít."""
    if entry["blok"] == "vyvoj":
        return {k: context.get(k) for k in ("long_term", "trends", "goals")}
    if entry["blok"] == "postava":
        return {k: context.get(k) for k in ("asymmetries", "postava")}
    if entry["blok"] == "obdobi_vyvoj":
        return {k: context.get(k) for k in ("overview", "trends", "goals")}
    data = blocks.block_content(entry, report, context)
    return data if isinstance(data, (dict, list)) else None


def _data_numbers(obj, into: set, depth: int = 0) -> None:
    """Čísla z dat bloku (bez kresby SVG a dat grafů plotly)."""
    if depth > 8 or obj is None or isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        into.add(round(float(obj), 4))
    elif isinstance(obj, str):
        narrative._numbers_in(obj, into)
    elif isinstance(obj, dict):
        for key, value in obj.items():
            if str(key) in SKIP_KEYS or str(key).endswith("_svg"):
                continue
            _data_numbers(value, into, depth + 1)
    elif isinstance(obj, (list, tuple)):
        for value in obj:
            _data_numbers(value, into, depth + 1)
    elif dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        _data_numbers(vars(obj), into, depth + 1)


# --- rozhodnutí metodika ------------------------------------------------------------

def accept(report, *, user) -> list[dict]:
    """Přijmout návrh: skladba zprávy = návrh (dál se upravuje jako každá skladba)."""
    from .services import ReportError

    data = state(report)
    if not data or data.get("stav") != DONE:
        raise ReportError("Návrh skladby už neplatí – požádejte o nový.")
    if not report.is_editable:
        raise ReportError("Vydanou zprávu nelze upravit – vytvořte novou verzi.")
    if report.is_writing:
        raise ReportError("Model právě píše souhrn – návrh přijměte, až dopíše.")
    composition = blocks.normalize(data["skladba"], blocks.report_kind(report))
    report.composition = composition
    report.composition_source = f"návrh modelu {data.get('model') or ''}".strip()
    report.composition_proposal = {**data, "stav": ACCEPTED, "rozhodl": _name(user),
                                   "rozhodnuto": timezone.now().isoformat()}
    report.save(update_fields=["composition", "composition_source", "composition_proposal",
                               "updated_at"])
    return composition


def discard(report, *, user) -> None:
    from .services import ReportError

    data = state(report)
    if not data or data.get("stav") not in (DONE, FAILED):
        raise ReportError("Návrh skladby už neplatí.")
    report.composition_proposal = {**data, "stav": DISCARDED, "rozhodl": _name(user),
                                   "rozhodnuto": timezone.now().isoformat()}
    report.save(update_fields=["composition_proposal"])


# --- podoba pro skladatele ----------------------------------------------------------

def for_page(report, context=None) -> dict | None:
    """
    Návrh pro skladatele: bloky v pořadí s důvodem, větou pod grafem a změnou proti
    skladbě. Odebrané bloky jen ty, které by ve zprávě opravdu byly (mají obsah).
    """
    data = state(report)
    if not data or data.get("stav") not in (DONE, ACCEPTED):
        return data
    current = blocks.composition_of(report)
    on = {}
    for e in current:
        if e["zap"]:
            on.setdefault(e["blok"], e)
    proposed = {e["blok"] for e in data.get("skladba") or []}
    names = {}
    if "vlastni_graf" in proposed:
        from . import block_data

        names = dict(block_data.metric_choices(report))
    rows = []
    for entry in data.get("skladba") or []:
        block = blocks.BLOCKS.get(entry["blok"])
        if block is None:
            continue
        caption = blocks.CAPTIONS.get(block.key)
        before = on.get(block.key)
        change = ""
        if data["stav"] == DONE:
            if before is None:
                change = "pridava"
            elif _without(before["volby"], caption) != _without(entry["volby"], caption):
                change = "jinak"
        rows.append({"nazev": block.label, "blok": block.key,
                     "proc": (data.get("proc") or {}).get(entry["id"], ""),
                     "popisek": entry["volby"].get(caption, "") if caption else "",
                     "volby_txt": options_text(block, entry["volby"], names), "zmena": change})
    reasons = {o["blok"]: o["proc"] for o in data.get("vynechat") or []}
    removed = []
    if data["stav"] == DONE:
        for key, entry in on.items():
            if key in proposed:
                continue
            if context is not None and not blocks.block_content(entry, report, context):
                continue
            removed.append({"nazev": blocks.BLOCKS[key].label, "proc": reasons.get(key, "")})
    return {**data, "radky": rows, "odebira": removed}


def _without(volby: dict, key) -> dict:
    return {k: v for k, v in volby.items() if k != key}


def options_text(block, volby: dict, names: dict | None = None) -> str:
    """Volby, které se liší od výchozích, slovy („jen klíčové ukazatele; nejvýš grafů: 4“)."""
    def low(text: str) -> str:            # „Vysvětlivky (MDC, SWC)“ → „vysvětlivky (MDC, SWC)“
        return text[:1].lower() + text[1:]

    parts = []
    for option in block.options:
        value = volby.get(option.key, option.default)
        if option.kind in ("longtext",) or option.key == blocks.CAPTIONS.get(block.key):
            continue
        default = list(option.default) if isinstance(option.default, tuple) else option.default
        if value == default:
            continue
        if option.kind == "bool":
            parts.append(low(option.label) if value else f"bez: {low(option.label)}")
        elif option.kind == "choice":
            labels = dict(option.choices)
            parts.append(f"{low(option.label)}: {labels.get(value, value)}")
        elif option.kind == "int":
            parts.append(f"{low(option.label)}: {value}")
        elif option.kind == "metrics":
            parts.append(f"{low(option.label)}: "
                         + ", ".join((names or {}).get(pk, str(pk)) for pk in value))
        elif option.kind == "text" and value:
            parts.append(f"„{value}“")
    return "; ".join(parts)
