# Normy

**Norma** je referenční hodnota ukazatele ve skupině sportovců ze studie:
průměr ± směrodatná odchylka (SD), případně percentily, vždy se zdrojem.
Zpráva z ní spočítá:

- **z-skóre** = (výsledek − průměr normy) / SD normy – z = +1 znamená
  o jednu SD nad průměrem srovnávací skupiny;
- **postavení v percentilech** – mezi kterými percentily, které zdroj uvádí,
  výsledek leží (např. „P50–P75“). Percentily se neodhadují.

Normy fungují stejně jako MDC a SWC (*docs/mdc-a-swc.md*): stejná kritéria
skupiny, stejné rozhodování, návrhy, historie a návrh z literatury.

## Podmínky platnosti – pro koho norma platí

Za jakých podmínek norma platí (prázdné = bez omezení):

- sport nebo zaměření, pohlaví, věk od–do (věk v den měření), úroveň,
- hmotnost od–do v kg (hmotnost v den měření – tělesná hmotnost zvážená ten
  den; bez vážení ten den se norma s hmotností nepoužije),
- strana, režim a rychlost (izokinetika); **dominantní** a **nedominantní** strana se
  převede na levou a pravou podle údajů klienta (bez nich se taková norma nepoužije).
  Kdo má normu pro dominantní stranu, tomu se její převaha nad 10 % nehlásí – čeká se;
  slabší dominantní strana se hlásí dál,
- test (přístroj) – norma změřená jiným přístrojem nebo výpočtem nemusí být
  srovnatelná (výška výskoku z doby letu a z impulzu síly se systematicky
  liší).

**Pro klienta platí nejkonkrétnější platná norma, která na něj sedí.**
Vyplněné kritérium platí jen tam, kde sedí: norma pro národní úroveň se
nepoužije na rekreační úroveň ani na klienta bez úrovně, norma pro
juniory ne na klienta, jehož věk neznáme, a norma s hmotností ne na
klienta, který se ten den nevážil. Ze stejně konkrétních má přednost norma
z literatury před vlastními hodnotami laboratoře, pak novější.

O postavení hodnoty rozhoduje norma až po vlastních datech pracoviště
(docs/postaveni.md): vlastní data → norma → cílové pásmo.

**Každé srovnání bere nejkonkrétnější normu, která pro ně má hodnoty:**
z-skóre (a pásmo v grafu, pravidla, genetická zpráva) normu s průměrem ± SD,
postavení normu s percentily. Norma jen s percentily tak nezastíní obecnější
normu s průměrem ± SD.

## Kde a kdo

Obecnou normu u hlavního výsledku nastavíte nejrychleji u produktu v otázce **Je to hodně, nebo
málo?** (`docs/metodika.md`): zaškrtnout hodnoty z článku, nebo zapsat vlastní hodnoty laboratoře –
i víc najednou.

Všechny normy, normy jen pro sport a historie jsou v **Metodika testování → Další nastavení →
Normy.** Nahoře je výběr **Pro koho**:

- **Metodik sportu** (bez nastavení testů) pracuje vždy pro svůj sport: „Normy –
  Atletika“, u každého ukazatele normy atletiky (i upřesnění pro její část,
  např. ženy 15–19 let) a obecné normy, které platí, kde norma atletiky
  nesedí. Ve formulářích vybírá jen ze svých sportů.
- **Správce a metodik produktu** volí „Obecné normy (všichni)“, nebo
  konkrétní sport ze svého rozsahu.

U ukazatele je stránka **normy a návrhy**: co pro zvolený kontext platí,
platné normy (s tím, kolika aktivním klientům pracoviště dnes sedí), návrhy
k rozhodnutí, návrh z literatury a historie.

**Rozhoduje vždy ten, kdo za ukazatel odpovídá:**

- **metodik odpovědný za produkt ukazatele** – o obecné normě i o normě pro sport, který má
  v rozsahu účtu; sám, bez dalšího schválení;
- o **normě sportu** (i o upřesnění pro jeho část) také **metodik toho sportu**;
- správce smí vše.

Ostatní kolegové s nastavením testů nebo sportů přidají **návrh**. Metodik
sportu obecnou normu jen navrhne („všechna (obecná norma – jen jako
návrh)“). Laborant normy jen čte.

