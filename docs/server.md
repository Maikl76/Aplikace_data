# Server v laboratoři: jeden počítač, dva vchody

Jeden silný počítač v laboratoři, na něm všechno: databáze, zprávy i lokální jazykový
model. Dostane se na něj dvěma vchody:

| | Vnitřní vchod | Vnější vchod |
|---|---|---|
| Odkud | počítače a tablety v laboratoři | internet, odkudkoli |
| Co umí | celá aplikace: klienti, měření, zprávy, nastavení | jen přihlášení a nastavení: Metodika testování, genové karty, články |
| Přihlášení | heslo | heslo **a kód z telefonu** |
| Spojení | http v síti laboratoře | vždy šifrované (https) |

Klienti, měření, zprávy, genetické výsledky, import, objednávky, zálohy, účty kolegů
ani administrace z vnějšího vchodu dostupné nejsou – **žádnému účtu, ani správci**. Portál
klienta a trenéra tak funguje jen v laboratoři; zprávy se předávají vytištěné nebo jako PDF.

Jazykový model běží na serveru. Zprávy píše jen z laboratoře; pomocníci v nastavení
(návrhy norem, poznatky z článků) ho používají i z vnějšího vchodu a nic neodchází ven.

## Čím je vnější vchod hlídaný

Vnější vchod je samostatný proces téže aplikace. Hlídá se na třech místech, aby jedna
chyba nestačila:

1. **Adresy.** Obslouží jen vyjmenované adresy nastavení; všechno ostatní skončí stránkou
   „Tohle jde jen z počítačů v laboratoři“.
2. **Dotazy.** Strážce v aplikaci nepustí žádný dotaz na tabulku, která není vyjmenovaná
   jako nastavení – ani z úlohy na pozadí.
3. **Databáze.** Na serveru s PostgreSQL se vnější vchod připojuje vlastním účtem, který na
   tabulky s daty klientů nemá žádná práva. Data nevydá ani při chybě v aplikaci.

Seznamy jsou obráceně, než je zvykem: vyjmenované je to, co vnější vchod *smí*. Nová
stránka i nová tabulka je zvenku nedostupná, dokud ji někdo vědomě nepovolí
(`apps/core/entrance.py`; test hlídá, že je každá tabulka zařazená).

Účty, přístupy ani hesla vnější vchod nemění (heslo si každý mění v laboratoři).
Přihlášení z laboratoře u něj neplatí a naopak – má vlastní cookies i vlastní tabulku
přihlášení.

**Co zůstává rizikem.** Data leží na počítači, který je z internetu vidět. Pojistky hlídají
aplikaci – její stránky a dotazy. Kdyby někdo dokázal na serveru spouštět vlastní programy
(ovládl systém, ne jen stránku aplikace), je u dat: oba vchody běží na jednom počítači pod
jedním účtem a čtou tentýž soubor s klíči. Proto: vyhrazený počítač, na kterém nikdo
nepracuje, aktuální Windows, zvenku otevřený jen port vnějšího vchodu a nastavení dohodnuté
s IT fakulty.

## Co se z vnějšího vchodu nedá

Části nastavení, které se počítají z dat klientů nebo se týkají serveru:

- interní reference, odhad MDC z vlastních měření, zkouška pravidla na skutečných
  testovacích dnech, náhled šablony zprávy, test z exportu přístroje,
- počty „sedí na N klientů“, počty vyplnění a nálezů (místo nich je pomlčka),
- mazání dotazníku, otázky, pravidla, balíčku pro sport a zaměření – zvenku není vidět, zda už
  na nich visí data, takže platí opatrnější odpověď a smazat jdou jen z laboratoře (vypnout
  a vyřadit jdou i zvenku),
- změna genotypů u genové varianty,
- cokoli, co mění **přístupy kolegů**: určit odpovědné metodiky u produktu, smazat
  produkt a – metodikovi s výběrem produktů – založit nový produkt (dostává k němu
  oprávnění); upravit, seřadit a skládat testy produktu jde i zvenku,
- provoz a zálohy, přenos nastavení, pracoviště a týmy, účty kolegů,
- asistentka (nápověda *O aplikaci* funguje).

Návrh pravidla od AI vznikne i zvenku, jen se nevyzkouší na testovacích dnech – návrh to
o sobě řekne a před schválením ho jde vyzkoušet v laboratoři.

Účet, kterému správce ještě nenastavil přístup (*Nastavení → Kolegové*), zvenku nic
neupraví a stránka mu to napíše. Přístupy se nastavují jen v laboratoři.

## Kód z telefonu

Druhý krok přihlášení: šestimístný kód z aplikace v telefonu (Google Authenticator,
Microsoft Authenticator, Aegis – zdarma, fungují bez internetu). Mění se každých 30 sekund.

