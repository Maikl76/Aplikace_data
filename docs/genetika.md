# Genetika ve sportu

Modul má tři místa (modrá lišta nahoře) a každé dělá jednu věc:

| Místo | Co se tu dělá | Kdo |
|---|---|---|
| **Klienti** (`/genetika/klienti/`) | kdo má genetické vyšetření a co je u něj na řadě: souhlas → výsledek z laboratoře → zpráva | účet s přístupem ke genetice |
| **Geny** (`/genetika/geny/`) | co smí zpráva o každém genu říct: čtyři otázky s připraveným textem | potvrzuje garant, ostatní navrhují |
| **Další nastavení** (`/genetika/dalsi/`) | všechno ostatní: kdo za geny odpovídá, genetika a výsledky testů, kombinace genů, zakázané věty, výzkum, nový gen, odborné poznámky | správce, garant |

Běžná práce nepotřebuje nic dalšího. Stránka **Jak to funguje**
(`/genetika/navod/`) to vysvětluje na jedné obrazovce a má tři krátké kapitoly
se snímky (příprava, geny, klient; vyrábí je `demo/navod/vyrobit.sh`).

Jak modul odpovídá obsahovým podkladům v02 a co zůstává k rozhodnutí:
[genetika-soulad-s-podklady.md](genetika-soulad-s-podklady.md).

## Zásady

- **Zpráva řekne jen to, co potvrdil garant.** Otázka bez odpovědi se ve zprávě
  vynechá; dokud není potvrzené, co výsledek znamená, gen se do zprávy nedostane.
- **Garant rozhoduje sám a hned.** Kolega, který garantem není (správce, určený
  metodik), odpověď jen navrhne a garant ji jedním tlačítkem potvrdí, upraví,
  nebo nechá původní. Laborant texty jen čte.
- **Nic se nepřepisuje.** Změna odpovědi, která už platila, je nová verze karty;
  stará zůstane v historii a vydané zprávy se nemění. U každé odpovědi je
  zapsané kdo a kdy, u každé změny textu původní i nové znění.
- **Souhlas „Genetická data“ je brána ke všemu** a je jen pro dospělé (od
  18 let, podle data narození). Bez něj se genotyp neuloží; odvolání souhlasu
  smaže genotypy i hlavní cíl, vydané zprávy zůstávají.
- **Genotypy leží šifrovaně vlastním klíčem** (`GENETICS_ENCRYPTION_KEY`,
  jiný než klíč identity). Vidí je jen správce a účet s přístupem ke genetice
  klientů (Nastavení → Kolegové). Trenér genetiku nevidí nikdy, výzkumník vidí
  texty genů, ne genotypy.
- **Aplikace zápis laboratoře nehádá.** Viz *Jak laboratoř píše výsledky*.
- **Žádné genetické skóre, žádné doporučení sportu podle genů.** Měření genotyp
  nepotvrzuje ani nevyvrací.

## Příprava, jednou na začátku

1. **Kdo za geny odpovídá** (správce; *Další nastavení → Kdo za co odpovídá*,
   `/genetika/nastaveni/garanti/`). Stačí jedna osoba pro všechny geny –
   vybrat a *Bude odpovídat za všechny*. Rozdělit geny mezi víc lidí jde po
   oblastech na téže stránce; tam se oblasti také přidávají a upravují (název,
   popis, pořadí, ukazatele z testů, únava, vypnutí). Výchozích šest oblastí
   aplikace při startu doplní, proto je jde jen vypnout; oblast s kartami nejde
   vypnout ani smazat. Garantem může být správce, laborant i metodik.
2. **Jak laboratoř píše výsledky** (správce nebo garant; *Geny → Jak laboratoř
   píše výsledky*, `/genetika/laborator/`). U každého genu se podle jednoho
   vzorového výsledku vybere, jak je napsaný (např. `CC/CT/TT`, `RR/RX/XX`,
   `GG/AG/AA`, nebo vlastní tvar), a potvrdí se zaškrtnutím *Porovnáno se
   vzorovým výsledkem*. Bez potvrzení nejde výsledek genu opsat.
   - **Opačné vlákno DNA.** U variant A/T a C/G (IL6, FTO, SLC16A1) vypadá
     výsledek stejně, ať laboratoř čte kterékoli vlákno, takže záměna by dala
     klientovi opačný text a aplikace by ji nepoznala. U nich proto není nic
     předvyplněné a stránka nabízí větu, kterou se laboratoře zeptat. U ostatních
     variant aplikace opačné vlákno pozná a nabídne ho jako jeden ze zápisů.
   - **Podle čeho jsou písmena na kartě**, si pamatuje gen (*Podle čeho jsou
     písmena genotypů?* v odborné kartě, krok Varianta). IL6 a FTO jsou podle
     databáze dbSNP; SLC16A1 je jako v článcích (A1470T) podle genu, který leží
     na záporném vlákně, takže laboratoř píšící kladné vlákno uvede u téhož
     člověka TT místo AA – odpověď laboratoře aplikace převede správně. Změna
     téhle volby zápis vrátí k potvrzení.
   - Když se zápis mění a výsledky už v aplikaci jsou, je potřeba říct, zda byl
     zápis nastavený špatně (*přečíst znovu*), nebo laboratoř začala psát jinak
     (*nechat*).
