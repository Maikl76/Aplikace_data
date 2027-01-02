"""
Co má klient dělat – nabídka doporučení na stránce zprávy (docs/zpravy.md).

Diagnostik nezačíná od prázdného pole: aplikace nabídne, co už ví, a on zaškrtne jedno
i víc, nebo napíše vlastní. Nabízí se

- doporučení z **pravidel** laboratoře (předvybraná; odškrtnuté = úprava zprávy „skryto“,
  stejně dohledatelná jako úprava kliknutím ve zprávě),
- **priority** z nároků sportu: cíl, proč, co dělat a co čekat (goal_plan.py; předvybrané ty,
  ke kterým je schválený plán nebo směr tréninku); obecnou radu z pravidla ke stejnému výsledku
  cíl s plánem nahradí,
- doporučení z **minulé zprávy** i s tím, jak se plnilo,
- návrh **jazykového modelu** (jen když ho někdo vyžádal; do zprávy až po zaškrtnutí).

Zprávu to mění pro všechny čtenáře stejně. Souvislost s genetikou se do společné nabídky
nedostane: trenér genetiku nevidí, a proto ji mají klient a lékař ve vlastní části zprávy.
"""

from __future__ import annotations

from . import adjust, markup
from .goal_plan import GOAL

RULE, PRIORITY, PREVIOUS, MODEL = "pravidlo", "priorita", "minule", "model"
LABELS = {RULE: "podle pravidla laboratoře", PRIORITY: "podle nároků sportu",
          PREVIOUS: "z minulé zprávy", MODEL: "návrh AI"}
MAX_TEXT = 2000


def _lines(text: str) -> str:
    """Text bez přebytečných mezer; řádky (Cíl, Proč, Co dělat, Co čekat) zůstanou."""
    lines = (" ".join(line.split()) for line in (text or "").splitlines())
    return "\n".join(line for line in lines if line)[:MAX_TEXT]


def _offer(kind: str, key, text: str, *, why: str = "", on: bool = False) -> dict:
    return {"klic": f"{kind}:{key}", "zdroj": kind, "text": _lines(text),
            "proc": why, "on": on, "popis": LABELS[kind]}


def offers(report, context: dict) -> list[dict]:
    """
    Nabídka k zaškrtnutí v pořadí: pravidla, priority sportu, návrh modelu, minulá zpráva;
    nakonec dřív vybraná doporučení, která se už nenabízejí (změnila se data nebo návrh).
    """
    planned, rules, replaced = planned_results(report, context), [], {}
    for i in context.get("advice_rules") or []:
        if goal := replaced_by(i, planned):
            replaced.setdefault(goal, []).append(f"„{i['text']}“")
        else:
            rules.append(_offer(RULE, i["key"], i["text"], why=i.get("why", ""),
                                on=not i["hidden"]))
    out = rules + _priorities(context)
    for item in out:
        if texts := replaced.get(item["klic"]):
            item["proc"] += f"; místo obecné rady z pravidla {', '.join(texts)}"
    out += [_offer(MODEL, n, text) for n, text in
            enumerate((report.advice_offer or {}).get("texty") or [], start=1)]
    out += _previous(context)
    if report.advice is not None:
        chosen = {a["klic"]: a for a in report.advice}
        for item in out:
            if item["zdroj"] != RULE:
                item["on"] = item["klic"] in chosen
                if item["on"]:
                    item["text"] = chosen[item["klic"]]["text"]
        known = {o["klic"] for o in out}
        out += [{**_offer(a.get("zdroj") if a.get("zdroj") in LABELS else MODEL, "", a["text"],
                          on=True), "klic": a["klic"]}
                for a in report.advice if a["klic"] not in known]
    return out


def planned_results(report, context: dict) -> dict:
    """{(ukazatel, strana): klíč doporučení} – ke kterým výsledkům dává zpráva cíl s plánem."""
    picked = {a["klic"] for a in chosen(report, context)}
    return {o["vysledek"]: o["klic"] for o in _priorities(context)
            if o["vysledek"] and o["klic"] in picked}


def replaced_by(rule_item: dict, planned: dict) -> str:
    """Klíč cíle, který o všech výsledcích pravidla říká totéž přesněji; s jeho odškrtnutím se
    rada z pravidla vrátí. Větu, kterou někdo přepsal, nenahradí nic."""
    goals = [planned.get(level, "") for level in rule_item["levels"]]
    return goals[0] if all(goals) and not rule_item["adjusted"] else ""