- **Nastavení:** v laboratoři *Můj účet → Kód z telefonu → Nastavit* (chce heslo), načíst
  QR kód telefonem a opsat první kód. Z internetu se kód nastavit nedá – jinak by si ho
  nastavil i ten, kdo získal jen heslo.
- **Pojistky:** kód jde použít jednou; po pěti chybách se přihlášení na 15 minut zamkne.
- **Ztracený nebo nový telefon:** správce v *Kolegové* klepne u účtu na *Zrušit kód*
  a kolega si v laboratoři nastaví nový. Správci samotnému pomůže příkaz na serveru:
  `manage.py dvoufaktor --zrusit jmeno` (bez jména vypíše, kdo má kód nastavený).
- **Kód i v laboratoři:** `TWO_FACTOR_INSIDE=True` v nastavení serveru.

## Vyzkoušení bez serveru

**Na vlastním počítači.** Spusťte `spustit.bat` (stáhne novou verzi), **okno aplikace pak
zavřete** a spusťte `vyzkouset-vchody.bat`. Pustí vedle sebe oba vchody nad vaší místní
databází (používá stejnou adresu jako `spustit.bat`, proto nemohou běžet zároveň – kdyby
aplikace ještě běžela, zkouška to napíše):

- `http://localhost:8000` – vnitřní vchod: přihlaste se a v *Můj účet → Kód z telefonu* si
  kód nastavte,
- `http://localhost:8001` – vnější vchod: přihlaste se heslem a kódem; uvidíte jen nastavení
  a adresy s klienty odmítne.

S připsaným `sit` (`vyzkouset-vchody.bat sit`) jde vnější vchod otevřít i z telefonu na
domácí Wi‑Fi. Nic se neinstaluje; po zavření okna je vše jako dřív.

**Ze skutečného internetu, na PythonAnywhere.** Do souboru `.env` připište řádek
`OUTER_ENTRANCE=True` a na záložce Web klepněte na Reload. Celá ukázka se tím přepne na
vnější vchod: přihlásíte se odkudkoli, kód z telefonu si tam každý nastaví sám (jde to jen
proto, že je to zkušební provoz se smyšlenými daty) a je vidět jen nastavení. Po zkoušce
řádek smažte a znovu Reload.

## Co je potřeba od IT fakulty

1. Smí být server **počítač ve správě laboratoře** (Windows 11), nebo IT vyžaduje stroj
   ve své správě?
2. **Pevná adresa v síti laboratoře** pro vnitřní vchod (port 8000), dostupná jen z laboratoře.
3. **Veřejná adresa** (např. `diagnostika.ftvs.cuni.cz`) pro vnější vchod a šifrování – jedna
   z možností:
   - certifikát (dva soubory) pro server a z internetu otevřený jen port vnějšího vchodu,
   - brána fakulty, která šifrování zajišťuje a požadavky předává na port vnějšího vchodu.
4. Nic dalšího se z internetu neotevírá. Vnitřní vchod, databáze ani jazykový model zvenku
   vidět nesmějí.
5. Pokud IT veřejnou adresu nedá, stačí i **univerzitní VPN**: metodik se přes ni dostane
   na vnější vchod stejně.
6. Zálohy mimo počítač (složka `zalohy` na síťový disk nebo jiný stroj).

## Instalace serveru (Windows)

Předem na serveru:

- **Python 3.11 nebo novější** z python.org, při instalaci zaškrtnout *Add python.exe to
  PATH* a instalaci pro všechny uživatele. Stejná verze jako na počítači, kde vzniká balíček.
- **PostgreSQL 16** (instalátor z postgresql.org); heslo účtu `postgres`, které při instalaci
  zadáte, bude potřeba jednou. Bez PostgreSQL jde server pustit i na SQLite – pak ale
  chybí třetí pojistka (účet bez práv na data).
- Volitelně knihovna **GTK** pro PDF zpráv (bez ní aplikace nabídne zprávu v HTML)
  a lokální jazykový model (Ollama nebo LM Studio).

Postup:

1. Na počítači, kde aplikaci zkoušíte: `vytvorit-balicek.bat` → soubor
   `ftvs-verze-….zip` (asi 75 MB, nese i knihovny). Přeneste ho na flash disku.
2. Na serveru balíček rozbalte a spusťte `kod\server\instalovat-server.bat` **jako správce**.
3. Instalace se zeptá na složku serveru (výchozí `C:\FTVS-server`), adresy serveru v síti
   a databázi; u PostgreSQL na heslo účtu `postgres` (nikam se neukládá). Založí databázi,
   dva databázové účty, klíče, katalog a účet správce.