3. **Geny** – aspoň jeden připravit (další kapitola).

Stav těchto tří kroků ukazuje Genetika i asistentka (*Co teď*).

## Geny: čtyři otázky

Gen je pojmenovaný podle toho, o čem je (*Kofein*, *Síla a výbušnost*,
*Vytrvalost*…). Na stránce genu (`/genetika/geny/<id>/`) jsou čtyři otázky,
vždy jedna na obrazovce, a vedle nich ukázka zprávy, která se mění, jak se píše:

| Otázka | Kde to v kartě je |
|---|---|
| Co gen dělá? | vysvětlení biologické funkce pro klienta |
| Co znamená výsledek? | text pro klienta ke každému genotypu |
| Co se z něj poznat nedá? | omezení interpretace |
| Co doporučit? | doporučení – žádné, jedno i víc, a vlastní |

- **Neověřené věty jsou zvýrazněné** a hned pod textem je, odkud to víme: citace
  s odkazem na článek a co z něj karta používá. Tlačítko *Souhlasí, použít
  a dál* větu potvrdí; jinak ji jde *vynechat*, nebo *napsat po svém*.
- Doporučení, ve kterém chybí údaj (např. dávka), nejde použít, dokud se
  nedoplní.
- Výrok, který zpráva nesmí říct (*Další nastavení → Zakázané věty*),
  se neuloží.
- **Geny, které zpráva nepoužívá**, jsou dole; zapíná a vypíná je garant nebo
  správce. Vypnutý gen se nikde neukáže, jeho texty i genotypy zůstanou.
- *Nový gen* se zakládá v *Dalším nastavení* (gen, rsID, oblast, genotypy, jiné
  zápisy); dál vedou stejné čtyři otázky.

**Kdy odpověď platí** (`apps/genetics/answers.py`). Karta si u každé otázky
pamatuje, kdo ji potvrdil a otisk potvrzeného textu (`GeneCard.answers`).
Odpověď platí, jen když otisk sedí – úprava téhož textu jinou cestou (průvodce
kartou, import) ji zneplatní, dokud ji garant nepotvrdí znovu. Karta schválená
celá (*Potvrdit celou kartu*, karty z dřívějška) má platné všechny čtyři.
Rozpracovaná odborná verze karty dostane stejnou změnu, aby ji při potvrzení
nevrátila zpět.

## Klienti: tři kroky ke zprávě

Seznam *Klienti* řadí nahoru ty, komu do zprávy chybí nejmíň, a u každého má
jedno tlačítko. Kdo v seznamu ještě není, přidá se ze všech klientů, nebo se
objeví sám, když dá souhlas v portálu. Stránka klienta (`/genetika/klient/<id>/`, i z karty klienta)
ukáže vždy jen krok, který je na řadě:

1. **Souhlas** – laboratoř zapíše podepsaný, nebo ho klient potvrdí v portálu.
2. **Výsledek z laboratoře** – u každého genu se klikne na to, co je na papíře;
   nabídka je ve tvaru, jaký laboratoř používá, a obsahuje i *není na výsledku*.
   Uložit jde jen se zaškrtnutím *Výsledek patří tomuto klientovi* – tím je
   vzorek ověřený. Oprava se uloží jako nový opis a původní přestane platit;
   výsledky vypnutých genů se do něj převezmou.
   - Gen, u kterého ještě není potvrzený zápis laboratoře, **počká**: opsat
     nejde, stránka to připomíná a zpráva o něm jen řekne, že ho laboratoř
     zpracovává. Po potvrzení zápisu stránka sama nabídne doplnění. Totéž platí
     pro dříve opsaný výsledek genu, u kterého se opačné vlákno nepozná.
3. **Zpráva** – jediná otázka na hlavní cíl, vedle celá zpráva a tlačítko
   *Vydat zprávu* (nebo *Připravit k vydání*, když účet vydávat nesmí). Kdo chce
   připsat pár vět, použije *Připsat slovo z laboratoře*.

