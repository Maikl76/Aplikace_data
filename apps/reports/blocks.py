"""
Bloky zprávy – zpráva jako stavebnice.

Každá část zprávy je **blok**: má klíč, název, skupinu v knihovně, krátký
popis, volby a šablonu. Zpráva má **skladbu** – seznam bloků v pořadí, se
zapnutím, volbami a u skrytých povinných částí s poznámkou, kde ji někdo skryl::

    [{"id": "b1", "blok": "hlavicka", "zap": True, "volby": {...}, "duvod": ""}, ...]

Skladba vzniká ze šablony (sport × čtenář) nebo z výchozí skladby. Výchozí je pro klienta
a trenéra **krátká** (SHORT: to hlavní, co s tím, klíčové výsledky ve větách), pro lékaře
podrobná (DEFAULTS); podrobnou jde zapnout i ostatním. Vydaná zpráva se už neupravuje,
takže její skladba zůstává tak, jak byla.

Pojistky (platí pro šablony i pro úpravy u zprávy):

- hlavička je vždy první a doložka vždy poslední; citované zdroje jsou vždy,
  když zpráva nějaké cituje (souhrn na ně odkazuje čísly);
- nálezy a doporučení z pravidel jdou skrýt jen u jedné zprávy – kdo a kdy je skryl,
  zůstane ve skladbě zprávy, v auditu a v detailu zprávy; v krátké zprávě
  povinné části zastoupí jeden blok (``covers``), který jejich obsah nese;
- hodnoticí věty s čísly dál dávají jen pravidla a text, který prošel
  kontrolou čísel (bloky jen ukazují data, nic nehodnotí po svém).
"""

from __future__ import annotations

from dataclasses import dataclass, field

TESTING = "testovani"
PERIOD = "obdobi"          # souhrn za období (víc testovacích dnů)
TEAM = "tym"               # týmová zpráva pro trenéra (skupina za období)
BOTH = (TESTING, PERIOD)
ALL = (TESTING, PERIOD, TEAM)

# skupiny knihovny bloků v pořadí, jak je ukazuje Jak zpráva vypadá
GROUPS = ("Přehled", "Výsledky", "Vývoj", "Tělo", "Hodnocení", "Kontext", "Volné")

ALWAYS = "vzdy"            # nejde vypnout ani odebrat
WITH_REASON = "s_duvodem"  # vypnout jen u jedné zprávy (kdo a kdy, zapíše aplikace), odebrat ne


@dataclass(frozen=True)
class Option:
    """Volba bloku – jak se blok zobrazí (co ukázat, kolik, s čím srovnat)."""

    key: str
    label: str
    kind: str = "bool"          # bool | int | choice | text | longtext | metrics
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
        if self.kind == "longtext":
            return str(raw or "").replace("\r\n", "\n").strip()[:2000]
        if self.kind == "metrics":
            values = raw if isinstance(raw, (list, tuple)) else [raw]
            out = []
            for value in values:
                try:
                    number = int(str(value).strip())
                except (TypeError, ValueError):
                    continue
                if number not in out:
                    out.append(number)
            return out[:6]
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
    covers: tuple = ()              # bloky, jejichž obsah nese (krátká zpráva) – ty už netřeba

    @property
    def is_always(self) -> bool:
        return self.mandatory == ALWAYS

    def defaults(self) -> dict:
        return {o.key: o.default for o in self.options}

    def clean_options(self, raw: dict | None) -> dict:
        raw = raw or {}
        return {o.key: o.clean(raw[o.key]) if o.key in raw
                else (list(o.default) if o.kind == "metrics" else o.default)
                for o in self.options}


def _t(name: str) -> str:
    return f"reports/bloky/{name}.html"


def _caption(*, above: bool = False) -> Option:
    """
    Věta ke grafu – napíše ji model v návrhu skladby (s kontrolou čísel), nebo metodik.
    U bloku s více grafy (vývoj, postava) stojí nad grafy, jinak pod grafem.
    """
    if above:
        return Option("popisek", "Věta ke grafům", kind="longtext", default="",
                      help="Jedna věta pro čtenáře nad grafy bloku: co je na nich nejdůležitější. "
                           "Navrhne ji model v návrhu částí (jen s čísly z výsledků), nebo ji "
                           "napíšete sami.")
    return Option("popisek", "Věta pod grafem", kind="longtext", default="",
                  help="Jedna věta pro čtenáře: co je na grafu nejdůležitější. Navrhne ji model "
                       "v návrhu částí (jen s čísly z výsledků), nebo ji napíšete sami.")


BLOCKS: dict[str, BlockType] = {}


def register(block: BlockType) -> BlockType:
    BLOCKS[block.key] = block
    return block


register(BlockType(
    "hlavicka", "Hlavička", "Přehled",
    "Číslo zprávy, klient, sport, věk v den měření, datum a podmínky dne.",
    _t("hlavicka"), numbered=False, mandatory=ALWAYS, fixed="prvni",
    options=(Option("podminky", "Podmínky dne (fáze sezóny, únava, prostředí, dotazníky)"),
             Option("strucna", "Stručně na jeden řádek místo tabulky", default=False))))
register(BlockType(
    "hlavni", "To hlavní", "Přehled",
    "Krátký text na začátku: co je nejdůležitější. Píše se na stránce zprávy (Co je hlavní?).",
    _t("hlavni"), kinds=BOTH, numbered=False,
    covers=("souhrn", "naroky", "vyvoj", "postava", "obdobi_doporuceni")))
register(BlockType(
    "co_s_tim", "Co s tím", "Hodnocení",
    "Vybraná doporučení a vlastní text (Co má dělat?), s důvodem, když ho text nahoře neříká. "
    "Zastoupí Nálezy a Doporučení: nález, na který se nedoporučuje nic, tu zůstane jako věta.",
    _t("co_s_tim"), kinds=BOTH, numbered=False, covers=("nalezy", "doporuceni")))
register(BlockType(
    "produkty", "Co klient absolvoval a co dostává", "Přehled",
    "Produkty dne (Metodika testování → Produkty): co klient absolvoval a co dostává. "
    "Zpráva jimi začíná; den bez produktů část nemá.",
    _t("produkty"), numbered=False, mandatory=ALWAYS))
register(BlockType(
    "souhrn", "Souhrn", "Přehled",
    "Souvislý text o výsledcích – týž jako To hlavní, upravíte ho na stránce zprávy.",
    _t("souhrn"), kinds=ALL))
