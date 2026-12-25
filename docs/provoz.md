# Zálohy a provoz: denní údržba

> Server v laboratoři se dvěma vchody (vnitřní pro laboratoř, vnější z internetu jen pro
> nastavení) má vlastní návod: [server.md](server.md) – hlídač procesů, denní záloha
> PostgreSQL, aktualizace z balíčku. *Nastavení → Další nastavení* tam navíc ukazuje adresu
> vnějšího vchodu a kolik účtů má nastavený kód z telefonu.

Aplikace si jednou denně sama udělá údržbu, aby provoz nestál na tom, že
si někdo vzpomene. Jestli všechno běží, řekne jednou větou **Nastavení →
Další nastavení → Zálohy a provoz**; tam je i *Zálohovat teď*. Když něco nesedí
(stará nebo nepovedená záloha, málo místa, údržba neběží), nemusí se to hledat:
správce to uvidí na Přehledu v části *Čeká na správce*
([nastaveni.md](nastaveni.md)).

## Co údržba dělá

1. **Záloha** databáze, nahraných souborů (`media`: exporty, PDF, souhlasy)
   a souboru `.env` s klíči – jen u databáze SQLite, tedy na laboratorním
   počítači a ve zkušebním provozu na PythonAnywhere. Ukládá do
   `BACKUP_DIR/denni` (bez nastavení `Zalohy-FTVS/denni` ve vašem
   profilu), nechává posledních `BACKUP_KEEP_DAILY` dní (výchozí 7), z každého
   dřívějšího dne tu poslední – několik ručních záloh za sebou starší nevytlačí. Zálohy
   před aktualizací (`pa-update.sh`, `zalohovat.bat`) leží o složku výš
   a mají vlastní limit. Server s PostgreSQL zálohuje `deploy/backup.sh`
   z cronu – tam se tento krok přeskočí. Nahraný soubor, který se od minulé
   zálohy nezměnil, se podruhé neukládá (pevný odkaz), každá záloha je ale
   úplná a jde zkopírovat jinam. Když na disku dojde místo, záloha to řekne;
   starší zálohy kvůli místu maže sama jen ukázka na PythonAnywhere
   (`DEMO_MODE`), jinde o nich rozhodne člověk.
   Když správce vybral **druhé místo**, zálohu tam i zkopíruje (níže).
2. **Úklid starých importů**: soubory z přístrojů, na které 30 dní nikdo
   neodpověděl, a zahozené se smažou (uložené nikdy).
3. **Čísla mimo obvyklé rozmezí**: když metodik rozmezí ukazatele změnil,
   srovnají se s ním i uložená čísla. Co do něj nepatří, čeká na potvrzení
   a nepočítá se ([import-vald.md](import-vald.md)).
4. **Připomínky dalšího měření** (totéž, co dělal Přehled a příkaz
   `pripomenout_mereni`): e‑mail klientům, kterým se blíží termín.
5. **Stav správci e‑mailem** jednou týdně (`STATUS_MAIL_WEEKDAY`,
   0 = pondělí): za posledních 7 dní počty testovacích dnů, vydaných
   zpráv, nových klientů a importů; co čeká (klienti bez zprávy, soubory
   z přístrojů bez odpovědi, připomínky kolegů, kdo je na řadě); záloha, místo na disku,
   chyby (importy, které nešly načíst; selhaná záloha), jazykový model,
   hlídač sledované složky. **Bez jmen a výsledků klientů.** Jde
   správcům pracoviště, kteří mají v účtu e‑mail; bez poštovního serveru
   (`EMAIL_HOST`) neodejde a stav je jen v aplikaci.

## Kde běží

