# Interní referenční hodnoty laboratoře

Normy se zdrojem (`docs/normy.md`) jsou citovatelné srovnání: průměr ± SD
nebo percentily z literatury, zpráva proti nim staví výsledek. Pro spoustu
ukazatelů ale norma pro daný sport, pohlaví a věk neexistuje. Laboratoř
má přitom vlastní měření stovek klientů – a právě z nich vznikají
**interní referenční hodnoty**: pásmo P25–P75 a medián pro skupinu
klientů stejného sportu, pohlaví a věku (podle pravidel sportu i úrovně).

Nemá zdroj a nejde citovat jako norma z literatury, ale **o postavení hodnoty
rozhoduje jako první** (docs/postaveni.md): vlastní data → norma → cílové
pásmo metodika. Ve zprávě se proto ukáže sama – v tabulce výsledků (sloupec
*Srovnání*) i v části *Co to znamená pro váš sport* – kdykoli má skupina
klienta aspoň minimum klientů; jinak rozhodne norma. V laboratoři ji
vidíte i na kartě klienta a v týmovém přehledu.

Metodik je zapíná u každého výsledku zvlášť: v otázce **Je to hodně, nebo málo?** zaškrtne *Naši
klienti* (`docs/metodika.md`, `MetricDef.own_data`). Prázdná hodnota (dosud nerozhodnuto) znamená
ukazovat jako dřív, *ne* je u výsledku vypne. Stránka výsledku řekne, kolik lidí už skupina má.

## Co se počítá

- **Hodnota klienta** = hodnota dne z jeho *posledního* měření
  ukazatele (průměr nebo nejlepší pokus podle ukazatele, platné pokusy,
  hlavní provedení – stejně jako v grafech). Každý klient vstupuje
  jednou, ať byl měřen jednou nebo desetkrát.
- **Skupina** = sport × pohlaví × věkové pásmo (× úroveň, když ji pravidla
  sportu rozlišují). Klienti bez sportu (testovaní jen podle produktu) mají vlastní skupinu
  „bez sportu“ a s hráči jednotlivých sportů se nesrovnávají. Klienti s pohlavím
  „jiné / neuvedeno“ do skupin nevstupují a pásmo u nich nevidíte.
- **Věk v den měření** – u klientů ve skupině i u klienta, jehož hodnotu
  srovnáváme: výsledek naměřený v 17 letech se srovnává se sedmnáctiletými,
  i když je klienti dnes 18 (stejně jako normy). Věk se bere z data
  narození (identita), jinak z roku narození; pravidla sportu mohou počítat
  věk podle ročníku.
- **Pásmo** = 25. a 75. percentil, medián jako čára. Žádný průměr ± SD:
  u malých skupin jsou percentily odolnější vůči jedné odlehlé hodnotě.
- **Minimum**: skupina se použije až od počtu klientů daného pravidly
  (minimum pracoviště, výchozí 8, nejméně 5; sport smí jen víc). Menší
  skupina se podle pravidel sloučí (viz níže), jinak se pásmo neukáže.
- Jen **klíčové ukazatele** (ty, které jdou na kartu a do týmového
  přehledu), každá kombinace strany, režimu a rychlosti zvlášť.

## Pravidla skupin – obecná a pro sport

Jak se skupiny tvoří, určují **pravidla skupin**. Obecná pravidla pracoviště
platí pro každý sport, který nemá vlastní; **vlastní pravidla sportu** platí
celá (nedědí se po položkách). Pásmo sportu se počítá jen z klientů toho
sportu, takže pravidla atletiky se tenisu nedotknou.

