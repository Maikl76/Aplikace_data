# Produkty

*Metodika testování → Produkty* (přehled `/sporty/produkty/`, stránka produktu
`/sporty/produkty/<kód>/`; kód `apps/catalog/product_views.py`, šablony
`templates/catalog/products.html` a `templates/catalog/product.html`).

**Produkt** je diagnostika, kterou laboratoř klientovi nabízí – třeba zátěžový
test pro tréninkové zóny, diagnostika svalové síly nebo Y-Balance test. Má:

- **název**,
- **co klient absolvuje** – jednou dvěma větami, co klient v laboratoři dělá,
- **co klient dostane** – výstup: výsledky, tréninkové zóny, doporučení…,
- **testy** – výběr ze samostatných testů (Metodika testování → Další nastavení → Testy); jeden
  test může být ve více produktech,
- **odpovědného metodika** – nastavuje testy, ukazatele, MDC a popisy
  produktu,
- případně **volitelný modul k produktu** – produkt, který se měří jen spolu
  s jiným (laktátové prahy k zátěžovému testu).

Ceny ani DPH v aplikaci nejsou: jde jen o diagnostiku a zprávu z ní (smlouvy
a vyúčtování se vedou jinde). Produkty zadává laboratoř v aplikaci – text
smluv do kódu ani do výchozího katalogu nepatří.

## Dřívější druhy testů

Produkt nahradil *druh testu*. Při aktualizaci se z každého druhu stal produkt
se stejným kódem, stejnými testy a stejnými odpovědnými metodiky – nic se
neztratilo. Zbývá druhy přejmenovat podle toho, co laboratoř nabízí, doplnit
u nich, co klient absolvuje a co dostane, a testy do produktů přidat nebo
z nich odebrat. Stará adresa *Testy → Druhy testů* vede na Produkty.

V kódu se produkt kvůli historii jmenuje `TestKind`; rozsah metodika jsou kódy
produktů (`Access.families`).

## Stránky

- **Seznam**: u produktu název, kolik má testů a hlavních výsledků, kdo za něj odpovídá, jak daleko
  je (*připraveno*, *zpráva umí 3 z 8 vět*, *bez testů*) a jedno tlačítko – *Začít*, *Pokračovat*,
  *Otevřít* –, které vede tam, kde se má pokračovat. Modul je odsazený pod svým produktem. Metodik
  má svoje produkty nahoře, ostatní sbalené. Dole *Nový produkt*.
- **Stránka produktu** má tři kroky (`?krok=1|2|3`): *Pro klienta* (název, co klient absolvuje a co
  dostane) → *Testy* (zaškrtnout) → *Co zpráva řekne* (hlavní výsledky, u každého čtyři otázky,
  a ukázka zprávy). Podrobně `docs/metodika.md`.
- **Další možnosti produktu** (sbalené dole): kdo za produkt odpovídá, volitelný modul, které části
  zpráva má, pořadí v seznamu, smazání.

## Testy jsou samostatné

Testy jsou jeden společný seznam (Metodika testování → Další nastavení → Testy) a produkt je jen
jejich **výběr** (`TestKind.protocols`). Jeden test může být v kolika
produktech je potřeba. Přidáním ani odebráním z produktu se test nemění,
nemaže a naměřená data zůstávají.

- V kroku *Testy* se testy zaškrtávají ze všech, které pracoviště měří. Test bez hlavního výsledku
  se zeptá, který to je. *Test v seznamu není* založí nový.
- V úpravě testu: *V produktech* – zaškrtnutím test do produktu přidáte,
  odškrtnutím odeberete. Produkty, za které neodpovídáte, jsou vidět, ale
  zaškrtnout nejdou.
- Na stránce Testy je u každého testu, ve kterých produktech je (odkazy).
- Nový test založený od produktu má produkt zaškrtnutý a po uložení se aplikace vrátí na krok *Testy*.
- **Kdo test nastavuje** (ukazatele, MDC, popisy pro klienta, import,
  zdůvodnění): správce a metodik, který odpovídá za některý produkt, ve kterém
  test je (`access.test_allowed`, `access.metric_allowed` – ukazatel smí, kdo
  smí některý test, který ho měří). Test mimo produkty nastavuje jen správce
  (a účet se všemi produkty). Metodik proto v úpravě testu musí nechat
  zaškrtnutý aspoň jeden svůj produkt.
- Nový test začíná ve svém *výchozím produktu* (`Protocol.family` – kde
  vznikl: startovní katalog, přenos, formulář). Výchozí produkt je i metodika
  v kapitole Souvislosti mezi metodikami; při smazání produktu přejde na jiný
  produkt, ve kterém test je.

