# Asistentka

Asistentka je nápověda, která vede: poradí, co teď, ukáže, kde to je,
a odpoví na otázku k aplikaci. Otevře ji tlačítko vpravo dole na každé
stránce laboratoře (správce, laborant, metodik, výzkumník); portál sportovce
a trenéra ji nemá. Je to **program, ne člověk** – a má to u sebe napsané.

| Záložka | Co dělá | Jazykový model |
|---|---|---|
| **Co teď** | Nehotové kroky napříč aplikací, které se týkají vašeho účtu; u každého věta *proč* a tlačítko *… a ukázat*. | nepotřebuje |
| **Zeptat se** | Odpověď na otázku k aplikaci – z nápovědy. | nepotřebuje; s modelem pasáže shrne do krátké odpovědi |
| **Provedu vás** | Průvodce krok za krokem přes více stránek: stránky otevírá sám a šipkou ukáže, kam kliknout. | nepotřebuje |

**Asistentka sama nic nemění.** Radí a ukazuje; kliká vždy uživatel.

## Co teď

Asistentka nic nového nepočítá. Skládá kroky, které už jednotlivé části
aplikace počítají z dat (denní postup na Přehledu, stav pracoviště, metodika
testování, normy, pravidla, dotazníky, genetika – viz
[pruvodci.md](pruvodci.md)), a přidává k nim:

- větu **Proč** – k čemu krok je, pro člověka, který ho vidí poprvé;
- tlačítko **… a ukázat** – otevře stránku a šipkou ukáže místo, kde se krok řeší;
- **Čeká na vás** – garantovi genetické oblasti: karty a pravidla s genotypem,
  které čekají na jeho schválení;
- **Na této stránce** – kroky právě otevřené stránky (testovací den, zpráva,
  karta sportovce…). Ty čte přímo ze stránky v prohlížeči; nikam se
  neposílají.

Co se komu ukáže, řídí oprávnění účtu (*Kolegové → Přístup*): laborant vidí
denní postup, metodik metodiku, normy, pravidla a dotazníky, správce navíc
nastavení pracoviště. Krok, který nastavuje správce, vidí ostatní bez
tlačítka. Výzkumník jen čte, kroky tedy nemá – zeptat se a nechat se provést
může.

## Ukázat kde

Tlačítka *… a ukázat* (v záložce Co teď i v odpovědích) otevřou stránku,
najedou na místo, obtáhnou ho modře a ukážou na něj **šipkou** s popiskem.
Na velkém monitoru (od 1720 bodů šířky) se stránka vedle otevřeného panelu
zúží a obojí je vidět naráz; na menší obrazovce se panel při ukázání zavře,
aby místo nezakrýval, a znovu ho otevře tlačítko vpravo dole. Šipku zruší
*Rozumím* nebo klávesa Esc.

## Provedu vás

Průvodce **nikdy neřekne „jděte někam“**. Stránku kroku otevře sám a šipkou
ukáže na přesné tlačítko, odkaz nebo pole. Dole na stránce drží kartu: název
kroku, co tam udělat, *Zpět*, *Další* (nebo *Přeskočit*) a *Ukončit průvodce*.

Šipka říká, co s místem udělat:

| Popisek u šipky | Co udělat | Jak jde průvodce dál |
|---|---|---|
| **Klikněte sem** | kliknout na ukázané tlačítko nebo odkaz | sám, hned po kliknutí |
| **Vyplňte tady**, **Vyberte tady** | vyplnit pole, vybrat ze seznamu | sám, jakmile je vybráno (sportovec, soubor, test); jinak tlačítkem *Další* |
| **Tady** | jen se podívat | tlačítkem *Další* |

**Ukládá a zakládá vždy uživatel** – asistentka sama nic nemění. Otevřít
stránku ale smí, proto *Další* funguje i tam, kde šipka ukazuje na odkaz.
Krok s tlačítkem, které něco uloží, jde *Přeskočit*: další kroky pak průvodce
ukáže na posledním záznamu, na který účet smí, a řekne to („Ukazuji na
posledním testovacím dni.“). Videa průvodce nepoužívá: šipka ukazuje na
skutečné stránce s vašimi daty, takže nezastará a rovnou se podle ní kliká.