| Prostředí | Jak |
|---|---|
| Laboratorní počítač (Windows) | `spustit.bat` otevře okno *Denni udrzba* (`manage.py udrzba`), které běží dokola a každý den to udělá jednou – hned po startu, když dnes ještě neproběhla. Okno nechte otevřené jako to hlavní. |
| PythonAnywhere | plánovaná úloha (*Tasks* → denní): `~/.virtualenvs/ftvs/bin/python ~/Aplikace_data/manage.py udrzba --jednou` – zálohuje do `~/Zalohy-FTVS/denni`. Nahrazuje dřívější úlohu `pripomenout_mereni`. |
| Server (PostgreSQL) | cron: `manage.py udrzba --jednou` jednou denně (úklid, připomínky, stav); zálohu dělá `deploy/backup.sh`. |
| Pojistka | Když nic z toho neběží, údržbu spustí první otevření Přehledu v daný den (`MAINTENANCE_IN_WEB=True`). Záloha pak proběhne během načtení stránky – u velké databáze to chvíli trvá, proto je lepší mít příkaz. |

Ručně: v *Zálohy a provoz* je **Zálohovat teď**, u týdenního e‑mailu
**Poslat teď** a v *Podrobnostech* **Spustit údržbu teď**. Z příkazové řádky
`manage.py udrzba --jednou` (dnes podruhé: `--znovu`; jen e‑mail se stavem:
`--stav`).

## Kopie na jiném místě

Denní záloha leží na stejném disku jako data; když se pokazí, zmizí obojí. V *Zálohy a provoz*
proto správce vybere druhé místo: **flash disk nebo síťový disk**. Disky, které počítač vidí, nabídne
stránka ke kliknutí, jinak se napíše cesta ke složce. Místo se ověří tím, že se tam hned uloží první
kopie; dál to dělá denní údržba sama.

- Složka na stejném disku jako data se nepřijme.
- Flash disk nemusí být připojený pořád. Kdy to naposledy vyšlo a proč ne, je na stránce; po týdnu bez
  kopie to řekne Přehled. Dostane‑li disk jiné písmeno, najde se podle značky `ftvs-zalohy.txt`.
  Do složky, která na disku chybí, aplikace nic nezakládá: pod stejným písmenem může být cizí disk.
- **Záloha obsahuje jména klientů i šifrovací klíče** (databáze a `.env`). Flash disk zašifrujte
  (ve Windows BitLocker), nebo použijte síťové úložiště fakulty.
- *Kopii nechci* připomínání vypne.
- Netýká se zkušebního provozu na PythonAnywhere ani serveru s PostgreSQL; tam se složka záloh
  kopíruje prostředky serveru ([server.md](server.md)).

## Návrat k záloze

Postup s přesnými složkami je v *Zálohy a provoz → Jak se vrátit k záloze*, podrobně
`docs/vice-pocitacu.md` a `deploy/pythonanywhere.md`. Jednou za čtvrt roku ho vyzkoušejte.

## Nastavení v `.env`

```
BACKUP_DIR=            # složka záloh; prázdné = Zalohy-FTVS ve vašem profilu
BACKUP_KEEP_DAILY=7    # z kolika dnů zálohy nechat
STATUS_MAIL_WEEKDAY=0  # den pro stav správci: 0 = pondělí … 6 = neděle
MAINTENANCE_IN_WEB=True
```

## Pro programátora

`apps/core/maintenance.py`: `daily(org)` (jednou denně, `force=` podruhé),
`ensure_today(org)` z Přehledu, `status(org)` čísla a co nesedí (`problems`),
`status_message(org, info)` text e‑mailu, `send_status(org)`. Záloha je
v `apps/core/backup.py` (`backup_sqlite`, kolik jich nechat `superseded`, místo na disku
`missing_space` a `make_room`), kopie na jiném místě v `apps/core/backup_copy.py` (`drives`,
`choose`, `run`; `Organization.backup_copy_*`). Zálohu používá i příkaz `zalohovat`
(`--uvolnit-misto`). Stav u pracoviště: `maintenance_at`, `maintenance_log`, `backup_at`, `backup_note`, `status_mailed_on`. Testy: `tests/test_provoz.py`,
`tests/test_zaloha_misto.py`, `tests/test_kopie_zalohy.py`.
