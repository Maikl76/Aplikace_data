# Provoz a zálohy: denní údržba

> Server v laboratoři se dvěma vchody (vnitřní pro laboratoř, vnější z internetu jen pro
> nastavení) má vlastní návod: [server.md](server.md) – hlídač procesů, denní záloha
> PostgreSQL, aktualizace z balíčku. Stránka *Provoz a zálohy* tam navíc ukazuje adresu
> vnějšího vchodu a kolik účtů má nastavený kód z telefonu.

Aplikace si jednou denně sama udělá údržbu, aby provoz nestál na tom, že
si někdo vzpomene. Co a kdy naposledy proběhlo, je v **Nastavení →
Provoz a zálohy**; krok *Provoz a zálohy* ve Stavu pracoviště hlásí, co
nesedí (stará nebo chybějící záloha, málo místa, údržba neběží).

## Co údržba dělá

1. **Záloha** databáze, nahraných souborů (`media`: exporty, PDF, souhlasy)
   a souboru `.env` s klíči – jen u databáze SQLite, tedy na laboratorním
   počítači a ve zkušebním provozu na PythonAnywhere. Ukládá do
   `BACKUP_DIR/denni` (bez nastavení `Zalohy-FTVS/denni` ve vašem
   profilu), nechává posledních `BACKUP_KEEP_DAILY` (výchozí 7). Zálohy
   před aktualizací (`pa-update.sh`, `zalohovat.bat`) leží o složku výš
   a mají vlastní limit. Server s PostgreSQL zálohuje `deploy/backup.sh`
   z cronu – tam se tento krok přeskočí. Nahraný soubor, který se od minulé
   zálohy nezměnil, se podruhé neukládá (pevný odkaz), každá záloha je ale
   úplná a jde zkopírovat jinam. Když na disku dojde místo, záloha to řekne;
   starší zálohy kvůli místu maže sama jen ukázka na PythonAnywhere
   (`DEMO_MODE`), jinde o nich rozhodne člověk.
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

Ručně: v *Provoz a zálohy* má správce tlačítka **Zálohovat teď**,
**Spustit údržbu teď** a **Poslat stav správci teď**. Z příkazové řádky
`manage.py udrzba --jednou` (dnes podruhé: `--znovu`; jen e‑mail se stavem:
`--stav`).

Zálohu dál kopírujte **mimo počítač** (šifrovaný disk, síťové úložiště):
obsahuje jména klientů (databáze + `.env`). Jednou za čtvrt roku obnovu
vyzkoušejte – návrat ze zálohy je v `docs/vice-pocitacu.md`
a `deploy/pythonanywhere.md`.

## Nastavení v `.env`

```
BACKUP_DIR=            # složka záloh; prázdné = Zalohy-FTVS ve vašem profilu
BACKUP_KEEP_DAILY=7    # kolik denních záloh nechat
STATUS_MAIL_WEEKDAY=0  # den pro stav správci: 0 = pondělí … 6 = neděle
MAINTENANCE_IN_WEB=True
```

## Pro programátora

`apps/core/maintenance.py`: `daily(org)` (jednou denně, `force=` podruhé),
`ensure_today(org)` z Přehledu, `status(org)` čísla a varování,
`status_message(org, info)` text e‑mailu, `send_status(org)`. Záloha je
v `apps/core/backup.py` (`backup_sqlite`, místo na disku `missing_space`
a `make_room`), kterou používá i příkaz `zalohovat` (`--uvolnit-misto`). Stav u pracoviště: `maintenance_at`, `maintenance_log`,
`backup_at`, `backup_note`, `status_mailed_on`. Testy: `tests/test_provoz.py`,
`tests/test_zaloha_misto.py`.
