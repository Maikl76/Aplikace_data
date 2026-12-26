# Zkušební provoz na PythonAnywhere

Bezplatný hosting **bez platební karty** na evropském serveru. Slouží
k tomu, aby si kolegové mohli aplikaci vyzkoušet celou a spolupracovat na
ní: každý s vlastním účtem, včetně nahrávání souborů, genetiky a přístrojů.
Běží v ní jen smyšlená data a má zapnutý režim `DEMO_MODE` (varovný pruh,
ukázková data, reset na jeden příkaz); jinak funguje stejně jako program
v laboratoři.

Výsledná adresa: `https://JMENO.eu.pythonanywhere.com`

Všude níže nahraďte **JMENO** svým uživatelským jménem na PythonAnywhere.
**Pozor na velká písmena:** v cestách (`/home/JMENO/...`) piště jméno
přesně, jak je (např. `Maikl76`); v adrese (`JMENO.eu.pythonanywhere.com`)
je vždycky malými (`maikl76`).

---

## 1. Účet

Zaregistrujte se na **https://eu.pythonanywhere.com** — pozor na `eu.`,
jen tak budou data v EU.

> Jestli účet skončil na hlavním serveru, poznáte to na záložce **Web**:
> adresa je `JMENO.pythonanywhere.com` (bez `.eu`). Pro ukázku
> s vygenerovanými daty to nevadí, jen v `.env` a v prohlížeči pak
> používejte adresu bez `.eu`. Zvolte bezplatný účet (*Beginner*). Platební
kartu nezadávejte, není potřeba.

Uživatelské jméno se objeví v adrese ukázky, zvolte ho s rozmyslem.

## 2. Konzole

Nahoře **Consoles** → **Bash**. Otevře se příkazová řádka v prohlížeči.
Všechny příkazy v krocích 3–6 se píšou sem, **po jednom řádku**.

## 3. Stažení kódu

```
git clone -b claude/redesign-testing-recommendations-app-o29wru https://github.com/Maikl76/Aplikace_data.git
```

```
cd Aplikace_data
```

## 4. Prostředí a knihovny

```
mkvirtualenv --python=$(which python3.11) ftvs
```

> Cestu k Pythonu nepište napevno. Na PythonAnywhere je víc instalací
> a při neshodě spadne instalace knihoven na
> `No module named '_posixsubprocess'`. `$(which python3.11)` vezme tu,
> kterou systém opravdu používá.

Na začátku řádku se objeví `(ftvs)`.

```
echo 'export DJANGO_SETTINGS_MODULE=config.settings.prod' >> ~/.virtualenvs/ftvs/bin/postactivate
```

```
export DJANGO_SETTINGS_MODULE=config.settings.prod
```

```
pip install --no-cache-dir -r requirements/demo.txt
```

Trvá několik minut. `--no-cache-dir` je důležité: bez něj by si pip
uložil stažené balíčky a bezplatných 512 MB by nestačilo.

## 5. Nastavení

Vygenerujte tajný klíč a zkopírujte si ho:

```
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Vytvořte soubor s nastavením ze šablony:

```
cp deploy/pythonanywhere.env.example .env
```

Otevřete ho: nahoře **Files** → složka `Aplikace_data` → soubor `.env`.
(Soubory začínající tečkou může být potřeba zobrazit.) Nahraďte:

- `VLOZTE_VYGENEROVANY_KLIC` → klíč z předchozího kroku
- `JMENO` → vaše uživatelské jméno (na třech místech)
- `ZVOLTE_DLOUHE_HESLO` → heslo, kterým se budete přihlašovat jako `admin`

Uložte (**Save**) a vraťte se do konzole.

## 6. Databáze a data

```
python manage.py migrate
```

```
python manage.py collectstatic --noinput
```

```
python manage.py bootstrap_demo
```

Poslední příkaz musí skončit `Ukázková instance je připravená.`

## 7. Webová aplikace

Nahoře **Web** → **Add a new web app**:

1. Doménu nechte, jak ji nabídne.
2. **Manual configuration** — ne „Django“! Průvodce pro Django by založil
   nový prázdný projekt.
3. **Python 3.11**.

Na stránce webové aplikace pak nastavte:

**Code**

- *Source code:* `/home/JMENO/Aplikace_data`
- *Working directory:* `/home/JMENO/Aplikace_data`
- *WSGI configuration file:* klikněte na odkaz, **smažte celý obsah**
  a vložte obsah souboru `deploy/pythonanywhere_wsgi.py` (opět s JMENO).
  Uložte.

**Virtualenv**

- `/home/JMENO/.virtualenvs/ftvs`

**Security**

- *Force HTTPS:* **Enabled**

Nahoře zelené tlačítko **Reload**.

## 8. Hotovo

Otevřete `https://JMENO.eu.pythonanywhere.com`, přihlašte se jako
`admin` heslem z kroku 5. Nahoře musí být oranžový pruh **ZKUŠEBNÍ PROVOZ**.