register(BlockType(
    "naroky", "Co to znamená pro váš sport", "Přehled",
    "Silné stránky, rezervy, priority a co ověřit příště – podle nároků sportu klienta "
    "(Metodika testování → Sporty → sport → Na čem záleží). Bez nich se část neukáže.",
    _t("naroky"), mandatory=WITH_REASON,
    options=(Option("tabulka", "Tabulka schopností (důležitost, ukazatele, postavení)"),)))
register(BlockType(
    "vysledky", "Výsledky testů", "Výsledky",
    "Tabulky všech testů dne: hodnota, minule, změna proti MDC, norma.",
    _t("vysledky"),
    options=(Option("vety", "Výsledky ve větách (co znamenají, srovnání, změna)"),
             Option("jen_klicove", "Jen klíčové ukazatele", default=False),
             Option("co_znamenaji", "Co ukazatele znamenají (věty z Popisů pro klienta)"),
             Option("vysvetlivky", "Vysvětlivky k tabulkám (MDC, SWC, norma)"))))
register(BlockType(
    "vysledky_karty", "Co jsme naměřili", "Výsledky",
    "Klíčové výsledky jako karty: číslo, co znamená, je to hodně nebo málo, je změna skutečná. "
    "Všechny hodnoty si čtenář rozklikne ve svém účtu.",
    _t("vysledky_karty"), kinds=BOTH, numbered=False,
    options=(Option("nejvys", "Nejvýš karet", kind="int", default=12, min=1, max=24),)))
register(BlockType(
    "klicove_tabulka", "Hodnoty v tabulce", "Výsledky",
    "Klíčové ukazatele na jednom místě: hodnota, minule, změna a její posouzení, obě strany.",
    _t("klicove_tabulka"), numbered=False))
register(BlockType(
    "zony", "Tréninkové zóny", "Výsledky",
    "Prahy ze zátěžového testu (ventilační VT1 a VT2, laktátové LT1 a LT2) a tréninkové zóny "
    "v tepu a výkonu nebo rychlosti; graf průběhu testu (laktát, okysličení svalu SmO2). "
    "Jen u testů se zónami (Metodika testování → Další nastavení → Testy → Tréninkové zóny).",
    _t("zony"), mandatory=WITH_REASON,
    options=(Option("prahy", "Tabulka prahů"),
             Option("graf", "Graf průběhu testu (laktát, SmO2)"),
             Option("k_cemu", "K čemu zóny slouží (věty u zón)"))))
register(BlockType(
    "vyvoj", "Vývoj v čase", "Vývoj",
    "Srovnání s výchozím měřením, se začátkem sezóny, s osobním maximem a za 12 měsíců; "
    "cíle a grafy vývoje.",
    _t("vyvoj"),
    options=(Option("tabulka", "Tabulka dlouhodobých srovnání"),
             Option("cile", "Cíle"),
             Option("grafy", "Grafy vývoje"),
             Option("max_grafu", "Nejvýš grafů", kind="int", default=8, min=1, max=12),
             _caption(above=True))))
register(BlockType(
    "postava", "Postava a stranové rozdíly", "Tělo",
    "Postava se změnami, stranami a složením těla; graf a tabulka asymetrií.",
    _t("postava"),
    options=(Option("postava", "Postava"),
             Option("asymetrie_graf", "Graf asymetrií"),
             Option("asymetrie_tabulka", "Tabulka asymetrií"),
             _caption(above=True))))
register(BlockType(
    "nalezy", "Nálezy", "Hodnocení",
    "Nálezy z pravidel laboratoře a nálezy bez doporučení (kontraindikace).",
    _t("nalezy"), mandatory=WITH_REASON))
register(BlockType(
    "souvislosti", "Souvislosti mezi metodikami", "Hodnocení",
    "Nálezy pravidel, která spojují výsledky různých metodik (spiroergometrie, síla, "
    "dotazník, genotyp): co se sešlo, co z toho plyne, další krok a zdroje. Souvislost "
    "s genetikou jen pro čtenáře, který smí genetiku (klient, lékař se souhlasem).",
    _t("souvislosti"), mandatory=WITH_REASON))
register(BlockType(
    "doporuceni", "Doporučení", "Hodnocení",
    "Doporučení z pravidel, komentář diagnostika a plnění doporučení z minulé zprávy.",
    _t("doporuceni"), mandatory=WITH_REASON,
    options=(Option("minula", "Plnění doporučení z minulé zprávy"),)))
register(BlockType(
    "genetika", "Souvislost s genetickým vyšetřením", "Kontext",
    "Jen když má klient vydanou genetickou zprávu, souhlas a čtenář smí genetiku vidět.",
    _t("genetika")))
register(BlockType(
    "citace", "Citované zdroje", "Kontext",
    "Články, o které se opírají nálezy a souhrn, a omezení přenositelnosti.",
    _t("citace"), numbered=False, mandatory=ALWAYS))
register(BlockType(
    "dolozka", "Doložka", "Kontext",
    "Věta o posouzení kontraindikací lékařem a kdo zprávu vydal.",
    _t("dolozka"), kinds=ALL, numbered=False, mandatory=ALWAYS, fixed="posledni"))


# --- nové bloky -------------------------------------------------------------------

register(BlockType(
    "hlavni_zpravy", "3 hlavní zprávy", "Přehled",
    "Nejdůležitější věci na začátek: skutečné zlepšení a zhoršení (nad MDC), nález z pravidel, "
    "splněný cíl, osobní maximum, stranový rozdíl (u souhrnu za období změny za období a cíle).",
    _t("hlavni_zpravy"), kinds=ALL, numbered=False,
    options=(Option("pocet", "Kolik zpráv", kind="int", default=3, min=1, max=5),)))
register(BlockType(
    "profil", "Profil klienta", "Přehled",
    "Paprskový graf klíčových ukazatelů v percentilech normy nebo skupiny – silné a slabé "
    "stránky na jeden pohled (vně = lepší).",
    _t("profil"),
    options=(Option("srovnani", "Srovnat", kind="choice", default="norma",
                    choices=(("norma", "s normou (percentily)"),
                             ("skupina", "se skupinou – interní reference (čtvrtiny)"))),
             _caption())))
register(BlockType(
    "kvalita", "Kvalita měření", "Výsledky",
    "Počet pokusů, neplatné pokusy a shoda pokusů (rozptyl) u klíčových ukazatelů.",
    _t("kvalita")))
register(BlockType(
    "pripravenost", "Připravenost a dotazníky", "Hodnocení",
    "Semafor připravenosti dne a odpovědi v dotaznících za poslední testovací dny.",
    _t("pripravenost"),
    options=(Option("semafor", "Semafor připravenosti"),
             Option("dotazniky", "Dotazníky v čase"),
             Option("pocet_dnu", "Kolik posledních dnů", kind="int", default=6, min=2, max=12))))
