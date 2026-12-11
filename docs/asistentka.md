# Asistentka

Asistentka je nápověda, která vede: poradí, co teď, ukáže, kde to je,
a odpoví na otázku k aplikaci. Otevře ji tlačítko vpravo dole na každé
stránce laboratoře (správce, laborant, metodik, výzkumník); portál sportovce
a trenéra ji nemá. Je to **program, ne člověk** – a má to u sebe napsané.

| Záložka | Co dělá | Jazykový model |
|---|---|---|
| **Co teď** | Nehotové kroky napříč aplikací, které se týkají vašeho účtu; u každého věta *proč* a tlačítko *… a ukázat*. | nepotřebuje |
| **Zeptat se** | Odpověď na otázku k aplikaci – z nápovědy. | nepotřebuje; s modelem pasáže shrne do krátké odpovědi |
| **Provedu vás** | Průvodce krok za krokem přes více stránek. | nepotřebuje |

**Asistentka sama nic nemění.** Radí a ukazuje; kliká vždy uživatel.

## Co teď

Asistentka nic nového nepočítá. Skládá kroky, které už jednotlivé části
aplikace počítají z dat (denní postup na Přehledu, stav pracoviště, metodika
testování, normy, pravidla, dotazníky, genetika – viz
[pruvodci.md](pruvodci.md)), a přidává k nim:

- větu **Proč** – k čemu krok je, pro člověka, který ho vidí poprvé;
- tlačítko **… a ukázat** – otevře stránku a zvýrazní místo, kde se krok řeší;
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
najedou na místo a obtáhnou ho modře s bublinou „Tady“. Na velkém monitoru
(od 1720 bodů šířky) se stránka vedle otevřeného panelu zúží a obojí je vidět
naráz; na menší obrazovce se panel při ukázání zavře, aby místo nezakrýval,
a znovu ho otevře tlačítko vpravo dole. Zvýraznění zruší *Rozumím* nebo
klávesa Esc.

## Provedu vás

Průvodce drží dole na stránce kartu: název kroku, co a proč tam udělat,
*Zpět*, *Další* a *Ukončit průvodce*. Stránku kroku otevře sám.

| Průvodce | Pro koho | Kroky |
|---|---|---|
| První nastavení pracoviště | správce | stav pracoviště, kolegové, sporty a baterie, testy a klíčové ukazatele, MDC, provoz a zálohy |
| Testovací den až zpráva | účet, který zadává měření | založit den, testovací den, zadat hodnoty, vytvořit zprávu, zkontrolovat souhrn, vydat |
| Nové pravidlo | účet, který nastavuje sporty | přehled pravidel, podmínka, text nálezu, uložit jako návrh, zapnout a vyzkoušet |
| Genová karta a schválení | správce, garant oblasti, určený metodik | varianty a karty, nová karta, průvodce kartou, revize, schválení garantem |
| Import z přístroje | účet, který zadává měření | nahrát export, sportovci v souboru, uložit, výsledek v testovacím dni |

Krok, který patří k záznamu (testovací den, zpráva, pravidlo, genová karta,
nahraný soubor), čeká, až si záznam otevřete: průvodce řekne kudy a to místo
zvýrazní. Jakmile na záznamu jste, přejde na krok sám. Kde jste skončili, si
průvodce pamatuje, dokud nezavřete okno prohlížeče.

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
| `tours.py` | průvodci (`TOURS`): krok = název, text, adresa nebo vzor adresy záznamu, selektor místa, volitelně cesta k záznamu |
| `targets.py` | stránky, na které smí odkázat odpověď (`TARGETS`), a které stránky patří ke kterému dokumentu a kapitole |
| `knowledge.py` | index nápovědy: pasáže z `docs/*.md`, z O aplikaci a z návodu ke genetice, hledání, bezpečné vykreslení |
| `answer.py` | dotaz: pasáže, podklad pro model, kontrola odpovědi (`clean`), vykreslení (`render`) |
| `views.py`, `urls.py` | panel, dotaz, vyzvednutí odpovědi, hodnocení, přehled pro správce |
| `models.py` | `AssistantQuestion` – záznam dotazu bez účtu |

Chování v prohlížeči je v `static/js/asistentka.js` (stav v `sessionStorage`),
vzhled v `static/css/app.css` (třídy `asist-…`), šablony
v `templates/assistant/`. Kroky stránky nese součástka `{% steps %}`
v atributech `data-asist-…`.

- **Nový krok postupu** potřebuje větu v `todo.WHY` – test to hlídá.
- **Nový průvodce nebo krok**: záznam v `tours.TOURS`; místo na stránce musí
  mít `id`. Test otevře každou stránku kroku a místo na ní hledá.
- **Nová stránka pro odkazy**: záznam v `targets.TARGETS` (s oprávněním)
  a případně v `DOC_TARGETS` nebo `ABOUT_TARGETS`.
- **Hledání** je bez diakritiky s hrubým českým kmenem; pasáž je část
  dokumentu pod nadpisem (nejvýš 1600 znaků). Části „Pro programátora“
  a vnitřní dokumenty se do indexu neberou. Stránka O aplikaci se pro index
  vykreslí šablonami, takže věty závislé na stavu (běží model?) odpovídají
  skutečnosti.
- Testy: `tests/test_asistentka.py`.
