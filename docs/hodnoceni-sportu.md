# Hodnocení sportu – jak spolu souvisí nastavení metodiky

*Metodika testování → Další nastavení → Hodnocení sportu* – kontrola jednoho sportu. Běžnou přípravu
zprávy vede produkt a čtyři otázky u výsledku (`docs/metodika.md`); sem se chodí podívat, co se pro
sport liší a co v něm ještě chybí.

Zpráva o naměřené hodnotě odpovídá na pět otázek. Na každou odpovídá jedna část
metodiky a každá stojí na té předchozí:

| Otázka | Část metodiky | Kde se nastavuje |
|---|---|---|
| Záleží na tom v tomto sportu? | **Nároky sportu** – schopnost, důležitost, ukazatele | Nároky sportu |
| Je to hodně, nebo málo? | **Postavení** – vlastní data, jinak norma, jinak cílové pásmo z nároku | Interní reference, Normy, Nároky sportu |
| Je změna skutečná? | **Změna** – MDC (prakticky významná: SWC) | MDC |
| Má zpráva na něco upozornit? | **Pravidla** – nález a doporučení u hranice | Pravidla |
| Proč a co s tím? | **Poznatky** – věta z literatury pro klienta a trenéra | Další nastavení → Poznatky z článků |

Stránka ukáže pro jeden sport, co z toho platí, co čeká na schválení a co
chybí – a **co to udělá se zprávou**. Nic se tu nevyplňuje navíc: odkazy vedou
na stránky, kde se to dělá (s vybraným sportem a s odkazem *zpět na Hodnocení
sportu*).

Kdo za který sport odpovídá a co u kterého sportu chybí, ukáže
*Metodika testování → Další nastavení → Kdo za co odpovídá* (`docs/odpovednosti.md`).

## Co na stránce je

- **Na co zpráva odpoví** – pět otázek z tabulky výše. U každé *hotovo*, nebo *doplnit*,
  kolika výsledků se to týká a odkaz rovnou na to, co chybí. Otázka části, která se u sportu
  nepoužívá (nároky, MDC – `docs/moduly.md`), tu není.
- **Teď:** první věc, která chybí, v pevném pořadí nároky → postavení → změna → pravidla →
  poznatky (rozhodující schopnosti první).
- Sbalené podrobnosti: **Výsledek po výsledku**, **Doplnit návrhy z knihovny** a **Zkouška
  na hodnotě**.

**Výsledek po výsledku** má schopnosti seřazené podle důležitosti, u každé poznatky (a genetiku,
viz níže) a tabulku výsledků se sloupci *Hodně, nebo málo?*, *Skutečná změna?*, *Upozornění*.
*Výsledky mimo nároky* jsou klíčové ukazatele z balíčku, které nepatří k žádné schopnosti: ve
zprávě jsou v tabulce výsledků, ale ne v části *Co to znamená pro váš sport*.

Stav buňky: **platí**, **návrh čeká** (na schválení), **jen zčásti** (norma
nebo MDC jen pro část klientů – třeba jen ženy), **chybí**, u pravidel
**žádné** (nevadí, když literatura hranici neuvádí).

### Postavení

Pořadí rozhodování (docs/postaveni.md): **vlastní data** (klienti pracoviště
ve stejné skupině, má-li skupina aspoň minimum klientů), pak **norma**, která
na klienta sedí (norma pro sport, jinak obecná), a nakonec **cílové pásmo**
nároku. Buňka ukáže první oporu, která platí, a „jinak …“ pro klienty, na
které nesedí; když platí jen vlastní data nebo norma jen pro část klientů, je
*jen zčásti*. Na vnějším vchodu (z internetu) se vlastní data nepočítají – čtou
data klientů.

### Změna

MDC pro sport, jinak obecná MDC ukazatele – stejně jako ve zprávě (obecná
hodnota se při schválení zrcadlí do ukazatele; starší hodnoty jsou jen tam).
SWC chybí-li, zpráva nepozná, zda je změna prakticky významná.

### Závislosti

- Pravidlo **na změnu** bez MDC nesedne – buňka pravidel to napíše.
- Pravidlo **na z-skóre** bez normy s průměrem a SD nesedne.
- Nárok bez cílového pásma i normy skončí ve zprávě „nelze posoudit“.

## Genetika

Sloupec *Genetika (kontext, hodnocení nemění)* vidí jen účet s přístupem ke
genetice. Se schopností ji spojují **společné ukazatele genetické oblasti** –
nic se nevyplňuje navíc. Ukáže oblast, schválené genové karty a **souvislost**
(pravidlo s genotypem), kterou schválili garanti dotčených oblastí; chybí-li
u ukazatele oblasti norma nebo MDC, upozorní, že to genetická zpráva neřekne.

Zásady, které platí vždy:

- genotyp **nemění** normy, MDC, cílové pásmo ani postavení;
- AI pravidla s genotypem **nenavrhuje** – souvislost zapíše metodik a schválí
  garant oblasti;
- část zprávy *Co to znamená pro váš sport* je **bez genetiky**; genetika je
  jen v kapitole *Souvislosti mezi metodikami* (vidí ji klient a lékař se
  souhlasem a vydanou genetickou zprávou, trenér jen negenetické) a v genetické
  zprávě.

## Doplnit návrhy z knihovny