4. Ve složce serveru spusťte `spustit-server.bat` a otevřete `http://localhost:8000`.
5. Když vše funguje, okno zavřete a zapněte samočinné spouštění: pravým tlačítkem na
   `zapnout-samocinne-spousteni.bat` → *Spustit jako správce*. Server se pak spouští sám
   po zapnutí počítače, bez okna a bez přihlášeného člověka, pod účtem bez práv správce
   (Local Service).

### Složka serveru

| Co | K čemu |
|---|---|
| `server.env` | nastavení a klíče – jediný soubor, který se upravuje ručně |
| `verze\<označení>\` | kód verze a její knihovny; verze leží vedle sebe |
| `aktualni.txt`, `predchozi.txt` | která verze běží a ke které se jde vrátit |
| `data\` | nahrané soubory (a databáze, pokud běží na SQLite) |
| `zalohy\` | záloha před každou aktualizací a denní zálohy |
| `protokoly\` | výpisy procesů: `vnitrni.log`, `vnejsi.log`, `udrzba.log`, `stav.json`; `hlidac.log` – kdy hlídač startoval, který proces spadl, jak dopadla denní záloha |
| `spustit-server.bat`, `zastavit-server.bat`, `stav-serveru.bat` | spuštění v okně, zastavení, co běží |
| `aktualizovat-server.bat`, `vratit-verzi.bat`, `zalohovat-server.bat` | nová verze z balíčku, návrat, záloha |
| `zapnout-cteni-pdf.bat`, `cteni-pdf\` | čtení PDF článků Doclingem: balíček se přetáhne jednou, knihovny a modely pak leží v `cteni-pdf\` (níže) |
| `zapnout-samocinne-spousteni.bat`, `vypnout-samocinne-spousteni.bat` | spouštění po zapnutí počítače (jako správce) |

**Klíče v `server.env` se nikdy nemění a zálohují se zvlášť** – bez nich nejdou přečíst
jména ani genetické výsledky.

**Zálohy.** Databázi PostgreSQL zálohuje hlídač jednou denně do `zalohy\` (nechává
posledních 14) a před každou aktualizací zvlášť; databázi SQLite zálohuje denní údržba
aplikace. Záloha na vyžádání: `zalohovat-server.bat`. Složku `zalohy` kopírujte i mimo
server – na síťový disk nebo jiný stroj.

Jestli zálohy opravdu vznikají, je vidět v aplikaci: *Nastavení → Další nastavení → Zálohy a provoz* ukazuje,
kdy vznikla poslední denní záloha a kolik jich je, a když je poslední starší než dva dny,
objeví se tam (a v týdenním e‑mailu správci) upozornění. Nepovedenou zálohu zkusí hlídač za
hodinu znovu a důvod zapíše do `protokoly\hlidac.log`; server kvůli ní běžet nepřestane.
Na téže stránce je i přehled, kolik účtů má nastavený kód z telefonu.

### Zapnutí vnějšího vchodu

V `server.env` (potom server zastavit a spustit):

```
SERVER_OUTER=0.0.0.0:8443
OUTER_URL=https://diagnostika.ftvs.cuni.cz
DJANGO_CSRF_TRUSTED_ORIGINS=https://diagnostika.ftvs.cuni.cz
DJANGO_ALLOWED_HOSTS=…dosavadní…,diagnostika.ftvs.cuni.cz
```

a k tomu šifrování – jedno z:

```
SERVER_OUTER_CERT=C:\FTVS-server\certifikat\cert.pem
SERVER_OUTER_KEY=C:\FTVS-server\certifikat\key.pem
```

```
SERVER_OUTER_BEHIND_PROXY=True
```

(druhé, když šifrování zajišťuje brána fakulty před serverem). Bez šifrování se vnější
vchod nespustí. `OUTER_URL` zná i vnitřní vchod: ukáže adresu lidem v *Můj účet* a nabídne
jim nastavení kódu z telefonu.

## Nová verze: z vyzkoušené verze na flash disk

Server se ke GitHubu nepřipojuje. Dostane přesně to, co jste vyzkoušeli:

1. **Úprava** přibude v pracovní verzi na GitHubu.
2. **Vyzkoušení** na vašem počítači (`spustit.bat`) a na PythonAnywhere, na smyšlených datech.
3. **Balíček:** na vašem počítači `vytvorit-balicek.bat` (nebo `vytvorit-balicek.bat E:\`
   rovnou na flash disk). Nese verzi, kterou máte po posledním `spustit.bat`, a knihovny.
4. **Server:** soubor zkopírujte na server a přetáhněte ho na `aktualizovat-server.bat`.

Aktualizace sama: rozbalí novou verzi **vedle** staré a ověří každý soubor, založí jí
knihovny, zastaví server, **zálohuje databázi**, upraví ji na novou verzi, doplní katalog,
přepne ukazatel, spustí server a ověří, že odpovídá. Trvá to asi půl minuty.

**Když se něco nepovede**, vrátí verzi i databázi ze zálohy a pustí zpět starou – server
mezitím stál, takže se nic neztratí. Když se chyba ukáže až později, `vratit-verzi.bat`
vrátí kód předchozí verze; databázi už nevrací (mezitím se pracovalo), chybu je lepší
opravit novou verzí.

Na serveru se nic neprogramuje ani nezkouší. Nastavení (normy, pravidla, články) se
upravuje přímo v aplikaci a aktualizace ho nepřepíše.

## Čtení PDF článků (Docling)

PDF článku nečte počítač, ze kterého ho metodik nahrává, ale server – i když metodik
pracuje z domova přes vnější vchod. Aby AI dostala tabulky z článků správně (normy, MDC,
spolehlivost) a přečetla i naskenovaný článek, zapíná se na serveru **Docling**
(docs/clanky.md, *Čtení PDF*). Server knihovny z internetu nestahuje, proto přijde jako
balíček na flash disku – jednou; verze ho pak nenesou.

1. **Balíček:** na počítači, kde vznikají balíčky verzí (stejná verze Pythonu jako na
   serveru), spusťte `vytvorit-balicek-cteni-pdf.bat` (nebo `vytvorit-balicek-cteni-pdf.bat E:\`
   rovnou na flash disk). Nainstaluje tam Docling, stáhne modely (rozvržení stránky,
   tabulky, OCR), vyzkouší čtení a zabalí knihovny i modely do `ftvs-cteni-pdf-….zip`
   (asi 1–2 GB). Potřebuje internet.
2. **Server:** soubor zkopírujte na server a přetáhněte ho na `zapnout-cteni-pdf.bat` ve
   složce serveru. Rozbalí knihovny a modely do `cteni-pdf\` a ověří každý soubor,
   nainstaluje Docling do běžící verze (bez internetu), **vyzkouší čtení** na uloženém PDF
   z knihovny (jinak na ukázkovém s tabulkou) a teprve po úspěšné zkoušce zapíše do
   `server.env` `PDF_READER=docling` a `DOCLING_DIR=…\cteni-pdf\modely` a server
   restartuje. Když něco nevyjde, nic se nezapne a server čte PDF jako dřív.

**Aktualizace a návrat:** každá další verze si Docling z `cteni-pdf\` nainstaluje sama, ještě
než se server zastaví (bez internetu); `vratit-verzi.bat` ho doinstaluje do předchozí verze.
Když se to nepovede (třeba nová verze aplikace chce novější Docling), aktualizace se kvůli
tomu nezastaví – vypíše upozornění, články se čtou jednoduše a stačí vytvořit nový balíček
a přetáhnout ho znovu. **Vypnutí:** v `server.env` `PDF_READER=pypdf`, server zastavit
a spustit.

## Aplikace ve vlastním okně

Aplikace má ikonu a popis pro prohlížeč. V Edge: nabídka *… → Aplikace → Nainstalovat
tento web jako aplikaci*; v Chrome: *⋮ → Odeslat, uložit a sdílet → Nainstalovat stránku
jako aplikaci*. Vznikne ikona „Funkční testování FTVS“ na ploše a v nabídce Start a aplikace
se otevírá ve vlastním okně bez adresního řádku. Na počítačích v laboratoři se takhle
„instaluje“ adresa vnitřního vchodu; nic dalšího se na ně nedává.

## Co je ověřené a co ne

Ověřeno skutečným během (na Linuxu, se smyšlenými daty): balíček s knihovnami → instalace
bez internetu → oba vchody (vnější šifrovaně) → přihlášení heslem a kódem přes síť →
aktualizace za běhu → schválně rozbitá verze a samočinný návrat → ruční návrat, záloha,
zastavení. Pojistka v databázi je ověřená na skutečném PostgreSQL: účet vnějšího vchodu
data klientů nepřečte, ani když se strážce v aplikaci vypne.

**Neověřeno skutečným během:** části vázané na Windows – dávkové soubory, naplánovaná
úloha pro samočinné spouštění, brána Windows, instalace knihoven na Windows a PDF přes
GTK. Jejich první spuštění na serverovém počítači bude zároveň jejich zkouškou.

## Související

- [aktualizace-serveru.md](aktualizace-serveru.md) – totéž pro linuxový server s gitem,
- [offline-server.md](offline-server.md) – linuxový server v kontejnerech,
- [pristupy.md](pristupy.md) – role a oprávnění účtů,
- [provoz.md](provoz.md) – denní údržba a zálohy.
