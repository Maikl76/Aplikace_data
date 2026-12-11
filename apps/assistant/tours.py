"""
Asistentka – „Provedu vás“: průvodci krok za krokem přes více stránek.

Průvodce je seznam kroků. Krok říká, **kde** (stránka – pevná adresa, nebo vzor adresy
záznamu, který si uživatel otevře sám), **co zvýraznit** (CSS selektor prvku) a **co
a proč** tam udělat. Stav průvodce drží prohlížeč (sessionStorage); server jen dodá
definice průvodců, na které má účet oprávnění. Asistentka nic nedělá sama – ukazuje.

Krok s pevnou adresou (``url``) umí průvodce otevřít tlačítkem. Krok se vzorem
(``path``) čeká, až uživatel otevře svůj záznam (testovací den, zprávu, kartu) –
jakmile adresa stránky vzoru odpovídá, průvodce na krok přejde sám. Takový krok může
mít **cestu** (``via``): na které stránce a kterým místem se k záznamu dojde – průvodce
to místo zvýrazní, dokud uživatel na záznamu není.
"""

from __future__ import annotations

import re

from django.urls import NoReverseMatch, reverse

from apps.core import access

SESSION = r"^/mereni/\d+/$"
RUN = r"^/mereni/provedeni/\d+/"
REPORT = r"^/zpravy/\d+/$"
RULE = r"^/nastaveni/pravidla/\d+/$"
CARD = r"^/genetika/karta/\d+/upravit/"
SUMMARY = r"^/genetika/revize/karta/\d+/souhrn/"
BATCH = r"^/import/\d+/$"


def _cards(user) -> bool:
    from apps.genetics import services

    return access.manage(user) or services.may_manage_cards(user)


