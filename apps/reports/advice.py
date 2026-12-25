"""
Co má klient dělat – nabídka doporučení na stránce zprávy (docs/zpravy.md).

Diagnostik nezačíná od prázdného pole: aplikace nabídne, co už ví, a on zaškrtne jedno
i víc, nebo napíše vlastní. Nabízí se

- doporučení z **pravidel** laboratoře (předvybraná; odškrtnuté = úprava zprávy „skryto“,
  stejně dohledatelná jako úprava ve skladateli),
- **priority** z nároků sportu se směrem tréninku ze schválených poznatků (předvybrané),
- doporučení z **minulé zprávy** i s tím, jak se plnilo,
- návrh **jazykového modelu** (jen když ho někdo vyžádal; do zprávy až po zaškrtnutí).

Zprávu to mění pro všechny čtenáře stejně. Souvislost s genetikou se do společné nabídky
nedostane: trenér genetiku nevidí, a proto ji mají klient a lékař ve vlastní části zprávy.
"""

from __future__ import annotations

from . import adjust

RULE, PRIORITY, PREVIOUS, MODEL = "pravidlo", "priorita", "minule", "model"
LABELS = {RULE: "podle pravidla laboratoře", PRIORITY: "podle nároků sportu",
          PREVIOUS: "z minulé zprávy", MODEL: "návrh jazykového modelu"}
MAX_TEXT = 1000


def _offer(kind: str, key, text: str, *, why: str = "", on: bool = False) -> dict:
    return {"klic": f"{kind}:{key}", "zdroj": kind, "text": " ".join((text or "").split())[:MAX_TEXT],
            "proc": why, "on": on, "popis": LABELS[kind]}


def offers(report, context: dict) -> list[dict]:
    """
    Nabídka k zaškrtnutí v pořadí: pravidla, priority sportu, návrh modelu, minulá zpráva;
    nakonec dřív vybraná doporučení, která se už nenabízejí (změnila se data nebo návrh).
    """
    out = [_offer(RULE, i["key"], i["text"], why=i.get("why", ""), on=not i["hidden"])
           for i in context.get("advice_rules") or []]
    out += _priorities(context)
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


def _priorities(context: dict) -> list[dict]:
    """Priority z profilu sportu; předvybrané ty, které říkají i směr tréninku."""
    profile = context.get("sport_profile") or {}
    out = []
    for text in (profile.get("parts") or {}).get("priority") or []:
        name, _, direction = text.partition(":")
        out.append(_offer(PRIORITY, name.strip().lower()[:80], text, on=bool(direction.strip()),
                          why="rezerva vůči nárokům sportu"))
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
        if not row["text"] or row["text"] in genetic:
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
        return [{"text": a["text"], "zdroj": a.get("zdroj", "")} for a in report.advice]
    if not report.is_editable:
        return []                       # zpráva vydaná před touto nabídkou
    return [{"text": o["text"], "zdroj": o["zdroj"]} for o in _priorities(context) if o["on"]]


def own_lines(note: str) -> list[str]:
    """Vlastní doporučení po řádcích (řádek = jedno doporučení), bez odrážek."""
    return [line for raw in (note or "").splitlines()
            if (line := raw.strip().lstrip("•-–* ").strip())]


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
    report.advice = picked
    # ve zprávě se uvede, že doporučení navrhl model – jen když se nějaké vybralo
    report.note_ai_model = ((report.advice_offer or {}).get("model", "")[:80]
                            if any(a["zdroj"] == MODEL for a in picked) else "")
    report.save(update_fields=["advice", "note_ai_model", "updated_at"])


def is_empty(report, context: dict) -> bool:
    """Zpráva neříká, co má klient dělat – před vydáním se na to stránka zeptá."""
    return not (context.get("recommendations") or own_lines(report.custom_note))
