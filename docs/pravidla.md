# Pravidla

Pravidla jsou automatické hodnocení výsledků testovacího dne (Metodika testování → Další
nastavení → Složitější upozornění; obyčejné upozornění je u výsledku). Každé pravidlo je podmínka – třeba „poměr IR/ER při
210 °/s je pod 1,0“. Když sedí, zpráva dostane **nález** (větu s čísly),
**doporučení** a **citaci článku**, který práh dokládá. Je to jediné místo,
kde ve zprávě vznikají hodnoticí věty s čísly; jazykový model je smí jen
převyprávět.

## Upozornění u výsledku

Obyčejné upozornění se nastaví u produktu v otázce **Kdy má zpráva upozornit a co doporučit?**
(`docs/metodika.md`): *Když je výška výskoku [menší než] [25] cm, napiš upozornění a doporuč …*
Volbou **Pro koho** platí pro všechny, nebo jen pro jeden sport. Uložené **hned platí** (zapisuje ho
metodik odpovědný za produkt, pro sport i jeho metodik) a je to obyčejné pravidlo – je v přehledu,
má verze a historii. Navíc umí:

- **horší než běžné rozmezí** místo čísla: hodnota je v horší čtvrtině srovnávací skupiny (podmínka
  `z` s hranicí ± 0,6745 SD, stejná hranice jako věta „pod běžným rozmezím“ ve zprávě); potřebuje
  normu s průměrem a SD;
- **Bez upozornění** – vědomé rozhodnutí, že na výsledek zpráva neupozorňuje (`MetricDef.no_alert`);
- hranici a doporučení z článku má předvyplněné.

Kód: `apps/rules/simple.py`. Formulář pravidla níže je pro složitější podmínky a pro sport.

## Pravidlo jednou větou

Formulář pravidla je věta:

> **Když** [ukazatel] [je menší než] [hodnota], **napiš do zprávy** [nález]
> **a doporuč** [doporučení]. Platí pro [sport].

- **Ukazatel, porovnání a hodnota** – porovnání slovy (je menší než, je
  nejvýš, je větší než, je aspoň…), jednotka se ukáže u hodnoty.
- **Nález** – nepovinný: prázdný napíše aplikace sama („Výška výskoku 28,5 cm
  je pod hranicí 30,0 cm.“). Pod polem je náhled „Ve zprávě bude např.: …“
  a tlačítka, která do textu vloží naměřenou hodnotu, hranici, jednotku nebo
  název ukazatele.
- **Odkud hranice je** – článek z knihovny (zpráva ho cituje u nálezu), nebo
  **vlastní zkušenost** jednou větou („Z 40 měření juniorů v naší laboratoři…“;
  `Rule.experience`, do zprávy nejde, v přehledu je u pravidla jako zdroj).
  Volba článku zkušenost u pravidla smaže.
- **Další možnosti** (sbalené) – název (prázdný = z věty, např. „Výška
  výskoku pod 30 cm“; kód se z něj odvodí a když už je, dostane číslo),
  závažnost, časové okno, kontraindikace, proč pravidlo vzniká.
- **Složitější podmínka** (odkaz pod větou) otevře stavitel z řádků níže –
  stranový rozdíl, změna, z-skóre, dotazník, semafor, genotyp, víc podmínek,
  strana a režim. Věta se přenese do prvního řádku; *Zpět na jednoduchou
  větu* jde, když je podmínka jedna hodnota ukazatele. Pravidlo, které větou
  napsat nejde, se otevře rovnou ve staviteli.
- **Pravidlo z hranice v článku** – v Podrobnostech zařazeného článku je u každé
  hranice z podkladů AI tlačítko *Vytvořit pravidlo* (rychleji *Použít* mezi nálezy): věta se předvyplní
  (ukazatel podle ukazatelů článku, porovnání, hodnota), text nálezu i s
  významem hranice (bez čísel), článek jako zdroj s větou z článku a důvod
  vzniku. Stranový rozdíl a změna se otevřou ve staviteli.
- Stávající pravidla platí beze změny; formulář bez volby věty (skripty,
  starší odkazy) pracuje se stavitelem jako dřív.

## Z čeho se pravidlo skládá

Uložené pravidlo má:

1. **Název a kdy platí** – sport (prázdné = všechny), závažnost (informativní
   až vysoká). Nové pravidlo je návrh (vypnuté), nebo ho autor rovnou zapne.
