# Vědecké články ve zprávách

Knihovna článků je v aplikaci v menu **Články** (upravuje ji správce
a metodik s oprávněním *články*; ostatní ji čtou). Do zprávy ani k jazykovému
modelu se nedostane nic, co člověk nepotvrdil.

## Ve třech krocích

1. **Nahrát PDF**, nebo vložit DOI či odkaz na PubMed – přímo na stránce Články. Údaje doplní
   aplikace a článek se rovnou otevře. Z PDF se přečte celý článek, podle DOI jen abstrakt.
2. **Co jsme v článku našli** (`/clanky/<pk>/nalezy/`) – u každého nálezu *Použít*, *Upravit*, nebo
   *Nepoužít*; *Použít vše* najednou. Co aplikace nenašla, doplní člověk.
3. **Hotovo** – stránka ukáže, kolik vět teď zpráva u výsledků umí, a nabídne *Doplnit zbytek*
   (otázka u výsledku, která ještě chybí; `docs/metodika.md`).

Přečtené články, které na někoho čekají, jsou na stránce Články nahoře (*Čeká na vás*).

## Co jsme v článku našli

Nálezy jsou čísla a zjištění, která AI z článku vypsala s doslovnou větou a aplikace větu v textu
ověřila (`Article.ai_podklady`). Každý odpovídá na jednu ze čtyř otázek u výsledku:

| Nález | Otázka | Co z něj po *Použít* vznikne |
|---|---|---|
| hodnoty skupiny (průměr ± SD, percentily) | Je to hodně, nebo málo? | norma |
| chyba měření (MDC, nebo spočítaná ze SEM, typické chyby, ICC a SD) | Je změna skutečná? | MDC |
| hranice (pod 25 cm častější zranění) | Kdy má zpráva upozornit? | pravidlo s článkem jako zdrojem |
| co funguje v tréninku | Co doporučit | věta doporučení u upozornění výsledku |
| proč na tom záleží | Co to číslo znamená? | věta v popisu pro klienta |

- **Použít** hned platí, když za výsledek odpovídá ten, kdo klikl (`docs/odpovednosti.md`) – u záznamu
  je kdo, kdy a věta článku. Od ostatních je to **návrh**; u nálezu je napsané, kdo rozhodne,
  a odpovědný metodik ho přijme u článku nebo u výsledku.
- **Vrátit** záznam vyřadí a znovu platí, co platilo předtím; historie zůstane. **Upravit** změní
  výsledek, skupinu, čísla nebo větu; u hodnot z článku o jednom sportu i to, že mají platit pro
  všechny. Když pracoviště sport ze studie založený nemá, hodnoty platí pro všechny klienty a nález to
  napíše („sport ve studii: florbal, platí pro všechny klienty“).
- **Použít vše** přidá, co jde použít najednou. Druhé hodnoty pro stejnou skupinu a druhé upozornění
  na stejnou stranu nechá na člověku a řekne to; tlačítkem *Použít* u nálezu to jde vědomě.
- **Kterého výsledku se nález týká**, aplikace pozná podle názvu (nejdřív ukazatele článku, pak
  hlavní výsledky). Když ne, zeptá se. Hodnoty v jiné jednotce přepočte; když převod nezná, nebo když
  chybí rozptyl, napíše proč nález použít nejde.
- **Doplnit vlastní informaci:** hodnoty skupiny, chyba měření, hranice, doporučení, věta pro klienta,
  nebo poznámka k článku jen pro laboratoř. Větu z článku aplikace v textu vyhledá a řekne, když tam
  není. Vlastní informace se používá stejně jako nález a jde *Odebrat*.
- **Nové zpracování** článku rozhodnutí neztratí: klíčem nálezu je otisk jeho obsahu
  (`Article.nalezy`, přenáší se s katalogem). Dokončený článek pak zase čeká, dokud někdo
  neřekne, co s nově nalezenými věcmi.
