"""
Záloha a místo na disku (apps/core/backup.py): účet na PythonAnywhere má kvótu. Když je plná,
SQLite hlásí jen „disk I/O error“ a staré zálohy se mažou až po úspěšné nové – aktualizace by se
zasekla navždy. Proto se místo uvolní předem, stejné soubory se neukládají opakovaně a chyba
řekne, co se stalo.
"""

import errno
import json
import os
import sqlite3
import subprocess
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.core.management import CommandError, call_command

from apps.core import backup
from apps.core import misto as misto_module

MB = 1_000_000


@pytest.fixture
def misto(settings, tmp_path, monkeypatch):
    """Instalace s databází, nahraným PDF a složkou záloh; kvóta se dá nastavit v MB."""
    settings.BASE_DIR = tmp_path / "app"
    settings.BASE_DIR.mkdir()
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.MEDIA_ROOT.mkdir()
    (settings.MEDIA_ROOT / "clanek.pdf").write_bytes(b"%PDF" + os.urandom(2 * MB))
    base = sqlite3.connect(settings.BASE_DIR / "db.sqlite3")
    base.execute("create table t (x blob)")
    base.execute("insert into t values (?)", (os.urandom(MB),))
    base.commit()
    base.close()
    monkeypatch.setattr(backup, "database_file", lambda database=None: settings.BASE_DIR / "db.sqlite3")
    root = tmp_path / "zalohy"
    return root


def _used(root: Path) -> int:
    """Obsazené místo jako na disku: soubor s víc odkazy jednou."""
    seen = {}
    for p in root.rglob("*"):
        if p.is_file():
            s = p.stat()
            seen[s.st_ino] = s.st_size
    return sum(seen.values())


@pytest.fixture
def kvota(misto, monkeypatch):
    """Zápis do záloh nad kvótu skončí jako na PythonAnywhere (EDQUOT)."""
    limit = {"mb": None}

    def missing(folder, size):
        return 0 if limit["mb"] is None else max(0, _used(misto) + size - limit["mb"] * MB)
    monkeypatch.setattr(misto_module, "missing_space", missing)
    return limit


def _backups(root, n, *, sub="", hour=10):
    folder = root / sub if sub else root
    for i in range(n):
        d = folder / f"{backup.PREFIX}2026-12-{i + 1:02d}-{hour}0000-stara"
        d.mkdir(parents=True)
        (d / "db.sqlite3").write_bytes(os.urandom(MB))
    return backup.listed(folder)


def test_stejny_soubor_zabere_misto_jednou(misto):
    first = backup.backup_sqlite(root=misto)
    second = backup.backup_sqlite(root=misto)
    a, b = (r.path / "media" / "clanek.pdf" for r in (first, second))
    assert a.stat().st_ino == b.stat().st_ino and b.stat().st_nlink == 2
    assert _used(misto) < 5 * MB                       # PDF 2 MB jednou, databáze dvakrát
    # živý soubor aplikace s zálohou sdílený není – jeho přepsání zálohu nezmění
    live = django_settings.MEDIA_ROOT / "clanek.pdf"
    assert live.stat().st_nlink == 1
    before = b.read_bytes()
    live.write_bytes(b"%PDF nove zneni")
    third = backup.backup_sqlite(root=misto)
    assert (third.path / "media" / "clanek.pdf").read_bytes() == b"%PDF nove zneni"
    assert a.read_bytes() == b.read_bytes() == before
    # smazání starší zálohy novější nepoškodí
    import shutil

    shutil.rmtree(first.path)
    assert b.read_bytes() == before


def test_disk_bez_pevnych_odkazu_kopiruje(misto, monkeypatch):
    backup.backup_sqlite(root=misto)

    def no_links(*args, **kwargs):
        raise OSError(errno.EPERM, "Operation not permitted")
    monkeypatch.setattr(os, "link", no_links)
    second = backup.backup_sqlite(root=misto)
    copied = second.path / "media" / "clanek.pdf"
    assert copied.stat().st_nlink == 1 and copied.stat().st_size > 2 * MB
    assert second.files == 1


def test_pri_plne_kvote_ustoupi_nejstarsi_zalohy(misto, kvota):
    updates, daily = _backups(misto, 5), _backups(misto, 4, sub="denni", hour=12)
    kvota["mb"] = 10                    # plno je z devíti záloh; nová potřebuje asi 17 MB
    with pytest.raises(backup.BackupError, match="Na disku už není místo.*nestačilo"):
        backup.backup_sqlite(root=misto, free_space=True)
    assert backup.listed(misto) == updates and backup.listed(misto / "denni") == daily
    kvota["mb"] = 20
    result = backup.backup_sqlite(root=misto, free_space=True, keep=5)
    assert result.freed > 0 and result.path.exists()
    # zůstala nejnovější před aktualizací i nejnovější denní, pryč šly nejstarší z obou
    assert updates[-1].exists() and daily[-1].exists()
    assert not updates[0].exists() and not daily[0].exists()
    assert not (misto / ".zkouska-mista").exists()


def test_nejnovejsi_zaloha_se_kvuli_mistu_nesmaze_nikdy(misto, kvota):
    """Radši neproběhne nová záloha, než aby nezůstala žádná."""
    updates, daily = _backups(misto, 2), _backups(misto, 1, sub="denni", hour=12)
    kvota["mb"] = 17.5                  # chybí 1,6 MB: jedna stará záloha nestačí, všechny tři ano
    with pytest.raises(backup.BackupError, match="nestačilo"):
        backup.backup_sqlite(root=misto, free_space=True)
    assert backup.listed(misto) == updates and backup.listed(misto / "denni") == daily


