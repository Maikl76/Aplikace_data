# Nároky sportu a poznatky z článků

Výsledky testů říkají, **co se naměřilo**. Klienta ale zajímá, **co z toho plyne
pro jeho sport**: co je jeho silná stránka, kde má rezervu, čemu se věnovat
a co příště ověřit. Na to potřebuje aplikace dvě věci, které jí dá laboratoř:

1. **Nároky sportu** – které schopnosti v daném sportu rozhodují, jak moc,
   proč a kterými ukazateli se měří.
2. **Poznatky z článků** – co literatura říká o tom, co ve sportu rozhoduje
   a jaký trénink schopnosti rozvíjí.

Z obojího zpráva sestaví část **Co to znamená pro váš sport** a jazykový
model dostane podklad, ze kterého smí vykládat.

Jak nároky souvisí s normami, MDC, pravidly a poznatky – co pro sport platí,
co chybí a co to udělá se zprávou – ukazuje *Hodnocení sportu* v Dalších možnostech sportu
(`docs/hodnoceni-sportu.md`), i se *Zkouškou na hodnotě*.

## Nároky sportu

*Metodika testování → Sporty → sport → 2. Na čem záleží.* Vpravo je ukázka: co by část *Co to
znamená pro váš sport* řekla smyšlenému klientovi. Nároky nemusí mít každý sport: u kterých se
používají, vybírá správce (`docs/moduly.md`).

Každá schopnost je jeden řádek: jak moc na ní záleží, proč a čím se měří. Kliknutím se rozbalí
k úpravě. Návrh, který čeká na schválení, je rozbalený sám; po schválení se rozbalí další.

**Schopnost** je pohybová kvalita: maximální síla, výbušná síla nohou,
odrazová pružnost, využití síly v rychlém pohybu, zrychlení a rychlost,
vytrvalost, krátkodobý maximální výkon, síla a vyváženost ramene, síla
stisku, rovnováha a stabilita, složení těla, výkon v testu blízkém sportu.
Seznam je součást katalogu (`seed_catalog`), u každé je věta pro klienta.
Asistentka v panelu *Co teď* metodikovi sportu ukáže, kolik sportů má
schválené nároky a kolik návrhů nároků a poznatků čeká.

U sportu má každá schopnost:

| Údaj | K čemu je |
|---|---|
| **Důležitost** | rozhodující / důležitá / doplňková – podle ní se řadí priority |
| **Proč na ní ve sportu záleží** | věta do zprávy (bez čísel); když chybí, použije se schválený poznatek „co ve sportu rozhoduje“ |
| **Ukazatele** | čím se schopnost měří (nejvýš 6; zpráva ukáže nejvýš 4 řádky) |
| **Cílové pásmo** | od–do v jednotkách ukazatele a odkud je (citace, dohoda pracoviště) – nepovinné |
| **Stav** | návrh → platí → vyřazeno |

**Jak začít.** *Navrhnout podle balíčku* založí návrhy schopností, jejichž
obvyklé ukazatele se v testech sportu měří. Jednotlivou schopnost přidá
*Přidat schopnost* (předvyplní ukazatele, které se ve sportu měří). Pro
**tenis** je v repozitáři připravený návrh (`katalog/naroky/tenis.json`):
tlačítko *Načíst návrhy z podkladů* načte 8 schopností s důležitostí, větou
proč a ukazateli a 12 poznatků z článků sborníku – všechno jako **návrh**.
Podklady neobsahují žádná cílová pásma (čísla si laboratoř doplní sama)
a nenačítají se samy.

**Schválení.** Do zpráv jdou jen nároky ve stavu *platí*. Schopnost bez
ukazatele schválit nejde. Platný nárok jde upravit (změna se projeví
v nevydaných zprávách) nebo vyřadit; smazat jde jen návrh a vyřazený nárok. Vydané
zprávy se nemění – profil se při vydání zmrazí.

**Kdo.** Nároky sportu mění metodik toho sportu (sport v rozsahu účtu
a oprávnění *nastavení sportů*) a správce; číst smí každý z laboratoře.