- Použitý článek se zařadí do knihovny a naváže na výsledek; co AI vypsala o článku (hlavní zjištění,
  populace…), se doplní do prázdných polí.

Dole na stránce je zbytek, který se do vět o výsledku nehodí: hodnoty odečtené z grafu, *O metodice
testu* (zdůvodnění), *Výsledky, které u nás nejsou* a nové přečtení článku. Údaje, populaci, témata
a štítky má odkaz **Podrobnosti článku** (`/clanky/<pk>/`).

Kód: `apps/evidence/findings.py`, `apps/evidence/finding_views.py`, šablony
`templates/evidence/findings.html`, `_finding.html`, `_finding_fields.html`, `findings_done.html`;
testy `tests/test_clanky_nalezy.py`.

## Jak se článek dostane do zprávy

| Cesta | Kdy | Ve zprávě |
|---|---|---|
| **Nález** | metodik ho u článku nebo u výsledku použil | srovnání, posouzení změny, upozornění nebo doporučení u výsledku |
| **Pravidlo** | pravidlo, ke kterému je článek připojený, u měření našlo nález | v citovaných zdrojích vždy |
| **Téma** | článek se vztahuje k ukazateli nebo testu, který se u sportovce měřil | jen když na něj souhrn nebo komentář odkazuje číslem [n] |
| **Poznatek** | z článku je schválený poznatek pro schopnost, kterou sport sportovce vyžaduje | jako věta v části *Co to znamená pro váš sport* (proč na schopnosti záleží, směr tréninku) – viz [naroky-sportu.md](naroky-sportu.md) |

**Citované zdroje a čísla [n] má jen zpráva pro lékaře** nebo fyzioterapeuta.
Ve zprávě pro sportovce a trenéra zdroje nejsou: model články dostane jako
podklad, ale neodkazuje na ně (a kdyby odkaz napsal, aplikace ho odstraní).
Sportovec a trenér dostanou z literatury schválené poznatky jako věty.

U témat dostane model nejvýš 8 článků. Přednost mají ukazatele, které se
proti minulému měření změnily víc než o chybu měření (MDC) nebo mají
stranový rozdíl nad prahem, pak články se shodným sportem a silnějším
důkazem (metaanalýza → RCT → kohorta → …) a novější.

Čísla [1], [2]… se zafixují při vzniku konceptu zprávy. Když mezitím
přibude nebo se zařadí další článek, souhrn i návrh doporučení dál
ukazují na tytéž články. Nová verze zprávy dostane aktuální výběr.

## Co z článku dostane model

Jen to, co ověřil člověk:

- **hlavní zjištění pro praxi** – 1–3 věty, co studie zjistila a co to
  znamená pro testování nebo trénink (když chybí, model ví jen název
  článku; interní poznámka kurátora se modelu neposílá – bývá knihovnická),
- **omezení** – malý vzorek, jiná populace, jen korelace…,
- **úroveň evidence** a **populace studie** (sport, pohlaví, věk, úroveň, n),
- zda populace **odpovídá sportovci** (pohlaví, věk v den testování),
- **proč je článek u zprávy** (k nálezu, k ukazateli se změnou…).

Abstrakt model nedostává – vykládal by si ho po svém. Čísla, která napíšete
do hlavního zjištění, smí model ve zprávě použít (kontrola čísel je bere
jako podložená citovaným článkem). Pevná pravidla modelu: necitovat nic
jiného, co studie zjistila brát jen z hlavního zjištění, a u nesedící
populace to uvést.

## Hledání a filtry

Pole nad knihovnou hledá hned, ostatní filtry jsou pod odkazem *Filtry*. U článku je vidět, u kterého
výsledku se použil a kolik věcí čeká na rozhodnutí.

- **Hledat** – název, autoři, časopis, DOI/PMID, text hlavního zjištění,
  štítky,