def test_s_dostatkem_mista_se_nic_nemaze(misto, kvota):
    updates = _backups(misto, 3)
    result = backup.backup_sqlite(root=misto, free_space=True)
    assert result.freed == 0 and all(p.exists() for p in updates)


def test_bez_souhlasu_se_starsi_zalohy_kvuli_mistu_nemazou(misto, kvota, monkeypatch):
    """Počítač s opravdovými daty: o zálohách rozhodne člověk, hláška řekne, co udělat."""
    updates = _backups(misto, 3)
    kvota["mb"] = 4

    class Full:
        def backup(self, other):
            raise sqlite3.OperationalError("disk I/O error")

        def close(self):
            pass
    monkeypatch.setattr(backup.sqlite3, "connect", lambda path: Full())
    with pytest.raises(backup.BackupError) as error:
        backup.backup_sqlite(root=misto)
    assert "Na disku už není místo" in str(error.value) and str(misto) in str(error.value)
    assert backup.listed(misto) == updates           # nic nesmazáno a nezůstala napůl hotová
    # jiná chyba disku se za nedostatek místa nevydává
    kvota["mb"] = None
    with pytest.raises(backup.BackupError, match="Kopie databáze se nepovedla: disk I/O error"):
        backup.backup_sqlite(root=misto)


def test_napul_zkopirovane_soubory_nejsou_zaloha(misto, monkeypatch):
    def full(src, dst):
        raise OSError(errno.EDQUOT, "Disk quota exceeded")
    monkeypatch.setattr(backup.shutil, "copy2", full)
    with pytest.raises(backup.BackupError, match="Kopie nahraných souborů"):
        backup.backup_sqlite(root=misto)
    assert backup.listed(misto) == []


def test_zkouska_mista_pozna_kvotu_i_jinou_chybu(tmp_path, monkeypatch):
    assert misto_module.missing_space(tmp_path, 3 * MB) == 0 and not list(tmp_path.iterdir())

    def failing(code):
        def fsync(fd):
            raise OSError(code, "chyba")
        return fsync
    monkeypatch.setattr(os, "fsync", failing(errno.EDQUOT))
    assert misto_module.missing_space(tmp_path, MB) >= 1
    monkeypatch.setattr(os, "fsync", failing(errno.EIO))
    with pytest.raises(OSError):
        misto_module.missing_space(tmp_path, MB)
    assert not list(tmp_path.iterdir())


def test_prikaz_rekne_ze_uvolnil_misto(misto, kvota, capsys):
    _backups(misto, 6)
    kvota["mb"] = 18
    call_command("zalohovat", cil=str(misto), ponechat=5, uvolnit_misto=True)
    assert "docházelo místo, smazáno nejstarších záloh" in capsys.readouterr().out
    kvota["mb"] = 1
    with pytest.raises(CommandError, match="Na disku už není místo"):
        call_command("zalohovat", cil=str(misto), uvolnit_misto=True)


def test_stare_staticke_soubory_se_uklidi(settings, tmp_path, monkeypatch, capsys):
    from django.contrib.staticfiles import storage

    from apps.core.management.commands import uklid_statickych

    settings.STATIC_ROOT = tmp_path
    (tmp_path / "css").mkdir()
    for name in ("app.css", "app.css.gz", "app.111.css", "app.111.css.gz", "app.000.css",
                 "app.000.css.gz"):
        (tmp_path / "css" / name).write_text("x")
    (tmp_path / "staticfiles.json").write_text(json.dumps(
        {"paths": {"css/app.css": "css/app.111.css"}, "version": "1.1", "hash": ""}))
    monkeypatch.setattr(uklid_statickych, "staticfiles_storage",
                        storage.ManifestStaticFilesStorage(location=tmp_path, base_url="/static/"))
    call_command("uklid_statickych")
    left = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()}
    assert left == {"css/app.css", "css/app.css.gz", "css/app.111.css", "css/app.111.css.gz",
                    "staticfiles.json"}
    assert "Smazáno starých statických souborů: 2" in capsys.readouterr().out


def test_uvolneni_mista_z_prikazove_radky(misto, kvota, capsys):
    """Skript aktualizace si řekne o místo dřív, než jde spustit Django; stačí mu i méně."""
    _backups(misto, 4)
    kvota["mb"] = 7                     # 4 MB záloh, volné 3
    assert misto_module.main([str(misto), "90", "5"]) == 0
    assert "smazáno nejstarších záloh: 2" in capsys.readouterr().out
    assert len(backup.listed(misto)) == 2
    assert misto_module.main([str(misto), "90"]) == 1
    assert "Na disku už není místo" in capsys.readouterr().out
    assert len(backup.listed(misto)) == 2


def test_skript_aktualizace_bez_zalohy_nepokracuje():
    """Když se záloha nebo knihovny nepovedou, skript na databázi nesáhne a řekne proč."""
    path = Path(django_settings.BASE_DIR) / "deploy" / "pa-update.sh"
    script = path.read_text(encoding="utf-8")
    assert subprocess.run(["bash", "-n", str(path)], check=False).returncode == 0
    libraries = script.index('"$PY" deploy/knihovny.py requirements/demo.txt')
    made = script.index('"$PY" manage.py zalohovat')
    assert "--ponechat 5" in script and "--uvolnit-misto \\\n            || zastaveno" in script
    # knihovny (bez nich nejde ani záloha) → záloha → teprve potom databáze
    assert libraries < made < script.index('"$PY" manage.py migrate', made)
    stop = script[script.index("zastaveno() {"):script.index("case \"$MODE\" in")]
    assert "AKTUALIZACE NEPROBĚHLA" in stop and "exit 1" in stop and "Reload" in stop
