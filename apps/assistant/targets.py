"""
Asistentka – cíle: stránky aplikace, na které smí odpověď odkázat.

Jazykový model nesmí vymýšlet adresy. V odpovědi smí použít jen značku
``[[cil:klíč]]`` s klíčem z tohoto seznamu; kód ji ověří a nahradí odkazem
„otevřít a ukázat“. Účet dostane jen cíle, na které má oprávnění.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.urls import NoReverseMatch, reverse

from apps.core import access


@dataclass(frozen=True)
class Target:
    key: str
    title: str
    url_name: str
    # klíč oprávnění (apps.core.access; „a|b“ = stačí jedno), prázdné = každý v laboratoři
    perm: str = ""
    selector: str = ""          # co na stránce zvýraznit


TARGETS = (
    Target("prehled", "Přehled – denní postup", "dashboard", selector="#pruvodce"),
    Target("sportovci", "Klienti", "subject_list"),
    Target("tym", "Týmový přehled", "team"),
    Target("individualni", "Individuální testování – založit testovací den", "session_create",
           "measure", "#hledat-sportovce"),
    Target("tymove", "Týmové testování", "today"),
    Target("testovani", "Přehled testování", "session_list"),
    Target("zpravy", "Zprávy – kdo čeká na zprávu a její vydání", "report_list",
           selector="#k-vydani"),
    Target("vydane", "Vydané zprávy – najít, vytisknout, opravit", "report_archive",
           selector="#vydane"),
    Target("zpravy_dalsi", "Zprávy – Další nastavení", "report_more"),
    Target("ulozene", "Uložené texty do zpráv", "saved_texts"),
    Target("sablony", "Jak zpráva vypadá – části pro klienta, trenéra a lékaře",
           "report_templates"),
    Target("ai", "Umělá inteligence ve zprávách – model a pokyny", "ai_settings", "manage"),
    Target("genetika", "Genetika – klienti, výsledky a zprávy", "genetics_clients", "genetics",
           "#klienti"),
    Target("geny", "Genetika – geny a co o nich zpráva řekne", "genetics_genes",
           selector="#geny"),
    Target("genetika_zapis", "Genetika – jak laboratoř píše výsledky", "genetics_lab"),
    Target("genetika_dalsi", "Genetika – Další nastavení", "genetics_more"),
    Target("genetika_navod", "Jak funguje genetika", "genetics_guide"),
    Target("oblasti", "Genetika – kdo za geny odpovídá", "genetics_setup_guarantors", "manage"),
    Target("clanky", "Články – nahrát a použít ve zprávách", "article_list"),
    Target("import", "Import z přístrojů", "import_list", "measure", "#nahrat"),
    Target("import_ulozene", "Import – uložené soubory a Vrátit zpět", "import_saved", "measure",
           "#ulozene"),
    Target("pristroje", "Přístroje – co aplikace čte ze souborů", "device_list", "settings_tests",
           "#pristroje"),
    Target("produkty", "Produkty – co klient dostane a co zpráva řekne", "products",
           selector="#produkty"),
    Target("dalsi_nastaveni", "Metodika testování – Další nastavení", "method_settings"),
    Target("odpovednosti", "Kdo za co odpovídá a co je na řadě",
           "responsibilities", selector="[data-vy]"),
    Target("metodika", "Sporty a balíčky – sporty a jejich testy", "sport_list",
           selector="#pridat-sport"),
    Target("testy", "Testy a jejich hlavní výsledky", "test_list"),
    Target("mdc", "MDC a SWC", "mdc_settings"),
    Target("normy", "Normy", "norms_settings"),
    Target("reference", "Interní reference", "reference_settings"),
    Target("pravidla", "Pravidla", "rules_settings", selector="#pravidla"),
    Target("hodnoceni", "Hodnocení sportu – co platí, co chybí, zkouška na hodnotě",
           "sport_chain", selector="[data-souhrn]"),
    Target("naroky", "Nároky sportu – co ve sportu rozhoduje", "sport_demands"),
    Target("poznatky", "Poznatky z článků", "insight_list"),
    Target("nove_pravidlo", "Nové pravidlo", "rule_new", "settings_tests|settings_sports",
           "#veta"),
    Target("dotazniky", "Dotazníky", "questionnaires_settings"),
    Target("popisy", "Popisy pro klienta", "client_texts"),
    Target("nastaveni", "Nastavení – Další nastavení", "settings_more", "manage"),
    Target("pracoviste", "Pracoviště", "workplace_org", "manage"),
    Target("kolegove", "Kolegové", "colleagues", "manage", "#novy-kolega"),
    Target("provoz", "Zálohy a provoz", "operations", "manage"),
    Target("kopie_zalohy", "Kopie zálohy na jiném místě", "operations", "manage", "[data-kopie]"),
    Target("prenos", "Přenos nastavení mezi instalacemi", "transfer_settings", "manage"),
    Target("historie", "Historie – kdo co otevřel a změnil", "history", "manage"),
    Target("objednavky", "Objednávky", "booking_list", "bookings"),
    Target("ucet", "Můj účet – heslo a kód z telefonu", "my_account"),
    Target("o_aplikaci", "O aplikaci – nápověda", "about"),
    Target("pripominka", "Připomínka správci", "remark_new"),
    Target("dotazy", "Dotazy asistentce", "assistant_questions", "manage"),
)

# Dokument nápovědy → stránky, kde se to dělá (nabídnou se u pasáže i bez modelu).
DOC_TARGETS = {
    "metodika.md": ("produkty", "clanky", "dalsi_nastaveni"),
    "moduly.md": ("pracoviste",),
    "pravidla.md": ("pravidla", "nove_pravidlo"),
    "normy.md": ("normy",),
    "mdc-a-swc.md": ("mdc",),
    "zpravy.md": ("zpravy", "sablony"),
    "souhrn-za-obdobi.md": ("zpravy",),
    "lokalni-ai.md": ("ai",),
    "genetika.md": ("geny", "genetika", "genetika_navod"),
    "genetika-navod": ("genetika_navod", "geny"),
    "clanky.md": ("clanky", "poznatky"),
    "naroky-sportu.md": ("naroky", "poznatky"),
    "hodnoceni-sportu.md": ("hodnoceni", "naroky"),
    "odpovednosti.md": ("odpovednosti", "produkty"),
    "produkty.md": ("produkty", "testy"),
    "postaveni.md": ("reference", "normy"),
    "balicky.md": ("metodika", "testy"),
    "import-vald.md": ("import",),
    "novy-pristroj.md": ("import",),
    "interni-reference.md": ("reference",),
    "objednavky.md": ("objednavky",),
    "nastaveni.md": ("kolegove", "pracoviste", "nastaveni"),
    "pristupy.md": ("kolegove", "ucet"),
    "provoz.md": ("provoz", "kopie_zalohy"),
    "aktualizace-serveru.md": ("provoz",),
    "server.md": ("provoz", "ucet"),
    "opakovane-mereni.md": ("prehled", "sportovci"),
    "srovnani-a-cile.md": ("sportovci", "tym"),
    "terenni-testovani.md": ("tymove",),
    "vychozi-mereni-a-pripravenost.md": ("sportovci", "dotazniky"),
    "postava.md": ("sportovci",),
    "pruvodci.md": ("prehled", "pripominka"),
    "diagnostika.md": ("provoz",),
    "portal.md": ("sportovci",),
}

# Kapitola stránky O aplikaci (kotva) → stránky, kde se to dělá.
ABOUT_TARGETS = {
    "umi": ("prehled",),
    "role": ("kolegove", "ucet"),
    "odpovednosti": ("odpovednosti", "kolegove"),
    "metodika": ("produkty", "clanky", "dalsi_nastaveni"),
    "produkty": ("produkty", "testy"),
    "start": ("prehled", "tymove"),
    "pruvodci": ("prehled", "pripominka"),
    "sportovci": ("sportovci",),
    "baterie": ("metodika", "testy"),
    "den": ("individualni", "testovani"),
    "dnes": ("tymove",),
    "zadavani": ("testovani",),
    "rpe": ("testovani", "tym"),
    "import": ("import",),
    "tym": ("tym",),
    "zpravy": ("zpravy", "sablony", "ai"),
    "naroky": ("naroky", "poznatky"),
    "hodnoceni": ("hodnoceni", "naroky"),
    "objednavky": ("objednavky",),
    "genetika": ("genetika", "geny", "genetika_navod"),
    "katalog": ("kolegove", "nastaveni", "prenos"),
    "vyhodnoceni": ("mdc", "normy"),
    "technika": ("provoz",),
    "server": ("ucet", "provoz"),
}


def for_user(user) -> dict[str, dict]:
    """Cíle, na které účet smí: klíč → {title, url, selector}."""
    from apps.core import modules

    if not access.is_lab(user):
        return {}
    out = {}
    for target in TARGETS:
        if target.perm and not any(access.can(user, p) for p in target.perm.split("|")):
            continue
        try:
            url = reverse(target.url_name)
        except NoReverseMatch:
            continue
        part = modules.for_path(url)
        if part is not None and modules.off_for(user, part.key):
            continue            # vypnutá část (Co aplikace ukazuje) – na ni asistentka neposílá
        out[target.key] = {"key": target.key, "title": target.title, "url": url,
                           "selector": target.selector}
    return out


BEST = 2                        # stránky se nabízejí jen k nejlépe sedícím pasážím


def for_passages(passages, allowed: dict, limit: int = 3) -> list[dict]:
    """
    Stránky k nalezeným pasážím (v pořadí pasáží, bez opakování). Jen ke dvěma nejlepším:
    slabší shody jsou k přečtení, ale posílat podle nich člověka na jinou stránku by mátlo.
    """
    out = []
    for passage in passages[:BEST]:
        # častá otázka má stránku přímo u sebe (data-cil); jinak platí kapitola nebo dokument
        keys = getattr(passage, "targets", ()) or (
            ABOUT_TARGETS.get(passage.topic, ()) if passage.topic
            else DOC_TARGETS.get(passage.doc, ()))
        for key in keys:
            if key in allowed and allowed[key] not in out:
                out.append(allowed[key])
    return out[:limit]
