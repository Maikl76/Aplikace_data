# Genetika ve sportu

Modul pro panel genových variant (ACE, ACTN3, COL5A1, CYP1A2, IL6, MCM6/LCT,
SLC16A1, PPARGC1A, FTO, TCF7L2 – podle podkladů) a pro to, co z něj smí do
zprávy. Tahle fáze (kostra) řeší **obsah a data**: karty s revizí a schválením,
souhlas, vzorek a genotypy. Genetická zpráva a propojení s měřením jsou další
fáze (viz konec).

Jak modul odpovídá obsahovým podkladům v02 (genové karty, dotazník a report,
kontrola úplnosti) a co zůstává k rozhodnutí: [genetika-soulad-s-podklady.md](genetika-soulad-s-podklady.md).

## Zásady

- **Obsah je data s verzí a historií.** Genová karta má stav *původní znění →
  návrh → v revizi → schváleno → nahrazeno/vyřazeno*. Původní znění z podkladů
  a schválené verze nikdo nepřepíše – změna je nová verze. Sporná tvrzení a co
  se má doplnit jsou revizní záznamy (původní znění, návrh, důvod, zdroj,
  rozhodnutí).
- **Schvaluje garant oblasti.** Za každou oblast (Výkon a trénink, Pohybový
  aparát, Regenerace, Kofein, Laktóza, Hmotnost a metabolický kontext) odpovídá
  garant; jen on smí kartu své oblasti schválit, a jen bez blokujících
  nedostatků (interpretace pro každý genotyp, důvod u každého doporučení, žádný
  nepřípustný výrok).