| Průvodce | Pro koho | Kroky |
|---|---|---|
| První nastavení pracoviště | správce | stav pracoviště, účet kolegy a jeho přístup, sport a baterie, testy a klíčové ukazatele, MDC, zálohy |
| Testovací den až zpráva | účet, který zadává měření | vybrat sportovce, vybrat testy, založit den, otevřít test, zapsat a uložit hodnoty, vytvořit zprávu, souhrn, vydání |
| Nové pravidlo | účet, který nastavuje sporty | nové pravidlo, název, podmínka, text nálezu, uložit, otevřít své pravidlo, vyzkoušet a zapnout |
| Genová karta a schválení | správce, garant oblasti, určený metodik | nová karta, varianta, založit kartu, první krok karty, přehled kroků, revize, úkol revize, souhrn, schválení |
| Import z přístroje | účet, který zadává měření | vybrat soubor, načíst, sportovci v souboru, uložit, kam se zapsalo, testovací dny |

### Aby průvodce neskončil ve slepé uličce

- **Sportovec ještě není v aplikaci.** Na pracovišti bez sportovce začne
  průvodce *Testovací den až zpráva* jeho založením. Jinde je na kartě kroku
  *Vyberte sportovce* tlačítko **Sportovec ještě není v aplikaci** a ve
  formuláři dne odkaz *Založit nového sportovce*; po založení se formulář dne
  vrátí se sportovcem už vybraným.
- **Den bez testů** (sport nemá baterii): průvodce ukáže na *Přidat test*.
- **Přístroj, který aplikace nezná:** tlačítko **Aplikace můj přístroj
  nezná** ukáže na *Přidat přístroj*; po jeho uložení průvodce pokračuje
  nahráním souboru.
- **Nepovedlo se** (soubor aplikace nepoznala, chybí povinný údaj): chybovou
  hlášku aplikace karta průvodce zopakuje a vrátí se ke kroku, který je
  potřeba udělat znovu.
- **Stránka mimo průvodce:** průvodce nikam netahá. Počká s kartou *Průvodce
  čeká* a tlačítkem *Pokračovat v průvodci*; když se na stránku průvodce
  vrátíte sami, chytí se sám.

Kroky navíc („odbočky“) se nečíslují – karta místo čísla kroku ukáže jejich
jméno (*nový sportovec*, *den bez testů*, *nový přístroj*). Kde jste skončili,
si průvodce pamatuje, dokud nezavřete okno prohlížeče.

## Zeptat se

Otázku napište vlastními slovy. Asistentka:

1. **najde v nápovědě pasáže**, které k otázce patří – v dokumentaci
   (složka `docs/`), na stránce *O aplikaci* a v návodu ke genetice. Ukáže je
   vždy, i s tlačítky na stránky, kde se to dělá;
2. **běží-li jazykový model**, složí z pasáží krátkou odpověď s čísly pasáží
   [1], [2] a s odkazy *otevřít a ukázat*. Odpověď se píše na pozadí a panel
   si ji vyzvedne sám;
3. bez modelu, nebo když model neodpoví, zůstanou pasáže.

Když v nápovědě nic není, řekne to a nabídne poslat *Připomínku* správci.
O sportovcích asistentka nic neví a výsledky nevykládá – to dělá zpráva
a diagnostik.

### Co jazykový model dostane

Platí stejné pravidlo jako u souhrnů zpráv: model běží na počítači laboratoře
nebo v síti pracoviště; cloudový model aplikace použije jen ve zkušebním
provozu se smyšlenými daty.

| Model dostane | Model nedostane |
|---|---|
| otázku tak, jak byla napsána | jméno ani účet tazatele |
| nalezené pasáže nápovědy | nic o sportovcích: jména, kódy, výsledky, genotypy |
| roli účtu a adresu stránky, odkud otázka přišla | obsah otevřené stránky a kroky záznamu |
| názvy nehotových kroků nastavení s počty | texty kroků |
| seznam stránek, na které účet smí | |

Do otázky proto **nepište jména sportovců ani jejich výsledky**.

### Pojistky

- Model smí odkázat jen značkou stránky ze seznamu, na který má účet
  oprávnění. Neznámou značku, cizí adresu i číslo pasáže, kterou nedostal,
  aplikace z odpovědi odstraní.
- Odpovídá jen z pasáží; co v nich není, má říct, že neví.
- Odpověď i pasáže se před zobrazením zbaví značek HTML.

### Otázky se ukládají bez jména

Každá otázka se uloží **bez účtu**: text, stránka, odkud přišla, které pasáže
se našly, odpověď a jestli pomohla (*Pomohlo? Ano / Ne*). Odpověď si vyzvedne
jen prohlížeč, který se ptal. Správce má přehled *Dotazy asistentce* (odkaz
v panelu v záložce Zeptat se): na co se lidé ptají, kde asistentka nevěděla
a co nepomohlo.

## Jak asistentku zlepšit

Odpovídá jen z nápovědy, takže se zlepšuje doplněním nápovědy:

