# Průvodci: kroky napříč aplikací

Aplikace vede uživatele kroky. Každý postup má stejný tvar: číslo nebo
fajfka, název, jedna věta co chybí, tlačítko, a vpravo nahoře *Další krok*.
Mezi kroky jsou **šipky** (vedle sebe doprava, na úzké obrazovce pod sebou
dolů; za hotovým krokem zelená), aby bylo hned vidět, že jde o postup.
Kdo se naučí jednu část, umí všechny.

## Zásady

- **Nic se neodškrtává ručně.** Stav kroku vždy plyne z dat; krok je hotový,
  když data říkají, že je hotový. Volitelný krok je označený a nebrání
  tomu, aby postup hlásil „vše hotovo“.
- **Jedna součástka.** Kroky vykresluje značka `{% steps %}`
  (`apps/core/templatetags/ui.py`, šablona `templates/core/_steps.html`);
  krok je slovník z `apps/core/steps.py` (`step(...)`, `next_step(...)`).
  Tlačítka se ukážou jen tomu, kdo smí jednat (`may_act`); krok
  `admin_only` ukáže ostatním „nastavuje správce“. Tlačítko, které vede na
  právě otevřenou stránku, ji znovu nenačítá, ale skočí na obsah pod
  postupem (kotva `#za-postupem`). Šipky kreslí CSS (`.postup-kroky`
  v `static/css/app.css`); od které šířky jsou kroky vedle sebe, říká
  `arrow_class` a musí sedět s `grid_class`.
- **Připomínka u každého postupu.** Odkaz *Připomínka* v hlavičce kroků
  (a tlačítko dole v menu) otevře formulář s předvyplněnou stránkou
  a krokem. Správce připomínky vyřizuje v menu *Připomínky* s odpovědí;
  vyřízené zůstávají. Model `Remark` v `apps/core/models.py`.
- **Administrace jen pro pokročilé.** Co se dělá běžně, má být v aplikaci;
  u kroku, který ještě vede do administrace, to tlačítko říká.

## Kde kroky jsou