## Volitelný modul

Modul (`TestKind.parent`) patří k jednomu samostatnému produktu; modul sám
moduly nemá a produkt, který moduly má, modulem být nemůže (jedna úroveň).
V seznamu je modul odsazený pod svým produktem a stránka produktu ukazuje
jeho *Volitelné moduly*. Nastavuje se v *Dalších možnostech produktu*.

Laktátový modul k zátěžovému testu: do modulu dejte **týž** zátěžový test jako do
produktu. Stupně s laktátem se zapisují u testu (tabulka *Stupně testu*) a laktátové
prahy, zóny a laktátová křivka jdou do zprávy – viz [Tréninkové zóny a prahy](zony.md).

## Testování podle produktů

*Co budete měřit?* (`apps/measurements/selection.py`, `static/js/co_merit.js`) je jedna nabídka
pro Individuální i Týmové testování. Zaškrtnout jde cokoliv dohromady:

- **Produkty** – jen ty, které mají aktivní test z katalogu pracoviště. Vybraný modul přidá
  i svůj produkt (a řekne to).
- **Balíčky pro sport** (dřív baterie) – balíček sportu klienta nebo skupiny je první, víc než
  osm se u klienta se sportem sbalí na *Balíčky jiných sportů*. S vypnutou částí *Sporty
  a balíčky* tu stojí, že je pracoviště má vypnuté.
- **Jednotlivé testy** – celý katalog pracoviště; od třinácti testů s hledáním.

**Rozhodují zaškrtnuté testy.** Produkt a balíček své testy jen zaškrtne nebo odškrtne najednou;
test, který patří i jinému vybranému zdroji nebo ho někdo zaškrtl zvlášť, odškrtnutím nezmizí.
Produkt, ze kterého nezbyl ani jeden test, se odškrtne sám. *Bude se měřit* (u týmu sloupce
tabulky) ukazuje testy v pořadí, v jakém se budou měřit, a odkud každý je; křížkem se odeberou.
Pořadí: testy balíčků, pak produktů, nakonec přidané zvlášť.

Testovací den si pamatuje produkty (`TestSession.products`, vzniká podle nich zpráva) i balíček
(`TestSession.battery`, první vybraný: pořadí a termín příštího měření). Na stránce dne jde
přidat další produkt i balíček.

- **Předvybrané u klienta**: co se podle produktů měřilo minule, u nového klienta produkty z jeho
  karty, jinak balíček jeho sportu, jinak stejné testy jako minule. Stránka řekne proč. *Měřit
  totéž* zaškrtne přesně testy z posledního dne.
- **Týmové testování**: nahoře **skupina** – celý sport (zaměření), jeho kategorie, tým, nebo
  klienti produktu (`sport-<id>`, `kat-<id>-<kategorie>`, `tym-<id>`, `produkt-<id>`) – a den.
  Předvybraný je balíček sportu, u klientů produktu ten produkt. Po změně výběru se obnoví jen
  tabulka (HTMX) a výběr je v adrese; po změně skupiny zůstane, co už někdo zaškrtl. *Založit
  testování pro vybrané* založí dny s testy z tabulky. Soubor za skupinu i odkaz na zprávy
  k vydání pracují se stejnou skupinou. Starší odkazy s `?baterie=` vyberou skupinu i balíček.
- **Zopakovat den** a **dnešek z QR kartičky** vybírají stejně jako Individuální testování.

## Klienti produktu

Klient **nemusí mít sport**: přijít může jen na produkt. Karta klienta proto nese vedle sportu
i produkty (`Subject.products`).

- Vybere je, kdo klienta zakládá (*Nový klient → Produkty*), a jdou změnit v úpravě údajů.
- **Co se u klienta měří, doplní se samo**: produkty testovacího dne, u dne bez produktu (sada
  testů, import, objednávka) produkt, do kterého test patří; test ve více produktech ten, ve
  kterém vznikl. Vrácený import po sobě kartu uklidí. (`apps/subjects/products.py`)
- **První testovací den** má produkty z karty předvybrané, další jako minule.
- **Týmové testování** nabízí skupinu *klienti produktu* i pro ty bez sportu a produkt rovnou vybere.
- Seznam *Klienti* jde filtrovat podle produktu.
- Kolegovi jde podle produktu vybrat klienty, které uvidí ([pristupy.md](pristupy.md)).

Dosavadním klientům doplnila produkty z jejich měření migrace `subjects/0014`. Smazáním produktu
zmizí i z karet; klient a jeho měření zůstanou.

## Zprávy podle produktů

