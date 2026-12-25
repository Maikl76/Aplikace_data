# Import z přístrojů (VALD a další)

Soubor z přístroje přetáhnete do **Importu**. Co je jasné, se uloží hned. Na zbytek se
aplikace zeptá, a jen na to, co opravdu neví.

## Jak na to

1. Uložte výsledky z přístroje do souboru (Excel nebo CSV). Ve VALD Hubu je to **ForceDecks →
   Test Results Export**, varianta „Results from all trials“ (jeden řádek na pokus),
   u HumanTraku běžný export testů.
2. V aplikaci **Import** přetáhněte soubor, klidně víc najednou. Načte se hned, přístroj
   aplikace pozná sama.
3. Když aplikace pozná všechny klienty, den i test a hodnoty dávají smysl, soubor **rovnou
   uloží** a ukáže, komu co přibylo. Tlačítko *Zkontrolovat zprávy* vede k těm, kdo teď na
   zprávu čekají.
4. Když něco neví, rovnou se zeptá: na jedné stránce jsou nejvýš tři otázky. Odpovědět jde
   i později, soubor do té doby zůstane v části **Čeká na vás**.

## Tři otázky

Na stránce kontroly je vlevo jen to, na co aplikace potřebuje odpověď, vpravo **Co se uloží**:
kdo, který test a jeho hlavní výsledek. U toho, co je jasné, stojí *hotovo*.

### Kdo to je?

Sama aplikace rozhodne jen tam, kde se nemůže splést:

- číslo klienta v přístroji (ID ve VALD) a k němu známé nebo podobné jméno,
- jméno a datum narození, na pořadí slov a diakritice nezáleží,
- jen jméno, když ho má jediný klient a ten den má testování.

Jinak se zeptá a nabídne podobné klienty i s důvodem („podobné jméno, stejné datum narození“).
Vyberete nabídnutého, vyhledáte jiného, založíte nového, nebo osobu vynecháte. Co vyberete, si
aplikace zapamatuje a příště se neptá.

**Jmenovec s jiným datem narození** ani cizí jméno pod známým číslem se nikdy nepřiřadí samy.
Hodnoty by se zapsaly někomu jinému a omyl by se opakoval u každého dalšího souboru.

Nový klient dostane kód `FTVS-xxxx`, jméno se uloží šifrovaně a sport vyberete pro všechny nové
najednou.

### Kdy se měřilo?

Den se bere ze souboru. Aplikace se zeptá, jen když:

- v souboru datum chybí,
- ten den ještě nebyl (nabídne i prohozený den a měsíc),
- je z doby před rokem 2005, tedy má přístroj špatně nastavené hodiny,
- nahráváte z testu nebo testovacího dne a v souboru je jiný den,
- všichni poznaní klienti mají stejný test naplánovaný o pár dní vedle.

### Sedí hodnoty?

Číslo mimo obvyklé rozmezí ukazatele (výskok 330 cm) se **nepočítá, dokud ho někdo nepotvrdí**.
Uloží se, ale do výsledků, přehledů ani do zprávy nejde. Když nesedí celý sloupec, přístroj
nejspíš píše jiné jednotky a rozhodnete o všech najednou.

Stejně to platí pro čísla zadaná ručně i pro ta, která už v aplikaci jsou. Všechna, která
čekají na rozhodnutí, najdete v Importu v části *Čeká na vás* a u testovacího dne. Obvyklé
rozmezí se nastavuje u ukazatele (Metodika testování → Další nastavení → Testy → *upravit*).
Když ho metodik rozšíří nebo zúží, srovnají se s ním i uložená čísla.

## Vrátit zpět

**Import → Uložené** ukazuje, co se odkud načetlo. *Vrátit zpět* odebere všechno, co soubor
přinesl: hodnoty, testy, testovací dny, nově založené klienty i zapamatovaná čísla z přístroje.
Naplánované testy zůstanou, jen zase prázdné. Soubor pak čeká na opravu: můžete změnit, kdo je
kdo, a uložit ho znovu, nebo ho zahodit.