def _priorities(context: dict) -> list[dict]:
    """Priority z profilu sportu; předvybrané ty, které říkají i co dělat."""
    profile = context.get("sport_profile") or {}
    goals = {r["goal"]["text"]: r for r in profile.get("abilities") or [] if r.get("goal")}
    out = []
    for text in (profile.get("parts") or {}).get("priority") or []:
        name, _, direction = text.partition(":")
        on, notes, result = bool(direction.strip()), [], None
        if row := goals.get(text):             # závěr upravený člověkem cíl nemá, je to věta
            name, on, notes = row["ability"], row["goal"]["on"], row["goal"]["notes"]
            result = tuple(row["goal"].get("result") or ()) if row["goal"].get("planned") else None
        out.append({**_offer(PRIORITY, name.strip().lower()[:80], text, on=on,
                             why="; ".join(["rezerva vůči nárokům sportu", *notes])),
                    "vysledek": result})
    return out


def _previous(context: dict) -> list[dict]:
    """Doporučení z minulé zprávy (u souhrnu za období z posledního dne, který nějaká má)."""
    state = context.get("previous_recommendations")
    if state is None and (blocks := context.get("period_recommendations")):
        state = {"report": blocks[-1]["report"], "rows": blocks[-1]["rows"]}
    if not state:
        return []
    number, genetic = state["report"], _genetic_texts(state["report"])
    out = []
    for n, row in enumerate(state["rows"]):
        # cíl se počítá z dnešních výsledků znovu, ten z minula má stará čísla
        if not row["text"] or row["text"] in genetic or row["text"].startswith(f"{GOAL}: "):
            continue
        done = (row.get("label") or "").lower()
        out.append(_offer(PREVIOUS, f"{number.pk}:{row.get('index', n)}", row["text"],
                          why=done or "plnění zatím nikdo neposoudil"))
    return out


def _genetic_texts(report) -> set:
    """Další kroky souvislostí s genetikou z minulé zprávy – do společné nabídky nepatří."""
    return {c.get("doporuceni") for c in (report.snapshot or {}).get("connections") or []
            if c.get("genetika") and c.get("doporuceni")}


def chosen(report, context: dict) -> list[dict]:
    """Vybraná doporučení mimo pravidla: uložený výběr, nebo výchozí (priority se směrem)."""
    if report.advice is not None:
        return [{"klic": a["klic"], "text": a["text"], "zdroj": a.get("zdroj", "")}
                for a in report.advice]
    if not report.is_editable:
        return []                       # zpráva vydaná před touto nabídkou
    return [{"klic": o["klic"], "text": o["text"], "zdroj": o["zdroj"]}
            for o in _priorities(context) if o["on"]]


def own_lines(note: str) -> list[str]:
    """Vlastní doporučení po řádcích (řádek = jedno doporučení), bez odrážek."""
    return [line for raw in (note or "").splitlines() if (line := _clean(raw))]


def _clean(line: str) -> str:
    return line.strip().lstrip("•-–* ").strip()


# --- úprava jednoho doporučení kliknutím ve zprávě (apps.reports.edits) ----------------------------

OWN = "vlastni"


def own_key(line: str) -> str:
    return f"{OWN}:{markup.digest(line)}"


def own_items(report) -> list[dict]:
    """Vlastní doporučení s klíčem, tak jak je uvidí čtenář téhle zprávy."""
    lines = [{"klic": own_key(line), "text": line} for line in own_lines(report.custom_note)]
    return for_reader(lines, report.edits, kind=OWN)


def for_reader(items: list[dict], edits: dict, *, kind: str = adjust.RADA) -> list[dict]:
    """Doporučení mimo pravidla pro zprávu; s úpravami, které platí jen pro jejího čtenáře."""
    own, out = adjust.table(edits, adjust.RADA), []
    for item in items:
        edit, text = own.get(item["klic"]), item["text"]
        if edit and not adjust.same(edit.get("puvodni"), text):
            edit = None                                  # společné znění se mezitím změnilo
        if edit and edit["akce"] == adjust.SKRYT:
            continue
        out.append({"druh": kind, "key": item["klic"], "why": "", "original": text,
                    "text": edit["text"] if edit else text, "adjusted": bool(edit)})
    return out