- Zpráva z testovacího dne s produkty **začíná tím, co klient absolvoval a co
  dostává** – část *Co klient absolvoval a co dostává* (texty produktů, modul
  s poznámkou „volitelný modul k produktu …“). Pro klienta „Co jste
  absolvovali a co dostáváte“ a „Dostáváte:“, pro trenéra a lékaře ve třetí
  osobě a „Výstup:“. Den bez produktů tuto část nemá.
- **Víc produktů v jednom dni = jedna společná zpráva**: v podrobné zprávě jsou výsledky
  testů po kapitolách za produkt (v pořadí produktů; test ve více produktech jen pod
  prvním), testy mimo produkty na konci pod *Další testy*. S jedním produktem
  zůstávají výsledky bez kapitol. Totéž v živé verzi v portálu.
- **Vlastní podoba zprávy pro produkt** (*Jak zpráva vypadá → Přidat vlastní podobu*, jen
  zpráva z testovacího dne): má přednost před podobou sportu a společnou; u víc
  produktů platí první v pořadí, který ji má. Upravuje ji správce a metodik
  produktu (*nastavení testů* a produkt v rozsahu). Náhled ukáže poslední
  testovací den s produktem.
- Jazykový model dostane produkty dne ve faktech (`produkty`: název, co klient
  absolvoval, co dostane) s pokynem, ať je v textu neopakuje a u víc
  produktů píše o výsledcích každého zvlášť.
- Vydaná zpráva si texty produktů pamatuje (snímek `produkty`) – pozdější úprava
  produktu ji nezmění.

Podrobně v [zprávách](zpravy.md#jak-zpráva-vypadá).

## Kdo co smí

- **Nový produkt** založí kterýkoli metodik s nastavením testů (nebo správce)
  a rovnou za něj odpovídá, takže do něj hned přidá test.
- **Upravit** (název, co klient absolvuje a dostane, modul), **seřadit**,
  **přidat a odebrat test**, **přidat nebo odebrat odpovědného metodika**
  a **smazat** smí správce a metodik, který za produkt odpovídá. Změna
  odpovědnosti se zapíše do historie přístupu kolegy (Nastavení → Kolegové) –
  je to tentýž údaj.
- **Smazat** jde produkt vždy, s potvrzením, které předem řekne, co se stane:
  testy, ukazatele i naměřená data zůstanou v Testech; smaže se vlastní podoba
  zprávy pro produkt; testovací dny, kde se produkt měřil, si ho přestanou pamatovat
  (vydané zprávy se nemění); jeho moduly budou samostatné; z přístupů kolegů
  kód produktu zmizí.
- Kód produktu se po založení nemění: přejmenování nerozbije přístupy ani
  katalog.
- Z vnějšího vchodu (internet) se přístupy kolegů nemění: odpovědné metodiky
  určit, produkt smazat a – metodikovi s výběrem produktů – nový produkt
  založit jde jen z laboratoře. Upravit, seřadit a přidávat nebo odebírat
  testy jde i zvenku.
- Stránku čte každý v laboratoři; měnit smí účet s oprávněním *Testy,
  ukazatele, MDC, popisy, přístroje* (`settings_tests`).

## Co je u produktu na řadě

Co chybí, počítá `apps/catalog/answers.py` (`ProductState`): popis pro klienta → testy → hlavní
výsledek u každého testu → nezodpovězené otázky u výsledků. Stejnou větu ukazuje i Asistentka
(`docs/odpovednosti.md`). Když u některého výsledku čeká návrh, řádek má štítek *čeká návrh*. Produkt je *připravený*, když má
popis, testy a u všech hlavních výsledků všechny odpovědi; zpráva se ale vydá i z nehotového.

## Přenos nastavení

Produkty se přenášejí s katalogem (v souboru pod klíčem `druhy_testu`, aby
platily i starší soubory): kód, název, pořadí, co klient absolvuje a dostane
(`description`, `output`), modul k produktu (`parent`, kód) a **testy
v produktu** (`testy`: organizace, kód a verze testu) – načtení je nastaví
přesně podle souboru. Vazby se nahrávají až po testech. Starší soubor
(`shared_tests`, testy z jiných produktů) se převede na totéž: testy
výchozího produktu a přidané. Soubor bez vazeb nechá testy produktů, jak
jsou; test, který není v žádném produktu, dá do jeho výchozího produktu. Kdo
za produkt odpovídá, je přístup účtu a do katalogu nepatří.
Šablony zpráv produktů jdou se šablonami zpráv (`sablony_zprav`, klíč
`produkt` = kód produktu); šablona produktu, který v cílové databázi není,
se přeskočí.
