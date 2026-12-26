# Přístupy: kdo na co vidí a co smí

Role je jen **šablona výchozích hodnot**. Skutečný přístup určí správce
u každého kolegy v **Nastavení → Kolegové** ([nastaveni.md](nastaveni.md)).
Dvě nezávislé věci:

- **Koho a co vidí:** všechny klienty, nebo klienty vybraných sportů, produktů
  a týmů, nebo žádné; jejich jména, genetické výsledky, lékařská
  vyšetření, objednávky.
- **Co smí (oprávnění):** zadávat měření a nahrávat soubory; zakládat
  a upravovat klienty (i souhlasy, pozvánky, sdílení, plán, cíle); připravovat
  zprávy; vydávat zprávy; nastavovat sporty (balíčky, normy, pravidla,
  dotazníky, pravidla interních referencí sportu, jak zpráva vypadá, popisy pro
  klienta u testů v balíčcích pro sport, nároky sportu a poznatky z článků
  pro sport); nastavovat produkty a testy (testy, ukazatele, MDC,
  popisy, přístroje – jen pro produkty, za které odpovídá);
  stahovat data do tabulek; upravovat knihovnu článků.

**Vybrané sporty, produkty a týmy se sčítají.** *Tenis* a k němu *hokej U16*
znamená všechny klienty tenisu a z hokeje jen U16. Tým vybraného sportu je v něm
celý, proto se u něj zvlášť nenabízí. Smazaný tým, sport nebo produkt výběr jen
zmenší – nikdy nikomu neotevře ostatní klienty; komu z výběru nikdo nezbyl, nevidí
nikoho, dokud správce nerozhodne znovu. (Do 12/2026 tým sporty zužoval; migrace
`core/0017` převedla výběry tak, že každý vidí dál tytéž klienty.)

**Klienti podle produktu.** Klient nemusí mít sport, může přijít jen na produkt
([produkty.md](produkty.md)). *Spiroergometrie* proto znamená všechny klienty,
kteří ji mají na kartě, ať sport mají jakýkoli, nebo žádný. Kolega pak vidí klienta
celého, i s ostatními měřeními. Je to něco jiného než otázka **Za které produkty
odpovídá?** – ta říká, co metodik nastavuje, ne koho vidí.

Kdo vidí jen vybrané klienty, nemůže založit ani uložit klienta, kterého by pak
sám neviděl: formulář si řekne o sport, tým nebo produkt z jeho výběru.

Správce má vždy vše a jako jediný spravuje pracoviště: kolegy a jejich
přístupy, pracoviště a týmy, **zálohy a provoz** (ostatní stránku ani
neotevřou), přenos nastavení a kopii aplikace, klíče a pokyny pro model,
**interní reference** (zapnutí, z koho se počítají – souhlasy, minimum pracoviště,
obecná pravidla skupin),
v genetice **oblasti a garanty, panel laboratoře, karty z Wordu a měření
ve zprávě**, vyřazení genové karty a připomínky kolegů; jen on se dostane
do administrace Djanga. Tohle se jinému účtu nezapíná – kdo to má dělat,
tomu správce změní roli. Klient a trenér mají vlastní portál; na koho
vidí, určuje účet a sdílení potvrzené klientem (ne tato nastavení).

## Kolegové: seznam a stránka kolegy

V seznamu je u každého jedna řádka: kdo to je, co dělá, které klienty vidí a jestli
i jména, u metodika za které produkty odpovídá. Tlačítko *Upravit* otevře tři otázky
(kdo to je, co bude dělat, které klienty uvidí); podrobná oprávnění jsou pod *Upřesnit,
co smí*. Tam jsou i **texty genů**: za které oblasti účet odpovídá (garant; kdokoli kromě
výzkumníka, totéž jako v Genetika → Další nastavení → Kdo za co odpovídá) a kde je smí
metodik navrhovat. Vedle otázek se hned ukazuje, co účet uvidí a smí. Dole je historie
změn (kdy, kdo, co) z auditu.

Změna role předvyplní oprávnění nové role. Bez JavaScriptu platí totéž: když přijde
formulář s jinou rolí, než pro kterou byla oprávnění zaškrtnutá, uloží se šablona nové
role. Výzkumník nic nemění, nabízí se mu proto jen to, co může číst navíc.

## Heslo, vypnutí a smazání účtu