- **Karty upravuje jen určený člověk.** Číst je smí každý v laboratoři;
  připravovat a upravovat (průvodce kartou, revize, odeslání garantovi, nová
  verze, kombinace variant) jen správce, garant své oblasti a metodik, kterého
  správce pro oblast určil v *Kolegové → Přístup* (podrobně
  [pristupy.md](pristupy.md#genové-karty-kdo-je-upravuje)). Laborant karty
  jen čte.
- **Souhlas „Genetická data“ je brána ke všemu** a je jen pro dospělé (od
  18 let, podle data narození). Bez něj se genotyp neuloží; odvolání souhlasu
  genotypy smaže, vzorek zůstane jen jako záznam bez dat, vydané zprávy
  zůstávají.
- **Genotypy leží šifrovaně vlastním klíčem** (`GENETICS_ENCRYPTION_KEY`,
  jiný než klíč identity). Vidí je jen správce a účet s přístupem ke genetice
  sportovců (Kolegové → Přístup). Trenér genetiku nevidí nikdy, výzkumník vidí
  karty, ne genotypy.
- **Vypnutí.** Varianta jde vypnout (nikde se neukáže, genotypy zůstanou),
  z panelu jde vyřadit, karta jde vyřadit. Nic se nemaže.

## Kde co je

| Kde | Co |
|---|---|
| menu **Genetika** | průvodce nastavením (4 kroky s tlačítkem *Další krok*), přehled variant a karet s *Upravit* / *Schválit*, fronta „čeká na garanta“, garanti, panely, počet vzorků, výzkum; odkaz *Jak to funguje* |
| **Genetika → nastavení** | `/genetika/nastaveni/garanti/` (správce: oblasti a garanti; oblast se přidává a upravuje na `/genetika/nastaveni/oblasti/…`), `/genetika/nastaveni/karty/` (nahrání Wordu), `/genetika/nastaveni/panel/` (laboratoř, zápis genotypů, vypnutí variant) |
| **Genetika → karta** | čitelná verze karty, kontrola před schválením, tlačítka *Upravit*, *Poslat k revizi*, *Schválit*, *Vrátit k úpravě*, *Nová verze*, *Vyřadit*. Každá sekce má u nadpisu nápovědu (ⓘ – najetí myší, na tabletu ťuknutí): co sekce znamená, jestli a kde se dá upravit (podle stavu karty a role, s odkazem na krok průvodce) a s čím souvisí – texty v `apps/genetics/card_help.py` |
| **Genetika → Nová karta** | `/genetika/karta/nova/`: gen, rsID, oblast, genotypy (a jiné zápisy); vznikne varianta, návrh karty v1 a položka panelu; dál vede průvodce kartou |
| **Genetika → karta → Upravit** | průvodce kartou (`/genetika/karta/<id>/upravit/`): přehled osmi kroků se stavem z dat a stránka pro každý krok (`…/upravit/<krok>/`): varianta, co gen dělá, texty pro genotypy, doporučení s důvody, kontext z dotazníku (scénáře i jejich texty), co zpráva říkat nesmí, zdroje a důkazy, kontrola a schválení (revizní záznamy, *Poslat k revizi*, *Schválit*) |
| **Genetika → Jak to funguje** | `/genetika/navod/`: obsah – lidé – zpráva, kdo co dělá, stav nastavení; *Průvodce se snímky* po kapitolách (`/genetika/navod/<kapitola>/`) – kroky se snímky z ukázkové instance a očíslovanými vysvětlivkami; snímky i video ke kapitole vyrábí `demo/navod/vyrobit.sh` (viz `demo/navod/README.md`) |
| **karta sportovce → Genetika** | postup v pěti krocích (souhlas → vzorek → ověření → dotazník → zpráva) s *Další krok*; zápis podepsaného souhlasu / odvolání, dotazník, vzorky, genotypy, *Ověřit příslušnost* výsledku, nový vzorek, sestavení genetické zprávy |
| **portál sportovce → Souhlasy a sdílení → Genetika** | sportovec souhlas uděluje a odvolává sám, vyplňuje dotazník; vydanou zprávu pro sportovce vidí v Mých výsledcích |
| **Genetika → Revize a schválení** | `/genetika/revize/`: přehled rozpracovaných karet s postupem, jeden úkol na obrazovce (`/genetika/revize/karta/<id>/`) s odůvodněním a návrhem AI, souhrn karty ke schválení garantem (`…/souhrn/`) |
| **Genetika → Interakce variant** | `/genetika/interakce/`: kombinace genotypů více variant (hypotéza → schváleno / zamítnuto), formulář ve čtyřech částech (i s variantami mimo katalog a s důkazy a poznámkami k posouzení), varianta mimo panel se označí; volitelný pátý krok nastavení. Na stránce karty jsou všechny kombinace, ve kterých varianta je – i z jiných karet – s tím, co chybí v panelu |
| **Genetika → Měření v genetické zprávě** | jeden přepínač (správce) na stránce Genetika: *Jen dostupnost (V1)* – zpráva uvede, které výsledky z testování jsou k dispozici, bez hodnot; *Hodnoty měření* – hodnota s testem, datem a kvalitou, norma jen s referenčním souborem |
| **administrace → Genetika** (pro pokročilé) | totéž co průvodce; navíc jen vzorky ke čtení a technické záznamy |

## Postup

Běžná práce se dělá v aplikaci: stránka **Genetika** vede čtyřmi kroky
nastavení, u každého říká, co chybí, a tlačítko *Další krok* otevře to, co je
na řadě. Stránka **Genetika → Jak to funguje** (`/genetika/navod/`) vysvětluje
celek (obsah – lidé – zpráva, kdo co dělá). Administrace Djanga je jen „pro
pokročilé“ (vzorky ke čtení, technické záznamy); účet pro ni potřebuje „Stav
týmu“ (is_staff) a skupiny oprávnění srovná `seed_roles` (spustit.bat
i aktualizace serveru ho volají samy).

1. **Oblasti a garanti** (jen správce; `/genetika/nastaveni/garanti/`). Ke
   každé oblasti aspoň jeden garant z účtů správce, laborant nebo metodik (totéž
   jde u účtu v *Kolegové → Přístup*). Bez garanta nejde karta oblasti
   schválit. Tamtéž *Přidat oblast* a u každé *Upravit oblast*
   (`/genetika/nastaveni/oblasti/<id>/`): název, popis, pořadí, **ukazatele
   oblasti** (co zpráva ukáže v části „Co víme“ před genotypem), sledování
   únavy a RPE, vypnutí a zapnutí. Výchozích šest oblastí aplikace při startu
   doplní, proto je jde jen vypnout; vlastní prázdnou oblast i smazat. Výchozí
   ukazatele (výkon, pohybový aparát, hmotnost) se oblasti doplní jen jednou –
   když je správce odškrtne, start aplikace je nevrátí. Oblast
   s kartami nejde vypnout ani smazat – karty se nejdřív přesunou (průvodce
   kartou → krok Varianta; schválená karta přes *Nová verze k revizi*, kterou
   pak schválí garant nové oblasti). Administrace pro oblasti potřeba není.
2. **Genové karty** (správce, garant své oblasti nebo metodik určený pro
   oblast; *Načíst z Wordu* jen správce). Tlačítko *Nová karta*
   (`/genetika/karta/nova/`) založí variantu – gen, rsID, oblast, genotypy
   přesně jak je píše laboratoř, případně jiné zápisy (`CC=RR, CT=RX`) –
   a první návrh karty; varianta se rovnou přidá do panelu. Dál vede
   *průvodce kartou* (bod 4). Zkratka pro víc karet najednou: *Načíst
   z Wordu* (`/genetika/nastaveni/karty/`) – pro každou kartu z dokumentu
   vznikne verze 1 *původní znění* (jen ke čtení) a verze 2 *návrh*; pozdější
   revizní texty z podkladů (ACTN3 v0.2, LCT) jsou rovnou v návrhu a rozdíl je
   zapsaný v revizních záznamech, karty bez původního obsahu (SLC16A1, FTO,
   TCF7L2) vzniknou jako návrh s úkoly k doplnění, zároveň vznikne panel
   „Panel variant z podkladů“. Varianty, které v katalogu už jsou, se
   nepřepíší. Totéž umí příkaz:

       python manage.py nacist_genove_karty "C:\cesta\01_Genove_karty_plne_zneni_v02.docx"

   Návrhy karet uložené v repozitáři (`katalog/karty/*.json`) se načtou samy
   při aktualizaci – viz *Návrhy karet ze souboru*.

3. **Panel a laboratoř** (jen správce; `/genetika/nastaveni/panel/`). Která laboratoř
   genotypizuje; u každé varianty *Použít* (vypnutá varianta zmizí ze zpráv,
   uložené genotypy zůstanou) a zápis laboratoře ve tvaru `RR=CC, RX=CT, XX=TT`
   (předvyplněno z jiných zápisů varianty). Aplikace zápis nikdy nehádá: co
   nejde převést, uloží jako *nejasný zápis*. Není-li žádný panel, vznikne
   „Panel laboratoře“ se všemi variantami.
4. **Revize a schválení.** Nejjednodušší cesta je *Revize a schválení*
   krok za krokem (viz níže): úkol po úkolu, s návrhy AI, garant schvaluje ze
   souhrnu. Pro podrobnou úpravu otevře *Upravit* v tabulce karet průvodce
   kartou (`/genetika/karta/<id>/upravit/`): přehled osmi kroků, u každého
   stav z dat („chybí text pro CT“, „2 doporučení bez důvodu“) a tlačítko
   *Další krok*. Každý krok je jedna stránka s jedním formulářem, připomínkou,
   co se v něm nesmí (včetně nepřípustných výroků karty), a vedle polí
   původním zněním z podkladů nebo předchozí verzí:
   1. *Varianta* – gen, rsID, oblast, genotypy (u varianty se schválenou
      kartou nebo uloženými výsledky jde zápis genotypů jen číst), jiné zápisy,
      zdroj frekvencí.
   2. *Co gen dělá* – pro klienta, omezení interpretace, odborně.
   3. *Texty pro genotypy* – text pro klienta ke každému genotypu (povinný),
      frekvence se zdrojem, odborné znění.
   4. *Doporučení s důvody* – doložená interpretace varianty / odpověď
      v dotazníku / obecný postup / budoucí měření s testem z katalogu; bez
      důvodu kartu nejde schválit. U budoucího měření se zaškrtne, pro jaký
      **cíl klienta** (otázka *cil* dotazníku) má smysl – zpráva ho pak
      nabídne jen klientovi s tímto cílem; nic = bez ohledu na cíl.
   5. *Kontext z dotazníku* – scénáře: odpověď sportovce, která je spouští,
      text pro každý genotyp, zapnutí (jde jen se spouštěcí odpovědí), nové
      scénáře; scénář s měřením má podmínku ze stavitele (druh, ukazatel,
      operátor, práh, strana / režim / rychlost – stejný zápis jako u pravidel)
      a zapnout jde jen s podmínkou.
   6. *Co zpráva říkat nesmí* – výroky karty (jeden na řádek); společné výroky
      pro všechny karty mění správce.
   7. *Zdroje a důkazy* – citace s odkazem a řádky důkazů (E01…: znak, podklad
      a omezení, použití ve zprávě, zdroje).
   8. *Kontrola a schválení* – kontrolní seznam (blokující / k doplnění),
      rozhodnutí revizních záznamů: **ponechat původní znění / upravit podle
      návrhu / vyřadit z karty**, vždy s odůvodněním (bez něj se rozhodnutí
      neuloží). U interpretace genotypu a vysvětlení pro klienta se rozhodnutí
      propíše do textu karty (jen když text je jedno z obou znění – ruční
      úprava zůstane). Nerozhodnutý záznam a rozhodnutí bez odůvodnění
      schválení zastaví; stejně tak frekvence genotypů bez zdroje.
      *Poslat k revizi garantovi*; garant tu kartu *schválí* (jen bez
      blokujících nedostatků) nebo *vrátí k úpravě*.

   Schválené znění je neměnné; *Nová verze* na stránce karty otevře průvodce
   nové verze s předchozím zněním vedle polí.
5. **U sportovce** (karta sportovce → Genetika) vede postup pěti kroky:
   souhlas (v portálu, nebo laboratoř zapíše převzatý podepsaný) → vzorek
   a výsledek (opsané genotypy) → ověření příslušnosti (výsledek patří tomuto
   sportovci) → dotazník → zpráva. *Další krok* skočí na to, co je na řadě.
   Do zprávy jde jen ověřený vzorek.

## Klíč

`python manage.py zajisti_klic` doplní do `.env` i `GENETICS_ENCRYPTION_KEY`
(spustit.bat ho volá při každém startu). Klíč se nesmí měnit ani ztratit –
zálohujte ho spolu s databází, stejně jako klíč jmen.

## Přenos genetiky mezi instancemi

Genetika se připravuje na jednom místě – třeba ve zkušebním provozu na
PythonAnywhere – a do ostatních instancí (laboratorní počítač, fakultní
server) se přenese balíčkem: **Nastavení → Přenos nastavení → Jen genetika
a články** (nebo celý balíček tlačítkem *Stáhnout balíček*), v cílové
instanci *Nahrát balíček* a po kontrole náhledu *Načíst do této aplikace*.
Přes git totéž s celým katalogem: `ulozit-katalog.bat` / `nacist-katalog.bat`.
Před stažením balíčku aktualizujte obě instance na stejnou verzi aplikace.

Přenese se:

- oblasti (název, popis, pořadí, vypnutí, přepínač měření ve zprávě, únava)
  i s **ukazateli** pro „Co víme“ – podle kódů; ukazatel, který v cílové
  instanci není, načtení zastaví se srozumitelnou zprávou (pak načtěte celý
  balíček s katalogem testů),
- varianty, panel a laboratoř se zápisem genotypů,
- karty všech verzí: stav, datum schválení, texty, doporučení, scénáře,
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
(Genetika → Oblasti a garanti) –, PDF článků, nepotvrzené návrhy AI (k článkům
i k revizi karet; v cílové instanci se dají vytvořit znovu) a historie změn.
Vzorky, genotypy, souhlasy a zprávy sportovců do balíčku nepatří nikdy.

Genetika se **zrcadlí**: načtení ji srovná podle balíčku. Interakce, obecné
nepřípustné výroky a vlastní oblasti bez karet, které v balíčku nejsou (ve
zdrojové instanci smazané nebo přejmenované), se smažou – náhled je ukáže ve
sloupci *Smazané*. Interakce varianty, o které balíček nic neví, výchozí
oblasti a oblasti s kartami zůstanou; karty, varianty ani články se nemažou
nikdy. Proto genetiku upravujte jen na jednom místě a přenášejte jedním
směrem. Opakované načtení stejného balíčku nic nemění; části karty se
nahradí, jen když se liší (náhled pak kartu ukáže jako změněnou). Článek bez
DOI a PMID se páruje podle názvu a roku – po přejmenování přijde jako nový.

## Revize a schválení krok za krokem

Stránka **Genetika → Revize a schválení** (`/genetika/revize/`, krok 4 nastavení)
vede revizi karet jednoduše a postupně:

1. **Přehled karet** – u každé rozpracované karty počet blokujících úkolů,
   úkolů k doplnění a postup (hotovo X z Y); tlačítko *Pokračovat, kde jsem
   skončil*. Garantovi se nahoře ukážou karty, které *čekají na jeho
   schválení*.
2. **Jeden úkol na obrazovce** (`/genetika/revize/karta/<id>/`). Fronta karty
   se skládá z dat: texty se značkou [OVĚŘIT …] / [DOPLNIT …] nebo
   s nepřípustným výrokem, nerozhodnuté revizní záznamy (a rozhodnuté bez
   odůvodnění), chybějící texty pro klienta. Blokující úkoly jdou první, pak
   podle kroků průvodce; řádky důkazů a odborné texty jsou *k doplnění*
   a schválení neblokují. U úkolu je vidět, kde se text ve zprávě objeví,
   značky zvýrazněné, původní znění z podkladů a zdroje karty, na které text
   odkazuje (s hlavním zjištěním a omezením z knihovny článků). Akce:
   *Ověřeno ve zdroji – ponechat text* (jen u [OVĚŘIT]: značka zmizí, štítky
   [S1] zůstanou), *Vyřadit věty se značkou* (s náhledem výsledku), *Upravit
   text*; u revizního záznamu *Upravit podle návrhu / Ponechat původní znění
   / Vyřadit z karty* (u úkolu *Hotovo – karta upravena / Ponechat beze
   změny / Vyřadit*). Každé rozhodnutí má odůvodnění (rychlé volby jedním
   klikem) a každé vyřešení textu se zapíše jako revizní záznam (původní
   znění, nové znění, důvod, kdo a kdy). Po akci se otevře další úkol.
3. **Souhrn karty** (`…/souhrn/`): zbývající úkoly, *Jak to uvidí sportovec*
   (texty pro genotypy, omezení, doporučení), *Co se změnilo* proti
   původnímu znění, *Rozhodnutí v revizi* (kdo, kdy, odůvodnění; štítek
   *návrh AI*; tlačítko *Vrátit* – viz níže). Připravující (metodik určený pro oblast, garant nebo správce) kartu bez blokujících úkolů
   *Pošle garantovi*; garant oblasti ji ze souhrnu *Schválí*, nebo *Vrátí
   k úpravě s připomínkou* – připomínka se připravujícímu objeví jako úkol
   karty. Když úkoly rozhodoval i sám garant, souhrn na chybějící druhý
   pohled upozorní.

Průvodce kartou v osmi krocích zůstává pro podrobnou úpravu; úkol na něj
odkáže, když je potřeba změnit víc než jeden text.

### Vrátit rozhodnutí

Rozhodnutí v revizi jde vrátit jedním klikem (přijatý návrh AI i ruční
řešení – *Upravit návrh*, *Ponechat původní text*, vyřazené věty, rozhodnutí
revizního záznamu):

- **Hned po akci** – na další stránce je pruh se zprávou („Návrh AI přijat –
  …“) a tlačítkem *Vrátit*. Pruh je jen jednou, hned po akci.
- **Později v souhrnu karty** – v části *Rozhodnutí v revizi* má každé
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
  trénink; jen ty, které karta ještě nemá). Nic o sportovcích.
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
panelu laboratoře a dál ji vede průvodce kartou; schválení je na garantovi.

Značky **[OVĚŘIT …]** a **[DOPLNIT …]** (i ve tvaru `[S3, OVĚŘIT]`) v textech
pro klienta, v omezení interpretace, v doporučeních a v zapnutých scénářích
schválení zastaví – kontrola je hlásí jako blokující; v řádcích důkazů jen
upozorní. Garant je nahradí ověřeným údajem, nebo větu smaže.

V repozitáři je deset souborů, jeden pro každou variantu panelu:

| Soubor | Karta | Co nese |
|---|---|---|
| `ace.json`, `col5a1.json`, `il6.json`, `ppargc1a.json`, `cyp1a2.json` | ACE, COL5A1, IL6, PPARGC1A, CYP1A2 | v1 původní karta z podkladů v02 převedená aplikací; v2 návrh podle revizní priority karty: nové texty pro genotypy (co studie uvádějí, co z výsledku určit nejde), obecná doporučení místo doporučení podle genotypu (včetně budoucího měření testem z katalogu), neutrální texty scénářů z dotazníku (vypnuté), nepřípustné výroky, zdroje s názvy, řádky důkazů a úkoly k ověření |
| `actn3.json` | ACTN3 | v1 původní karta; v2 navazuje na revizi v0.2 z podkladů – revidované texty, důkazy E01–E05, výroky a zdroje S1–S6 zůstávají, doplněno omezení, obecná doporučení a texty scénářů |
| `mcm6-lct.json` | MCM6/LCT | v1 původní karta; v2 s pozdějšími návrhy klientských formulací z podkladů, scénáře k whey napojené na otázku dotazníku |
| `slc16a1.json`, `fto.json`, `tcf7l2.json` | SLC16A1, FTO, TCF7L2 | karty bez původního obsahu (v podkladech jen osnova): v1 návrh od začátku – biologie, omezení, opatrné texty pro genotypy, obecná doporučení, výroky, zdroje bez DOI a důkazy; osnovové úkoly zůstávají v revizních záznamech spolu s úkolem rozhodnout o zařazení do V1 |

Všechny návrhy mají kroky 1–7 průvodce hotové; schválení blokují jen značky
k ověření a nerozhodnuté revizní záznamy (krok 8). U ACTN3 blokují jen
revizní záznamy – texty jsou z revize v0.2; v přehledu změn návrhu je
doslovné znění „Zdroje a změny proti původní kartě“ z podkladů.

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
sportovcům podle kódu souhlas s genetickými daty a jeden vzorek
s fiktivními genotypy pro aktivní panel (`ukazkova_genetika`). Vzorek je
označený jako fiktivní a zůstává **neověřený**: ověření příslušnosti je na
diagnostikovi, stejně jako u skutečného výsledku. Nezletilé sportovce
příkaz přeskočí a napíše proč. Mimo zkušební provoz se nic neděje, vzorky
jde založit jen vyjmenovaným sportovcům:

    python manage.py ukazkova_genetika --kody FTVS-0001 FTVS-0003

## Dotazník ke genetickému vyšetření

Sdílený dotazník `genetika` (Katalog → Dotazníky) vzniká ze seedu podle osnovy
podkladů: osm oddílů (profil a cíle, trénink a výkon, pohybový aparát,
regenerace, kofein, laktóza a výživa, hmotnost a metabolický kontext,
dostupnost dalších informací). Není to validovaný formulář – laboratoř ho
dokončí v administraci; seed existující otázky nepřepisuje.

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
- Vyplňuje ho sportovec v portálu (Souhlasy a sdílení → Genetika, až po
  udělení souhlasu), nebo laboratoř na kartě sportovce → Genetika →
  Dotazník (s volbou, zda odpovědi dával sportovec sám). Každé vyplnění je
  nový záznam; zpráva bere nejnovější.
- **Scénáře karet** („Výstup odpovědi: …“) se napojují na otázku a odpověď
  (v průvodci kartou volba *spouští odpověď…*; uloženo jako *otázka* a *shoda odpovědi*, např.
  `{"choices": ["vytrvalost"]}`). Převod z Wordu napojí ty, jejichž znění
  je známé; zapnout je (*aktivní*) může až garant po revizi. Scénář
  s měřením se zapíná až s podmínkou ze stavitele – a i pak text mluví
  o výsledku vedle genotypu, měření genotyp nepotvrzuje.

## Genetická zpráva

Sestavuje se na kartě sportovce → Genetika → *Sestavit koncept*, jen
z **ověřeného vzorku** a jen **pro sportovce nebo pro lékaře** (trenér
genetickou zprávu nedostává nikdy). Číslo zprávy má řadu `FTG-rok-číslo`.
Dál se chová jako ostatní zprávy: koncept → vydání (nevratné, PDF a strojová
příloha) → nová verze.

Obsah je deterministický a v pořadí podle podkladů:

1. **Cíl klienta a dostupné podklady** – z dotazníku (sport, zaměření, cíl),
   panel, vzorek, zda je dotazník vyplněn.
2. **Přehled zjištěných genotypů** – gen, oblast, genotyp, kvalita zápisu,
   verze karty. Vypnuté varianty se neuvádějí.
3. **Výsledky podle oblastí** – u každé oblasti tři kroky:
   **Co víme** (laboratorní nález, odpovědi z dotazníku, které zpráva
   použila, měření – hodnoty, nebo jen co je k dispozici, viz přepínač) →
   **Co z toho lze vyvodit** (text pro zjištěný genotyp **doslova ze
   schválené verze karty**, pro lékaře odborné znění, účinek, důkazy
   a populační frekvence se zdrojem; kontext z dotazníku jen z aktivních
   scénářů, které odpověď skutečně spouští) → **Další krok** (čísla
   doporučení v části 4, co je k odbornému posouzení, měření z části 5).
   Frekvence genotypů sportovec ve zprávě nedostává – bez populace a zdroje
   mu nic neříká.
4. **Praktická doporučení a jejich důvody** – sloučená napříč kartami podle
   *klíče pro slučování*: stejný text = jedno doporučení s více důvody;
   různé texty pod jedním klíčem = **k odbornému posouzení** (zpráva nic
   nevybírá). Komentář diagnostika patří sem.
5. **Co by bylo vhodné doplnit nebo změřit** – doporučení s důvodem
   „budoucí měření“ **podle cíle klienta**: měření s vybranými cíli se
   nabídne jen klientovi s takovým cílem (samotná přítomnost varianty
   povinnost testu nezakládá); bez vyplněného cíle se nabídne s poznámkou,
   že vhodnost posoudí diagnostik. Lékař vidí i návrhy mimo cíl klienta.
   Když má doporučení přiřazený test, zpráva řekne, zda je výsledek
   z posledního roku k dispozici (s hodnotami jen v režimu *Hodnoty
   měření*), nebo „Jeho výsledek v této zprávě není k dispozici.“
6. **Omezení interpretace a zdroje** – varianty bez interpretace s důvodem
   (chybějící nebo nejasný výsledek, neschválená karta, karta bez textu pro
   genotyp), pevná omezení, omezení karet, zdroje karet číslované [n], verze
   karet a dotazníku (otisk otázek – změní se s každou úpravou dotazníku,
   datum vyplnění a číslo záznamu).

Souhrn na začátku je **spojovací**: bez modelu ho složí šablona; se
zapnutým modelem ho napíše model z faktů, které obsahují jen schválené
texty, sloučená doporučení a cíl klienta. Text se kontroluje proti
nepřípustným výrokům (globálním i z karet) a proti číslům – co neprojde,
se nahradí šablonou a důvod je v Doložitelnosti. Totéž hlídá text
diagnostika: souhrn ani komentář s nepřípustným výrokem zprávu nepustí
k vydání. Návrh doporučení modelem genetická zpráva nenabízí.

Při vydání se obsah zmrazí do snímku (verze karet jsou v Doložitelnosti);
pozdější změna karty vydanou zprávu nemění, nová verze zprávy bere nové
znění. Vydaná zpráva zůstává i po odvolání souhlasu; nový koncept bez
souhlasu nejde.

## Propojení s měřením

Zásada: **měření mluví první, genotyp je kontext.** Zpráva měření nikdy
nepopisuje jako potvrzení nebo vysvětlení genotypu.

- **Přepínač Měření v genetické zprávě** (stránka Genetika, správce). Podle
  podkladů nejsou fenotypové výsledky v první verzi vstupem zprávy:
  *Jen dostupnost (V1)* znamená, že zpráva u oblasti uvede jen, které
  výsledky z testování jsou k dispozici (test a datum), bez hodnot, bez
  norem a bez únavy, scénáře s měřením a pokus s kofeinem se nevyhodnocují.
  *Hodnoty měření* je rozšíření nad V1 (viz další body). Přepínač nastaví
  všechny oblasti najednou (po oblastech jde v administraci: *hodnoty
  měření ve zprávě*); vydané zprávy nemění.
- **Ukazatele oblasti.** Každá oblast má seznam ukazatelů z katalogu
  (*ukazatele oblasti*, Genetika → Oblasti a garanti → Upravit oblast); seed
  doplní výchozí výběr jen jednou, pak ho volí správce. V režimu hodnot je
  v části 3 u každé oblasti v kroku *Co víme* tabulka měření: poslední
  hodnota z posledního
  roku s **testem (protokol a verze) a kvalitou** (počet platných pokusů,
  ručně upravená nebo podezřelá hodnota), norma slovy **jen s referenčním
  souborem** (citace normy, n) a změna proti minulému měření posouzená
  podle MDC.
- **Únava a RPE.** Oblast se zapnutým *sledovat únavu a RPE* (výchozí
  Regenerace) ukáže subjektivní únavu z testovacích dnů a RPE po testech –
  jak je sportovec uvedl, bez výkladu.
- **Scénáře s měřením.** Scénář karty druhu *měření* má podmínku ve stejném
  zápisu jako pravidla (např. `{"z": "vo2max", "op": ">", "value": 1}`);
  vyhodnocuje se nad posledním testovacím dnem sportovce. Zapíná ho garant;
  ve zprávě je označený „z měření <datum>“. Špatně zapsaná podmínka se
  neuloží.
- **Pokus s kofeinem.** U provedení testu (stránka zadávání → *Podmínky
  provedení*) se zapíše dávka kofeinu v mg/kg (podmínka `kofein_mg_kg`).
  Zpráva takové provedení porovná s nejbližším provedením téhož testu bez
  kofeinu (klíčové ukazatele testu, rozdíl posouzený podle MDC) v části 3
  jako „Pokus s kofeinem“ – s poznámkou, že rozdíl mezi dvěma dny má i jiné
  příčiny a genotyp CYP1A2 ho nevysvětluje.
- **Souvislost ve zprávě z měření.** Zpráva z funkčního testování pro
  sportovce nebo pro lékaře dostane část *7. Souvislost s genetickým
  vyšetřením* – číslo a datum vydané genetické zprávy pro téhož čtenáře
  a zjištěné genotypy interpretovaných variant, s větou, že měření má
  přednost. Bez vydané genetické zprávy, bez platného souhlasu nebo pro
  trenéra se část neobjeví. Při vydání se zmrazí do snímku.
- Jazykový model dostane měření, únavu i pokus s kofeinem ve faktech
  (čísla z nich smí použít), s pravidlem uvádět je jen jako aktuální stav.

### Pravidla s genotypem (souvislosti mezi metodikami)

Pravidlo laboratoře (Metodika testování → Další nastavení → Pravidla) může spojit **genotyp
z vydané genetické zprávy** s výsledky testování – třeba „ACTN3 CT a zároveň
VO2max nad 50 ml/kg/min“. Ve zprávě z testování je pak v kapitole *Souvislosti
mezi metodikami*: co se sešlo (měření s datem, genotyp s genetickou zprávou
a verzí karty), co z toho plyne, další krok, zdroje a věta, že měření má
přednost před genotypem. Podrobně v [pravidlech](pravidla.md#souvislosti-mezi-metodikami).

- **Garant schvaluje.** Pravidlo s genotypem dává nálezy, až je platné
  (zapne metodik pravidel) **a** jeho verzi schválí **garant každé dotčené
  oblasti**. Na úvodní stránce Genetiky je přehled *Pravidla s genotypem*
  („schvalujete vy“ u pravidel, která čekají na vás); stránka pravidla pro
  garanta ukáže podmínku, okno, texty, zdroje a kontrolu nepřípustných výroků.
  Schválení jde vzít zpět; nová verze pravidla ho nemá.
- **Genotyp jen jako kontext k měření.** Podmínka s genotypem musí být ve
  „všechny zároveň“ vedle podmínky z měření nebo dotazníku – nikdy sama ani
  ve „aspoň jedna“ (výklad genotypu patří do karty). Scénář karty genotyp
  nečte.
- **Kdo ji uvidí.** Jen sportovec a lékař s platným souhlasem a s vydanou
  genetickou zprávou pro téhož čtenáře; trenér nikdy. Bez souhlasu (nebo po
  jeho odvolání) se genotyp nečte a souvislost nevznikne.
- **Nepřípustné výroky** (globální i ze schválených karet) se kontrolují při
  schválení garantem, při přeformulování souvislosti ve zprávě, u textu od
  jazykového modelu a při vydání zprávy z testování.
- **Model** dostane schválený text souvislosti a co se sešlo bez genotypu –
  genotypy ne.

## Výzkum: anonymizovaný export a vlastní frekvence

Stránka Genetika (správce, nebo účet s přístupem ke genetice i k exportům) nabízí **anonymizovaný
export** (ZIP) a **frekvence genotypů v populaci laboratoře**. Do obojího
vstupují jen sportovci s platným souhlasem **se sekundárním použitím pro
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