## Účty pro kolegy

Každý kolega má vlastní účet s rolí, žádné sdílené heslo. V **Nastavení →
Kolegové** (vidí jen správce) klikněte na *Nový kolega* a odpovězte na tři
otázky: kdo to je, co bude dělat, které klienty uvidí. Po *Založit účet*
aplikace ukáže jednorázový odkaz: pošlete ho
kolegovi zprávou nebo e‑mailem (tlačítko *Kopírovat*). Odkaz platí 7 dní,
kolega si jím nastaví heslo a je přihlášený; pak odkaz přestane fungovat.
Poštovní server k tomu není potřeba.

Zapomenuté heslo: otevřete kolegu, dole *Odkaz na heslo*, a pošlete nový
odkaz. Odchod z týmu: tamtéž *Vypnout účet* – nepřihlásí se, data zůstanou.

Role: *správce* (vše, účty, katalog), *diagnostik* (měření, zprávy, revize
genových karet), *výzkumník* (jen čtení, bez jmen), *trenér* (vlastní
portál). Klienti účet nezakládejte tady – vzniká z pozvánky na jeho kartě.

## Připomínky kolegů

Každý má dole v menu tlačítko **Připomínka** a u každého postupu odkaz
*Připomínka*: napíše, co mu nesedí, a připomínka se uloží i s tím, na které
stránce a u kterého kroku vznikla. Správce je má v *Nastavení → Další
nastavení → Připomínky kolegů* (počet nových je u Nastavení v menu) a vyřídí
je s odpovědí; tu uvidí i autor. Tohle je hlavní kanál pro zkušební provoz:
podle připomínek se aplikace mění.

**Přehled** vede dnem: kdo přijde, hodnoty, kontrola, zprávy, předání.
Správci nahoře ukáže, co **čeká právě na něj** – třeba stará záloha, kolega,
který nikoho nevidí, nebo nová připomínka.

---

## Aktualizace po změnách

Nahoře **Consoles** → **Bash** a po jednom řádku:

```
cd ~/Aplikace_data
```

```
git pull
```

```
bash deploy/pa-update.sh
```

Stáhne novou verzi, **zazálohuje databázi a nahrané soubory** do složky
`~/Zalohy-FTVS` (posledních 5 záloh), upraví databázi, doplní do katalogu
nové testy a do ukázky chybějící ukázkové účty portálu (`klient`,
`rodic`, `trener`, `metodik`) a restartuje aplikaci. **Data zůstanou** – účty, zprávy,
cokoli jste v ukázce zadali. Pak v prohlížeči **Ctrl+F5**.

`git pull` zvlášť předem je důležitý: skript se při stahování sám mění
a bash by jinak dojel starou verzi.

**Místo na disku.** Volný účet má 512 MB. Když se nová záloha nevejde, skript nejdřív
smaže nejstarší zálohy (nejnovější před aktualizací i nejnovější denní zůstanou vždy)
a řekne kolik. Nestačí-li to, skončí dřív, než na databázi sáhne, a vypíše, co kolik
místa zabírá. Soubory, které se nezměnily (PDF článků), jsou ve všech zálohách uložené
jen jednou. Po aktualizaci se smažou i staré verze stylů a skriptů.

