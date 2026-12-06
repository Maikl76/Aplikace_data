"""
Bloky zprávy – zpráva jako stavebnice.

Každá část zprávy je **blok**: má klíč, název, skupinu v knihovně, krátký
popis, volby a šablonu. Zpráva má **skladbu** – seznam bloků v pořadí, se
zapnutím, volbami a u povinných částí s důvodem skrytí::

    [{"id": "b1", "blok": "hlavicka", "zap": True, "volby": {...}, "duvod": ""}, ...]

Skladba vzniká ze šablony (sport × čtenář) nebo z výchozí skladby, která
odpovídá dosavadní pevné podobě zprávy; metodik ji u konceptu upraví.
Vydaná zpráva se už neupravuje, takže její skladba zůstává tak, jak byla.

Pojistky (platí pro šablony i pro úpravy u zprávy):

- hlavička je vždy první a doložka vždy poslední; citované zdroje jsou vždy,
  když zpráva nějaké cituje (souhrn na ně odkazuje čísly);
- nálezy a doporučení z pravidel jdou skrýt jen s důvodem, když nějaké jsou –
  důvod zůstane ve skladbě zprávy, v auditu a v detailu zprávy;
- hodnoticí věty s čísly dál dávají jen pravidla a text, který prošel
  kontrolou čísel (bloky jen ukazují data, nic nehodnotí po svém).
"""

from __future__ import annotations

from dataclasses import dataclass, field

TESTING = "testovani"

# skupiny knihovny bloků v pořadí, jak je ukazuje skladatel
GROUPS = ("Přehled", "Výsledky", "Vývoj", "Tělo", "Hodnocení", "Kontext", "Volné")

ALWAYS = "vzdy"            # nejde vypnout ani odebrat
WITH_REASON = "s_duvodem"  # vypnout jen s důvodem (když má obsah), odebrat ne


@dataclass(frozen=True)
class Option:
    """Volba bloku – jak se blok zobrazí (co ukázat, kolik, s čím srovnat)."""

    key: str
    label: str
    kind: str = "bool"          # bool | int | choice | text
    default: object = True
    choices: tuple = ()         # u choice: ((hodnota, popisek), ...)
    min: int = 0
    max: int = 0
    help: str = ""

    def clean(self, raw):
        """Hodnota z formuláře nebo ze šablony → platná hodnota (jinak výchozí)."""
        if self.kind == "bool":
            if isinstance(raw, bool):
                return raw
            return str(raw).strip().lower() in ("1", "true", "on", "ano")
        if self.kind == "int":
            try:
                value = int(str(raw).strip())
            except (TypeError, ValueError):
                return self.default
            return max(self.min, min(self.max, value)) if self.max else max(self.min, value)
        if self.kind == "choice":
            values = [v for v, _ in self.choices]
            return raw if raw in values else self.default
        if self.kind == "text":
            return " ".join(str(raw or "").split())[:200]
        return self.default


@dataclass(frozen=True)
class BlockType:
    key: str
    label: str
    group: str
    text: str                       # jedna věta do knihovny bloků
    template: str                   # šablona pro tisk a PDF
    kinds: tuple = (TESTING,)
    numbered: bool = True           # kapitola s číslem („3. Vývoj v čase“)
    mandatory: str = ""             # "" | ALWAYS | WITH_REASON
    fixed: str = ""                 # "" | "prvni" | "posledni"
    multiple: bool = False          # smí být ve zprávě víckrát (vlastní graf, text)
    options: tuple = field(default_factory=tuple)
    new: bool = False               # nový blok (v knihovně označený)

    @property
    def is_always(self) -> bool:
        return self.mandatory == ALWAYS

    @property
    def is_new(self) -> bool:
        return self.new

    def defaults(self) -> dict:
        return {o.key: o.default for o in self.options}

    def clean_options(self, raw: dict | None) -> dict:
        raw = raw or {}
        return {o.key: o.clean(raw[o.key]) if o.key in raw else o.default for o in self.options}


def _t(name: str) -> str:
    return f"reports/bloky/{name}.html"


BLOCKS: dict[str, BlockType] = {}


def register(block: BlockType) -> BlockType:
    BLOCKS[block.key] = block
    return block


