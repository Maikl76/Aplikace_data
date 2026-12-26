# Práce na více počítačích

Kód je na GitHubu a každý počítač má jeho kopii. Co se přenáší a co ne:

| Co | Kde je | Jak se přenáší |
|---|---|---|
| kód aplikace | GitHub | `spustit.bat` (dělá `git pull`) |
| nastavení – sporty a týmy, testy, metriky, MDC, balíčky pro sport, normy, pravidla, články, dotazníky, přístroje, nabídka, genetika, volby pracoviště | databáze počítače | **Nastavení → Další nastavení → Přenos nastavení** (balíček ke stažení a nahrání), nebo `ulozit-katalog.bat` → `nacist-katalog.bat` přes GitHub |
| klienti, měření, zprávy, objednávky, účty | databáze počítače (`db.sqlite3`) | **nepřenáší se** |
| všechno ze zkušebního provozu na PythonAnywhere (jen smyšlená data) | databáze PythonAnywhere | **kopie celé aplikace**: na webu *Nastavení → Další nastavení → Přenos nastavení → Stáhnout kopii celé aplikace*, na počítači `nacist-z-pythonanywhere.bat` (viz níže) – ne na počítač se skutečnými měřeními, tam **balíček** |
| nastavení (`.env`), LM Studio a model | počítač | **nepřenáší se** – každý stroj má svoje |

Na počítačích jsou jen vymyšlená data (`seed_demo`), takže každý má svoje
a nic se nemusí slaďovat. Databázi nesynchronizujte přes OneDrive ani
Dropbox: soubor se při souběžném otevření poškodí a jednou by se tak snadno
dostala skutečná data klientů tam, kam nepatří.

## Nový počítač (jednou)