Vrátit nejde:

- soubor, z jehož hodnot už je **vydaná zpráva** – opravte hodnotu v testu a vydejte novou verzi,
- soubor, jehož testy později doplnil jiný soubor – vraťte nejdřív ten novější,
- soubory uložené dřív, než aplikace vracení uměla (do 25. 12. 2026) – nemá u nich zapsané, co
  založily.

Když někdo v testech mezitím něco upravil ručně, aplikace se nejdřív zeptá.

## Stejný soubor podruhé

Nic se nezdvojí. Aplikace doplní, co chybí, a přepíše čísla, která přístroj mezitím přepočítal.
**Co jste opravili ručně, zůstane.** Když v souboru nic nového není, jen to řekne.

Přidal metodik k přístroji další ukazatel? V *Uložených* u souboru klikněte na **Načíst znovu**,
nový ukazatel se doplní i do starších testů.

## Z testu, z testovacího dne a za skupinu

- **V testovacím dni** tlačítko *Nahrát soubor z přístroje*.
- **Na stránce testu** (i v režimu u přístroje) *Nahrát soubor k tomuto testu* – hodnoty se
  zapíšou přesně do něj, což je důležité u opakovaného měření téhož testu v jednom dni.
- **V Týmovém testování** *Nahrát soubor za skupinu* – hodnoty se rozdělí ke klientům a doplní
  do založených testů.

Kontrola je všude stejná a po uložení se vrátíte, odkud jste nahrávali. Když jste nahrávali od
jednoho klienta a v souboru je lidí víc, jde uložit jen jeho.

U každého testu je napsáno, ze kterého přístroje ho aplikace umí načíst, nebo že se zadává ručně.

## Neznámý přístroj nebo test

Soubor, kterému aplikace nerozumí, se neztratí, počká. **Laborant** ho tlačítkem *Předat
metodikovi* pošle tomu, kdo přístroje nastavuje. **Metodik** klikne na *Vysvětlit*, odpoví na
tři otázky a soubor se rovnou načte. Podrobně v [novy-pristroj.md](novy-pristroj.md).

Když je v souboru z VALD jen jeden neznámý test (třeba Drop Jump), ostatní testy se uloží hned
a neznámý se doplní, až ho někdo vysvětlí.

## Sledovaná složka

Nahrávání odpadne, když aplikace složku s exporty hlídá sama:

1. Ve VALD Hubu nastavte, kam se exporty ukládají (nebo je ukládejte do jedné složky ručně).
2. Do `.env` na počítači laboratoře doplňte `IMPORT_WATCH_DIR=` a cestu k té složce (např.
   `C:\Users\laborator\Documents\VALD exporty`); `IMPORT_WATCH_INTERVAL` je interval kontroly
   v sekundách (výchozí 30).
3. Spusťte aplikaci přes `spustit.bat` – otevře se navíc minimalizované okno „Sledovana slozka“
   (`python manage.py hlidat_slozku`). Zavřením okna hlídání skončí, aplikace běží dál.

S novým souborem hlídač udělá totéž, co ruční nahrání: jasný uloží, u ostatních počká v Importu
na odpověď. Soubor, který už uložený je, přeskočí; rozepsaný (mladší než 5 s) nechá na příště.
Soubory ve složce zůstávají, aplikace je nepřesouvá ani nemaže.

Co se s kterým souborem stalo a jestli hlídač běží, je v **Import → Další nastavení**.
V auditu je pod účtem „Sledovaná složka“. Ruční kontrola jednou:
`python manage.py hlidat_slozku --jednou`.

## Víc testů téhož dne

Když se test ten den opakoval (před zátěží a po ní), **hodnotou dne je první měření** – z něj se
počítají trendy, pravidla a srovnání s minulým testováním. Opakovaná měření jsou ve zprávě
v tabulce vedle prvního i s rozdílem.