### O co se opírá postavení

U každého ukazatele stránka říká, o co se postavení klienta opře:

1. **cílové pásmo** nároku (má přednost) – pod pásmem, v pásmu, nad pásmem;
   u ukazatele, kde je nižší hodnota lepší, obráceně; u ukazatele s optimem
   nebo bez směru je hodnota mimo pásmo rezervou na obě strany;
2. jinak **norma**, která pro klienta platí (sport, pohlaví, věk, úroveň):
   pod 25. percentilem pod úrovní, nad 75. nad úrovní, mezi tím na úrovni;
3. bez pásma i normy **postavení posoudit nejde** – stránka to napíše
   a srovnání se doplní v kroku *Jiné hodnoty než ostatní* (`docs/metodika.md`).

**Pořadí rozhodování** (docs/postaveni.md): o postavení ukazatele rozhoduje
nejdřív **srovnání s klienty pracoviště** (vlastní data – interní reference),
má-li skupina klienta aspoň minimum klientů, pak **norma** a nakonec
**cílové pásmo** nároku. Žádná volba u zprávy k tomu není potřeba.

Cílové pásmo vyplňujte tam, kde platí pro všechny klienty sportu (poměry
a indexy, dohodnuté hranice). U ukazatelů závislých na věku a pohlaví je
lepší norma.

## Co to znamená pro váš sport (část zprávy)

Část **podrobné** zprávy z testovacího dne (pro lékaře, nebo pro všechny, když se
podrobná zapne). Ukáže se, jen když sport klienta má platné nároky; je povinná
(vyřadit jde jen u konkrétní zprávy) a do uložených podob a rozepsaných zpráv se zařadí sama.

V **krátké** zprávě pro klienta a trenéra ji zastupuje *To hlavní* (věta, co je silná
stránka a kde je rezerva) a *Co s tím*: priority s cílem a plánem jsou na stránce zprávy
v nabídce doporučení a ty, které říkají i co dělat, jsou předvybrané.

- **Schopnost** dostane verdikt podle většiny svých ukazatelů (poměr mimo
  cílové pásmo je rezerva vždy – silné svaly ho nevyváží): *silná
  stránka*, *na úrovni*, *rezerva*; *nelze posoudit* (chybí opora),
  *neměřeno*.
- **Silné stránky** a **Kde je rezerva** – věta s hodnotou, postavením
  a s tím, proč na schopnosti ve sportu záleží; u rezerv i stranové rozdíly
  nad tolerancí (u ukazatele ten největší). Výsledky, které o verdiktu rozhodly,
  má krátká zpráva mezi kartami, i když je test nemá jako klíčové.
- **Priority na další období** – rezervy seřazené podle důležitosti ve
  sportu a podle toho, jak daleko jsou od úrovně; nejvýš tři. U každé je **cíl
  a plán** (níže).
- **Co ověřit příště** – zopakovat ukazatele priorit; schopnosti, které
  sport vyžaduje (rozhodující a důležité) a tentokrát se neměřily (nejvýš tři).
- **Tabulka schopností** (volba části): důležitost, ukazatele, hodnota,
  postavení. V živé verzi je sbalená pod odkazem.

### Cíl a plán u priority

Ke každé prioritě složí aplikace z výsledků klienta nejvýš čtyři řádky (`apps/reports/goal_plan.py`):

| Řádek | Odkud je |
|---|---|
| **Cíl** | kam výsledek dostat, aby přestal být rezervou: kraj běžného rozmezí (vlastní data, norma), nebo cílového pásma. Cíl domluvený s klientem má přednost. |
| **Proč** | co je to za hranici a co z toho, **na čem schopnost stojí**, klient už má v pořádku a kde je rezerva i tam |
| **Co dělat** | tréninkový plán ze schváleného poznatku, jinak jen směr tréninku |
| **Co čekat** | o kolik se výsledek zlepšil ve studii, přepočtené na hodnotu klienta |

