# Platforma pro funkční testování – FTVS UK

Sběr dat z přístrojů (force plate, dynamometrie, spiroergometrie, složení
těla), opakované měření klientů v čase, srovnání s normami a vydávání
zprávy s doporučeními podloženými literaturou.

Zpráva se předává poskytovateli zdravotních služeb (AKESO) jako podklad.
**Data tečou jedním směrem ven** – platforma nikdy nedrží zdravotnickou
dokumentaci.

Nahrazuje původní Streamlit aplikaci, která zůstává v `legacy/`, dokud
nová platforma nepokryje všechno, co uměla.

## Rychlý start

### S Dockerem (doporučeno)

Takhle běží aplikace stejně jako na serveru — PostgreSQL, fronta úloh
i generování PDF.

```bash
cp .env.example .env          # doplňte DJANGO_SECRET_KEY
make build
make migrate
make seed                     # katalog + fiktivní data pro vývoj
make up                       # http://localhost:8000
```

Přihlášení po `make seed`: `admin` / `demo-heslo-1234` (jen pro vývoj); portál
klienta `klient`, rodiče `rodic`, trenéra `trener` a metodika `metodik` se stejným heslem.

Bez `make` jsou to tytéž příkazy přes
`docker compose run --rm web python manage.py <příkaz>`.

### Bez Dockeru, jen na prohlédnutí

Když se chcete na aplikaci jen podívat a nechcete instalovat Docker.
Data jdou do souboru SQLite místo PostgreSQL.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements/dev.txt

export DJANGO_SECRET_KEY=jen-na-prohlednuti      # Windows: set ...
export DATABASE_URL=sqlite:///db.sqlite3