Tlačítko (správce nebo metodik tohoto sportu, se zapnutým jazykovým modelem)
projde, co ve sportu chybí, a pustí návrhy AI **jeden po druhém** (lokální
model zvládne jeden dotaz naráz):

1. **normy a MDC** u ukazatelů bez nich – podle důležitosti schopnosti,
   rozhodující první. AI hledá v knihovně článků (i v číslech, která vypsala
   z jejich celého textu – viz níže) a v PubMedu;
2. **pravidla** u ukazatelů rozhodujících a důležitých schopností – jen ze
   zařazených článků knihovny pro sport, ve kterých AI hranici našla (nebo je
   ještě nečetla);
3. **poznatky** ze zařazených článků sportu, ze kterých poznatek ještě
   nevznikl.

Nad tlačítkem je napsáno, co AI teď zkusí (např. *Norma 2× · MDC 3× ·
Pravidla 1×*), a pod ním, co z knihovny nevznikne a proč (např. k ukazateli
není zařazený článek pro sport). Na jedno klepnutí nejvýš 8 hledání norem
a MDC a 3 běhy pravidel; zbytek doplní další klepnutí.

Průběh je na stránce (*hotovo 2 z 5 · právě MDC – Výška výskoku*), stránka se
po dokončení obnoví sama a můžete ji mezitím zavřít. U každého úkolu je
výsledek a odkaz tam, kde návrh **čeká na schválení** – normy a MDC na stránce
ukazatele, pravidla v Pravidlech, poznatky v Poznatcích. **Nic se samo
neschvaluje.**

Co od poslední změny v knihovně článků skončilo bez návrhu, se znovu nezkouší
(výsledek by byl stejný) – stránka to napíše. Zkusí se to znovu, až v knihovně
přibude nebo se změní článek; normu a MDC jde hned zkusit i u ukazatele
(*Navrhnout z literatury*). Doplnění nedokončené kvůli restartu aplikace se
po 30 minutách bez pohybu uzavře jako nedokončené.

Modelu odchází jen katalog a články – nic o klientech.

### Podklady z článků pro MDC a normy

Při *Uložit a zpracovat pomocí AI* vypíše AI z celého textu článku i **čísla
spolehlivosti měření** (ICC, SEM, MDC, TE, CV, SWC, SD) a **referenční
hodnoty** (průměr ± SD skupiny klientů) – vždy s doslovnou větou. Aplikace
ověří, že věta v textu stojí a čísla v ní; co neprojde, zahodí. Návrh MDC
a normy z literatury je pak dostane spolu s abstraktem (články s podklady
první, i článek bez abstraktu). Citovat smí jen abstrakt a doslovné věty
z článku – souhrnný řádek, který k podkladům připsala AI, ne. Podrobně
v `docs/clanky.md`.

## Zkouška na hodnotě

Rozbalí se dole na stránce: zadejte ukazatel, hodnotu (a minulou, chcete-li posouzení
změny) a smyšleného klienta – jen pohlaví, věk a úroveň. Uvidíte, co by
o hodnotě řekla zpráva:

- **postavení** – v pořadí vlastní data (jen v laboratoři), norma, která na
  takového klienta sedí (s z-skóre a percentilem), cílové pásmo; zkouška
  napíše, co rozhodlo;
- **změna** – s MDC a SWC pro takového klienta, nebo že ji zpráva neposoudí;
- **pravidla** – která by dala nález (s textem nálezu a doporučení) a proč
  ostatní ne (hranice nepřekročena, chybí minulá hodnota, chybí MDC, chybí
  norma s SD); platná i navržená;
- **co to znamená pro sport** – schopnost, její důležitost a verdikt (silná
  stránka, na úrovni, rezerva, nelze posoudit) s větou *proč na tom záleží*
  a u rezervy se směrem tréninku ze schválených poznatků.

Počítá se stejnými funkcemi jako zpráva, jen z nastavení metodiky – **žádná
data klientů**, takže zkouška funguje i na vnějším vchodu. Pravidla, která
kombinují víc ukazatelů, stranový rozdíl nebo genotyp, se tu nezkouší –
vyzkoušíte je v Pravidlech (*Vyzkoušet na datech*, jen v laboratoři).

## Pro programátora

- `apps/catalog/chain.py` – výpočet řetězu (`build(sport, user, outer=…)`):
  buňky `Cell(state, text, detail, impact, url, warnings, fill)`; `fill` říká,
  co může doplnit AI (`nor`, `mdc`, `pravidla`, `poznatky`).
- `apps/catalog/chain_views.py` – stránka, doplnění a jeho průběh (HTMX).
- `apps/catalog/chain_fill.py` – plán a běh doplnění; záznam `SportFill`
  (provozní, nepřenáší se s katalogem). Hledání norem a MDC se zakládají
  s `defer=True` a spouštějí přes `execute()` jedno po druhém.
- `apps/catalog/chain_try.py` – zkouška na hodnotě: řádek výsledku jako
  `reports.results.protocol_results`, postavení `reports.sport_profile`,
  pravidla `rules.engine.trial_context()` + `evaluate()`.
- Testy: `tests/test_hodnoceni_sportu.py`, `test_hodnoceni_doplneni.py`,
  `test_hodnoceni_zkouska.py`, `test_podklady_mdc_normy.py`.
