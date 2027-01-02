# Co aplikace ukazuje

Čtyři části Metodiky testování jde používat **u všech** sportů, **jen u vybraných**, nebo je
**nepoužívat**. Nastavuje to správce: **Nastavení → Pracoviště** (jen v laboratoři), část *Co
aplikace dělá a ukazuje*. Po aktualizaci je vše u všech jako dřív.

| Část | K čemu je | Bez ní |
|---|---|---|
| Sporty a balíčky | Balíček je seznam testů pro sport. Klientovi se při novém testování zaškrtne sám a podle něj se hlídá, kdy má znovu přijít. | Testy se vybírají podle produktu nebo po jednom, termín dalšího měření se nastaví u klienta. Sport u klienta zůstane – podle něj platí normy a interní reference; na stránce sportu chybí krok *Které testy*. |
| Nároky sportu | Metodik určí, na čem ve sportu záleží. Klient ve zprávě uvidí, v čem je silný, kde má rezervu a co s ní. | Zpráva nemá část „Co to znamená pro váš sport“; na stránce sportu chybí kroky *Na čem záleží* a *Co pomáhá v tréninku*. |
| MDC a SWC | Zpráva pozná, jestli se klient opravdu změnil, nebo je rozdíl jen nepřesnost měření. | Zprávy, karta klienta, týmový přehled i postava u změny napíšou jen, o kolik se hodnota změnila (vyšší, nižší). U výsledků zmizí otázka *Je změna skutečná?*. |
| Hodnocení sportu | Kontrola pro metodika: co zpráva pro sport umí a co je potřeba doplnit. Klient ji nevidí. | Na zprávy nemá vliv. Na stránce sportu není odkaz *Otevřít hodnocení* (Další možnosti sportu). |

**Nepoužívat:** část zmizí také z otázek u výsledku, ze stránek sportů, z rad a průvodců
asistentky a z nápovědy (kapitoly i časté otázky). Její stránky se neotevřou – místo nich
je věta, kde se část zapíná.

**Jen u vybraných:** u nevybraného sportu platí totéž co po vypnutí; dole na jeho stránce je
napsáno, co nepoužívá a kdo to vybírá. Když se nezaškrtne nic, zůstane, co bylo. Nový sport se k výběru přidá ručně;
smazaný sport z výběru zmizí (byl-li jediný, část se vypne, ostatním sportům se sama nezapne).

**Proč jdou produkty vybrat jen u MDC a SWC.** MDC patří k výsledku, a tím i k produktu: vybraný
**sport** znamená všechny výsledky jeho klientů, vybraný **produkt** jeho výsledky u všech
klientů. Balíček, nároky a hodnocení patří ke sportu – co má být ve zprávě produktu, nastavuje
podoba zprávy (*Další nastavení → Jak zpráva vypadá*). Na *Je změna skutečná?* se metodika ptá
u výsledků vybraných produktů a u výsledků z balíčků vybraných sportů. Pravidlo na změnu „víc
než chyba měření“ jinde nesedne.

Výběr je u pracoviště (`Organization.sports_only`, `demands_only`, `mdc_only`,
`sport_chain_only`: kódy sportů a u MDC i produktů, prázdné = u všech) a přenáší se
s nastavením. V kódu se ptá `modules.used(část, sport, pracoviště)`, u MDC `modules.mdc_applies`.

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
