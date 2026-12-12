# Lokální jazykový model pro text zprávy

Model běží **na vašem počítači** (nebo později na fakultním serveru).
Data nikam neodcházejí a model dostane jen pseudonymní kód sportovce,
nikdy jméno.

## Co model dělá a co ne

**Nevyhodnocuje.** Posouzení – je hodnota pod hranicí, přesahuje změna
chybu měření, je asymetrie nad prahem – dělají pravidla a analytika,
auditovatelně a vždy stejně.

**Píše.** Dostane hotová fakta (nálezy, klíčové metriky se změnou proti
minulému měření, asymetrie, doporučení z pravidel, citace) a z nich
sestaví souvislý český souhrn s celkovým zhodnocením.

**Navrhuje skladbu zprávy.** Ve skladateli zprávy umí navrhnout, které bloky
dát do zprávy pro konkrétního sportovce a čtenáře, v jakém pořadí a s jakým
nastavením – u každého bloku s důvodem – a jednu větu pod každý graf.
Skladbu mění až metodik přijetím návrhu; bloky, volby i čísla ve větách
pod grafy aplikace před tím zkontroluje (viz `docs/zpravy.md`).

**Pojistky:**

- Text se po vygenerování strojově zkontroluje: **každé číslo v něm musí
  pocházet z dat.** Jakmile model napíše číslo, které tam není (třeba
  „12 týdnů posilování“), text se zahodí a použije se šablona.
- Když model neběží nebo neodpoví, zpráva vznikne ze šablony. Model
  nikdy nezastaví práci.
- U každé zprávy je vidět, kdo text sestavil (model, nebo šablona),
  a když model neprošel, proč.
- Zprávu vydává člověk. Text od modelu si před vydáním přečtěte – kontrola
  čísel neodhalí nešikovnou formulaci.

## Varianty zprávy: sportovec, trenér, lékař

Při vytváření zprávy (testovací den → *Vytvořit zprávu*) se vybere čtenář:

| Varianta | Jak model píše |
|---|---|
| **sportovec** | srozumitelně, vyká, vysvětlí odborné pojmy, nejdřív co se povedlo; do 200 slov |
| **trenér** | prakticky k tréninku, skutečné změny, stranové rozdíly, vývoj; do 250 slov |
| **lékař / fyzioterapeut** | odborně, asymetrie, změny proti chybě měření, subjektivní údaje, bez tréninkových rad |

Ze stejného testovacího dne jde udělat víc variant (detail zprávy → *Další
varianty*). Zprávu pro lékaře lze vydat jen se souhlasem s předáním zprávy
poskytovateli zdravotních služeb.

## Výběr modelu

*Zprávy → AI zprávy → Modely* (správce) ukazuje modely, které nabízí
LM Studio nebo Ollama. U každého:

- **název v aplikaci** (např. „Gemma (rychlá)“, „Muse Glimmer (kvalitní)“),
- **čekat nejvýš** – kolik sekund na model čekat; velký model na počítači
  bez grafické karty potřebuje víc (např. 900),
- **nabízet** – zda jde zvolit u zprávy,
- **Nastavit jako výchozí** – ten píše nové zprávy.

Dokud v aplikaci nic nastaveno není, platí `LLM_MODEL` a `LLM_TIMEOUT`
z `.env`. Při vytváření zprávy jde model zvolit vedle „pro koho“ a u
rozpracované zprávy jde souhrn **napsat znovu** jiným modelem – dosavadní
text zůstane v historii zprávy (*dřívější texty souhrnu*).

LM Studio si model načte samo, když o něj aplikace požádá – první zpráva
po přepnutí trvá déle. Dva velké modely v paměti najednou počítač zpomalí;
v nastavení serveru LM Studia zapněte *Idle TTL / Auto-Evict*.

## Psaní na pozadí

Zpráva se založí hned (souhrn zatím ze šablony) a model píše souhrn na
pozadí – stránku jde zavřít a pracovat dál. Než dopíše, zprávu nejde
upravit ani vydat; stránka se po dopsání obnoví sama. Kdyby se aplikace
mezitím restartovala, zpráva se po čase sama uvolní a souhrn jde nechat
napsat znovu. Vypnout (psát hned, stránka čeká): `LLM_BACKGROUND=False`.

## Jak model učit (bez doučování)

Model se neučí sám od sebe. Lépe píše díky tomu, co dostane:

1. **Kontext** – model dostává cíl testování, tréninkové období a zranění
   uvedené v objednávce, slovní postavení vůči normě a vývoj klíčových
   metrik za víc měření (pole `kontext` a `vyvoj` ve faktech).