Po vydání jde zprávu otevřít, stáhnout, předat, vydat novou verzi (jen na
výslovné přání – dvojí kliknutí druhou zprávu nezaloží) a připravit podrobnou
zprávu pro lékaře.

## Zpráva

Zpráva vzniká jen z ověřeného vzorku, pro **klienta** nebo pro **lékaře** (trenér
ji nedostává nikdy) a má číslo z řady `FTG-rok-číslo`. Při vydání se obsah zmrazí;
pozdější změna textů ji nemění.

**Klient** dostane krátkou zprávu, nejvýš tři strany, bez zdrojů a bez souhrnu od
jazykového modelu: u každého genu téma, co výsledek znamená, co se z něj poznat
nedá a co s tím; doporučení, která se u genů opakují, jsou jednou v části *Platí
pro každého*; k cíli klienta, co má smysl doměřit; geny, o kterých zpráva zatím
nic neříká, jednou větou.

**Lékař** dostane podrobnou zprávu (jen na přání klienta a se souhlasem
s předáním), v pořadí podle podkladů:

1. cíl klienta a dostupné podklady, 2. přehled genotypů, 3. výsledky podle
oblastí (*co víme → co z toho lze vyvodit → další krok*) s odbornými texty,
účinkem, důkazy a frekvencemi se zdrojem, 4. praktická doporučení s důvody,
5. co by bylo vhodné změřit, 6. omezení a **očíslované zdroje**, na které texty
odkazují.

- Do odborných textů jdou jen ověřené věty; neověřená věta ani pracovní značka se
  nevytiskne.
- Doporučení se slučují podle *klíče pro slučování*: stejný text = jedno
  doporučení; různé texty pod jedním klíčem se do zprávy nedostanou a laboratoř
  je vidí jako rozpor, který srovnají garanti.
- Souhrn na začátku zprávy pro lékaře napíše model z ověřených textů a kontroluje
  se proti zakázaným výrokům a číslům; bez modelu ho složí šablona.
- Zprávy vydané před touto podobou (12/2026) zůstávají, jak byly.

## Dotazník ke genetickému vyšetření

Zpráva potřebuje jedinou odpověď – **hlavní cíl klienta** (vytrvalost, síla,
hmotnost, zdraví, něco jiného). Vybírá se ve třetím kroku u klienta, nebo ho
klient zadá sám v portálu. Celý dotazník je **nepovinný**: slouží osobní
konzultaci a výzkumu, dá se uložit i zčásti vyplněný a chybějící odpověď se
nikdy nepočítá jako „ne“.

Sdílený dotazník `genetika` (Katalog → Dotazníky) vzniká ze seedu podle osnovy
podkladů: osm oddílů (profil a cíle, trénink a výkon, pohybový aparát,
regenerace, kofein, laktóza a výživa, hmotnost a metabolický kontext,
dostupnost dalších informací). Není to validovaný formulář – laboratoř ho
dokončí v *Metodika testování → Další nastavení → Dotazníky*; seed existující
otázky nepřepisuje.

- Osnova podle podkladů rozlišuje i subjektivní obtíže a doloženou diagnózu
  (*Byly obtíže vyšetřeny lékařem nebo fyzioterapeutem?*), načasování
  kofeinu vůči spánku (*Kofein méně než 6 hodin před spaním*), četnost
  mléčných výrobků a proteinových nápojů a načasování zažívacích obtíží
  (po jídle / při zátěži). Nové otázky seed doplní i do existujícího
  dotazníku na jejich místo v oddílu; vlastní otázky laboratoře zůstanou za
  otázkou, za kterou byly. Známé diagnózy se záměrně neptají (rozsah
  citlivých údajů jen na to, co zpráva použije); léky a doplňky ano.
- Otázky mají druh (škála, číslo, ano/ne, jedna nebo více možností, text)
  a mohou nabízet **nevím** a **netýká se**. Tyto stavy jsou plnohodnotné
  odpovědi a nikdy se nepřekládají na „ne“.
- Vyplňuje ho klient v portálu (Souhlasy a sdílení → Genetika, až po
  udělení souhlasu), nebo laboratoř u klienta ve třetím kroku → *Celý
  dotazník* (s volbou, zda odpovědi dával klient sám). Každé vyplnění je
  nový záznam; bere se nejnovější.
- **Scénáře karet** („Výstup odpovědi: …“) se napojují na otázku a odpověď
  (v průvodci kartou volba *spouští odpověď…*; uloženo jako *otázka* a *shoda odpovědi*, např.
  `{"choices": ["vytrvalost"]}`). Převod z Wordu napojí ty, jejichž znění
  je známé; zapnout je (*aktivní*) může až garant. Scénář
  s měřením se zapíná až s podmínkou ze stavitele – a i pak text mluví
  o výsledku vedle genotypu, měření genotyp nepotvrzuje.