- **Sport** – všechny sporty z katalogu pracoviště, v závorce počet článků;
  sport studie zaškrtnete u článku v části *Na kom se studie dělala*, sport
  mimo katalog se píše do pole *jiný sport*,
- **Pro věk sportovce** a **Pohlaví** – studie, jejichž populace na takového
  sportovce sedí (studie bez údaje se ukazují vždy),
- **Test**, **Ukazatel** – témata článku; nabídka je celý aktivní katalog
  pracoviště s počtem článků, téma zaškrtnete u článku v části *Kdy se
  článek použije*,
- **Štítek** – volné štítky článků (např. `genetika`, `ACTN3`, `rs1815739`);
  píšou se u článku v části *Kdy se článek použije*, oddělené čárkou,
  a v seznamu jsou u článku jako odkazy,
- **Úroveň evidence**,
- **K doplnění** – chybí hlavní zjištění / článek bez vazby (do zpráv se
  nedostane) / bez sportu,
- **Řazení** – nejnovější studie, naposledy přidané, nejsilnější důkaz, název.

Filtry jdou kombinovat se stavem (navrženo / zařazeno / zamítnuto); seznam
se stránkuje po 30. Sport studie má i praktický účinek: sportovec ze
stejného sportu dostane takový článek k tématu přednostně.

## Přidání článku

Obvyklá cesta je nahoře na stránce Články: *Nahrát PDF*, nebo DOI a *Přidat*
(`article_from_pdf`, `article_from_doi`). Formulář *Zapsat článek ručně* je pro články, které
nejsou v PubMedu ani v PDF, a pro ruční doplnění:

1. Vložte DOI, PMID nebo odkaz na PubMed / doi.org → **Doplnit údaje**. Název, autoři, časopis, rok, abstrakt a návrh úrovně
   evidence (podle typu publikace) se stáhnou z PubMedu; článek, který
   v PubMedu není, se dohledá v Crossrefu. Odchází jen DOI/PMID.
   Článek bez DOI (sborník, starší nebo český časopis) přidáte z PDF (níže).
2. Doplňte **hlavní zjištění**, **omezení** a **populaci** – nebo je nechte
   navrhnout AI (*Uložit a zpracovat pomocí AI*, níže).
3. V části **Kdy se článek použije** zaškrtněte ukazatele a testy (témata),
   případně pravidla – AI je navrhne v témže kroku.
4. Uložte – otevře se *Co jsme v článku našli*. Zařazený článek bez hlavního zjištění
   aplikace ohlásí – model by znal jen jeho název.

### Článek bez DOI – z PDF

Na stránce Články **Nahrát PDF** (`article_from_pdf`, `apps/evidence/pdf_article.py`).

- **DOI v PDF.** Většina časopisů ho tiskne na první stranu, často je
  i v metadatech souboru. Aplikace ho najde sama a údaje stáhne z PubMedu
  nebo Crossrefu – přesně, bez hádání. Ověří přitom, že název odtud v PDF
  opravdu stojí: DOI na první straně může patřit i jinému článku (třeba
  předchozí části studie). Seznam literatury na prvních stranách (krátké
  příspěvky do sborníku) se při hledání DOI přeskočí.
- **Bez DOI** (nebo bez internetu) vypíše **název, autory, zdroj a rok**
  AI při zpracování článku. Aplikace pak ověří, že v textu první strany
  doslova stojí; co nenajde, vypíše: *V textu první strany jsem nenašel:
  rok – ověřte podle článku.* Údaje jsou předvyplněné v Podrobnostech článku
  a **platí až po uložení** nebo po prvním *Použít*. Do té doby má článek prozatímní název
  *Článek z PDF: jméno souboru*.
- **Abstrakt** se vezme přímo z textu za nadpisem *Abstract* (*Abstrakt*,
  *Summary*, *Souhrn*) – bez AI. Když článek nadpis nemá, vypíše abstrakt
  AI a použije se, jen když jeho věty v PDF doslova stojí.
