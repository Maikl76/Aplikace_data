# Baterie testů a Týmové testování

## Metodika testování

Sekce v menu (dřív *Sporty a testy*) sdružuje, **co měříme** (zaměření
a baterie, testy, dotazníky), **jak hodnotíme** (MDC, normy, interní
reference, pravidla) a **jak to vysvětlujeme** (popisy pro klienta). Lišta
záložek nahoře má barvu podle těchto tří skupin. Adresy stránek se
nezměnily (`/sporty/…`, `/nastaveni/mdc/` …), takže uložené odkazy fungují.

## Druhy testů

*Metodika testování → Testy → Druhy testů.* Druh testu (force plate,
dynamometrie, spiroergometrie, složení těla, terénní test, jiné a další)
třídí testy – i v testovacím dni, když se přidávají testy mimo baterii –
a určuje, **kdo testy nastavuje**: metodik upravuje testy, ukazatele, MDC
a popisy jen u druhů, za které odpovídá. Druh testu je první krok postupu
metodika testu (druh testu → testy → ukazatele → MDC → popisy pro klienta);
kdo za který druh odpovídá a co u něj chybí, ukáže *Metodika testování →
Kdo za co odpovídá* (`docs/odpovednosti.md`).

- **Nový druh** založí kterýkoli metodik s nastavením testů (nebo správce)
  a rovnou za něj odpovídá, takže do něj hned přidá test.
- **Přejmenovat, seřadit, přidat nebo odebrat odpovědného metodika** smí
  správce a metodik, který za druh odpovídá. Změna odpovědnosti se zapíše
  do historie přístupu kolegy (Kolegové → Přístup) – je to tentýž údaj.
- **Smazat** jde jen druh, který žádný test ani ukazatel nepoužívá.
- Kód druhu se po založení nemění: přejmenování nerozbije přístupy ani
  katalog. Druhy se přenášejí s katalogem (bez lidí – kdo za druh odpovídá,
  je přístup účtu, ne katalog). Starší soubor bez druhů založí chybějící
  druh pod jeho kódem; přejmenujete ho na této stránce.
- Nové testy se neschvalují. Test, který ještě není hotový, nechte při
  zakládání vypnutý (*Aktivní*) – v testovacím dni se pak nenabízí.

## Zaměření: sport, nebo jiné zaměření

Zaměření sportovce je **sport** (florbal, tenis), nebo **jiné zaměření** bez
sportu – pro rekreanty a skupiny, které nesportují závodně (kondice
a zdraví, zdravá záda, senioři, armádní testování). Druh se volí při
zakládání (*Zaměření a baterie* → název + druh → *Přidat*) a jde změnit
u zaměření (*Druh* → *Uložit*).

Jiné zaměření funguje stejně jako sport: má baterii (i po kategoriích),
normy, pravidla, týmy, metodika i rozsah účtu. Druh mění popisky – na
kartě, ve zprávě a v genetické zprávě je u sportovce „Sport: florbal“, nebo
„Zaměření: Kondice a zdraví“; ve formuláři sportovce jsou sporty a jiná
zaměření ve dvou skupinách. **Jiné zaměření nemá sezónu**: u zaměření se
nenastavuje začátek sezóny a srovnání *od začátku sezóny* se u jeho
sportovců nepočítá ani neukazuje (dlaždice na kartě, portál, zpráva, text
od AI, čára v grafu); zůstává srovnání proti minulému a výchozímu měření,
osobní maximum a vývoj za 12 měsíců. Měsíc nastavený dřív u sportu se při
přepnutí na jiné zaměření neztratí – vrátí se, když z něj bude zase sport. Rekreační sportovec konkrétního sportu (např.
běžec) zaměření nepotřebuje: sport běh a úroveň *Rekreační*.

Druh zaměření se přenáší s katalogem i s přenosem nastavení.

## Baterie testů

Pro každý sport nebo zaměření určíte, které testy se měří a v jakém pořadí.
Baterie může být i pro **kategorii** (např. hokej – dorost); sportovec
s touto kategorií dostane ji, ostatní baterii celého sportu nebo zaměření.
Kategorie se nastavuje u sportovce (úprava údajů).

- **Přidat test:** výběr pod baterií → Přidat. Krok *Baterie testů* v postupu
  nastavení (*Přidat testy*) skočí rovnou na první sport nebo zaměření, kterému
  testy chybí; karta se zvýrazní.
