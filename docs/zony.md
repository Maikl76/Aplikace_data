# Tréninkové zóny a prahy

Stupňovaný zátěžový test (kolo, veslařský trenažér, běžecký pás) dá prahy a z nich
tréninkové zóny v tepu a výkonu nebo rychlosti. Zpráva je ukáže v části **Tréninkové
zóny**: tabulka zón, tabulka prahů a graf průběhu testu (laktát, okysličení svalu SmO2).

Kód: výpočet `apps/analytics/zones.py` (bez databáze), data testu
`apps/analytics/zone_data.py`, nastavení `apps/catalog/zone_views.py`, zpráva
`apps/reports/zones_report.py`.

## Nastavení u testu (metodik)

**Metodika testování → Další nastavení → Testy → test → Nastavit zóny.** Nastavuje správce a metodik,
který odpovídá za některý produkt, ve kterém test je (jako ostatní nastavení testu); jde
i z vnějšího vchodu.

| Volba | Co znamená |
|---|---|
| Zatížení | výkon (W) – kolo, veslařský trenažér; rychlost (km/h) – běžecký pás. U rychlosti zpráva ukáže i tempo na kilometr. |
| Zóny počítat z | ventilačních prahů (VT1, VT2), nebo laktátových (LT1, LT2). Když zvolené prahy u měření chybí (laktát se neměřil), použijí se druhé a zpráva to napíše. |
| Laktátové prahy | metoda LT1 a LT2 (níž). Ve zprávě je uvedená i se zdrojem. |
| Zóny | od nejnižší intenzity; horní hranice zóny = procento zatížení na prahu 1, prahu 2 nebo na maximu testu. Nejvyšší zóna jde až do maxima. 2–7 zón. |
| Zdroj modelu zón | věta pod tabulkou zón ve zprávě. |

Výchozí nastavení: **3 zóny** ohraničené prahem 1 a prahem 2 (Seiler a Kjerland 2006,
doi:10.1111/j.1600-0838.2004.00418.x), zóny z ventilačních prahů, laktátové prahy
2 a 4 mmol/l. Výchozí hodnoty potvrdí, nebo změní metodik.

**Zapnout zóny** doplní testu ukazatele prahů (sdílené, v katalogu je doplní i start
aplikace): Výkon (Rychlost) a Tep na VT1, na VT2 a maximum testu (zapisuje laborant)
a Výkon (Rychlost), Tep a Laktát na LT1 a LT2 (počítá aplikace). Výkon na VT2 a na LT2
jsou klíčové ukazatele. Přepnutí výkon ↔ rychlost odebere ukazatele druhého zatížení,
jen když k nim test nemá žádnou hodnotu. **Vypnout zóny** ukazatele ani hodnoty nemaže.

### Metody laktátových prahů

| Metoda | Jak se počítá | Zdroj |
|---|---|---|
| Pevná hodnota | zatížení, kde laktát poprvé dosáhne zadané hodnoty (výchozí LT1 2,0, LT2 4,0 mmol/l), lineárně mezi stupni; hledá se od nejnižšího laktátu dál | Kindermann 1979 (doi:10.1007/BF00421101); Heck 1985 (doi:10.1055/s-2008-1025824) |
| Výchozí hodnota + X | X mmol/l nad nejnižším laktátem v testu (výchozí X = 1,0) | Coyle 1983 (doi:10.1152/jappl.1983.54.1.18) |
| Dmax | kubická křivka laktátu (nejmenší čtverce); bod křivky nejdál od přímky mezi jejími konci; aspoň 4 stupně s laktátem | Cheng 1992 (doi:10.1055/s-2007-1021309) |
| Modifikovaná Dmax | jako Dmax, ale přímka vede od stupně před prvním vzestupem laktátu o víc než 0,4 mmol/l k poslednímu stupni | Bishop 1998 (doi:10.1097/00005768-199808000-00014) |

Tep na prahu se odečte z tepu na stupních (lineárně). Různé metody dávají různé prahy
(přehled: Jamnick 2020, doi:10.1007/s40279-020-01322-8) – proto metodu volí metodik
a zpráva ji uvádí.

**Změna metody** přepočítá prahy u všech dřívějších měření testu (v laboratoři hned; když
metodik mění metodu z vnějšího vchodu, přepočítají se při otevření testu nebo rozepsané
zprávy v laboratoři a při startu aplikace – `prepocitat_odvozene`). Vydané zprávy se
nemění.

## Zadávání (laborant)

V testovacím dni test se zónami má nad tabulkou ukazatelů tabulku **Stupně testu**:
na každém stupni zatížení a tep, laktát a SmO2 (Moxy) jen když se měří; *+ další stupně*
přidá řádky. Hodnoty na VT1, VT2 a na maximu se zapisují do tabulky ukazatelů. **Uložit
hodnoty** uloží obojí.