- **Duplicity:** stejné DOI nebo PMID → aplikace otevře článek, který už
  v knihovně je. Článek bez DOI pozná podle stejného názvu – nad formulářem
  upozorní *Stejný název má článek, který už v knihovně je*.
- **Identifikace** (krok 1 u článku): název, rok a DOI nebo PMID; článek
  bez DOI identifikují autoři, časopis či sborník a rok.
- **Co odchází ven:** do PubMedu a Crossrefu nanejvýš DOI, text PDF ne.
  Sken bez textové vrstvy přečte jen Docling (níže, *Čtení PDF*) – a jen
  když se PDF uloží. Bez zapnutého jazykového modelu jde z PDF založit jen
  článek, který má DOI.

### Zpracování pomocí AI (jedno tlačítko)

Spustí se samo po nahrání PDF nebo přidání podle DOI; znovu ho spustí *Přečíst článek* dole na
stránce nálezů, nebo **Uložit a zpracovat pomocí AI** v Podrobnostech článku
(`apps/evidence/ai_draft.py`). Model článek zpracuje na pozadí ve
**dvou krocích** a celý text článku dostane jen jednou:

1. **Čtení článku** – z celého textu: hlavní zjištění, omezení, úroveň
   evidence, populace (sport, pohlaví, věk, úroveň, velikost vzorku),
   **měřené veličiny** (název, jak se jmenují v článku, jednotka, čím se
   měřily, zda je lepší vyšší nebo nižší hodnota, doslovná věta z článku),
   **podklady pro pravidla a poznatky** a **pro MDC a normy** (níže) a u
   článku bez DOI i chybějící údaje článku.
2. **Porovnání s katalogem** – model dostane **jen výsledek kroku 1**
   (hlavní zjištění, abstrakt, seznam měřených veličin) a katalog
   pracoviště. Vybere ukazatele, testy a pravidla, kterých se článek týká,
   a veličiny, které v katalogu chybějí, vrátí jako **nové ukazatele** (níže).

Na stránce běží stav *čte článek (krok 1 ze 2)* a *porovnává s katalogem
(krok 2 ze 2)*; po dopsání se stránka obnoví sama. Když se nepovede krok 2,
výsledek kroku 1 zůstane a stránka napíše proč.

- **Z čeho:** z nahraného PDF (celý text včetně kapitoly o omezeních –
  nejlepší výsledek), jinak z PDF uloženého u článku, jinak z abstraktu.
  Text z PDF vytáhne aplikace sama, bez internetu; seznam literatury
  modelu neposílá. Jak se PDF čte (a co s tabulkami a skenem), je níže
  v *Čtení PDF*.
- **Uložení PDF** je volitelné (zaškrtávátko) a jen pro interní potřebu –
  licence článků sdílení často nedovolují. Uložené PDF otevře jen
  přihlášený uživatel; s katalogem se nepřenáší.
- **Model** jde vybrat (jako u zpráv). Článek má podle délky 7–20 tisíc
  tokenů (bez literatury, poděkování, financování a střetu zájmů, které se
  modelu neposílají) – v LM Studiu nastavte Context Length aspoň 24576,
  u dlouhých článků (MDPI, Frontiers) 32768. Když se článek nevejde,
  aplikace napíše, kolik tokenů má a na kolik kontext zvýšit. Zaškrtnutím
  *jen z abstraktu* jde článek zpracovat i s menším kontextem (bez omezení
  z textu článku). Krok 2 je krátký – celý článek už nedostává.