2. **Podmínka** – sedm druhů, dají se skládat („všechny“ / „aspoň jedna“)
   a zúžit na stranu, režim, rychlost, segment:
   hodnota ukazatele proti prahu · asymetrie stran v % · změna proti
   minulému nebo výchozímu měření (lze chtít, aby byla nad MDC) · z-skóre
   vůči normě, která klientovi sedí · odpověď v dotazníku dne · semafor
   připravenosti (počet signálů) · **genotyp** z vydané genetické zprávy
   (jen vedle jiné podmínky – viz Souvislosti mezi metodikami).
   Pod podmínkou je **časové okno** (0 = jen hodnoty testovacího dne).
3. **Text nálezu a doporučení** – šablona, do které se dosadí čísla z měření
   (hodnota, práh, MDC…); jiná čísla text obsahovat nesmí.
4. **Kontraindikace** – platné omezení zátěže od lékaře doporučení potlačí;
   nález se uloží s důvodem („Doporučení nevydáno: …“).
5. **Zdroje** – zařazené články z knihovny (zpráva je u nálezu vždy cituje),
   nebo vlastní zkušenost jednou větou.

V přehledu je u pravidla označené, když je špatně zapsané (přeskočí se), nemá zdroj nebo mu chybí MDC
či norma. *Zkouška na datech* projde posledních 30 testovacích dnů; u dne, kde pravidlo nesedlo,
aplikace řekne proč.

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
    nebo přes test, ve kterém se měří, a na sport): nejdřív ty, ve kterých
    AI při zpracování našla hranici pro rozhodnutí, pak nejsilnější důkaz
    a nejnovější; z každého hlavní zjištění, hranice z podkladů a abstrakt,
  - článek v knihovně → **Pravidla a poznatky z článku** → *Navrhnout
    pravidla a poznatky* – hranice z podkladů, celý text z uloženého PDF,
    jinak abstrakt, vždy i hlavní zjištění.
- **Podklady článku:** při *Uložit a zpracovat pomocí AI* vypíše AI z celého
  textu článku hranice pro rozhodnutí s doslovnou větou (aplikace ji hned
  ověří v textu) a uloží je k článku. Návrhy pravidel z nich vycházejí, i když
  PDF v aplikaci uložené není. Když AI v celém textu hranici nenašla a PDF
  uložené není, článek se přeskočí – z abstraktu by nic nového nevzniklo.
- **Podklady jsou jen zařazené články** (kurátor je ověřil). Model dostane
  text článku, katalog pracoviště (ukazatele s jednotkou a směrem, testy,
  sporty, pole textů) a existující pravidla – **nic o klientech**.
- **Co model vrací:** pravidla s doslovnou větou z článku, ve které stojí
  práh; druhy hodnota ukazatele, asymetrie stran, změna proti minulému
  měření (jen nad MDC) a z-skóre vůči normě. Odpovědi v dotazníku a semafor
  AI nenavrhuje. Když článek práh pro rozhodnutí nemá, nenavrhne nic.
