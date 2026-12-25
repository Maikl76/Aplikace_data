"""
Asistentka – „Provedu vás“: průvodci krok za krokem přes více stránek.

Zásada (12/2026): průvodce nikdy neřekne „jděte někam“. Stránku kroku otevře sám
a na přesný prvek – tlačítko, odkaz, pole – ukáže šipkou. Krok říká:

* **kde** (``page``): pevná adresa (název URL), nebo vzor adresy záznamu (testovací den,
  zpráva, karta…);
* **na co ukázat** (``target``): selektor přesného prvku;
* **co s ním** (``action``): podívat se, kliknout, nebo vyplnit. Po kliknutí uživatele
  jde průvodce dál sám; u vyplnění po tlačítku Další, nebo jakmile má hodnotu pole
  ``ready`` (vybraný klient, zvolený soubor).

Asistentka sama nic neukládá ani nezakládá – kliká uživatel. Otevřít stránku ale smí.
U záznamu použije ten, na kterém uživatel v průvodci byl, odkaz na otevřené stránce,
a když nic z toho není, poslední záznam, na který účet smí (``example`` – adresu dodá
server v rozsahu účtu). Stav průvodce drží prohlížeč (sessionStorage).

Průvodce nesmí skončit ve slepé uličce ani tam, kde ještě nic není. K tomu slouží
**odbočka** (``side``): kroky mimo hlavní řadu a číslování, na které se jde tlačítkem
z karty kroku (``offer``), nebo když tam uživatel dojde sám. „Testovací den až zpráva“ tak
umí i klienta, který v aplikaci ještě není – a na pracovišti bez klienta jeho založením
rovnou začíná (``Tour.start``). Kroky mohou záviset na účtu (``Tour.steps`` jako funkce):
kdo klienta zakládat nesmí, odbočku nedostane.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace

from django.urls import NoReverseMatch, reverse

from apps.core import access

LOOK, CLICK, FILL = "podivat", "kliknout", "vyplnit"

SESSION = r"^/mereni/\d+/$"
RUN = r"^/mereni/provedeni/\d+/$"
REPORT = r"^/zpravy/\d+/$"
RULE = r"^/nastaveni/pravidla/\d+/$"
GENE = r"^/genetika/geny/\d+/$"
CLIENT = r"^/genetika/klient/\d+/$"
BATCH = r"^/import/\d+/$"
SUBJECT = r"^/klienti/\d+/$"
PRODUCT = r"^/sporty/produkty/[-\w]+/$"
RESULT = r"^/sporty/vysledky/\d+/$"
FINDINGS = r"^/clanky/\d+/nalezy/$"

# druh záznamu, pod kterým si prohlížeč řekne o příklad (adresu posledního záznamu)
KINDS = {SESSION: "den", RUN: "provedeni", REPORT: "zprava", RULE: "pravidlo",
         GENE: "gen", CLIENT: "klient", BATCH: "davka", SUBJECT: "sportovec", PRODUCT: "produkt", RESULT: "vysledek",
         FINDINGS: "clanek"}


@dataclass(frozen=True)
class Step:
    title: str
    text: str
    # název adresy (i s dotazem: „subject_new?zpet=mereni“), nebo vzor adresy záznamu („^…“)
    page: str
    # přesný prvek, na který šipka ukáže; „a || b“ = první, který na stránce je; „{kotva}“ =
    # prvek, na který míří adresa stránky (řádek právě uloženého záznamu)
    target: str
    action: str = LOOK
    ready: str = ""             # pole, jehož vyplnění krok splní – průvodce jde dál sám
    side: str = ""              # odbočka (její krátké jméno): krok mimo hlavní řadu a číslování
    offer: str = ""             # tlačítko na kartě kroku, které spustí odbočku hned za ním


@dataclass(frozen=True)
class Tour:
    key: str
    title: str
    allowed: Callable           # (user) -> bool
    intro: str
    steps: tuple | Callable     # kroky, nebo (user) -> kroky, když závisejí na účtu
    start: Callable | None = None   # (user) -> (první krok, věta k němu), když se nezačíná od 1.


def _rules(user) -> bool:
    from apps.rules import rights

    return rights.may_write(user)


def _cards(user) -> bool:
    from apps.genetics import services

    return access.manage(user) or services.may_manage_cards(user)


_PICK = Step("Vyberte klienta", "Začněte psát příjmení, jméno nebo kód a vyberte klienta "
             "z nabídky.", "session_create", "#hledat-sportovce", FILL,
             ready="main input[name=subject]")

# Odbočka: klient, který v aplikaci ještě není. Založí se a formulář dne se vrátí s ním
# vybraným (?zpet=mereni). Karta klienta je tu pro případ, že na ni uživatel dojde jinudy.
NEW_ATHLETE = "nový klient"
_ATHLETE = (
    Step("Údaje klienta", "Vyplňte jméno, příjmení, datum narození a pohlaví, níž sport. "
         "Kód dostane klient sám.", "subject_new?zpet=mereni",
         "main form input[name=first_name]", FILL, side=NEW_ATHLETE),
    Step("Založte klienta", "Klikněte na Založit klienta. Vrátíte se k testovacímu dni "
         "a klient už bude vybraný.", "subject_new?zpet=mereni",
         "main form button[type=submit]", CLICK, side=NEW_ATHLETE),
    Step("Nové měření", "Tohle je karta klienta. Klikněte na Nové měření.", SUBJECT,
         'main a[href*="/mereni/novy/?klient="]', CLICK, side=NEW_ATHLETE),
)

# Odbočka: den založený bez testů (sport bez baterie). Průvodce na ni přejde sám, když krok
# „Otevřete test“ nemá na co ukázat; po přidání testu (formulář ztratí data-prvni) jde dál.
NO_TESTS = "den bez testů"
# stránka zprávy: tři otázky a vydání – stejné kroky po testovacím dni i ze seznamu K vydání
_QUESTIONS = (
    Step("Co je hlavní?", "Text je připravený z výsledků. Přečtěte si ho a upravte, co nesedí. "
         "Vpravo hned uvidíte, jak zprávu dostane klient.", REPORT, "#hlavni", FILL),
    Step("Co má dělat?", "Zaškrtněte nabídnutá doporučení, klidně víc, nebo napište vlastní.",
         REPORT, "#co-ma-delat"),
    Step("Komu zpráva půjde?", "Zaškrtněte, kdo ji dostane. Každý má svou podobu, píšete ji "
         "ale jen jednou.", REPORT, "#komu"),
    Step("Vydejte ji", "Tímhle tlačítkem se text uloží a zpráva se vydá všem zaškrtnutým. "
         "Vydaná zpráva se už nemění, oprava se dělá novou verzí.", REPORT, "main [data-vydat]"),
)
_DAY = (
    Step("Vyberte testy", "Zaškrtněte testy, které dnes děláte. Má-li sport baterii, jsou "
         "zaškrtnuté předem – stačí je zkontrolovat.", "session_create", "#testy-dne", FILL),
    Step("Založte testovací den", "Klikněte na Založit testovací den – otevře se den "
         "klienta.", "session_create", "main form button[type=submit]", CLICK),
    Step("Testovací den", "Tohle je testovací den klienta. Kroky říkají, co je "
         "hotové a co chybí.", SESSION, "#pruvodce"),
    Step("Vyberte test", "V tomhle dni zatím není žádný test. Vyberte ho ze seznamu.",
         SESSION, "#pridat-test[data-prvni] select", FILL, ready="#pridat-test select",
         side=NO_TESTS),
    Step("Přidejte test", "Klikněte na Přidat – test se objeví v seznamu nad tím.", SESSION,
         "#pridat-test[data-prvni] button", CLICK, side=NO_TESTS),
    Step("Otevřete test", "Klikněte na test – otevře se zadávání hodnot.", SESSION,
         '#nahrat ul a[href*="/mereni/provedeni/"]', CLICK),
    Step("Zapište hodnoty", "Sem pište pokusy. Hodnotu mimo věrohodný rozsah aplikace "
         "obarví a nestabilní pokusy ohlásí.", RUN, "#mrizka input[inputmode]", FILL),
    Step("Uložte hodnoty", "Klikněte na tlačítko – hodnoty se uloží a vrátíte se na "
         "testovací den (nebo k dalšímu testu).", RUN, "main button[name=dalsi]", CLICK),
    Step("Připravte zprávu", "Klikněte na tlačítko zprávy. Otevře se stránka se třemi otázkami, "
         "nic se tím nevydává.", SESSION, "#nova-zprava button[type=submit]", CLICK),
    *_QUESTIONS,
)


def _day_steps(user) -> tuple:
    """Kroky dne. Účet, který smí zakládat klienta, má navíc odbočku „nový klient“."""
    from apps.subjects.services import may_create

    if not may_create(user):
        return (_PICK, *_DAY)
    return (replace(_PICK, offer="Klient ještě není v aplikaci"), *_ATHLETE, *_DAY)


def _day_start(user) -> tuple[int, str]:
    """Na pracovišti bez klienta není koho vybrat – průvodce začne jeho založením."""
    from apps.subjects.models import Subject

    first = next((i for i, step in enumerate(_day_steps(user)) if step.side), 0)
    if first and not Subject.objects.for_user(user).filter(is_active=True).exists():
        return first, "V aplikaci zatím není žádný klient – nejdřív ho založíme."
    return 0, ""


# Odbočka: přístroj, jehož export aplikace nepozná. Přidává se vlastním průvodcem aplikace;
# po uložení se uživatel vrátí na Import a průvodce pokračuje výběrem souboru.
NEW_DEVICE = "nový přístroj"
_FILE = Step("Vyberte soubor", "Klikněte sem a vyberte soubor exportu z přístroje "
             "(.xlsx nebo .csv).", "import_list", "#nahrat label", CLICK,
             ready="#nahrat input[type=file]")
_DEVICE = Step("Přidejte přístroj", "Klikněte na Přidat přístroj. Otevře se průvodce: nahrajete "
               "ukázkový export a přiřadíte sloupce k ukazatelům. Až přístroj uložíte, vrátíte "
               "se k nahrání souboru.", "import_list", '#pristroje a[href$="/pristroje/novy/"]',
               CLICK, side=NEW_DEVICE)
_IMPORT = (
    Step("Načtěte soubor", "Klikněte na Načíst a zkontrolovat. Zatím se nic neukládá – "
         "jen se připraví náhled.", "import_list", "#nahrat button[type=submit]", CLICK),
    Step("Klienti v souboru", "Zkontrolujte, že aplikace poznala správné klienty. "
         "Koho nezná, založí jako nového.", BATCH, "#sportovci"),
    Step("Uložte", "Klikněte na Uložit do databáze. Hodnoty se zapíšou do testovacích "
         "dnů; den, který neexistuje, vznikne sám.", BATCH,
         "#ulozit button[type=submit]", CLICK),
    Step("Kam se zapsalo", "Po uložení jsou hodnoty v testovacích dnech klientů. "
         "Klikněte na Přehled testování.", "import_list",
         '#pruvodce a[href$="/mereni/"]', CLICK),
    Step("Testovací dny", "Tady jsou testovací dny; ten z importu poznáte podle data "
         "měření. Kliknutím ho otevřete a pokračujete ke zprávě.", "session_list",
         "main table tbody tr"),
)


def _import_steps(user) -> tuple:
    """Kroky importu. Kdo smí nastavovat přístroje, má odbočku „nový přístroj“."""
    from apps.ingest.device_views import can_edit

    if not can_edit(user):
        return (_FILE, *_IMPORT)
    return (replace(_FILE, offer="Aplikace můj přístroj nezná"), _DEVICE, *_IMPORT)


TOURS = (
    Tour("pracoviste", "První nastavení pracoviště", access.manage,
         "Projdeme hlavní místa nastavení: kolegové, produkty, články, další nastavení a zálohy.",
         (
             Step("Stav pracoviště", "Tady je vidět, co je nastavené a co chybí. Hlavní místa "
                  "teď projdeme – otevřu je sama.", "workplace", "#pruvodce"),
             Step("Účet kolegy", "Tady založíte účet kolegovi: jméno, příjmení a role. Aplikace "
                  "vytvoří odkaz, kterým si kolega nastaví heslo.", "colleagues", "#novy-ucet"),
             Step("Přístup kolegy", "Nový účet nic nevidí, dokud mu tímhle tlačítkem "
                  "nenastavíte, na které sporty vidí a co smí.", "colleagues",
                  'main table a[href*="pristup"]'),
             Step("Produkty", "Co laboratoř klientům nabízí. Tlačítko u produktu vede krok za "
                  "krokem: co klient dostane, které testy se měří a co o výsledcích řekne "
                  "zpráva.", "products", "main a.btn[data-otevrit-produkt] || #novy-produkt"),
             Step("Články", "Tady nahrajete studii. Aplikace z ní vypíše, co jde ve zprávách "
                  "použít, a vy u každé věci řeknete, jestli ji použít.", "article_list",
                  "#pridat-clanek"),
             Step("Další nastavení", "Testy, sporty a jejich baterie, dotazníky, vzhled zpráv "
                  "a všechny hodnoty i s historií. Pro běžnou přípravu produktu sem nemusíte.",
                  "method_settings", "main .dalsi-mrizka"),
             Step("Zálohy", "Tady vidíte, kdy proběhla poslední záloha, a můžete ji spustit "
                  "hned. Záloha je jediná cesta zpět, když se něco pokazí.",
                  "operations", "main section"),
         )),
    Tour("produkt", "Připravit produkt", lambda u: access.can(u, "settings_tests"),
         "Od seznamu produktů ke čtyřem otázkám, ze kterých se skládá zpráva.",
         (
             Step("Otevřete produkt", "Klikněte na tlačítko u produktu. Otevře se přesně tam, "
                  "kde se má pokračovat.", "products",
                  "main a.btn-primary[data-otevrit-produkt] || main a.btn[data-otevrit-produkt]",
                  CLICK),
             Step("Tři kroky produktu", "Nahoře jsou tři kroky: co klient dostane, které testy "
                  "se měří a co zpráva řekne. Hotový krok je zelený a na každý jde kliknout.",
                  PRODUCT, "main .vys-kroky"),
             Step("Jedno hlavní tlačítko", "Vyplňte, co stránka chce, a klikněte sem. Tlačítko "
                  "uloží krok a otevře další – až k otázkám u výsledku.", PRODUCT,
                  "main .vys-akce .btn-primary", CLICK),
             Step("Čtyři otázky", "U každého hlavního výsledku odpovíte na čtyři otázky. Každá "
                  "odpověď je ve zprávě jedna věta.", RESULT, "main .vys-kroky"),
             Step("Ukázka zprávy", "Takhle to uvidí klient. Ukázka se mění hned, jak píšete, "
                  "a nic neukládá.", RESULT, "#ukazka"),
             Step("Použít a dál", "Odpověď uloží a otevře další otázku. Co teď nevíte, "
                  "přeskočte – zpráva se vydá i bez toho.", RESULT,
                  "main .vys-akce .btn-primary || main .vys-seznam a", CLICK),
         )),
    Tour("clanek", "Článek do zpráv", lambda u: access.can(u, "articles"),
         "Od nahrání studie k tomu, co z ní zprávy použijí.",
         (
             Step("Nahrajte článek", "Klikněte sem a vyberte PDF článku. Máte-li jen DOI, vložte "
                  "ho do pole pod tím a dejte Přidat.", "article_list",
                  "main [data-nahrat-pdf]", CLICK),
             Step("Co jsme v článku našli", "Čtení trvá asi minutu. Pak je tu seznam věcí "
                  "do zpráv: u každé je otázka, na kterou odpovídá, a věta z článku. Řekněte "
                  "Použít, Upravit, nebo Nepoužít.", FINDINGS,
                  "main [data-pouzit-vse] || #nalezy"),
             Step("Vlastní informace", "Co v článku je a aplikace to nenašla, doplníte tady.",
                  FINDINGS, "#vlastni || #nalezy"),
             Step("Hotovo", "Klikněte na Hotovo. Aplikace ukáže, co teď zpráva u výsledku umí, "
                  "a nabídne doplnit zbytek.", FINDINGS, "main [data-hotovo] || #nalezy",
                  CLICK),
             Step("Co zpráva umí", "Tady je, kolik vět zpráva u výsledků řekne. Doplnit zbytek "
                  "vede rovnou na otázku, která ještě chybí.", FINDINGS,
                  "main [data-clanek-hotov] || #nalezy"),
         )),
    Tour("den", "Testovací den až zpráva", lambda u: access.can(u, "measure"),
         "Jeden klient od založení dne přes zadání hodnot po zprávu.", _day_steps,
         start=_day_start),
    Tour("zpravy", "Vydání zprávy", lambda u: access.can(u, "reports_draft"),
         "Od seznamu, kdo na zprávu čeká, k vydané zprávě.",
         lambda u: (
             Step("Kdo čeká", "Tady je každý, kdo je změřený a zprávu ještě nemá. Klikněte na "
                  "tlačítko u prvního.", "report_list", "#k-vydani .btn || #k-vydani", CLICK),
             *_QUESTIONS,
             Step("Vydané", "Tady vydanou zprávu najdete podle jména, kódu nebo čísla.",
                  "report_archive", "#vydane"),
         )),
    Tour("pravidlo", "Složitější pravidlo", _rules,
         "Obyčejné upozornění nastavíte u výsledku. Tady jde i stranový rozdíl, změna, dotazník "
         "nebo víc podmínek najednou.",
         (
             Step("Nové pravidlo", "Klikněte na Nové pravidlo – otevře se formulář.",
                  "rules_settings", 'main a[href$="/pravidla/nove/"]', CLICK),
             Step("Když…", "Vyberte ukazatel, porovnání a hodnotu – hranici, od které pravidlo "
                  "platí. Složitější podmínku (stranový rozdíl, změna, dotazník, genotyp) "
                  "otevře odkaz pod větou.", "rule_new", "#veta .veta-radek", FILL),
             Step("Co napsat do zprávy", "Věta do zprávy a doporučení. Naměřené číslo doplní "
                  "aplikace; necháte-li text prázdný, napíše ho sama.", "rule_new",
                  "#finding_template", FILL),
             Step("Odkud hranice je", "Článek z knihovny (zpráva ho cituje), nebo jednou větou "
                  "vlastní zkušenost.", "rule_new", "#zdroj", FILL),
             Step("Uložte pravidlo", "Klikněte na Uložit pravidlo. Uloží se jako návrh – "
                  "vypnuté, nálezy zatím nedává.", "rule_new", "#pravidlo button.btn-primary",
                  CLICK),
             Step("Otevřete své pravidlo", "Tohle je přehled pravidel; po uložení je tu "
                  "i to vaše. Klikněte u něj na Upravit.", "rules_settings",
                  '{kotva} a.btn || #pravidla tbody a.btn[href*="/nastaveni/pravidla/"]',
                  CLICK),
             Step("Vyzkoušejte a zapněte", "Tady pravidlo zapnete, až si budete jistí prahem. "
                  "Vyzkoušet na datech předem ukáže, kde sedí a proč jinde ne.", RULE, "#stav"),
         )),
    Tour("gen", "Připravit gen", _cards,
         "Čtyři otázky, ze kterých se skládá genetická zpráva. Text je předem napsaný.",
         (
             Step("Otevřete gen", "Klikněte na tlačítko u genu. Otevře se přesně tam, kde se "
                  "má pokračovat.", "genetics_genes",
                  "#geny a.btn-primary || #geny a.btn", CLICK),
             Step("Čtyři otázky", "Co gen dělá, co znamená výsledek, co se z něj poznat nedá "
                  "a co doporučit. Hotová otázka je zelená a na každou jde kliknout.", GENE,
                  "main .vys-kroky"),
             Step("Ukázka zprávy", "Takhle to uvidí klient. Ukázka se mění hned, jak píšete, "
                  "a nic neukládá.", GENE, "#ukazka"),
             Step("Přečtěte text", "Zvýrazněnou větu ještě nikdo neporovnal se zdrojem; ten je "
                  "hned pod ní i s odkazem. Můžete ji vynechat nebo text napsat po svém.", GENE,
                  "main form || main .vys-seznam"),
             Step("Použít a dál", "Odpověď garanta platí hned a otevře se další otázka. Kdo "
                  "garantem není, odpověď tímhle tlačítkem navrhne.", GENE,
                  "main .vys-akce .btn-primary || main .vys-seznam a", CLICK),
         )),
    Tour("klient", "Genetika klienta", lambda u: access.can(u, "genetics"),
         "Od souhlasu přes výsledek z laboratoře k vydané zprávě.",
         (
             Step("Klienti", "Tady je, kdo má genetické vyšetření a co je u něj na řadě. "
                  "Klikněte na tlačítko u klienta; když je seznam prázdný, přidejte ho dole.",
                  "genetics_clients", "#klienti a.btn-primary || #klienti a.btn || #pridat",
                  CLICK),
             Step("Tři kroky", "Souhlas, výsledek z laboratoře a zpráva. Hotový krok je zelený "
                  "a jde se k němu vrátit.", CLIENT, "main .vys-kroky"),
             Step("Co je na řadě", "Stránka ukazuje vždy jen jeden krok: zapsat souhlas, "
                  "naklikat výsledek z papíru, nebo vybrat hlavní cíl a vydat zprávu.", CLIENT,
                  "main [data-krok-stranka]"),
             Step("Jedno hlavní tlačítko", "Tímhle krok dokončíte a otevře se další. Po vydání "
                  "vidí klient zprávu ve svém portálu.", CLIENT,
                  "main .vys-akce .btn-primary", CLICK),
         )),
    Tour("import", "Import z přístroje", lambda u: access.can(u, "measure"),
         "Export z přístroje (VALD, DEXA…) do testovacích dnů bez ručního přepisování.",
         _import_steps),
)


# --- definice pro prohlížeč ------------------------------------------------------------

def _pattern(where: str) -> tuple[str, str]:
    """Pevná adresa (název URL, případně s dotazem) nebo vzor adresy záznamu → (adresa, vzor)."""
    if where.startswith("^"):
        return "", where
    name, _, query = where.partition("?")
    url = reverse(name)
    return url + ("?" + query if query else ""), "^" + re.escape(url) + "$"


def _step(step: Step) -> dict:
    url, path = _pattern(step.page)
    return {"title": step.title, "text": step.text, "url": url, "path": path,
            "target": step.target, "action": step.action, "ready": step.ready,
            "kind": KINDS.get(step.page, ""), "side": step.side, "offer": step.offer}


def steps_of(tour: Tour, user) -> tuple:
    """
    Kroky průvodce pro účet (u některých průvodců závisejí na tom, co účet má a smí). Kroky
    na stránky vypnutých částí (Co aplikace ukazuje) se vynechají.
    """
    from apps.core import modules

    steps = tour.steps(user) if callable(tour.steps) else tour.steps
    kept = []
    for item in steps:
        try:
            part = (None if item.page.startswith("^")
                    else modules.for_path(reverse(item.page.partition("?")[0])))
        except NoReverseMatch:
            part = None
        if part is None or not modules.off_for(user, part.key):
            kept.append(item)
    return tuple(kept)


def _allowed(user) -> list[Tour]:
    if not access.is_lab(user):
        return []
    return [tour for tour in TOURS if tour.allowed(user)]


def for_user(user) -> list[dict]:
    """Průvodci, na které má účet oprávnění – s adresami kroků."""
    out = []
    for tour in _allowed(user):
        try:
            start, note = tour.start(user) if tour.start else (0, "")
            out.append({"key": tour.key, "title": tour.title, "intro": tour.intro,
                        "steps": [_step(s) for s in steps_of(tour, user)],
                        "start": start, "note": note})
        except NoReverseMatch:        # stránka v téhle instalaci není – průvodce se neukáže
            continue
    return out


# --- příklad: poslední záznam, na kterém jde krok ukázat --------------------------------

def _session(user):
    from apps.measurements.models import TestSession

    return TestSession.objects.for_user(user).order_by("-date", "-pk").first()


def _run(user):
    from apps.measurements.models import ProtocolRun, TestSession
    from apps.measurements.planning import DERIVED_PROTOCOLS

    return (ProtocolRun.objects.filter(session__in=TestSession.objects.for_user(user))
            .exclude(protocol__code__in=DERIVED_PROTOCOLS)
            .order_by("-session__date", "-session__pk", "pk").first())


def _report(user):
    """Rozepsaná zpráva z měření – tři otázky jsou jen na ní, vydaná ani genetická je nemá."""
    from apps.reports.models import Report

    return (Report.objects.for_user(user)
            .filter(status=Report.Status.DRAFT, kind=Report.Kind.TESTING).order_by("-pk").first())


def _rule(user):
    from apps.rules.models import Rule

    return Rule.objects.filter(organization=user.organization).order_by("-pk").first()


def _gene_page(user) -> str:
    """Gen, který je na řadě (první nehotový, který účet upravuje), rovnou na otázce."""
    from apps.genetics import answers

    genes = [g for g in answers.genes(user) if g.variant.is_active and g.may_edit and g.card]
    gene = next((g for g in genes if g.next), None) or next(iter(genes), None)
    return answers.url(gene.variant, gene.next or answers.DOES) if gene is not None else ""


def _client_page(user) -> str:
    """Klient genetiky, který je na řadě; v prázdném seznamu žádný."""
    from apps.core import entrance
    from apps.genetics import clients, services

    if entrance.is_outer() or not services.may_view_genotypes(user):
        return ""
    client = next(iter(clients.clients(user)), None)
    return client.url if client is not None else ""


def _batch(user):
    from apps.ingest.models import ImportBatch

    batches = ImportBatch.objects.for_user(user)
    return (batches.filter(status=ImportBatch.Status.PARSED).order_by("-pk").first()
            or batches.filter(status=ImportBatch.Status.COMMITTED).order_by("-pk").first())


def _subject(user):
    from apps.subjects.models import Subject

    return Subject.objects.for_user(user).filter(is_active=True).order_by("-pk").first()


def _product_page(user) -> str:
    """Produkt, který je na řadě (vlastní, nehotový) – jinak první, za který účet odpovídá."""
    from apps.catalog import answers

    states = [s for s in answers.products(user)
              if access.manage(user) or access.family_allowed(user, s.kind.code)]
    state = next((s for s in states if s.tests and not s.ready), None) or next(iter(states), None)
    return reverse("product_detail", args=[state.kind.code]) if state is not None else ""


def _result_page(user) -> str:
    """První otázka u výsledku, který je na řadě."""
    from apps.catalog import answers

    states = [s for s in answers.products(user)
              if s.results and (access.manage(user) or access.family_allowed(user, s.kind.code))]
    if not states:
        return ""
    state = next((s for s in states if s.next_result), states[0])
    result = state.next_result or state.results[0]
    return answers.result_url(result.metric, result.next or answers.MEANING, state.kind)


def _article(user):
    """Přečtený článek, který čeká; jinak naposledy upravený."""
    from apps.evidence.models import Article

    articles = Article.objects.exclude(status=Article.Status.REJECTED).order_by("-updated_at")
    return (articles.filter(ai_podklady__isnull=False).first() or articles.first())


def _url(name: str, record, *extra) -> str:
    return reverse(name, args=[record.pk, *extra]) if record is not None else ""


# druh záznamu → adresa posledního takového záznamu, na který účet smí (nebo „“)
EXAMPLES = {
    "den": lambda u: _url("session_detail", _session(u)),
    "provedeni": lambda u: _url("run_entry", _run(u)),
    "zprava": lambda u: _url("report_detail", _report(u)),
    "pravidlo": lambda u: _url("rule_edit", _rule(u)),
    "gen": _gene_page,
    "klient": _client_page,
    "davka": lambda u: _url("import_detail", _batch(u)),
    "sportovec": lambda u: _url("subject_detail", _subject(u)),
    "produkt": _product_page,
    "vysledek": _result_page,
    "clanek": lambda u: _url("article_findings", _article(u)),
}


def kinds_for(user) -> set[str]:
    """Druhy záznamů, které se objevují v průvodcích tohoto účtu."""
    return {KINDS[s.page] for tour in _allowed(user) for s in steps_of(tour, user)
            if s.page in KINDS}


def example(user, kind: str) -> str:
    """
    Adresa posledního záznamu daného druhu, na který účet smí – aby průvodce uměl krok
    otevřít sám. Jen druhy z průvodců účtu; prázdný řetězec, když žádný záznam není.
    """
    if kind not in kinds_for(user):
        return ""
    return EXAMPLES[kind](user)