## Co se načítá z VALD

Který test ze souboru je který test v aplikaci a které sloupce se načítají, je v **Import →
Další nastavení → VALD ForceDecks a HumanTrak → Co se načítá**. Výchozí sada:

| Test | Sloupce |
|---|---|
| Countermovement Jump | Jump Height (Imp-Mom), RSI-modified (Imp-Mom), Concentric Peak Force (+ L/P), Peak Power / BM, Countermovement Depth, Contraction Time, Eccentric Braking RFD (+ L/P), Peak Landing Force (+ L/P), Body Weight |
| Isometric Mid-Thigh Pull | Peak Vertical Force (+ L/P), Peak Vertical Force / BM, Force at 100/200 ms (+ L/P), RFD 100/200 ms (+ L/P), Start Time to Peak Force |
| Single Leg Stand | Area of CoP Ellipse, Total Excursion, Mean Velocity – strana podle pokusu |
| Box Lift – Overhead (HumanTrak) | 10 úhlů (kyčel, koleno, rameno, trup, páteř); opakování a zátěž boxu jako podmínky testu |

Výška výskoku je **z impulzu (Imp-Mom)**, ne z doby letu – metody se liší o několik cm a nesmí
se míchat. Jeden ukazatel proto může mít jen jeden sloupec.

U sloupce stačí souhrnný název, např. `Concentric Peak Force [N]`; varianty `(Left)` a `(Right)`
se najdou samy. *Násobek* převádí hodnotu (hloubka protipohybu je v souboru záporná → −1).
U časů vypněte *i strany*, rozdíl stran tam nic neříká. Nastavení se přenáší s katalogem.

Datum píše VALD podle nastavení počítače. Americký zápis (měsíc první) aplikace pozná podle
celého sloupce, den a měsíc se neprohodí.

## Jména a ochrana údajů

Jména se ukládají šifrovaně a jen když je v `.env` šifrovací klíč (`IDENTITY_ENCRYPTION_KEY`).
`spustit.bat` a `zalozit.bat` ho doplní samy. **Klíč zálohujte spolu s databází** – bez něj
uložená jména nejdou přečíst.

Jména tak, jak stála v souboru, si aplikace drží jen do uložení nebo zahození. Soubor, na který
30 dní nikdo neodpoví, se smaže celý.

Skutečná data klientů patří na laboratorní počítač nebo fakultní server, ne na domácí notebook
ani do veřejné ukázky.

## Pro programátora

- `apps/ingest/adapters/` – čtení souborů (VALD, přístroje z průvodce, původní Excel). Adaptér
  nezapisuje do databáze. Test bez data má v označení otisk souboru (`BaseAdapter.when`), aby
  druhý soubor nepřepsal první.
- `services.py` – přečtení do stagingu (`stage_file`), uložení (`commit_batch`). Řádek se
  stejným číslem pokusu a jinou hodnotou dostane další číslo (`_distinct_trials`).
- `matching.py` – Kdo to je? Jistá shoda, nebo nabídka podobných. Stejné pravidlo pro jmenovce
  používá schvalování objednávek (`apps/booking/services.match`).
- `review.py` – tři otázky; `Review.clear` = není se na co ptát, `process` jasný soubor uloží.
  Ruční nahrání, sledovaná složka i vysvětlený soubor jdou stejnou cestou.
- `undo.py` – `Journal` (`ImportBatch.journal`) = čísla záznamů, které uložení založilo nebo
  změnilo; `check` řekne, co vrácení brání.
- `explain.py`, `device_views.py` – soubor, kterému aplikace nerozumí (stav `unknown`).
- `apps/measurements/unusual.py` – neobvyklá čísla. Co se počítá, určuje jediné místo:
  `Measurement.objects.counted()`; test hlídá, že výsledky nic jiného nečtou.
