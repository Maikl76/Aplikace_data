# Balíčky pro sport a testování

## Metodika testování

Sekce má tři místa: **Produkty**, **Články** a **Další nastavení** (`docs/metodika.md`). Zaměření
a balíčky pro sport (dřív „baterie testů“) jsou v Dalším nastavení: balíček je upřesnění pro
sport – testovat jde i jen podle produktu nebo podle jednotlivých testů. Adresy stránek se nezměnily (`/sporty/…`, `/nastaveni/mdc/` …), takže uložené odkazy
fungují.

## Produkty

Testy patří do **produktů** (*Metodika testování → Produkty*, dřív „druhy
testů“) – podrobně `docs/produkty.md`. Balíček pro sport z hotových testů
jen vybírá; kdo test nastavuje (ukazatele, MDC, popisy), určuje produkt, do
kterého test patří. Nové testy se neschvalují. Test, který ještě není
hotový, nechte při zakládání vypnutý (*Aktivní*) – v testovacím dni se pak
nenabízí.

## Zaměření: sport, nebo jiné zaměření

Zaměření klienta je **sport** (florbal, tenis), nebo **jiné zaměření** bez
sportu – pro rekreanty a skupiny, které nesportují závodně (kondice
a zdraví, zdravá záda, senioři, armádní testování). Druh se volí při
zakládání (*Sporty a balíčky* → název + druh → *Přidat*) a jde změnit
u zaměření (*Druh* → *Uložit*).

Jiné zaměření funguje stejně jako sport: má balíček (i po kategoriích),
normy, pravidla, týmy, metodika i rozsah účtu. Druh mění popisky – na
kartě, ve zprávě a v genetické zprávě je u klienta „Sport: florbal“, nebo
„Zaměření: Kondice a zdraví“; ve formuláři klienta jsou sporty a jiná
zaměření ve dvou skupinách. **Jiné zaměření nemá sezónu**: u zaměření se
nenastavuje začátek sezóny a srovnání *od začátku sezóny* se u jeho
klientů nepočítá ani neukazuje (dlaždice na kartě, portál, zpráva, text
od AI, čára v grafu); zůstává srovnání proti minulému a výchozímu měření,
osobní maximum a vývoj za 12 měsíců. Měsíc nastavený dřív u sportu se při
přepnutí na jiné zaměření neztratí – vrátí se, když z něj bude zase sport. Rekreační klient konkrétního sportu (např.
běžec) zaměření nepotřebuje: sport běh a úroveň *Rekreační*.

Druh zaměření se přenáší s katalogem i s přenosem nastavení.

## Balíčky pro sport

Pro každý sport nebo zaměření určíte, které testy se měří a v jakém pořadí.
Balíček může být i pro **kategorii** (např. hokej – dorost); klient
s touto kategorií dostane ten, ostatní balíček celého sportu nebo zaměření.
Kategorie se nastavuje u klienta (úprava údajů).

- **Přidat test:** výběr pod balíčkem → Přidat. Krok *Balíčky pro sport* v postupu
  nastavení (*Přidat testy*) skočí rovnou na první sport nebo zaměření, kterému
  testy chybí; karta se zvýrazní.
- **Pořadí:** šipky ↑ ↓.
- **Odebrat:** ✕. Naměřená data zůstanou, změní se jen to, co se nabízí příště.
- Nový sport nebo zaměření dostane rovnou prázdný balíček.
- **Smazat** (odkaz u sportu nebo zaměření; správce nebo účet se všemi sporty): nejdřív
  stránka s tím, co se smaže s ním – balíčky, týmy, normy a pravidla platná jen
  pro tento sport, odkaz u článků a sport v rozsahu dat účtů (účet, který by
  pak neviděl nikoho, jmenuje). Sport s **klienty** (i neaktivními) smazat
  nejde – klienty převeďte do jiného sportu, nebo sport nechte; stejně tak,
  když pravidla sportu už vytvořila nálezy ve zprávách. Naměřená data se
  nemažou nikdy; smazání jde do auditu.

Balíčky se přenášejí s katalogem (`ulozit-katalog.bat` / `nacist-katalog.bat`).

