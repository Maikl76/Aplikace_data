# Metodika testování

Metodika má jediný cíl: **aby zpráva o naměřeném čísle klientovi něco řekla.** Proto má jen tři
místa a na každé stránce jedno hlavní tlačítko, které vede dál.

| Místo | K čemu je |
|---|---|
| **Produkty** (`/sporty/produkty/`) | co laboratoř klientovi nabízí; tady se nastaví všechno, co zpráva potřebuje |
| **Články** (`/clanky/`) | nahrát studii a vybrat, co z ní zprávy použijí (`docs/clanky.md`) |
| **Další nastavení** (`/nastaveni/metodika/`) | testy, dotazníky, jak zpráva vypadá, sporty, všechny hodnoty na jednom místě i s historií; pro běžnou přípravu produktu tam není potřeba chodit |

Sport je jen **upřesnění**: odpovědi platí pro všechny klienty a jen tam, kde má mít sport jinou
hodnotu (norma pro tenis), se zapíše zvlášť v Dalším nastavení.

## Produkt ve třech krocích

Seznam produktů říká, jak daleko který je (*připraveno*, *zpráva umí 3 z 8 vět*, *bez testů*).
Tlačítko u produktu (*Začít*, *Pokračovat*, *Otevřít*) vede přesně tam, kde se skončilo.

1. **Pro klienta** – název, co klient absolvuje a co dostane. Těmito větami začíná zpráva.
2. **Testy** – zaškrtnout, které testy se v produktu měří. Každý test má **hlavní výsledek**
   (klíčový ukazatel, `ProtocolMetric.is_primary`) – číslo, které zpráva klientovi vysvětlí. Když
   ho test nemá, stránka se zeptá, který to je. Test, který v seznamu chybí, se odsud založí a po
   uložení se aplikace vrátí k produktu.
3. **Co zpráva řekne** – u každého hlavního výsledku čtyři otázky.

Kdo za produkt odpovídá, volitelný modul, vzhled zprávy, pořadí a smazání jsou sbalené v *Dalších
možnostech produktu* (`docs/produkty.md`).

## Čtyři otázky u výsledku

Stránka výsledku (`/sporty/vysledky/<pk>/?otazka=…&produkt=…`): jedna otázka na obrazovku, vedle
ní ukázka zprávy. Každá odpověď je ve zprávě **jedna věta**.

| Otázka | Co se vybírá | Kam se uloží | Co řekne zpráva |
|---|---|---|---|
| **Co to číslo znamená?** | jedna věta pro klienta; u známých ukazatelů je návrh | `MetricDef.athlete_text` | „Jak vysoko vyskočíte z místa.“ |
| **Je to hodně, nebo málo?** | s kým srovnat – **i víc najednou**: hodnoty z článků, vlastní hodnoty laboratoře, naši klienti | normy (`Norm`, vlastní hodnoty `lab_value`), `MetricDef.own_data` | „V běžném rozmezí pro ženy 18–30 let (28,2–34,2 cm).“ |
| **Je změna skutečná?** | chyba měření: z článku, z našich opakovaných měření, nebo zapsaná | MDC (`ChangeThreshold`, `MetricDef.mdc`) | „Skutečné zhoršení o 3,5 cm (víc než chyba měření 2,6 cm).“ |
| **Kdy má zpráva upozornit a co doporučit?** | věta „Když je … menší než …, napiš upozornění a doporuč …“, i víc upozornění, nebo vědomě *Bez upozornění* | pravidlo (`Rule`), `MetricDef.no_alert` | nález a doporučení |

- **Použít a dál** odpověď uloží a otevře další nezodpovězenou otázku, po poslední další výsledek
  produktu a nakonec produkt. **Přeskočit** jde jen dál a k přeskočené otázce netahá zpátky –
  zpráva se vydá i bez ní, jen tu větu nemá.
- **Ukázka zprávy** se mění při psaní: odpověď se zkusí uložit, přečte se, co by řekla zpráva,
  a databáze se vrátí zpět – nic se neuloží. Věty skládají tytéž funkce jako zpráva, takže metodik
  vidí přesně to, co klient dostane. Klient v ukázce je smyšlený; vybere se tak, aby na něj zvolené
  hodnoty platily, a hodnota tak, aby bylo vidět i upozornění.