| Volba | Výchozí | Co dělá |
|---|---|---|
| Věková pásma – hranice | 15, 18, 24, 35 | Věk, kterým začíná další pásmo: do 14, 15–17, 18–23, 24–34, 35+. Pro mládež třeba 10, 12, 14, 16, 18. Prázdné = věk se nerozlišuje. |
| Věk | přesný věk v den měření | nebo **podle ročníku** (rok měření − rok narození), jako kategorie ve sportu |
| Když má věková skupina málo klientů | dospělí se sloučí, mládež bez pásma | viz níže |
| Rozlišovat úroveň klienta | ne | rekreační / trénovaný / národní / mezinárodní – skupiny budou menší |
| Nejstarší započítaná hodnota | bez omezení | klient s posledním měřením starším než N let do výpočtu nevstupuje a tak stará hodnota se nesrovnává (třeba po výměně přístroje) |
| Nejméně klientů ve skupině | minimum pracoviště | jen u sportu a jen vyšší |
| Ukazovat u klientů sportu | ano | jen u sportu; vypnuto = sport pásmo nemá |

**Malá skupina.** Mládež do 18 let se s dospělými ve výchozím nastavení
nemíchá – šestnáctiletý klient by vedle dospělých vyšel skoro vždy
„pod P25“. Volby:

- *dospělé sloučit do skupiny „dospělí“, mládeži do 18 let pásmo neukázat*
  (výchozí),
- *dospělé sloučit do „dospělí“, mládež do „mládež do 18 let“*,
- *sloučit všechny věky dohromady* (mládež i dospělé – dřívější chování),
- *pásmo neukázat*.

Sloučená skupina, která by měla tytéž klienty jako pásmo samo (pásmo
„18 a více let“ a skupina „dospělí“), se nepočítá dvakrát. Když mezi
hranicemi není 18, stránka upozorní, že některé pásmo míchá mládež
s dospělými.

**Náhled skupin** spočítá kroky a tabulku skupin s pravidly z formuláře bez
uložení – metodik hned vidí, kolik skupin má po zúžení pásem nebo rozlišení
úrovně dost klientů. *Vrátit na obecná pravidla* vlastní pravidla sportu
smaže.

## Kdo co nastavuje

*Metodika testování → Další nastavení → Interní reference*, výběr **Pro koho** jako u MDC a norem
(metodik s výběrem sportů vidí jen své sporty):

- **Správce – pracoviště:** zapnutí pro celé pracoviště, z koho se reference
  počítají (souhlasy) a minimum skupiny pracoviště (5–100). Souhlasy jsou
  právní otázka použití dat všech klientů; minimum chrání soukromí – z P25,
  mediánu a P75 skupiny o 2–3 klientech jdou dopočítat hodnoty jednotlivců.
- **Správce – obecná pravidla skupin.**
- **Metodik sportu – pravidla svého sportu** (sport v rozsahu účtu
  a oprávnění *nastavení sportů*); správce smí také. Ostatní stránku jen čtou.

Změny jsou v auditu; u pravidel je vidět, kdy a kdo je naposledy upravil.

## Souhlasy – z koho se počítá

- **jen klienti s platným souhlasem s výzkumem** (výchozí, bezpečnější
  volba) – rozsah souhlasu *Sekundární použití pro výzkum (anonymizovaně)*,
  odvolaný nebo prošlý souhlas klienta z výpočtu vyřadí;
- **všichni aktivní klienti pracoviště** – zapněte jen tehdy, když
  souhlas s testováním vašeho pracoviště interní srovnání výslovně
  pokrývá. Za volbu ručí správce; je v auditu.

Kroky na stránce ukazují, kolik klientů (vybraného sportu) do výpočtu
vstupuje, jaká pravidla platí a kolik skupin má dost klientů.

## Tabulka skupin

Jen sporty z rozsahu účtu (ve vybraném sportu jen ten). U skupin pod
minimem jsou **jen počty klientů**, bez P25, mediánu a P75 – skupina se
stejně nepoužívá a z jejích čísel by šly dopočítat hodnoty jednotlivců.
Sloučené skupiny (dospělí, mládež, všechny věky) jsou kurzívou a ukážou se,
jen když se na ně opravdu padá – věková skupina některého klienta nemá
dost klientů.

## Kde se pásmo ukáže