- **Návrh platí až po uložení** (nebo po *Použít* a *Hotovo* na stránce nálezů – tehdy se doplní
  do prázdných polí). Do té doby je jen předvyplněný ve
  formuláři a zprávy pracují s původním textem. *Zahodit návrh* vrátí
  původní text. Navržené ukazatele, testy a pravidla jsou zaškrtnuté
  **k dosavadnímu výběru** (nic se neodškrtne) se značkou *AI* a jednou
  větou proč; kódy, které v katalogu nejsou, aplikace vynechá a vypíše.
  Vybírat smí model jen z katalogu pracoviště (vlastní testy jiného
  pracoviště nedostane), u vypnutých pravidel s poznámkou.
- **Kontrola čísel:** čísla v návrhu, která v textu článku nejsou (ani
  číslicemi, ani anglicky slovy), aplikace vypíše k ověření. Věta z článku
  u měřené veličiny se ukáže, jen když v textu doslova stojí.
- Věk od–do model vyplní jen tehdy, když ho článek uvádí jako rozpětí;
  u průměru ± SD ho nechá prázdný.

### Čtení PDF (Docling)

Text z PDF čte aplikace sama, v tomto počítači (`apps/evidence/pdf_reader.py`):

- **Jednoduše (pypdf)** – výchozí a všude po ruce. Rychle přečte textovou
  vrstvu, ale **tabulku rozsype do řady čísel** (AI pak odhaduje, které číslo
  patří do kterého sloupce) a **sken** bez textové vrstvy nepřečte.
- **Docling** (IBM, licence MIT) – rozpozná rozvržení stránky a tabulky:
  **tabulka zůstane tabulkou** (pro AI po řádcích se svislými čarami
  `| Jump height (cm) | 34.2 ± 4.1 | 27.5 ± 3.6 |` a se záhlavím sloupců)
  a **sken přečte pomocí OCR**. Normy, MDC a spolehlivost se berou hlavně
  z tabulek, proto je s Doclingem přesnější i kontrola vět: řádek tabulky
  jako „citace“ se v textu najde.

Docling je pomalejší (desítky sekund na článek, sken déle), proto čte
**jen uložené PDF a jen na pozadí** při *Uložit a zpracovat pomocí AI*
(stav *čte PDF i s tabulkami (Docling)*). Přečtený text se uloží u článku
(`Article.pdf_text`, jak se četlo v `Article.pdf_cteni`) – AI i pozdější
kontrola vět (pravidla, poznatky, zdůvodnění, normy) pak čtou **totéž**
a pomalé čtení proběhne jednou. Text patří k PDF se stejným **otiskem**:
nové PDF se čte znovu. U uloženého PDF stránka článku ukáže *Přečteno:
Docling – tabulky zachované, tabulek 3, stran 12* (nebo *jednoduše (pypdf)*
s důvodem). S katalogem se přečtený text nepřenáší – patří k PDF.

Když Docling **selže** (chybí model, nedočte v čase `DOCLING_TIMEOUT`,
přečte výrazně méně textu než pypdf), použije se text pypdf a stránka řekne
proč; příští zpracování to Doclingem zkusí znovu. Kvůli Doclingu aplikace
nikdy nepřestane fungovat.

**Kde se čte:** PDF čte počítač, na kterém běží aplikace – ne ten, ze kterého ho metodik
nahrává. Docling se proto zapíná tam, kde aplikace běží:

- **Server v laboratoři** (i pro metodiky z vnějšího vchodu): balíček
  `vytvorit-balicek-cteni-pdf.bat` → na serveru přetáhnout na `zapnout-cteni-pdf.bat`
  (docs/server.md, *Čtení PDF článků*). Další aktualizace ho do nové verze nainstalují samy.
- **Laboratorní počítač se `spustit.bat`:** jednou `zapnout-cteni-pdf.bat` (potřebuje
  internet; knihovny a modely mají asi 1–2 GB). Nainstaluje knihovny
  (`requirements/docling.txt`), příkazem `manage.py pripravit_cteni_pdf --zapnout` stáhne
  modely (rozvržení, tabulky, OCR) do `docling-modely/` vedle aplikace (není v gitu),
  vyzkouší čtení **bez internetu** – na prvním uloženém PDF z knihovny, jinak na ukázkovém
  PDF s tabulkou – a teprve po úspěšné zkoušce zapíše do `.env` `PDF_READER=docling`.
  Platí po novém spuštění aplikace.