## Odborná karta genu

Za každým genem je celá odborná karta: text pro lékaře, zdroje, důkazy, zakázané
věty, scénáře z dotazníku a historie změn. **Pro zprávu klientovi ji vyplňovat není
potřeba.** Otevře se z genu odkazem *Odborné podrobnosti*.

- *Upravit odborné texty* otevře průvodce osmi kroky (`/genetika/karta/<id>/upravit/`):
  varianta, co gen dělá, texty pro genotypy, doporučení s důvody, kontext
  z dotazníku, co zpráva říkat nesmí, zdroje a důkazy, kontrola a potvrzení.
  U potvrzené karty vznikne nová verze; platí, až ji garant *potvrdí celou* ze
  souhrnu. Kdo garantem není, kartu garantovi předá.
- U doporučení s důvodem *budoucí měření* jde vybrat test z katalogu a pro jaký
  cíl klienta má smysl – zpráva ho pak nabídne jen klientovi s tímto cílem.
- Potvrzení celé karty zastaví jen to, co by klient dostal neověřené, prázdné nebo
  zakázané. Revizní záznamy z podkladů, frekvence bez zdroje a neúplné důkazy jsou
  poznámky.
- **Zkratka pro víc karet najednou:** *Načíst z Wordu* (správce,
  `/genetika/nastaveni/karty/`) založí z dokumentu s podklady verzi 1 *původní
  znění* (jen ke čtení) a verzi 2 *návrh*. Totéž umí příkaz

      python manage.py nacist_genove_karty "C:\cesta\01_Genove_karty_plne_zneni_v02.docx"

### Odborné poznámky

Stránka *Další nastavení → Odborné poznámky ke kartám* (`/genetika/revize/`) prochází zbytek
podkladů po jednom úkolu na obrazovce: revizní záznamy (přijmout návrh, ponechat
původní, vyřadit – vždy s odůvodněním), řádky důkazů a odborné texty se značkou.
Neověřené texty pro klienta jsou v ní také, rychleji se ale vyřeší v *Genech*. Na
konci je souhrn karty: co se změnilo, rozhodnutí a tlačítko garanta *Potvrdit celou
kartu*, nebo *Vrátit s připomínkou*.

### Vrátit rozhodnutí

Rozhodnutí o odborné poznámce jde vrátit jedním klikem (přijatý návrh AI i ruční
řešení – *Upravit návrh*, *Ponechat původní text*, vyřazené věty, rozhodnutí
revizního záznamu):

- **Hned po akci** – na další stránce je pruh se zprávou („Návrh AI přijat –
  …“) a tlačítkem *Vrátit*. Pruh je jen jednou, hned po akci.
- **Později v souhrnu karty** – v části *Rozhodnutí* má každé
  rozhodnutí *Vrátit*, dokud karta není schválená a text se od rozhodnutí
  nezměnil (ručně upravený text se nepřepisuje – vrátí se ručně v průvodci
  kartou).

Vrácení vrátí text karty **přesně** na předchozí znění (i se značkou
[OVĚŘIT …]), úkol se vrátí do fronty a návrh AI, který rozhodnutí přinesl, se
znovu nabídne. U revizního záznamu se rozhodnutí vrátí na *K rozhodnutí*
a text karty na znění před rozhodnutím. Zdroj z PubMedu, který s rozhodnutím
přidal návrh AI, z karty zmizí, když na něj žádný jiný text karty neodkazuje
(článek v knihovně zůstane). V historii zůstane obojí: původní rozhodnutí
se štítkem *vráceno* a záznam „Vráceno: …“ (kdo, kdy, zrušené a obnovené
znění); vrácená rozhodnutí se do postupu „hotovo X z Y“ nepočítají.

V kroku *Kontrola* průvodce kartou jsou zápisy z revize krok za krokem jen ke
čtení (vrací se v souhrnu karty). Revizní záznam přepnutý v kroku Kontrola na
*K rozhodnutí* vrátí text karty na znění před rozhodnutím – text tak vždy
odpovídá rozhodnutí. Při přenosu do jiné instance se rozhodnutí přenese
i s tím, zda bylo vrácené; změněný text se tam dohledá podle obsahu.

### Návrhy AI

Se zapnutým jazykovým modelem (Nastavení → Klíče a model; mimo zkušební
provoz jen lokální model nebo model v síti pracoviště) připraví tlačítko
*Připravit návrhy pro celou kartu* (na obrazovce úkolu nebo v přehledu) ke
každému otevřenému úkolu návrh: řešení (upravit / ověřeno / vyřadit, u
záznamu upravit podle návrhu / ponechat / vyřadit), nové znění, zdůvodnění se
štítky zdrojů, jistotu a co má člověk před přijetím zkontrolovat. Běží na
pozadí; obrazovka úkolu se během přípravy sama obnovuje.