register(BlockType(
    "skupina", "Postavení ve skupině", "Hodnocení",
    "Kde klient leží ve své skupině (interní reference): prostřední polovina skupiny, "
    "medián a počet – nikdy jednotliví klienti.",
    _t("skupina"), options=(_caption(),)))
register(BlockType(
    "akcni_plan", "Akční plán", "Hodnocení",
    "Co dělat do dalšího testování: termín, na co se zaměřit, doporučení a plnění minulých.",
    _t("akcni_plan"),
    options=(Option("tydnu", "Další testování", kind="choice", default="8",
                    choices=(("0", "bez termínu"), ("4", "za 4 týdny"), ("6", "za 6 týdnů"),
                             ("8", "za 8 týdnů"), ("12", "za 12 týdnů"))),
             Option("zamereni", "Na co se zaměřit (zhoršení, pod normou, strany, cíle)"),
             Option("minula", "Plnění minulých doporučení", default=False))))
register(BlockType(
    "priste", "Co příště", "Hodnocení",
    "Kdy přijít na další testování (podle plánu klienta nebo balíčku pro sport) a kde najde výsledky.",
    _t("priste"), kinds=BOTH, numbered=False))
register(BlockType(
    "jak_test_probiha", "Jak testy probíhají", "Kontext",
    "Co klient při testech dne dělá – věty z Popisů pro klienta.",
    _t("jak_test_probiha")))
register(BlockType(
    "qr", "Živá verze (QR kód)", "Kontext",
    "QR kód a adresa živé verze zprávy v portálu (grafy na dotek) – zpráva pro klienta "
    "a trenéra, s veřejnou adresou aplikace.",
    _t("qr"), numbered=False))
register(BlockType(
    "vlastni_graf", "Vlastní graf", "Volné",
    "Vyberete ukazatele, typ grafu (vývoj, sloupce, profil, dva ukazatele proti sobě) a s čím "
    "srovnat.",
    _t("vlastni_graf"), kinds=BOTH, multiple=True,
    options=(Option("nadpis", "Nadpis", kind="text", default="Vlastní graf"),
             Option("typ", "Typ grafu", kind="choice", default="vyvoj",
                    choices=(("vyvoj", "vývoj v čase"), ("sloupce", "sloupce: dnes, minule, "
                             "výchozí, maximum"), ("profil", "profil (percentily)"),
                             ("dva", "dva ukazatele proti sobě"))),
             Option("ukazatele", "Ukazatele", kind="metrics", default=(),
                    help="Bez výběru klíčové ukazatele dne. U „dva proti sobě“ první dva."),
             Option("srovnani", "Srovnat", kind="choice", default="norma",
                    choices=(("norma", "s normou"), ("vychozi", "s výchozím měřením"),
                             ("skupina", "se skupinou (u profilu)"), ("nic", "bez srovnání"))),
             Option("popis", "Věta pod grafem", kind="longtext", default="",
                    help="Napíšete sami, nebo ji navrhne model v návrhu částí (jen s čísly "
                         "z výsledků)."))))
register(BlockType(
    "text", "Vlastní text", "Volné",
    "Odstavec s vlastním nadpisem – poznámka metodika, kontext sezóny, vysvětlení.",
    _t("text"), kinds=ALL, multiple=True,
    options=(Option("nadpis", "Nadpis", kind="text", default="Poznámka"),
             Option("text", "Text", kind="longtext", default=""))))


# --- souhrn za období --------------------------------------------------------------

register(BlockType(
    "obdobi_hlavicka", "Hlavička", "Přehled",
    "Číslo zprávy, klient, sport, věk na konci období, období, dny měření a testy.",
    _t("obdobi_hlavicka"), kinds=(PERIOD,), numbered=False, mandatory=ALWAYS, fixed="prvni",
    options=(Option("strucna", "Stručně na jeden řádek místo tabulky", default=False),)))
register(BlockType(
    "obdobi_prehled", "Klíčové ukazatele za období", "Výsledky",
    "První a poslední hodnota v období, změna proti MDC, nejlepší hodnota v období a cíl.",
    _t("obdobi_prehled"), kinds=(PERIOD,),
    options=(Option("co_znamenaji", "Co ukazatele znamenají (věty z Popisů pro klienta)"),
             Option("vysvetlivky", "Vysvětlivky k tabulce (MDC, SWC, nejlepší v období)"))))
register(BlockType(
    "obdobi_hodnoty", "Hodnoty po měřeních", "Výsledky",
    "Tabulka ukazatel × testovací den – všechny hodnoty v období.",
    _t("obdobi_hodnoty"), kinds=(PERIOD,)))
register(BlockType(
    "obdobi_vyvoj", "Vývoj v období", "Vývoj",
    "Grafy vývoje klíčových ukazatelů v období (norma, cíl, začátek sezóny, pásmo MDC).",
    _t("obdobi_vyvoj"), kinds=(PERIOD,),
    options=(Option("max_grafu", "Nejvýš grafů", kind="int", default=12, min=1, max=12),
             _caption(above=True))))
register(BlockType(
    "obdobi_cile", "Cíle", "Vývoj",
    "Cíle klienta: cílová hodnota, aktuálně, kolik zbývá a posouzení.",
    _t("obdobi_cile"), kinds=(PERIOD,)))
register(BlockType(
    "obdobi_doporuceni", "Doporučení v období", "Hodnocení",
    "Doporučení z vydaných zpráv v období, jak se plnila, a komentář diagnostika.",
    _t("obdobi_doporuceni"), kinds=(PERIOD,), mandatory=WITH_REASON))


# --- týmová zpráva pro trenéra -----------------------------------------------------

register(BlockType(
    "tym_hlavicka", "Hlavička", "Přehled",
    "Číslo zprávy, skupina, trenér, období, počet klientů a testy.",
    _t("tym_hlavicka"), kinds=(TEAM,), numbered=False, mandatory=ALWAYS, fixed="prvni"))
register(BlockType(
    "tym_tabulka", "Přehled týmu", "Výsledky",
    "Klienti × klíčové ukazatele: poslední hodnota v období a změna proti minulému "
    "měření posouzená proti MDC.",
    _t("tym_tabulka"), kinds=(TEAM,),
    options=(Option("postaveni", "Barva podle postavení v týmu (od 4 hodnot)"),
             Option("vysvetlivky", "Vysvětlivky k tabulce"))))