1. Nainstalujte **Python** (https://www.python.org/downloads/, zaškrtněte
   *Add python.exe to PATH*) a **Git** (https://git-scm.com/download/win).
2. V příkazovém řádku:

   ```
   git clone -b claude/redesign-testing-recommendations-app-o29wru https://github.com/Maikl76/Aplikace_data.git
   ```

3. Ve složce `Aplikace_data` dvakrát klikněte na **`zalozit.bat`**.
4. Pro jazykový model nainstalujte LM Studio podle
   [lokalni-ai.md](lokalni-ai.md) a v souboru `.env` (`notepad .env`)
   upravte `LLM_MODEL` podle modelu, který na tomhle počítači máte.
   Pokud je ve jménu uživatele diakritika, přesuňte složku LM Studia – viz
   tamtéž.

## Každý den

Dvojklik na **`spustit.bat`**. Stáhne nejnovější verzi, upraví databázi,
spustí aplikaci a otevře prohlížeč. Okno nechte otevřené.

Kdyby byl v souborech aplikace na tomto počítači ručně upravený soubor (třeba
`fly.toml` po pokusu o nasazení), `spustit.bat` ho před stažením odloží stranou
do `git stash` – nic se nesmaže a napíše, co odložil. Vrátit ho jde příkazem
`git stash pop` v okně příkazového řádku ve složce aplikace.

**Starší verze `spustit.bat`** (do listopadu 2026) to ještě neumí a skončí
hláškou *Your local changes to the following files would be overwritten by
merge*. Jednou to vyřešte ručně: v Průzkumníku otevřete složku aplikace, do
adresního řádku napište `cmd` a Enter, v černém okně spusťte

    git -c user.name=aplikace -c user.email=aplikace@localhost stash

a pak znovu dvojklik na `spustit.bat`. Od té chvíle si s tím poradí sám.

## Přenos nastavení mezi instancemi

Co nastavíte v aplikaci (nový test, MDC, norma, pravidlo, článek, genová
karta, balíček pro sport, sport, nabídka objednávek, dotazník, volby pracoviště),
uloží se do databáze té instance. Aby to měla i druhá instance – zkušební
provoz na webu, druhý počítač, jednou fakultní server:

1. V instanci, kde jste to nastavili: **Nastavení → Další nastavení → Přenos nastavení →
   Stáhnout balíček**. Uloží se soubor `nastaveni-<zkratka>-<datum>.json`.
   Tlačítko **Jen genetika a články** stáhne jen genetiku, knihovnu článků
   a dotazník ke genetice (`genetika-<zkratka>-<datum>.json`) – bez
   zkušebních úprav testů, norem a voleb pracoviště.
2. V druhé instanci: **Nastavení → Další nastavení → Přenos nastavení → Nahrát balíček**.
   Ukáže se náhled, co je nové, co se změní a co je stejné; nic se nezapíše,
   dokud nekliknete **Načíst do této aplikace**.

Funguje oběma směry (web → počítač i počítač → web) a jen pro správce.
Historie přenosů na téže stránce říká, kdy se co stáhlo a načetlo.

Pravidla:

- Načtení **přidává a mění**: co jste v jedné instanci smazali, v druhé
  zůstane (smažte to tam ručně). Výjimkou je **genetika**, která se
  připravuje na jednom místě a zrcadlí se: smazané a přejmenované interakce,
  obecné nepřípustné výroky a prázdné vlastní oblasti se smažou i v druhé
  instanci (náhled je ukáže ve sloupci *Smazané*) – viz
  [genetika.md](genetika.md#přenos-genetiky-mezi-instancemi).
- Záznamy se párují podle kódů; stejné položky se nepřepisují, takže je
  v náhledu vidět, co přenos opravdu změní.
- Když se totéž upraví na obou stranách, platí to, co se načetlo později.
  Dokud se nastavení teprve tvoří, domluvte se, kde se co upravuje,
  a přenášejte často.
- Nepřenáší se klienti, měření, zprávy, objednávky a termíny, účty
  kolegů a jejich přístupy (garanty genetiky přiřaďte znovu), PDF článků,
  návrhy AI, klíče v `.env` ani jazykové modely.

Alternativa přes GitHub (počítače s gitem): **`ulozit-katalog.bat`** uloží
balíček do `katalog/katalog.json` a nahraje ho, **`nacist-katalog.bat`** ho
na druhém počítači načte. Na serveru totéž příkazem
`python manage.py import_katalog --organizace <zkratka>`; zkratku
organizace je potřeba zadat, pokud se na serveru jmenuje jinak.


## Kopie celé aplikace z PythonAnywhere (zkušební provoz)

Dokud jsou všude jen smyšlení klienti, je nejjednodušší přenést
z PythonAnywhere do lokální verze **všechno** najednou: databázi, nahrané
soubory a šifrovací klíče. Lokální verze je pak přesnou kopií webu – i se
smazaným a přejmenovaným, s účty (přihlašujete se stejně jako na webu),
připomínkami kolegů a smyšlenými klienty – a dá se v ní všechno ladit.

1. Na PythonAnywhere: **Nastavení → Další nastavení → Přenos nastavení → Stáhnout kopii celé
   aplikace**. Do Stažených souborů se uloží `ftvs-kopie-<datum>.zip`.
2. Na počítači zavřete okna aplikace: okno `spustit.bat` a minimalizovaná
   okna „Denni udrzba“ a „Sledovana slozka“.
3. Dvakrát klikněte na **`nacist-z-pythonanywhere.bat`** (nebo na něj
   stažený soubor přetáhněte myší), zkontrolujte, co kopie obsahuje,
   a napište `ano`.
4. Aplikaci spusťte jako obvykle souborem `spustit.bat`.

Co se při tom stane:

- lokální databáze, nahrané soubory a `.env` se nejdřív zazálohují do
  `Zalohy-FTVS` (návrat ze zálohy je popsaný níže),
- databáze a nahrané soubory se nahradí kopií a do `.env` se zapíšou
  šifrovací klíče z webu – ostatní nastavení v `.env` (model, cesty) zůstane,
- lokální jazykové modely (*AI zprávy → modely*) zůstanou, údaje o zálohách
  a údržbě webu se smažou a všichni se odhlásí,
- stažený soubor se smaže, protože obsahuje šifrovací klíče (do gitu se
  nedostane ani omylem – je v `.gitignore`).

Pojistky: kopii nabídne jen zkušební provoz (`DEMO_MODE=True`, jen smyšlená
data); kopie z novější verze aplikace se nenačte – nejdřív `spustit.bat`
stáhne novou verzi. Každé odmítnutí napíše „Nic jsem nezměnil“ – databáze
zůstane, jak byla.

Na to, co v lokální databázi je, se načtení neohlíží: příkaz ukáže, co kopie
nese a co je teď v lokální verzi, zeptá se a původní stav nejdřív zazálohuje
(složka `Zalohy-FTVS`). Zvláštní pojistka pro data studie byla 12/2026 zrušena
spolu s importem studie – kopie z webu jde načíst vždy.

**Počítač se skutečnými měřeními** (až takový bude): kopie by je nahradila –
zůstala by jen v záloze –, proto ji tam nenačítejte. Nastavení, genetiku
a články tam přeneste
**balíčkem** podle *Přenosu nastavení mezi instancemi* výše – na
PythonAnywhere *Stáhnout balíček*, na počítači (po `spustit.bat`, který
stáhne novou verzi) *Nahrát balíček*. Klienti a měření zůstanou. Účty se
balíčkem nepřenáší: garanta genů tam určete jednou ručně (*Genetika → Další
nastavení → Kdo za co odpovídá*), kdo text potvrdil a kdo rozhodl, přijde jako jméno.
Stažený `ftvs-kopie-….zip` na takovém počítači smažte – obsahuje šifrovací
klíče webu.
Co jste mezitím změnili jen v lokální verzi, kopie přepíše – nastavení proto
upravujte na PythonAnywhere. Až budou na počítači skutečná data, kopii už
nenačítejte; pak platí *Přenos nastavení mezi instancemi* výše.


## Záloha laboratorního počítače

Na laboratorním počítači jsou skutečná měření, ne jen ukázková data.
Jednou týdně (a před každou větší změnou) dvakrát klikněte na
**`zalohovat.bat`**. Uloží databázi, nahrané soubory a soubor `.env`
s klíči do složky `Zalohy-FTVS` ve vašem profilu; jinam ji uloží
`zalohovat.bat "E:\zalohy"`. Složku pak zkopírujte mimo počítač – na
šifrovaný disk nebo síťové úložiště fakulty; obsahuje jména klientů.
Nechává se posledních deset záloh, starší se mažou samy. Kromě toho
se jednou denně zálohuje samo – do podsložky `Zalohy-FTVS\denni`
(posledních sedm), viz `docs/provoz.md` a Nastavení → Další nastavení → Zálohy a provoz.

Bez `.env` jsou jména v záloze databáze nečitelná (klíč
`IDENTITY_ENCRYPTION_KEY`), proto patří do zálohy i on.

Obnova: zavřete okno aplikace, soubory `db.sqlite3`, `.env` a složku
`media` nahraďte těmi ze zálohy a spusťte `spustit.bat`.