- Model dostane **jen obsah karty**: texty, zdroje S1… s abstraktem, hlavním
  zjištěním, omezením a úrovní evidence z knihovny článků, nepřípustné
  výroky a **kandidátní články z PubMedu** k variantě (rsID + sport, výkon,
  trénink; jen ty, které karta ještě nemá). Nic o klientech.
- **Nový zdroj** smí navrhnout jen z kandidátů z PubMedu (v textu
  `[NOVÝ ZDROJ]`). Po přijetí se přidá jako další zdroj karty (S…) s názvem
  „Nový zdroj z PubMedu (návrh AI) – k ověření“ a jako **navržený článek**
  v knihovně (štítky genetika, gen, rsID); zařadí ho správce. Článek, který
  karta už má, dostane stejný štítek.
- **Kontrola návrhu**: řešení povolené pro daný úkol, zdůvodnění, žádná
  značka k ověření, žádný nepřípustný výrok, odkazy jen na existující štítky
  zdrojů, čísla jen z podkladů, nový zdroj jen z kandidátů. Návrh s výhradou
  nejde přijmout jedním klikem – opraví se přes *Upravit návrh*.
- **Dvě tlačítka: přijmout, nebo upravit.** *Přijmout návrh* provede akci
  úkolu s odůvodněním „Návrh AI (model) přijat: …“; do historie karty se
  zapíše i s tím, že šlo o návrh AI, a v souhrnu má štítek *návrh AI*.
  *Upravit návrh* otevře úpravu s textem, jaký by byl po přijetí, a se
  zdůvodněním „Podle návrhu AI (model): …“; text i zdůvodnění jde změnit
  a uložit (v souhrnu štítek *podle návrhu AI*). U revizního záznamu
  předvyplní odůvodnění a rozhodnutí se vybere pod ním. U textu se značkou
  [OVĚŘIT] je navíc *Ponechat původní text* – když se AI splete a tvrzení
  je ve zdroji doložené, text zůstane a zmizí jen značka. Ruční řešení
  (ověřeno ve zdroji, vyřadit věty, vlastní text) se ukazuje jen u úkolu bez
  návrhu AI. Hromadné přijetí není; platný návrh se znovu nepřipravuje
  a návrh ke staršímu znění textu se nepřijme.
- Bez modelu revize funguje stejně, jen bez návrhů; bez internetu (offline
  server) návrhy vzniknou bez kandidátů z PubMedu.

## Návrhy karet ze souboru

Kartu připravenou mimo aplikaci nese soubor `katalog/karty/<gen>.json`:
varianta a její verze – původní znění z podkladů (v1, jen ke čtení) a návrh
(v2). Příkaz

    python manage.py nacist_navrhy_karet

ho načte do katalogu; běží sám při každé aktualizaci (`spustit.bat`,
`deploy/pa-update.sh`) a založí jen varianty, které v katalogu ještě nejsou –
existující kartu nikdy nepřepíše. Karta vznikne jako návrh, přidá se do
panelu laboratoře a garant ji projde čtyřmi otázkami (*Geny*).

Značky **[OVĚŘIT …]** a **[DOPLNIT zdroj …]** (i ve tvaru `[S3, OVĚŘIT]`)
znamenají větu, kterou ještě nikdo neporovnal se zdrojem: v *Genech* je
zvýrazněná, zdroj je pod ní a potvrzením odpovědi značka zmizí. Značka
**[DOPLNIT …]** s chybějícím údajem (např. dávkou) potvrdit nejde – údaj se
doplní, nebo se věta vynechá. Do zprávy se žádná značka ani neověřená věta
nedostane nikdy. Soubor nese i **téma** genu pro klienta (`subtitle`, např.
*Kofein*) a zda je gen zapnutý (`is_active`): FTO, TCF7L2 a SLC16A1 jsou
vypnuté, dokud je garant nezapne.

V repozitáři je deset souborů, jeden pro každou variantu panelu:

