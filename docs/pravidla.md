# Pravidla

Pravidla jsou automatické hodnocení výsledků testovacího dne (Metodika
testování → Pravidla). Každé pravidlo je podmínka – třeba „poměr IR/ER při
210 °/s je pod 1,0“. Když sedí, zpráva dostane **nález** (větu s čísly),
**doporučení** a **citaci článku**, který práh dokládá. Je to jediné místo,
kde ve zprávě vznikají hodnoticí věty s čísly; jazykový model je smí jen
převyprávět.

## Z čeho se pravidlo skládá

Formulář má pět částí:

1. **Název a kdy platí** – sport (prázdné = všechny), závažnost (informativní
   až vysoká). Nové pravidlo je návrh (vypnuté), nebo ho autor rovnou zapne.
2. **Podmínka** – šest druhů, dají se skládat („všechny“ / „aspoň jedna“)
   a zúžit na stranu, režim, rychlost, segment:
   hodnota ukazatele proti prahu · asymetrie stran v % · změna proti
   minulému nebo výchozímu měření (lze chtít, aby byla nad MDC) · z-skóre
   vůči normě, která sportovci sedí · odpověď v dotazníku dne · semafor
   připravenosti (počet signálů).
3. **Text nálezu a doporučení** – šablona, do které se dosadí čísla z měření
   (hodnota, práh, MDC…); jiná čísla text obsahovat nesmí.
4. **Kontraindikace** – platné omezení zátěže od lékaře doporučení potlačí;
   nález se uloží s důvodem („Doporučení nevydáno: …“).
5. **Zdroje** – zařazené články z knihovny; zpráva je u nálezu vždy cituje.

Na stránce jsou kroky: platná pravidla → zápis (špatně zapsané pravidlo se
přeskočí) → zdroje → zkouška na datech (posledních 30 testovacích dnů; u dne,
kde pravidlo nesedlo, aplikace řekne proč).

## Stavy a verze (historie jako u MDC)

| Stav | Co znamená |
|---|---|
| **návrh – vypnuté** | nové nebo vzorové pravidlo; nálezy nedává, čeká na ověření prahu |
| **platné** | dává nálezy a doporučení do zpráv |
| **vyřazené – vypnuté** | bylo v provozu, teď nálezy nedává; jde znovu zapnout |
| **nahrazené** | starší verze; zůstává kvůli vydaným zprávám a historii |

- **Nová verze** vzniká při změně podmínky, textů, závažnosti,
  kontraindikace nebo sportu – jako **nový záznam** se stejným kódem
  a vyšším číslem verze. Dosavadní verze zůstane „nahrazené“ i se svou
  podmínkou a s nálezy, které vytvořila. U platného pravidla je **důvod změny
  povinný** (změna mění zprávy); uloží se s datem a jménem.
- Změna jen **názvu nebo zdrojů** (články, poznámky k nim) novou verzi
  nezakládá – nemění, co pravidlo ve zprávě tvrdí. Zdroje se do nové verze
  zkopírují, staré verzi zůstanou.
- **Zapnutí** (návrh/vyřazené → platné) a **vyřazení** (platné → vyřazené) je
  rozhodnutí s datem, jménem a odůvodněním; u vyřazení je odůvodnění povinné.
- **Historie verzí** je na stránce pravidla: verze, kdy a kdo ji založil
  a proč, stav, kdo a proč pravidlo zapnul nebo vyřadil, podmínka a text
  nálezu. Přehled pravidel ukazuje jen aktuální verze s odkazem na historii;
  starší verzi nejde upravit (odkaz vede na aktuální).
- **Smazat** jde jen pravidlo, jehož žádná verze nedala nález – smaže se se
  všemi verzemi. Jinak pravidlo vyřaďte.

## Návrhy pravidel pomocí AI

AI připraví návrhy pravidel z článků knihovny; metodik je jen upraví,
schválí, nebo odmítne.

- **Kde se spouští:**
  - stránka Pravidla → část **Návrhy AI** – pro ukazatel a/nebo sport; AI
    projde nejvýš 5 zařazených článků k tématu (navázaných na ukazatel přímo
    nebo přes test, ve kterém se měří, a na sport), nejsilnější důkaz
    a nejnovější první; z každého hlavní zjištění a abstrakt,
  - článek v knihovně → **Nová pravidla z článku** – celý text z uloženého
    PDF, jinak abstrakt, vždy i hlavní zjištění.
- **Podklady jsou jen zařazené články** (kurátor je ověřil). Model dostane
  text článku, katalog pracoviště (ukazatele s jednotkou a směrem, testy,
  sporty, pole textů) a existující pravidla – **nic o sportovcích**.
- **Co model vrací:** pravidla s doslovnou větou z článku, ve které stojí
  práh; druhy hodnota ukazatele, asymetrie stran, změna proti minulému
  měření (jen nad MDC) a z-skóre vůči normě. Odpovědi v dotazníku a semafor
  AI nenavrhuje. Když článek práh pro rozhodnutí nemá, nenavrhne nic.
- **Kontrola v kódu – návrh se zahodí** (důvod je v přehledu běhu), když:
  zápis podmínky neprojde kontrolou jako u ručního pravidla; citovaná věta
  v článku doslova není; práh ve větě není (poměr a procenta se berou jako
  totéž, 0,66 = 66 %); text nálezu či doporučení používá pole, která podmínka
  nenabízí, nebo obsahuje čísla mimo pole (ve zprávě by neprošla kontrolou
  čísel); stejný návrh už byl odmítnut, čeká ve frontě, nebo pravidlo už
  existuje.
