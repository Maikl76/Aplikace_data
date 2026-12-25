# Nový přístroj – soubory z dalšího přístroje bez programování

Aplikace umí od začátku soubory z VALD (ForceDecks, HumanTrak). Další přístroj – **DEXA**,
InBody, Tanita, Biodex, spiroergometrie… – jí jednou vysvětlíte, pokud umí uložit výsledky jako
**tabulku** (CSV nebo Excel). Příště ho pozná sama.

## Nejkratší cesta: soubor prostě nahrajte

1. Kdokoli, kdo měří, nahraje soubor v **Importu** (nebo z testovacího dne). Aplikace napíše
   *přístroj neznám* a soubor počká, nic se neztratí.
2. **Laborant** klikne na **Předat metodikovi**. Soubor se objeví metodikovi mezi úkoly
   Asistentky (*Co teď*) a v *Metodika testování → Další nastavení → Přístroje*.
3. **Metodik nebo správce** klikne na **Vysvětlit** a odpoví na tři otázky.
4. *Uložit a načíst soubor* – soubor se rovnou načte a uloží klientům. Načtou se i další
   soubory ze stejného přístroje, které mezitím čekaly.

## Tři otázky

Co aplikace poznala, je vyplněné. Vpravo je vidět, **jak přečte první řádek** souboru.

**1. Z jakého je přístroje?** Jak mu v laboratoři říkáte, třeba *InBody 770*.

**2. Který test měří?** Aplikace ho navrhne podle ukazatelů v souboru. Když test ještě není,
založte ho a vraťte se, soubor počká.

**3. Co je ve sloupcích?** U každého sloupce jedna volba:

- *Kdo a kdy* – jméno (v jednom sloupci, nebo křestní jméno a příjmení zvlášť), číslo klienta
  v přístroji, den a čas měření, datum narození, pohlaví. Povinné je jen jméno nebo číslo
  klienta. Když v souboru není den, aplikace se na něj při každém nahrání zeptá.
- *Ukazatel* – co se naměřilo. Každý ukazatel může mít jen jeden sloupec.
- *Nový ukazatel* – název, jednotka a co je lepší. Přidá se k testu.
- *Nepoužít* – sloupec se přeskočí.

Pod *strana, část těla, převod* jde upřesnit, že sloupec patří levé ruce nebo že se má hodnota
vynásobit. Převod g → kg, ms → s a mm → cm aplikace nastaví sama.

> Číslo klienta z přístroje stojí za to vybrat, páruje spolehlivěji než jméno. Jakmile se člověk
> jednou přiřadí, příští soubor ho pozná i s překlepem.

Kdo nesmí vidět jména klientů, vidí u sloupců se jmény tečky; čísla a data vidí.

## Neznámý test z VALD

VALD aplikace umí, ale nemusí znát každý test, třeba Drop Jump. Známé testy ze souboru se uloží
hned, u neznámého stojí *Test Drop Jump aplikace nezná* a tlačítko *Vysvětlit* (nebo *Předat
metodikovi*). Zbývají jen dvě otázky: který je to test a co je ve sloupcích. Kdo a kdy, aplikace
u VALD ví a levou a pravou stranu si najde sama.

## Přístroj předem, bez čekajícího souboru

- **Import → Další nastavení → Přidat přístroj**, metodik v *Metodika testování → Další nastavení
  → Přístroje*. Nahrajete jeden běžný soubor a odpovíte na stejné otázky.
- **Při zakládání testu:** *Nový test* → *Co se měří* → **Načíst ze souboru z přístroje**.
  Aplikace ke sloupcům s čísly navrhne ukazatele – z katalogu, nebo nové. Levou a pravou stranu
  a části těla spojí do jednoho ukazatele. Odškrtněte, co nechcete, a *Přidat vybrané do testu*.
  Po uložení testu zkontrolujete, co je ve sloupcích, a přístroj je hotový. Do té doby má štítek
  *nedokončený* a jeho soubory čekají.

Na vyzkoušení jsou v repozitáři vymyšlené soubory (smyšlení lidé):
[`demo/ukazkovy-export-dexa.csv`](../demo/ukazkovy-export-dexa.csv) a
[`demo/ukazkovy-export-izokinetika.csv`](../demo/ukazkovy-export-izokinetika.csv). Ve formuláři
testu jdou načíst jedním klikem.

## Kdo přístroje nastavuje

**Správce**, nebo **metodik s nastavením testů** (Nastavení → Kolegové → *Testy, ukazatele, MDC,
popisy, přístroje*), metodik jen u testů svých produktů – uložení přístroje test mění. Metodik to
smí i bez oprávnění k měření, stránku Import k tomu nepotřebuje.

## Když výrobce změní soubor

Otevřete přístroj (*Upravit*) a dole u *Přístroj píše jiné sloupce?* nahrajte nový soubor.
Aplikace řekne, které sloupce zmizely; co platí dál, zůstane přiřazené. Zbytek doplňte a uložte.
Starší soubory doplníte v *Import → Uložené* odkazem *Načíst znovu*.

## Dobré vědět

- Jeden řádek souboru = jedno měření jednoho člověka. Víc řádků téhož člověka se stejným datem
  (a časem) jsou pokusy jednoho testu.
- Z ukázkového souboru se ukládají jen **názvy sloupců**. Jména a hodnoty ne.
- Smazání přístroje nesmaže výsledky, aplikace jen přestane jeho soubory poznávat.
- Přístroje se přenášejí s katalogem (`ulozit-katalog.bat` / `nacist-katalog.bat`), jen nastavení,
  žádná data.

## Co nejde

- Výsledky jen v **PDF** nebo jako obrázek grafu – to je potřeba doprogramovat (adaptér
  v `apps/ingest/adapters/`).
- Víc různých testů v jednom souboru se sloupcem „typ testu“ u jiného přístroje než VALD. Pro
  každý test přidejte přístroj zvlášť, nebo ukládejte testy do zvláštních souborů.