- **Pořadí:** šipky ↑ ↓.
- **Odebrat:** ✕. Naměřená data zůstanou, změní se jen to, co se nabízí příště.
- Nový sport nebo zaměření dostane rovnou prázdnou baterii.
- **Smazat** (odkaz u sportu nebo zaměření; správce nebo účet se všemi sporty): nejdřív
  stránka s tím, co se smaže s ním – baterie, týmy, normy a pravidla platná jen
  pro tento sport, odkaz u článků a sport v rozsahu dat účtů (účet, který by
  pak neviděl nikoho, jmenuje). Sport se **sportovci** (i neaktivními) smazat
  nejde – sportovce převeďte do jiného sportu, nebo sport nechte; stejně tak,
  když pravidla sportu už vytvořila nálezy ve zprávách. Naměřená data se
  nemažou nikdy; smazání jde do auditu.

Baterie se přenáší s katalogem (`ulozit-katalog.bat` / `nacist-katalog.bat`).

## Individuální testování (nový testovací den jednoho sportovce)

V menu nad Týmovým testováním, tlačítkem vpravo nahoře, nebo *Nové měření*
na kartě sportovce (`apps/measurements/session_setup.py`).

Po výběru sportovce se ukáže:

- **kdo to je:** sport, kategorie, tým; poslední testovací den a jeho testy,
  plán dalšího měření;
- **upozornění:** platné **omezení zátěže** od lékaře (z externího vyšetření,
  plné omezení červeně), chybějící souhlas s funkčním testováním, sportovec
  bez sportu, a že ve zvolený den už testovací den má – pak se nový nezaloží,
  zaškrtnuté testy se jen doplní do existujícího.

**Sada testů** předvyplní testy a jejich pořadí:

| volba | co zaškrtne |
|---|---|
| baterie sportu (ta, která sportovci patří podle kategorie, je první) | testy baterie v jejím pořadí |
| jiná baterie téhož sportu | třeba obecná místo kategorie |
| stejné testy jako minule | testy posledního testovacího dne před zvoleným datem |
| bez předvyplnění | nic, testy vyberete sami |
| baterie jiných sportů | host z jiného sportu |

Testy sady jsou nahoře s pořadovým číslem; pod nimi ostatní testy katalogu
pracoviště po rodinách (force plate, dynamometrie…), u každého přístroj,
počet pokusů a RPE. Zaškrtnutí jde libovolně upravit. Nabízejí se jen aktivní
testy sdílené nebo vlastní tohoto pracoviště (ne cizí); odvozené ukazatele
(DSI, EUR) se neměří, dopočítají se. Vypnutý test v baterii formulář jmenuje.

Testovací den si zapamatuje, **podle které baterie vznikl** – její pořadí
pak platí při zadávání, v režimu u přístroje i v Týmovém testování. Den
založený podle jiné baterie, než jaká sportovci patří, to má v záhlaví.
Platné omezení zátěže je vidět i v testovacím dni.

**Zopakovat poslední den** (karta sportovce, nebo *Zopakovat dnes* v detailu
minulého dne) založí dnešní testovací den se stejnými testy, jaké měl ten
minulý – i s testy mimo baterii; přenese se místo a fáze sezóny, hodnoty
ne. Když dnešní den už existuje, jen se do něj doplní chybějící testy.
Hodí se, když se sportovec vrací na kontrolu a má se měřit totéž.

**Den nebo test založený omylem.** Testovací den pro jiného sportovce, se
špatným datem nebo založený dvakrát jde smazat tlačítkem **Smazat testovací
den** úplně dole na jeho stránce – dokud je **prázdný**: bez hodnot, dotazníků
a RPE, zpráv, posouzených doporučení a nahraných souborů z přístroje. Test
přidaný omylem (nebo který se nakonec neměřil) se ze dne odebere na své
stránce tlačítkem **Odebrat test z dne**, dokud nemá hodnotu, RPE ani nahraný
soubor. Obojí smí účet, který zadává měření, a zapíše se do auditu. Naměřená
data se nemažou: chybný pokus se označí jako neplatný, chybná hodnota se
opraví (s důvodem, má-li den zprávu). Den, ve kterém už něco je, smí
odstranit jen správce v administraci.

## Týmové testování

Vyberete baterii a datum a vidíte všechny sportovce daného sportu
(a kategorie) proti testům baterie:

- **hotovo** – hodnotu má každý ukazatel testu (vypočtené ukazatele se
  nepočítají, volitelné taky ne, hodnota z neplatného pokusu taky ne),
- **1/19** – rozpracováno: vyplněno z kolika ukazatelů; v bublině, co chybí,
- **zadat** – test je založený, čeká na hodnoty,
- **—** – nic.