- **PythonAnywhere** (zkušební provoz): Docling tam není (knihovny strojového učení jsou na
  něj příliš velké) – čte se jednoduše. Články zpracované tam stačí na serveru zpracovat
  znovu, pokud mají uložené PDF.

Vlastní článek vyzkoušíte `python manage.py pripravit_cteni_pdf --jen-zkouska --soubor
cesta\clanek.pdf` – vypíše, kolik tabulek Docling našel, jak dlouho četl a začátek první
tabulky.

| Nastavení (.env) | Význam |
|---|---|
| `PDF_READER` | `pypdf` (výchozí) nebo `docling` |
| `DOCLING_DIR` | kde jsou modely (výchozí `docling-modely/` vedle aplikace) |
| `DOCLING_TIMEOUT` | nejdéle na jeden článek v sekundách (výchozí 600) |

### Ukazatele, které v katalogu nejsou

Když článek měří něco, co pracoviště v katalogu nemá, je to na stránce nálezů dole v části
**Výsledky, které u nás nejsou** (*Přidat k testu*) a v Podrobnostech článku v rámečku
**V článku jsou ukazatele, které v katalogu nejsou**:
název, jednotka, čím se měří, produkt, zda je lepší vyšší nebo nižší
hodnota a věta z článku. Model navíc upozorní, když veličina možná odpovídá
ukazateli, který v katalogu už je (*Možná odpovídá ukazateli …*), aby
nevznikla dvojice; veličinu se stejným názvem jako ukazatel v katalogu
aplikace nenabídne vůbec.

- **Doplnit do katalogu** otevře formulář testu: u nového testu s
  předvyplněným názvem, produktem a řádkem nového ukazatele, u testu, který
  už v katalogu je, s řádkem přidaným na konec. Ukazatel v aplikaci vždy
  patří k testu – proto formulář testu, ne samostatný ukazatel.
- Po uložení testu se článek na nový ukazatel a test **naváže sám**
  a u návrhu se objeví *založeno: …*. Ostatní návrhy se uložením článku
  zahodí (jako ostatní návrhy AI).
- Smí to **správce nebo metodik odpovědný za daný produkt** (stejně jako
  zakládání testů); ostatní u návrhu vidí, kdo ho doplní.
- Zakládejte jen to, co laboratoř měří nebo měřit bude – ukazatel bez
  měření nic nepřinese.

### Pravidla a poznatky z článku

**Pravidlo** dá ve zprávě nález a doporučení, když hodnota sportovce překročí
hranici z článku. **Poznatek** je věta pro sportovce a trenéra – proč na
schopnosti ve sportu záleží a jaký směr tréninku pomáhá. Hranici použijete rychleji přímo mezi
nálezy (*Použít*); část **Pravidla a poznatky z článku** v Podrobnostech článku je pro návrhy, které
AI připraví hromadně a které se schvalují zvlášť, a pro poznatky pro sport.

- **Podklady.** Při *Uložit a zpracovat pomocí AI* vypíše AI z celého textu
  článku (krok 1) i **hranice pro rozhodnutí** (veličina, hranice, co
  překročení znamená, doslovná věta) a **poznatky** (co ve sportu rozhoduje,
  co funguje v tréninku, doslovná věta). Aplikace věty hned ověří proti
  celému textu – na rozdělení slov na konci řádku, interpunkci a velikosti
  písmen nezáleží – a hranici ve větě. Co neprojde, zahodí (počet a důvody
  jsou u podkladů). Podklady se uloží k článku (`Article.ai_podklady`):
  uložením formuláře nezmizí a přenášejí se s katalogem. Nové zpracování jen
  z abstraktu podklady z celého textu nepřepíše.