register(BlockType(
    "tym_rozlozeni", "Rozložení týmu", "Výsledky",
    "U každého klíčového ukazatele hodnoty klientů v období, medián a prostřední "
    "polovina týmu.",
    _t("tym_rozlozeni"), kinds=(TEAM,), options=(_caption(),)))
register(BlockType(
    "tym_vzkaz", "Co má tým dělat", "Hodnocení",
    "Vzkaz trenérovi, který napíšete na stránce zprávy. Bez něj se část neukáže.",
    _t("tym_vzkaz"), kinds=(TEAM,), mandatory=WITH_REASON))
register(BlockType(
    "tym_pozor", "Na koho se zaměřit", "Hodnocení",
    "Klienti se skutečným zhoršením (nad MDC) a kdo v období chyběl.",
    _t("tym_pozor"), kinds=(TEAM,)))
register(BlockType(
    "tym_plan", "Další testování", "Hodnocení",
    "Kdy má který klient další měření: termín, po termínu, naplánováno.",
    _t("tym_plan"), kinds=(TEAM,)))


# Bloky s grafem a volba, do které patří věta pod graf (návrh modelu nebo metodik).
CAPTIONS = {"profil": "popisek", "vyvoj": "popisek", "postava": "popisek", "skupina": "popisek",
            "vlastni_graf": "popis", "obdobi_vyvoj": "popisek", "tym_rozlozeni": "popisek"}


# Podrobná skladba: všechny tabulky a grafy. Výchozí pro lékaře, pro ostatní na přání;
# zprávy vydané před krátkou podobou jsou podle ní.
DEFAULTS = {
    TESTING: ("hlavicka", "produkty", "souhrn", "naroky", "vysledky", "zony", "vyvoj", "postava",
              "nalezy", "souvislosti", "doporuceni", "genetika", "citace", "dolozka"),
    # = dosavadní pevná podoba souhrnu za období
    PERIOD: ("obdobi_hlavicka", "souhrn", "obdobi_prehled", "obdobi_hodnoty", "obdobi_vyvoj",
             "obdobi_cile", "obdobi_doporuceni", "dolozka"),
    TEAM: ("tym_hlavicka", "hlavni_zpravy", "souhrn", "tym_vzkaz", "tym_tabulka",
           "tym_rozlozeni", "tym_pozor", "tym_plan", "dolozka"),
}


# Krátká zpráva – výchozí pro klienta a trenéra: nejdřív to hlavní a co s tím, pak klíčové
# výsledky ve větách. (blok, {volby}) po čtenářích; bez obsahu se blok neukáže.
_SHORT_TESTING = (("hlavicka", {"strucna": True, "podminky": False}), "produkty", "hlavni",
                  "co_s_tim", "vysledky_karty")
_SHORT_TAIL = ("souvislosti", "priste", "genetika", "citace", "dolozka")
_SHORT_PERIOD = (("obdobi_hlavicka", {"strucna": True}), "hlavni", "co_s_tim", "vysledky_karty")
_PERIOD_CHARTS = ("obdobi_vyvoj", {"max_grafu": 4})
SHORT = {
    (TESTING, "sportovec"): (*_SHORT_TESTING, ("zony", {"prahy": False}), *_SHORT_TAIL),
    (TESTING, "trener"): (*_SHORT_TESTING, "klicove_tabulka", "zony", *_SHORT_TAIL),
    (PERIOD, "sportovec"): (*_SHORT_PERIOD, _PERIOD_CHARTS, "obdobi_cile", "priste", "dolozka"),
    (PERIOD, "trener"): (*_SHORT_PERIOD, "obdobi_hodnoty", _PERIOD_CHARTS, "obdobi_cile",
                         "obdobi_doporuceni", "priste", "dolozka"),
}


# Druhy zpráv, které mají šablony skladby (genetická zpráva má vlastní pevnou podobu).
TEMPLATE_KINDS = (TESTING, PERIOD, TEAM)
KIND_LABELS = {TESTING: "Zpráva z testovacího dne", PERIOD: "Souhrn za období",
               TEAM: "Týmová zpráva pro trenéra"}
# čtenáři, pro které má druh zprávy šablony (týmová zpráva je jen pro trenéra)
KIND_AUDIENCES = {TEAM: ("trener",)}


def _preset(*entries) -> list[dict]:
    """Předvolba: klíče bloků, nebo (klíč, {volby}) – ostatní volby výchozí."""
    out = []
    for entry in entries:
        key, volby = (entry, {}) if isinstance(entry, str) else entry
        out.append(item(key, **volby))
    return out


def _presets_testing() -> list[tuple[str, str, list[dict]]]:
    return [
        ("sportovec", "Krátká pro klienta – to hlavní, co s tím a výsledky ve větách",
         _preset(*SHORT[TESTING, "sportovec"])),
        ("trener", "Krátká pro trenéra – totéž a tabulka hodnot",
         _preset(*SHORT[TESTING, "trener"])),
        ("vychozi", "Podrobná – všechny tabulky a grafy", _preset(*DEFAULTS[TESTING])),
        ("lekar", "Pro lékaře / fyzioterapeuta – nálezy a podrobnosti", _preset(
            "hlavicka", "produkty", "souhrn", "nalezy", "souvislosti", "doporuceni", "naroky",
            ("vysledky", {"co_znamenaji": False}), ("zony", {"k_cemu": False}), "kvalita",
            "vyvoj", "postava", "pripravenost", "genetika", "citace", "dolozka")),
    ]


def _presets_period() -> list[tuple[str, str, list[dict]]]:
    return [
        ("sportovec", "Krátký pro klienta – co se za období změnilo a co s tím",
         _preset(*SHORT[PERIOD, "sportovec"])),
        ("trener", "Krátký pro trenéra – totéž, hodnoty po měřeních a plnění doporučení",
         _preset(*SHORT[PERIOD, "trener"])),
        ("vychozi", "Podrobný – všechny tabulky a grafy", _preset(*DEFAULTS[PERIOD])),
        ("lekar", "Pro lékaře / fyzioterapeuta – podrobné hodnoty", _preset(
            "obdobi_hlavicka", "souhrn", ("obdobi_prehled", {"co_znamenaji": False}),
            "obdobi_hodnoty", "obdobi_vyvoj", "obdobi_doporuceni", "dolozka")),
    ]


def _presets_team() -> list[tuple[str, str, list[dict]]]:
    return [
        ("vychozi", "Úplná týmová zpráva", _preset(*DEFAULTS[TEAM])),
        ("strucne", "Stručně – hlavní zprávy, tabulka, na koho se zaměřit", _preset(
            "tym_hlavicka", "hlavni_zpravy", "souhrn", "tym_vzkaz",
            ("tym_tabulka", {"vysvetlivky": False}),
            "tym_pozor", "dolozka")),
    ]