Stejně počítá přehled testovacího dne (*vyplněno 1 z 19 · zbývá 18*), krok
*Hodnoty* v postupu dne, režim u přístroje, seznam dnů a týdenní přehled.
Koncept zprávy, který vzniká sám, vznikne až po vyplnění všech testů dne.
Oboustranná hodnota uložená bez strany (některé importy) se počítá jako
oboustranná. Hodnota, která do žádného řádku tabulky nepatří (starý formát
bez strany u testu s levou a pravou stranou), se nepočítá – bublina ji zmíní.

**Volitelný ukazatel.** Ukazatel, který se běžně neměří nebo ho přístroj
neexportuje (např. výška u složení těla z DEXA), označte v nastavení testu
(*Metodika testování → Testy → upravit*) zaškrtnutím **volitelná** vedle
*klíčová*. Do vyplněnosti se pak nepočítá: test je hotový i bez něj
a koncept zprávy vznikne. V zadávací tabulce má štítek *volitelné*
a zadat ho jde dál; u hotového testu bublina vypíše volitelné, které
zůstaly prázdné. Hodnota jen ve volitelném ukazateli dělá test
rozpracovaným (něco zadané je, povinné chybí).

Zaškrtnete sportovce a **Založit testování pro vybrané** – každému vznikne
testovací den se všemi testy baterie. Hodnoty pak zadáte ručně, nebo
nahrajete export z přístroje: **import doplní hodnoty do založených testů**
(nevznikne vedle nich druhý).

Vypočtené ukazatele (DSI, EUR) se v baterii nezakládají, dopočítají se samy.

Pod tabulkou jsou dvě akce **za celou skupinu**:

- **Export za celou skupinu** – jeden export z přístroje pro všechny. V náhledu
  importu jsou sportovci skupiny v nabídce přiřazení první (i ti, kdo ten den
  založený nemají), řádky bez data se zapíší k vybranému dni a hodnoty se
  doplní do založených testů. Po uložení se aplikace vrátí do Dnešního
  testování (z testovacího dne zase do něj).
- **Koncepty zpráv pro hotové dny** – pro každý den skupiny, který má všechny
  testy vyplněné (hodnotu má každý ukazatel) a zatím žádnou zprávu, vznikne
  koncept najednou (pro koho: podle sdílení s trenérem, nebo zvolíte). Dny,
  které už zprávu mají nebo nejsou hotové, se přeskočí a aplikace to řekne.
  Každý koncept pak zkontrolujete a vydáte jako dosud. Poslední sloupec
  tabulky ukazuje *zpráva* (odkaz) nebo *bez zprávy*.

## Přehled na týden

Tlačítko **Přehled na týden** v Týmovém testování (a proužek *Tento týden*
na Přehledu) ukáže týden den po dni:

- **testovací dny po skupinách** (baterie) s počty hotovo / rozpracováno /
  čeká a jmény; odkaz vede do Týmového testování toho dne a skupiny,
- **objednávky** na termíny v týdnu (schválené i čekající na schválení) –
  jen s přístupem k objednávkám,
- **termíny dalšího měření** podle plánu opakování, které padnou do týdne,
  s tlačítkem *Nové měření*; nad týdnem upozornění na prošlé termíny,
- **dny s hodnotami bez zprávy** s odkazem do detailu dne.

Listuje se po týdnech (nebo zadáte kterýkoli den týdne). Nic se tu
nezadává – plánuje se v Týmovém testování a v Objednávkách.

## Týmový přehled

Menu **Týmový přehled** ukáže všechny aktivní sportovce skupiny (sport, případně
kategorie podle baterie) a v sloupcích klíčové ukazatele testů baterie –
tedy metriky, které mají v katalogu u protokolu zaškrtnuté „klíčová metrika“.

V každé buňce je poslední hlavní měření sportovce (opakování po zátěži se
nepočítá) a dvě informace, které se nepletou:

- **šipka** – změna proti minulému měření téhož sportovce, posouzená proti MDC
  stejně jako ve zprávě (bez MDC se o zlepšení nemluví),
- **barva pozadí** – postavení v týmu: zelená = o 1 SD a víc lepší než průměr
  skupiny, oranžová = o 1 SD a víc horší. Bere se ohled na to, zda je lepší
  vyšší, nebo nižší hodnota (u plochy CoP je lepší menší). Počítá se až od
  4 změřených sportovců.

Hodnoty starší než 120 dní jsou zašedlé. Podrobnosti (datum, změna, odchylka
od průměru) se ukážou po najetí myší. Klepnutím na záhlaví se řadí, tlačítko
**CSV pro Excel** stáhne tabulku (středník, desetinná čárka).