register(BlockType(
    "hlavicka", "Hlavička", "Přehled",
    "Číslo zprávy, sportovec, sport, věk v den měření, datum a podmínky dne.",
    _t("hlavicka"), numbered=False, mandatory=ALWAYS, fixed="prvni",
    options=(Option("podminky", "Podmínky dne (fáze sezóny, únava, prostředí, dotazníky)"),)))
register(BlockType(
    "souhrn", "Souhrn", "Přehled",
    "Souvislý text o výsledcích – napíše ho model nebo šablona a upravíte ho v konceptu.",
    _t("souhrn")))
register(BlockType(
    "vysledky", "Výsledky testů", "Výsledky",
    "Tabulky všech testů dne: hodnota, minule, změna proti MDC, norma.",
    _t("vysledky"),
    options=(Option("jen_klicove", "Jen klíčové ukazatele", default=False),
             Option("co_znamenaji", "Co ukazatele znamenají (věty z Popisů pro klienta)"),
             Option("vysvetlivky", "Vysvětlivky k tabulkám (MDC, SWC, norma)"))))
register(BlockType(
    "vyvoj", "Vývoj v čase", "Vývoj",
    "Srovnání s výchozím měřením, se začátkem sezóny, s osobním maximem a za 12 měsíců; "
    "cíle a grafy vývoje.",
    _t("vyvoj"),
    options=(Option("tabulka", "Tabulka dlouhodobých srovnání"),
             Option("cile", "Cíle"),
             Option("grafy", "Grafy vývoje"),
             Option("max_grafu", "Nejvýš grafů", kind="int", default=8, min=1, max=12))))
register(BlockType(
    "postava", "Postava a stranové rozdíly", "Tělo",
    "Postava se změnami, stranami a složením těla; graf a tabulka asymetrií.",
    _t("postava"),
    options=(Option("postava", "Postava"),
             Option("asymetrie_graf", "Graf asymetrií"),
             Option("asymetrie_tabulka", "Tabulka asymetrií"))))
register(BlockType(
    "nalezy", "Nálezy", "Hodnocení",
    "Nálezy z pravidel laboratoře a nálezy bez doporučení (kontraindikace).",
    _t("nalezy"), mandatory=WITH_REASON))
register(BlockType(
    "doporuceni", "Doporučení", "Hodnocení",
    "Doporučení z pravidel, komentář diagnostika a plnění doporučení z minulé zprávy.",
    _t("doporuceni"), mandatory=WITH_REASON,
    options=(Option("minula", "Plnění doporučení z minulé zprávy"),)))
register(BlockType(
    "genetika", "Souvislost s genetickým vyšetřením", "Kontext",
    "Jen když má sportovec vydanou genetickou zprávu, souhlas a čtenář smí genetiku vidět.",
    _t("genetika")))
register(BlockType(
    "citace", "Citované zdroje", "Kontext",
    "Články, o které se opírají nálezy a souhrn, a omezení přenositelnosti.",
    _t("citace"), numbered=False, mandatory=ALWAYS))
register(BlockType(
    "dolozka", "Doložka", "Kontext",
    "Věta o posouzení kontraindikací lékařem a kdo zprávu vydal.",
    _t("dolozka"), numbered=False, mandatory=ALWAYS, fixed="posledni"))


# Výchozí skladba = dosavadní pevná podoba zprávy z testovacího dne.
DEFAULTS = {
    TESTING: ("hlavicka", "souhrn", "vysledky", "vyvoj", "postava", "nalezy", "doporuceni",
              "genetika", "citace", "dolozka"),
}


# Druhy zpráv, které mají šablony skladby (genetická zpráva má vlastní pevnou podobu).
TEMPLATE_KINDS = (TESTING,)
KIND_LABELS = {TESTING: "Zpráva z testovacího dne"}


def _preset(*entries) -> list[dict]:
    """Předvolba: klíče bloků, nebo (klíč, {volby}) – ostatní volby výchozí."""
    out = []
    for entry in entries:
        key, volby = (entry, {}) if isinstance(entry, str) else entry
        out.append(item(key, **volby))
    return out


