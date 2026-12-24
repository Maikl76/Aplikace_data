# Nový přístroj – import z dalšího přístroje bez programování

Aplikace umí od začátku exporty z VALD (ForceDecks, HumanTrak). Další
přístroj – **DEXA**, InBody, Tanita, Biodex, spiroergometrie… – přidá
správce nebo metodik sám průvodcem, pokud přístroj umí uložit výsledky jako
**tabulku** (CSV nebo Excel). Stačí jeden ukázkový export a pár kliknutí.

Na vyzkoušení jsou v repozitáři vymyšlené exporty (smyšlení lidé):
[`demo/ukazkovy-export-dexa.csv`](../demo/ukazkovy-export-dexa.csv) a
[`demo/ukazkovy-export-izokinetika.csv`](../demo/ukazkovy-export-izokinetika.csv).
Ve formuláři testu jdou načíst jedním klikem, bez stahování.

## Kdo a kde

Přístroje nastavuje **správce** nebo **metodik s nastavením testů**
(Kolegové → Přístup → *Testy, ukazatele, MDC, popisy, přístroje*), metodik
jen u testů druhů, za které odpovídá – uložení přístroje test mění (umí do
něj přidat nové metriky). Průvodce přístrojem je nastavení testů, ne import
dat – metodik do něj smí i bez přístupu k Importu a po uložení se vrátí na
Testy.

- **Nový test rovnou z exportu** (nejkratší cesta, viz níže):
  Metodika testování → Další nastavení → Testy → *Nový test* → krok 2 *Co se měří* →
  **Načíst z exportu přístroje**.
- **K hotovému testu:** Import → Přístroje → **Přidat přístroj**, nebo
  u testu *upravit* → krok 2 → *přidat přístroj* (test je předvybraný).
- **Úprava přístroje:** Import → Přístroje → *upravit*; metodik ho najde
  u testu v kroku 2 (*Import z přístroje: … (sloupce)*), nedokončený
  s odkazem *dokončit*.

## Nový test rovnou z exportu přístroje

Když test teprve zakládáte a měří ho přístroj s exportem do tabulky,
nemusíte metriky vypisovat ručně:

1. V kroku *Co se měří* klikněte **Načíst z exportu přístroje** a nahrajte
   jeden běžný export (nebo zvolte smyšlený export na vyzkoušení).
2. Aplikace sloupce se jménem, ID, datem, datem narození a pohlavím pozná
   a **vynechá**, stejně jako textové sloupce (poznámka). Ke sloupcům
   s čísly navrhne metriku:
   - **z katalogu**, když sloupec pozná (stejný název u jiného přístroje,
     shoda slov a jednotek) – i s převodem jednotek (g → kg);
   - jinak **novou** – název bez jednotky a strany, jednotka ze závorky,
     desetinná místa podle hodnot v souboru.
   Sloupce téže hodnoty pro **levou a pravou stranu** nebo **části těla**
   spojí do jedné metriky se stranami a částmi těla (v testu je to jeden
   řádek, při zadávání se rozpadne na řádky L/P).
3. Odškrtněte, co nechcete, a **Přidat vybrané do testu**. U nových metrik
   zkontrolujte český název, *co je lepší* a věrohodný rozsah – to ze
   souboru poznat nejde. Jednotku můžete změnit (např. g → kg): převod
   sloupce se po uložení testu dopočítá z jednotky v názvu sloupce
   a konečné jednotky metriky (g → kg, ms → s, mm → cm…).
4. Zaškrtnuté *Po uložení testu nastavit i import z tohoto přístroje*
   (výchozí) a název přístroje. Po **Založit test** se otevře průvodce
   přístrojem: sloupce s hodnotami jsou přiřazené, zbývá zkontrolovat
   sloupec se jménem a datem (aplikace je předvyplní) a **Uložit**.

Ze souboru se v databázi neuloží nic kromě názvů sloupců. Pár řádků ukázky
se drží jen v relaci prohlížeče pro náhled v průvodci a po uložení se
zahodí.

> Přístroj založený z formuláře testu je do uložení v průvodci
> **nedokončený** – Import ho nepoužije, dokud nebude jasné, ve kterém
> sloupci je jméno a datum. V Importu i u testu má štítek *nedokončený*.

## Přístroj k hotovému testu – čtyři kroky

**1. Ukázkový soubor.** Název přístroje (jak mu v laboratoři říkáte),
který test měří (např. *Složení těla*) a jeden běžný export z přístroje.
Ze souboru se uloží jen **názvy sloupců**; pár řádků se ukáže jako ukázka
hodnot a po uložení přístroje se zahodí.

**2. Kdo a kdy.** Ve kterém sloupci je jméno (v jednom sloupci, nebo
křestní jméno a příjmení zvlášť) a **datum měření** (povinné). Nepovinně
ID člověka v přístroji, čas, datum narození a pohlaví. Aplikace je
předvyplní podle názvů sloupců a ukáže hodnotu z prvního řádku.

> ID z přístroje stojí za to vybrat: páruje spolehlivěji než jméno.
> Jakmile se člověk jednou spáruje, příští export ho pozná i s překlepem
> ve jméně.

**3. Naměřené hodnoty.** U každého sloupce s čísly vyberte metriku, nebo
nechte *nepoužít*. Řádky označené **návrh** předvyplnila aplikace podle
názvu sloupce a jednotky – zkontrolujte je.

- **Metrika chybí?** *＋ Nová metrika* – název, jednotka a co je lepší.
  Založí se v katalogu a přidá k testu. Věrohodný rozsah doplníte později
  u testu (Metodika testování → Další nastavení → Testy → *upravit*), MDC v záložce MDC.
- **Upřesnit** – strana (levá / pravá), část těla (paže, noha, trup) a
  **převod**. Když přístroj píše gramy a metrika je v kg, převod je 0,001
  (u g, ms a mm ho aplikace nastaví sama).
- Dlouhý export (DEXA má desítky sloupců): pole *Hledat sloupec*,
  přepínače *jen sloupce s čísly* a *jen přiřazené*.

**4. Uložit.** Lišta dole ukazuje, kolik sloupců se bude importovat.

## Pak už jen Import

Export z přístroje nahrajte v **Importu** jako z VALD – aplikace ho pozná
podle sloupců sama. Dál je to stejné: kontrola před uložením, párování
sportovců (i s objednaným termínem), uložení.

Jeden řádek exportu = jedno měření jednoho člověka. Víc řádků téhož
člověka se stejným datem (a časem) jsou pokusy jednoho testu.

## Když výrobce změní export

Import → Přístroje → *upravit* (metodik: u testu → *sloupce* u přístroje)
→ **Nový ukázkový soubor**. Aplikace řekne,
které sloupce zmizely; přiřazení, které platí dál, zůstane. Nové nebo
přejmenované sloupce přiřaďte a uložte. Staré importy jdou doplnit
tlačítkem *načíst znovu* v historii importů.

## Přenos na jiný počítač a na server

Přístroje (jen nastavení, žádná data) se přenášejí s katalogem
(`ulozit-katalog.bat` / `nacist-katalog.bat`), stejně jako profily importu.

## Co průvodce neumí

- Výsledky jen v **PDF** nebo jako obrázek grafu – to je potřeba
  doprogramovat (adaptér v `apps/ingest/adapters/`).
- Víc různých testů v jednom souboru se sloupcem „typ testu“ (jako VALD).
  Pro každý test přidejte přístroj zvlášť, nebo exportujte testy zvlášť.