| Soubor | Karta | Co nese |
|---|---|---|
| `ace.json`, `col5a1.json`, `il6.json`, `ppargc1a.json`, `cyp1a2.json` | ACE, COL5A1, IL6, PPARGC1A, CYP1A2 | v1 původní karta z podkladů v02 převedená aplikací; v2 návrh podle revizní priority karty: nové texty pro genotypy (co studie uvádějí, co z výsledku určit nejde), obecná doporučení místo doporučení podle genotypu (včetně budoucího měření testem z katalogu), neutrální texty scénářů z dotazníku (vypnuté), nepřípustné výroky, zdroje s názvy, řádky důkazů a úkoly k ověření |
| `actn3.json` | ACTN3 | v1 původní karta; v2 navazuje na revizi v0.2 z podkladů – revidované texty, důkazy E01–E05, výroky a zdroje S1–S6 zůstávají, doplněno omezení, obecná doporučení a texty scénářů |
| `mcm6-lct.json` | MCM6/LCT | v1 původní karta; v2 s pozdějšími návrhy klientských formulací z podkladů, scénáře k whey napojené na otázku dotazníku |
| `slc16a1.json`, `fto.json`, `tcf7l2.json` | SLC16A1, FTO, TCF7L2 | karty bez původního obsahu (v podkladech jen osnova): v1 návrh od začátku – biologie, omezení, opatrné texty pro genotypy, obecná doporučení, výroky, zdroje bez DOI a důkazy; osnovové úkoly zůstávají v revizních záznamech spolu s úkolem rozhodnout o zařazení do V1 |

Potvrzení celé karty najednou brání jen neověřené a chybějící texty pro
klienta; revizní záznamy z podkladů jsou odborné poznámky a nic neblokují.
U ACTN3 jsou texty z revize v0.2; v přehledu změn návrhu je doslovné znění
„Zdroje a změny proti původní kartě“ z podkladů.

Soubory nesou i **kombinace variant** (`interakce`, 18 hypotéz z původních
karet ACE, ACTN3, COL5A1, CYP1A2, IL6 a PPARGC1A): původní znění zůstává,
v *důkazech a poznámkách* je pokyn, kam text patřil („doplnění textu
pro …“), oprava identifikátoru AMPD1 (rs1760279 → rs17602729 podle revize
ACTN3, zdroj S6) a co ke kombinaci chybí (neurčený genotyp druhé varianty,
kombinace s tréninkem či zátěží). Ke kartě se založí **jednou** – i do
katalogu, kde karta už je; smazaná kombinace se při další aktualizaci
nevrátí. Přehled změn neschváleného návrhu se ze souboru doplní, jen když ho
nikdo neupravil.

Stejné obecné doporučení pod jedním *klíčem pro slučování* má ve všech
návrzích jedno znění (např. `trenink-podle-mereni` u ACE, ACTN3, PPARGC1A
a SLC16A1) – zpráva ho spojí do jednoho doporučení s více důvody; rozpor
„k odbornému posouzení“ zůstává pro skutečně odlišná doporučení. Texty
budoucího měření jsou podle cíle klienta a neslibují srovnání s normou.
Migrace `0005` obojí přenese i do existujícího katalogu – jen u neschválených
karet a jen u textů, které nikdo neupravil (`apps/genetics/draft_updates.py`).

## Knihovna článků ke kartám

Studie, které genové karty citují (a několik doplňkových, o které si karty
samy říkají značkou DOPLNIT), jsou připravené v `katalog/clanky/genetika.json`:
DOI, PMID, název, autoři, abstrakt z PubMedu a kurátorem navržené *hlavní
zjištění pro praxi*, *omezení*, *populace* a *úroveň evidence*. Příkaz
`nacist_clanky` (volá ho `spustit.bat` i `deploy/pa-update.sh`) je založí
jako **navržené** – jen chybějící podle DOI, PMID nebo názvu a roku, nic
nepřepisuje – a připojí je ke zdrojům karet (S1, S2…) a k důkazům, které se
opírají jen o ně. Zařazení je na správci v **Článcích**: před ním texty
zkontrolujte, model dostane jen zařazené. Články nesou štítky `genetika`,
gen a rsID, takže se v knihovně dají vyhledat.

Co se nepodařilo dohledat a čeká na garanta: zdroj S5 karty COL5A1 (neúplný
fragment „elders in Taiwan“) a zdroj S5 karty IL6 (Ben-Zaken 2017 pod
uvedeným názvem neexistuje; doložitelná studie k témuž tvrzení je Yamin
2008, která v knihovně je). Zdroj S3 karty PPARGC1A je v časopise bez
PubMedu a DOI – záznam je bez abstraktu, zjištění doplní garant.

## Ukázkové vzorky ve zkušebním provozu

Ve zkušebním provozu (DEMO_MODE) založí aktualizace prvním třem dospělým
klientům podle kódu souhlas s genetickými daty a jeden vzorek
s fiktivními genotypy pro aktivní panel (`ukazkova_genetika`). Vzorek je
označený jako fiktivní a **nepotvrzený**: že výsledek patří klientovi, potvrdí
člověk ve druhém kroku, stejně jako u skutečného výsledku. Nezletilé klienty
příkaz přeskočí a napíše proč. Mimo zkušební provoz se nic neděje, vzorky
jde založit jen vyjmenovaným klientům:

    python manage.py ukazkova_genetika --kody FTVS-0001 FTVS-0003