- **Víc srovnání najednou:** co je zaškrtnuté, to platí; odškrtnuté přestane platit a zůstane
  v historii. Pro **stejnou skupinu** (pohlaví, věk, sport, úroveň…) platí z článků jen jedny
  hodnoty; vedle nich mohou platit jedny vlastní hodnoty laboratoře. Zpráva ukáže všechna
  srovnání, která na klienta sedí; o postavení rozhoduje první v pořadí (`docs/postaveni.md`).
- **Horší než běžné rozmezí:** místo čísla jde v poslední otázce zvolit horší čtvrtinu srovnávací
  skupiny. Potřebuje hodnoty s průměrem a rozptylem; když se odškrtnou, aplikace na to upozorní.
- Kde se MDC nepoužívá (je vypnuté, nebo platí jen pro jiné sporty a produkty – `docs/moduly.md`),
  na změnu se neptá a otázky jsou tři.

Odpovědi jsou obyčejné záznamy, které zpráva používala vždycky (popis, norma, MDC, pravidlo). Proto
jsou vidět i v Dalším nastavení a mají tam historii: kdo, kdy a proč co změnil.

## Kdo rozhoduje

- **Metodik odpovědný za produkt** (nastavení testů a produkt v rozsahu účtu) rozhoduje o svých
  výsledcích **sám, jedním kliknutím**. Aplikace si u záznamu pamatuje kdo, kdy a podle čeho.
- **Metodik sportu** upřesní hodnotu jen pro svůj sport.
- Ostatní odpovědi čtou a hodnotu mohou **navrhnout** (u článku *Použít*, v Normách, MDC
  a Pravidlech *Uložit jako návrh*); platit začne, až ji odpovědný metodik použije.
- Za produkt bez odpovědného rozhoduje jen správce (`docs/odpovednosti.md`).

## Ve zprávě

Blok *Výsledky testů* začíná u každého testu hlavním výsledkem ve větách: co číslo znamená, všechna
srovnání, změna. Pod tím je tabulka s čísly a zdroji. Volba *Výsledky ve větách* jde ve skladbě
zprávy vypnout. Lékař větu pro klienta nedostane, srovnání a změnu ano. V portálu jsou tytéž věty na
kartě výsledku.

**Běžné rozmezí** je prostřední polovina srovnávací skupiny (25.–75. percentil). U ukazatelů, kde je
nižší hodnota lepší (časy), zpráva píše „lepší“ a „horší než běžné rozmezí“.

Bez určené chyby měření zpráva netvrdí ani zlepšení, ani že se výsledek nezměnil – napíše, o kolik
se liší, a že skutečnou změnu zatím nejde posoudit.

## Pro vývojáře

- Otázky a co je zodpovězené: `apps/catalog/answers.py` – jedna pravda pro seznam produktů, stránku
  produktu, Kdo za co odpovídá i Asistentku. Počítají se testy, které pracoviště
  opravdu měří: v produktech a v balíčcích sportů (`steps.tests_in_use`).
- Stránka výsledku: `apps/catalog/result_views.py`, nabídka a uložení `result_setup.py`, ukázka
  `result_preview.py`; šablony `templates/catalog/result.html`, `_result_preview.html`,
  `otazky/*.html`.
- Stránka produktu: `apps/catalog/product_views.py`; Další nastavení: `more_views.py`; tři záložky:
  `templates/catalog/_tabs.html`.
- Věty ve zprávě: `apps/reports/sentences.py`, srovnání `apps/reports/results.py` (`compare`).
- Upozornění jednou větou: `apps/rules/simple.py`, kdo pravidlo smí změnit: `apps/rules/rights.py`.
- Nálezy z článků: `apps/evidence/findings.py` (`docs/clanky.md`).
- Testy: `tests/test_metodika_vysledek.py`, `tests/test_metodika_produkt.py`,
  `tests/test_clanky_nalezy.py`, `tests/test_zprava_vety.py`.
