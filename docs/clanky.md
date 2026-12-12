# Vědecké články ve zprávách

Knihovna článků je v aplikaci v menu **Články** (spravuje ji
správce; ostatní ji vidí jen ke čtení). Do zprávy ani k jazykovému modelu
se nedostane nic, co člověk nezařadil.

## Jak se článek dostane do zprávy

| Cesta | Kdy | Ve zprávě |
|---|---|---|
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

Nad seznamem článků je panel filtrů:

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

1. **Přidat článek** → vložte DOI, PMID nebo odkaz na PubMed / doi.org →
   **Doplnit údaje**. Název, autoři, časopis, rok, abstrakt a návrh úrovně
   evidence (podle typu publikace) se stáhnou z PubMedu; článek, který
   v PubMedu není, se dohledá v Crossrefu. Odchází jen DOI/PMID.
2. Doplňte **hlavní zjištění**, **omezení** a **populaci**.
3. V části **Kdy se článek použije** zaškrtněte ukazatele a testy (témata),
   případně pravidla – nebo je nechte navrhnout AI (níže).
4. Uložte a v seznamu **Zařaďte**. Zařazený článek bez hlavního zjištění
   aplikace ohlásí – model by znal jen jeho název.

### Návrh pomocí AI

V kroku *Co z článku dostane jazykový model* je **Navrhnout pomocí AI**.
Lokální model navrhne hlavní zjištění, omezení, úroveň evidence a populaci
(sport, pohlaví, věk, úroveň, velikost vzorku).

- **Z čeho:** z nahraného PDF (celý text včetně kapitoly o omezeních –
  nejlepší výsledek), jinak z PDF uloženého u článku, jinak z abstraktu.
  Text z PDF vytáhne aplikace sama, bez internetu; seznam literatury
  modelu neposílá. Sken bez textové vrstvy přečíst nejde.
- **Uložení PDF** je volitelné (zaškrtávátko) a jen pro interní potřebu –
  licence článků sdílení často nedovolují. Uložené PDF otevře jen
  přihlášený uživatel; s katalogem se nepřenáší.
- **Model** jde vybrat (jako u zpráv). Článek má podle délky 7–20 tisíc
  tokenů (bez literatury, poděkování, financování a střetu zájmů, které se
  modelu neposílají) – v LM Studiu nastavte Context Length aspoň 24576,
  u dlouhých článků (MDPI, Frontiers) 32768. Když se článek nevejde,
  aplikace napíše, kolik tokenů má a na kolik kontext zvýšit. Zaškrtnutím
  *jen z abstraktu* jde návrh udělat i s menším kontextem (bez omezení
  z textu článku). Návrh se píše na pozadí, stránka
  se po dopsání obnoví sama.
- **Návrh platí až po uložení.** Do té doby je jen předvyplněný ve
  formuláři a zprávy pracují s původním textem. *Zahodit návrh* vrátí
  původní text.
- **Kontrola čísel:** čísla v návrhu, která v textu článku nejsou (ani
  číslicemi, ani anglicky slovy), aplikace vypíše k ověření.
- Věk od–do model vyplní jen tehdy, když ho článek uvádí jako rozpětí;
  u průměru ± SD ho nechá prázdný.

### Návrh ukazatelů, testů a pravidel pomocí AI

V kroku *Kdy se článek použije* je **Uložit a navrhnout ukazatele, testy
a pravidla** (`apps/evidence/ai_draft.py`, `write_topics`).

- **Model dostane** název článku, hlavní zjištění a abstrakt (když chybějí
  oba, celý text z PDF) a **katalog pracoviště**: aktivní ukazatele (s testy,
  ve kterých se měří), testy (s přístrojem) a pravidla (s podmínkou slovy,
  u vypnutých poznámka). Vybírat smí jen z něj; vlastní testy jiného
  pracoviště nedostane.
- **Odpověď:** pro každou položku kód a jednou větou proč (co studie měřila
  nebo z čeho vyvozuje závěr). Kódy, které v katalogu nejsou, aplikace
  vynechá a vypíše.
- **Ve formuláři** jsou navržené položky zaškrtnuté **k dosavadnímu výběru**
  (nic se neodškrtne) a označené značkou *AI* s důvodem; nad seznamy je
  přehled návrhu. **Platí až po uložení**, *Zahodit návrh* ho zruší.
- Běží na pozadí jako návrh hlavního zjištění (jeden návrh u článku naráz).
  Uložením formuláře se případný předchozí návrh z kroku 3 bere jako
  zkontrolovaný. Text návrhu z kroku 3 se tím nepřepíše – návrh témat mění
  jen zaškrtnutí v kroku 5.

### Nová pravidla z článku (AI)

U zařazeného článku je pod formulářem **Nová pravidla z článku**: model
z celého textu (uložené PDF, jinak abstrakt) navrhne pravidla s doslovnou
větou, ve které stojí práh. Návrhy čekají na stránce Pravidla v části
*Návrhy AI*, dokud je metodik sportu nebo správce neschválí, neupraví nebo
neodmítne. Podrobně v `docs/pravidla.md`.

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
  z abstraktu). Načte se tlačítkem v *Metodika testování → Nároky sportu →
  Tenis* jako návrh ke schválení – viz [naroky-sportu.md](naroky-sportu.md).
- Hlavní zjištění a omezení balík nevyplňuje – doplní je kurátor, nebo
  návrh AI v kroku 3 knihovny. PDF článků v repozitáři nejsou (licence); pro
  interní potřebu je jde nahrát u článku ručně.

## Do budoucna

Až bude článků stovky, dá se výběr k tématu doplnit sémantickým
vyhledáváním (embedding model, např. `nomic-embed-text` v LM Studiu).
Pravidla zůstanou stejná: jen zařazené články, jen ověřené shrnutí.
