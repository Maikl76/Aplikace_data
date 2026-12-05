# MDC a SWC pro skupiny sportovců

**MDC** (nejmenší detekovatelná změna) říká, od kolika je změna mezi dvěma
měřeními větší než chyba měření. Bez ní zpráva neřekne „zlepšení“, jen že
změnu nelze odlišit od chyby. **SWC** (nejmenší prakticky významná změna)
říká, od kolika má změna praktický význam.

Obě čísla se mezi skupinami sportovců liší:

- **MDC je vlastnost měření** – přístroj, protokol, testující a populace.
  Počítá se z typické chyby (SEM) z opakovaného měření:
  MDC95 = 1,96 · √2 · SEM (Weir 2005, [DOI](https://doi.org/10.1519/15184.1)).
  Mladší nebo méně zkušení sportovci mívají větší rozptyl mezi pokusy.
  Když se SEM počítá z ICC (SEM = SD · √(1 − ICC)), závisí i na tom, jak
  různorodý byl vzorek (Hopkins 2000,
  [DOI](https://doi.org/10.2165/00007256-200030010-00001)).
- **SWC je vlastnost populace** – obvykle 0,2 × SD mezi sportovci (malý
  efekt). Homogenní elitní tým má malou SD, a tedy malé SWC. U individuálních
  sportů se odvozuje z variability výkonu mezi závody (Hopkins, Hawley,
  Burke 1999, [DOI](https://doi.org/10.1097/00005768-199903000-00018)).

## Kde a kdo

**Metodika testování → MDC.** Přehled ukazuje u každého ukazatele **obecnou
hodnotu** (platí pro všechny). Chybějící obecnou hodnotu jde doplnit rovnou
v přehledu (se zdrojem). Platnou hodnotu mění stránka ukazatele
(**skupiny a návrhy**) – s odůvodněním a historií.

**Rozhoduje metodik odpovědný za druh testu ukazatele** (Kolegové → Přístup
→ Druhy testů), nebo správce – i o hodnotách pro konkrétní sport. MDC a SWC
patří k metodice testu, ne k jednotlivým sportům. Ostatní kolegové
s nastavením testů mohou přidat **návrh** (druhý názor s vlastním zdrojem);
rozhodne odpovědný metodik.

## Hodnota pro skupinu

Na stránce ukazatele má každá skupina vlastní hodnotu. Skupinu určují stejná
kritéria jako u norem; prázdné kritérium znamená bez omezení:

- sport nebo zaměření,
- pohlaví,
- věk od–do (bere se věk v den měření),
- úroveň,
- strana,
- test (přístroj) – když se ukazatel měří ve víc testech.

**Pro sportovce platí nejkonkrétnější platná hodnota, která na něj sedí.**
Například florbalistka 17 let: nejdřív „florbal · ženy · 15–19 let“, když
není, tak „florbal“, a nakonec obecná hodnota. Platí to všude, kde se MDC
používá:

- tabulka výsledků ve zprávě, srovnání se sezónou, s maximem a s výchozím
  měřením;
- pásmo „výchozí ± MDC“ v grafech;
- týmový přehled, postava, karta sportovce, semafor připravenosti;
- cíle („v dosahu“) a pravidla doporučení („změna nad MDC“);
- podklady pro AI zprávu (`mdc`, a u skupinové hodnoty i `mdc_plati_pro`).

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

- **Od kolegy:** formulář *Přidat hodnotu nebo návrh* → *Uložit jako návrh*.
- **SWC z norem:** každá norma ukazatele se směrodatnou odchylkou nabídne
  SWC = 0,2 × SD pro svou skupinu (sport, pohlaví, věk, úroveň, strana)
  i s citací normy. Přijmout, nebo odmítnout (odmítnutá se znovu nenabídne).
- **Z vlastních dat:** *spočítat z dat* u ukazatele. Odhad ze sportu
  (u týmu z jeho sportu) se uloží jako hodnota pro tento sport, odhad ze
  všech sportovců jako obecná hodnota. Výsledek ze strany (L/P) platí pro
  tuto stranu. Odhad rovnou platí (spouští ho ten, kdo smí rozhodovat);
  předchozí hodnota zůstane v historii.
- **Z literatury (AI):** *Navrhnout z literatury* pro zvolenou skupinu.

### Návrh z literatury (AI)

1. Jazykový model napíše 1–2 anglické dotazy do PubMedu. Když nepomůže,
   dotaz složí aplikace z kódu testu.
2. Kandidáti: články z knihovny navázané na ukazatel nebo jeho testy,
   pak PubMed (abstrakty, nejvýš 8 článků).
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
nic o sportovcích. Hledání běží na pozadí (minutu či dvě); stav je na
stránce ukazatele. Bez jazykového modelu se tlačítko nenabízí a stránka
řekne proč. Bez internetu (offline server) se projde jen knihovna článků.
Cloudový model jde použít jen ve zkušebním provozu (DEMO_MODE), stejně jako
u ostatních funkcí s AI.

## Přenos a starší hodnoty

- Hodnoty skupin se přenášejí s katalogem i s návrhy a historií
  (`ulozit-katalog.bat` / `nacist-katalog.bat`, Nastavení → Přenos). Kdo
  navrhl a rozhodl, se přenáší jen jako celé jméno, přihlašovací jména
  v souboru nejsou.
- Dosavadní MDC a SWC u ukazatelů se při aktualizaci převedly na obecné
  hodnoty (zdroj „dřívější hodnota“), takže se ve výstupech nic nezměnilo,
  dokud někdo nepřidá hodnotu pro skupinu.
- Import PRODEF (`--mdc-z-kontroly`) ukládá MDC z kontrolní skupiny jako
  hodnotu pro skupinu PRODEF; obecná hodnota pro ostatní sportovce se
  nemění.

## Co zatím není

- SWC se ukládá a zobrazuje, ale zprávy zatím nepíšou „prakticky významná
  změna“ – posuzuje se proti MDC.
- Kritéria skupiny nemají režim a rychlost (izokinetika). Hodnota pro 60 °/s
  a 180 °/s se zatím zadá u testu, nebo obecně.