2. **Pokyny pro model** – *Zprávy → AI zprávy → Pokyny pro model*. Každá
   varianta má dvoje pokyny, které správce upraví bez programování: pro
   **souhrn** (tón, struktura, délka) a pro **návrh doporučení** (co a jak
   odvážně navrhovat, kolik bodů, dávkování). **Pevná pravidla** (jen čísla
   z dat, žádné diagnózy, žádné zdroje kromě zařazených článků, u každého
   doporučení z čeho vychází) jsou v kódu a měnit nejdou. Pokyny se
   přenášejí s katalogem (`ulozit-katalog.bat`).
   *Návrh doporučení je jen jedna věta?* Model navrhuje tam, kde k tomu fakta
   dávají důvod. Když nejsou zapnutá pravidla, chybí MDC (změnu nejde
   posoudit) a normy, důvodů je málo. Doplňte MDC a normy, zapněte pravidla,
   zařaďte články k měřeným ukazatelům – nebo v pokynech modelu řekněte, ať
   je odvážnější (např. „Navrhni 5–8 bodů…“).
3. **Vzorové zprávy** – u dobré vydané zprávy správce klikne *Použít jako
   vzorovou zprávu*. Model u podobné zprávy (stejná varianta, nejlépe stejný
   sport a testy) dostane 1–2 vzorové souhrny jako ukázku stylu. Čísla ze
   vzoru použít nesmí; kdyby je opsal, kontrola čísel text odmítne.
4. **Hodnocení** – u textu od AI diagnostik označí *dobrý / použitelný /
   přepsal jsem ho* a co vadilo. *AI zprávy → Kvalita textů* ukazuje
   hodnocení, kolik textu se u vydaných zpráv přepisuje a odmítnuté texty.
5. **Zkušební sada** – vybrané vydané zprávy (*Přidat do zkušební sady*),
   na kterých se zkouší jiný model nebo nové pokyny. Text, který se vydal,
   je vedle zkušebních textů; do zpráv se nic nezapíše. Celou sadu najednou:

   ```
   python manage.py porovnat_modely --model muse-glimmer-30b
   ```

   Tak se před přechodem na větší model (např. na serveru) ověří, že píše
   lépe – i česky.

6. **Vědecké články** – v menu *Články*. Model dostane u citovaných
   článků hlavní zjištění pro praxi, omezení, úroveň evidence a populaci
   studie (ne abstrakt). Ve zprávě pro lékaře se o ně smí opřít jen s odkazem
   [n]; ve zprávě pro sportovce a trenéra na zdroje neodkazuje. Články jdou
   ke zprávě přes pravidlo (nález) nebo přes téma (měřený ukazatel či test).
   Podrobně v [clanky.md](clanky.md).

7. **Nároky sportu a poznatky z článků** – má-li sport schválené nároky,
   dostane model profil sportovce (silné stránky, rezervy, priority, směr
   tréninku ze schválených poznatků) a smí z něj vykládat, co výsledky
   znamenají pro sport. Poznatky z článků umí model navrhnout sám
   (*Články → Poznatky z článků*); každý návrh má doslovnou větu ze zdroje,
   kterou aplikace ověří, a schvaluje ho metodik sportu. Podrobně
   v [naroky-sportu.md](naroky-sportu.md).

**Doučení modelu (fine-tuning)** přijde na řadu až se stovkami vydaných
zpráv. Data se sbírají už teď: u každé zprávy je uložen text od modelu
(`summary_generated`) i to, co diagnostik vydal (`summary`).

## Instalace s LM Studiem (Windows)

LM Studio je aplikace s grafickým rozhraním: modely se v ní hledají,
stahují a zapínají klikáním.

### 1. Instalace

Stáhněte z **https://lmstudio.ai** a nainstalujte.

### 2. Model

V LM Studiu vlevo **Discover** (lupa) a vyhledejte:

| Paměť | Hledejte | |
|---|---|---|
| 8 GB | `gemma-3-4b` | |
| 16 GB | `gemma-3-12b` nebo `qwen3-8b` | |

U výsledku LM Studio ukazuje, jestli se model do vašeho počítače vejde
(*Full GPU offload possible* / *Likely too large*). Stáhněte variantu
označenou **Q4_K_M** – dobrý poměr kvality a velikosti.

Rychlá zkouška: záložka **Chat**, nahoře vyberte model a napište
*„Napiš jednou větou česky, co je výskok z podřepu.“*

### 3. Server

Vlevo záložka **Developer** (zelená ikona `>_`):

1. Nahoře vyberte stažený model (**Select a model to load**).
2. Přepínač **Status: Stopped** → **Running**.