PRESETS = {TESTING: _presets_testing, PERIOD: _presets_period, TEAM: _presets_team}


def default_note(kind: str, audience: str) -> str:
    """Jednou větou, jak vypadá zpráva bez vlastní šablony (přehled Jak zpráva vypadá)."""
    if (kind, audience) not in SHORT:
        return "úplná týmová zpráva" if kind == TEAM else "podrobná, všechny tabulky a grafy"
    if kind == PERIOD:
        return "krátký: co se změnilo, co s tím a grafy" + (
            ", navíc hodnoty po měřeních" if audience == "trener" else "")
    return "krátká, 1 až 2 strany" + (
        " a tabulka hodnot navíc" if audience == "trener" else "")


def presets(kind: str) -> list[tuple[str, str]]:
    """Předvolby skladby pro editor šablony: [(klíč, popisek)]."""
    return [(key, label) for key, label, _ in PRESETS[kind]()] if kind in PRESETS else []


def preset(kind: str, key: str) -> list[dict]:
    for k, _, composition in (PRESETS[kind]() if kind in PRESETS else []):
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


DEFAULT_SOURCE = "výchozí podoba"
MAX_TITLE = 120
OLD_DEFAULT_SOURCE = "výchozí skladba"      # tak se jmenovala u zpráv z doby před krátkou podobou


def composition_for(organization, kind: str, audience: str, sport=None, *, products=(),
                    skip_own: bool = False) -> tuple[list[dict], str]:
    """
    Skladba pro nový koncept: šablona produktu dne (u víc produktů první v pořadí, který
    šablonu má) → šablona sportu → obecná šablona → výchozí skladba. Vrací (skladba,
    odkud je). ``skip_own`` = bez nejkonkrétnější vlastní šablony – produktu, nebo
    sportu (editor šablony ukazuje, co by platilo bez ní).
    """
    from .models import AUDIENCE_FOR, ReportTemplate

    templates = ReportTemplate.objects.filter(organization=organization, kind=kind,
                                              audience=audience).select_related("sport",
                                                                                "product")
    if products:
        if not skip_own:
            by_product = {t.product_id: t for t in templates.filter(product__in=list(products))}
            for product in products:
                if (own := by_product.get(product.pk)) is not None:
                    return normalize_template(own.composition, kind), f"podoba {own.label}"
        skip_own = False                      # bez šablony produktu platí sport a obecná
    templates = templates.filter(product__isnull=True)
    if sport is not None and not skip_own:
        own = templates.filter(sport=sport).first()
        if own is not None:
            return normalize_template(own.composition, kind), f"podoba {own.label}"
    if sport is not None or not skip_own:
        general = templates.filter(sport__isnull=True).first()
        if general is not None:
            return (normalize_template(general.composition, kind),
                    f"vlastní podoba pracoviště {AUDIENCE_FOR.get(audience, '')}".strip())
    return default_composition(kind, audience), DEFAULT_SOURCE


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
    """Výchozí skladba: krátká pro klienta a trenéra, jinak (i bez čtenáře) podrobná."""
    entries = SHORT.get((kind, audience)) or DEFAULTS.get(kind, DEFAULTS[TESTING])
    return normalize(_preset(*entries), kind)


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
        # vlastní nadpis části (přejmenovaná kliknutím ve zprávě)
        if title := " ".join(str(raw.get("nadpis") or "").split())[:MAX_TITLE]:
            entry["nadpis"] = title
        out.append(entry)
    # povinné bloky nesmí chybět (u jedné zprávy je jde vypnout, odebrat ne); v krátké zprávě
    # je zastoupí zapnutý blok, který jejich obsah nese
    defaults = DEFAULTS.get(kind, DEFAULTS[TESTING])
    covered = covered_by(out)
    for key in defaults:
        block = BLOCKS[key]
        if block.mandatory and key not in seen and key not in covered:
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


def is_decided(entry) -> bool:
    """
    Část ve zprávě je, nebo ji někdo ze zprávy vyřadil (má důvod). V obou případech o ní rozhodl
    člověk: vyřazenou část aplikace nedoplní ani nenahradí jinou se stejným obsahem.
    """
    return bool(entry["zap"] or entry.get("duvod"))


def covered_by(composition) -> set[str]:
    """Bloky, jejichž obsah nese jiný blok skladby (To hlavní, Co s tím) – i vyřazený ze zprávy."""
    return {key for e in composition if is_decided(e) for key in BLOCKS[e["blok"]].covers}


def is_short(composition) -> bool:
    """Krátká zpráva – má blok To hlavní (i vyřazený); kapitoly se v ní nečíslují."""
    return any(is_decided(e) and e["blok"] == "hlavni" for e in composition)


def _default_position(items, key, defaults) -> int:
    """Kam vložit chybějící povinný blok – za poslední blok, který mu ve výchozí skladbě předchází."""
    before = defaults[:defaults.index(key)]
    position = 0
    for index, entry in enumerate(items):
        if entry["blok"] in before:
            position = index + 1
    return position


def free_id(items) -> str:
    return _new_id({e["id"] for e in items})


def _new_id(taken: set) -> str:
    n = 1
    while f"b{n}" in taken:
        n += 1
    return f"b{n}"


def composition_of(report) -> list[dict]:
    """Skladba zprávy; starší vydaná zpráva bez skladby = podrobná (tak vypadaly všechny)."""
    kind = report_kind(report)
    if report.composition:
        out = normalize(report.composition, kind)
        if kind == TEAM and not report.is_editable:
            # týmová zpráva se kreslí ze skladby i po vydání: část, kterou při vydání neměla,
            # do ní dodatečně nepřibude
            had = {e.get("blok") for e in report.composition}
            out = [e for e in out if e["blok"] in had]
        return out
    return default_composition(kind, report.audience if report.is_editable else None)


def report_kind(report) -> str:
    if getattr(report, "is_team", False):
        return TEAM
    return PERIOD if getattr(report, "is_period", False) else TESTING


# --- obsah bloků: co blok ve zprávě má a jestli je co ukázat ------------------------

