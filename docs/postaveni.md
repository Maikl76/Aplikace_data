# Postavení hodnoty – podle čeho se rozhoduje

U každé naměřené hodnoty zpráva říká, jestli je to **hodně, nebo málo**. Metodik u výsledku
zvolí, s kým se má srovnat, i víc srovnání najednou (`docs/metodika.md`, otázka *Je to hodně,
nebo málo?*), a zpráva **ukáže všechna**, která na klienta sedí – každé jednou větou.

**Rozhoduje** (nad úrovní, na úrovni, pod úrovní – barva, silná stránka, rezerva) vždy jen jedna
opora, první v tomhle pořadí:

1. **Naši sportovci** (vlastní data, interní reference) – sportovci pracoviště ve stejné
   skupině: stejný sport, pohlaví a věk v den měření (podle pravidel sportu
   i úroveň); klienti bez sportu tvoří vlastní skupinu. Použijí se, když je má pracoviště
   zapnutá, metodik je u výsledku nevypnul (`MetricDef.own_data`) a skupina má aspoň
   **minimum sportovců**. Pod 25. percentilem skupiny = pod úrovní, nad 75.
   = nad úrovní.
2. **Norma** – nejkonkrétnější platná norma, která na sportovce a měření sedí
   (podmínky platnosti normy: sport, pohlaví, věk, úroveň, hmotnost v den
   měření, strana, režim, rychlost, test). Hodnoty z literatury a **vlastní hodnoty
   laboratoře** (`Norm.lab_value`) mohou pro jednu skupinu platit vedle sebe; jsou-li stejně
   konkrétní, rozhoduje norma z literatury.
3. **Cílové pásmo** – hranice metodika u nároku sportu (Nároky sportu).

Když není ani jedno, zpráva napíše, že postavení posoudit nejde.

Ukazatel bez žádoucího směru (např. hmotnost) posoudí jen cílové pásmo:
vlastní data i norma řeknou „nad“ a „pod“, ne „lépe“ a „hůř“.

## Minimum skupiny

Kolik sportovců musí skupina mít, aby vlastní data rozhodovala, nastavuje
**správce** v *Metodika testování → Další nastavení → Interní reference* (minimum pracoviště,
výchozí 8, nejméně 5). Metodik sportu může pro svůj sport minimum jen
zvýšit. Menší skupina se nepoužije a rozhodne norma.

Vlastní data se počítají jen z klíčových ukazatelů a ze sportovců se
souhlasem se sekundárním použitím (správce může přepnout na všechny aktivní
sportovce, pokud to souhlasy pracoviště pokrývají). Vypnutím interních
referencí pracoviště rozhoduje rovnou norma.

## Kde se to projeví

- **Věty u hlavního výsledku** – jedna za každé srovnání: „Mezi našimi sportovci nad běžným
  rozmezím…“, „V běžném rozmezí pro ženy 18–30 let (28,2–34,2 cm).“, „Podle hodnot naší
  laboratoře…“. Běžné rozmezí = prostřední polovina skupiny (25.–75. percentil).
- **Tabulka výsledků ve zprávě** – sloupec *Srovnání* se všemi srovnáními: u vlastních dat pásmo
  P25–P75 a kde hodnota leží („nad P75 · sportovci pracoviště (n = 12)“), u normy průměr ± SD,
  z-skóre a percentily s číslem zdroje. V tomhle pořadí i rozhodují.
- **Co to znamená pro váš sport** – postavení ukazatelů a z nich silné
  stránky, rezervy a priority; u ukazatele je, proti čemu se srovnává.
- **Podklady pro AI** – u klíčového ukazatele `postaveni_podle` (vlastní data,
  nebo norma) a srovnání s vlastními daty; model o něm píše jako o srovnání
  se sportovci laboratoře, ne jako o normě.
- **Hodnocení sportu** – sloupec Postavení ukazuje první oporu, která platí,
  a „jinak …“ pro sportovce, na které nesedí (vlastní data nebo norma jen pro
  část skupin).
- **Zkouška na hodnotě** – „rozhodlo: vlastní data / norma / cílové pásmo“.
  Vlastní data jen v laboratoři: na vnějším vchodu se měření sportovců
  nečtou, rozhoduje norma.

Vydaná zpráva se nemění: postavení zůstává tak, jak bylo při vydání.

## Pro vývojáře

- Pořadí: `apps/reports/sport_profile.py` – `judge(row, indicator)`.
- Všechna srovnání v řádku výsledků: `apps/reports/results.py` – `compare()` (seznam
  `comparisons`), věty `apps/reports/sentences.py`.
- Vlastní data v řádku výsledků: `apps/reports/results.py` – `own_data()`;
  zapíná je `NormIndex(own_data=organizace)` (`apps/analytics/services.py`).
- Skupiny a minimum: `apps/analytics/reference.py` (`ReferenceIndex.band_for`).
- Hodnocení sportu: `apps/catalog/chain.py` (`_Context.position`), zkouška:
  `apps/catalog/chain_try.py`.
- Testy: `tests/test_zprava_vety.py`, `tests/test_postaveni.py`, `tests/test_naroky_sportu.py`.