def text_of(report, key: str) -> str | None:
    """Společné znění doporučení podle klíče; None = ve zprávě není."""
    if key.startswith(f"{OWN}:"):
        return next((line for line in own_lines(report.custom_note) if own_key(line) == key), None)
    return next((a["text"] for a in _picked(report) if a["klic"] == key), None)


def _picked(report) -> list[dict]:
    from . import services

    return chosen(report, services.report_context(report) if report.advice is None else {})


def rewrite(report, key: str, text: str) -> str | None:
    """
    Přepíše doporučení pro všechny čtenáře; prázdný text ho ze zprávy odebere (v nabídce zůstane
    nezaškrtnuté). Vrací předchozí znění, None = takové doporučení ve zprávě není.
    """
    text, before = _lines(text), text_of(report, key)
    if before is None:
        return None
    if key.startswith(f"{OWN}:"):
        lines = (report.custom_note or "").splitlines()
        at = next(i for i, raw in enumerate(lines) if _clean(raw) and own_key(_clean(raw)) == key)
        lines[at:at + 1] = [" ".join(text.split())] if text else []
        report.custom_note = "\n".join(lines).strip()
        report.save(update_fields=["custom_note", "updated_at"])
        return before
    picked = [{**a, "text": text if a["klic"] == key else a["text"]} for a in _picked(report)]
    store(report, [a for a in picked if a["text"]])
    return before


def store(report, picked: list[dict]) -> None:
    report.advice = picked
    # ve zprávě se uvede, že doporučení navrhl model – jen když se nějaké vybralo
    report.note_ai_model = ((report.advice_offer or {}).get("model", "")[:80]
                            if any(a["zdroj"] == MODEL for a in picked) else "")
    report.save(update_fields=["advice", "note_ai_model", "updated_at"])


def from_model(text: str) -> list[str]:
    """Návrh modelu po položkách: řádky s odrážkou, bez nich každý delší řádek."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    marked = [line for line in lines if line[0] in "•-–*"]
    return own_lines("\n".join(marked or [line for line in lines if len(line) > 20]))[:8]


def save(report, keys, *, context: dict, user) -> None:
    """
    Uloží výběr: ``keys`` = zaškrtnuté klíče nabídky. Doporučení z pravidla se odškrtnutím
    skryje jako úprava zprávy (kdo, kdy, proč) a zaškrtnutím vrátí; ostatní se uloží i se
    zněním, ať je pozdější změna katalogu ve zprávě nepřepíše.
    """
    keys, picked = set(keys), []
    for item in offers(report, context):
        on = item["klic"] in keys
        if item["zdroj"] != RULE:
            if on:
                picked.append({"klic": item["klic"], "text": item["text"], "zdroj": item["zdroj"]})
            continue
        key = item["klic"].split(":", 1)[1]
        if on == item["on"]:
            continue
        if on:
            adjust.revert(report, kind=adjust.DOPORUCENI, key=key)
        else:
            adjust.save(report, kind=adjust.DOPORUCENI, key=key, action=adjust.SKRYT,
                        original=item["text"], reason=adjust.NOT_CHOSEN, user=user,
                        label=f"doporučení z pravidla {key.split('|', 1)[0]}")
    store(report, picked)


def is_empty(report, context: dict) -> bool:
    """Zpráva neříká, co má klient dělat – před vydáním se na to stránka zeptá."""
    return not (context.get("recommendations") or own_lines(report.custom_note))


SHOWN_IN = ("co_s_tim", "doporuceni", "tym_vzkaz")        # části, ve kterých doporučení jsou


def removed_for(report) -> str:
    """
    Komu, kdo zprávu dostane, někdo vyřadil část s doporučeními: „klienta a trenéra“. Zaškrtnuté
    doporučení by se jinak ve zprávě neukázalo a nebylo by poznat proč.
    """
    from . import edits, readers
    from .models import AUDIENCE_FOR

    team = getattr(report, "is_team", False)
    out = []
    for reader in [report.audience] if team else readers.chosen(report):
        parts = [e for e in edits.composition(report, reader) if e["blok"] in SHOWN_IN]
        if any(e.get("duvod") for e in parts) and not any(e["zap"] for e in parts):
            out.append(AUDIENCE_FOR[reader].removeprefix("pro "))
    return " a ".join([", ".join(out[:-1]), out[-1]] if len(out) > 1 else out)