## Individuální testování (nový testovací den jednoho klienta)

V menu nad Týmovým testováním, tlačítkem vpravo nahoře, nebo *Nové měření*
na kartě klienta (`apps/measurements/session_setup.py`).

Po výběru klienta se ukáže:

- **kdo to je:** sport, kategorie, tým; poslední testovací den a jeho testy,
  plán dalšího měření;
- **upozornění:** platné **omezení zátěže** od lékaře (z externího vyšetření,
  plné omezení červeně), chybějící souhlas s funkčním testováním, klient
  bez sportu, a že ve zvolený den už testovací den má – pak se nový nezaloží,
  zaškrtnuté testy se jen doplní do existujícího.

V *Co budete měřit?* se zaškrtnou **produkty**, **balíčky pro sport** nebo **jednotlivé testy**,
jde to i dohromady (`docs/produkty.md`, část *Testování podle produktů*). Vpravo je hned vidět,
co se bude měřit, v jakém pořadí a odkud test je; křížkem se test odebere. Nabízejí se jen
aktivní testy sdílené nebo vlastní tohoto pracoviště (ne cizí); odvozené ukazatele (DSI, EUR) se
neměří, dopočítají se. Vypnutý test v balíčku stránka jmenuje. Podmínky měření (místo, fáze
sezóny, teplota, únava) jsou sbalené, doplnit jdou i později.

Testovací den si zapamatuje, **podle kterého balíčku a produktů vznikl** – jejich pořadí pak platí
při zadávání, v režimu u přístroje i v Týmovém testování. Den založený podle jiného balíčku, než
jaký klientovi patří, to má v záhlaví. Platné omezení zátěže je vidět i v testovacím dni.

**Zopakovat poslední den** (karta klienta, nebo *Zopakovat dnes* v detailu
minulého dne) založí dnešní testovací den se stejnými testy, jaké měl ten
minulý – i s testy mimo balíček; přenese se místo a fáze sezóny, hodnoty
ne. Když dnešní den už existuje, jen se do něj doplní chybějící testy.
Hodí se, když se klient vrací na kontrolu a má se měřit totéž.

**Den nebo test založený omylem.** Testovací den pro jiného klienta, se
špatným datem nebo založený dvakrát jde smazat tlačítkem **Smazat testovací
den** úplně dole na jeho stránce – dokud je **prázdný**: bez hodnot, dotazníků
a RPE, zpráv, posouzených doporučení a nahraných souborů z přístroje. Test
přidaný omylem (nebo který se nakonec neměřil) se ze dne odebere na své
stránce tlačítkem **Odebrat test z dne**, dokud nemá hodnotu, RPE ani nahraný
soubor. Obojí smí účet, který zadává měření, a zapíše se do auditu. Naměřená
data se nemažou: chybný pokus se označí jako neplatný, chybná hodnota se
opraví (s důvodem, má-li den zprávu). Den, ve kterém už něco je
(třeba zapsaný k jinému klientovi), smaže jen správce dole na jeho stránce a musí
opsat kód klienta. Den s vydanou zprávou nesmaže nikdo.

## Týmové testování

Vyberete skupinu (sport, kategorii, tým, nebo klienty produktu), den a co se bude měřit – ve
stejné nabídce jako u jednotlivce (`docs/produkty.md`). Křížkem v záhlaví sloupce test odeberete.
Vidíte všechny klienty skupiny proti vybraným testům:

- **hotovo** – hodnotu má každý ukazatel testu (vypočtené ukazatele se
  nepočítají, volitelné taky ne, hodnota z neplatného pokusu taky ne),
- **1/19** – rozpracováno: vyplněno z kolika ukazatelů; v bublině, co chybí,
- **zadat** – test je založený, čeká na hodnoty,
- **—** – nic.

Stejně počítá přehled testovacího dne (*vyplněno 1 z 19 · zbývá 18*), krok
*Hodnoty* v postupu dne, režim u přístroje, seznam dnů a týdenní přehled.
Zpráva, která se připravuje sama, vznikne až po vyplnění všech testů dne.
Oboustranná hodnota uložená bez strany (některé importy) se počítá jako
oboustranná. Hodnota, která do žádného řádku tabulky nepatří (starý formát
bez strany u testu s levou a pravou stranou), se nepočítá – bublina ji zmíní.