- **Heslo** si kolega poprvé nastaví z jednorázového odkazu od správce
  (*Nastavení → Kolegové → Odkaz na heslo*; tentýž odkaz slouží jako zapomenuté heslo). Později
  ho změní sám v **Můj účet** (ikona klíče vlevo dole u jména): staré heslo
  a nové dvakrát, stejná pravidla délky a síly jako u odkazu. Tohle
  přihlášení zůstane, ostatní přihlášení účtu (jiný počítač, telefon) se
  odhlásí. Klient a trenér mají totéž v portálu (*Účet*). Změna jde do
  auditu (bez hesla).
- **Vypnout** – účet se nepřihlásí, v Kolegové zůstane a jde zase zapnout.
- **Smazat** (jen správce; ne vlastní účet a ne superuživatele) – účet se
  nepřihlásí a zmizí z Kolegů i ze všech výběrů (garanti, metodici, trenéři
  pro sdílení…). Co se stane s ním samotným, záleží na historii:
  - účet, který v aplikaci **nic neudělal** (třeba založený omylem), zmizí
    z databáze **celý**;
  - účet **s historií** (záznamy auditu, měření, zprávy, rozhodnutí,
    sdílení) přijde o přihlašovací jméno (uvolní se pro nový účet), e-mail,
    heslo, oprávnění i členství; trenérovi se odvolají sdílení. Zůstane jen
    **jméno**, aby historie dál řekla, kdo co udělal – v auditu a u zpráv
    jako „Jan Novák (smazaný účet)“. Vydané zprávy se nemění.

  Smazání je nevratné a zapíše se do auditu (kdo, koho, co v historii zůstalo).

## Výchozí šablony

| | Správce | Laborant | Metodik | Výzkumník |
|---|---|---|---|---|
| klienti | všichni | přidělení | přidělení | přidělení |
| jména | ano | ano | ne | ne |
| genetika klientů | ano | ne | ne | ne |
| vyšetření, objednávky | ano | ano | ne | ne |
| měření zadávat a importovat | ano | ano | ne | ne |
| klienty zakládat a upravovat | ano | ano | ne | ne |
| připravovat zprávy | ano | ano | ano | ne |
| vydávat a předávat zprávy | ano | ne | ano | ne |
| sporty, balíčky, normy, pravidla, dotazníky | ano | ne | ano | ne |
| testy, ukazatele, MDC, přístroje | ano | ne | ano (své metodiky) | ne |
| exporty | ano | ne | ano | ne |
| knihovna článků (úpravy) | ano | ne | ano | ne |

**Nároky sportu a poznatky z článků:** nároky sportu (Metodika testování →
Další nastavení → Nároky sportu) mění a schvaluje metodik toho sportu (sport v rozsahu účtu
a nastavení sportů) nebo správce. Poznatek z článku pro sport schvaluje
stejný metodik – i bez oprávnění k úpravám knihovny článků; obecný poznatek
(pro všechny sporty) metodik produktu nebo správce. Zařadit navržený
článek při schválení poznatku smí jen účet s úpravami knihovny. Číst smí
každý z laboratoře. Viz *docs/naroky-sportu.md*.

**Zdůvodnění metodiky z článků:** zapisuje, kdo upravuje knihovnu článků
(Články → článek → Zdůvodnění metodiky). Platné je hned, když ho zapíše
správce nebo metodik produktu, ve kterém test je; od ostatních je to návrh,
který tento metodik schválí – i bez oprávnění k úpravám knihovny (na stránce testu).
Viz *docs/clanky.md*.

**Čtyři otázky u výsledku** (Metodika testování → Produkty, *docs/metodika.md*) – popis pro
klienta, normy, MDC a upozornění – nastavuje **metodik odpovědný za produkt sám, bez dalšího
schválení**: obecné hodnoty i hodnoty pro sport, který má v rozsahu účtu. Hodnotu, normu a pravidlo
jen pro svůj sport smí zapsat i metodik toho sportu (nastavení sportů). Ostatní s nastavením testů,
sportů nebo s úpravami knihovny hodnotu navrhnou a odpovědný metodik ji použije.

Přístroje (*Metodika testování → Další nastavení → Přístroje*, adresy
`/import/pristroje/`) patří k nastavení testů, ne k importu: metodik do nich smí
i bez oprávnění k měření, ale jen u testů v produktech, za které odpovídá. Soubor
z neznámého přístroje, který mu laborant předal, tam vysvětlí; jména klientů v ukázce
nevidí, pokud na ně nemá oprávnění. Laborant bez nastavení testů přístroje nemění.
Nahrávat soubory v Importu smí jen účet s oprávněním k měření.