## Přenos genetiky mezi instancemi

Genetika se připravuje na jednom místě – třeba ve zkušebním provozu na
PythonAnywhere – a do ostatních instancí (laboratorní počítač, fakultní
server) se přenese balíčkem: **Nastavení → Další nastavení → Přenos nastavení → Jen genetika
a články** (nebo celý balíček tlačítkem *Stáhnout balíček*), v cílové
instanci *Nahrát balíček* a po kontrole náhledu *Načíst do této aplikace*.
Přes git totéž s celým katalogem: `ulozit-katalog.bat` / `nacist-katalog.bat`.
Před stažením balíčku aktualizujte obě instance na stejnou verzi aplikace.

Přenese se:

- oblasti (název, popis, pořadí, vypnutí, přepínač měření ve zprávě, únava)
  i s **ukazateli** pro „Co víme“ – podle kódů; ukazatel, který v cílové
  instanci není, načtení zastaví se srozumitelnou zprávou (pak načtěte celý
  balíček s katalogem testů),
- varianty, panel a laboratoř se zápisem genotypů a s tím, kdo a kdy zápis
  potvrdil; zápis, který už potvrdili v cílové instanci, se nepřepíše (laboratoř
  tam může psát jinak),
- karty všech verzí: stav, datum schválení, odpovědi na čtyři otázky
  i s návrhy kolegů, texty, doporučení (i nepoužitá), scénáře,
  nepřípustné výroky, zdroje a důkazy **napojené na články knihovny**
  (podle DOI, PMID, nebo názvu a roku) a revizní záznamy s rozhodnutím,
  odůvodněním a datem; rozpracovaná revize pokračuje, kde skončila,
- **kdo kartu schválil a kdo rozhodl** revizní záznam: s účtem se spáruje,
  jen když je v cílové instanci účet se stejným přihlašovacím i celým jménem
  (jinak by se rozhodnutí připsalo jinému člověku); jinak se uloží a ukáže
  jméno. Soubor `katalog/katalog.json` v repozitáři (přes git) nese jen
  jména, přihlašovací jména ne,
- interakce a obecné nepřípustné výroky,
- knihovna článků (bez PDF) se stavem zařazení, hlavním zjištěním a tématy
  a dotazník ke genetickému vyšetření.

Nepřenáší se účty – **garanty oblastí přiřaďte v cílové instanci znovu**
(Genetika → Další nastavení → Kdo za co odpovídá) –, PDF článků, nepotvrzené návrhy AI (k článkům
i k revizi karet; v cílové instanci se dají vytvořit znovu) a historie změn.
Vzorky, genotypy, souhlasy a zprávy klientů do balíčku nepatří nikdy.

Genetika se **zrcadlí**: načtení ji srovná podle balíčku. Interakce, obecné
nepřípustné výroky a vlastní oblasti bez karet, které v balíčku nejsou (ve
zdrojové instanci smazané nebo přejmenované), se smažou – náhled je ukáže ve
sloupci *Smazané*. Interakce varianty, o které balíček nic neví, výchozí
oblasti a oblasti s kartami zůstanou; karty, varianty ani články se nemažou
nikdy. Proto genetiku upravujte jen na jednom místě a přenášejte jedním
směrem. Opakované načtení stejného balíčku nic nemění; části karty se
nahradí, jen když se liší (náhled pak kartu ukáže jako změněnou). Článek bez
DOI a PMID se páruje podle názvu a roku – po přejmenování přijde jako nový.

## Klíč

`python manage.py zajisti_klic` doplní do `.env` i `GENETICS_ENCRYPTION_KEY`
(spustit.bat ho volá při každém startu). Klíč se nesmí měnit ani ztratit –
zálohujte ho spolu s databází, stejně jako klíč jmen.

## Genetika a výsledky testů

Zásada: **měření mluví první, genotyp je kontext.** Zpráva měření nikdy
nepopisuje jako potvrzení nebo vysvětlení genotypu.

- **Klient** v genetické zprávě hodnoty měření nemá – ty jsou ve zprávě z testování.
  Dostane jen, co má podle jeho cíle smysl doměřit (a kdy to naposledy měřil),
  a výsledek pokusu s kofeinem, pokud ho dělal.
- **Měření ve zprávě pro lékaře** (*Další nastavení → Genetika a výsledky testů*, správce): *Jen
  dostupnost* uvede, které výsledky jsou k dispozici, bez hodnot; *Hodnoty* ukáže
  u oblasti poslední hodnotu z posledního roku s testem, kvalitou, normou (jen
  s referenčním souborem) a změnou podle MDC. Ukazatele oblasti se vybírají u oblasti.