def has_content(key: str, context: dict) -> bool:
    """Má blok ve zprávě obsah? Prázdný povinný blok jde vypnout i bez důvodu."""
    if key == "nalezy":
        return bool(context.get("findings") or context.get("suppressed"))
    if key == "souvislosti":
        return bool(context.get("connections"))
    if key == "naroky":
        return bool(context.get("sport_profile"))
    if key == "zony":
        return bool(context.get("zony"))
    if key == "doporuceni":
        return bool(context.get("recommendations"))
    if key == "genetika":
        return bool(context.get("genetic_context"))
    if key == "hlavni":
        return bool((getattr(context.get("report"), "summary", "") or "").strip())
    if key == "postava":
        # nic na postavě a nic měřeného zvlášť vlevo a vpravo = kapitola by byla jen
        # věta „v tomto měření nejsou…“; čtenáři zprávy nic neříká
        return bool((context.get("postava") or {}).get("layers") or context.get("asymmetries"))
    if key == "citace":
        return bool(context.get("citations") or context.get("population_warnings"))
    if key == "obdobi_cile":
        return bool(context.get("goals"))
    if key == "obdobi_doporuceni":
        return bool(context.get("period_recommendations"))
    if key == "tym_plan":
        return bool((context.get("data") or {}).get("plan"))
    if key == "tym_vzkaz":
        return bool((getattr(context.get("report"), "custom_note", "") or "").strip())
    return True


# věta „nic tu není“ v části (třída prazdne) a seznam z podkladů zprávy, o kterém mluví
EMPTY_SENTENCES = {
    "nalezy": "findings", "doporuceni": "recommendations", "vysledky": "results",
    "vyvoj": "trends", "postava": "asymmetries", "obdobi_prehled": "overview",
    "obdobi_hodnoty": "overview", "obdobi_vyvoj": "trends",
    "tym_tabulka": "columns", "tym_pozor": "worse"}


def emptied(key: str, context: dict) -> bool:
    """
    Vyřadil člověk všechno, o čem část mluví? Věta „žádný výsledek nepřekročil hranice“ by
    pak nebyla pravda: nenapíše se a část, ve které nic dalšího není, se neukáže.
    """
    what, before = EMPTY_SENTENCES.get(key, ""), context.get("everything") or {}
    return bool(what and not context.get(what) and before.get(what))


def _something_else(key: str, context: dict, volby: dict) -> bool:
    """Má část, ze které někdo výsledky vyřadil, ještě co ukázat?"""
    if key == "nalezy":
        return bool(context.get("suppressed"))
    if key == "doporuceni":
        return bool((getattr(context.get("report"), "custom_note", "") or "").strip()
                    or volby.get("minula", True) and context.get("previous_recommendations"))
    if key == "vyvoj":
        return bool(volby.get("tabulka", True) and context.get("long_term")
                    or volby.get("cile", True) and context.get("goals"))
    if key == "postava":
        return bool((context.get("postava") or {}).get("layers"))
    if key == "tym_pozor":
        return bool((context.get("data") or {}).get("chybi"))
    return False


# blok bez dat se ve zprávě vůbec neukáže (ostatní ukážou „zatím není“)
SKIP_WHEN_EMPTY = {"genetika", "citace", "obdobi_cile", "tym_plan", "souvislosti", "postava",
                   "naroky", "zony", "hlavni", "tym_vzkaz"}


def _data_functions() -> dict:
    from . import block_data

    return {"hlavni_zpravy": block_data.highlights, "profil": block_data.profile,
            "vlastni_graf": block_data.custom_chart, "pripravenost": block_data.readiness,
            "skupina": block_data.group_position, "kvalita": block_data.quality,
            "akcni_plan": block_data.action_plan, "jak_test_probiha": block_data.test_descriptions,
            "qr": block_data.qr, "text": block_data.free_text,
            "tym_rozlozeni": block_data.team_distribution,
            "naroky": block_data.sport_demands, "produkty": block_data.products,
            "zony": block_data.zones, "co_s_tim": block_data.what_to_do,
            "vysledky_karty": block_data.key_results, "klicove_tabulka": block_data.key_table,
            "priste": block_data.next_time}


# proč nový blok v této zprávě nemá obsah – do okénka Přidat
EMPTY_NOTES = {
    "profil": "Klíčové ukazatele dne nemají normu (nebo skupinu v interní referenci).",
    "vlastni_graf": "Vybrané ukazatele nemají data do dne zprávy (u souhrnu za období jde jen "
                    "vývoj a dva ukazatele proti sobě).",
    "pripravenost": "Den nemá dotazník ani dost ukazatelů pro semafor.",
    "skupina": "Srovnání s našimi klienty není zapnuté, nebo je skupina klienta menší než minimum.",
    "kvalita": "Den nemá výsledky testů.",
    "akcni_plan": "Není co plánovat – bez termínu, doporučení i zaměření.",
    "jak_test_probiha": "Testy dne nemají popis – doplňte ho u výsledku v otázce Co to číslo znamená?",
    "qr": "Jen zpráva pro klienta nebo trenéra a jen s veřejnou adresou aplikace "
          "(PUBLIC_BASE_URL).",
    "text": "Text je prázdný.",
    "produkty": "Den nemá produkty – vybírají se při zakládání testovacího dne (Co budete "
                "měřit?), nebo v testovacím dni tlačítkem Přidat produkt.",
    "tym_rozlozeni": "Žádný ukazatel nemá v období aspoň dvě hodnoty.",
    "naroky": "Sport nebo zaměření klienta nemá platné nároky sportu (Metodika testování → "
              "Sporty → sport → Na čem záleží).",
    "co_s_tim": "Zatím není vybrané ani napsané žádné doporučení.",
    "vysledky_karty": "Den nemá hodnotu žádného klíčového ukazatele.",
    "klicove_tabulka": "Den nemá hodnotu žádného klíčového ukazatele.",
    "priste": "Klient nemá plán dalšího testování (nastavuje se u balíčku pro sport nebo na kartě "
              "klienta).",
    "zony": "Den nemá test s tréninkovými zónami, nebo test zatím nemá prahy ani stupně "
            "(Metodika testování → Další nastavení → Testy → test → Tréninkové zóny).",
    "souvislosti": "U tohoto dne nesedí žádné pravidlo, které spojuje víc metodik (souvislost "
                   "s genetikou jen ve zprávě pro klienta nebo lékaře s vydanou genetickou "
                   "zprávou a souhlasem).",
}


def block_content(entry: dict, report, context: dict):
    """Data bloku (nový blok) – None = v této zprávě nemá obsah; staré bloky → True/False."""
    function = _data_functions().get(entry["blok"])
    if function is None:
        return has_content(entry["blok"], context)
    cache = context.setdefault("_data_bloku", {})
    key = (entry["id"], entry["blok"], repr(sorted(entry["volby"].items())))
    if key not in cache:
        cache[key] = function(report, context, entry["volby"])
    return cache[key]


