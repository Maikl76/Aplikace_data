# Lokální jazykový model pro text zprávy

Model běží **na vašem počítači** (nebo později na fakultním serveru).
Data nikam neodcházejí a model dostane jen pseudonymní kód klienta,
nikdy jméno.

## Co model dělá a co ne

**Nevyhodnocuje.** Posouzení – je hodnota pod hranicí, přesahuje změna
chybu měření, je asymetrie nad prahem – dělají pravidla a analytika,
auditovatelně a vždy stejně.

**Píše.** Dostane hotová fakta (nálezy, klíčové ukazatele se změnou proti
minulému měření, asymetrie, doporučení z pravidel, články) a z nich napíše
krátký český text *To hlavní*, kterým zpráva začíná.

**Navrhuje doporučení.** Na vyžádání, do nabídky u otázky *Co má dělat?* –
do zprávy jde jen to, co člověk zaškrtne.

**Navrhuje části zprávy.** Na stránce zprávy ve *Víc možností* umí navrhnout, které části
dát do zprávy pro konkrétního klienta a čtenáře, v jakém pořadí a s jakým
nastavením – u každé s důvodem – a jednu větu pod každý graf. Zprávu mění až
člověk přijetím návrhu; části, volby i čísla ve větách pod grafy aplikace před
tím zkontroluje (viz `docs/zpravy.md`).

**Pojistky:**

- Text se po vygenerování strojově zkontroluje: **každé číslo v něm musí
  pocházet z dat.** Jakmile model napíše číslo, které tam není (třeba
  „12 týdnů posilování“), text se zahodí a použije se šablona.
- Když model neběží nebo neodpoví, zpráva vznikne ze šablony. Model
  nikdy nezastaví práci.
- U každé zprávy je pod otázkou *Co je hlavní?* vidět, kdo text sestavil
  (model, nebo šablona), a když model neprošel, proč.
- Zprávu vydává člověk. Text od modelu si před vydáním přečtěte – kontrola
  čísel neodhalí nešikovnou formulaci.

## Jeden text pro klienta, trenéra i lékaře

Model píše **jednou** – krátký text, který si přečtou všichni tři (3 až 6 vět):
neoslovuje, vysvětlí odborné slovo, řekne nejdůležitější výsledek a skutečné
změny. Doporučení ani odkazy na studie do něj nepíše. Podobu pro jednotlivé
čtenáře dělá aplikace: klient a trenér dostanou krátkou zprávu, lékař podrobnou
s tabulkami a zdroji (viz `docs/zpravy.md`).

O genetice model do společného textu nedostane nic, protože ho čte i trenér.

## Výběr modelu

*Zprávy → Další nastavení → Umělá inteligence → Modely* (správce) ukazuje modely, které nabízí
LM Studio nebo Ollama. U každého:

- **název v aplikaci** (např. „Gemma (rychlá)“, „Muse Glimmer (kvalitní)“),
- **čekat nejvýš** – kolik sekund na model čekat; velký model na počítači
  bez grafické karty potřebuje víc (např. 900),
- **nabízet** – zda jde zvolit u zprávy,
- **Nastavit jako výchozí** – ten píše nové zprávy.

Dokud v aplikaci nic nastaveno není, platí `LLM_MODEL` a `LLM_TIMEOUT`
z `.env`. U rozepsané zprávy jde text **napsat znovu** i jiným modelem (*Víc
možností*) – dosavadní text zůstane u zprávy v části *Dřívější znění textu*.

LM Studio si model načte samo, když o něj aplikace požádá – první zpráva
po přepnutí trvá déle. Dva velké modely v paměti najednou počítač zpomalí;
v nastavení serveru LM Studia zapněte *Idle TTL / Auto-Evict*.

## Psaní na pozadí

Zpráva je hned s textem ze šablony a model píše na pozadí – stránku jde zavřít
a pracovat dál. Než dopíše, jde zprávu upravovat i vydat: vydá se text, který je
vidět, a znění od modelu se vloží, jen když do textu mezitím nikdo nepsal. Kdyby se
aplikace mezitím restartovala, zpráva se po čase sama uvolní a text jde nechat
napsat znovu. Vypnout (psát hned, stránka čeká): `LLM_BACKGROUND=False`.

## Jak model učit (bez doučování)

Model se neučí sám od sebe. Lépe píše díky tomu, co dostane:

1. **Kontext** – model dostává cíl testování, tréninkové období a zranění
   uvedené v objednávce, slovní postavení vůči normě a vývoj klíčových
   metrik za víc měření (pole `kontext` a `vyvoj` ve faktech).
2. **Pokyny pro model** – *Zprávy → Další nastavení → Umělá inteligence → Pokyny
   pro model*. Jsou dvoje a správce je upraví bez programování: pro **text
   zprávy** (tón, struktura, délka) a pro **návrh doporučení** (co a jak
   odvážně navrhovat, kolik bodů, dávkování). **Pevná pravidla** (jen čísla
   z dat, žádné diagnózy, nikoho neoslovovat, nic o genetice, žádné odkazy na
   zdroje) jsou v kódu a měnit nejdou. Pokyny se přenášejí s katalogem
   (`ulozit-katalog.bat`). Pokyny z doby, kdy měl každý čtenář svůj text, se už
   nepoužívají; stránka je ukáže ke čtení, aby z nich šlo kopírovat.
   *Návrh doporučení je jen jedna věta?* Model navrhuje tam, kde k tomu fakta
   dávají důvod. Když nejsou zapnutá pravidla, chybí MDC (změnu nejde
   posoudit) a normy, důvodů je málo. Doplňte MDC a normy, zapněte pravidla,
   zařaďte články k měřeným ukazatelům – nebo v pokynech modelu řekněte, ať
   je odvážnější (např. „Navrhni 5–8 bodů…“).
