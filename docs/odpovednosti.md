# Kdo za co odpovídá

*Metodika testování → Kdo za co odpovídá* (první záložka, `/nastaveni/odpovednosti/`).

Metodik musí mít jasno, jaké jsou kroky, v jakém pořadí jdou a kdo za který
odpovídá. Metodiku testování proto nastavují **dvě odpovědnosti** a každá má
**pevné pořadí kroků** – další krok stojí na předchozím. Souhrnný seznam na
jednom místě ukazuje, kdo za co odpovídá a co chybí; z téhož seznamu berou
úkoly postupy na stránkách metodiky, *Stav pracoviště* i Asistentka
(*Co teď*).

## Dva postupy

### Metodik testu – za produkty

1. **Produkt** – diagnostika, kterou laboratoř klientovi nabízí: co klient
   absolvuje, co dostane a které testy se měří (*Metodika testování →
   Produkty*, `docs/produkty.md`). Metodik odpovídá za své produkty; krok je
   hotový, když má každý produkt s testy popis pro klienta a – měří-li se
   jeho testy – odpovědného metodika.
2. **Testy** – testy jsou samostatné; metodik je přidá do svých produktů
   (stránka produktu → *Přidat test*), nebo založí nový test a zaškrtne,
   ve kterých produktech je.
3. **Ukazatele** – u každého testu v baterii jeden **klíčový** (hlavní
   číslo do zprávy, na kartu sportovce a do týmového přehledu).
4. **MDC** klíčových ukazatelů – bez ní zpráva neřekne „zlepšení“, jen že
   změnu nelze odlišit od chyby měření.
5. **Popisy pro klienta** (volitelné) – bez nich portál ukáže jen číslo.

Postup je nahoře na stránkách *Testy*, *Produkty*, *MDC* a *Popisy pro
klienta*.

### Metodik sportu – za sporty a zaměření

1. **Zaměření** – sport nebo jiné zaměření, které laboratoř testuje.
2. **Baterie** – sport **vybírá hotové testy** z katalogu (testy připravuje
   metodik testu).
3. **Nároky sportu** – které schopnosti ve sportu rozhodují (schválené).
4. **Postavení** – normy nebo cílová pásma, aby zpráva řekla, jestli je
   hodnota hodně, nebo málo.
5. **MDC pro sport** (volitelné) – jen když se pro sport liší od obecné MDC,
   kterou doplní metodik testu.
6. **Pravidla a poznatky** (volitelné) – pravidla, která nesednou kvůli
   chybějící MDC nebo normě, návrhy ke schválení, poznatky ke schopnostem.

Postup je nahoře na stránce *Zaměření a baterie*. Jeden sport podrobně
rozebere *Hodnocení sportu* (`docs/hodnoceni-sportu.md`) – odkazy kroků 4–6
vedou tam, na první sport, kde něco chybí.

Kroky se nikdy neodškrtávají ručně – stav plyne z dat (`docs/pruvodci.md`).
Volitelný krok nebrání tomu, aby postup hlásil „vše hotovo“.

## Kdo odpovídá

- **Správce** smí všechno a na začátku určí odpovědné: v *Kolegové →
  Přístup* vybere metodikovi sporty a produkty a zapne mu *nastavení
  testů* nebo *nastavení sportů*; u produktů to jde i v *Produktech*.
- Za **produkt** odpovídá aktivní metodik, který má produkt v rozsahu (všechny
  produkty, nebo vybrané) **a** zapnuté nastavení testů. Za **sport** aktivní
  metodik se sportem v rozsahu **a** zapnutým nastavením sportů. Metodik bez
  nastavení jen čte – za nic neodpovídá. Účet bez nastaveného přístupu má
  výchozí šablonu role.
- **Za co nikdo neodpovídá, nastavuje jen správce** – na stránce je to
  zvýrazněné jako jeho první úkol (produkt jen tehdy, když jsou jeho testy
  v bateriích). Pracoviště, které metodiky nemá, nastavuje celé správce
  a stránka to neukazuje jako chybu.
- Tatáž pravda (`access.Responsibility`) platí všude: jméno u testu na
  stránce Testy („metodik: …“), u sportu na stránce Zaměření a baterie,
  rozhodování o normách a MDC i kroky postupů.