def instances(report, context: dict) -> list[dict]:
    """
    Bloky k vykreslení v pořadí skladby: jen zapnuté a ty, které mají co ukázat.
    Kapitoly s číslem se čísluje průběžně – vypnutý blok číslo nezabere.
    """
    out, number = [], 0
    functions = _data_functions()
    composition = composition_of(report)
    numbered = not is_short(composition)         # krátká zpráva kapitoly nečísluje
    for entry in composition:
        block = BLOCKS[entry["blok"]]
        if not entry["zap"] and not block.is_always:
            continue
        if block.key in SKIP_WHEN_EMPTY and not has_content(block.key, context):
            continue
        by_hand = emptied(block.key, context)
        if by_hand and not _something_else(block.key, context, entry["volby"]):
            continue
        data = None
        if block.key in functions:
            data = block_content(entry, report, context)
            if not data:
                continue                 # nový blok bez dat se ve zprávě neukáže
        if block.numbered:
            number += 1
        out.append({"id": entry["id"], "blok": block.key, "typ": block, "volby": entry["volby"],
                    "sablona": block.template,
                    "cislo": number if block.numbered and numbered else None, "data": data,
                    "vyprazdnena": by_hand})
    # akční plán odkáže na kapitolu s doporučeními (když ve zprávě je)
    chapter = next((b["cislo"] for b in out if b["blok"] == "doporuceni"), None)
    for b in out:
        if b["blok"] == "akcni_plan":
            b["data"] = {**b["data"], "chapter": chapter}
    return out


def hidden_with_reason(report) -> list[dict]:
    """Povinné části, které někdo skryl – do detailu zprávy a do přílohy."""
    out = []
    for entry in composition_of(report):
        block = BLOCKS[entry["blok"]]
        if block.mandatory == WITH_REASON and not entry["zap"]:
            out.append({"blok": block.key, "nazev": block.label, "duvod": entry["duvod"]})
    return out


# --- úpravy skladby z formuláře -----------------------------------------------------