# (klíč, název, pro koho, co průvodce naučí, kroky)
# krok: (název, text, adresa nebo vzor, selektor[, cesta]); cesta: (adresa nebo vzor
# stránky, ze které se ke kroku jde, selektor místa, věta kudy)
TOURS = (
    ("pracoviste", "První nastavení pracoviště", access.manage,
     "Od prázdné aplikace k prvnímu testování: kolegové, sporty a baterie, klíčové "
     "ukazatele, MDC a zálohy.",
     (
         ("Stav pracoviště", "Tady je vidět, co je nastavené a co chybí. Každý krok má "
          "tlačítko, které vede přímo tam. Projdeme ty hlavní.", "workplace", "#pruvodce"),
         ("Kolegové", "Každému kolegovi založte vlastní účet – podle něj se řídí, co vidí, "
          "a v historii je, kdo co udělal. Přístup mu pak nastavíte tlačítkem Přístup.",
          "colleagues", "#novy-ucet"),
         ("Sporty a baterie", "Založte sport nebo zaměření a přidejte mu testy. Této sadě "
          "testů se říká baterie – testovací den se podle ní předvyplní.",
          "sport_list", "#pridat-sport"),
         ("Testy a klíčové ukazatele", "U každého testu vyberte klíčový ukazatel – hlavní "
          "číslo, které se ukáže ve zprávě a v přehledech.", "test_list", "#pruvodce"),
         ("MDC", "MDC je nejmenší změna, kterou jde odlišit od chyby měření. Doplňte ji "
          "u klíčových ukazatelů i se zdrojem; bez ní zpráva neřekne „zlepšení“.",
          "mdc_settings", "main h1"),
         ("Provoz a zálohy", "Zkontrolujte, že zálohy běží – je to jediná cesta zpět, když "
          "se pokazí disk nebo někdo něco smaže.", "operations", "main h1"),
     )),
    ("den", "Testovací den až zpráva", lambda u: access.can(u, "measure"),
     "Jeden sportovec od založení dne přes zadání hodnot po vydanou zprávu.",
     (
         ("Založit den", "Vyhledejte sportovce a založte mu testovací den. Testy se "
          "předvyplní podle baterie jeho sportu.", "session_create", "#hledat-sportovce"),
         ("Testovací den", "Otevřete testovací den sportovce. Kroky nahoře říkají, co ještě "
          "chybí; hodnoty zadáte tlačítkem u testu.", SESSION, "#pruvodce"),
         ("Zadat hodnoty", "U testu klikněte na zadávání a zapište pokusy. Aplikace hlídá "
          "hodnoty mimo rozsah a nestabilní pokusy. Uložte.", RUN, "#mrizka",
          (SESSION, "#nahrat", "V části Testy klikněte na test – otevře se zadávání hodnot.")),
         ("Vytvořit zprávu", "Zpět v testovacím dni: když jsou hodnoty, vytvořte koncept "
          "zprávy pro sportovce, trenéra nebo lékaře.", SESSION, "#nova-zprava"),
         ("Zkontrolovat souhrn", "Koncept: přečtěte souhrn a doporučení. Čísla vznikla "
          "z měření a pravidel; text můžete upravit.", REPORT, "#souhrn",
          (SESSION, "#zpravy", "Koncept otevřete v části Zprávy z tohoto dne.")),
         ("Vydat", "Vydáním se zpráva zmrazí a uvidí ji sportovec nebo trenér v portálu. "
          "Opravu po vydání řeší nová verze.", REPORT, "#vydat"),
     )),
    ("pravidlo", "Nové pravidlo", lambda u: access.can(u, "settings_sports"),
     "Pravidlo dělá z čísel nález a doporučení do zprávy – i napříč metodikami.",
     (
         ("Přehled pravidel", "Pravidla pracoviště se stavem a zdroji. Nové pravidlo "
          "založíte tlačítkem vpravo nahoře.", "rules_settings", "#pravidla"),
         ("Podmínka", "Co se porovnává a s jakým prahem. Podmínek může být víc; když spojí "
          "různé metodiky, zpráva je ukáže v kapitole Souvislosti.", "rule_new", "#podminky"),
         ("Text nálezu", "Věta do zprávy. Čísla do ní doplní pravidlo přes pole ve "
          "složených závorkách – jiná čísla v textu být nesmí.", "rule_new",
          "#finding_template"),
         ("Uložit jako návrh", "Uložené pravidlo je návrh – vypnuté. Nálezy dává až po "
          "zapnutí; zapíná ten, kdo za práh ručí, ideálně s připojeným článkem.",
          "rule_new", "#pravidlo button.btn-primary"),
         ("Zapnout a vyzkoušet", "U uloženého pravidla: Vyzkoušet na datech ukáže, kde sedí "
          "a proč jinde ne. Pak ho zapněte s důvodem.", RULE, "#stav",
          ("rules_settings", "#pravidla", "Své pravidlo otevřete kliknutím v přehledu.")),
     )),
    ("karta", "Genová karta a schválení", _cards,
     "Od založení karty varianty přes osm kroků průvodce po schválení garantem.",
     (
         ("Varianty a karty", "Přehled variant: schválená verze karty a rozpracovaná. Novou "
          "kartu založíte tlačítkem Nová karta.", "genetics_home", "#karty"),
         ("Nová karta", "Vyberte variantu (gen a rsID) a oblast. Oblast určuje garanta, "
          "který kartu schvaluje.", "genetics_card_new", "main form"),
         ("Průvodce kartou", "Osm kroků: co gen dělá, texty pro genotypy, doporučení, "
          "kontext, co zpráva říkat nesmí, zdroje. Kroky nahoře ukazují, co chybí.",
          CARD, "#pruvodce",
          ("genetics_home", "#karty", "Rozpracovanou kartu otevřete u její varianty.")),
         ("Revize", "Revize vede kartu úkol po úkolu: ponechat, upravit, nebo vyřadit – "
          "vždy s odůvodněním.", "genetics_review", "main h1"),
         ("Schválení garantem", "Garant oblasti kartu schvaluje ze souhrnu. Do zprávy smí "
          "jen schválená karta.", SUMMARY, "main h1"),
     )),
    ("import", "Import z přístroje", lambda u: access.can(u, "measure"),
     "Export z přístroje (VALD, DEXA…) do testovacích dnů bez ručního přepisování.",
     (
         ("Nahrát export", "Vyberte soubor exportu z přístroje. Aplikace pozná přístroj "
          "podle sloupců a připraví náhled – nic se zatím neukládá.", "import_list",
          "#nahrat"),
         ("Sportovci v souboru", "Zkontrolujte, že aplikace poznala správné sportovce; "
          "nerozpoznané přiřadíte ručně.", BATCH, "#sportovci"),
         ("Uložit", "Po kontrole uložte. Hodnoty se zapíšou do testovacích dnů; den, který "
          "neexistuje, vznikne sám.", BATCH, "#ulozit"),
         ("Výsledek v testovacím dni", "V testovacím dni jsou hodnoty u testů. Odtud "
          "pokračujete ke zprávě.", SESSION, "#nahrat"),
     )),
)


def _pattern(where: str) -> tuple[str, str]:
    """Pevná adresa (název URL) nebo vzor adresy záznamu → (adresa, vzor)."""
    if where.startswith("^"):
        return "", where
    url = reverse(where)
    return url, "^" + re.escape(url) + "$"


def _step(title, text, where, selector, via=None) -> dict:
    url, path = _pattern(where)
    step = {"title": title, "text": text, "url": url, "path": path, "target": selector}
    if via:
        step["via"] = {"path": _pattern(via[0])[1], "target": via[1], "text": via[2]}
    return step


def for_user(user) -> list[dict]:
    """Průvodci, na které má účet oprávnění – s adresami kroků."""
    if not access.is_lab(user):
        return []
    out = []
    for key, title, allowed, intro, steps in TOURS:
        if not allowed(user):
            continue
        try:
            out.append({"key": key, "title": title, "intro": intro,
                        "steps": [_step(*s) for s in steps]})
        except NoReverseMatch:        # stránka v téhle instalaci není – průvodce se neukáže
            continue
    return out