- **Poměr dvou sil** (IR/ER, DSI, EUR) se zlepšuje tou slabší. Cíl je proto u ní: zevní rotace
  z 21,3 na 25,6 Nm, aby poměr z 1,80 klesl na 1,50. Když se složky neměřily nebo k poměru
  nesedí, je cílem poměr sám.
- **Na čem stojí** se zaškrtne u schopnosti v kroku *Na čem záleží* (rychlost podání stojí na výbušné
  síle nohou, na rameni…). Bez toho věta ve zprávě není.
- **Plán dostane jen klient, na kterého sedí lidé ve studii:** pohlaví a věk u článku. Klientovi
  do 18 let ho zpráva dá, jen když článek věk od a do uvádí; když věk klienta neznáme, nedá ho.
  Plán pro jiný výsledek schopnosti se nepoužije. Ostatní dostanou směr a člověk, který zprávu
  vydává, vidí u doporučení proč.
- **Složení těla** (hmotnost, tuk, svalová hmota) číselný cíl nedostane nikdy – předepsat
  dítěti procento tuku by mohlo ublížit. Rezerva zůstane jen pojmenovaná, se schváleným směrem.
- V jedné zprávě jsou nejvýš **dva různé plány**; třetí cíl dostane směr. Když jeden plán pomáhá
  dvěma cílům, vypíše se jednou a druhý cíl na něj odkáže.
- **Obecnou radu z pravidla** ke stejnému výsledku („Zvážit explozivní trénink“) cíl s plánem
  nahradí a stránka zprávy to u něj napíše; s odškrtnutým cílem se rada vrátí. Závažný nález
  a rada, kterou někdo ve zprávě přepsal, zůstanou vždycky.
- **Platné omezení zátěže** (externí vyšetření) plán zastaví: zůstane směr a věta, ať ho klient
  nejdřív probere s lékařem nebo fyzioterapeutem.
- Bez schváleného poznatku zůstane cíl a důvod; trénink si aplikace nevymyslí a doporučení se jen
  nabídne (není předvybrané).
- Je-li očekávané zlepšení menší než chyba měření, napíše to aplikace k nabídce doporučení (ne
  čtenáři): jedno měření ho nemusí poznat.

Cíl se počítá vždy z dnešních výsledků, proto se cíl z minulé zprávy znovu nenabízí; jak se plnil,
zůstává vidět.

**Úprava diagnostikem.** Když některý čtenář dostane podrobnou zprávu, je na stránce
zprávy *Víc možností → Závěr pro sport*: čtyři pole, věta na řádek. Dokud diagnostik nic nezmění, sestavuje
se závěr při každém otevření znovu z dnešních dat a nároků. Po úpravě platí
jeho znění (uloží se u zprávy) a data ho už nepřepíšou; *Sestavit závěr znovu
z výsledků* úpravu zahodí. Na čísla v upraveném závěru, která nejsou ve výsledcích,
se aplikace zeptá; u zprávy se souvislostí s genetikou prochází upravený závěr
kontrolou nepřípustných výroků.

**Zdroje.** Odkud je cílové pásmo a ze kterých článků jsou poznatky, ukazuje
jen zpráva pro lékaře. Klient a trenér zdroje nevidí.

**Vydání a nová verze.** Při vydání se profil i závěr zmrazí se zprávou –
pozdější změna nároků, norem ani poznatků vydanou zprávu nezmění. Strojově
čitelná příloha nese totéž (`profil_sportu`: schopnosti, postavení,
priority, závěr a zda ho upravil diagnostik). Nová verze zprávy převezme
závěr, který diagnostik upravil; neupravený se spočítá znovu.

### Co dostane jazykový model

Fakta `profil_sportu`: sport, schopnosti (důležitost, postavení, ukazatele
s hodnotou a postavením, změna proti minule, proč na schopnosti záleží,
stranové rozdíly, směr tréninku u rezerv, neměřené ukazatele) a pořadí
priorit. K pevným pravidlům přibudou další (jen když profil existuje):

- model **smí říct**, co je silná stránka a kde rezerva, a dát je do souvislosti se
  změnami; jen z toho, co ve faktech je;