## Jedna platná norma pro skupinu

Pro tutéž skupinu platí **jedna norma z literatury** a vedle ní může platit **jedna norma s vlastními
hodnotami laboratoře** (`Norm.lab_value`, zapsaná u výsledku volbou *Zapíšu vlastní hodnoty*). Zpráva
ukáže obě srovnání.

- **Nová norma**: formulář v pěti částech (ukazatel, podmínky platnosti, hodnoty,
  zdroj, poznámka). „Uložit a platí“ ji použije u skupiny, za kterou
  odpovídáte; „Uložit jako návrh“ ji nechá k rozhodnutí.
- **Návrh** nic nemění, dokud ho nepřijme ten, kdo za skupinu odpovídá.
  Když pro skupinu už norma platí, přijetí ji nahradí – to chce odůvodnění.
- **Nová verze**: změna čísel nebo skupiny. Formulář je předvyplněný; uložení
  dosavadní normu nahradí (i když se změnila skupina, třeba z „ženy · národní
  úroveň“ na všechny) – s odůvodněním.
- **Oprava citace**: překlep v citaci, doplněné DOI, poznámka nebo článek
  z knihovny se opraví přímo, bez nové verze (oprava je v auditu).
- **Vyřazení** místo smazání: platná norma přestane platit, vždy s odůvodněním.

Nahrazené, vyřazené a odmítnuté normy zůstávají v **historii** i s tím, kdo,
kdy a proč rozhodl.

## Ve zprávě a v podkladech pro AI

- Tabulka výsledků, sloupec Norma: průměr ± SD s číslem zdroje (¹), z-skóre
  a postavení v percentilech (²).
- Pod tabulkou **Normy použité ve zprávě**: číslo, ukazatel, pro koho norma
  platí („obecná norma“, nebo „pro Florbal · ženy“) a zdroj (citace,
  velikost vzorku, DOI). Totéž u grafů („Šedé pásmo: norma ± SD¹“)
  a v souhrnu za období.
- Genetická zpráva uvádí u měření referenční soubor i to, pro koho platí.
- Podklady pro AI zprávu: `z_skore_vuci_norme`, `norma_prumer`,
  `vuci_norme` (slovně), `norma_plati_pro`, `norma_zdroj`;
  `percentil_vuci_norme`, `postaveni_v_percentilech` (slovně, podle
  žádoucího směru ukazatele), u jiné normy `percentily_plati_pro`
  a `percentily_zdroj`. Model postavení přebírá a zdroje norem neuvádí – ty
  má zpráva pod tabulkou.

## Návrh z literatury (AI)

Na stránce ukazatele *Navrhnout normu z literatury* pro zvolenou skupinu –
stejná cesta jako u MDC:

1. Jazykový model napíše 1–2 anglické dotazy do PubMedu na normativní
   a referenční hodnoty (bez modelu dotaz složí aplikace z kódu testu).
2. Kandidáti: články z knihovny navázané na ukazatel nebo jeho testy, pak
   PubMed (abstrakty). Článek z knihovny přijde i s **referenčními
   hodnotami** (průměr ± SD skupiny), které AI vypsala z jeho celého textu
   – takové články první; citovat jde jen abstrakt a doslovné věty z článku.
   Pro všechny ukazatele sportu bez normy najednou: *Hodnocení sportu →
   Doplnit návrhy z knihovny* (`docs/hodnoceni-sportu.md`).
3. Model z abstraktů vypíše populaci (n, věk, pohlaví, sport, úroveň), metodu
   a hodnoty (průměr, SD, percentily) – ke každému číslu doslovnou větu.
   Řekne, zda jde o normativní studii, nebo jen o popis vzorku v jiné studii.
4. **Kontrola v kódu:** věta musí v abstraktu doslova stát a číslo ve větě;
   jednotka musí sedět s ukazatelem, nebo se převede (mm → cm…); průměr a SD
   patří k sobě, SD musí být kladná, percentily růst. Chyba průměru (SE) není
   SD.
