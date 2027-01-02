# Metodika testování

Metodika má jediný cíl: **aby zpráva o naměřeném čísle klientovi něco řekla.** Má čtyři místa
a na každé stránce jedno hlavní tlačítko, které vede dál.

| Místo | K čemu je |
|---|---|
| **Produkty** (`/sporty/produkty/`) | co laboratoř klientovi nabízí; tady se nastaví všechno, co zpráva potřebuje |
| **Sporty** (`/sporty/`) | co má sport jinak než ostatní; nic z toho není povinné |
| **Články** (`/clanky/`) | nahrát studii a vybrat, co z ní zprávy použijí (`docs/clanky.md`) |
| **Další nastavení** (`/nastaveni/metodika/`) | co se mění jen občas: testy, přístroje, dotazníky, jak zpráva vypadá, srovnání s našimi klienty, složitější upozornění |

V seznamu produktů i sportů je u každého řádku, kdo za něj odpovídá a jak daleko je
(`docs/odpovednosti.md`).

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
- **Věta pro trenéra a jak probíhá test** jsou u první otázky v rozbalení. Větu umí navrhnout
  jazykový model; uloží se, až ji metodik použije. Když text mezitím změnil kolega, aplikace ho
  starší verzí nepřepíše a napíše, jak zní teď.

Odpovědi jsou obyčejné záznamy, které zpráva používala vždycky (popis, norma, MDC, pravidlo). Mají
historii – kdo, kdy a proč co změnil – pod odkazem **Podrobnosti a historie** u otázky. Tam se
zapisují i hodnoty pro skupiny (ženy 15–19 let, levá strana) a návrhy z literatury.

### Pro koho

Nad otázkami 2–4 je volba **Pro koho: Všichni / sport**. Odpověď *Všichni* platí pro každého
klienta. Odpověď pro sport platí jen jeho klientům a ostatním se nic nezmění:

- nabídka i ukázka zprávy ukazují hodnoty toho, kdo je vybraný;
- **zpátky ke společné hodnotě:** u srovnání odškrtnout všechno, u chyby měření vybrat
  *Společná hodnota*, upozornění sportu zrušit;
- společné upozornění je u sportu jen ke čtení – platí i ostatním, mění se u *Všichni*;
- věta pro klienta je jedna pro všechny a *Bez upozornění* také;
- v nabídce jsou jen sporty z rozsahu účtu; první jsou ty, které u výsledku něco vlastního mají.

Vedlejší výsledky testu (ne hlavní) mají tytéž otázky, odkaz je u testu (*Testy → test → Co zpráva
řekne o výsledcích testu*).

## Sport ve čtyřech krocích

Stránka sportu (`/sporty/<pk>/?krok=1`) má stejnou podobu jako výsledek: nahoře kroky, vlevo jeden
krok, vpravo ukázka zprávy pro smyšleného klienta toho sportu.

1. **Které testy** – balíček, který se klientovi při testování zaškrtne sám (`docs/balicky.md`).
2. **Na čem záleží** – schopnosti, které ve sportu rozhodují, a čím se měří
   (`docs/naroky-sportu.md`).
3. **Jiné hodnoty než ostatní** – výsledky, které se ve sportu měří. U každého je, co má sport
   vlastní a co zpráva neřekne; kliknutí otevře otázku rovnou *Pro koho: sport* a po uložení se jde
   na další. Chybět může jen srovnání a chyba měření: věta pro klienta je společná a upozornění
   u výsledku mít nemusí každý.
4. **Co pomáhá v tréninku** – poznatky z článků ke schopnostem; návrhy jdou schválit přímo tady.

Seznam sportů říká *hotovo*, *hotové 3 ze 4 kroků* nebo *zatím nic*. Kroky částí, které sport
nepoužívá (`docs/moduly.md`), na stránce nejsou a dole je napsáno proč. V *Dalších možnostech
sportu* je druh, začátek sezóny, smazání a podrobná kontrola **Hodnocení sportu**
(`docs/hodnoceni-sportu.md`).

## Dřívější stránky

Stránky Normy, MDC, Popisy pro klienta, Kdo za co odpovídá a Nároky sportu zanikly. Jejich adresy
fungují dál: se sportem (`?pro=`) vedou na jeho stránku, jinak na produkty nebo sporty. Hodnoty,
zdroje i historie zůstaly.

## Kdo rozhoduje

- **Metodik odpovědný za produkt** (nastavení testů a produkt v rozsahu účtu) rozhoduje o svých
  výsledcích **sám, jedním kliknutím**. Aplikace si u záznamu pamatuje kdo, kdy a podle čeho.
- **Metodik sportu** rozhoduje o odpovědích jen pro svůj sport (Pro koho) a o jeho testech, nárocích
  a poznatcích.
- Ostatní odpovědi čtou a hodnotu mohou **navrhnout** (u článku *Použít*, v Podrobnostech a historii
  *Uložit jako návrh*); platit začne, až ji odpovědný metodik použije. Čekající návrh je vidět
  v seznamu produktů nebo sportů (*čeká návrh*).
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
  produktu i sportu, Přehled a Asistentku. `Answers.state(metric, sport)` počítá pro sport odpovědi
  společné i jeho vlastní. Počítají se testy, které pracoviště opravdu měří: v produktech
  a v balíčcích sportů (`steps.tests_in_use`). Odkaz na otázku skládá `answers.result_url`.
- Stránka výsledku: `apps/catalog/result_views.py` (`Place` drží, pro koho se odpovídá a odkud se
  přišlo), nabídka a uložení `result_setup.py` (`sport=None` = pro všechny), ukázka
  `result_preview.py`; šablony `templates/catalog/result.html`, `_result_preview.html`,
  `otazky/*.html`.
- Sport: stav kroků `apps/catalog/sport_state.py` (pro dvacet sportů stejně dotazů jako pro jeden),
  stránka `sport_views.py`, ukázka `sport_preview.py`; šablony `templates/catalog/sport.html`,
  `_sport_*.html`. Ukládají pohledy částí: `battery_views.py`, `demand_views.py`, `result_views.py`,
  `evidence/insight_views.py`.
- Stránka produktu: `apps/catalog/product_views.py`; Další nastavení: `more_views.py`; záložky:
  `templates/catalog/_tabs.html`. Přístroje a *Jak zpráva vypadá* patří dvěma sekcím; která lišta
  a cesta zpět se ukáže, drží `core/context_processors.section` podle toho, odkud se přišlo.
- Věty ve zprávě: `apps/reports/sentences.py`, srovnání `apps/reports/results.py` (`compare`).
- Upozornění jednou větou: `apps/rules/simple.py`, kdo pravidlo smí změnit: `apps/rules/rights.py`.
- Nálezy z článků: `apps/evidence/findings.py` (`docs/clanky.md`).
- Testy: `tests/test_metodika_vysledek.py`, `tests/test_metodika_produkt.py`,
  `tests/test_sport_stranka.py`, `tests/test_popisy_pro_klienta.py`, `tests/test_clanky_nalezy.py`,
  `tests/test_zprava_vety.py`.