- Zatížení musí od prvního stupně stoupat; řádek s tepem nebo laktátem musí mít
  zatížení; hodnoty mimo rozumný rozsah se neuloží. Chybné stupně se neuloží (hodnoty
  v tabulce ukazatelů ano) a zůstanou ve formuláři tak, jak byly zapsané.
- Po uložení aplikace spočítá LT1 a LT2 a uloží je jako běžné ukazatele s poznámkou
  „vypočteno ze stupňů: …“. V tabulce ukazatelů se nezadávají a do vyplněnosti testu se
  nepočítají. Práh, který nejde určit, se smaže a pod stupni je napsané proč.
- Pod stupni je náhled **Prahy a zóny** – totéž, co ukáže zpráva.
- Změna stupňů jde do auditu (stupně původně a nově) a přepočítá rozepsané zprávy dne.

Laktátový modul (volitelný produkt k zátěžovému testu) dejte do produktu s **týmž**
testem – stupně s laktátem se zapisují u něj.

## Ve zprávě a v portálu

Část **Tréninkové zóny** (za výsledky) je povinná, i v krátké zprávě: ukáže se, jen když má
den test se zónami a nějaké prahy nebo stupně; vyřadit jde jen u konkrétní zprávy. Volby: tabulka
prahů, graf průběhu testu, věty „k čemu zóna slouží“. Krátká zpráva pro klienta tabulku
prahů nemá, pro trenéra ano.

- Tisk/PDF: tabulka zón (tep, výkon nebo rychlost, tempo), tabulka prahů (VT1, VT2, LT1,
  LT2, maximum), metody prahů se zdrojem a graf průběhu testu.
- Portál (živá verze): karta za zónu, prahy rozbalovací, graf a pod ním rozbalovací
  *Hodnoty na stupních* (tabulka ke grafu – každá hodnota z grafu je i čísly).
- Jazykový model dostane pole `treninkove_zony` (čísla tak, jak je ukazuje zpráva)
  a pokyn, že tabulky zpráva má – v textu je jen zmíní.
- Vydaná zpráva má zóny ve snímku (`snapshot["zony"]`) i ve strojově čitelné příloze
  (`treninkove_zony`); pozdější změna nastavení ji nezmění.

### Okysličení svalu (SmO2)

Když laborant na stupních zapíše SmO2 (senzor na svalu, např. Moxy), zpráva ho ukáže:

- **sloupec SmO2 v tabulce prahů** – hodnota na VT1, VT2, LT1, LT2 a na maximu, odečtená
  lineárně z hodnot na stupních. Jen uvnitř změřeného rozsahu: práh pod prvním nebo nad
  posledním stupněm se SmO2 má pomlčku (průběh SmO2 přímka není, nedopočítává se);
- **věta pod tabulkou** – SmO2 na prvním stupni, nejnižší hodnota a při jakém zatížení,
  a co SmO2 znamená;
- **panel v grafu**.

SmO2 je v celých procentech. Normy ani MDC nemá (není to ukazatel v katalogu) a jazykový
model ho jen popíše – nehodnotí ho.

### Graf průběhu testu

Jeden panel na veličinu, nad sebou, se společnou osou zatížení: **laktát** (mmol/l)
a **okysličení svalu SmO2** (%). Panel se kreslí od dvou stupňů s hodnotou; test jen se
SmO2 (bez laktátového modulu) má graf s jedním panelem. Laktát a SmO2 záměrně nejsou
v jednom grafu se dvěma osami: zarovnání dvou os je libovolné a průsečík čar by vypadal
jako výsledek, i když žádný není.

Přes panely vedou svislé čárkované čáry prahů (jméno a hodnota nad grafem), v pozadí
jsou zóny (střídavé pruhy, čísla nahoře). U metody Dmax je tečkovaně proložená křivka.
Čísla jsou jen u krajních bodů; ostatní hodnoty nese osa a tabulka stupňů.

Graf má dvě podoby se stejným obsahem (`svg.stages_svg`): širokou pro tisk a PDF
a úzkou (`compact=True`) pro živou verzi v portálu. Široký graf by se na telefonu zmenšil
tak, že by písmo nešlo přečíst; úzký je kreslený rovnou na šířku displeje.

## Přenos nastavení

Nastavení zón je součást testu (`Protocol.zones`) a přenáší se s katalogem. Nastavení
z cizího souboru se zkontroluje; neplatná část se nahradí výchozí hodnotou. Stupně jsou
data klientů – jen v laboratoři (`measurements_stage`, vnější vchod je nečte).