- u rezervy dostane i **cíl** (z jaké hodnoty na jakou) a smí ho zmínit;
- **jak trénovat, do textu nepíše** – to má část *Co s tím*, kam plán skládá aplikace ze
  schváleného poznatku. Ani doporučení, která model navrhuje, dávkování nemají;
- seznamy z části zprávy neopisuje.

Čísla dál hlídá kontrola čísel. Sport bez platných nároků má fakta i pokyny
beze změny.

## Poznatky z článků

*Metodika testování → Sporty → sport → 4. Co pomáhá v tréninku*; všechny sporty najednou, ruční
zápis a zamítnuté jsou v *Články → Poznatky z článků*. Článek sám do zprávy klienta nejde; jde do
ní **poznatek**, který z něj někdo vytáhl a který schválil metodik sportu.

| Druh | K čemu ve zprávě |
|---|---|
| **Co ve sportu rozhoduje** | věta, proč na schopnosti ve sportu záleží (když ji nárok sportu nemá vlastní); podklad pro nároky sportu |
| **Co funguje v tréninku** | u schopnosti, která je u klienta rezervou: tréninkový plán, nebo směr tréninku (nejvýš dva směry) |

Poznatek má: článek, druh, sport (nebo obecný – pro všechny sporty),
schopnost, **co studie zjistila** (pro laboratoř, s čísly a s tím, kdo ve
studii byl), **znění pro klienta** (jedna věta do zprávy) a **doslovnou větu
ze zdroje**.

**Znění pro klienta je bez čísel a bez dávkování** – říká směr. Aplikace schválení
odmítne, když je ve znění číslice nebo slova „týdně“, „denně“, „sérií“, „opakování“.

**Tréninkový plán** jde přidat k poznatku „co funguje v tréninku“: co přesně dělat, kolikrát
týdně a jak dlouho (cvik na řádek), který výsledek zlepší a o kolik procent se ve studii
zlepšil. Schvaluje se spolu s poznatkem. Komu ho zpráva dá, rozhoduje věk a pohlaví lidí ve
studii (údaje u článku) – viz *Cíl a plán u priority*.

Odkud poznatek je:

- **návrh modelu** (i s plánem, když článek dávku uvádí; plán s číslem, které v článku není,
  aplikace zahodí) – *Navrhnout poznatky modelem* projde zařazené články
  sportu, které ještě žádný poznatek nemají (nejvýš 10 najednou; nejdřív ty
  s poznatky v podkladech, bez těch, ve kterých AI v celém textu poznatek
  nenašla), nebo jeden článek – na stránce článku tlačítkem *Navrhnout
  pravidla a poznatky*. Z každého navrhne nejvýš čtyři poznatky. Model
  dostane i **podklady článku**: poznatky, které AI vypsala při zpracování
  článku z celého textu, s větou ověřenou v textu – PDF proto nemusí být
  v aplikaci uložené. Aplikace návrh zkontroluje v kódu: druh a schopnost ze
  seznamu, **doslovná věta musí být v textu článku** (hlavní zjištění,
  podklady, abstrakt nebo text PDF; na rozdělení slov a interpunkci
  nezáleží), nic zdvojeného ani dřív zamítnutého. Co neprojde, zahodí a u běhu
  napíše proč. Běží na pozadí, stránka se po dokončení obnoví;
- **návrh z podkladů aplikace** – viz tenis výše;
- **zapsáno ručně** – formulář pod frontou; doslovnou větu aplikace v článku
  vyhledá a u poznatku napíše, zda ji našla.

**Schválení.** O poznatku pro sport rozhoduje metodik toho sportu (nebo
správce), o obecném správce nebo metodik se všemi sporty. Schválit jde jen
poznatek ze **zařazeného** článku; kdo smí upravovat knihovnu článků, zařadí
navržený článek rovnou tlačítkem *Schválit a zařadit článek*. Zamítnutý
poznatek zůstává v historii – model ho z téhož článku znovu nenavrhne.
Schválený jde vrátit mezi návrhy; úprava schváleného poznatku, která by do
znění pro klienta vnesla dávkování, ho mezi návrhy vrátí sama.