**Nový účet se nezaloží bez odpovědi, které klienty uvidí.** Účet založený
jinak (příkazem, v administraci) nesmí nic, dokud správce neodpoví: nevidí
klienty, objednávky (s kontakty a zdravotními údaji klientů), vyšetření ani
genetiku a nic neupraví. Na Přehledu mu to aplikace vysvětlí a správci tentýž
účet ukáže v *Čeká na správce*.

**Stávající účty** dostaly při aktualizaci přístup odpovídající dnešnímu
chování (všechny sporty, laborant i s genetikou a vydáváním), ale jako
nepotvrzený – správce ho projde a zúží. Do administrace Djanga se od této
verze dostane jen správce.

## Co výběr klientů ovlivní

Seznam a hledání klientů, karta klienta (mimo rozsah neexistuje),
měření, zprávy, Týmové testování, týmový přehled, Kdo je na řadě, exporty
a interní reference na kartě. Nastavení sportů ukazuje jen vybrané
sporty a sporty vybraných týmů; výběr podle produktu sporty nepřidává.
**Import**: kdo vidí jen vybrané klienty, uloží jen soubor s nimi (ostatní jdou
vynechat); nové klienty z importu nezakládá (neměli by sport ani produkt a neviděl
by je) a vidí jen soubory, které nahrál sám (nesou jména).
Hlídač sledované složky běží pod systémovým účtem bez omezení.

Bez oprávnění *Jména* se jména nedešifrují nikde: v seznamech, ve zprávách
(zpráva pod kódem), v e‑mailech ani v exportech. Ani ve formuláři *Upravit
klienta*: jméno, datum narození a kontakty se tam neukážou a uložení je
nezmění (upraví se jen produkty, sport, tým, kategorie, úroveň, poznámka a souhlasy).
Nového klienta takový účet nezakládá – zadává se jméno a kontrola duplicit
podle jména by prozradila, kdo už v databázi je.

**Zadávání měření** (*provedení testu*, režim u přístroje, podmínky
provedení) jde jen u klientů v rozsahu účtu – mimo rozsah stránka
„neexistuje“ a nic se nezapíše ani nesmaže.

**Genetika:** klienty, souhlas s genetikou a výsledky vidí jen účet
s přístupem ke genetice (ostatní ani nepoznají, jestli klient genetické
vyšetření má). **Výzkumný export genetiky** a vlastní frekvence genotypů:
správce, nebo účet s přístupem ke genetice **i** k exportům dat – a jen z
klientů v rozsahu účtu (README exportu rozsah uvede).

## Genové karty: kdo je upravuje

Texty genů (čtyři otázky i odbornou kartu) **čte každý v laboratoři**. Upravuje
je jen:

- **garant oblasti** – svoje geny; jeho odpověď platí hned a jako jediný
  potvrzuje i celou odbornou kartu (garantem může být kdokoli kromě výzkumníka,
  i laborant),
- **správce** (všechny geny) a **metodik, kterého správce pro oblast určil**
  v *Nastavení → Kolegové → Genetika* – jejich odpověď je návrh, který garant
  potvrdí, upraví, nebo nechá původní.

Laborant a výzkumník texty jen čtou (na genu i na kartě stojí, kdo je
upravuje). Zápis laboratoře (*Geny → Jak laboratoř píše výsledky*) potvrzuje
správce nebo garant. Metodik, kterému správce ještě nepotvrdil přístup, karty
neupravuje, ani když je pro oblast určený. Kombinaci variant zapíše jen
ten, kdo upravuje karty aspoň jedné z jejích variant; posuzuje ji správce.
Přehled *Odborné poznámky* ukazuje jen karty oblastí, které účet upravuje.

**Při aktualizaci** dostali stávající metodici všechny oblasti, aby
rozdělaná práce běžela dál – správce je v Přístupu zúží. Laboranti úpravy
karet ztratili (dál je čtou); kdo je má upravovat, tomu správce změní roli
na metodika, nebo ho udělá garantem oblasti.

## Mazání a stahování zpráv