def _presets_testing() -> list[tuple[str, str, list[dict]]]:
    return [
        ("vychozi", "Dosavadní podoba zprávy", _preset(*DEFAULTS[TESTING])),
        ("sportovec", "Pro sportovce – stručně a srozumitelně", _preset(
            "hlavicka", "souhrn",
            ("vyvoj", {"tabulka": False, "max_grafu": 4}),
            ("vysledky", {"jen_klicove": True, "vysvetlivky": False}),
            ("postava", {"asymetrie_tabulka": False}),
            "nalezy", "doporuceni", "citace", "dolozka")),
        ("trener", "Pro trenéra – výsledky, vývoj a co s tím", _preset(
            "hlavicka", "souhrn", "vysledky", "vyvoj", "postava", "nalezy", "doporuceni",
            "citace", "dolozka")),
        ("lekar", "Pro lékaře / fyzioterapeuta – nálezy a podrobnosti", _preset(
            "hlavicka", "souhrn", "nalezy", "doporuceni",
            ("vysledky", {"co_znamenaji": False}),
            "vyvoj", "postava", "genetika", "citace", "dolozka")),
    ]


def presets(kind: str) -> list[tuple[str, str]]:
    """Předvolby skladby pro editor šablony: [(klíč, popisek)]."""
    return [(key, label) for key, label, _ in _presets_testing()] if kind == TESTING else []


def preset(kind: str, key: str) -> list[dict]:
    for k, _, composition in (_presets_testing() if kind == TESTING else []):
        if k == key:
            return normalize_template(composition, kind)
    return default_composition(kind)


def normalize_template(items, kind: str = TESTING) -> list[dict]:
    """Skladba šablony: jako u zprávy, ale povinné části jsou vždy zapnuté (bez důvodu)."""
    composition = normalize(items, kind)
    for entry in composition:
        if BLOCKS[entry["blok"]].mandatory:
            entry["zap"], entry["duvod"] = True, ""
    return composition


def composition_for(organization, kind: str, audience: str, sport=None, *,
                    skip_own: bool = False) -> tuple[list[dict], str]:
    """
    Skladba pro nový koncept: šablona sportu → obecná šablona → výchozí skladba.
    Vrací (skladba, odkud je). ``skip_own`` = bez šablony téhož sportu (editor
    šablony ukazuje, co by platilo bez ní).
    """
    from .models import AUDIENCE_FOR, ReportTemplate

    templates = ReportTemplate.objects.filter(organization=organization, kind=kind,
                                              audience=audience).select_related("sport")
    if sport is not None and not skip_own:
        own = templates.filter(sport=sport).first()
        if own is not None:
            return normalize_template(own.composition, kind), f"šablona {own.label}"
    if sport is not None or not skip_own:
        general = templates.filter(sport__isnull=True).first()
        if general is not None:
            return (normalize_template(general.composition, kind),
                    f"obecná šablona {AUDIENCE_FOR.get(audience, '')}".strip())
    return default_composition(kind, audience), "výchozí skladba"


def available(kind: str) -> list[BlockType]:
    """Bloky, které jdou dát do zprávy daného druhu, v pořadí skupin knihovny."""
    blocks = [b for b in BLOCKS.values() if kind in b.kinds]
    return sorted(blocks, key=lambda b: GROUPS.index(b.group) if b.group in GROUPS else 99)


def library(kind: str) -> list[tuple[str, list[BlockType]]]:
    """Knihovna po skupinách: [(skupina, [bloky])]."""
    out = []
    for group in GROUPS:
        items = [b for b in available(kind) if b.group == group]
        if items:
            out.append((group, items))
    return out


def item(key: str, *, zap: bool = True, duvod: str = "", **volby) -> dict:
    block = BLOCKS[key]
    return {"id": "", "blok": key, "zap": zap, "volby": block.clean_options(volby),
            "duvod": duvod}


def default_composition(kind: str = TESTING, audience: str | None = None) -> list[dict]:
    return normalize([item(key) for key in DEFAULTS.get(kind, DEFAULTS[TESTING])], kind)