3. **Vzorové zprávy** – u dobré vydané zprávy správce klikne *Použít jako
   vzorovou zprávu* (*Víc o téhle zprávě*). Model u podobné zprávy (nejlépe stejný
   sport a testy) dostane 1–2 vzorové texty jako ukázku stylu. Vzorem je jen krátký
   text (do 130 slov) – dlouhé souhrny z dřívějška by model učily psát dlouze. Čísla
   ze vzoru použít nesmí; kdyby je opsal, kontrola čísel text odmítne.
4. **Hodnocení** – u textu od AI diagnostik označí *dobrý / použitelný /
   nepoužitelný* a co vadilo. *Umělá inteligence → Kvalita textů* ukazuje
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
   studie (ne abstrakt) jako podklad; v textu na ně neodkazuje. Odkazy [n]
   a seznam zdrojů má zpráva pro lékaře u nálezů a doporučení. Články jdou
   ke zprávě přes pravidlo (nález) nebo přes téma (měřený ukazatel či test).
   Podrobně v [clanky.md](clanky.md).

7. **Nároky sportu a poznatky z článků** – má-li sport schválené nároky,
   dostane model profil klienta (silné stránky, rezervy, priority, směr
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

**Zprávy → K vydání → Zkontrolovat a vydat.** Pod otázkou *Co je hlavní?* je
napsané, kdo text sestavil a za jak dlouho.

Aby měl model o čem psát, zapněte v **Katalogu → Pravidla** ukázková
pravidla (zakládají se vypnutá, protože jejich prahy jsou ilustrativní).

Co ve zprávě píše model a co ne:

| Část zprávy | Kdo ji tvoří |
|---|---|
| To hlavní (v podrobné zprávě Souhrn) | model (nebo šablona, když model neuspěje) |
| Co s tím (Doporučení) | pravidla laboratoře, nároky sportu a co vybral nebo napsal člověk |
| Výsledky – věty, karty, tabulky | aplikace z naměřených hodnot |
| Vývoj – grafy | aplikace |
| Stranové rozdíly | aplikace |
| Nálezy | pravidla laboratoře |

Model tedy nemůže změnit žádné číslo ve výsledcích ani sám vložit doporučení
do zprávy.

**Úpravy textu.** Dokud zpráva není vydaná, jde text na stránce zprávy přepsat. Je-li
v něm číslo, které ve výsledcích není, aplikace se před vydáním zeptá (neblokuje –
rozhoduje člověk). Původní text od modelu zůstává uložený.
Když model napíše číslo, které v datech není, dostane jednu šanci text
opravit; teprve pak se použije šablona.

**Návrh doporučení.** *Víc možností → Navrhnout doporučení* nechá model navrhnout
doporučení z výsledků, nálezů, pravidel, kontextu testování a zařazených
článků (podle pokynů pro návrh doporučení). Návrhy se objeví v nabídce u otázky *Co má
dělat?* **nezaškrtnuté** – do zprávy jde jen to, co se vybere. Čísla, která model doplnil
sám (typicky dávkování), aplikace vypíše k ověření.

## Rychlost

Bez grafické karty trvá text jedné zprávy řádově desítky sekund
až pár minut. Píše se na pozadí, práci to nezdrží (viz *Psaní na pozadí*).

## Nastavení

| Proměnná | Výchozí | Význam |
|---|---|---|
| `LLM_ENABLED` | `False` | zapnutí modelu |
| `LLM_MODEL` | `gemma3:4b` | název modelu v Ollamě |
| `LLM_BASE_URL` | `http://localhost:11434/v1` | adresa serveru: Ollama `:11434`, LM Studio `http://localhost:1234/v1` |
| `LLM_TIMEOUT` | `300` | kolik sekund čekat na odpověď |
| `LLM_TEMPERATURE` | `0.2` | nízká = střídmější, méně vymýšlí |
| `LLM_BACKGROUND` | `True` | text zprávy píše model na pozadí |
| `LLM_API_KEY` | prázdné | klíč pro cloudový model; LM Studio ani Ollama ho nepotřebují |

`LLM_MODEL` a `LLM_TIMEOUT` platí, dokud v *Umělá inteligence → Modely* není nastaveno jinak.

## Zkušební provoz na PythonAnywhere a cloudový model

Lokální model tam neběží: bezplatný účet ho neutáhne a na váš počítač
nedosáhne. Aby si kolegové mohli vyzkoušet i text od modelu, jde ve
zkušebním provozu nastavit **cloudový model Gemini** přes jeho rozhraní
kompatibilní s OpenAI (postup v `deploy/pythonanywhere.md`). Platí
přitom pojistka: cloudový model, tedy veřejná adresa mimo počítač a síť
pracoviště, se použije **jen při zapnutém `DEMO_MODE`**. Na serveru
fakulty, kde je `DEMO_MODE` vypnutý, aplikace takový model odmítne, řekne
to při startu (`manage.py check`) i v *Nastavení → Další nastavení*, a texty zpráv
píše šablona. Model na jiném počítači v síti laboratoře (soukromá adresa nebo
název bez tečky) pojistka nezastaví.