- **Připravit, upravit a odložit zprávu** (ještě nevydanou) smí účet s oprávněním
  *Připravovat zprávy*, a jen u klientů ve svém rozsahu. Odložení den vyřadí
  ze seznamu *K vydání* a rozepsaný text smaže (v auditu je s číslem zprávy; číslo se
  už nepřidělí); vrátit ho jde tamtéž.
- **Vydat** smí účet s oprávněním *Vydávat a předávat zprávy*; tím smí zprávy
  i připravovat, protože vydání ukládá, co je na stránce napsané. Kdo ho nemá, zprávu
  připraví tlačítkem *Uložit a další* a stránka mu řekne, kdo ji vydá.
- **Stáhnout vydanou zprávu z oběhu** smí účet s oprávněním *Vydávat
  a předávat zprávy*; musí uvést důvod. Zpráva zmizí klientovi i trenérovi
  z portálu a v laboratoři zůstane v archivu se stavem *Stažena z oběhu*.
  Z dokumentace příjemce, kterému už byla předána, ji stažení neodstraní.
- **Vydanou zprávu nesmaže nikdo**, ani správce v administraci Djanga – ta
  dovolí smazat jen rozepsanou. Výmaz osobních údajů řeší anonymizace
  klienta; zprávy po ní zůstávají jen pod kódem – jméno zmizí i z vydaných
  a z jejich PDF, nic jiného se v nich nezmění.

## Metodik

Odpovídá za **produkty** (force plate, dynamometrie, spiroergometrie, složení
těla, terénní testy, jiné a další, které metodici založí): co klient dostane, testy, ukazatele
a všechno, co o výsledcích řekne zpráva – popisy pro klienta, normy, MDC a SWC, upozornění –,
sloupce exportů a přístroje;
a za **sporty**, kde upřesní, co se liší (balíček, nároky, normy, MDC a pravidla jen pro svůj sport,
dotazníky, pravidla interních referencí svého sportu, popisy pro klienta
u testů v balíčcích svých sportů, vydávání zpráv pro klienty svých sportů). Nový produkt založí kterýkoli
metodik s nastavením testů a rovnou za něj odpovídá; další odpovědné
metodiky přidá on nebo správce (*Metodika testování → Produkty*, nebo
u kolegy v *Nastavení → Kolegové*). Jména klientů nevidí, dokud mu je
správce nezapne; měření nezadává.

Odpovídá jen s oprávněním: za produkt metodik s produktem v rozsahu
a zapnutým *nastavením testů*, za sport metodik se sportem v rozsahu
a zapnutým *nastavením sportů* – bez nastavení jen čte. Za co nikdo
neodpovídá, nastavuje jen správce. Souhrnný seznam s tím, co u kterého
produktu a sportu chybí, je v *Metodika testování → Další nastavení → Kdo za co odpovídá*
(`docs/odpovednosti.md`).

Co to znamená uvnitř stránek nastavení:

- **Sporty a balíčky**: vidí a upravuje jen přidělené sporty a zaměření; u sportu
  je napsáno, který metodik za něj odpovídá (správce tak vidí sporty bez
  metodika). Nový sport zakládá jen účet se všemi sporty (jinak by ho
  sám neviděl) – totéž u „nový sport“ při zakládání klienta.
- **Testy, ukazatele a přístroje**: testy jsou
  samostatné a produkt je jejich výběr. Upravit jde test, který je
  v některém produktu, za který účet odpovídá (a jeho ukazatele, přístroj
  a co se z něj načítá); ostatní jsou ke čtení („jen čtení“). U testu je
  napsáno, ve kterých produktech je a který metodik za ně odpovídá.
- **Popisy pro klienta**: popis doplní každý metodik, kterého se týká –
  s nastavením testů u ukazatelů a testů svých produktů, s nastavením
  sportů u testů v balíčcích svých sportů (popis čtou jeho klienti
  a trenéři); ostatní řádky jsou „jen čtení“, laborant a výzkumník jen čtou.
  Popis je jeden pro všechny sporty. Uloží se jen to, co uživatel na stránce
  změnil: stránka otevřená déle nepřepíše popis, který mezitím uložil
  kolega (když změnili totéž pole oba, uživatel dostane svou verzi zpátky ve
  zprávě). Návrh modelem doplní jen řádky, které účet smí upravit.
- **MDC, SWC a normy**: mění je metodik odpovědný za produkt, ve kterém se ukazatel měří (obecné
  i pro sport v rozsahu účtu), hodnotu pro sport i metodik toho sportu;
  ostatní s nastavením testů nebo sportů přidají návrh. Metodik sportu bez nastavení testů pracuje
  pro svůj sport a obecnou hodnotu jen navrhne (viz *docs/mdc-a-swc.md*, *docs/normy.md*).