**Knihovny.** Instalace, kterou přeruší plný disk, nechá knihovnu napůl: pip tvrdí, že je
nová, ale běží stará a aktualizace skončí nesrozumitelnou chybou (třeba *module
'django.db.migrations' has no attribute …*). Skript proto knihovny před instalací i po ní
zkontroluje (`deploy/knihovny.py`), poškozené nainstaluje znovu a nepovede-li se to, vrátí
původní. Stačí tedy pustit aktualizaci ještě jednou.

Když se kvůli plnému disku nestáhne ani nová verze (*Disk quota exceeded*), nebo se
zálohou skončí starší verze skriptu (*disk I/O error*), smažte nejdřív nejstarší zálohu
a pusťte aktualizaci znovu:

```
rm -r "$(ls -1d ~/Zalohy-FTVS/ftvs-zaloha-* | head -n 1)"
```

### Denní údržba (plánovaná úloha)

Na záložce **Tasks** založte denní úlohu (čas podle sebe, třeba 03:00):

```
~/.virtualenvs/ftvs/bin/python ~/Aplikace_data/manage.py udrzba --jednou
```

Jednou denně zazálohuje databázi a nahrané soubory do `~/Zalohy-FTVS/denni`
(poslední 3; `BACKUP_KEEP_DAILY` v `.env`), smaže staré nedokončené importy, rozešle připomínky měření
a v pondělí pošle správci e‑mail se stavem (jen s nastaveným poštovním
serverem). Bez úlohy to jako pojistka udělá první otevření Přehledu v daný
den. Stav je v aplikaci v *Nastavení → Další nastavení → Zálohy a provoz*. Volné účty mají
jednu plánovanou úlohu – tahle nahrazuje dřívější `pripomenout_mereni`.

Pozor na **šipku nahoru** v konzoli: vrátí poslední příkaz i s přepínačem
(třeba `--nova-data`).

### Návrat ze zálohy

```
bash deploy/pa-update.sh --obnovit
```

Vrátí ukázku do stavu před poslední aktualizací – databázi i nahrané
soubory. Skript chce opsat `OBNOVIT` a současný stav předtím zazálohuje.
Starší zálohu obnovíte uvedením její složky (seznam: `ls ~/Zalohy-FTVS`):
`bash deploy/pa-update.sh --obnovit ~/Zalohy-FTVS/ftvs-zaloha-…`.

### Úplně nová ukázková data – smaže všechno

```
bash deploy/pa-update.sh --nova-data
```

**Smaže všechna data ukázky** – účty, zprávy, klienty, měření, články,
objednávky – a vygeneruje nová (klienty, měření, balíčky pro sport, ukázkové
účty). Jen když chcete začít načisto. Skript se zeptá, chce opsat
`SMAZAT` a před smazáním udělá zálohu. Přihlášení `admin` zůstane s heslem
z `.env`. Jde to jen v ukázkovém režimu.

Kvůli novým funkcím se data mazat nemusí – běžná aktualizace doplní, co
je potřeba (katalog, ukázkové účty).

### Databáze na síťovém disku

Disk na PythonAnywhere je síťový. Režim WAL databáze SQLite přes síťový
disk nefunguje a může ztratit data, proto je v `.env` `SQLITE_WAL=False`
(aktualizace ho doplní sama). Databázi, kterou předchozí verze do WAL
přepnula, aktualizace vrátí do klasického režimu – vypíše
„Režim databáze: delete“.

### Kopie do lokální verze

Co se tady připraví, dostanete do lokální verze najednou: *Nastavení →
Přenos nastavení → Stáhnout kopii celé aplikace* (jen ve zkušebním provozu,
`DEMO_MODE=True`) a na počítači `nacist-z-pythonanywhere.bat`. Lokální verze
je pak přesnou kopií webu; postup a pojistky jsou v `docs/vice-pocitacu.md`.

## Zkouška vnějšího vchodu (přístup z internetu jen k nastavení)

Server v laboratoři bude mít dva vchody: vnitřní (celá aplikace) a vnější z internetu,
který pustí jen nastavení a chce heslo a kód z telefonu ([docs/server.md](../docs/server.md)).
Vnější vchod si jde vyzkoušet tady, ze skutečného internetu a na smyšlených datech:

1. **Files** → `Aplikace_data` → `.env`: připište řádek `OUTER_ENTRANCE=True`, **Save**.
2. Záložka **Web** → **Reload**.
3. Přihlaste se. Protože je to zkušební provoz, kód z telefonu si nastavíte rovnou tady
   (aplikace vás k tomu po přihlášení dovede); příště už bude chtít heslo i kód.