- **Návrh.** Na stránce článku v části **Pravidla a poznatky z článku** je
  u zařazeného článku tlačítko **Navrhnout pravidla a poznatky** (správce nebo
  metodik s nastavením testů nebo sportů). AI navrhne nejdřív pravidla, pak
  poznatky – z podkladů, takže PDF nemusí být v aplikaci uložené. Průběh i výsledek (kolik návrhů,
  co se zahodilo a proč) jsou na stránce článku. Když AI v celém textu
  hranici ani poznatek nenašla, model se znovu nevolá – z abstraktu by nic
  nového nevzniklo.
- **Co z článku vzniklo:** seznam pravidel (se stavem) a poznatků. Návrh
  pravidla se otevře, schválí s odůvodněním nebo odmítne na stránce pravidla;
  ta má odkaz **Zpět k článku** (zůstane i po schválení a uložení). Stejný
  odkaz má stránka poznatků článku.
- Podrobně v `docs/pravidla.md` a `docs/naroky-sportu.md`.

### Podklady pro MDC a normy

Ve stejném kroku vypíše AI z celého textu i **spolehlivost měření** (ICC,
SEM, MDC, TE, CV, SWC, SD – statistika, číslo, jednotka, na kom se měřilo)
a **referenční hodnoty** (průměr ± SD skupiny sportovců a kdo to byl), vždy
s doslovnou větou. Kontrola je stejná jako u hranic: věta musí v textu stát
a čísla (statistika, průměr i SD) v ní; co neprojde, zahodí s důvodem
(např. *SD 5,1 ve větě není*). Stránka článku je ukáže v podkladech.

Použije je **návrh MDC a normy z literatury** (stránka ukazatele, nebo
*Doplnit návrhy z knihovny* v Hodnocení sportu): článek knihovny dostane
model i se svými podklady – i když nemá abstrakt – a články s podklady jdou
první. Citovat smí jen abstrakt a doslovné věty z článku; souhrnný řádek,
který k podkladům připsala AI, citovat nejde (`citovatelne` v
`apps/catalog/threshold_ai.py`). Viz `docs/hodnoceni-sportu.md`.

### Normy z článku

Hodnoty skupin jsou mezi nálezy – *Použít* z nich udělá normu. Podrobnější formulář (úroveň,
hmotnost, percentily, test) je v Podrobnostech článku v části **Normy z článku** (*Navrhnout normu*).
Hodnoty, které článek ukazuje jen v grafu, odečtete klikáním (*Odečíst hodnoty z grafu*); čekají pak
u článku na *Použít* a jsou označené jako přibližné. Podrobně
v `docs/normy.md` (Normy z článku).

### Zdůvodnění metodiky

Článek může doložit, proč laboratoř test používá a jak ho provádí. Na stránce nálezů je to dole
v části **O metodice testu** (*Uložit k testu*), v Podrobnostech článku v části **Zdůvodnění
metodiky** se třemi otázkami o testu:

- **Proč tento test** – co test měří a proč na tom záleží (platnost,
  souvislost s výkonem nebo se zraněním);
- **Jak se měří** – postup: rozcvičení, poloha, počet pokusů, pauzy, který
  pokus se bere;
- **Jak přesně měří** – opakovatelnost a chyba měření (ICC, SEM…).

Při *Uložit a zpracovat pomocí AI* vypíše AI, co článek o testu dokládá
(proč a jak), s doslovnou větou; aplikace ověří, že věta v textu stojí
a čísla tvrzení v ní. Přesnost vznikne z čísel spolehlivosti se stejnou
větou. Každé místo je předvyplněný návrh: vyberte test (nebo jeden jeho
ukazatel), zkontrolujte větu česky a dejte *Uložit zdůvodnění*. Zapsat jde
i ručně – s větou z článku, kterou aplikace v textu vyhledá (když ji
nenajde, napíše to).