5. Shodu ohodnotí kód: sport a metoda (posudek modelu), pohlaví, věk,
   velikost vzorku; normativní studie má přednost. Výhrady: jiná metoda,
   popis vzorku, malý vzorek (n < 30).
6. Nejvýš tři nejlepší nálezy přijdou jako návrhy. Platit začnou, až je
   přijme ten, kdo za skupinu odpovídá; článek pak přijde do knihovny jako
   *navržený, k ověření*.

**Pozor:** průměr ± SD ve studii popisuje jen její vzorek. Normou je, když
vzorek odpovídá skupině, je dost velký a měřil se stejnou metodou – proto je
u návrhu shoda a výhrady. Modelu odchází jen popis ukazatele, testu a skupiny
a abstrakty článků – nic o klientech.

## Normy z článku – z textu, z tabulek a z grafů

U článku (Články → článek) jsou hodnoty skupin mezi nálezy – *Použít* z nich udělá normu
(`docs/clanky.md`, Co jsme v článku našli). Podrobný formulář je v Podrobnostech článku, část
**Normy z článku**:

- **Z textu a z tabulek.** Při čtení článku (nejlépe
  s nahraným PDF) vypíše AI hodnoty skupin sportovců – průměr ± SD nebo
  percentily – a podmínky skupiny: sport, pohlaví, věk, úroveň, hmotnost,
  počet. Ke každé hodnotě doslovnou větu nebo řádek tabulky; aplikace ověří,
  že v textu článku stojí a čísla v ní. Každá hodnota je předvyplněný
  formulář: zkontrolujte ukazatel a podmínky platnosti a dejte *Navrhnout
  normu*. U hodnoty je pak odkaz na návrh.
- **Z grafu.** Když článek ukazuje průměry jen v grafu (sloupce nebo body
  s chybovými úsečkami), dejte *Odečíst hodnoty z grafu*: vložte snímek grafu
  (Ctrl+V) nebo soubor, klikněte na svislé ose na dvě místa se známou hodnotou
  a napište je, pak u každé skupiny klikněte na průměr a na konec chybové
  úsečky (průměr + SD). Napište, kde v článku graf je (např. *Obr. 2,
  str. 5*), a pro koho skupiny jsou. Obrázek se nikam neukládá – uloží se
  jen čísla, místo v článku a body osy. Norma je označená **odečteno
  z grafu**: hodnota je přibližná.

Hodnoty z grafu čekají u článku (*Použít*, *Nepoužít*); návrh z podrobného formuláře jde do Norem
ke schválení jako každý jiný. Zdrojem je článek, věta
z článku (u grafu místo v článku) je v *jak norma vznikla*. Rozhoduje, kdo za
skupinu odpovídá; kdo rozhoduje, vidí u návrhu, odkud hodnota je. Navrhovat
smí správce a metodik s nastavením testů nebo sportů (metodik s výběrem sportů
jen pro své sporty). Jde to i vnějším vchodem.

## Přenos a převod

- Normy se přenášejí s katalogem i s návrhy a historií – podle stálého
  identifikátoru (`ulozit-katalog.bat` / `nacist-katalog.bat`, Nastavení →
  Přenos). Kdo navrhl a rozhodl, je jen celé jméno. Platná norma ze souboru
  nahradí dosavadní platnou normu téže skupiny (ta zůstane v historii).
  Starší soubory bez identifikátoru se načtou jako platné normy podle skupiny.
- Při aktualizaci aplikace se dosavadní normy staly platnými. Kde bylo pro
  jednu skupinu víc norem, platí dál ta, kterou zprávy dosud používaly
  (nejstarší); ostatní jsou návrhy k rozhodnutí. Výstupy se tím nezměnily.
- SWC z norem (0,2 × SD) se v MDC nabízí jen z platných norem; přijatá SWC
  odkazuje na konkrétní verzi normy.

## Co zatím není

- Pásmo v grafu je jen průměr ± SD; norma jen s percentily pásmo nekreslí.
- Odečet z grafu umí svislou lineární osu (sloupce, body s chybovými úsečkami).
  Krabicové grafy a logaritmickou osu ne – tam hodnoty opište z textu ručně.
- Pravidla nemají podmínku „percentil vůči normě“ (jen z-skóre).