python manage.py migrate
python manage.py seed_demo
python manage.py runserver         # http://localhost:8000
```

**Tohle je jen na prohlédnutí, ne na provoz.** SQLite se v typech chová
jinak než PostgreSQL a neumí pgvector, takže na něm nelze ověřit, že
aplikace poběží i v ostrém nasazení. Reálná data sem nepatří.

### Windows na dvojklik

| Soubor | Kdy |
|---|---|
| `zalozit.bat` | jednou na novém počítači: prostředí, knihovny, `.env`, databáze, ukázková data |
| `spustit.bat` | pokaždé: stáhne novou verzi (`git pull`), upraví databázi, spustí aplikaci a ve vlastních oknech hlídač sledované složky a denní údržbu (záloha, úklid, připomínky, týdenní stav správci) |
| `zalohovat.bat` | záloha navíc, mimo denní: databáze, nahrané soubory a `.env` s klíči do `Zalohy-FTVS` (nebo do složky zadané jako parametr) |
| `ulozit-katalog.bat` | po změně katalogu v administraci: uloží ho do repozitáře a nahraje |
| `nacist-katalog.bat` | na druhém počítači: načte uložený katalog |
| `nacist-z-pythonanywhere.bat` | zkušební provoz: načte kopii celé aplikace stažené na PythonAnywhere (*Nastavení → Další nastavení → Přenos nastavení*); lokální stav nejdřív zazálohuje – viz [docs/vice-pocitacu.md](docs/vice-pocitacu.md) |
| `vyzkouset-vchody.bat` | zkouška serveru se dvěma vchody na vlastním počítači: `localhost:8000` celá aplikace, `localhost:8001` vnější vchod jen pro nastavení (heslo a kód z telefonu); aplikace spuštěná přes `spustit.bat` musí být zavřená – viz [docs/server.md](docs/server.md) |
| `vytvorit-balicek.bat` | balíček vyzkoušené verze pro server (`ftvs-verze-….zip`, i s knihovnami); na server se přenese na flash disku |

Postup pro práci na víc počítačích a přenos nastavení mezi instancemi je v [docs/vice-pocitacu.md](docs/vice-pocitacu.md),
server v laboratoři se dvěma vchody (vnitřní pro laboratoř, vnější z internetu jen pro nastavení s kódem z telefonu), jeho instalace a aktualizace z flash disku v [docs/server.md](docs/server.md),
původní úvaha o přístupu přes web v [docs/pristup-pres-web.md](docs/pristup-pres-web.md),
import z VALD v [docs/import-vald.md](docs/import-vald.md),
nový přístroj (DEXA, InBody…) bez programování v [docs/novy-pristroj.md](docs/novy-pristroj.md),
DSI, ODS a kontrola pokusů v [docs/diagnostika.md](docs/diagnostika.md),
metodika testování (produkt krok za krokem, čtyři otázky u výsledku, kdo rozhoduje) v [docs/metodika.md](docs/metodika.md),
vědecké články (nahrát, co jsme v článku našli, použít ve zprávách) v [docs/clanky.md](docs/clanky.md),
balíčky pro sport, Týmové testování, Přehled na týden a týmový přehled v [docs/balicky.md](docs/balicky.md),
stopky, RPE, QR karty a tablet v síti v [docs/terenni-testovani.md](docs/terenni-testovani.md),
plán opakování, Kdo je na řadě a připomínky v [docs/opakovane-mereni.md](docs/opakovane-mereni.md),
výchozí měření, MDC z vlastních dat a semafor připravenosti v [docs/vychozi-mereni-a-pripravenost.md](docs/vychozi-mereni-a-pripravenost.md),
MDC a SWC pro skupiny klientů (sport, věk, pohlaví…), návrhy z literatury a historie v [docs/mdc-a-swc.md](docs/mdc-a-swc.md),
pravidla (nálezy a doporučení do zpráv, souvislosti mezi metodikami včetně genotypu), jejich stavy a historie verzí v [docs/pravidla.md](docs/pravidla.md),
zprávy (kdo na zprávu čeká, stránka se třemi otázkami, jedno vydání pro klienta, trenéra i lékaře, krátká a podrobná podoba, úpravy jedné zprávy, živá verze v portálu a týmová zpráva pro trenéra) v [docs/zpravy.md](docs/zpravy.md),
nároky sportu (co ve sportu rozhoduje), část zprávy „Co to znamená pro váš sport“ a poznatky z článků v [docs/naroky-sportu.md](docs/naroky-sportu.md),
objednávky od klientů v [docs/objednavky.md](docs/objednavky.md),
asistentka (co teď, ukázat kde, průvodci přes stránky, dotazy k aplikaci z nápovědy a hlas) v [docs/asistentka.md](docs/asistentka.md),
aktualizace aplikace na serveru v [docs/aktualizace-serveru.md](docs/aktualizace-serveru.md),
server bez internetu (instalace a aktualizace z flash disku) v [docs/offline-server.md](docs/offline-server.md).

Generování PDF (`requirements/pdf.txt`) je záměrně bokem — WeasyPrint
potřebuje systémové knihovny, které se instalují nepříjemně. Bez něj
aplikace funguje a zprávu ukáže v HTML; PDF nevyrobí a řekne to.

## Zásady, které tvarují kód

**Vyvíjí se na syntetických datech.** Reálná data klientů nepatří na
notebook – poprvé se objeví až na fakultním serveru. `seed_demo` vygeneruje
fiktivní klienty; pro testování na reálných tvarech dat stávající Excely
nejdřív anonymizujte.

**Metrika je záznam v databázi, ne konstanta v kódu.** Nový test se zakládá
v administraci (`catalog`), ne editací slovníků a nasazením nové verze.

**Kvalifikátory nepatří do názvu metriky.** Strana, režim, rychlost a segment
jsou pole na `Measurement`. Díky tomu platí jedno pravidlo pro asymetrii
napříč všemi testy.

**Ukládají se pokusy, ne průměry.** Tři výskoky nesou jinou informaci než
jejich průměr. Raw export z přístroje se archivuje a nikdy nepřepisuje.

**Bez MDC se netvrdí zlepšení.** Změna, která nepřesáhne nejmenší
detekovatelnou změnu, je šum měření – a zpráva to takhle řekne.

**V provozních tabulkách není jméno.** Klient vystupuje pod pseudonymem;
identita žije šifrovaně v odděleném trezoru s vlastním oprávněním.

## Struktura

| Modul | Obsah |
|---|---|
| `apps/core` | organizace, uživatelé, role, audit, scoping |
| `apps/subjects` | klienti, oddělená identita, souhlasy |
| `apps/catalog` | protokoly, metriky, normy – hlavní obyvatel administrace |
| `apps/measurements` | testovací dny, pokusy, měření, zdrojové soubory |
| `apps/ingest` | adaptéry na formáty přístrojů, staging, validace |
| `apps/analytics` | z-skóry, trendy, MDC/SWC, asymetrie |
| `apps/evidence` | knihovna vědeckých článků |
| `apps/rules` | pravidla jako data + nálezy |
| `apps/reports` | generování a předávání zpráv |
| `apps/external` | šev pro AKESO (jen omezení zátěže, žádné nálezy) |
| `apps/genetics` | klienti ve třech krocích, geny ve čtyřech otázkách potvrzených garantem, souhlas 18+, šifrované genotypy – `docs/genetika.md` |
| `apps/assistant` | asistentka: co teď, ukázat kde, průvodci, dotazy k aplikaci z nápovědy a hlas – `docs/asistentka.md` |

Technologie: Django 5 + PostgreSQL (lokálně SQLite) + HTMX + Plotly,
WeasyPrint na PDF. Text zprávy píše jazykový model ve vlákně aplikace; fronta
úloh ani objektové úložiště nejsou potřeba, soubory jsou na disku v `media/`.

Knihovny pro prohlížeč jsou v `static/vendor/`, ne z CDN — fakultní server
může být za firewallem bez přístupu do internetu a aplikace načítající
skripty z CDN by se tam nespustila. Podrobnosti a postup aktualizace jsou
v `static/vendor/README.md`.

## Migrace dat z původní aplikace

Excel ze Streamlit aplikace se importuje buď přes webové rozhraní
(**Import** v menu), nebo z příkazové řádky:

```bash
python manage.py import_legacy data/historical_data.xlsx            # jen náhled
python manage.py import_legacy data/historical_data.xlsx --commit   # uložení
```

Obojí jde stejnou cestou: soubor → přečtení (staging) → otázky → uložení. Lidé
z původní aplikace noví v téhle se založí, až to na webu potvrdíte (v příkazu
přepínačem `--commit`).

Co se při tom děje:

- **Sloupce se rozloží na kvalifikátory.** Osm sloupců typu
  `Vnitrni rotace koncentricka (210°/s)` jsou ve skutečnosti dvě metriky ×
  dva režimy × dvě rychlosti. Mapování je v `apps/catalog/seed_data.py`
  (`LEGACY_COLUMN_MAP`).
- **Jména se neukládají.** Klient dostane pseudonymní kód `FTVS-nnnn`
  a hash identifikace, díky kterému se příští import téže osoby spáruje.
  Staging drží jméno jen pro náhled a po uložení se maže.
- **Nezmapované sloupce se ohlásí.** Tiše zahozený sloupec je při migraci
  to nejhorší, co se může stát.
- **Hodnoty mimo obvyklé rozmezí se uloží, ale nepočítají**, dokud je někdo
  nepotvrdí — chyba přístroje je taky informace, do zprávy ale nepatří.
- **Stejný soubor podruhé nic nezdvojí** (otisk obsahu a označení testu ze
  zdroje); doplní se jen to, co chybí. Uložený import jde vrátit zpět.

Jedno omezení, které nejde obejít: **původní formát nerozlišoval stranu.**
Historická data se proto importují bez strany a asymetrii z nich spočítat
nelze. Nová měření už stranu nesou.

## Administrace

`http://localhost:8000/admin/` — správa všeho, co se nedělá v běžném provozu.