- **Karta klienta (laboratoř)**: v dlaždici klíčového ukazatele řádek
  s odznakem *interní* – pásmo, medián, skupina, počet klientů a kde
  v pásmu poslední hodnota leží (*nad P75* zeleně u ukazatele, kde je
  vyšší lepší; *pod P25* oranžově; u ukazatelů bez „lepší–horší“ modře).
  V grafu vývoje šedé pásmo s tečkovaným mediánem – jen když pro klienta
  **není norma s průměrem ± SD**: ta se v grafu kreslí jako pásmo a má
  přednost (dvě pásma přes sebe by nešla číst). Norma jen s percentily
  se v grafu nekreslí, interní pásmo tam proto zůstane.
- **Týmový přehled**: řádek *interní* v patičce s pásmem nejčastější
  skupiny týmu a v popisku každé buňky, kde v pásmu klient leží (pásmo
  podle věku v den, kdy byla hodnota naměřena). Barvy buněk dál patří
  srovnání s týmem (z-skóre).
- **Zpráva a portál u hlavního výsledku**: věta „Mezi našimi klienty … (Florbal, ženy,
  18–23 let; 22,0–26,0 cm, n = 12).“ a sloupec *Srovnání* – když má skupina dost klientů
  a metodik je u výsledku nevypnul. Skupina je souhrn, nikdy jednotlivci.
- **Ve zprávě na výslovnou volbu metodika** (části zprávy nebo *Jak zpráva vypadá*):
  část *Postavení ve skupině* (souhrn skupiny, nikdy jednotlivci), profil
  klienta se srovnáním „se skupinou“ a u části *Co to znamená pro váš
  sport* volba „srovnat s klienty pracoviště“ – ta se použije jen
  u ukazatele, který nemá cílové pásmo ani normu (viz
  [naroky-sportu.md](naroky-sportu.md)). Skupina pod minimem pracoviště se
  nepoužije nikde.
- **Nikde jinde**: souhrny za období ani exporty interní reference nedostanou.
  Spočítaná pásma se ani nepřenášejí s katalogem – s ním
  jdou jen volby pracoviště (zapnuto, z koho, minimum) a pravidla skupin
  (obecná i sportů, podle kódu sportu).

## Pro programátora

- Pravidla: `apps/catalog/models.py` – `ReferenceRule` (organizace, sport
  nebo prázdné = obecná; `bands()`, `band_of(age)`, `age_of(subject, day)`,
  `effective_min(org)`), konstanty `REFERENCE_MIN_FLOOR` (5), `ADULT_AGE` (18),
  `DEFAULT_AGE_BOUNDS`. Migrace `0022_interni_reference_pravidla` zvedne
  uložené minimum pracoviště pod 5 na 5.
- Výpočet: `apps/analytics/reference.py` – `ReferenceIndex(organization,
  override=, only=)` spočítá všechny skupiny jedním dotazem (`only` = jen vybrané ukazatele –
  stránka výsledku); `largest(metric)` nejpočetnější skupina; `rule_for(sport_id)`,
  `pool_keys(rule, age)` (pásmo a sloučená skupina), `band_for(subject, metric,
  qualifiers, day=)`, `representative(subjects)` (patička týmového přehledu),
  `overview(sport_ids)`, `summary(sport_ids)`, `rules_text`, `reference_steps`.
  `Band.position(value)` dává slovní polohu a stupeň.
- Použití: graf `charts.trend_chart(..., band=)`, dlaždice
  `overview.kpi_tiles(..., reference=)`, týmový přehled
  `team.team_table(..., reference=)` – index dostávají jen pohledy
  laboratoře (`subject_detail`, `team`); zpráva ho má přes `NormIndex(own_data=organizace)`.
- Stránka: `apps/analytics/reference_views.py` (`may_set_rules`, `parse_rule`,
  akce `pracoviste` / `nahled` / `ulozit` / `obecna`), šablona
  `templates/catalog/reference.html`. Zápis na adresu hlídá middleware
  (nastavení sportů), o pracovišti a obecných pravidlech rozhoduje pohled
  (jen správce).
- Nastavení pracoviště: `Organization.reference_enabled`,
  `reference_min_subjects`, `reference_source`. Přenos: klíč
  `interni_reference` v `apps/catalog/transfer.py`.
- Testy: `tests/test_reference.py`, `tests/test_reference_pravidla.py`.