Server běží na `http://localhost:1234`. Nechte LM Studio otevřené –
když ho zavřete, server se vypne.

### 4. Propojení s aplikací

V okně, kde spouštíte aplikaci (s aktivním `(.venv)`):

```
git pull
python manage.py migrate
```

```
set LLM_ENABLED=True
set LLM_BASE_URL=http://localhost:1234/v1
set LLM_MODEL=zatim-nevim
```

```
python manage.py llm_check
```

Příkaz vypíše, jaké modely server nabízí, a upozorní, že `zatim-nevim`
mezi nimi není. **Zkopírujte název přesně, jak ho vypsal** (třeba
`google/gemma-3-4b`) a nastavte ho:

```
set LLM_MODEL=google/gemma-3-4b
python manage.py llm_check
```

Teď musí skončit `Spojení funguje, čísla sedí.`

> Název modelu v LM Studiu se od toho, co vidíte v nabídce, často liší.
> Proto ho nechte vypsat, místo abyste ho opisoval.

Pak `python manage.py runserver` jako obvykle a pokračujte bodem
*Zkouška na zprávě* níže.

> **Aby se nastavení nemuselo psát v každém okně znovu**, vytvořte si
> soubor `.env` ze vzoru (ve složce `Aplikace_data`):
>
> ```
> copy .env.lokalne.example .env
> ```
>
> Obsahuje databázi SQLite i nastavení modelu; pokud máte jiný model,
> upravte v něm řádek `LLM_MODEL` (`notepad .env`).

### Když model nejde načíst: diakritika ve jménu uživatele

Příznak: každý model skončí hláškou *Failed to load the model … exited
before becoming healthy. exitCode=1* a v **Developer → Logs** je

```
error while handling argument "--chat-template-file": error: failed to open file
'C:\Users\Michal Vágner\.lmstudio\.internal\temp\...\chat-template.jinja'
```

Jádro LM Studia (llama.cpp) na Windows neotevře soubor, v jehož cestě je
diakritika (`á`, `č`, …). Nejde o model, stahovat jiný nepomůže. Řešení
je přestěhovat pracovní složku LM Studia na cestu bez diakritiky:

1. LM Studio úplně ukončete: zavřete okno a v oznamovací oblasti
   (ikonky vpravo dole) na ikoně LM Studia pravým tlačítkem → **Quit**.
2. V příkazovém řádku (`cmd`) přesuňte složku:

   ```
   move "%USERPROFILE%\.lmstudio" C:\lmstudio
   ```

3. Řekněte LM Studiu, kde složka teď je:

   ```
   notepad "%USERPROFILE%\.lmstudio-home-pointer"
   ```

   V Poznámkovém bloku smažte, co tam je (nebo potvrďte vytvoření nového
   souboru), napište jediný řádek `C:\lmstudio` a uložte.
4. Spusťte LM Studio. Stažené modely by měly být vidět v **My Models**;
   pokud ne, nastavte tam složku modelů na `C:\lmstudio\models`.