def normalize(items, kind: str = TESTING) -> list[dict]:
    """
    Skladba ze šablony, z formuláře nebo od modelu → platná skladba.

    Neznámé bloky a bloky jiného druhu zprávy se zahodí, jednorázový blok zůstane
    jen jednou, volby se ověří (chybějící = výchozí), povinné bloky se doplní
    a hlavička jde na začátek a doložka na konec. Každý blok dostane id.
    """
    out, seen, used_ids = [], set(), set()
    for raw in items or []:
        if not isinstance(raw, dict):
            continue
        block = BLOCKS.get(raw.get("blok"))
        if block is None or kind not in block.kinds:
            continue
        if not block.multiple and block.key in seen:
            continue
        seen.add(block.key)
        entry = {"id": str(raw.get("id") or ""), "blok": block.key,
                 "zap": True if block.is_always else bool(raw.get("zap", True)),
                 "volby": block.clean_options(raw.get("volby")),
                 "duvod": " ".join(str(raw.get("duvod") or "").split())[:300]}
        out.append(entry)
    # povinné bloky nesmí chybět (vypnout jde jen s důvodem, odebrat ne)
    defaults = DEFAULTS.get(kind, DEFAULTS[TESTING])
    for key in defaults:
        block = BLOCKS[key]
        if block.mandatory and key not in seen:
            position = _default_position(out, key, defaults)
            out.insert(position, item(key))
            seen.add(key)
    first = [e for e in out if BLOCKS[e["blok"]].fixed == "prvni"]
    last = [e for e in out if BLOCKS[e["blok"]].fixed == "posledni"]
    middle = [e for e in out if not BLOCKS[e["blok"]].fixed]
    out = first + middle + last
    # id: zachovat platná, chybějící nebo zdvojená doplnit
    for entry in out:
        if not entry["id"] or entry["id"] in used_ids:
            entry["id"] = _new_id(used_ids | {e["id"] for e in out})
        used_ids.add(entry["id"])
    return out


def _default_position(items, key, defaults) -> int:
    """Kam vložit chybějící povinný blok – za poslední blok, který mu ve výchozí skladbě předchází."""
    before = defaults[:defaults.index(key)]
    position = 0
    for index, entry in enumerate(items):
        if entry["blok"] in before:
            position = index + 1
    return position


def _new_id(taken: set) -> str:
    n = 1
    while f"b{n}" in taken:
        n += 1
    return f"b{n}"


def composition_of(report) -> list[dict]:
    """Skladba zprávy; starší zpráva bez skladby = výchozí skladba (dosavadní podoba)."""
    kind = report_kind(report)
    if report.composition:
        return normalize(report.composition, kind)
    return default_composition(kind, report.audience)


def report_kind(report) -> str:
    return TESTING


# --- obsah bloků: co blok ve zprávě má a jestli je co ukázat ------------------------

def has_content(key: str, context: dict) -> bool:
    """Má blok ve zprávě obsah? Prázdný povinný blok jde vypnout i bez důvodu."""
    if key == "nalezy":
        return bool(context.get("findings") or context.get("suppressed"))
    if key == "doporuceni":
        return bool(context.get("recommendations"))
    if key == "genetika":
        return bool(context.get("genetic_context"))
    if key == "citace":
        return bool(context.get("citations") or context.get("population_warnings"))
    return True


def needs_reason(entry: dict, context: dict) -> bool:
    """Vypnutí tohoto bloku chce důvod (povinná část, která má obsah)."""
    block = BLOCKS[entry["blok"]]
    return block.mandatory == WITH_REASON and has_content(block.key, context)


# blok bez dat se ve zprávě vůbec neukáže (ostatní ukážou „zatím není“)
SKIP_WHEN_EMPTY = {"genetika", "citace"}


def instances(report, context: dict) -> list[dict]:
    """
    Bloky k vykreslení v pořadí skladby: jen zapnuté a ty, které mají co ukázat.
    Kapitoly s číslem se čísluje průběžně – vypnutý blok číslo nezabere.
    """
    out, number = [], 0
    for entry in composition_of(report):
        block = BLOCKS[entry["blok"]]
        if not entry["zap"] and not block.is_always:
            continue
        if block.key in SKIP_WHEN_EMPTY and not has_content(block.key, context):
            continue
        if block.numbered:
            number += 1
        out.append({"id": entry["id"], "blok": block.key, "typ": block, "volby": entry["volby"],
                    "sablona": block.template, "cislo": number if block.numbered else None})
    return out