4. Uvidíte jen nastavení – Metodiku testování, genové karty a články. Adresy s klienty,
   měřeními a zprávami skončí stránkou „Tohle jde jen z počítačů v laboratoři“.
5. Po zkoušce řádek z `.env` smažte a znovu **Reload** – ukázka je zase celá.

Nastavený kód zůstane uložený, ale bez vnějšího vchodu se nechce. Zrušíte ho v konzoli:
`cd ~/Aplikace_data && ~/.virtualenvs/ftvs/bin/python manage.py dvoufaktor --zrusit admin`.

Kdyby přihlášení napsalo, že se kód nastavuje z počítače v laboratoři, není v `.env` řádek
`DEMO_MODE=True` – nastavit kód přímo z internetu jde jen ve zkušebním provozu.

## Jazykový model ve zkušebním provozu (Gemini)

Lokální model na PythonAnywhere neběží. Aby si kolegové mohli vyzkoušet
i souhrny a návrhy doporučení od modelu, jde použít cloudový **Gemini**
s klíčem z Google AI Studia. Souhrny tím opouštějí pracoviště – aplikace
posílá jen kódy a čísla, nikdy jména, a ve zkušebním provozu jsou jen
smyšlená data. Mimo zkušební provoz (na fakultě je `DEMO_MODE` vypnutý)
aplikace cloudový model odmítne; tam zůstává model lokální.