Po prvním nasazení spusťte jednou:

```bash
python manage.py seed_roles     # skupiny oprávnění pro role
```

### Nový test

1. **Katalog → Metriky** — založit metriky, které test produkuje (kód,
   jednotka, žádoucí směr, MDC/SWC, obvyklé rozmezí).
2. **Katalog → Protokoly** — založit protokol a dole v tabulce k němu
   přidat metriky i s kvalifikátory: `sides` `["L","R"]`, `modes`
   `["con","ecc"]`, `speeds` `[210, 300]`, `segments`.

Zadávací obrazovka pro ten test vznikne sama — nic se neprogramuje.

### Lidé a přístup

Účty kolegů zakládá správce v **Nastavení → Kolegové** na jedné stránce:
kdo to je, co bude dělat a které klienty uvidí; vedle je hned vidět, co
bude smět. Vznikne účet bez hesla a jednorázový odkaz (platí 7 dní), kterým
si kolega heslo nastaví sám. Odkaz mu správce předá jakkoli, poštovní
server není potřeba; *Odkaz na heslo* slouží i jako „zapomenuté heslo“.
Heslo si pak každý změní sám v *Můj účet* (ikona klíče vlevo dole). Účet
jde vypnout, nebo smazat – účet bez historie zmizí celý, u účtu s historií
zůstane jen jméno v historii (kdo měřil, vydal zprávu). Celé Nastavení
popisuje [docs/nastaveni.md](docs/nastaveni.md), přístupy
[docs/pristupy.md](docs/pristupy.md). Role předvyplní oprávnění:

| Role | Co smí (výchozí) |
|---|---|
| **Správce** | vše včetně uživatelů, přístupů a provozu |
| **Laborant / diagnostik** | zadávat a opravovat měření, importovat, klienti, připravit zprávu k vydání – pro přidělené sporty, se jmény; **nevydává a nesmí mazat měření** |
| **Metodik** | odpovídá za sporty a metodiky měření: balíčky pro sport, normy, pravidla, testy a MDC, vydává zprávy pro své sporty; bez jmen |
| **Výzkumník** | jen číst; identitu klientů nevidí. Aplikace mu každé uložení odmítne. |
| **Klient / zákonný zástupce** | vlastní portál `/muj/`: své výsledky, zprávy pro klienta, dotazníky, souhlasy a sdílení s trenérem; účet vzniká z pozvánky (karta klienta, potvrzení objednávky) nebo odkazem na e‑mail uložený v laboratoři (viz [docs/portal.md](docs/portal.md)) |
| **Trenér** | vlastní portál `/trener/`: jen klienti, kteří mu sdílení potvrdili, jménem; trendy, přehled skupiny, zprávy pro trenéra; o sdílení žádá kódem klienta |

Do administrace se dostane jen uživatel s příznakem **„Stav týmu"**
(`is_staff`).

**Trenéři a klienti do administrace nepatří.** Administrace Djanga umí
oprávnění na úrovni modelu, ne řádku — trenér by v ní viděl všechny týmy.
Pracují v portálu (`/muj/`, `/trener/`), který hlídá, na čí data vidí
(`apps/subjects/access.py`); účet trenéra zakládá správce na stránce
Kolegové, účet klienta vzniká z pozvánky.

**Hádání hesla.** Po pěti špatných pokusech se dvojice účet + adresa na
čtvrt hodiny zamkne (django-axes, bez internetu, záznam v databázi).

### Mazání klienta

Klienta s naměřenými daty databáze smazat nedovolí a je to záměr:
v longitudinálních datech by chyběl navždy. Místo toho **Deaktivovat** —
zmizí ze seznamů, data zůstanou.