## Stránka Kdo za co odpovídá

- **Nahoře** komu co patří: metodikovi jeho produkty a sporty, správci
  řádky bez odpovědného s odkazem do *Kolegové → Přístup*.
- **Vše / Jen moje**: *Jen moje* ukáže metodikovi jeho řádky – jeho seznam
  úkolů – a správci řádky, za které nikdo neodpovídá. U přepínače je, kolik
  řádků na přihlášeného čeká.
- **Produkty – metodik testu**: u produktu kdo odpovídá, zda má popis pro
  klienta (co klient absolvuje a dostane), kolik má testů
  (z toho v bateriích), kolik klíčových ukazatelů, kolik bez MDC a bez
  popisu, a co chybí – s odkazem tam, kde se to doplní (jeden test nebo
  ukazatel vede rovnou na něj). Počítají se jen testy v bateriích pracoviště:
  do zprávy jde jen ten; test mimo baterie se jen počítá.
- **Sporty a zaměření – metodik sportu**: z řetězu *Hodnocení sportu*
  (`apps/catalog/chain.py`) – baterie, nároky, postavení, MDC, pravidla, co
  čeká na schválení, poznatky – a další krok; odkaz vede na Hodnocení sportu.
- **Genetické oblasti** (garant, kdo upravuje karty, karty čekající na
  schválení) vidí správce, účet s genetikou a garant oblasti.
- **Knihovna článků** (kdo ji upravuje, články čekající na zařazení) vidí
  správce a účet, který smí knihovnu upravovat.
- Nad tabulkou produktů a sportů jsou kroky postupu jako štítky (✓ hotové).
- Stránka jen čte – nic se na ní nemění. Na vnějším vchodu se počítá bez
  interní reference a odkazy, které vedou jen do laboratoře (Kolegové), se
  nenabízejí.

## Postupy na stránkách

- U kroku je **Odpovídá: jméno** (u více lidí všechna jména, bez
  odpovědného „správce“). Když za krok přihlášený neodpovídá, je tam
  **Čeká na: jméno** a hlavní tlačítko se nenabízí; v hlavičce postupu
  *Další krok: … – čeká na: …*. Kam krok vede, je vidět i tak.
- Správce smí všechno – krok mu nikdy „nečeká“.
- Odkaz kroku vede na první místo, kde to chybí (např. jediný ukazatel bez
  MDC rovnou na jeho stránku MDC).

## Stav pracoviště a Asistentka

- *Nastavení → stav pracoviště* (správce): krok **Kdo za co odpovídá**
  (kolik produktů a sportů nemá odpovědného), **Postup metodika testu**
  a **Postup metodika sportu** (hotovo X z Y povinných kroků, další krok
  a kdo za něj odpovídá). Seznam se počítá jednou pro všechny tři kroky.
- Asistentka (*Co teď*): metodik s nastavením testů má skupinu *Postup
  metodika testu*, s nastavením sportů *Postup metodika sportu*; krok, za
  který odpovídá někdo jiný, je „čeká na: jméno“ bez odkazu. Správce má
  totéž ve skupině *Nastavení pracoviště*.

## Pro vývojáře

- `apps/core/access.py` – `Responsibility`: `for_family`, `for_sport`,
  `family_is_mine`, `sport_is_mine`, `active` (na pracovišti je aspoň jeden
  odpovědný metodik).
- `apps/catalog/responsibility.py` – řádky (`kind_rows`, `sport_rows`,
  `domain_rows`, `library_row`), `overview`, `only_mine`, postupy
  `test_lane` a `sport_lane` (krok má navíc `owner` a `mine`).
- `apps/catalog/responsibility_views.py`, šablony
  `templates/catalog/responsibilities.html`, `_responsibility_row.html`,
  `_lane_chips.html`; kroky `templates/core/_steps.html` (`owner`, `mine`).
- `apps/core/workplace.py` (`responsibility_step`, `lane_summaries`),
  `apps/assistant/todo.py` (skupiny `testy` a `sporty`).
- Testy: `tests/test_odpovednosti.py`.