def hidden_with_reason(report) -> list[dict]:
    """Povinné části, které metodik skryl, s důvodem – do detailu zprávy a do přílohy."""
    out = []
    for entry in composition_of(report):
        block = BLOCKS[entry["blok"]]
        if block.mandatory == WITH_REASON and not entry["zap"]:
            out.append({"blok": block.key, "nazev": block.label, "duvod": entry["duvod"]})
    return out


# --- úpravy skladby ze skladatele ---------------------------------------------------

def from_post(post, kind: str) -> list[dict]:
    """
    Skladba z formuláře skladatele: řádky v pořadí, jak přišly (pořadí na
    stránce), u každého blok, zapnutí, volby a důvod skrytí.
    """
    items = []
    for row in post.getlist("radek"):
        key = post.get(f"{row}-blok", "")
        block = BLOCKS.get(key)
        if block is None:
            continue
        volby = {}
        for option in block.options:
            name = f"{row}-{option.key}"
            if option.kind == "bool":
                volby[option.key] = post.get(name) == "1"
            elif name in post:
                volby[option.key] = post.get(name)
        items.append({"id": row, "blok": key, "zap": post.get(f"{row}-zap") == "1",
                      "volby": volby, "duvod": post.get(f"{row}-duvod", "")})
    return normalize(items, kind)


def missing_reasons(composition: list[dict], context: dict) -> list[dict]:
    """Vypnuté povinné části s obsahem, u kterých chybí důvod."""
    return [e for e in composition
            if not e["zap"] and needs_reason(e, context) and not e["duvod"]]


def reasons_error(missing: list[dict]) -> str:
    names = ", ".join(BLOCKS[e["blok"]].label for e in missing)
    return (f"{names}: povinnou část zprávy jde skrýt jen s důvodem – napište ho do pole "
            "u bloku. Důvod zůstane v historii zprávy.")


def add(composition: list[dict], key: str, kind: str) -> list[dict]:
    """Přidá blok na konec (před citace a doložku); jednorázový blok, který už je, jen zapne."""
    block = BLOCKS.get(key)
    if block is None or kind not in block.kinds:
        return composition
    existing = next((e for e in composition if e["blok"] == key), None)
    if existing is not None and not block.multiple:
        existing["zap"] = True
        return normalize(composition, kind)
    tail = [i for i, e in enumerate(composition) if e["blok"] in ("citace", "dolozka")]
    position = tail[0] if tail else len(composition)
    composition = list(composition)
    composition.insert(position, item(key))
    return normalize(composition, kind)


def remove(composition: list[dict], entry_id: str, kind: str) -> list[dict]:
    """Odebere volitelný blok; povinný jen vypnout (s důvodem), odebrat ne."""
    out = [e for e in composition
           if not (e["id"] == entry_id and not BLOCKS[e["blok"]].mandatory)]
    return normalize(out, kind)


def mentions_hidden(report, context: dict) -> list[str]:
    """
    Skrytá povinná část, kterou dál zmiňuje souhrn nebo komentář (text vznikl
    před skrytím) – upozornění pro metodika, ať text upraví.
    """
    text = f"{report.summary}\n{report.custom_note}"
    hidden = {e["blok"] for e in composition_of(report) if not e["zap"]}
    out = []
    if "nalezy" in hidden and any(
            getattr(f, "text", "") and f.text in text
            for f in [*context.get("findings", []), *context.get("suppressed", [])]):
        out.append("Souhrn dál zmiňuje skryté nálezy – upravte ho na stránce zprávy.")
    if "doporuceni" in hidden and any(r and r in text for r in context.get("recommendations", [])):
        out.append("Souhrn dál zmiňuje skrytá doporučení – upravte ho na stránce zprávy.")
    return out


def summary_text(composition: list[dict]) -> str:
    """„Souhrn, Výsledky testů, …“ – zapnuté bloky do přehledu na detailu zprávy."""
    return ", ".join(BLOCKS[e["blok"]].label for e in composition
                     if e["zap"] and e["blok"] not in ("hlavicka", "dolozka"))