- **Kontrola v kódu – návrh se zahodí** (důvod je v přehledu běhu), když:
  zápis podmínky neprojde kontrolou jako u ručního pravidla; citovaná věta
  v článku doslova není (na rozdělení slov na konci řádku, interpunkci,
  velikosti písmen a diakritice nezáleží); práh ve větě není (poměr a procenta se berou jako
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

## Souvislosti mezi metodikami

Pravidlo, které spojuje **aspoň dvě metodiky**, je *souvislost*. Metodika je
produkt ukazatele (Spiroergometrie, Force plate, Dynamometrie… – Metodika
testování → Produkty), dotazník, semafor připravenosti a genetika. Příklad:
„VO2max nad 50 ml/kg/min **a zároveň** výška výskoku pod 35 cm“ (spiroergometrie
+ silová diagnostika), nebo „genotyp ACTN3 CT **a zároveň** VO2max nad 50“.

**Ve zprávě z testování** má souvislost vlastní kapitolu *Souvislosti mezi
metodikami* (hned za Nálezy, povinná – vyřadit jde jen u konkrétní zprávy; bez souvislostí se
neukáže). U každé souvislosti:

1. **Co se sešlo** – tabulka: metodika, test, ukazatel, hodnota a **datum
   každé hodnoty**; u genotypu genetická zpráva a verze karty.
2. **Co z toho plyne** – text nálezu pravidla.
3. **Další krok** – text doporučení (je i v kapitole Doporučení); když ho
   potlačila kontraindikace, proč nevzniklo.
4. **Zdroje** – čísla [n] článků připojených k pravidlu.

U souvislosti s genetikou je pod ní věta z genetické zprávy: *měření popisuje
aktuální stav klienta a má přednost před genotypem; genotyp nepotvrzuje ani
nevysvětluje.* Závažná souvislost se může objevit i mezi „3 hlavními zprávami“.

### Časové okno

Metodiky se často měří v různé dny (spiroergometrie v pondělí, síla ve
středu). **Okno N dní** vezme pro každý ukazatel **poslední hodnotu za N dní do
dne zprávy** (včetně; při stejném datu má přednost den zprávy). 0 nebo prázdné
= jen hodnoty testovacího dne, jako dosud. Okno se počítá ke dni zprávy –
zpráva o starším dni nevidí pozdější měření. Genotyp se bere vždy z poslední
vydané genetické zprávy. Změna okna založí novou verzi pravidla.

### Podmínka „genotyp“

- Varianta z genetického panelu a genotypy, při kterých podmínka platí
  (stavitel přijme i zápis laboratoře – „RX“, „C/T“ – a uloží kanonický „CT“).
- Genotyp **nesmí stát sám ani ve skupině „aspoň jedna“** – vždy jen ve
  „všechny zároveň“ vedle podmínky z měření, dotazníku nebo semaforu. Nález jen
  z genotypu by obešel genové karty; výklad genotypu patří do genetické zprávy.
- Genotyp se čte **jen s platným souhlasem s genetikou a z poslední vydané
  genetické zprávy** (schválené karty, ověřený vzorek). Bez toho podmínka
  nesedí. Scénář genové karty genotyp číst nesmí.
- Pole do textu: `{gen}`, `{rsid}`, `{genotyp}`, `{genotyp_txt}`, `{varianta}`.
  Genotyp ale do textu psát nemusíte – je v části *Co se sešlo*.

### Schválení garantem genetiky

Pravidlo s genotypem dává nálezy, až je **platné** (zapíná metodik pravidel,
jako každé pravidlo) **a** tuto verzi schválí **garant každé dotčené
genetické oblasti** (Genetika → Další nastavení → Kdo za co odpovídá). Garant schvaluje
v *Genetika → Další nastavení → Genetika a výsledky testů* (odkaz i z formuláře pravidla – „Stránka
pro garanta“); oprávnění k pravidlům nepotřebuje. Vidí podmínku, okno, texty,
zdroje a kontrolu nepřípustných výroků; schválení může vzít zpět. **Nová verze
pravidla schválení nemá** – posoudí se znovu. Schválení je v historii (oblast,
jméno, kdy) a v auditu. Správce garanta nezastoupí.

### Kdo souvislost s genetikou uvidí

- **Klient a lékař** – jen s platným souhlasem s genetikou **a s vydanou
  genetickou zprávou pro téhož čtenáře** (stejně jako kapitola Souvislost
  s genetickým vyšetřením).
- **Trenér nikdy** – ve zprávě pro trenéra jsou jen souvislosti bez genetiky.
- **Zkouška pravidla s genotypem na datech** běží jen pro účet s přístupem ke
  genetice (už „sedí“ by genotyp prozradilo); přehled pravidel takovému účtu
  neukáže ani počet jeho nálezů.

### Pojistky (stejné jako u genetické zprávy)

Texty souvislosti s genetikou procházejí kontrolou **nepřípustných výroků**
(globálních a ze schválených karet):

- při **schválení garantem** (s nepřípustným výrokem schválit nejde),
- při **přeformulování** souvislosti nebo jejího doporučení v úpravách zprávy,
- u **textu od jazykového modelu** (jedna oprava, pak šablona),
- při **vydání** zprávy se souvislostí s genetikou (text, doporučení, znění
  souvislostí; stránka zprávy na výrok upozorní předem).

**Jazykový model** o souvislosti s genetikou nedostane nic: text, který píše, čte
i trenér. Souvislost zůstává v části *Souvislosti mezi metodikami*, kterou má klient
a lékař. Z ostatních souvislostí dostane schválený text, co se sešlo, a další krok.

### V přehledu pravidel

Filtr *napříč metodikami* a *s genotypem*; u pravidla spojované metodiky,
okno a stav schválení garantem („čeká na garanta genetiky“ / „genetika
schválena“), případně „nepřípustný výrok“. Návrhy AI genotyp nikdy nečtou.

## Na co má vliv

- **Rozepsaná zpráva z testovacího dne** – při jejím vzniku se vyhodnotí platná
  pravidla **pracoviště testovacího dne a sdílená** (pravidla jiného
  pracoviště na téže instanci ne): části Nálezy, Souvislosti mezi metodikami,
  Doporučení, Nálezy bez doporučení a citace z pravidel.
- **Nabídka doporučení** na stránce zprávy – doporučení z pravidel je předvybrané;
  odškrtnuté do zprávy nejde (nález zůstává).
- **Jazykový model** dostane nálezy a doporučení z pravidel; do textu je neopisuje,
  v návrhu doporučení na ně naváže, ale nesmí je změnit ani oslabit. Kontrola čísel hlídá, že text nemá čísla mimo data.
- **Vydaná zpráva** je zmrazená (snímek nálezů, doporučení a citací při
  vydání) – pozdější změna pravidla ji nezmění. Nález nese verzi pravidla
  („pravidlo pomer_ir_er v2“) a doporučení bere ze šablony své verze.
- Pravidlo s nálezy brání smazání svého sportu.

**Nemá vliv** na kartu klienta, grafy, týmový přehled, semafor (pravidlo ho
jen čte), souhrn za období (nálezy znovu nepočítá) ani genetickou zprávu
(vlastní scénáře; pravidlo genotyp jen čte z vydané genetické zprávy). Do portálu se nálezy dostanou jen jako součást vydané zprávy.

## Kdo co nastavuje

- **Metodik produktu** (oprávnění *nastavení testů*): pravidla na ukazatelích svých produktů –
  obecná i pro sport, který má v rozsahu účtu. Pravidlo s dotazníkem, semaforem nebo genotypem
  nestojí na ukazatelích jednoho produktu, to píše metodik sportu nebo správce.
- **Metodik sportu** (oprávnění *nastavení sportů*): jakákoli pravidla pro své sporty; pravidlo pro
  všechny sporty jen účet bez omezení na sporty.
- Správce smí vše. Rozhoduje `apps/rules/rights.py`.
- Ostatní pravidla jen čtou. Změny jsou v historii verzí i v auditu.

## Vzorová pravidla a přenos

Aplikace zakládá 8 vzorových pravidel jako **návrhy** (IR/ER pod 1,0,
asymetrie nad 10 %, pokles výskoku nad MDC, VO2max pod normou, semafor
červený/oranžový, DSI nízký/vysoký) – prahy jsou orientační, zapnout je má
ten, kdo práh ověří a připojí zdroj. Úplné založení katalogu vzor nepřepíše,
pokud už má pravidlo novější verzi.

Pravidla se přenášejí s katalogem **se všemi verzemi**, stavem, důvody,
jmény (ne přihlašovacími účty) a vazbou „nahrazeno verzí“, s časovým oknem
a se schválením garanty genetiky (oblast, jméno, kdy – bez účtu; zpět ho na
druhé instalaci vezme garant té oblasti se stejným jménem). Starší soubor bez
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
  pracoviště a sdílená; u vlastního výběru pravidel – zkouška – bez brány
  schválení garantem), druh podmínky `genotype` (`_eval_genotype`, `_genotypes`
  z poslední vydané genetické zprávy se souhlasem), `_check_genotype_layout`
  (genotyp jen v „all“ vedle jiné podmínky; `validate_condition(genotype=False)`
  pro scénáře karet), časové okno (`Rule.window_days`,
  `apps/analytics/queries.window_metric_values`), části shody `_casti`
  (metodika, test, ukazatel, hodnota, datum) a příznaky `_souvislost`,
  `_genetika` v `Finding.values`.