Do zprávy jde poznatek schválený, ze zařazeného článku, pro sport klienta
nebo obecný – poznatek pro sport má přednost před obecným, pak rozhoduje
shoda populace studie s klientem, studie ze stejného sportu a síla důkazu.

## Zdroje jen pro lékaře

Čísla zdrojů `[n]` a seznam citovaných zdrojů má jen zpráva pro lékaře
nebo fyzioterapeuta (rozhodnutí pracoviště 12/2026). U zprávy pro klienta
a trenéra model dostane články dál jako podklad, ale pokyn mu odkazy
zakazuje, a kdyby je přesto napsal, aplikace je z textu odstraní.

## Přenos mezi instalacemi

Balíček nastavení (Nastavení → Další nastavení → Přenos nastavení) nese schopnosti, nároky
sportů (podle sportu a schopnosti, s ukazateli a cílovými pásmy, i návrhy)
a poznatky z článků (podle stálého klíče, i zamítnuté). Kdo navrhl
a rozhodl, je v balíčku jen celým jménem. Běhy návrhů modelem se nepřenášejí.

## Pro programátora

- Modely: `apps/catalog/models.py` – `Ability`, `SportDemand` (uid, sport,
  schopnost, důležitost, proč, stav, kdo navrhl a rozhodl), `DemandIndicator`
  (ukazatel, cílové pásmo, zdroj); `apps/evidence/models.py` – `Insight`,
  `InsightRun`; `Report.conclusion` (úprava závěru). Migrace catalog
  `0023_naroky_sportu`, evidence `0007_poznatky`, reports `0021_zaver_pro_sport`.
- Cíl a plán: `apps/reports/goal_plan.py` (`build`), zobrazení po řádcích filtr `rozpis`,
  složky poměrů `apps/analytics/derived.PARTS`; `Insight.plan`, `metric`, `effect`,
  `Article.covers`, `SportDemand.rests_on`. Testy `tests/test_cil_a_plan.py`.
- Výpočet: `apps/reports/sport_profile.py` – `build(session, rows, asymmetries,
  hidden=, group=)`, `conclusion`, `for_report` (úprava diagnostika, zdroje jen
  lékaři), `clean_parts`, `edited_parts`, `parts_text`, `facts`, `uses_group`.
  Profil je slovník; při vydání jde do snímku (`profil_sportu`).
- Zpráva: blok `naroky` v `apps/reports/blocks.py` (volby `tabulka`,
  `skupina`), šablony `templates/reports/bloky/naroky.html`
  a `bloky_web/naroky.html`; `services.report_context` (profil do kontextu),
  úprava závěru přímo ve zprávě `edit_api.py`.
- Model: `prompts.fixed_rules(audience, profile=)`, `PROFILE_RULES`,
  `RULE_NO_SOURCES`, `cites_sources`; `narrative.without_citations`.
- Nároky: `apps/catalog/demands.py` (návrh, uložení, schválení), `demand_views.py` (ukládá na
  adrese `/nastaveni/naroky/` a vrací se na sport), `demand_seeds.py` (podklady
  `katalog/naroky/*.json`), šablona `templates/catalog/_sport_demands.html`; ukázka
  `sport_preview.py`.
- Poznatky: `apps/evidence/insights.py` (kdo rozhoduje, kontrola znění,
  schválení), `insight_ai.py` (pokyny, kontrola návrhů, běh na pozadí),
  `insight_views.py`, šablona `templates/evidence/insights.html`, adresa
  `/clanky/poznatky/`.
- Přístupy: zápis na `/nastaveni/naroky/` a `/clanky/poznatky/` vyžaduje
  *nastavení sportů* (`apps/core/middleware.py`), sport hlídají pohledy.
- Přenos: `apps/catalog/transfer.py` (`schopnosti`, `naroky_sportu`, `poznatky`).
- Testy: `tests/test_naroky_sportu.py` (výpočet, zpráva, závěr, model),
  `tests/test_naroky_stranka.py` (stránky, oprávnění, návrh modelem,
  podklady tenisu, přenos).
