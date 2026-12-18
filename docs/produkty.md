# Produkty

*Metodika testování → Produkty* (přehled `/sporty/produkty/`, stránka produktu
`/sporty/produkty/<kód>/`; kód `apps/catalog/product_views.py`, šablony
`templates/catalog/products.html` a `templates/catalog/product.html`).

**Produkt** je diagnostika, kterou laboratoř klientovi nabízí – třeba zátěžový
test pro tréninkové zóny, diagnostika svalové síly nebo Y-Balance test. Má:

- **název**,
- **co klient absolvuje** – jednou dvěma větami, co klient v laboratoři dělá,
- **co klient dostane** – výstup: výsledky, tréninkové zóny, doporučení…,
- **testy** – výběr ze samostatných testů (Metodika testování → Testy); jeden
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

- **Přehled** je tabulka: produkt (modul odsazený pod svým produktem), co
  klient dostane, testy, kdo odpovídá a vpravo vždy viditelná tlačítka
  *Otevřít* a *Smazat*; šipkami se mění pořadí. Nahoře *Nový produkt* – po
  založení se otevře jeho stránka.
- **Stránka produktu** má tři části: *Pro klienta* (název, co klient
  absolvuje, co dostane, volitelný modul – *Uložit*), *Testy v produktu*
  (u každého testu jeho ukazatele a tlačítko *Odebrat*; pod seznamem *Přidat
  test* a *Nový test*) a *Kdo za produkt odpovídá*. Vpravo nahoře *Smazat
  produkt*.

## Testy jsou samostatné

Testy jsou jeden společný seznam (Metodika testování → Testy) a produkt je jen
jejich **výběr** (`TestKind.protocols`). Jeden test může být v kolika
produktech je potřeba. Přidáním ani odebráním z produktu se test nemění,
nemaže a naměřená data zůstávají.

- Na stránce produktu: *Přidat test* (výběr ze všech testů, které pracoviště
  měří) a *Odebrat* u každého testu.
- V úpravě testu: *V produktech* – zaškrtnutím test do produktu přidáte,
  odškrtnutím odeberete. Produkty, za které neodpovídáte, jsou vidět, ale
  zaškrtnout nejdou.
- Na stránce Testy je u každého testu, ve kterých produktech je (odkazy).
- *Nový test* na stránce produktu otevře formulář testu se zaškrtnutým
  produktem a po uložení se vrátí na produkt.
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
V přehledu je modul odsazený pod svým produktem a stránka produktu ukazuje
jeho *Volitelné moduly*.

Laktátový modul k zátěžovému testu: do modulu dejte **týž** zátěžový test jako do
produktu. Stupně s laktátem se zapisují u testu (tabulka *Stupně testu*) a laktátové
prahy, zóny a laktátová křivka jdou do zprávy – viz [Tréninkové zóny a prahy](zony.md).

## Testování podle produktů

*Co budete měřit?* (`apps/measurements/selection.py`) je stejné v Individuálním
i Týmovém testování:

- **Produkt** – jeden nebo víc. Testy vybraných produktů se zaškrtnou v pořadí
  produktů (v produktu podle názvu); co se neměří, operátor odškrtne. Vybraný modul
  přidá i svůj produkt (a řekne to). Nabízejí se jen produkty, které mají aktivní
  test z katalogu pracoviště.
- **Sada testů** – baterie (jen se zapnutým *Zaměřením a bateriemi*), stejné testy
  jako minule, nebo vlastní výběr.

Testovací den si pamatuje, které produkty se měřily (`TestSession.products`) –
podle nich vzniká zpráva. Na stránce dne jsou produkty vidět v záhlaví, testy jsou
seřazené podle produktů a *Přidat produkt* přidá další (s jeho testy).

- **Individuální testování**: bez výběru se předvyplní produkty z posledního dne;
  když poslední den produkty neměl, platí dřívější chování – baterie sportu, jinak
  stejné testy jako minule; nový sportovec bez baterie začne výběrem produktu.
- **Týmové testování**: nahoře **skupina** – celý sport (zaměření), jeho kategorie,
  nebo tým (`sport-<id>`, `kat-<id>-<kategorie>`, `tym-<id>`) – a den; pak Co budete
  měřit. Tabulka je sportovci skupiny × vybrané testy; *Založit testování pro
  vybrané* založí dny s těmito testy a produkty. Export za skupinu i koncepty zpráv
  pracují se stejnou skupinou. Starší odkazy s `?baterie=` vyberou skupinu i sadu
  podle baterie.
- **Zopakovat den** a **dnešek z QR kartičky** si produkty berou z minula.

## Zprávy podle produktů

- Zpráva z testovacího dne s produkty **začíná tím, co klient absolvoval a co
  dostává** – blok *Co klient absolvoval a co dostává* (texty produktů, modul
  s poznámkou „volitelný modul k produktu …“). Pro sportovce „Co jste
  absolvovali a co dostáváte“ a „Dostáváte:“, pro trenéra a lékaře ve třetí
  osobě a „Výstup:“. Den bez produktů tuto část nemá.
- **Víc produktů v jednom dni = jedna společná zpráva**: výsledky testů jsou po
  kapitolách za produkt (v pořadí produktů; test ve více produktech jen pod
  prvním), testy mimo produkty na konci pod *Další testy*. S jedním produktem
  zůstávají výsledky bez kapitol. Totéž v živé verzi v portálu.
- **Šablona produktu** (*Metodika testování → Šablony zpráv*, řádek produktu,
  jen zpráva z testovacího dne): má přednost před šablonou sportu a obecnou;
  u víc produktů platí první v pořadí, který šablonu má. Upravuje ji správce
  a metodik produktu (*nastavení testů* a produkt v rozsahu). Náhled ukáže
  poslední testovací den s produktem.
- Jazykový model dostane produkty dne ve faktech (`produkty`: název, co klient
  absolvoval, co dostane) s pokynem, ať je v souhrnu neopakuje a u víc
  produktů píše o výsledcích každého zvlášť.
- Vydaná zpráva si texty produktů pamatuje (snímek `produkty`) – pozdější úprava
  produktu ji nezmění.

Podrobně v [zprávách](zpravy.md#šablony-zpráv).

## Kdo co smí

- **Nový produkt** založí kterýkoli metodik s nastavením testů (nebo správce)
  a rovnou za něj odpovídá, takže do něj hned přidá test.
- **Upravit** (název, co klient absolvuje a dostane, modul), **seřadit**,
  **přidat a odebrat test**, **přidat nebo odebrat odpovědného metodika**
  a **smazat** smí správce a metodik, který za produkt odpovídá. Změna
  odpovědnosti se zapíše do historie přístupu kolegy (Kolegové → Přístup) –
  je to tentýž údaj.
- **Smazat** jde produkt vždy, s potvrzením, které předem řekne, co se stane:
  testy, ukazatele i naměřená data zůstanou v Testech; smažou se šablony zpráv
  produktu; testovací dny, kde se produkt měřil, si ho přestanou pamatovat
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

## Postup metodika testu a Kdo za co odpovídá

Produkt je první krok postupu metodika testu: **produkt → testy → ukazatele →
MDC → popisy pro klienta** (`apps/catalog/responsibility.py`, `test_lane`).
Krok *Produkt* je hotový, když má každý produkt s testy vyplněné, co klient
absolvuje a co dostane (zpráva z produktu tím začíná), a když za každý
produkt, jehož testy se měří, někdo odpovídá. Na stránce *Kdo za co odpovídá*
je řádek za každý produkt s tím, co chybí, a s odkazem rovnou na produkt.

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
