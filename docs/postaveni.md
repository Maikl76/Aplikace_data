# Postavení hodnoty – podle čeho se rozhoduje

U každé naměřené hodnoty zpráva říká, jestli je to **hodně, nebo málo**
(nad úrovní, na úrovni, pod úrovní). Rozhoduje o tom vždy jen jedna opora,
v tomhle pořadí:

1. **Vlastní data** (interní reference) – sportovci pracoviště ve stejné
   skupině: stejný sport, pohlaví a věk v den měření (podle pravidel sportu
   i úroveň). Použijí se, když je má pracoviště zapnutá a skupina má aspoň
   **minimum sportovců**. Pod 25. percentilem skupiny = pod úrovní, nad 75.
   = nad úrovní.
2. **Norma** – nejkonkrétnější platná norma, která na sportovce a měření sedí
   (podmínky platnosti normy: sport, pohlaví, věk, úroveň, hmotnost v den
   měření, strana, režim, rychlost, test).
3. **Cílové pásmo** – hranice metodika u nároku sportu (Nároky sportu).

Když není ani jedno, zpráva napíše, že postavení posoudit nejde.

Ukazatel bez žádoucího směru (např. hmotnost) posoudí jen cílové pásmo:
vlastní data i norma řeknou „nad“ a „pod“, ne „lépe“ a „hůř“.

## Minimum skupiny

Kolik sportovců musí skupina mít, aby vlastní data rozhodovala, nastavuje
**správce** v *Metodika testování → Interní reference* (minimum pracoviště,
výchozí 8, nejméně 5). Metodik sportu může pro svůj sport minimum jen
zvýšit. Menší skupina se nepoužije a rozhodne norma.

Vlastní data se počítají jen z klíčových ukazatelů a ze sportovců se
souhlasem se sekundárním použitím (správce může přepnout na všechny aktivní
sportovce, pokud to souhlasy pracoviště pokrývají). Vypnutím interních
referencí pracoviště rozhoduje rovnou norma.

## Kde se to projeví

- **Tabulka výsledků ve zprávě** – sloupec *Srovnání*: u vlastních dat pásmo
  P25–P75 a kde hodnota leží („nad P75 · sportovci pracoviště (n = 12)“),
  jinak norma (průměr ± SD, z-skóre, percentily) s číslem zdroje.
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
- Vlastní data v řádku výsledků: `apps/reports/results.py` – `own_data()`;
  zapíná je `NormIndex(own_data=organizace)` (`apps/analytics/services.py`).
- Skupiny a minimum: `apps/analytics/reference.py` (`ReferenceIndex.band_for`).
- Hodnocení sportu: `apps/catalog/chain.py` (`_Context.position`), zkouška:
  `apps/catalog/chain_try.py`.
- Testy: `tests/test_postaveni.py`, `tests/test_naroky_sportu.py`.