1. V [Google AI Studiu](https://aistudio.google.com/) vytvořte API klíč.
   Placení nezapínejte: bezplatná úroveň stačí, jen má denní a minutový
   limit požadavků. Při jeho překročení aplikace ukáže chybu modelu
   a souhrn zůstane ze šablony. U bezplatné úrovně může Google data
   z požadavků používat ke zlepšování svých služeb – další důvod, proč sem
   patří jen smyšlená data.
2. V konzoli ověřte, že PythonAnywhere adresu pustí ven (bezplatný účet
   pouští jen vyjmenované adresy; `KLIC` nahraďte svým klíčem):

   ```
   curl -s -o /dev/null -w "%{http_code}\n" -H "Authorization: Bearer KLIC" https://generativelanguage.googleapis.com/v1beta/openai/models
   ```

   `200` = v pořádku. `403` od proxy znamená, že adresa na seznamu není;
   PythonAnywhere ji na požádání doplní (formulář *Request a whitelist
   addition* na stránce nápovědy k přístupu na internet).
3. Do `.env` doplňte řádky ze šablony `deploy/pythonanywhere.env.example`
   (oddíl o jazykovém modelu): `LLM_ENABLED=True`, `LLM_BASE_URL`,
   `LLM_API_KEY`, `LLM_MODEL`, `LLM_BACKGROUND=False`, `LLM_TIMEOUT=90`.
   Klíč do gitu nepatří, `.env` v něm není. S `LLM_BACKGROUND=False` píše
   model souhrn přímo v požadavku: tlačítko *Vytvořit zprávu* / *Sestavit
   koncept* se zamkne, ukazuje uplynulý čas a stránka zprávy se otevře, až
   model dopíše (i minutu). Když řádek vynecháte, platí výchozí `True`:
   zpráva se otevře hned se souhrnem ze šablony a model píše na pozadí ve
   vlákně; stránka se po dopsání obnoví sama. Vyzkoušejte, co na
   PythonAnywhere běží spolehlivěji – kdyby vlákno po restartu aplikace
   nedoběhlo, zpráva se po uplynutí `LLM_TIMEOUT` sama uvolní.
4. Na záložce **Web** aplikaci restartujte (*Reload*). V aplikaci otevřete
   *Zprávy → AI zprávy → Modely*: seznam modelů přijde z Gemini, vyberte
   výchozí (např. `gemini-2.5-flash`). Oranžový pruh *Cloudový model* tam
   připomíná, že souhrny opouštějí pracoviště.
5. Zkouška: v konzoli `~/.virtualenvs/ftvs/bin/python manage.py llm_check`
   pošle modelu dvě čísla a ukáže odpověď.

Zpět na lokální model nebo úplné vypnutí: řádky v `.env` smažte nebo
nastavte `LLM_ENABLED=False` a aplikaci restartujte.

## Hlas asistentky ve zkušebním provozu

S asistentkou jde ve zkušebním provozu mluvit, když řeč rozpoznává prohlížeč
(model řeči tu nepoběží). Do `.env` přidejte:

```
VOICE_STT=browser
VOICE_TTS=browser
```

a aplikaci restartujte (*Web → Reload*). V panelu asistentky pak přibude
tlačítko *Zapnout hlas*. Funguje v Chromu a Edgi; **nahrávka se při
rozpoznávání posílá na servery výrobce prohlížeče** – asistentka to při
zapnutí řekne. Proto jen se smyšlenými daty a bez jmen. Čtení nahlas potřebuje
český hlas v prohlížeči; kde není, zůstane text jen na obrazovce.
Vypnutí: řádky smažte nebo nastavte `off`. Podrobně `docs/asistentka.md`.

## Ukázková zpráva od AI

Když cloudový model nastavený není, skutečný výstup modelu se sem dostane
takto: na laboratorním PC (se zapnutým LM Studiem) vytvořte u **ukázkového**
klienta (FTVS-00xx, bez jména) zprávu, vydejte ji a spusťte
`ulozit-ukazku-zpravy.bat`. Po aktualizaci ukázky (`git pull`, `pa-update.sh`)
se objeví mezi zprávami jako `AI-…`. Zprávu klienta se jménem příkaz odmítne.

## Pravidelné prodloužení

Bezplatná webová aplikace se musí **jednou měsíčně** prodloužit — na
záložce **Web** tlačítkem *Run until 1 month from today*. Týden předem
přijde upozornění e-mailem. Když to propásnete, aplikace se jen vypne; data zůstanou
a po prodloužení poběží dál.

## Když něco nejde

Záložka **Web** → dole odkazy na **Error log** a **Server log**. Poslední
řádky chybového logu obvykle řeknou přesně, co je špatně.

Nejčastější příčiny:

| Příznak | Příčina |
|---|---|
| *Something went wrong* | chyba v `.env` nebo ve WSGI souboru — viz Error log |
| *DisallowedHost* | v `.env` nesedí `DJANGO_ALLOWED_HOSTS` s adresou |
| stránka bez stylů | neproběhl `collectstatic` (krok 6) |
| nejde se přihlásit | heslo `admin` se bere z `.env` jen při prvním `bootstrap_demo`; změna pak `python manage.py changepassword admin`. Kolegovi pošle správce nový odkaz na stránce *Kolegové* |
| *disk I/O error* při záloze, *Disk quota exceeded*, *marshal data too short* | účet má plnou kvótu – viz *Místo na disku* v části *Aktualizace po změnách* |
| *has no attribute*, *No module named* při aktualizaci | knihovna zůstala po přerušené instalaci napůl; pusťte `bash deploy/pa-update.sh` znovu, opraví ji |
| po aktualizaci chybí data | `bash deploy/pa-update.sh --obnovit` vrátí stav před poslední aktualizací |
| aplikace je prázdná a přidání sportu či klienta skončí chybou | účet nemá vyplněnou organizaci; aktualizace ji doplní sama, jinak v administraci u uživatele vyberte organizaci |
| *Administrace genetiky* (nebo jiná nová část administrace) hlásí „nenalezeno“ | skupiny oprávnění rolí jsou ze starší verze; aktualizace je srovná sama, jinak `python manage.py seed_roles` (superuživatele se netýká) |

## Co tu nepoběží

- **PDF zpráv** — chybí systémové knihovny pro WeasyPrint. Zpráva je úplná i bez
  něj, PDF si každý uloží z okna tisku (*Otevřít k tisku*).
- **Lokální jazykový model** — LM Studio tu neběží; buď texty zpráv skládá aplikace
  a ukázky od modelu se nahrávají z laboratorního PC, nebo se pro zkušební
  provoz nastaví cloudový Gemini (viz výše).

A hlavně: **reálná data klientů sem nepatří.** Zkušební provoz je pro
smyšlená data. Provoz s reálnými daty patří na fakultní server.