def from_post(post, kind: str) -> list[dict]:
    """
    Skladba z formuláře Jak zpráva vypadá: řádky v pořadí, jak přišly (pořadí na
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
            elif option.kind == "metrics":
                volby[option.key] = post.getlist(name)
            elif name in post:
                volby[option.key] = post.get(name)
        items.append({"id": row, "blok": key, "zap": post.get(f"{row}-zap") == "1",
                      "volby": volby, "duvod": post.get(f"{row}-duvod", "")})
    return normalize(items, kind)


def options_from_post(post, key: str, *, skip=()) -> dict:
    """Nastavení části z okénka na stránce zprávy (pole „v-…“); co v okénku nebylo, chybí."""
    block, out = BLOCKS.get(key), {}
    for option in block.options if block else ():
        name = f"v-{option.key}"
        if option.key in skip:
            continue
        if option.kind == "metrics":
            if f"{name}-je" in post:
                out[option.key] = post.getlist(name)
        elif option.kind == "bool":
            if f"{name}-je" in post:
                out[option.key] = post.get(name) == "1"
        elif name in post:
            out[option.key] = post.get(name)
    return {k: block.clean_options({k: v})[k] for k, v in out.items()} if block else {}


# Kam která část ve zprávě patří – podle toho se nově přidaná část zařadí (3 hlavní zprávy
# hned za hlavičku, akční plán za doporučení…). Vlastní graf a vlastní text tu nejsou: ty
# přijdou na konec (před citace a doložku) a metodik je posune šipkami, kam potřebuje.
NATURAL_ORDER = {
    TESTING: ("hlavicka", "produkty", "hlavni", "co_s_tim", "hlavni_zpravy", "souhrn", "profil",
              "naroky", "pripravenost", "vysledky_karty", "klicove_tabulka", "vysledky", "kvalita",
              "zony", "vyvoj", "postava", "skupina", "nalezy", "souvislosti", "doporuceni",
              "akcni_plan", "priste", "genetika", "jak_test_probiha", "qr", "citace", "dolozka"),
    PERIOD: ("obdobi_hlavicka", "hlavni", "co_s_tim", "hlavni_zpravy", "souhrn",
             "vysledky_karty", "obdobi_prehled",
             "obdobi_hodnoty", "obdobi_vyvoj", "obdobi_cile", "obdobi_doporuceni", "priste",
             "dolozka"),
    TEAM: ("tym_hlavicka", "hlavni_zpravy", "souhrn", "tym_vzkaz", "tym_tabulka",
           "tym_rozlozeni", "tym_pozor", "tym_plan", "dolozka"),
}


def _natural_position(composition: list[dict], key: str, kind: str) -> int:
    """
    Kam nový blok vložit: za poslední blok, který mu podle NATURAL_ORDER předchází, ale ne
    za první, který po něm následuje (když metodik bloky přeházel, nový se nezatoulá na konec).
    """
    order = NATURAL_ORDER.get(kind, ())
    if key not in order:
        tail = [i for i, e in enumerate(composition) if e["blok"] in ("citace", "dolozka")]
        return tail[0] if tail else len(composition)
    index = order.index(key)
    before, after = set(order[:index]), set(order[index + 1:])
    after_predecessor = max((i + 1 for i, e in enumerate(composition) if e["blok"] in before),
                            default=0)
    first_successor = min((i for i, e in enumerate(composition) if e["blok"] in after),
                          default=len(composition))
    return min(after_predecessor, first_successor)


def add(composition: list[dict], key: str, kind: str) -> list[dict]:
    """Přidá blok tam, kam ve zprávě patří; jednorázový blok, který už je, jen zapne."""
    block = BLOCKS.get(key)
    if block is None or kind not in block.kinds:
        return composition
    existing = next((e for e in composition if e["blok"] == key), None)
    if existing is not None and not block.multiple:
        existing["zap"] = True
        return normalize(composition, kind)
    composition = list(composition)
    composition.insert(_natural_position(composition, key, kind), item(key))
    return normalize(composition, kind)


def remove(composition: list[dict], entry_id: str, kind: str) -> list[dict]:
    """Odebere volitelný blok; povinný jde jen vypnout, odebrat ne."""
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
        out.append("Text dál zmiňuje nálezy, které ve zprávě nejsou. Upravte ho.")
    if "doporuceni" in hidden and any(r and r in text for r in context.get("recommendations", [])):
        out.append("Text dál zmiňuje doporučení, která ve zprávě nejsou. Upravte ho.")
    if "obdobi_doporuceni" in hidden and any(
            row["text"] and row["text"] in text
            for block in context.get("period_recommendations", []) for row in block["rows"]):
        out.append("Text dál zmiňuje doporučení z období, která ve zprávě nejsou. Upravte ho.")
    return out


# bloky souhrnu za období, které ukazují klíčové ukazatele (bez nich model hodnoty nedostane)
PERIOD_METRIC_BLOCKS = {"vysledky_karty", "obdobi_prehled", "obdobi_hodnoty", "obdobi_vyvoj",
                        "hlavni_zpravy", "vlastni_graf"}


def filter_facts(facts: dict, composition, session=None, kind: str = TESTING,
                 hidden=()) -> dict:
    """
    Fakta pro model jen z bloků, které ve zprávě jsou: skryté nálezy, doporučení,
    vývoj, cíle, asymetrie nebo podmínky dne model nedostane (a kontrola čísel je
    pak nepustí do textu). Nové bloky přidají svá fakta (semafor, další testování).
    U souhrnu za období skryté cíle a doporučení v období, bez bloků s ukazateli
    i klíčové ukazatele. ``hidden`` = výsledky vyřazené z téhle zprávy (semafor je nejmenuje).
    """
    if not composition:
        return facts
    composition = normalize(composition, kind)
    on = {e["blok"]: e for e in composition if e["zap"]}
    # krátká zpráva: text To hlavní smí mluvit o všem, co jeho blok zastupuje
    covered = covered_by(composition) - set(on)
    out = dict(facts)
    if kind == PERIOD:
        if "obdobi_cile" not in on:
            out.pop("cile", None)
        if "obdobi_doporuceni" not in on and "obdobi_doporuceni" not in covered:
            out.pop("doporuceni_v_obdobi", None)
        if not PERIOD_METRIC_BLOCKS & set(on):
            out.pop("klicove_ukazatele", None)
        return out

    def drop(*keys):
        for key in keys:
            out.pop(key, None)

    if "nalezy" not in on and "nalezy" not in covered:
        drop("nalezy", "nalezy_bez_doporuceni")
    if "souvislosti" not in on:
        drop("souvislosti")
    if "naroky" not in on and "naroky" not in covered:
        drop("profil_sportu")
    if "zony" not in on:
        drop("treninkove_zony")
    plan = on.get("akcni_plan")
    if "doporuceni" not in on:
        if "doporuceni" not in covered:
            drop("doporuceni_z_pravidel", "doporuceni_z_minula")
    elif not on["doporuceni"]["volby"].get("minula", True) and not (
            plan and plan["volby"].get("minula")):
        drop("doporuceni_z_minula")
    vyvoj = on.get("vyvoj")
    if vyvoj is None:
        if "vyvoj" not in covered:
            drop("vyvoj", "cile")
    else:
        if not vyvoj["volby"].get("cile", True):
            drop("cile")
        if not (vyvoj["volby"].get("tabulka", True) or vyvoj["volby"].get("grafy", True)):
            drop("vyvoj")
    postava = on.get("postava")
    if postava is None:
        if "postava" not in covered:
            drop("asymetrie")
    elif not (postava["volby"].get("asymetrie_graf", True)
              or postava["volby"].get("asymetrie_tabulka", True)):
        drop("asymetrie")
    hlavicka = on.get("hlavicka")
    if hlavicka is not None and not hlavicka["volby"].get("podminky", True) and "hlavni" not in on:
        drop("podminky")           # krátká zpráva je v hlavičce nemá, ale text o nich mluvit smí
    if session is not None:
        _add_new_facts(out, on, session, hidden)
    return out


def _add_new_facts(out: dict, on: dict, session, hidden=()) -> None:
    from datetime import timedelta

    ready = on.get("pripravenost")
    if ready is not None and ready["volby"].get("semafor", True):
        from apps.analytics import readiness

        if light := readiness.for_session(session):
            out["pripravenost"] = {"semafor": light["color"], "stav": light["label"],
                                   "signalu": light["count"], "posuzovano": light["evaluated"],
                                   "signaly": readiness.signals_text(light["signals"], hidden)}
    plan = on.get("akcni_plan")
    if plan is not None and (weeks := int(plan["volby"].get("tydnu") or 0)):
        day = session.date + timedelta(weeks=weeks)
        out["dalsi_testovani"] = {"do": f"{day.day}. {day.month}. {day.year}",
                                  "za_tydnu": weeks}


# klíče faktů, které skladba může odebrat (filter_facts)
FILTERED_FACTS = ("nalezy", "nalezy_bez_doporuceni", "doporuceni_z_pravidel",
                  "doporuceni_z_minula", "vyvoj", "cile", "asymetrie", "podminky")
PERIOD_FILTERED_FACTS = ("klicove_ukazatele", "cile", "doporuceni_v_obdobi")


def facts_signature(composition, kind: str = TESTING) -> str:
    """
    Otisk toho, co ze skladby určuje fakta pro souhrn (filter_facts a fakta nových
    bloků). Souhrn napsaný z jiného otisku dostal jiná fakta – metodik ho má nechat
    napsat znovu. Pořadí bloků, grafy, popisky ani volby tabulek otisk nemění.
    """
    import hashlib
    import json

    composition = normalize(composition, kind) if composition else default_composition(kind)
    keys = {PERIOD: PERIOD_FILTERED_FACTS, TEAM: ()}.get(kind, FILTERED_FACTS)
    kept = sorted(filter_facts(dict.fromkeys(keys, True), composition, kind=kind))
    on = {e["blok"]: e for e in composition if e["zap"]}
    extra = []
    ready = on.get("pripravenost")
    if ready is not None and ready["volby"].get("semafor", True):
        extra.append("pripravenost")
    plan = on.get("akcni_plan")
    if plan is not None and int(plan["volby"].get("tydnu") or 0):
        extra.append(f"dalsi_testovani:{plan['volby']['tydnu']}")
    # souvislosti mezi metodikami: otisk se mění jen skrytím bloku – zapnutý (výchozí)
    # blok nechá otisk konceptů z doby před ním beze změny
    if kind == TESTING and "souvislosti" not in on:
        extra.append("bez_souvislosti")
    # nároky sportu stejně: otisk mění jen skrytí bloku
    if kind == TESTING and "naroky" not in on and "naroky" not in covered_by(composition):
        extra.append("bez_naroku")
    # tréninkové zóny stejně (povinný blok – starší koncepty ho mají zapnutý)
    if kind == TESTING and "zony" not in on:
        extra.append("bez_zon")
    raw = json.dumps([kept, extra], ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def summary_text(composition: list[dict]) -> str:
    """„Souhrn, Výsledky testů, …“ – zapnuté bloky do přehledu na detailu zprávy."""
    return ", ".join(BLOCKS[e["blok"]].label for e in composition
                     if e["zap"] and e["blok"] not in ("hlavicka", "dolozka"))