**Volitelný ukazatel.** Ukazatel, který se běžně neměří nebo ho přístroj
neexportuje (např. výška u složení těla z DEXA), označte v nastavení testu
(*Metodika testování → Další nastavení → Testy → upravit*) zaškrtnutím **volitelná** vedle
*klíčová*. Do vyplněnosti se pak nepočítá: test je hotový i bez něj
a zpráva se připraví. V zadávací tabulce má štítek *volitelné*
a zadat ho jde dál; u hotového testu bublina vypíše volitelné, které
zůstaly prázdné. Hodnota jen ve volitelném ukazateli dělá test
rozpracovaným (něco zadané je, povinné chybí).

Zaškrtnete klienty a **Založit testování pro vybrané** – každému vznikne
testovací den se všemi testy z tabulky. Hodnoty pak zadáte ručně, nebo
nahrajete soubor z přístroje: **hodnoty se doplní do založených testů**
(nevznikne vedle nich druhý).

Vypočtené ukazatele (DSI, EUR) se nezakládají, dopočítají se samy.

Pod tabulkou jsou dvě akce **za celou skupinu**:

- **Soubor za celou skupinu** – jeden soubor z přístroje pro všechny. Hodnoty se
  rozdělí ke klientům a doplní do založených testů; když aplikace něco neví, zeptá
  se (viz [import-vald.md](import-vald.md)). Po uložení se vrátíte do Týmového testování.
- **Zprávy** – kolik klientů skupiny z toho dne čeká na zprávu a tlačítko
  *Zkontrolovat a vydat*: otevře *K vydání* jen pro tuhle skupinu a den a *Vydat
  a další* je projde jednoho po druhém. Nic se předem nezakládá. Poslední sloupec
  tabulky ukazuje *zpráva* (odkaz) nebo *bez zprávy*.

## Přehled na týden

Tlačítko **Přehled na týden** v Týmovém testování (a proužek *Tento týden*
na Přehledu) ukáže týden den po dni:

- **testovací dny po skupinách** (balíčcích) s počty hotovo / rozpracováno /
  čeká a jmény; odkaz vede do Týmového testování toho dne a skupiny,
- **objednávky** na termíny v týdnu (schválené i čekající na schválení) –
  jen s přístupem k objednávkám,
- **termíny dalšího měření** podle plánu opakování, které padnou do týdne,
  s tlačítkem *Nové měření*; nad týdnem upozornění na prošlé termíny,
- **dny s hodnotami bez zprávy** s odkazem do detailu dne.

Listuje se po týdnech (nebo zadáte kterýkoli den týdne). Nic se tu
nezadává – plánuje se v Týmovém testování a v Objednávkách.

## Týmový přehled

Menu **Týmový přehled** ukáže všechny aktivní klienty skupiny (sport, případně
kategorie podle balíčku) a v sloupcích klíčové ukazatele testů balíčku –
tedy metriky, které mají v katalogu u protokolu zaškrtnuté „klíčová metrika“.

V každé buňce je poslední hlavní měření klienta (opakování po zátěži se
nepočítá) a dvě informace, které se nepletou:

- **šipka** – změna proti minulému měření téhož klienta, posouzená proti MDC
  stejně jako ve zprávě (bez MDC se o zlepšení nemluví),
- **barva pozadí** – postavení v týmu: zelená = o 1 SD a víc lepší než průměr
  skupiny, oranžová = o 1 SD a víc horší. Bere se ohled na to, zda je lepší
  vyšší, nebo nižší hodnota (u plochy CoP je lepší menší). Počítá se až od
  4 změřených klientů.

Hodnoty starší než 120 dní jsou zašedlé. Podrobnosti (datum, změna, odchylka
od průměru) se ukážou po najetí myší. Klepnutím na záhlaví se řadí, tlačítko
**CSV pro Excel** stáhne tabulku (středník, desetinná čárka).