- **Únava a RPE.** Oblast se zapnutým sledováním (výchozí Regenerace) ukáže lékaři
  subjektivní únavu z testovacích dnů a RPE po testech, bez výkladu.
- **Scénáře s měřením** v odborné kartě mají podmínku ve stejném zápisu jako pravidla;
  vyhodnocují se nad posledním testovacím dnem a zapíná je garant.
- **Pokus s kofeinem.** U provedení testu (stránka zadávání → *Podmínky provedení*) se
  zapíše dávka v mg/kg. Zpráva takové provedení porovná s nejbližším provedením téhož
  testu bez kofeinu.
- **Souvislost ve zprávě z testování.** Zpráva z testování pro klienta nebo lékaře
  dostane část *Souvislost s genetickým vyšetřením*: číslo a datum vydané genetické
  zprávy a zjištěné genotypy. Bez vydané zprávy, bez souhlasu a pro trenéra se neobjeví.

### Pravidla s genotypem (souvislosti mezi metodikami)

Pravidlo laboratoře (Metodika testování → Další nastavení → Pravidla) může spojit **genotyp
z vydané genetické zprávy** s výsledky testování – třeba „ACTN3 CT a zároveň
VO2max nad 50 ml/kg/min“. Ve zprávě z testování je pak v kapitole *Souvislosti
mezi metodikami*: co se sešlo (měření s datem, genotyp s genetickou zprávou
a verzí karty), co z toho plyne, další krok, zdroje a věta, že měření má
přednost před genotypem. Podrobně v [pravidlech](pravidla.md#souvislosti-mezi-metodikami).

- **Garant schvaluje.** Pravidlo s genotypem dává nálezy, až je platné
  (zapne metodik pravidel) **a** jeho verzi schválí **garant každé dotčené
  oblasti**. Přehled je v *Genetika → Další nastavení → Genetika a výsledky testů* (tlačítko
  *Ke schválení* u pravidel, která čekají na vás); stránka pravidla pro
  garanta ukáže podmínku, okno, texty, zdroje a kontrolu nepřípustných výroků.
  Schválení jde vzít zpět; nová verze pravidla ho nemá.
- **Genotyp jen jako kontext k měření.** Podmínka s genotypem musí být ve
  „všechny zároveň“ vedle podmínky z měření nebo dotazníku – nikdy sama ani
  ve „aspoň jedna“ (výklad genotypu patří do karty). Scénář karty genotyp
  nečte.
- **Kdo ji uvidí.** Jen klient a lékař s platným souhlasem a s vydanou
  genetickou zprávou pro téhož čtenáře; trenér nikdy. Bez souhlasu (nebo po
  jeho odvolání) se genotyp nečte a souvislost nevznikne.
- **Nepřípustné výroky** (globální i ze schválených karet) se kontrolují při
  schválení garantem, při přeformulování souvislosti ve zprávě, u textu od
  jazykového modelu a při vydání zprávy z testování.
- **Model** dostane schválený text souvislosti a co se sešlo bez genotypu –
  genotypy ne.

## Výzkum: anonymizovaný export a vlastní frekvence

Stránka *Genetika → Další nastavení → Výzkum* (`/genetika/vyzkum/`; správce, nebo
účet s přístupem ke genetice i k exportům) nabízí **anonymizovaný export** (ZIP) a **jak časté
jsou výsledky u klientů laboratoře**. Do obojího
vstupují jen klienti s platným souhlasem **se sekundárním použitím pro
výzkum** a zároveň **s genetickými daty** a s ověřeným vzorkem.

- Export obsahuje `sportovci.csv` (pohlaví, věkové pásmo, sport, úroveň),
  `genotypy.csv` (z posledního ověřeného vzorku, jen aktivní varianty),
  `mereni.csv` (hodnoty dne všech klíčových ukazatelů po měsících,
  subjektivní únava), `dotaznik.csv` (jen volby a čísla, žádný volný text)
  a `README.txt` s popisem sloupců a podmínkami.
- Osoba má stálý identifikátor bez vazby na kód (hash odvozený tajným
  klíčem instance); kód ani jméno se neexportují, data jsou jen po měsících.
- Export se vydá **od 5 osob**; každé stažení je v auditu. Na offline
  serveru ho uloží `python manage.py vyzkumny_export --cil soubor.zip`.
- Frekvence se ukážou u varianty od 5 výsledků. Frekvence není mírou
  výhodnosti genotypu; karty dál uvádějí frekvence z literatury se zdrojem.