| Část | Kroky | Kde se počítají |
|---|---|---|
| Přehled, denní režim | kdo dnes přijde, hodnoty, kontrola (nestabilní pokusy, hodnoty mimo rozsah, chybějící RPE), zprávy (dnešní dny bez zprávy, koncepty), předání (vydané zprávy pro lékaře se souhlasem bez záznamu o předání), na řadě (volitelné: termín dalšího měření do 30 dnů nebo prošlý) | `apps/core/daily.py`, `apps/subjects/retest.py` |
| Nastavení | stav pracoviště (kolegové, kdo za co odpovídá, postup metodika testu, postup metodika sportu, přístroje a import, objednávky, genetika, klíče a model, provoz a zálohy, přístupy kolegů) a kategorie „kam co patří“; vlastní stránky: pracoviště a týmy, MDC u ukazatelů se zdrojem, sloupce exportů VALD, normy, interní reference (zdroj dat podle souhlasů, pravidla skupin, skupiny, použití), pravidla, dotazníky, provoz a zálohy, přístup účtu kolegy (Kolegové → Přístup) | `apps/core/workplace.py`, `apps/catalog/settings_views.py` |
| Genetika | nastavení: garanti, genové karty, panel a laboratoř, revize a schválení, interakce variant (volitelné); karta (8 kroků): varianta, co gen dělá, texty pro genotypy, doporučení s důvody, kontext z dotazníku a měření (podmínka ze stavitele), co zpráva říkat nesmí, zdroje a důkazy (článek z knihovny), kontrola a schválení; sportovec: souhlas, vzorek, ověření, dotazník, zpráva | `apps/genetics/setup_views.py`, `apps/genetics/card_steps.py`, `apps/genetics/interaction_views.py`, `apps/genetics/views.py` |
| Testovací den | testy podle baterie (chybějící testy z baterie sportu), prostředí a únava (volitelné), hodnoty (test bez hodnot vede rovnou do zadávání), RPE (jen u testů, které ho vyžadují), kontrola (nestabilní pokusy, hodnoty mimo rozsah), zpráva (koncept vzniká sám po dokončení dne, nebo ručně; vydání), doporučení z minula (volitelné; plnění doporučení z minulé zprávy jedním klikem, nová zpráva naváže) | `apps/measurements/steps.py` |
| Zpráva | koncept (z testovacího dne, nebo souhrn za období), souhrn (kdo ho napsal, zda je upravený), doporučení (návrh od modelu čeká na kontrolu), kontrola (čísla bez opory, nepřípustné výroky, souhlas u zprávy pro lékaře), vydání (upozornění e‑mailem účtům v portálu; otevření zprávy v portálu vidí laboratoř; u zprávy stažené z oběhu říká, kdy byla stažena), předání (povinné jen u zprávy pro lékaře se souhlasem; stažená zpráva se nepředává) | `apps/reports/steps.py` |
| Sportovec | údaje a souhlasy (sport, datum narození, souhlas s testováním), účet v portálu (volitelné), měření (naplánovaný den vede do zadávání; po prošlém termínu dalšího měření znovu nehotové), zpráva (koncept nebo vytvoření z posledního měření), předání nebo sdílení (volitelné), externí vyšetření a omezení zátěže (volitelné; formulář ve třech částech), cíle klíčových ukazatelů (volitelné) | `apps/subjects/steps.py`, `apps/external/views.py`, `apps/subjects/goals.py` |
| Import | seznam: přístroje (volitelné), nahrát export, zkontrolovat a uložit (soubory čekající na kontrolu), výsledky v testovacích dnech, sledovaná složka (volitelné; zda hlídač běží a kolik souborů čeká); kontrola souboru: nahráno, sportovci rozpoznáni, vyžaduje pozornost, uložit, kam se zapsalo | `apps/ingest/steps.py` |
| Metodika testování | dva postupy podle odpovědnosti (`docs/odpovednosti.md`): **metodik testu** – druh testu, testy, ukazatele (klíčový), MDC, popisy pro klienta (volitelné) – na stránkách Testy, Druhy testů, MDC a Popisy pro klienta; **metodik sportu** – zaměření, baterie, nároky sportu, postavení, MDC pro sport (volitelné), pravidla a poznatky (volitelné) – na stránce Zaměření a baterie. U kroku je, kdo za něj odpovídá; kdo neodpovídá, vidí „Čeká na: jméno“ a hlavní tlačítko se mu nenabízí. Stejné výpočty jako Stav pracoviště a stránka Kdo za co odpovídá | `apps/catalog/responsibility.py` |
| Normy | normy u klíčových ukazatelů, hodnoty (průměr a SD, nebo percentily), zdroje, pravidla (volitelné); Pro koho, stránka ukazatele (platné normy, návrhy, nová verze, historie, návrh z literatury), formulář normy v pěti částech | `apps/catalog/steps.py` (`norm_steps`), `apps/catalog/norm_views.py`, `apps/catalog/norms.py`, `apps/catalog/norm_ai.py` |
| Pravidla | aktivní pravidla, zápis (podmínka a texty projdou kontrolou), zdroje (aktivní pravidlo má článek), zkouška na datech (volitelné); formulář pravidla v pěti částech se stavitelem podmínky a nabídkou polí pro texty; zkouška na posledních 20 testovacích dnech s důvodem, proč pravidlo nesedlo | `apps/rules/steps.py`, `apps/rules/setup_views.py` |
| Dotazníky | dotazníky (aktivní), otázky (úplné), vyplnění (volitelné); dotazník ve třech částech (dotazník, otázky s pořadím, náhled), otázka ve čtyřech (znění, druh odpovědi, povinnost a stavy, náhled); vlastní dotazník se nabídne v testovacím dni | `apps/catalog/steps.py` (`questionnaire_steps`), `apps/catalog/questionnaire_views.py` |
| Objednávky | nabídka a ceny, volné termíny, odkaz pro klienty, žádosti ke schválení, po schválení (volitelné) – na všech třech stránkách objednávek | `apps/booking/steps.py` |
| Články | knihovna: přidat článek, co dostane model, témata, zařazení (správce); jeden článek: identifikace, co dostane model, populace a témata, zařazení | `apps/evidence/steps.py` |
| AI zprávy | model běží, pokyny pro model (volitelné), vzorové zprávy (volitelné), hodnocení textů, zkušební sada (volitelné) | `apps/reports/steps.py` (`ai_steps`) |
| Portál sportovce | účet, souhlasy (souhlas s testováním), sdílení s trenérem (čekající žádosti), dotazník (RPE v den měření), výsledky; nad kroky příští měření (termín, výzva po prošlém termínu, objednání) | `apps/portal/steps.py`, `apps/subjects/retest.py` |
| Portál trenéra | žádost o sdílení, potvrzení sportovcem, přehled týmu | `apps/portal/steps.py` |

Kapitola *Průvodci a připomínky* v *O aplikaci* říká totéž uživatelům.

Kroky všech částí, které se týkají přihlášeného účtu, skládá na jedno místo
**Asistentka** (tlačítko vpravo dole): přidá větu, proč na kroku záleží,
a tlačítko, které otevře stránku a šipkou ukáže místo. Viz
[asistentka.md](asistentka.md).

## Jak přidat kroky do nové části

1. Napište funkci `*_steps(...)`, která z dat složí seznam `step(...)`
   (`apps/core/steps.py`). Text kroku je jedna věta: co chybí, nebo co je
   hotové. Tlačítko vede přímo tam, kde se to řeší; kotva `#…` skáče na
   místo na stránce.
2. V pohledu dejte do kontextu `steps` (a `next_step`, když ho potřebují
   testy).
3. V šabloně vložte `{% steps steps heading="…" %}`; `compact=True` pro
   užší karty, `may_act=…` pro role jen ke čtení.
4. Napište test: pro každý krok stav „čeká“ i „hotovo“ a správný
   *Další krok*.
5. Má-li kroky ukazovat i Asistentka (části v `apps/assistant/todo.py`),
   přidejte každému kroku větu „proč“ do `WHY` – test asistentky to hlídá.