- Souvislosti `apps/rules/souvislosti.py` – `methodologies`, `is_cross`,
  `uses_genetics`, `domains_for`, `missing_approvals`, `genetics_ready`,
  `forbidden_problems`, `approve`, `withdraw_approval` (`Rule.genetics_approvals`,
  migrace `0006_souvislosti`); stránka garanta `rule_genetics`
  (`/genetika/pravidla/<pk>/`, šablona `rules/genetics.html`). Ve zprávě
  `apps/reports/souvislosti.py` (viditelnost, kapitola, fakta, kontrola výroků).
- Stránky `apps/rules/setup_views.py`, šablony `templates/rules/`. Věta:
  `SENTENCE` / `BUILDER` (pole `podminka`; bez něj stavitel), `sentence_fits`,
  `default_finding`, `default_name`, `_free_code`, `from_threshold`
  (`?clanek=…&hranice=…`), zdroj `zdroj` + `zkusenost` → `Rule.experience`
  (migrace `0007_vlastni_zkusenost`; jde do nové verze i do přenosu katalogu).
- Testy: `tests/test_pravidla_nastaveni.py`, `tests/test_pravidla_historie.py`,
  `tests/test_pravidla_ai.py`, `tests/test_souvislosti.py`, `tests/test_pravidla_veta.py`.
