# Zprávy: bloky, skladba, šablony, úpravy, živá verze a týmová zpráva

Zpráva pro klienta je hlavní výstup aplikace. Neskládá se pevně – je to
**stavebnice z bloků**. Metodik vybere, co do zprávy patří, v jakém pořadí
a co v každém bloku ukázat; výchozí skladbu mu připraví šablona pro sport
a čtenáře.

## Bloky

Každá část zprávy je blok s vlastními daty a volbami. Zpráva z testovacího
dne má tyto bloky:

| Blok | Co ukazuje | Volby |
|---|---|---|
| **Hlavička** (vždy první) | číslo zprávy, sportovec, sport, věk v den měření, datum, podmínky dne | podmínky dne |
| **Co klient absolvoval a co dostává** (vždy; jen den s [produkty](produkty.md#zprávy-podle-produktů)) | za každý produkt dne název, co klient absolvoval a co dostává; modul s poznámkou, ke kterému produktu patří | – |
| **Souhrn** | souvislý text – napíše ho model nebo šablona, metodik ho upraví | – |
| **Co to znamená pro váš sport** (povinné, jen když sport má schválené nároky) | silné stránky, rezervy, priority na další období a co ověřit příště – podle [nároků sportu](naroky-sportu.md); závěr si diagnostik u konceptu upraví | tabulka schopností; srovnat se sportovci pracoviště tam, kde chybí cílové pásmo i norma |
| **Výsledky testů** | tabulky všech testů: hodnota, minule, změna proti MDC, norma | jen klíčové ukazatele, co ukazatele znamenají, vysvětlivky |
| **Vývoj v čase** | srovnání s výchozím měřením, začátkem sezóny, osobním maximem a za 12 měsíců; cíle; grafy | tabulka, cíle, grafy, nejvýš N grafů |
| **Postava a stranové rozdíly** | postava (změny, strany, složení těla), graf a tabulka asymetrií | postava, graf, tabulka |
| **Nálezy** (povinné) | nálezy z pravidel a nálezy bez doporučení | – |
| **Souvislosti mezi metodikami** (povinné, jen když nějaké jsou) | nálezy pravidel, která spojují víc metodik (spiroergometrie, síla, dotazník, genotyp): co se sešlo (metodika, test, ukazatel, hodnota, datum), co z toho plyne, další krok, zdroje; souvislost s genetikou jen pro sportovce a lékaře se souhlasem a vydanou genetickou zprávou – viz [pravidla](pravidla.md#souvislosti-mezi-metodikami) | – |
| **Doporučení** (povinné) | doporučení z pravidel, komentář diagnostika, plnění minulých doporučení | plnění minulých doporučení |
| **Souvislost s genetickým vyšetřením** | jen s vydanou genetickou zprávou a souhlasem | – |
| **Citované zdroje** (vždy; jen zpráva pro lékaře) | články, o které se opírají nálezy a souhrn; omezení přenositelnosti. Zpráva pro sportovce a trenéra zdroje neuvádí – ani čísla [n] v textu | – |
| **Doložka** (vždy poslední) | posouzení kontraindikací lékařem, kdo zprávu vydal | – |

Kapitoly se číslují průběžně – vypnutý blok číslo nezabere. Výchozí skladba
odpovídá dosavadní pevné podobě zprávy (kapitoly 1–6, genetika jako 7.);
Souvislosti mezi metodikami se do ní (i do uložených šablon a konceptů) zařadí
samy za Nálezy a ve zprávě se ukážou, jen když nějaká souvislost je. Stejně tak
*Co klient absolvoval a co dostává* – zařadí se samo hned za hlavičku a ukáže
se jen u dne s produkty. Měřilo-li se víc produktů, jsou výsledky testů po
kapitolách za produkt (viz Šablony zpráv).

### Nové bloky

| Blok | Co ukazuje | Volby |
|---|---|---|
| **3 hlavní zprávy** | nejdůležitější věci na začátek: nález z pravidel (vysoká a střední závažnost), skutečné zlepšení a zhoršení (nad MDC), splněný cíl, osobní maximum, stranový rozdíl nad tolerancí; každý ukazatel nejvýš jednou; bez změn „výsledky jsou stabilní“ | kolik zpráv (1–5) |
| **Profil sportovce** | paprskový graf klíčových ukazatelů v percentilech normy (z percentilů zdroje, jinak přibližně z průměru a SD) nebo ve čtvrtinách skupiny; vně = lepší, u „čím méně, tím lépe“ obráceně; ukazatele bez směru v profilu nejsou; při méně než 3 ukazatelích pruhy | srovnat s normou / se skupinou |
| **Vlastní graf** (víckrát) | ukazatele, typ grafu a srovnání vybere metodik: vývoj v čase, sloupce (dnes, minule, výchozí, maximum), profil, dva ukazatele proti sobě (bod = testovací den) | nadpis, typ, ukazatele (nabídnou se změřené), srovnání, vlastní popisek |
| **Připravenost a dotazníky** | semafor připravenosti dne (s vysvětlením, že nejde o diagnózu) a odpovědi v dotaznících za celý den za poslední testovací dny | semafor, dotazníky, kolik dnů |
| **Postavení ve skupině** | interní reference: prostřední polovina skupiny (P25–P75), medián, počet sportovců a kde leží sportovec – **jen souhrn skupiny, nikdy jednotlivci**; skupina menší než minimum pracoviště se nepočítá | – |
| **Kvalita měření** | počet pokusů, neplatné pokusy a rozptyl pokusů (variační koeficient) u klíčových ukazatelů; ▲ nad obvyklou hranicí | – |
| **Akční plán** | termín dalšího testování, na co se zaměřit (zhoršení nad MDC, pod pásmem normy, stranový rozdíl, nesplněné cíle), odkaz na kapitolu s doporučeními, plnění minulých doporučení. Doporučení sám nevypisuje – skrytá doporučení tak zůstanou skrytá | termín (bez, 4–12 týdnů), zaměření, minulá doporučení |
| **Jak testy probíhají** | věty z Popisů pro klienta u testů dne | – |
| **Živá verze (QR kód)** | QR kód a adresa zprávy v portálu – jen zpráva pro sportovce a trenéra a jen s veřejnou adresou aplikace (`PUBLIC_BASE_URL`) | – |
| **Vlastní text** (víckrát) | odstavec s vlastním nadpisem | nadpis, text |

Nový blok, který v dané zprávě nemá data (třeba testy bez popisu, vypnuté
interní reference, zpráva pro lékaře u QR), se ve zprávě neukáže a skladatel
u něj napíše proč.

### Souhrn za období

Souhrnná zpráva za období (víc testovacích dnů) je stavebnice ze stejných
principů – vlastní bloky, šablony, skladatel, návrh skladby od AI i živá
verze v portálu:

| Blok | Co ukazuje | Volby |
|---|---|---|
| **Hlavička** (vždy první) | číslo zprávy, sportovec, sport, věk na konci období, období, dny měření, testy | – |
| **Souhrn** | text o vývoji za období (model nebo šablona) | – |
| **Klíčové ukazatele za období** | první a poslední hodnota, změna proti MDC, nejlepší v období, cíl | co ukazatele znamenají, vysvětlivky |
| **Hodnoty po měřeních** | tabulka ukazatel × testovací den | – |
| **Vývoj v období** | grafy klíčových ukazatelů s body jen z období | nejvýš N grafů, věta ke grafům |
| **Cíle** | cíle sportovce (bez cílů se blok neukáže) | – |
| **Doporučení v období** (povinné) | doporučení z vydaných zpráv v období, jak se plnila, komentář diagnostika – skrýt jen s důvodem | – |
| **3 hlavní zprávy** | skutečná zlepšení a zhoršení od prvního k poslednímu měření (nad MDC) a splněné cíle; bez změn „výsledky za období jsou stabilní“ | kolik zpráv |
| **Vlastní graf** | vývoj v období nebo dva ukazatele proti sobě (sloupce a profil patří ke dni měření) | jako u zprávy z měření |
| **Vlastní text**, **Doložka** (vždy poslední) | jako u zprávy z měření | |

Výchozí skladba vykreslí souhrn stejně jako dosud (souhrn, klíčové
ukazatele, hodnoty po měřeních, vývoj, cíle, doporučení). Model i šablona
souhrnu dostanou fakta jen z bloků, které v souhrnu jsou (bez skrytých cílů
a doporučení, bez bloků s ukazateli ani klíčové ukazatele).

### Co dostane jazykový model

Model píše souhrn jen z bloků, které ve zprávě jsou: skryté nálezy,
doporučení, vývoj, cíle, asymetrie nebo podmínky dne nedostane, a kontrola
čísel proto číslo ze skryté části do textu nepustí. Nové bloky přidají svá
fakta (semafor dne, termín dalšího testování).

**Souvislosti mezi metodikami** dostane model zvlášť (`souvislosti`): co se
sešlo **bez genotypu**, schválený text (co z toho plyne) a další krok; u
souvislosti s genetikou větu, že měření má přednost před genotypem. Genotypy
samotné model nikdy nedostane. Když zpráva souvislost s genetikou má, text od
modelu projde i kontrolou nepřípustných výroků (jedna oprava, pak šablona).
Zpráva bez souvislostí má fakta beze změny – souhrny dřívějších konceptů
zůstávají platné.

**Co výsledky znamenají pro sport** dostane model jako `profil_sportu` (jen
u sportu se schválenými nároky): schopnosti s důležitostí, postavením
a ukazateli, proč na nich ve sportu záleží, směr tréninku ze schválených
poznatků z článků a pořadí priorit. Tady model **smí vykládat** – říct, co
je silná stránka a kde rezerva a co z toho plyne; čísla dál hlídá kontrola
čísel a dávkování psát nesmí. Podrobně v [naroky-sportu.md](naroky-sportu.md).

**Zdroje.** Odkazy `[n]` a seznam zdrojů má jen zpráva pro lékaře. U zprávy
pro sportovce a trenéra model články dostane jako podklad, pokyn mu odkazy
zakazuje, a kdyby je přesto napsal, aplikace je z textu odstraní.

**Souhrn ze starší skladby.** Aplikace si u souhrnu pamatuje, z jaké skladby
vznikl (jen to, co mění fakta pro model – zapnuté nálezy, doporučení, vývoj,
cíle, asymetrie, podmínky dne, semafor, termín akčního plánu; pořadí bloků,
grafy ani věty pod grafy ne). Když se skladba potom změní tak, že by model
dostal jiná fakta, stránka zprávy i skladatel upozorní „Souhrn je ze starší
skladby“. Stránka zprávy nabídne **Napsat znovu podle skladby** (model), bez
zapnutého modelu – třeba na serveru, kde model neběží – **Sestavit znovu
šablonou** (souhrn ze šablony podle dnešní skladby, s kontrolou čísel).
Dosavadní text v obou případech zůstane v historii zprávy. Upozornění zmizí,
když se souhrn sestaví znovu, nebo když ho metodik sám upraví a uloží.

## Skladba u konkrétní zprávy

Na stránce zprávy je vpravo jedna karta **Skladba a úpravy zprávy**: části,
které ve zprávě budou, skryté povinné části s důvodem a seznam úprav textu
(viz níže), s tlačítkem **Upravit**. Obojí se dělá na jedné stránce –
skladatel má vlevo bloky (zapnout, vypnout, posunout šipkami, nastavit,
přidat z knihovny, odebrat) a vpravo náhled zprávy s odkazy *upravit*, který
se po uložení obnoví. **Vrátit skladbu ze šablony** zahodí úpravy skladby
u zprávy.

**Nová část se zařadí tam, kam ve zprávě patří** (`blocks.NATURAL_ORDER`):
3 hlavní zprávy hned za hlavičku, profil a nároky sportu za souhrn, kvalita
měření za výsledky, akční plán za doporučení… – za poslední blok, který jí
předchází, ale ne za první, který po ní následuje (i když metodik bloky
přeházel). Vlastní graf a vlastní text přijdou před citované zdroje.

Pojistky:

- **Hlavička** je vždy první, **doložka** vždy poslední, **citované zdroje**
  vždy, když zpráva cituje (souhrn na ně odkazuje čísly).
- **Nálezy a doporučení z pravidel** jdou skrýt jen **s důvodem** (když
  nějaké jsou). Důvod zůstane ve skladbě zprávy, v auditu, na stránce zprávy
  („Skryto: Nálezy – …“) a ve strojově čitelné příloze vydané zprávy. Když
  skryté nálezy nebo doporučení dál zmiňuje souhrn (napsaný před skrytím),
  skladatel upozorní, ať ho metodik upraví.
- Hodnoticí věty s čísly dávají dál jen pravidla a text, který prošel
  kontrolou čísel – bloky jen ukazují data.
- **Vydaná zpráva** skladbu nemění (jako text a snímek nálezů); oprava je nová
  verze, která skladbu převezme.

Skladbu upravuje, kdo smí tvořit koncepty zpráv (oprávnění *koncepty zpráv*).

## Úpravy zprávy a oprava hodnot

Kromě souhrnu a komentáře jde u konceptu upravit i to, co ze správných dat
vyrobila aplikace – vždy **jen v této zprávě** a dohledatelně. V náhledu ve
skladateli jsou u částí zprávy malé odkazy (do tisku, vydané zprávy ani portálu
se nedostanou):

| Odkaz | U čeho | Co udělá |
|---|---|---|
| **opravit hodnotu** | řádek tabulky výsledků | otevře zadávání testu u toho ukazatele (řádek je zvýrazněný); opravu uložíte s **důvodem opravy** a tlačítkem *Uložit opravu a zpět na zprávu* |
| **upravit** | nález, doporučení z pravidla | **skrýt** v této zprávě, nebo **přeformulovat** jen v této zprávě – s důvodem |
| **upravit** | „Co ukazatele znamenají“, „Jak testy probíhají“ | vlastní znění jen v této zprávě; pro všechny zprávy se popis mění v *Popisech pro klienta* (odkaz na stránce úpravy) |
| **skrýt** | ukazatel v tabulce | ukazatel se v této zprávě nezobrazí (tabulky, grafy, postava, přehledy, fakta pro souhrn) – s důvodem; naměřené hodnoty zůstávají |

**Chybné číslo se neopravuje formulací**, ale u zdroje. Oprava ze zprávy chce
důvod (bez něj se neuloží) a do auditu jde *původně → nově* u každé změněné
nebo smazané hodnoty a u změny platnosti pokusu, s důvodem a číslem zprávy.
Důvod opravy jde vyplnit i při běžném zadávání, když už ke dni zpráva je.
Hodnota, kterou nikdo nezměnil, se při uložení mřížky nepřepisuje – hodnota
z přístroje si nechá plnou přesnost (mřížka ukazuje zaokrouhlenou).

**Po opravě dat** si koncept nálezy přepočte sám (pravidla se vyhodnotí znovu
po uložení hodnot i po importu z přístroje). Vydané zprávy se nemění – mají
nálezy ve snímku; opravu do nich dostane nová verze.

**Souhrn ze starších dat.** Souhrn si pamatuje otisk faktů, ze kterých vznikl.
Když se od té doby změnily hodnoty, nálezy nebo úpravy zprávy, stránka zprávy
i skladatel ukážou „Souhrn je ze starších dat“ s tlačítkem *Napsat znovu* /
*Sestavit znovu šablonou*; krok *Kontrola* a karta *Vydat* to připomenou
(vydání to neblokuje – souhrn můžete i upravit ručně, upozornění pak zmizí).

**Pravidla úprav:**

- Důvod je povinný u nálezů, doporučení a skrytých ukazatelů; u popisů
  nepovinný. Úpravu jde kdykoli **vrátit** (stránka úpravy nebo seznam
  *Úpravy ve zprávě* v kartě *Skladba a úpravy zprávy*); v auditu zůstane.
- Skrytý nález nevydá ani své doporučení (pokud stejné doporučení nevydá jiný
  nález) a jeho články se necitují. Skryté a přeformulované části dostane
  jazykový model tak, jak jsou ve zprávě – o skrytém nic nenapíše.
- Nové znění platí, **dokud se nezmění původní**: když oprava hodnoty změní
  číslo v nálezu (nebo metodik změní popis v katalogu), zpráva ukáže nové
  znění z pravidla a úprava se v přehledu označí *neuplatněno* s důvodem –
  stará čísla se do zprávy nedostanou.
- Čísla v novém znění nálezu či doporučení aplikace zkontroluje proti
  výsledkům a pravidlům a ohlásí ta, která v datech nejsou (neblokuje – za
  text odpovídá diagnostik).
- **Souvislost** jde skrýt nebo přeformulovat stejně jako nález (odkaz
  *upravit* u „Co z toho plyne“ a u „Další krok“). U souvislosti s genetikou
  nové znění s **nepřípustným výrokem** neuloží a zprávu s nepřípustným výrokem
  v souhrnu, komentáři nebo znění souvislosti nevydá.
- Ve zprávě je jen nenápadná poznámka v patičce („části zprávy upravil
  diagnostik“). Celý seznam – co, původně → nově, důvod, kdo a kdy, zda se
  uplatnilo – je na stránce zprávy v kartě **Skladba a úpravy zprávy**, v auditu
  a ve strojově čitelné příloze (`upravy`). Vydání stav úprav zmrazí.
- **Nová verze** zprávy úpravy převezme; uplatní se tam, kde položka a její
  původní znění sedí.

Upravuje, kdo smí tvořit koncepty zpráv; odkaz *opravit hodnotu* vidí, kdo
smí i zadávat měření.

## Návrh skladby od AI a věty pod grafy

Ve skladateli je karta **Návrh skladby od AI** (jen se zapnutým jazykovým
modelem a u konceptu). Model projde fakta o sportovci – všechna, jako by ve
zprávě byly všechny bloky – knihovnu bloků s volbami, změřené ukazatele
a dosavadní skladbu ze šablony a navrhne:

- **bloky v pořadí a jejich nastavení** – u každého bloku jednou větou
  **proč** (podle výsledků a čtenáře), u vynechaných bloků proč je vynechává,
  a v jedné až dvou větách, na co je zpráva zaměřená;
- **větu ke grafu** u bloků s grafem: co je na grafu pro čtenáře
  nejdůležitější. U profilu, postavení ve skupině a vlastního grafu stojí pod
  grafem, u vývoje a postavy (víc grafů) nad grafy jako úvodní věta bloku.

Návrh běží na pozadí jako psaní souhrnu (stránku jde zavřít) a **skladbu
nemění**. Skladatel ukáže navržené bloky s důvody, co návrh **přidá**, co
**jinak nastaví** a co **odebere**; **Přijmout návrh** nahradí skladbu zprávy
(„Skladba podle: návrh modelu …“, dál se upravuje jako každá skladba),
**Zahodit** ji nechá, jak byla. Žádost, přijetí i zahození jsou v auditu.

Aplikace návrh před ukázáním zkontroluje – model nic nerozhoduje sám:

- jen **bloky a volby z knihovny** s povolenými hodnotami (neznámý blok
  zahodí, číslo mimo rozsah ořízne, neznámou hodnotu nahradí výchozí);
  vlastní texty metodika model nepíše a návrh je ponechá;
- **povinné části zůstanou** – nálezy a doporučení z pravidel skrýt nesmí
  (to smí jen metodik u zprávy, s důvodem); chybějící povinný blok doplní;
  volitelný blok, který v této zprávě nemá obsah, do návrhu nepustí;
- ukazatele vlastního grafu **jen ze změřených ukazatelů** sportovce;
- **věty pod grafy jen s čísly z výsledků** (fakta zprávy a data bloku) –
  stejná kontrola čísel jako u souhrnu. Model dostane jednu šanci větu
  opravit; pak se věta zahodí. Co aplikace v návrhu opravila, je vidět pod
  návrhem („Co aplikace v návrhu opravila“).

Větu jde napsat i ručně – v nastavení bloku (pole **Věta pod grafem**,
u vývoje a postavy **Věta ke grafům**). Text metodika se nezakazuje: když
obsahuje číslo, které ve výsledcích není, skladatel po uložení upozorní.
Věta je v tiskové zprávě, v PDF i v živé verzi.

## Šablony zpráv

**Metodika testování → Další nastavení → Šablony zpráv**: výchozí skladba pro produkt, pro
sport nebo zaměření (či obecně) a pro čtenáře – sportovec, trenér, lékař.
Koncept zprávy vznikne podle nejkonkrétnější šablony:

1. šablona produktu, který se v den měřil (jen zpráva z testovacího dne; u víc
   produktů první v pořadí, který šablonu má),
2. jinak šablona sportu sportovce pro daného čtenáře,
3. jinak obecná šablona pro čtenáře,
4. jinak výchozí skladba.

**Víc produktů v jednom dni = jedna společná zpráva.** Začíná tím, co klient
absolvoval a co dostává (za každý produkt), a výsledky testů jsou po
kapitolách za produkt v pořadí produktů (test ve více produktech jen pod
prvním); testy mimo produkty jsou na konci pod *Další testy*. S jedním
produktem jsou výsledky bez kapitol.

U zprávy je vidět, podle čeho skladba vznikla („Skladba podle: šablona
Florbal – pro trenéra (upraveno u zprávy)“).

- **Kdo:** šablonu produktu upravuje metodik produktu (*nastavení testů*
  a produkt v rozsahu účtu) nebo správce; šablonu sportu metodik toho sportu
  (*nastavení sportů* a sport v rozsahu účtu), obecnou správce nebo účet se
  všemi sporty – stejně jako pravidla a normy. Ostatní šablony jen čtou.
- **Dva druhy:** zpráva z testovacího dne a souhrn za období – každý má své
  šablony (přehled je ukazuje pod sebou).
- **Předvolby:** dosavadní podoba zprávy; pro sportovce (hlavní zprávy, profil,
  stručné výsledky, akční plán, jak testy probíhají, QR); pro trenéra (navíc
  připravenost, postavení ve skupině); pro lékaře / fyzioterapeuta (nálezy
  a doporučení napřed, kvalita měření, podrobné tabulky). U souhrnu za období
  dosavadní podoba; pro sportovce (hlavní zprávy, stručná tabulka, nejvýš
  6 grafů); pro trenéra (hlavní zprávy, vývoj před hodnotami po měřeních);
  pro lékaře (podrobné hodnoty).
- Šablona **nálezy ani doporučení z pravidel skrýt nesmí** – to jde jen
  u konkrétní zprávy s důvodem.
- **Náhled** šablony ukáže poslední testovací den sportu (u šablony produktu
  poslední den s produktem), u souhrnu za období posledních 12 měsíců do něj
  (souhrn napíše model až u skutečné zprávy).
- **Smazání** šablony: nové zprávy pak vzniknou podle obecné šablony nebo
  výchozí skladby. Změna ani smazání šablony už vzniklé zprávy nemění.
- Šablony se **přenášejí s nastavením** (Nastavení → Přenos) – kdo upravil,
  jen celé jméno; šablona produktu s kódem produktu (`produkt`). Smazání
  sportu smaže i jeho šablony (stránka to řekne předem).

## Živá verze v portálu

Sportovec a trenér zprávu v portálu otevřou jako **živou verzi** – stránku
pro telefon ze stejných bloků a ve stejném pořadí jako tisková zpráva:

- **karty klíčových ukazatelů** místo širokých tabulek: hodnota, změna proti
  minule a u ní **„šum, nebo skutečná změna“** – proužek se šedým pásmem
  chyby měření (±MDC pro sportovce) a bodem změny. ↑ zlepšení, ↓ zhoršení,
  ↕ skutečný posun u ukazatele bez směru, ≈ v pásmu chyby měření, ? změnu
  nelze posoudit (u ukazatele není určená chyba měření – karta vysvětlí proč);
- **„Co to znamená“** na dotek – věta z Popisů pro klienta a vysvětlení
  šedého pásma;
- **interaktivní grafy vývoje** (stejné jako na kartě sportovce: cíl,
  začátek sezóny, výchozí měření, světlý i tmavý režim);
- úplné tabulky, citované zdroje a podmínky dne **sbalené** pod odkazem;
  bloky bez vlastní webové podoby se ukážou v tiskové podobě v kartě,
  QR kód v živé verzi není (patří na papír).

Živá verze se **vykreslí a zmrazí při vydání** stejně jako tisková podoba
(`Report.rendered_web`) – pozdější oprava dat, pravidel ani knihovny ji
nezmění. Nad zprávou je tlačítko **Tisková podoba** (a **PDF**, má-li zpráva
soubor PDF). Zpráva vydaná dřív (bez živé verze) se v portálu otevře jako
dřív – tisková podoba; z dnešních dat se nepřepočítává.

V aplikaci je u zprávy pro sportovce nebo trenéra tlačítko **Živá verze** –
u konceptu ukáže, jak bude zpráva vypadat (po vydání se zmrazí), u vydané
zmrazenou podobu. Souhrn za období má živou verzi také (hlavička s obdobím,
interaktivní grafy vývoje v období, ostatní bloky v tiskové podobě v kartě).
Zpráva pro lékaře živou verzi nemá (do portálu nejde), genetická zpráva také ne.

## Tisk a PDF

Tisková podoba je dokument A4. Když se otevře v prohlížeči – v aplikaci
tlačítkem **Otevřít celou zprávu**, v portálu **Tisková podoba** – má nahoře
lištu **Zpět** a **Vytisknout nebo uložit jako PDF**. Tlačítko otevře okno
tisku prohlížeče; tam se zvolí tiskárna, nebo „Uložit jako PDF“. Lišta se
netiskne. Na telefonu se dokument přizpůsobí šířce a široké tabulky se
posouvají do strany.

**Soubor PDF ke stažení** vzniká při vydání jen tam, kde je nainstalovaná
knihovna WeasyPrint. Ve zkušebním provozu na PythonAnywhere a ve výchozí
instalaci na počítači laboratoře není – zpráva je i tak úplná (živá verze,
tisková podoba) a PDF si každý uloží z okna tisku. Kde knihovna je, objeví se
u vydané zprávy *stáhnout PDF* a v portálu tlačítko **PDF**.

## Jedna zpráva pro den a čtenáře

Pro jeden testovací den a jednoho čtenáře (sportovec, trenér, lékař) je jedna
zpráva. **Vytvořit zprávu** proto nezaloží druhý koncept: když koncept nebo
vydaná zpráva pro téhož čtenáře existuje, otevře ji a řekne to. Hodnoty
a nálezy v konceptu jsou vždy aktuální; souhrn jde nechat napsat znovu.
Vydaná zpráva se opravuje **novou verzí**, jiný čtenář se zakládá v části
*Další varianty*. Jiný model si na tomtéž konceptu vyzkoušíte pod souhrnem
(*Napsat souhrn znovu modelem* → vybrat model → *Napsat znovu*) – dosavadní
text zůstane v dřívějších textech souhrnu.

## Týmová zpráva pro trenéra

Zpráva o **skupině za období pro jednoho trenéra**. Zakládá se v **Týmovém
přehledu** (karta *Týmová zpráva pro trenéra*: trenér, od, do – nabídnou se
trenéři, se kterými ze skupiny někdo sdílí). Skupina = baterie testů sportu
(sport a kategorie), zpráva má vlastní řadu čísel (TZ-rok-číslo).

- **Jen sportovci, kteří s trenérem výsledky sdílejí** (stejně jako jeho
  portál). Kdo sdílení ukončí, z konceptu do vydání vypadne; vydanou zprávu
  pak trenér už neotevře (zmizí mu ze seznamu) – laboratoř může vydat novou.
- **Bloky:** hlavička (skupina, trenér, období, počty, testy), 3 hlavní zprávy
  týmu (u kolika sportovců je u ukazatele skutečné zlepšení / zhoršení nad
  MDC, kolik v období chybělo), souhrn, **přehled týmu** (sportovci × klíčové
  ukazatele: poslední hodnota do konce období, změna proti minulému měření
  s posouzením proti MDC, podbarvení podle postavení v týmu), **rozložení
  týmu** (tečka = sportovec, medián, prostřední polovina – bez jmen), **na koho
  se zaměřit** (skutečné zhoršení, kdo v období chyběl), **další testování**
  (termíny), vlastní text a doložka. Ukazatel, který ve skupině nikdo nemá
  změřený, v tabulce není. Skladatel a šablony (*Týmová zpráva pro trenéra*,
  jen čtenář trenér, předvolby Úplná a Stručně) jako u ostatních zpráv.
- **Souhrn** sestaví šablona jen z počtů (žádná jména ani kódy) s kontrolou
  čísel; metodik ho upraví a připíše komentář pro trenéra.
- **Jména:** zpráva ukládá jen kódy. Jména se doplní až při zobrazení podle
  toho, kdo čte – trenér vidí jména svých sdílených sportovců, v laboratoři
  podle oprávnění *jména*, jinak kódy. Do zmrazených dat se jméno nedostane.
- **Vydání** (oprávnění *vydávat zprávy*) zmrazí data – pozdější oprava hodnot
  zprávu nezmění; trenérovi odejde e‑mail jen s odkazem (bez jmen a výsledků).
  V portálu trenéra jsou *Týmové zprávy* nad přehledy skupin; otevře se živá
  verze pro telefon, tisková podoba na odkaz. Vydanou omylem jde **stáhnout
  z oběhu** s důvodem, koncept smazat (číslo se už nepoužije).
- Seznam týmových zpráv je na stránce **Zprávy** pod zprávami sportovců.

## Pro programátora

- Registr bloků `apps/reports/blocks.py` – `BlockType` (klíč, název, skupina,
  šablona, volby `Option`, povinnost `vzdy` / `s_duvodem`, pevná pozice),
  `normalize` (platná skladba), `instances` (bloky k vykreslení s čísly
  kapitol), `from_post`, `add`, `remove`, `missing_reasons`,
  `hidden_with_reason`, `mentions_hidden`; šablony `composition_for`,
  `normalize_template`, `presets` / `preset`.
- Model `Report.composition` (skladba), `Report.composition_source`
  (podle čeho vznikla), `ReportTemplate` (organizace, druh zprávy, čtenář,
  produkt, sport nebo obecná, skladba, kdo upravil). Migrace
  `0015_skladba_zpravy`, `0016_sablony_zprav`, `0022_sablona_produktu`
  (`ReportTemplate.product`; v adrese šablony klíč `p-<kód produktu>`).
- Produkty dne ve zprávě: `apps/measurements/selection.py` (`session_products`,
  `report_products`), blok `produkty` (`block_data.products`, šablona
  `reports/bloky/produkty.html`), kapitoly výsledků `services._product_chapters`
  (klíč `kapitola` u výsledků testu), ve snímku vydané zprávy `produkty`, ve
  faktech pro model `produkty` a pokyn `prompts.PRODUCT_RULE`.
- Šablony bloků `templates/reports/bloky/*.html`; `templates/reports/report.html`
  je jen obal, který bloky vykreslí v pořadí skladby. Filtry `klicove`
  a `prvnich` v `apps/reports/templatetags/bloky.py`.
- Pohledy: `report_compose` (skladatel u zprávy), `apps/reports/template_views.py`
  (přehled, editor a náhled šablony). Náhledy smí do rámu jen na stejné adrese.
- Data nových bloků `apps/reports/block_data.py` (z kontextu zprávy), grafy
  `apps/reports/svg.py` (`radar_svg`, `percentile_bars_svg`, `band_rows_svg`,
  `compare_bars_svg`, `scatter_svg`), fakta pro model `blocks.filter_facts`.
- Živá verze `apps/reports/web.py` (`render`, `instances`, `result_cards`,
  `trend_charts`), šablony `templates/reports/web.html`
  a `templates/reports/bloky_web/*.html` (blok bez vlastní webové podoby
  použije `_obecny.html`), pole `Report.rendered_web` (migrace
  `0017_ziva_verze`), v portálu `_live_or_print` (`?tisk=1` = tisková podoba),
  v aplikaci `report_preview?zive=1`. Proužek „šum, nebo skutečná změna“
  kreslí `svg.noise_svg`.
- Návrh skladby od modelu `apps/reports/proposal.py` (`start` / `run` na
  pozadí, `propose`, `validate`, `caption_problems`, `accept`, `discard`,
  `for_page`; pevné pokyny `RULES`), stav v `Report.composition_proposal`
  (běží / hotovo / chyba / přijato / zahozeno), dotaz na průběh
  `report_proposal_status`. Věty pod grafy jsou volby bloků
  (`blocks.CAPTIONS`, šablona `reports/bloky/_popisek.html`). Otisk skladby
  pro souhrn `blocks.facts_signature`, pole `Report.summary_skladba`,
  `services.summary_outdated`. Migrace `0018_navrh_skladby`.
- Souhrn za období: druh `blocks.PERIOD` (`report_kind`), bloky `obdobi_*`
  (šablony `templates/reports/bloky/obdobi_*.html`), výchozí skladba
  `DEFAULTS[PERIOD]`, předvolby `_presets_period`; `period.build_draft` skladbu
  bere ze šablony (nová verze ji převezme), `period.facts` fakta filtruje podle
  skladby (`filter_facts(..., kind=PERIOD)`), `period.context` přidá bloky.
  Obal `reports/report.html` je společný; hlavní zprávy za období
  `block_data._period_highlights`, živá verze `web.period_trend_charts`.
- Týmová zpráva: model `TeamReport` (migrace `0019_tymova_zprava`; trenér,
  baterie, období, sportovci M2M, skladba, souhrn, `snapshot`), výpočet
  a životní cyklus `apps/reports/team.py` (`compute`, `build_draft`, `release`,
  `withdraw`, `delete_draft`, `names`, `coach_may_open`), pohledy
  `apps/reports/team_views.py` (laboratoř) a `portal.views.coach_team_report`,
  druh `blocks.TEAM` s bloky `tym_*`, graf `svg.team_strip_svg`, týmová
  tabulka `analytics.team.team_table(..., until=)`. Skladatel je společný
  (`views.compose_page`).
- Co to znamená pro váš sport: `apps/reports/sport_profile.py` (profil vůči
  nárokům sportu, závěr, fakta pro model), blok `naroky`, úprava závěru
  `Report.conclusion` přes `services.save_edits(conclusion=)`; zdroje jen
  lékaři `prompts.cites_sources`, `narrative.without_citations`. Viz
  [naroky-sportu.md](naroky-sportu.md).
- Úpravy zprávy: `apps/reports/adjust.py` – `Report.adjustments`
  (`{druh: {klíč: záznam}}`, druhy `nalez`, `doporuceni`, `text`, `popis`,
  `ukazatel`; akce `skryt` / `prepsat`), klíč nálezu `finding_key` (pravidlo
  + ukazatel a upřesnění, přežije přepočet), `apply_findings`,
  `recommendation_items`, `metric_texts` / `apply_text`, `hidden_metrics`,
  `filter_facts`, `findings_and_citations`, `save` / `revert`, `resolve`,
  `overview` (s tím, zda se úprava uplatnila), `machine_readable`,
  `carry_over` (nová verze), `allowed_numbers` (kontrola čísel nového znění),
  `correction_url`. Stránka `adjust_views.report_adjust` (šablona
  `reports/adjust.html`), režim úprav náhledu `report_preview?upravy=1`
  (odkazy `reports/bloky/_uprava.html`, jen u konceptu a s oprávněním).
  `facts.build(..., adjustments=)`, `narrative.compose_report(...,
  adjustments=)`, `results.protocol_results(..., hidden=)`,
  `body_svg.figure(..., exclude=)`. Snímek při vydání nese `upravy`.
- Přepočet po opravě dat `services.data_changed(session)` (zadávání hodnot,
  import); stav souhrnu `services.summary_state` (`skladba` / `data`), otisk
  faktů `Report.summary_facts` (`adjust.facts_fingerprint`). Oprava ze zprávy:
  `measurements.views._correction_report` (`?oprava=<zpráva>`),
  `_save_grid` vrací `GridSave` (nové hodnoty, opravy původně → nově,
  `ReasonMissing` bez důvodu). Migrace `0020_upravy_zpravy`.
- Souvislosti mezi metodikami: `apps/reports/souvislosti.py` – `visible`
  (souvislost s genetikou jen čtenáři s vydanou genetickou zprávou a souhlasem;
  `genetics.report.released_for`), `split` (nálezy × souvislosti), `items`
  (položky kapitoly a snímku), `facts` (pro model bez genotypu), `forbidden` /
  `text_problems` (nepřípustné výroky – `genetics.report.forbidden_hits`).
  Blok `souvislosti` (šablona `reports/bloky/souvislosti.html`), kontext
  `connections` a `measurement_note`, snímek `connections`, příloha
  `souvislosti`; otisk skladby se mění jen skrytím bloku (`bez_souvislosti`).
- Testy: `tests/test_zpravy_skladba.py`, `tests/test_zpravy_sablony.py`,
  `tests/test_zpravy_nove_bloky.py`, `tests/test_zpravy_ziva_verze.py`,
  `tests/test_zpravy_navrh_ai.py`, `tests/test_zpravy_obdobi_bloky.py`,
  `tests/test_zpravy_tymove.py`, `tests/test_zpravy_upravy.py`,
  `tests/test_souvislosti.py`.
