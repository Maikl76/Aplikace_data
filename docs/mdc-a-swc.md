# MDC a SWC pro skupiny klientů

**MDC** (nejmenší detekovatelná změna) říká, od kolika je změna mezi dvěma
měřeními větší než chyba měření. Bez ní zpráva neřekne „zlepšení“, jen že
změnu nelze odlišit od chyby. **SWC** (nejmenší prakticky významná změna)
říká, od kolika má změna praktický význam.

Obě čísla se mezi skupinami klientů liší:

- **MDC je vlastnost měření** – přístroj, protokol, testující a populace.
  Počítá se z typické chyby (SEM) z opakovaného měření:
  MDC95 = 1,96 · √2 · SEM (Weir 2005, [DOI](https://doi.org/10.1519/15184.1)).
  Mladší nebo méně zkušení sportovci mívají větší rozptyl mezi pokusy.
  Když se SEM počítá z ICC (SEM = SD · √(1 − ICC)), závisí i na tom, jak
  různorodý byl vzorek (Hopkins 2000,
  [DOI](https://doi.org/10.2165/00007256-200030010-00001)).
- **SWC je vlastnost populace** – obvykle 0,2 × SD mezi klienty (malý
  efekt). Homogenní elitní tým má malou SD, a tedy malé SWC. U individuálních
  sportů se odvozuje z variability výkonu mezi závody (Hopkins, Hawley,
  Burke 1999, [DOI](https://doi.org/10.1097/00005768-199903000-00018)).

## Kde a kdo

Zprávy MDC a SWC používají tam, kde je správce zapnul: všude, nebo jen u vybraných sportů
a produktů (**Nastavení → Pracoviště**, `docs/moduly.md`). Otázka u výsledku to připomene.

MDC nastavíte u výsledku v otázce **Je změna skutečná?** (`docs/metodika.md`): hodnota z článku,
spočítaná z vlastních opakovaných měření, nebo zapsaná. Volbou **Pro koho** platí pro všechny,
nebo jen pro jeden sport; sport se ke společné hodnotě vrátí možností *Společná hodnota*.

Odkaz **Podrobnosti a historie** u otázky otevře stránku *Kdy je změna skutečná*. Každá skupina
(všichni, sport, věk, pohlaví, strana, režim) je jeden řádek s pruhem: šrafovaná část je jen
nepřesnost měření, modrá skutečná změna; když je SWC větší než MDC, světle modrá část je změna
skutečná, ale malá. Pruhy jsou na společné ose. Šedé číslo skupina nemá vlastní – platí pro ni
z nejkonkrétnější širší skupiny, stejně jako ve zprávě. Po rozkliknutí je vidět zdroj, kdo rozhodl
a tlačítka *Změnit* a *Zrušit*. Nahoře jsou návrhy, když nějaké čekají; přidání hodnoty a historie
jsou sbalené. Kdo přijde od sportu, má jeho skupiny první.

**Rozhoduje vždy ten, kdo za ukazatel odpovídá:**

- **metodik odpovědný za produkt ukazatele** – o obecné hodnotě i o hodnotě pro sport, který má
  v rozsahu účtu; sám, bez dalšího schválení;
- o **hodnotě pro sport** (i o upřesnění pro jeho část, např. ženy
  15–19 let) také **metodik toho sportu** – stejně jako o normách sportu;
- správce smí vše.

Ostatní kolegové s nastavením testů nebo sportů mohou přidat **návrh**
(druhý názor s vlastním zdrojem). Metodik sportu obecnou hodnotu
jen navrhne – ve formuláři zvolí „všechny sporty (obecná – jen jako návrh)“.
Stejná pravidla platí pro normy (*docs/normy.md*).

## Hodnota pro skupinu

Na stránce ukazatele má každá skupina vlastní hodnotu. Skupinu určují stejná
kritéria jako u norem; prázdné kritérium znamená bez omezení:

- sport nebo zaměření,
- pohlaví,
- věk od–do (bere se věk v den měření),
- úroveň,
- strana,
- režim a rychlost (izokinetika; ve formuláři jen u ukazatelů, které se v nich
  měří),
- test (přístroj) – když se ukazatel měří ve víc testech.

**Pro klienta platí nejkonkrétnější platná hodnota, která na něj sedí.**
Například florbalistka 17 let: nejdřív „florbal · ženy · 15–19 let“, když
není, tak „florbal“, a nakonec obecná hodnota. Platí to všude, kde se MDC
používá:

- tabulka výsledků ve zprávě, srovnání se sezónou, s maximem a s výchozím
  měřením;
- pásmo „výchozí ± MDC“ v grafech;
- týmový přehled, postava, karta klienta, semafor připravenosti;
- cíle („v dosahu“) a pravidla doporučení („změna nad MDC“);
- podklady pro AI zprávu (`mdc`, a u skupinové hodnoty i `mdc_plati_pro`).

**SWC ve zprávách:** skutečnou změnu (nad MDC) zpráva doplní praktickou
významností, když je pro klienta stanovena SWC:

- „zlepšení, prakticky významné“ – změna je větší než SWC;
- „zlepšení, ale prakticky malé (pod SWC)“ – změna je skutečná, ale menší
  než SWC.

Platí v tabulce výsledků, ve srovnání se sezónou, maximem, výchozím měřením
a za 12 měsíců, na kartě klienta, v souhrnu za období a v genetické zprávě.
Podklady pro AI zprávu mají `swc` (a `swc_plati_pro`) a posouzení
„prakticky významná změna (nad SWC)“ / „menší než nejmenší prakticky
významná změna (SWC)“. Model má pokyn malou změnu nezveličovat. Změna menší
než MDC zůstává „v pásmu chyby měření“, i když je větší než SWC – měření ji
neodliší od chyby.

**Pro jednu skupinu platí vždy jen jedna hodnota.** Ostatní jsou návrhy.
Přijetí návrhu pro skupinu, která už hodnotu má, ji nahradí – to chce
odůvodnění. Totéž platí pro vyřazení platné hodnoty. Nahrazené, vyřazené
a odmítnuté hodnoty zůstávají v **historii** ukazatele i s odůvodněním
a s tím, kdo a kdy rozhodl.

Každá hodnota má **zdroj**:

- druh zdroje: vlastní reliability studie, odhad z vlastních dat,
  literatura, z normy, odborný odhad;
- citace nebo popis (kdy, kolik osob), DOI a velikost vzorku;
- případně článek z knihovny.

## Odkud návrhy přicházejí

- **Od kolegy:** *Přidat hodnotu → Zapsat* → *Uložit jako návrh*.
- **SWC z norem** (*Převzít ze srovnávacích hodnot*): každá norma ukazatele se směrodatnou odchylkou nabídne
  SWC = 0,2 × SD pro svou skupinu (sport, pohlaví, věk, úroveň, strana)
  i s citací normy. Přijmout, nebo odmítnout (odmítnutá se znovu nenabídne).
- **Z vlastních dat:** *Spočítat z našich měření*. Odhad ze sportu
  (u týmu z jeho sportu) se uloží jako hodnota pro tento sport – uloží ho
  metodik sportu. Odhad ze všech klientů je obecná hodnota – uloží ho
  správce nebo metodik odpovědný za produkt. Výsledek ze
  strany (L/P) platí pro tuto stranu. Odhad rovnou platí; předchozí hodnota
  zůstane v historii.
- **Z literatury (AI):** *Najít v článcích* pro zvolenou skupinu.

### Návrh z literatury (AI)

1. Jazykový model napíše 1–2 anglické dotazy do PubMedu. Když nepomůže,
   dotaz složí aplikace z kódu testu.
2. Kandidáti: články z knihovny navázané na ukazatel nebo jeho testy,
   pak PubMed (abstrakty, nejvýš 8 článků). Článek z knihovny přijde
   i s **čísly spolehlivosti**, která AI vypsala z jeho celého textu
   (`docs/clanky.md`, Podklady pro MDC a normy) – takové články první;
   citovat jde jen abstrakt a doslovné věty z článku.
3. Model z abstraktů vypíše populaci (n, věk, pohlaví, sport, úroveň), test,
   odstup měření a čísla (MDC90/95, SEM/TE, ICC, SD mezi osobami, SWC).
   Ke každému číslu přidá doslovnou větu ze zdroje.
4. **Kontrola v kódu, modelu se nevěří:**
   - věta musí v abstraktu doslova stát a číslo musí být ve větě;
   - jednotka musí sedět s ukazatelem, nebo se převede (mm → cm, g → kg…);
     jinak se číslo nepoužije;
   - MDC ze SEM nebo z ICC a SD spočítá aplikace podle vzorců výše,
     SWC = 0,2 × SD;
   - chyba jen v procentech (CV) se bez průměru populace nepřevádí.
5. Shodu se skupinou hodnotí kód: sport (podle posudku modelu), pohlaví, věk
   a velikost vzorku. Hopkins 2000 doporučuje pro rozumnou přesnost asi
   50 osob a aspoň tři opakování.
6. Nejvýš tři nejlepší nálezy přijdou jako návrhy. U návrhu je výpočet,
   věta ze studie, populace a výhrady. Platit začne, až ho metodik přijme;
   článek pak přijde do knihovny jako *navržený, k ověření*.

Modelu odchází jen popis ukazatele, testu a skupiny a abstrakty článků –
nic o klientech. Hledání běží na pozadí (minutu či dvě); stav je na
stránce ukazatele. Pro všechny ukazatele sportu bez MDC najednou:
*Hodnocení sportu → Doplnit návrhy z knihovny* (`docs/hodnoceni-sportu.md`). Bez jazykového modelu se tlačítko nenabízí a stránka
řekne proč. Bez internetu (offline server) se projde jen knihovna článků.
Cloudový model jde použít jen ve zkušebním provozu (DEMO_MODE), stejně jako
u ostatních funkcí s AI.

## Přenos a starší hodnoty

- Hodnoty skupin se přenášejí s katalogem i s návrhy a historií
  (`ulozit-katalog.bat` / `nacist-katalog.bat`, Nastavení → Přenos). Kdo
  navrhl a rozhodl, se přenáší jen jako celé jméno, přihlašovací jména
  v souboru nejsou. Platná hodnota ze souboru nahradí dosavadní platnou
  hodnotu téže skupiny (ta zůstane v historii).
- Dosavadní MDC a SWC u ukazatelů se při aktualizaci převedly na obecné
  hodnoty (zdroj „dřívější hodnota“), takže se ve výstupech nic nezměnilo,
  dokud někdo nepřidá hodnotu pro skupinu.

## Co zatím není

- Týmový přehled, postava a semafor připravenosti posuzují změnu jen proti
  MDC (praktickou významnost neuvádějí).
