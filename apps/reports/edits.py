"""
Úpravy zprávy z její stránky (docs/zpravy.md): jedno místo pro všechno, co jde kliknutím
změnit – u zprávy klienta, souhrnu za období i týmové zprávy.

- **text** – To hlavní, doporučení, nález, popis ukazatele i kterákoli další věta: přepsat,
  vyřadit, vrátit. Platí pro všechny čtenáře, kteří ten text ve zprávě mají, nebo jen pro
  jednoho (``only``).
- **vyřadit** jde i výsledek, celý test, graf, řádek a sloupec tabulky, v týmové zprávě klient
  a ukazatel. Co člověk vyřadí, zmizí a nic jiného se místo toho neukáže.
- **část** – nadpis, pořadí, nastavení, vyřazení a přidání; nese je skladba každého čtenáře.
- **krok zpět** – každá změna si zapamatuje, co přepsala (``Report.edit_steps``).

Číslo se opravuje u měření (apps.reports.corrections). Co se ve zprávě přepíše, propíše do
vykreslené zprávy apps.reports.markup – stejně na obrazovce, v tisku i v PDF.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from copy import copy, deepcopy
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import adjust, blocks, markup
from .models import AUDIENCE_FOR, Audience

MULTIPLE = tuple(key for key, block in blocks.BLOCKS.items() if block.multiple)
# část s vlastním textem nebo grafem má nadpis mezi svými volbami
OWN_TITLE = {"text", "vlastni_graf"}
RESULT_BLOCKS = ("vysledky_karty", "klicove_tabulka", "vysledky", "obdobi_prehled",
                 "obdobi_hodnoty", "tym_tabulka")
FINDING_BLOCKS = ("co_s_tim", "nalezy", "souvislosti")
PRINT_ONLY = {"qr": " je jen ve vytištěné zprávě"}
REASON = "skryto na stránce zprávy"       # důvod vyřazené části (kdo a kdy je v auditu)
EDITED = "(upraveno u zprávy)"

ADVICE, OWN, WHOLE_NOTE, OPTION = adjust.RADA, "vlastni", "vzkaz", "volba"
ADVISED = {adjust.DOPORUCENI, ADVICE, OWN, WHOLE_NOTE}       # co klient má dělat


class EditError(Exception):
    """Úprava nejde udělat; text chyby se ukáže na stránce zprávy."""


# --- vykreslení s úpravami ---------------------------------------------------------------------

def dress(html: str, report, context: dict, *, editing: bool = False) -> markup.Outcome:
    """Propíše úpravy do vykreslené zprávy, nebo ji (``editing``) připraví ke klikání."""
    if report.is_genetic:
        return markup.Outcome(html)
    composition, own = blocks.composition_of(report), report.edits
    names, extra = names_by_code(context), {}
    if editing:
        extra = {"hidden": _hidden_parts(report, context, composition),
                 "leftovers": _leftovers(own, context, composition),
                 "labels": {e["id"]: part_name(e) + PRINT_ONLY.get(e["blok"], "")
                            for e in composition if not blocks.BLOCKS[e["blok"]].fixed},
                 "removable": {e["id"] for e in composition
                               if not blocks.BLOCKS[e["blok"]].is_always}}
    out = markup.finish(
        html, sentences=own.get(adjust.VETA), elements=own.get(adjust.PRVEK),
        titles={e["id"]: e["nadpis"] for e in composition if e.get("nadpis")},
        multiple=MULTIPLE, editing=editing, names=names, results=RESULT_BLOCKS, **extra)
    if names:                 # texty týmové zprávy nesou kódy, jméno vidí jen ten, kdo smí
        out.html = markup.codes_in_html(out.html, names)
    return out


def names_by_code(context: dict) -> dict:
    """Týmová zpráva: jména klientů podle kódu, jak je vidí čtenář (jinde prázdné)."""
    names = context.get("jmena") or {}
    return {code: names.get(pk, code) for pk, code in (context.get("kody") or {}).items()}


def part_name(entry: dict) -> str:
    block = blocks.BLOCKS[entry["blok"]]
    if entry["blok"] in OWN_TITLE:
        return entry["volby"].get("nadpis") or block.label
    return entry.get("nadpis") or block.label


def _hidden_parts(report, context, composition) -> list[tuple[str, str, str]]:
    """
    Části, které jde vrátit: (id, název, za kterou viditelnou částí stály) – vyřazené a vypnuté,
    které mají co ukázat.
    """
    visible = {b["id"] for b in context.get("blocks") or []}
    out, after = [], next((e["id"] for e in composition if e["id"] in visible), "")
    for entry in composition:
        if entry["id"] in visible:
            after = entry["id"]
        elif not entry["zap"] and (entry.get("duvod")
                                   or blocks.block_content(entry, report, context)):
            out.append((entry["id"], part_name(entry), after))
    return out


def _leftovers(own: dict, context: dict, composition: list[dict]) -> list[tuple]:
    """
    Vyřazené výsledky, nálezy a popisy – zbude po nich řádek s tlačítkem Vrátit: u části, kam
    patří, a když z ní nic nezbylo, na místě, kde stála.
    """
    visible = {b["id"] for b in context.get("blocks") or []}
    shown = {e["blok"] for e in composition if e["id"] in visible}

    def place(where: tuple) -> tuple:
        before = ""
        for entry in composition:
            if shown & set(where) or entry["blok"] in where:
                break
            if entry["id"] in visible:
                before = entry["blok"]
        return (*where, before)

    places = {adjust.UKAZATEL: RESULT_BLOCKS, adjust.TEST: RESULT_BLOCKS,
              adjust.KLIENT: RESULT_BLOCKS, adjust.NALEZ: FINDING_BLOCKS,
              adjust.TEXT: RESULT_BLOCKS, adjust.POPIS: ("jak_test_probiha",)}
    words = {adjust.TEXT: "popis ", adjust.TEST: "test "}
    out = []
    for kind, where in places.items():
        for key, item in adjust.table(own, kind).items():
            if item["akce"] == adjust.SKRYT:
                out.append((kind, key, words.get(kind, "") + (item.get("nazev") or key),
                            place(where)))
    return out


# --- krok zpět -----------------------------------------------------------------------------------

TRACKED = ("summary", "summary_generated", "summary_edited", "summary_skladba", "summary_facts",
           "llm_model", "generation_note", "custom_note", "advice", "note_ai_model",
           "adjustments", "composition", "composition_source", "reader_compositions", "readers",
           "show_name", "conclusion")
MAX_STEPS = 40
SAME_TYPING = timedelta(seconds=90)           # psaní do jednoho pole je jeden krok


def _tracked(report) -> dict:
    return {name: deepcopy(getattr(report, name)) for name in TRACKED if hasattr(report, name)}


@contextmanager
def step(report, *, merge: str = "", numbers=None):
    """
    Zapamatuje, co změna přepsala. ``merge`` = psaní do téhož pole krátce po sobě je jeden krok,
    ``numbers`` = opravená čísla (vrátí je apps.reports.corrections).
    """
    before = _tracked(report)
    yield
    after = _tracked(report)
    changed = {name: value for name, value in before.items() if value != after[name]}
    if not changed and not numbers:
        return
    now = timezone.now()
    with transaction.atomic():         # kroky mohl mezitím přidat kolega nebo model na pozadí
        steps = _steps(report)
        last = steps[-1] if steps else None
        if merge and last and last.get("psani") == merge and now - _when(last) < SAME_TYPING:
            last["pole"] = {**changed, **last["pole"]}         # platí nejstarší podoba
            last["kdy"] = now.isoformat()
        else:
            entry = {"pole": changed, "kdy": now.isoformat(), "psani": merge}
            if numbers:
                entry["cisla"] = numbers
            steps.append(entry)
        report.edit_steps = steps[-MAX_STEPS:]
        report.save(update_fields=["edit_steps"])


def _steps(report) -> list:
    found = type(report).objects.select_for_update().only("edit_steps").get(pk=report.pk)
    return list(found.edit_steps or [])


def _when(entry: dict):
    from datetime import datetime

    return datetime.fromisoformat(entry["kdy"])


def undo(report, *, user, request=None) -> bool:
    """O krok zpět. Vrací, zda bylo co vracet."""
    if not report.is_editable:
        raise EditError(RELEASED)
    with transaction.atomic():
        steps = _steps(report)
        if not steps:
            return False
        last = steps.pop()
        if last.get("cisla"):
            from apps.core import access

            from . import corrections

            if not access.can(user, "measure"):
                raise EditError("Poslední krok je oprava naměřeného čísla. Vrátit ji smí jen "
                                "ten, kdo zadává měření.")
            corrections.restore(report, last["cisla"], request=request)
        for name, value in last["pole"].items():
            setattr(report, name, value)
        report.edit_steps = steps
        report.save(update_fields=[*last["pole"], "edit_steps", "updated_at"])
    return True


RELEASED = "Zpráva už je vydaná a nemění se. Opravu udělá nová verze."


def _editable(report) -> None:
    if not report.is_editable:
        raise EditError(RELEASED)
    if report.is_genetic:
        raise EditError("Genetická zpráva je ze schválených karet, přepsat v ní jde jen slovo "
                        "z laboratoře.")


# --- texty ------------------------------------------------------------------------------------------

def rewrite(report, *, kind: str, key: str, text: str, original: str = "", reader: str = "",
            only: bool = False, user=None) -> dict:
    """
    Nové znění textu. ``reader`` = čí podoba je na stránce vidět, ``only`` = jen pro něj.
    Vrací záznam do auditu.
    """
    _editable(report)
    text = (text or "").replace("\r\n", "\n").strip()
    reader = reader or report.audience
    if not text:
        return hide(report, kind=kind, key=key, original=original, reader=reader, only=only,
                    user=user)
    if kind == adjust.HLAVNI:
        return _main_text(report, text, reader, only)
    if kind in (ADVICE, OWN):
        return _advice(report, kind, key, text, reader, only, user)
    if kind == WHOLE_NOTE:
        report.custom_note = text
        report.save(update_fields=["custom_note", "updated_at"])
        return {"zmena": "vlastní doporučení", "nove": text}
    if kind == OPTION:
        return _option(report, key, text, reader)
    source = _source(report, kind, key, original, reader)
    saved = _adjust(report, kind=kind, key=key, action=adjust.PREPSAT, text=text,
                    original=source["puvodni"], label=source["nazev"], user=user,
                    genetic=bool(source.get("genetika")), only=reader if only else "")
    if not only:                      # společné znění nahradí i to, které měl čtenář vlastní
        adjust.revert(report, kind=kind, key=f"{key}@{reader}")
    return {"uprava": adjust.KINDS[kind], "polozka": source["nazev"], "akce": "přepsáno",
            "puvodni": source["puvodni"], "nove": saved["text"], "jen": saved.get("jen", "")}


def hide(report, *, kind: str, key: str, original: str = "", reader: str = "",
         only: bool = False, user=None) -> dict:
    """Text, výsledek, test, graf, řádek nebo sloupec vyřadit. Data zůstanou, jde to vrátit."""
    _editable(report)
    reader = reader or report.audience
    if kind in (ADVICE, OWN):
        return _advice(report, kind, key, "", reader, only, user)
    if kind == adjust.HLAVNI:
        raise EditError("To hlavní nemůže být prázdné. Celou část vyřadíte křížkem u jejího "
                        "nadpisu.")
    if kind == WHOLE_NOTE:
        report.custom_note = ""
        report.save(update_fields=["custom_note", "updated_at"])
        return {"zmena": "vlastní doporučení", "nove": ""}
    if kind == OPTION:
        return _option(report, key, "", reader)
    source = _source(report, kind, key, original, reader)
    _adjust(report, kind=kind, key=key, action=adjust.SKRYT, original=source["puvodni"],
            label=source["nazev"], user=user, only=reader if only else "")
    if not only:
        adjust.revert(report, kind=kind, key=f"{key}@{reader}")
    return {"uprava": adjust.KINDS[kind], "polozka": source["nazev"],
            "akce": adjust.ACTION_LABELS[adjust.SKRYT], "puvodni": source["puvodni"],
            "jen": reader if only else ""}


def has_other_readers(report, *, kind: str, key: str, reader: str) -> bool:
    """Má totéž ve zprávě i jiný čtenář? Křížek platí pro všechny a stránka to pak řekne."""
    if getattr(report, "is_team", False):
        return False
    if kind == "cast":
        block = _entry(composition(report, reader), key)["blok"]
    elif kind in (adjust.VETA, adjust.PRVEK):
        block = key.split("|")[0].split("#")[0]
    else:
        return True
    if block in MULTIPLE:
        return False
    others = [_same_part(composition(report, a), block, key) for a in Audience.values
              if a != reader]
    return any(entry and entry["zap"] for entry in others)


def only_here(report, *, kind: str, key: str, reader: str, user=None) -> dict:
    """Co je vyřazené všem, vyřadit jen čtenáři na stránce – ostatním se to vrátí."""
    _editable(report)
    if kind == "cast":
        block = _entry(composition(report, reader), key)["blok"]
        for who in Audience.values:
            items = composition(report, who)
            entry = _same_part(items, block, key)
            if who == reader or entry is None or entry["zap"] or entry["duvod"] != REASON:
                continue
            entry["zap"], entry["duvod"] = True, ""
            _store(report, who, items)
        return {"cast": blocks.BLOCKS[block].label, "zobrazena": False, "jen": reader}
    item = adjust.revert(report, kind=kind, key=key)
    if item is None:
        raise EditError("Tady už není co měnit. Obnovte prosím stránku.")
    _adjust(report, kind=kind, key=key, action=adjust.SKRYT, original=item.get("puvodni", ""),
            label=item.get("nazev", ""), user=user, only=reader)
    return {"uprava": adjust.KINDS[kind], "polozka": item.get("nazev") or key,
            "akce": adjust.ACTION_LABELS[adjust.SKRYT], "jen": reader}


def restore(report, *, kind: str, key: str, reader: str = "", user=None) -> dict:
    """
    Vrátí původní znění. Má-li čtenář vlastní úpravu, zmizí jen ta a platí zase společná.
    """
    _editable(report)
    reader = reader or report.audience
    base, own = adjust.split_key(key)
    tables = {OWN: ADVICE}
    kind = tables.get(kind, kind)
    for candidate in ([key] if own else [f"{base}@{reader}", base]):
        if (removed := adjust.revert(report, kind=kind, key=candidate)) is not None:
            return {"uprava_vracena": adjust.KINDS.get(kind, kind),
                    "polozka": removed.get("nazev") or base}
    raise EditError("Tady už není co vracet.")


def _adjust(report, **kwargs) -> dict:
    try:
        return adjust.save(report, **kwargs)
    except adjust.AdjustError as exc:
        raise EditError(str(exc)) from exc


def _source(report, kind: str, key: str, original: str, reader: str) -> dict:
    """Co se upravuje: název a původní znění – ověřené, ne podle toho, co poslal prohlížeč."""
    if kind == adjust.VETA:
        mark = markup.mark_of(key)
        block = key.split("|")[0].split("#")[0]
        if block not in blocks.BLOCKS or block in markup.FIXED and block not in (
                "hlavicka", "obdobi_hlavicka", "tym_hlavicka"):
            raise EditError("Tenhle text přepsat nejde.")
        if not original.strip() or (mark not in markup.NAMED and markup.digest(original) != mark):
            raise EditError("Text se mezitím změnil. Klikněte na něj prosím znovu.")
        return {"nazev": " ".join(original.split())[:120], "puvodni": original,
                "genetika": block == "souvislosti" and _genetic_finding(report, key)}
    if kind == adjust.PRVEK:
        return {"nazev": " ".join(original.split())[:120] or "graf", "puvodni": ""}
    if getattr(report, "is_team", False):
        from . import team

        found = team.resolve(report, kind, key)
    else:
        found = adjust.resolve(report, kind, key, reader)
    if found is None:
        raise EditError("Tahle část ve zprávě už není. Mohla zmizet po opravě hodnot.")
    return found


def _genetic_finding(report, key: str) -> bool:
    """Věta souvislosti s genetikou: projde stejnou kontrolou výroků a trenér ji nevidí."""
    from . import souvislosti

    if not getattr(report, "session_id", None):
        return False
    anchor = key.split("|", 1)[1].rsplit("|", 1)[0]
    return any(anchor.startswith(adjust.finding_key(f))
               for f in report.session.findings.select_related("rule")
               if souvislosti.is_genetic(f))


def _main_text(report, text: str, reader: str, only: bool) -> dict:
    """
    To hlavní je společný text (``summary``). Jen pro jednoho čtenáře: hlavní čtenář konceptu
    dostane nový text do ``summary`` a ostatním zůstane dosavadní jako jejich vlastní.
    """
    own = adjust.table(report.adjustments, adjust.HLAVNI)
    common = report.summary
    if only and reader != report.audience:
        _adjust(report, kind=adjust.HLAVNI, key="text", action=adjust.PREPSAT, text=text,
                original=common, label="To hlavní", only=reader)
        return {"zmena": f"To hlavní {AUDIENCE_FOR.get(reader, '')}", "nove": text}
    if only and common.strip():
        for other in Audience.values:
            if other != reader and f"text@{other}" not in own:
                _adjust(report, kind=adjust.HLAVNI, key="text", action=adjust.PREPSAT, text=common,
                        original=common, label="To hlavní", only=other)
    if not only:
        adjust.revert(report, kind=adjust.HLAVNI, key=f"text@{reader}")
    save_main(report, text)
    return {"zmena": "To hlavní", "nove": text}


def save_main(report, text: str) -> None:
    if getattr(report, "is_team", False):
        report.summary = text
        report.summary_edited = text != report.summary_generated.strip()
        report.save(update_fields=["summary", "summary_edited", "updated_at"])
        return
    from . import services

    services.save_edits(report, summary=text, custom_note=report.custom_note)


def _advice(report, kind: str, key: str, text: str, reader: str, only: bool, user) -> dict:
    """
    Doporučení mimo pravidla: vybraná z nabídky (``advice``) a vlastní řádky (``custom_note``).
    Prázdný text = vyřadit. Jen pro jednoho čtenáře jde o úpravu nad společným textem.
    """
    from . import advice

    if only:
        original = advice.text_of(report, key)
        if original is None:
            raise EditError("Tohle doporučení ve zprávě už není.")
        _adjust(report, kind=ADVICE, key=key, text=text, original=original, user=user,
                action=adjust.PREPSAT if text else adjust.SKRYT, label=original, only=reader)
        return {"uprava": "Doporučení", "puvodni": original, "nove": text, "jen": reader}
    before = advice.rewrite(report, key, text)
    if before is None:
        raise EditError("Tohle doporučení ve zprávě už není.")
    adjust.revert(report, kind=ADVICE, key=f"{key}@{reader}")
    return {"uprava": "Doporučení", "puvodni": before, "nove": text}


# --- části zprávy ---------------------------------------------------------------------------------

def composition(report, reader: str = "") -> list[dict]:
    """Skladba pro čtenáře – upravená, ze šablony, nebo výchozí."""
    if getattr(report, "is_team", False):
        return blocks.composition_of(report)
    from . import readers

    return readers.composition(report, reader or report.audience)[0]


def _readers(report, reader: str, only: bool) -> list[str]:
    """Komu změna části patří: všem, kdo ji mají, nebo jen čtenáři na stránce."""
    reader = reader or report.audience
    if only or getattr(report, "is_team", False):
        return [reader]
    return [reader] + [a for a in Audience.values if a != reader]


def _store(report, reader: str, items: list[dict]) -> None:
    kind = blocks.report_kind(report)
    items = blocks.normalize(items, kind)
    if getattr(report, "is_team", False) or (reader or report.audience) == report.audience:
        report.composition = items
        report.composition_source = _edited(report.composition_source or blocks.DEFAULT_SOURCE)
        report.save(update_fields=["composition", "composition_source", "updated_at"])
        return
    from . import readers

    source = readers.composition(report, reader)[1] or blocks.DEFAULT_SOURCE
    report.reader_compositions = {**(report.reader_compositions or {}), reader: {
        "skladba": items, "podle": _edited(source)}}
    report.save(update_fields=["reader_compositions", "updated_at"])


def _edited(source: str) -> str:
    return source if EDITED in source else f"{source} {EDITED}"[:150]


def _entry(items: list[dict], part: str) -> dict:
    entry = next((e for e in items if e["id"] == part), None)
    if entry is None:
        raise EditError("Tahle část ve zprávě už není. Obnovte prosím stránku.")
    return entry


def _same_part(items: list[dict], block: str, part: str) -> dict | None:
    """Táž část u jiného čtenáře (vlastní text a graf jsou u každého jiné)."""
    if block in MULTIPLE:
        return next((e for e in items if e["id"] == part and e["blok"] == block), None)
    return next((e for e in items if e["blok"] == block), None)


def rename(report, part: str, title: str, *, reader: str = "", only: bool = False) -> dict:
    """Vlastní nadpis části; prázdný = původní."""
    _editable(report)
    title = " ".join((title or "").split())[:blocks.MAX_TITLE]
    block = _entry(composition(report, reader), part)["blok"]
    for who in _readers(report, reader, only or block in MULTIPLE):
        items = composition(report, who)
        entry = _same_part(items, block, part)
        if entry is None:
            continue
        if block in OWN_TITLE:
            entry["volby"]["nadpis"] = title or blocks.BLOCKS[block].defaults()["nadpis"]
        else:
            entry["nadpis"] = title
        _store(report, who, items)
    return {"cast": blocks.BLOCKS[block].label, "nadpis": title or "původní"}


def show_part(report, part: str, on: bool, *, reader: str = "", only: bool = False) -> dict:
    """Celou část vyřadit, nebo ji vrátit."""
    _editable(report)
    block = _entry(composition(report, reader), part)["blok"]
    if blocks.BLOCKS[block].is_always and not on:
        raise EditError("Tahle část je ve zprávě vždy.")
    for who in _readers(report, reader, only or block in MULTIPLE):
        items = composition(report, who)
        entry = _same_part(items, block, part)
        if entry is None or entry["zap"] == on:
            continue
        if not on and block in MULTIPLE:
            items.remove(entry)                 # vlastní text nebo graf se rovnou odstraní
        else:
            entry["zap"], entry["duvod"] = on, "" if on else REASON
        _store(report, who, items)
    return {"cast": blocks.BLOCKS[block].label, "zobrazena": on}


def show_advice(report) -> dict:
    """Vrátí všem čtenářům části s doporučeními, které někdo vyřadil."""
    from .advice import SHOWN_IN

    _editable(report)
    for who in _readers(report, "", False):
        items = composition(report, who)
        gone = [e for e in items if e["blok"] in SHOWN_IN and not e["zap"] and e.get("duvod")]
        for entry in gone:
            entry["zap"], entry["duvod"] = True, ""
        if gone:
            _store(report, who, items)
    return {"cast": "doporučení", "zobrazena": True}


def move(report, part: str, direction: int, visible: list[str], *, reader: str = "") -> dict:
    """
    Posune část o jednu viditelnou výš (-1) nebo níž (+1). ``visible`` = id částí, jak jsou ve
    zprávě vidět; prázdné a skryté se přeskočí. Pořadí má každý čtenář svoje.
    """
    _editable(report)
    items = composition(report, reader)
    entry = _entry(items, part)
    movable = [i for i in visible
               if not blocks.BLOCKS[_entry(items, i)["blok"]].fixed]
    if part not in movable:
        raise EditError("Tahle část má ve zprávě pevné místo.")
    place = movable.index(part) + direction
    if 0 <= place < len(movable):
        neighbour = _entry(items, movable[place])
        items.remove(entry)
        items.insert(items.index(neighbour) + (1 if direction > 0 else 0), entry)
        _store(report, reader, items)
    return {"cast": blocks.BLOCKS[entry["blok"]].label, "posunuta": direction}


def add(report, block: str, after: str, *, reader: str = "", options: dict | None = None) -> str:
    """Přidá část za ``after`` (vyřazenou nebo prázdnou jen ukáže a přesune sem). Vrací její id."""
    _editable(report)
    kind = blocks.report_kind(report)
    found = blocks.BLOCKS.get(block)
    if found is None or kind not in found.kinds or found.fixed:
        raise EditError("Takovou část do zprávy přidat nejde.")
    items = composition(report, reader)
    entry = None if found.multiple else next((e for e in items if e["blok"] == block), None)
    if entry is not None:
        items.remove(entry)
        entry["zap"], entry["duvod"] = True, ""
    else:
        entry = blocks.item(block, **(options or {}))
        entry["id"] = blocks.free_id(items)
    place = next((i + 1 for i, e in enumerate(items) if e["id"] == after), len(items))
    items.insert(place, entry)
    _store(report, reader, items)
    return entry["id"]


def set_options(report, part: str, values: dict, *, reader: str = "", only: bool = False) -> dict:
    """Nastavení části (co ukázat, kolik, s čím srovnat)."""
    _editable(report)
    block = _entry(composition(report, reader), part)["blok"]
    for who in _readers(report, reader, only or block in MULTIPLE):
        items = composition(report, who)
        entry = _same_part(items, block, part)
        if entry is not None:
            entry["volby"] = blocks.BLOCKS[block].clean_options({**entry["volby"], **values})
            _store(report, who, items)
    return {"cast": blocks.BLOCKS[block].label, "nastaveni": values}


def _option(report, key: str, text: str, reader: str) -> dict:
    """Text, který je volbou části (věta pod grafem, vlastní text): klíč „část|volba“."""
    part, _, name = key.partition("|")
    entry = _entry(composition(report, reader), part)
    if name not in {o.key for o in blocks.BLOCKS[entry["blok"]].options
                    if o.kind in ("longtext", "text")}:
        raise EditError("Tuhle část zprávy takto upravit nejde.")
    if not text and entry["blok"] == "text":
        return show_part(report, part, False, reader=reader, only=True)
    return set_options(report, part, {name: text}, reader=reader)


# --- kontrola čísel ------------------------------------------------------------------------------

def written_texts(report, reader: str = "") -> list[str]:
    """
    Co do zprávy pro čtenáře napsal člověk přímo v ní: přepsané texty, vlastní nadpisy, vlastní
    části a věty u grafů – pro kontrolu genetiky u trenéra a nepřípustných výroků.
    """
    reader = reader or report.audience
    out = [item["text"] for items in adjust.for_reader(report.adjustments, reader).values()
           for item in items.values() if item.get("text") and not item.get("genetika")]
    for entry in composition(report, reader):
        if entry["zap"]:
            out.append(entry.get("nadpis", ""))
            out += [entry["volby"].get(o.key, "") for o in blocks.BLOCKS[entry["blok"]].options
                    if o.kind in ("text", "longtext")]
    return [text for text in out if text]


CODES = re.compile(r"\[\[[^\[\]]*\]\]")


def edited_texts(report) -> list[tuple[str, str]]:
    """
    (původní, nové znění) přepsaných textů, u kterých se hlídají čísla. Doporučení ne – dávky
    (3× týdně, 40 minut) ve výsledcích nejsou a být nemají.
    """
    out = []
    for kind, items in (report.adjustments or {}).items():
        if kind in ADVISED:
            continue
        out += [(CODES.sub("", i.get("puvodni", "")), CODES.sub("", i["text"]))
                for i in items.values() if i.get("text")]
    return out


def unsupported(report, texts, facts=None) -> list[str]:
    """
    Čísla v přepsaných textech, která nejsou ve výsledcích ani v původním znění. Jen upozornění:
    člověk může doplnit údaj, který aplikace nezná.
    """
    from . import narrative

    if not texts:
        return []
    if facts is None:
        facts = _facts(report)
    found = []
    for original, text in texts:
        allowed = set(narrative.ALWAYS_ALLOWED)
        narrative._numbers_in(facts, allowed)
        narrative._numbers_in(original, allowed)
        found += [n for n in narrative.unsupported_in(text, allowed) if n not in found]
    return found


def _facts(report):
    from . import narrative

    if getattr(report, "is_team", False):
        from . import team

        return team.facts(team.current_data(report))
    # bez dosavadních úprav, ať se číslo vepsané do nálezu nepotvrdí samo sebou
    bare = copy(report)
    bare.adjustments = {}
    findings, facts = narrative.report_facts(bare)
    return [facts, [f.values for f in findings], [f.text for f in findings]]