Pro **výmaz podle GDPR** slouží *Anonymizovat* (karta klienta → tužka →
*Další akce*, jen správce). Smaže identitu, kontakt, údaje z objednávek,
identifikátory z přístrojů a podepsané souhlasy a jméno nahradí kódem i ve
zprávách (také vydaných, i v jejich PDF), v poznámkách a v záznamu změn
(`apps/subjects/erase.py`). Měření zůstanou, ale už je nelze spojit
s konkrétní osobou — což je u výzkumných dat obvykle to, co se po výmazu
požaduje. Původní soubory z přístrojů a starší zálohy výmaz nemění.

## Zadávání u přístroje

**Přehled testování → Nový testovací den → přidat protokol → zadat hodnoty.**

Zadávací mřížka se **generuje z definice protokolu**, ne z kódu. Protokol
v katalogu říká, jaké kombinace se u něj měří:

```
ProtocolMetric(metric=shoulder_ir_torque,
               sides=["L","R"], modes=["con","ecc"], speeds=[210,300])
```

Z toho vznikne 8 řádků × počet pokusů. Nový protokol založený v administraci
tedy dostane obrazovku sám, bez psaní formuláře.

Obrazovka počítá s tabletem u přístroje: velká pole, číselná klávesnice
(`inputmode="decimal"`), čárka i tečka jako oddělovač, tlačítko pro uložení
drží dole. Číslo mimo obvyklé rozmezí ukazatele se uloží, ale **nepočítá se**,
dokud ho někdo nepotvrdí, stejně jako při importu (`Measurement.objects.counted()`).
Rozptyl pokusů nad mezí metriky a čísla, která nesedí, hlásí
mřížka už při psaní (`static/js/zadavani.js`, po uložení totéž ze serveru).

**Režim u přístroje** (`/mereni/provedeni/<id>/u-pristroje/`) je táž mřížka
na celé obrazovce bez menu: postup testů, velká tlačítka *Uložit a další
test*, RPE pod mřížkou, po posledním testu shrnutí dne a *Další klient*.
Viz `docs/terenni-testovani.md`.

**Sledovaná složka**: s `IMPORT_WATCH_DIR` v `.env` spouští `spustit.bat`
hlídač (`manage.py hlidat_slozku`), který nové soubory z přístroje nahraje za
vás: jasné uloží, ostatní čekají v Importu na odpověď. Viz `docs/import-vald.md`.

**Denní údržba** (`manage.py udrzba`, spouští ji `spustit.bat`, na serveru
plánovaná úloha s `--jednou`): záloha SQLite do `Zalohy-FTVS/denni`, úklid
starých importů, připomínky měření a jednou týdně e‑mail správci se stavem
pracoviště (bez jmen). Zálohu umí kopírovat i na flash disk nebo síťový disk.
Stav je v Nastavení → Další nastavení → Zálohy a provoz a co nesedí, řekne správci
Přehled. Viz `docs/provoz.md`.

**Interní referenční hodnoty** (`apps/analytics/reference.py`): pásmo
P25–P75 z vlastních měření pracoviště podle sportu, pohlaví a věku, od
minimálního počtu klientů a podle souhlasů; jen v laboratoři (karta
klienta, týmový přehled), nikdy do zprávy ani do portálu. Viz
`docs/interni-reference.md`.

## Grafy

Karta klienta ukazuje vývoj klíčových metrik a asymetrii z posledního
měření. Figury se skládají v Pythonu (`apps/analytics/charts.py`) a do
prohlížeče jdou jako JSON, kde je vykreslí plotly.js.

Tři rozhodnutí, která stojí za vysvětlení:

- **Osa pokrývá aspoň trojnásobek MDC.** Useknutá osa je nejsnazší způsob,
  jak z grafu udělat lež — kolísání v řádu chyby měření by jinak vypadalo
  jako dramatický vývoj.
- **Asymetrie se vynáší v procentech, ne v absolutních hodnotách.** Newtony
  z IMTP a bezrozměrný poměr IR/ER na jedné ose znamenají, že je vidět jen
  ta největší veličina a zbytek splyne s nulou.