Když se model pořád nenačte, podívejte se do logu: cesta v chybě musí
začínat `C:\lmstudio\`. Pokud tam je pořád `C:\Users\…`, vaše verze LM
Studia soubor `.lmstudio-home-pointer` nezná. Pak pomůže:

- zapnout UTF-8 v systému: **Nastavení → Čas a jazyk → Jazyk a oblast →
  Nastavení jazyka pro správu → Změnit místní nastavení systému** →
  zaškrtnout *Beta: Používat Unicode UTF-8…* a restartovat počítač
  (týká se celého systému, výjimečně může rozhodit starší programy),
- nebo použít Ollamu (níže) se složkou modelů mimo profil
  (`setx OLLAMA_MODELS C:\ollama\models`).

## Instalace s Ollamou (Windows)

### 1. Ollama

Stáhněte instalátor z **https://ollama.com/download** a nainstalujte.
Ollama pak běží na pozadí (ikona u hodin).

### 2. Model

Podle paměti počítače (Správce úloh → Výkon → Paměť):

| Paměť | Model | Velikost |
|---|---|---|
| 8 GB | `gemma3:4b` | ~3 GB |
| 16 GB | `gemma3:12b` nebo `qwen3:8b` | 5–8 GB |
| grafická karta NVIDIA s 8+ GB | cokoli z výše, výrazně rychleji | |

V příkazovém řádku:

```
ollama pull gemma3:4b
```

Rychlá zkouška, že umí česky:

```
ollama run gemma3:4b "Napiš jednou větou česky, co je výskok z podřepu."
```

> Nabídka modelů se mění – aktuální je na **https://ollama.com/library**.
> Malé modely (do ~8B) píšou česky použitelně, ale ne vždy elegantně.
> Větší model = lepší čeština, ale pomalejší.

### 3. Propojení s aplikací

V okně, kde spouštíte aplikaci (s aktivním `(.venv)`):

```
git pull
python manage.py migrate
```

```
set LLM_ENABLED=True
set LLM_MODEL=gemma3:4b
```

Kontrola spojení:

```
python manage.py llm_check
```

Musí skončit `Spojení funguje, čísla sedí.` Pokud hlásí, že model přidal
čísla navíc, spojení je v pořádku – jen je vidět, jak by pojistka
zasáhla.

Pak `python manage.py runserver` jako obvykle.

## Zkouška na zprávě

**Přehled testování → testovací den → Vytvořit zprávu z tohoto měření.** Na stránce
zprávy vpravo v části *Doložitelnost* uvidíte, kdo text sestavil
a za jak dlouho.

Aby měl model o čem psát, zapněte v **Katalogu → Pravidla** ukázková
pravidla (zakládají se vypnutá, protože jejich prahy jsou ilustrativní).

Co ve zprávě píše model a co ne:

| Část zprávy | Kdo ji tvoří |
|---|---|
| 1. Souhrn | model (nebo šablona, když model neuspěje) |
| 2. Výsledky testů – tabulky | aplikace z naměřených hodnot |
| 3. Vývoj v čase – grafy | aplikace |
| 4. Stranové rozdíly | aplikace |
| 5. Nálezy | pravidla laboratoře |
| 6. Doporučení | pravidla laboratoře + komentář diagnostika |

Model tedy nemůže změnit žádné číslo v tabulkách ani sám vložit doporučení
do zprávy.

**Úpravy textu.** Dokud zpráva není vydaná, souhrn i komentář jdou na
stránce zprávy přepsat. Po uložení aplikace ohlásí čísla, která nejsou ve
výsledcích měření (neblokuje – rozhodujete vy). Původní text od modelu
zůstává schovaný a ve zprávě je uvedeno, že ho diagnostik upravil.

**Návrh doporučení (AI).** Tlačítko pod komentářem nechá model navrhnout
doporučení z výsledků, nálezů, pravidel, kontextu testování a zařazených
článků (podle pokynů pro návrh doporučení). Návrh se připojí na konec
komentáře a **zprávu nelze vydat, dokud ho neprojdete a neuložíte**.
Čísla, která model doplnil sám (typicky dávkování), aplikace vypíše
k ověření.
Když v souhrnu napíše číslo, které v datech není, dostane jednu šanci text
opravit; teprve pak se použije šablona.

## Rychlost

Bez grafické karty trvá souhrn jednoho sportovce řádově desítky sekund
až pár minut. Stránka mezitím čeká – u zkoušení to nevadí, pro provoz se
generování přesune na pozadí.

## Nastavení

| Proměnná | Výchozí | Význam |
|---|---|---|
| `LLM_ENABLED` | `False` | zapnutí modelu |
| `LLM_MODEL` | `gemma3:4b` | název modelu v Ollamě |
| `LLM_BASE_URL` | `http://localhost:11434/v1` | adresa serveru: Ollama `:11434`, LM Studio `http://localhost:1234/v1` |
| `LLM_TIMEOUT` | `300` | kolik sekund čekat na odpověď |
| `LLM_TEMPERATURE` | `0.2` | nízká = střídmější, méně vymýšlí |
| `LLM_BACKGROUND` | `True` | souhrn zprávy píše model na pozadí |
| `LLM_API_KEY` | prázdné | klíč pro cloudový model; LM Studio ani Ollama ho nepotřebují |

`LLM_MODEL` a `LLM_TIMEOUT` platí, dokud v *AI zprávy → Modely* není nastaveno jinak.

## Zkušební provoz na PythonAnywhere a cloudový model

Lokální model tam neběží: bezplatný účet ho neutáhne a na váš počítač
nedosáhne. Aby si kolegové mohli vyzkoušet i text od modelu, jde ve
zkušebním provozu nastavit **cloudový model Gemini** přes jeho rozhraní
kompatibilní s OpenAI (postup v `deploy/pythonanywhere.md`). Platí
přitom pojistka: cloudový model, tedy veřejná adresa mimo počítač a síť
pracoviště, se použije **jen při zapnutém `DEMO_MODE`**. Na serveru
fakulty, kde je `DEMO_MODE` vypnutý, aplikace takový model odmítne, řekne
to při startu (`manage.py check`) i ve *Stavu pracoviště*, a souhrny píše
šablona. Model na jiném počítači v síti laboratoře (soukromá adresa nebo
název bez tečky) pojistka nezastaví.