Kdo o testu rozhoduje (správce, metodik odpovědný za produkt), uloží
zdůvodnění rovnou platné. Od ostatních je to návrh: odpovědný metodik ho
schválí na stránce článku nebo u testu (Metodika testování → Další nastavení → Testy → test,
část *Zdůvodnění z článků*) a vidí ho i v *Kdo za co odpovídá*. Platné
zdůvodnění jde vyřadit (a vrátit). U testu jsou platná zdůvodnění po třech
otázkách s odkazem na článek. Do zpráv pro klienty nejde – je to podklad
metodiky. Přenáší se s katalogem (kdo navrhl a rozhodl, je jen celé jméno).
Článek zpracovaný dřív zdůvodnění nemá – zpracujte ho znovu pomocí AI.

Dohledání potřebuje internet. Na offline serveru se údaje vyplní ručně,
nebo články přijdou s katalogem: na počítači s internetem `ulozit-katalog.bat`,
na druhém počítači `nacist-katalog.bat` (na serveru `python manage.py
import_katalog`). Přenášejí se včetně témat a vazeb na pravidla.

## Články ke genetice

Literaturu genových karet nemusíte zadávat ručně: soubor
`katalog/clanky/genetika.json` a příkaz `nacist_clanky` (součást aktualizace)
ji založí jako navržené články se štítkem `genetika`, genem a rsID
a připojí ke zdrojům karet. V seznamu je najdete hledáním podle štítku
(„genetika“, „ACTN3“, „rs1815739“ – štítky jsou u článku jako odkazy) a poznáte
podle značky *karta GEN*. Vazba na kartu se počítá jako téma, takže knihovna
takový článek nehlásí jako nepoužitý. Podrobně v `docs/genetika.md`.

## Články k tenisu (a dalším sportům)

Stejnou cestou přicházejí balíky literatury ke sportům, např.
`katalog/clanky/tenis-1.json` (sborník TS1, první část – 20 prací:
izokinetika ramene, biomechanika a rychlost podání, percepce, notační
analýza). Metadata a abstrakty jsou z PubMedu; u prací, které v PubMedu
nejsou (starší časopisy, disertace), z PDF – bez dohadovaných DOI.

- `nacist_clanky` založí jen články, které v knihovně ještě nejsou, jako
  **navržené** se štítkem `tenis`. Zařadit je musí správce – teprve zařazený
  článek jde vybrat u normy nebo pravidla a dostane ho model.
- Nový článek připojí ke sportu („sporty“ – Tenis), k ukazatelům a testům
  katalogu („metriky“, „testy“ – např. izokinetika rotátorů ramene, rychlost
  podání, CMJ, IMTP), pokud v aplikaci jsou. Sport, který v aplikaci chybí,
  zůstane v textu populace. Existujícímu článku vazby nemění.
- Vazba na ukazatel nebo test z článku dělá kandidáta pro *Navrhnout
  z literatury* u norem a MDC daného ukazatele.
- K tenisovým článkům je připravený i **návrh nároků sportu a poznatků**
  (`katalog/naroky/tenis.json`, 8 schopností a 12 poznatků s doslovnou větou
  z abstraktu). Načte se tlačítkem v *Metodika testování → Další nastavení → Nároky sportu →
  Tenis* jako návrh ke schválení – viz [naroky-sportu.md](naroky-sportu.md).
- Hlavní zjištění a omezení balík nevyplňuje – doplní je kurátor, nebo
  návrh AI v kroku 3 knihovny. PDF článků v repozitáři nejsou (licence); pro
  interní potřebu je jde nahrát u článku ručně.

## Do budoucna

Až bude článků stovky, dá se výběr k tématu doplnit sémantickým
vyhledáváním (embedding model, např. `nomic-embed-text` v LM Studiu).
Pravidla zůstanou stejná: jen zařazené články, jen ověřené shrnutí.