- **Varování** (návrh zůstane): studie na jiném sportu, než je pravidlo;
  pravidlo pro všechny sporty ze studie na jednom sportu; podobné pravidlo už
  je; změna bez MDC nebo z-skóre bez normy (nikdy nesedne); **zkouška na
  posledních 30 testovacích dnech** – nesedlo ani jednou, nebo sedí u většiny
  (práh je možná moc mírný). Zkoušku dělá aplikace sama, model ji nevidí.
- **Uložení:** pravidlo ve stavu *návrh* (vypnuté), kontraindikace omezení
  zátěže zapnutá, článek připojený jako zdroj (poznámka s citovanou větou),
  „verzi založil: návrh AI (model)“; podklady (citace, populace, varování,
  zkouška) jsou u návrhu i na stránce pravidla.
- **Rozhodnutí** (část Návrhy AI, nebo karta Stav na stránce pravidla):
  - **Schválit** – s povinným důvodem; pravidlo začne platit,
  - **Upravit** – formulář pravidla; úprava založí novou verzi, takže
    v historii zůstane, co navrhla AI a co se změnilo; návrh zůstává ve
    frontě (značka *upraveno*), dokud ho někdo neschválí nebo neodmítne,
  - **Odmítnout** – s důvodem; zůstane v historii (*Odmítnuté návrhy*)
    a stejný návrh se znovu nenavrhne.
- **Kdo:** spouští správce a metodik sportu (s oprávněním *nastavení sportů*)
  – metodik s výběrem sportů jen pro svůj sport; pravidla pro všechny sporty
  navrhuje správce nebo účet se všemi sporty. Schvaluje ten, kdo za pravidlo
  odpovídá (metodik sportu, u obecného správce nebo účet se všemi sporty).
- Návrhy běží na pozadí; stránka se po dokončení obnoví sama. Bez zapnutého
  jazykového modelu (Nastavení → Klíče a model) návrh nejde.

## Na co má vliv

- **Koncept zprávy z testovacího dne** – při jeho vzniku se vyhodnotí platná
  pravidla **pracoviště testovacího dne a sdílená** (pravidla jiného
  pracoviště na téže instanci ne): části Nálezy, Doporučení, Nálezy bez
  doporučení a citace z pravidel.
- **Jazykový model** dostane nálezy a doporučení z pravidel; v souhrnu na
  doporučení jen odkáže, v návrhu doporučení je převezme a smí rozvést, ale ne
  změnit ani oslabit. Kontrola čísel hlídá, že text nemá čísla mimo data.
- **Vydaná zpráva** je zmrazená (snímek nálezů, doporučení a citací při
  vydání) – pozdější změna pravidla ji nezmění. Nález nese verzi pravidla
  („pravidlo pomer_ir_er v2“) a doporučení bere ze šablony své verze.
- Pravidlo s nálezy brání smazání svého sportu.

**Nemá vliv** na kartu sportovce, grafy, týmový přehled, semafor (pravidlo ho
jen čte), souhrn za období (nálezy znovu nepočítá) ani genetiku (vlastní
scénáře). Do portálu se nálezy dostanou jen jako součást vydané zprávy.

## Kdo co nastavuje

- Pravidlo pro sport: metodik toho sportu (oprávnění *nastavení sportů*, sport
  v rozsahu účtu), nebo správce.
- Pravidlo pro všechny sporty: správce nebo účet se všemi sporty.
- Ostatní pravidla jen čtou. Změny jsou v historii verzí i v auditu.

## Vzorová pravidla a přenos

Aplikace zakládá 8 vzorových pravidel jako **návrhy** (IR/ER pod 1,0,
asymetrie nad 10 %, pokles výskoku nad MDC, VO2max pod normou, semafor
červený/oranžový, DSI nízký/vysoký) – prahy jsou orientační, zapnout je má
ten, kdo práh ověří a připojí zdroj. Úplné založení katalogu vzor nepřepíše,
pokud už má pravidlo novější verzi.

Pravidla se přenášejí s katalogem **se všemi verzemi**, stavem, důvody,
jmény (ne přihlašovacími účty) a vazbou „nahrazeno verzí“. Starší soubor bez
stavů se načte tak, že zapnuté pravidlo je platné a vypnuté návrh; aktuální je
vždy jen nejnovější verze kódu.

## Pro programátora

- Model `apps/rules/models.py` – `Rule` (stav `ReviewStatus` jako normy a MDC,
  `reason`, `proposed_by(_name)`, `decided_by(_name)`, `decided_at`,
  `decision_reason`, `replaced_by`; vlastnosti `is_active`, `is_current`,
  `status_label`), `SUBSTANTIVE_FIELDS`. Migrace `0004_stavy_a_verze`
  převede `is_active`: zapnuté → platné, vypnuté s nálezem → vyřazené,
  ostatní vypnuté → návrh.
- Přechody `apps/rules/versions.py` – `create`, `change` (nová verze
  a kopie zdrojů; upravený návrh AI si nese podklady), `activate`, `retire`,
  `reject`, `delete`, `versions`, `current`, `one_current` (po importu).
- Návrhy AI `apps/rules/ai.py` – `start` / `execute` (běh na pozadí,
  záznam `RuleSuggestionRun`), `topic_articles`, `article_text`,
  `catalog_text`, `build_condition`, `propose` (kontroly, varování,
  `dry_run`, uložení s `Rule.ai`). Pohledy `rule_ai_start`, `rule_ai_state`,
  `rule_ai_decide`.
- Vyhodnocení `apps/rules/engine.py` – `evaluate_session` (platná pravidla
  pracoviště a sdílená).
- Stránky `apps/rules/setup_views.py`, šablony `templates/rules/`.
- Testy: `tests/test_pravidla_nastaveni.py`, `tests/test_pravidla_historie.py`,
  `tests/test_pravidla_ai.py`.