1. v přehledu *Dotazy asistentce* najděte otázky bez odpovědi a s „nepomohlo“;
2. odpověď doplňte do příslušného dokumentu v `docs/`, nebo na stránku
   *O aplikaci* – časté otázky jsou tam samostatné pasáže s otázkou v nadpisu,
   takže se hledají nejlíp;
3. po aktualizaci aplikace si asistentka nápovědu načte znovu sama.

## Obrázek

Obrázek asistentky jsou dva soubory ve `static/img/asistentka/`:
`postava.webp` (hlavička panelu) a `tvar.webp` (tlačítko). Vznikly
z fotografie, kterou dodalo pracoviště (12/2026); pozadí bylo odstraněno.
Práva k fotografii si pracoviště ověřuje samo – u snímku z fotobanky je
potřeba licence, která dovolí použití v aplikaci. Jiný obrázek = nahradit oba
soubory (průhledné pozadí, postava od ramen nahoru).

## Pro programátora

Aplikace `apps/assistant`:

| Soubor | Co dělá |
|---|---|
| `todo.py` | „Co teď“: části (`SECTIONS`), věty proč (`WHY`), `overview(user)`, `waiting_for(user)` |
| `tours.py` | průvodci (`TOURS`): krok = stránka (název adresy nebo vzor adresy záznamu), přesný prvek (selektor) a druh (podívat, kliknout, vyplnit); odbočky (`side`, `offer`), začátek podle účtu (`start`), poslední záznam v rozsahu účtu (`example`) |
| `targets.py` | stránky, na které smí odkázat odpověď (`TARGETS`), a které stránky patří ke kterému dokumentu a kapitole |
| `knowledge.py` | index nápovědy: pasáže z `docs/*.md`, z O aplikaci a z návodu ke genetice, hledání, bezpečné vykreslení |
| `answer.py` | dotaz: pasáže, podklad pro model, kontrola odpovědi (`clean`), vykreslení (`render`) |
| `views.py`, `urls.py` | panel, dotaz, vyzvednutí odpovědi, hodnocení, přehled pro správce, adresa příkladu záznamu pro průvodce |
| `models.py` | `AssistantQuestion` – záznam dotazu bez účtu |

Chování v prohlížeči je v `static/js/asistentka.js` (stav v `sessionStorage`),
vzhled v `static/css/app.css` (třídy `asist-…`), šablony
v `templates/assistant/`. Kroky stránky nese součástka `{% steps %}`
v atributech `data-asist-…`.

- **Nový krok postupu** potřebuje větu v `todo.WHY` – test to hlídá.
- **Nový průvodce nebo krok**: záznam v `tours.TOURS`. Cíl šipky je selektor
  přesného prvku a začíná kotvou (`#…`) nebo `main ` – jinak by se mohl splést
  s odkazem v menu (prohlížeč bere první shodu). Krok na záznamu (vzor adresy
  `^/…/\d+/$`) potřebuje druh v `KINDS` a funkci v `EXAMPLES`, která vrátí
  poslední takový záznam **v rozsahu účtu**. Test otevře každou stránku kroku
  a prvek na ní hledá; že šipka je v okně, míří na cíl a karta nic nezakrývá,
  ověřuje průchod v prohlížeči.
- **Odbočka** (`side="jméno"`): kroky mimo hlavní řadu a číslování. Stojí před
  krokem, který připravují. Průvodce na ně jde tlačítkem z předchozího kroku
  (`offer`), sám od sebe, když krok za nimi nemá na co ukázat a ony ano (cíl
  s podmínkou, např. `[data-prvni]` na dni bez testů), nebo když tam uživatel
  dojde. Kroky mohou záviset na účtu (`Tour.steps` jako funkce) a průvodce
  může začínat jinde než prvním krokem (`Tour.start`).
- **Hláška aplikace** nese `data-hlaska` (šablona `base.html`); chybovou hlášku
  karta průvodce zopakuje – čte ji jen ze stránky, nikam ji neukládá.
- **Nová stránka pro odkazy**: záznam v `targets.TARGETS` (s oprávněním)
  a případně v `DOC_TARGETS` nebo `ABOUT_TARGETS`.
- **Hledání** je bez diakritiky s hrubým českým kmenem; pasáž je část
  dokumentu pod nadpisem (nejvýš 1600 znaků). Části „Pro programátora“
  a vnitřní dokumenty se do indexu neberou. Stránka O aplikaci se pro index
  vykreslí šablonami, takže věty závislé na stavu (běží model?) odpovídají
  skutečnosti.
- Testy: `tests/test_asistentka.py`.
