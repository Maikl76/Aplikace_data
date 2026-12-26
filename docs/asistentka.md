# Asistentka

Asistentka je nápověda, která vede: poradí, co teď, ukáže, kde to je,
a odpoví na otázku k aplikaci. Otevře ji tlačítko vpravo dole na každé
stránce laboratoře (správce, laborant, metodik, výzkumník); portál klienta
a trenéra ji nemá. Je to **program, ne člověk** – a má to u sebe napsané.

| Záložka | Co dělá | Jazykový model |
|---|---|---|
| **Co teď** | Nehotové kroky napříč aplikací, které se týkají vašeho účtu; u každého věta *proč* a tlačítko *… a ukázat*. | nepotřebuje |
| **Zeptat se** | Odpověď na otázku k aplikaci – z nápovědy. | nepotřebuje; s modelem pasáže shrne do krátké odpovědi a najde i otázku položenou jinými slovy |
| **Provedu vás** | Průvodce krok za krokem přes více stránek: stránky otevírá sám a šipkou ukáže, kam kliknout. | nepotřebuje |

**Asistentka sama nic nemění.** Radí a ukazuje; kliká vždy uživatel.

Kde to pracoviště zapne, jde s asistentkou i **mluvit** – hlasem ovládat průvodce,
nadiktovat otázku a nechat si kroky číst nahlas (část [Hlas](#hlas)).

## Co teď

Asistentka nic nového nepočítá. Skládá kroky, které už jednotlivé části
aplikace počítají z dat (denní postup na Přehledu, co čeká na správce, metodika
testování, genetika – viz [pruvodci.md](pruvodci.md)), a přidává k nim (v metodice je vždy jen
jeden další krok u produktů, viz [odpovednosti.md](odpovednosti.md)):

- větu **Proč** – k čemu krok je, pro člověka, který ho vidí poprvé;
- tlačítko **… a ukázat** – otevře stránku a šipkou ukáže místo, kde se krok řeší;
- **Čeká na vás** – garantovi genů: návrhy kolegů, upravené odborné karty
  a pravidla s genotypem, o kterých má rozhodnout;
- **Na této stránce** – kroky právě otevřené stránky (testovací den, zpráva,
  karta klienta…). Ty čte přímo ze stránky v prohlížeči; nikam se
  neposílají.

Co se komu ukáže, řídí oprávnění účtu (*Nastavení → Kolegové*): laborant vidí
denní postup, metodik svoje produkty, články, které čekají, a sporty, správce to,
co má udělat právě on (*Čeká na správce*, [nastaveni.md](nastaveni.md)). Krok, který nastavuje správce, vidí ostatní bez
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
| **Vyplňte tady**, **Vyberte tady** | vyplnit pole, vybrat ze seznamu | sám, jakmile je vybráno (klient, soubor, test); jinak tlačítkem *Další* |
| **Tady** | jen se podívat | tlačítkem *Další* |

**Ukládá a zakládá vždy uživatel** – asistentka sama nic nemění. Otevřít
stránku ale smí, proto *Další* funguje i tam, kde šipka ukazuje na odkaz.
Krok s tlačítkem, které něco uloží, jde *Přeskočit*: další kroky pak průvodce
ukáže na posledním záznamu, na který účet smí, a řekne to („Ukazuji na
posledním testovacím dni.“). Videa průvodce nepoužívá: šipka ukazuje na
skutečné stránce s vašimi daty, takže nezastará a rovnou se podle ní kliká.

| Průvodce | Pro koho | Kroky |
|---|---|---|
| První nastavení pracoviště | správce | nový kolega a co bude smět, produkty, články, další nastavení metodiky, zálohy |
| Připravit produkt | účet, který nastavuje testy | otevřít produkt, tři kroky produktu, hlavní tlačítko, čtyři otázky u výsledku, ukázka zprávy, použít a dál |
| Článek do zpráv | účet, který upravuje články | nahrát článek, co jsme v něm našli, vlastní informace, hotovo, co zpráva umí |
| Testovací den až zpráva | účet, který zadává měření | vybrat klienta, vybrat testy, založit den, otevřít test, zapsat a uložit hodnoty, připravit zprávu, tři otázky, náhled, vydat |
| Vydání zprávy | účet, který připravuje zprávy | kdo čeká, tři otázky, náhled, vydat a další, kde zprávu najít |
| Složitější pravidlo | účet, který nastavuje testy nebo sporty | nové pravidlo, název, podmínka, text nálezu, uložit, otevřít své pravidlo, vyzkoušet a zapnout |
| Připravit gen | správce, garant, určený metodik | otevřít gen, čtyři otázky, ukázka zprávy, přečíst text, použít a dál |
| Genetika klienta | účet s přístupem ke genetice | klienti, tři kroky, co je na řadě, jedno hlavní tlačítko |
| Import z přístroje | účet, který zadává měření | vybrat soubor, kdo to je, sedí den a hodnoty, uložit, hotovo; jasný soubor se uloží hned a průvodce kontrolu přeskočí |

### Aby průvodce neskončil ve slepé uličce

- **Klient ještě není v aplikaci.** Na pracovišti bez klienta začne
  průvodce *Testovací den až zpráva* jeho založením. Jinde je na kartě kroku
  *Vyberte klienta* tlačítko **Klient ještě není v aplikaci** a ve
  formuláři dne odkaz *Založit nového klienta*; po založení se formulář dne
  vrátí s klientem už vybraným.
- **Den bez testů** (sport nemá balíček): průvodce ukáže na *Přidat test*.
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
jméno (*nový klient*, *den bez testů*, *nový přístroj*). Kde jste skončili,
si průvodce pamatuje, dokud nezavřete okno prohlížeče.

## Zeptat se

Otázku napište vlastními slovy. Asistentka:

1. **najde v nápovědě pasáže**, které k otázce patří – na stránce *O aplikaci*
   (hlavně v jejích *Častých otázkách*), v dokumentaci (složka `docs/`)
   a v návodu ke genetice. Ukáže je vždy, i s tlačítky *otevřít a ukázat* na
   stránky, kde se to dělá;
2. **běží-li jazykový model**, složí z pasáží krátkou odpověď s čísly pasáží
   [1], [2] a s odkazy *otevřít a ukázat*. Odpověď se píše na pozadí a panel
   si ji vyzvedne sám;
3. bez modelu, nebo když model neodpoví, zůstanou pasáže – první je rozbalená.

Když v nápovědě nic není, řekne to a nabídne poslat *Připomínku* správci.
O klientech asistentka nic neví a výsledky nevykládá – to dělá zpráva
a diagnostik.

### Jak hledá

Hledá se podle slov otázky, bez ohledu na diakritiku a tvar slova (*zprávu*,
*zprávy*, *zprávě* je totéž; stejně *kolegyně* a *kolega*, *vytisknu* a *tisk*,
*mobil* a *telefon*). Nejvíc váží shoda s nadpisem pasáže. Proto má nápověda
tři druhy malých pasáží s přesným nadpisem:

- **častá otázka** na stránce *O aplikaci* – otázka je nadpis, odpověď text.
  K otázce patří i **slova navíc**, kterými se na totéž lidé ptají (na stránce
  nejsou vidět) a **stránka**, kterou asistentka nabídne otevřít;
- **pojmenovaná odrážka** kapitoly (*Smazat testovací den:* …) – tučné návěští
  je nadpis;
- **oddíl dokumentu** ve složce `docs/`.

Hledání podle slov najde otázku položenou slovy nápovědy nebo slovy navíc.
Na **popis situace** jinými slovy – tazatel neřekne, co chce v aplikaci
udělat, ale co se mu stalo – samo nestačí. Proto:

- **běží-li jazykový model** a hledání si není jisté (nadpis první pasáže
  neobsahuje všechna slova otázky, nebo se nenašlo nic), model nejdřív
  **vybere z častých otázek** nejvýš tři, které k dotazu patří. Dostane jen
  dotaz a znění otázek, odpoví čísly; vybrané otázky jdou mezi pasáže první
  a z nich se pak skládá odpověď. Cokoli jiného než čísla ze seznamu aplikace
  zahodí a zůstane hledání podle slov. Je to jedno krátké volání navíc (do
  30 sekund); u otázky položené slovy nápovědy se nedělá;
- **bez modelu** pomůže ptát se slovy, která v aplikaci vidíte (název stránky,
  tlačítka, pojmu).

### Co jazykový model dostane

Platí stejné pravidlo jako u textů zpráv: model běží na počítači laboratoře
nebo v síti pracoviště; cloudový model aplikace použije jen ve zkušebním
provozu se smyšlenými daty.

| Model dostane | Model nedostane |
|---|---|
| otázku tak, jak byla napsána | jméno ani účet tazatele |
| nalezené pasáže nápovědy | nic o klientech: jména, kódy, výsledky, genotypy |
| roli účtu a adresu stránky, odkud otázka přišla | obsah otevřené stránky a kroky záznamu |
| názvy nehotových kroků nastavení s počty | texty kroků |
| seznam stránek, na které účet smí | |

Při **výběru časté otázky** dostane model ještě méně: jen otázku a znění
častých otázek z nápovědy – ani roli, ani stránku.

Do otázky proto **nepište jména klientů ani jejich výsledky**.

### Pojistky

- Model smí odkázat jen značkou stránky ze seznamu, na který má účet
  oprávnění. Neznámou značku, cizí adresu i číslo pasáže, kterou nedostal,
  aplikace z odpovědi odstraní.
- Odpovídá jen z pasáží; co v nich není, má říct, že neví.
- Odpověď i pasáže se před zobrazením zbaví značek HTML.
- Z výběru časté otázky se berou jen čísla ze seznamu. Když model odpoví větou,
  vysvětlováním nebo neodpoví včas, nevybere se nic a platí hledání podle slov.

### Otázky se ukládají bez jména

Každá otázka se uloží **bez účtu**: text, stránka, odkud přišla, které pasáže
se našly, odpověď a jestli pomohla (*Pomohlo? Ano / Ne*). Odpověď si vyzvedne
jen prohlížeč, který se ptal. Správce má přehled *Dotazy asistentce* (*Nastavení → Další
nastavení*, odkaz je i v panelu v záložce Zeptat se): na co se lidé ptají,
z které pasáže odpověď vyšla, kde asistentka nevěděla a co nepomohlo. Štítek
*vybral model* u pasáže znamená, že ji hledání podle slov nenašlo a vybral ji
až jazykový model.

## Hlas

S asistentkou jde mluvit: hlasem **ovládat průvodce**, **nadiktovat otázku** a nechat si
kroky a odpovědi **číst nahlas**. Hlas je vypnutý, dokud ho pracoviště nezapne (níže);
potom si ho každý zapíná sám tlačítkem *Zapnout hlas* v panelu asistentky. Asistentka
dál nic nemění – povel jen zmáčkne tlačítko, které na kartě průvodce máte.

### Jak se s ní mluví

Mikrofon poslouchá stále, tlačítko se nedrží. Aby asistentka nereagovala na běžný hovor
v laboratoři, platí tři pravidla:

- na **oslovení** „Asistentko, …“ reaguje vždy. Oslovení patří na začátek věty (krátké
  „Co teď, asistentko?“ projde také); věta, která o asistentce jen mluví, oslovení není;
- když běží průvodce, stačí samotné **„další“**, **„zpět“**, **„přeskočit“**, **„ukončit“**
  a „zopakuj“ – ale jen jako celá věta. „Další pokus bude lepší“ povel není;
- všechno ostatní zahodí.

| Řeknete | Stane se |
|---|---|
| „další“ · „zpět“ · „přeskočit“ · „ukončit“ | zmáčkne stejné tlačítko na kartě průvodce |
| „zopakuj“ | přečte krok znovu |
| popisek tlačítka na kartě, třeba „klient není v aplikaci“ | zmáčkne to tlačítko |
| „Asistentko, proveď mě testovacím dnem“ (nastavením pracoviště, novým pravidlem, přípravou genu, genetikou klienta, importem) | spustí průvodce |
| „Asistentko, co teď?“ | otevře záložku Co teď |
| „Asistentko,“ a otázka vlastními slovy | otázka se ukáže v poli a **čeká na potvrzení**: „ano“ ji odešle, „zrušit“ zahodí. Sama se neodešle |
| jen „Asistentko.“ | čeká: věta, kterou řeknete do 8 s, patří jí |
| „Asistentko, nemluv“ · „Asistentko, čti nahlas“ | vypne · zapne čtení nahlas |
| „Asistentko, zavři se“ · „Asistentko, otevři se“ | zavře · otevře panel |
| „Asistentko, vypni hlas“ | vypne mikrofon |

Krok, kde se něco ukládá nebo zakládá, hlas **neodklikne**. Na „další“ odpoví, že je krok
na vás: kliknout na ukázané místo, nebo říct „přeskočit“.

Nadiktovaná otázka se **nikdy neodešle sama** – kdyby asistentka vzala za otázku cizí větu,
nesmí se bez potvrzení uložit. Na „ano“ čeká 20 sekund („ano“ zazní v laboratoři i jinak);
potom otázka zůstane v poli a odeslat ji jde tlačítkem *Zeptat se*, nebo ji říct znovu.

### Co se děje s řečí

- **V laboratoři se řeč přepisuje v počítači, na kterém aplikace běží** (model Whisper).
  Nahrávka jde jen z prohlížeče do aplikace – na počítači laboratoře tedy počítač vůbec
  neopustí. Žádná cizí služba ji nedostane, neukládá se na disk a po přepsání se zahodí.
- Přepíše se každá věta, kterou mikrofon zachytí – i hovor s klientem. Věta, která není
  oslovením ani povelem průvodce, se **zahodí hned po přepsání**: nevrací se do prohlížeče,
  neukládá se a nepíše se do protokolu.
- Uloží se jen **nadiktovaná otázka, kterou potvrdíte** („ano“ nebo tlačítkem), a to
  stejně jako napsaná – bez jména účtu. Ani do ní neříkejte jména klientů a jejich výsledky.
- Že mikrofon poslouchá, ukazuje modrý štítek **Poslouchám** u tlačítka asistentky.
  Kliknutím na něj hlas vypnete; po 20 minutách bez oslovení se vypne sám. Zapnutí platí
  jen pro okno prohlížeče, ve kterém jste hlas zapnuli.
- Při čtení nahlas se neposlouchá – asistentka by slyšela sama sebe. Povel proto řekněte,
  až domluví (nebo klikněte).
- **Schovaná stránka neposlouchá**: když je aplikace v jiné záložce nebo je její okno
  zakryté či minimalizované, řeč se nezpracovává. Po návratu poslech pokračuje.
- Stálý zvuk v místnosti (trenažér, větrák, rádio) si poslech po chvíli vezme jako klidovou
  hladinu – mluvit je pak potřeba zřetelně hlasitěji než on.

Lidi v laboratoři je slušné upozornit, že je zapnutý mikrofon.

### Čtení nahlas

Kroky průvodce a odpovědi čte místní hlas Piper. Český hlas je mužský („Jirka“); jiný
český hlas pro Piper v době psaní k dispozici nebyl. Čte jen krok průvodce a odpověď na
otázku – ne pasáže nápovědy ani hlášky aplikace. Vypíná se zaškrtávátkem *číst nahlas*
nebo větou „Asistentko, nemluv“.

### Zapnutí na počítači laboratoře

1. Spusťte **`zapnout-hlas.bat`** (jednou; potřebuje internet). Nainstaluje knihovny pro
   řeč, stáhne model řeči a hlas (asi 0,6 GB do složky `hlas/` vedle aplikace), zapíše do
   `.env` `VOICE_STT=local` a `VOICE_TTS=piper` a **hlas vyzkouší**: hlas řekne pět vět,
   přepis je přepíše a příkaz ukáže, jestli jim rozuměl a jak dlouho to trvalo.
2. Zavřete okno aplikace a spusťte ji znovu přes `spustit.bat`.
3. V aplikaci otevřete asistentku a dejte *Zapnout hlas*. Prohlížeč se jednou zeptá na
   mikrofon.

Mikrofon prohlížeč povolí jen na počítači, kde aplikace běží (`http://localhost:8000`),
nebo přes zabezpečené připojení. **Na tabletech v síti laboratoře (`http://192.168…`) hlas
zapnout nejde** – asistentka to při pokusu řekne.

| Nastavení v `.env` | Význam |
|---|---|
| `VOICE_STT` | `off` (výchozí) · `local` – přepis v počítači, na kterém aplikace běží · `browser` – rozpoznává prohlížeč |
| `VOICE_TTS` | `off` (výchozí) · `piper` – místní hlas · `browser` – hlas prohlížeče |
| `WHISPER_MODEL` | `small` (výchozí). Když přepis plete, zkuste `medium` (přesnější, pomalejší) a spusťte `zapnout-hlas.bat` znovu |
| `WHISPER_THREADS` | kolik jader procesoru smí přepis použít (výchozí polovina, nejvýš 4) |
| `PIPER_VOICE` | hlas pro čtení (výchozí `cs_CZ-jirka-medium`) |
| `VOICE_DIR` | kam se modely ukládají (výchozí `hlas/`) |

Přepis zatěžuje procesor a při stálém hovoru v místnosti přepisuje pořád. Úseky řeči se
přepisují po jednom a čekat smí jen ten poslední, takže aplikaci nezahltí; na slabším
počítači ale hlas při měření raději vypínejte.

### Zkušební provoz (PythonAnywhere)

Model řeči tam nepoběží. V `.env` nastavte `VOICE_STT=browser` a `VOICE_TTS=browser`: řeč
pak rozpoznává prohlížeč (Chrome, Edge). **Nahrávka se přitom posílá na servery výrobce
prohlížeče** – asistentka to při zapnutí řekne, a hlas je proto určený jen pro zkušební
provoz se smyšlenými daty. Aplikace dostane jen rozpoznaný text a zachází s ním stejně:
reaguje na oslovení, zbytek zahodí.

### Co je a není ověřeno

Výklad řeči, oprávnění a chování v prohlížeči (stálý poslech, povely, otázka, čtení) hlídají
testy a průchod v prohlížeči s náhradním mikrofonem. **Se skutečnými modely (Whisper,
Piper) a skutečným mikrofonem** se hlas ověřuje až na počítači laboratoře – k tomu je
zkouška na konci `zapnout-hlas.bat` (jde spustit i samostatně:
`python manage.py pripravit_hlas --jen-zkouska`). Jak dobře přepis rozumí češtině v hluku
laboratoře a odborným zkratkám, ukáže až provoz.

Licence: knihovna pro přepis (faster-whisper) je pod licencí MIT, Piper pod GPL-3.0.
Pro vnitřní použití pracoviště z toho nic neplyne; kdyby se aplikace předávala dál jako
celek i s hlasem, je potřeba licenci Piperu posoudit.

## Jak asistentku zlepšit

Odpovídá jen z nápovědy, takže se zlepšuje doplněním nápovědy:

1. v přehledu *Dotazy asistentce* najděte otázky **bez odpovědi**,
   s **„nepomohlo“** a ty, kde pasáž **vybral model** (hledání podle slov ji
   nenašlo);
2. když odpověď v nápovědě je, ale lidé se ptají jinými slovy, doplňte ta slova
   k časté otázce (slova navíc). Když odpověď chybí, přidejte novou častou
   otázku: otázka tak, jak ji lidé kladou, odpověď ve dvou až čtyřech větách
   s přesnými názvy tlačítek, slova navíc a stránka, kterou má asistentka
   nabídnout. Delší výklad patří do kapitoly stránky *O aplikaci* nebo do
   dokumentu v `docs/`;
3. po aktualizaci aplikace si asistentka nápovědu načte znovu sama.

Časté otázky jsou v souboru `templates/core/about.html` (oddíl *Časté otázky*):

```html
<details data-slova="přešlap nepovedl uklouzl zkažený" data-cil="testovani">
  <summary>Jak označím pokus jako neplatný?</summary>
  <p>Při zadávání zaškrtněte nad sloupcem pokusu <em>neplatný</em> …</p>
</details>
```

`data-slova` jsou slova navíc (nejsou vidět, hledá se podle nich v asistentce
i v poli *Hledat v nápovědě*), `data-cil` klíč stránky ze seznamu v
`apps/assistant/targets.py`.

### Měření

Jestli úprava pomohla, řekne příkaz (nic neukládá):

```
python manage.py zkouska_asistentky            # hledání podle slov, všechny sady
python manage.py zkouska_asistentky --vypis    # i otázky, kde správná pasáž není první
python manage.py zkouska_asistentky --model    # situační sada i s výběrem modelem
```

Zkušební otázky (286, smyšlené) jsou v `apps/assistant/trial_questions.py`
ve čtyřech sadách. Stav 12/2026, hledání podle slov – správná pasáž první /
mezi prvními třemi:

| Sada | Otázek | První | Do tří |
|---|---|---|---|
| ladicí (slovy blízkými nápovědě) | 142 | 100 % | 100 % |
| kontrolní (hovorově, překlepy, bez diakritiky) | 60 | 93 % | 100 % |
| čerstvá (psaná po ladění) | 54 | 98 % | 98 % |
| situační (popis situace, ne funkce) | 30 | 40 % | 50 % |

První tři sady hlídá test (`tests/test_napoveda_otazky.py`) – úprava nápovědy
ani hledání je nesmí zhoršit. Situační sada se schválně neladí: ukazuje, kolik
zvládne samotné hledání podle slov, a je to důvod, proč u takových otázek
vybírá jazykový model. Jak dobře vybírá **skutečný** model, ukáže až
`--model` tam, kde model běží (jedno krátké volání na otázku, u které si
hledání není jisté); při vývoji to ověřeno nebylo – jen s náhradním modelem,
že vybraná otázka jde první a že nejasná odpověď nic nezmění.

## Obrázek

Obrázek asistentky jsou dva soubory ve `static/img/asistentka/`:
`postava.webp` (hlavička panelu) a `tvar.webp` (tlačítko). Vznikly
z obrázku, který dodalo pracoviště (12/2026); pozadí bylo odstraněno.
Podle pracoviště je obrázek **vygenerovaný modelem Gemini (Google)** – není to
fotografie skutečné osoby ani snímek z fotobanky – a Google si na vygenerované
obrázky práva nenárokuje. Jiný obrázek = nahradit oba soubory (průhledné
pozadí, postava od ramen nahoru); u fotografie nebo snímku z fotobanky je
potřeba svolení, případně licence, která dovolí použití v aplikaci.

## Pro programátora

Aplikace `apps/assistant`:

| Soubor | Co dělá |
|---|---|
| `todo.py` | „Co teď“: části (`SECTIONS`), věty proč (`WHY`), `overview(user)`, `waiting_for(user)` |
| `tours.py` | průvodci (`TOURS`): krok = stránka (název adresy nebo vzor adresy záznamu), přesný prvek (selektor) a druh (podívat, kliknout, vyplnit); odbočky (`side`, `offer`), začátek podle účtu (`start`), poslední záznam v rozsahu účtu (`example`) |
| `targets.py` | stránky, na které smí odkázat odpověď (`TARGETS`), a které stránky patří ke kterému dokumentu a kapitole |
| `knowledge.py` | index nápovědy: pasáže z `docs/*.md`, z O aplikaci (kapitola, pojmenovaná odrážka, častá otázka se slovy `data-slova` a stránkami `data-cil`) a z návodu ke genetice; hledání (kmeny slov, společné tvary `SAME`, váha nadpisu), `faq()`, `confident()`, bezpečné vykreslení |
| `answer.py` | dotaz: pasáže, výběr časté otázky modelem (`pick`, `with_picked`), podklad pro model, kontrola odpovědi (`clean`), vykreslení (`render`) |
| `trial.py`, `trial_questions.py` | zkušební otázky a měření hledání (`measure`); příkaz `zkouska_asistentky` |
| `views.py`, `urls.py` | panel, dotaz, vyzvednutí odpovědi, hodnocení, přehled pro správce, adresa příkladu záznamu pro průvodce, hlas |
| `voice.py` | hlas: výklad toho, co bylo řečeno (`interpret`), přepis (`transcribe`, Whisper), čtení (`synthesize`, Piper), připravenost (`warm_up`) |
| `management/commands/pripravit_hlas.py` | stažení modelů řeči, zapnutí v `.env`, zkouška okruhu hlas → přepis → výklad |
| `models.py` | `AssistantQuestion` – záznam dotazu bez účtu |

Chování v prohlížeči je v `static/js/asistentka.js` (stav v `sessionStorage`),
vzhled v `static/css/app.css` (třídy `asist-…`), šablony
v `templates/assistant/`. Kroky stránky nese součástka `{% steps %}`
v atributech `data-asist-…`. Hlas je v `static/js/asistentka-hlas.js` (načítá se, jen když
je zapnutý) a `asistentka-mikrofon.js` (sběr zvuku mimo hlavní vlákno).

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
- **Hlas**: co s řečeným udělat, rozhoduje vždy server (`voice.interpret`) – prohlížeč
  jen pozná úsek řeči (podle hlasitosti), pošle ho a provede, co se vrátí. Neoslovená řeč
  se vrací jako `{"kind": "none"}` bez textu; to je pravidlo, ne náhoda – test ho hlídá.
  Nový povel = fráze v `voice.py` (bez diakritiky) a řádek v tabulce testu. Do slovníku
  přepisu (`WHISPER_PROMPT`) patří jen odborná slova – oslovení ani povely ne, model by si
  je v šumu domýšlel. S průvodcem
  se hlas domlouvá událostmi `asist:krok` (krok na stránce) a `asist:povel` (panel,
  záložka, průvodce). Knihovny pro řeč se importují až při použití; v testech je zastupují
  náhražky.
- Testy: `tests/test_asistentka.py`, `tests/test_asistentka_hlas.py`.
