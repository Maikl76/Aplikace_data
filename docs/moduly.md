# Co aplikace ukazuje

Části Metodiky testování, které pracoviště nepoužívá, jde vypnout – aplikace je pak
jednodušší. Nastavuje správce: **Nastavení → Pracoviště**
(jen v laboratoři), část *Co aplikace dělá a ukazuje*. Po aktualizaci je vše zapnuté jako dřív.

| Část | Co vypnutí udělá |
|---|---|
| Hodnocení sportu | Z Dalšího nastavení zmizí Hodnocení sportu (co ve sportu chybí, aby zpráva hodnotila). Odkazy, které na něj vedly, vedou na Normy. |
| MDC a SWC | U výsledků zmizí otázka *Je změna skutečná?* a z Dalšího nastavení MDC. Zprávy, karta klienta, týmový přehled i postava u změny napíšou jen, o kolik se hodnota změnila (vyšší, nižší) – bez posouzení, zda je změna skutečná, a bez vět o chybě měření. |
| Nároky sportu | Z Dalšího nastavení zmizí Nároky sportu a Poznatky z článků a ze zpráv část „Co to znamená pro váš sport“. |
| Sporty a balíčky | Zmizí skládání testů pro sporty a krok Sporty; testovací den se nepředvyplní podle balíčku. Sport u klienta zůstane – podle něj platí normy a interní reference; seznam sportů je v Dalším nastavení (Sporty). |

Vypnutá část zmizí také z otázek u výsledku, z **Kdo za co odpovídá**, z rad a průvodců
asistentky a z nápovědy (kapitoly i časté otázky). Její stránky se neotevřou – místo nich
je věta, kde se část zapíná.

**MDC a SWC jen pro některé sporty a produkty.** Pod přepínačem se vybere, kde platí; když
se nevybere nic, platí všude. Vybraný **sport** znamená všechny výsledky jeho klientů, vybraný
**produkt** jeho výsledky u všech klientů. U ostatních je všechno jako po vypnutí: zpráva, graf,
karta klienta, cíl, postava i týmový přehled napíšou jen, o kolik se hodnota změnila. Na *Je
změna skutečná?* se metodika ptá u výsledků vybraných produktů a u výsledků z balíčků vybraných
sportů. Pravidlo na změnu „víc než chyba měření“ jinde nesedne. Výběr (`Organization.mdc_only`,
kódy sportů a produktů) se přenáší s nastavením.

**Data zůstanou.** Vypnutím se nic nemaže (MDC, nároky, balíčky); po zapnutí je vše zpátky.
Přepínače se přenášejí s nastavením (Nastavení → Další nastavení → Přenos nastavení).

Výpočty bez přihlášeného účtu (zpráva na pozadí, příkazy správy) se řídí pracovišti
instalace: část je vypnutá, když ji vypnula všechna aktivní pracoviště – instalace má
zpravidla jedno.

## Postupy na stránkách

Kde má stránka postup (kroky průvodce – Přehled, testovací den, objednávky,
genetika), je sbalený do jednoho řádku: název, kolik kroků je hotovo a další krok. Metodika
testování postup nemá, vede ji produkt a jeho čtyři otázky (`docs/metodika.md`). Karty kroků se ukážou po rozkliknutí. Asistentka sbalený postup při
ukazování rozbalí sama.