- **Směr nese poloha, ne barva.** Červená u pravé strany by znamenala „pravá
  je špatně“, což není pravda. Barvou se hlásí jen překročený práh a je to
  navíc napsané v tabulce pod grafem.

Paleta prošla kontrolou na odlišitelnost při barvosleposti a na kontrast
vůči podkladu v obou režimech.

## Doporučení a zprávy

Doporučení vzniká ve třech vrstvách a v tomhle pořadí:

1. **Pravidla** (`apps/rules`) — deterministická, jediné místo, kde vznikají
   čísla. Podmínka je JSON v databázi, ne kód:

   ```json
   {"metric": "ir_er_ratio", "op": "<", "value": 1.0, "where": {"speed": 210}}
   {"asymmetry": "*", "op": ">", "value": 10}
   {"change": "cmj_height", "op": "<", "value": 0, "require_mdc": true}
   {"z": "vo2max", "op": "<", "value": -1.0}
   ```

2. **Evidence** (`apps/rules/evidence.py`) — citace visí na pravidle, ne na
   volném textu, takže je u každého tvrzení dohledatelné, odkud se vzalo.
   Neschválený článek se do zprávy nedostane a neshoda populace se hlásí.

3. **Text** (`apps/reports/narrative.py`) — lokální jazykový model (Ollama)
   z hotových faktů napíše krátký český text „To hlavní“. Nic nepočítá ani
   nehodnotí; `verify_numbers()` po generování zkontroluje, že každé číslo
   v textu pochází z dat, a jinak použije šablonu. Bez modelu se text
   skládá ze šablon. Návod v [`docs/lokalni-ai.md`](docs/lokalni-ai.md).

**Kontraindikace.** Pravidlo může mít `{"load_restriction": true}` — pokud má
klient platné omezení zátěže z `external.ExternalExam`, doporučení se
nevydá. Nález se ale nezahazuje: uloží se s důvodem, aby bylo doložitelné,
že pravidlo sedělo a proč se nic nedoporučilo.

**Souhrn za období a plnění doporučení.** Vedle zprávy z jednoho dne je
souhrn za období (`apps/reports/period.py`): klíčové ukazatele od prvního
k poslednímu měření, nejlepší v období, hodnoty po měřeních, grafy, cíle
a doporučení z období. Doporučení z minulé zprávy posoudí diagnostik při
dalším dni jedním klikem (`apps/reports/followup.py`) a nová zpráva na ně
naváže. Viz `docs/souhrn-za-obdobi.md`.

**Vydání je nevratné.** Rozepsaná zpráva → vydání (vědomý krok, najednou všem
vybraným čtenářům) → předání. Vydanou
zprávu nelze upravit; oprava se řeší novou verzí, která tu starou nahrazuje.
Bez platného souhlasu (`Consent.Scope.REPORT_HANDOVER`) se zpráva nepředá.
Zpráva je pod pseudonymem; jméno klienta do ní laborant nebo správce přidá
vědomě zaškrtnutím u konkrétní zprávy – takovou zprávu pak v aplikaci otevřou
zase jen oni, trenér či lékař ji dostane předáním.
Ke každé se ukládá otisk vstupů a verze pravidel, takže jde zpětně
zrekonstruovat, proč říká to, co říká.

Vedle PDF vzniká **strojově čitelná příloha** (JSON) s nálezy, hodnotami
a citacemi. Když ji přijímající systém neumí, nic se neděje; až umět bude,
načte si hodnoty rovnou.

Ukázková pravidla se zakládají jako **návrhy** (vypnutá). Prahy v nich jsou ilustrativní
a nemají citace — zapnout je smí až člověk, který za ně ručí. Každá změna pravidla
je nová verze; starší verze zůstává i s nálezy a s tím, kdo, kdy a proč ji změnil
([docs/pravidla.md](docs/pravidla.md)).

## Stav

Hotové:

- datový model, administrace katalogu, scoping podle organizace
- analytická vrstva (MDC/SWC, asymetrie, výběr normy)
- import z přístrojů: jasný soubor se uloží sám, jinak tři otázky, jde vrátit zpět
- import z původního Excelu: adaptér, web i příkaz
- zadávání měření generované z definice protokolu, uzpůsobené tabletu
- grafy na kartě klienta
- pravidla, evidence, generování a vydávání zpráv
- Docker pro vývoj i provoz, 71 testů

Další kroky:

1. **Inventář metrik** — projít reálné exporty z přístrojů, doplnit katalog
   a hlavně MDC/SWC z literatury (`seed_catalog` je schválně nechává prázdné)
2. **Normy a pravidla** — naplnit `catalog.Norm` a ověřit prahy v pravidlech,
   připojit k nim literaturu; teprve pak je zapnout
3. **Adaptéry na přístroje** — `apps/ingest/adapters/`, kostra i registr jsou
   hotové; přidat ForceDecks, Biodex/HUMAC, Cosmed
4. **Generování textu na pozadí** — hotové ve vlákně aplikace (stránka
   na model nečeká); fronta úloh až při víc souběžných uživatelích na serveru

## Vývoj

```bash
make test     # pytest
make lint     # ruff
make logs
```

## Nasazení

**Zkušební provoz pro kolegy** — smyšlená data, zapnutý `DEMO_MODE`
(varovný pruh na každé stránce, naplnění ukázkovými daty, reset na jeden
příkaz). Jinak funguje všechno stejně jako v laboratoři, aby si kolegové
mohli vyzkoušet celý postup včetně nahrávání souborů. Co jim nesedí, napíšou
tlačítkem *Připomínka* (dole v menu i u každého postupu); správce připomínky
vyřizuje v menu *Připomínky*. Postupy vedou kroky: *Přehled* dnem, *Stav
pracoviště* nastavením, *Genetika* geny i klientem (viz
[docs/pruvodci.md](docs/pruvodci.md)); kroky napříč aplikací, průvodce přes
stránky a odpovědi z nápovědy nabízí *Asistentka* vpravo dole
([docs/asistentka.md](docs/asistentka.md)):

- **PythonAnywhere** — zdarma, bez platební karty, server v EU. Postup
  v [`deploy/pythonanywhere.md`](deploy/pythonanywhere.md).
- **Fly.io** — placené podle využití (jednotky dolarů měsíčně), plný
  Docker včetně PDF. Postup v [`deploy/fly.md`](deploy/fly.md).

**Vlastní server:**

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

Před nasazením na fakultní server ověřte s IT:

- virtuální server se **správou OS a zálohováním** (ne fyzický stroj ve vaší režii)
- zálohu **mimo budovu** – `deploy/backup.sh` je jen dump, PITR vyžaduje archivaci WAL
- přístup zvenčí: VPN, nebo publikovaná služba s TLS
- zda je povinné **univerzitní přihlašování** (CAS/Shibboleth) – ovlivní autentizaci
- zda je Docker povolený

Zálohy obsahují tatáž citlivá data jako databáze – šifrujte je.
Jednou za čtvrt roku obnovu vyzkoušejte.

## Ochrana osobních údajů

Zpracovávají se údaje o zdraví (zvláštní kategorie podle čl. 9 GDPR).
Před nasazením s reálnými daty je potřeba vyřešit s pověřencem FTVS:
posouzení vlivu (DPIA), členěné souhlasy, retenční politika, role
a auditní přístupy. Model je na to připravený (`Consent`, `AuditLog`,
oddělená identita), ale technika nenahrazuje rozhodnutí.
Genetické údaje (modul genetiky) mají vlastní souhlas jen pro dospělé,
vlastní šifrovací klíč a odvolání souhlasu je maže; pro výzkum je jen
anonymizovaný export se souhlasem s výzkumem – viz `docs/genetika.md`.