- **Pravidla**: metodik produktu píše a mění pravidla na ukazatelích svých produktů (obecná i pro
  sport v rozsahu účtu), metodik sportu jakákoli pravidla svých sportů; pravidlo s dotazníkem nebo
  genotypem pro všechny sporty jen účet se všemi sporty nebo správce.
  Cizí jsou v přehledu „jen čtení“ (viz *docs/pravidla.md*).
- **Jak zpráva vypadá**: podobu pro sport upravuje metodik toho sportu, pro produkt
  jeho metodik, společnou (pro všechny) správce nebo účet se všemi sporty; ostatní
  čtou. Části jedné zprávy upraví, kdo smí zprávy připravovat (viz *docs/zpravy.md*).
- **Přehled** ukazuje rozsah účtu („Váš rozsah: Florbal, tým Ženy A“)
  a u účtu bez jmen připomene, že vidí kódy.

Ve zkušebním provozu je ukázkový účet `metodik` (sporty ukázkových
klientů, metodika silová plošina, bez jmen) se stejným heslem jako
ostatní ukázkové účty.

## Jak se to vymáhá

- `apps/core/access.py`: `can(user, klíč)`, `manage(user)`, `scope(user)`,
  `scope_queryset(model, qs, user)`, `families(user)`, `line(user)`
  (řádek v seznamu kolegů), `unconfigured(org)`, `left_without_clients(...)`
  po smazání týmu, `require(klíč)` pro pohledy, `grant()` pro skripty
  a testy. Záznam `core.Access` (1:1 k účtu), šablony `PRESETS`.
- `OrgScopedQuerySet.for_user` filtruje každý dotaz podle rozsahu
  (klient, tabulky s klientem, sport, tým, balíček; soubor z přístroje
  podle nahrávajícího).
- `RoleAccessMiddleware` hlídá celé sekce a zapisující akce podle adresy
  (`SECTION_RULES`), pohledy klíčové akce (`access.can`, `require`).
- Menu a tlačítka berou `pristup` z context processoru.
- Genové karty: `apps/genetics/services.py` – `card_domains(user)`
  (oblasti, jejichž karty účet upravuje), `may_edit_card`, `may_approve`,
  `may_manage_cards`; určení metodici jsou `Domain.card_editors`, garanti
  `Domain.guarantors`. Hlídají to otázky u genu, průvodce kartou, poznámky, akce
  na kartě a interakce. Stránky `/genetika/nastaveni/` a `/nastaveni/provoz/` hlídá
  middleware (jen správce).
- Stránka kolegy: `apps/core/colleague_form.py` (`Answers`), oprávnění
  a jejich popisky `access.DETAILS`, historie z auditu `access.history(user)`.
- Každá změna přístupu je v auditu (`nastaveni=pristup`, i garance
  a oblasti karet). Testy: `tests/test_pristupy.py`,
  `tests/test_pristupy_rozsah.py` – ten projde všechny adresy s klientem,
  jeho testovacím dnem, provedením testu a zprávou a hlídá, že klient
  jiného sportu není k vidění na žádné z nich – a
  `tests/test_genetika_kdo_upravuje.py` (genové karty, jen správce, panel).
- Účty kolegů `apps/core/colleagues.py`: `create_colleague`, odkaz na heslo
  (`password_link_token`), smazání `delete_colleague` – `history_of(user)`
  (počty přímých odkazů na účet ze všech tabulek, i vazeb bez zpětného názvu;
  vlastní přístup, skupiny a členství se nepočítají) rozhodne mezi smazáním
  řádku a vyprázdněním účtu
  (`User.deleted_at`, přihlašovací jméno `smazany-<id>`, `str(user)` =
  „jméno (smazaný účet)“; migrace `core/0012_smazany_ucet`). Kolegové
  a výběry smazané účty nenabízejí (`deleted_at__isnull=True`, `is_active`).
  Můj účet `core.views.my_account` (`/ucet/`, Djangův `PasswordChangeForm`,
  `update_session_auth_hash`); adresy `/ucet/` smí zapisovat každá role
  (`WRITE_ALLOWED_PREFIXES`). Testy `tests/test_kolegove_ucty.py`.
