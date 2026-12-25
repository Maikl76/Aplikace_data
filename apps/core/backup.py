"""
Záloha SQLite: databáze, nahrané soubory a .env s klíči.

Dokumentace dřív tvrdila, že na počítačích jsou jen vymyšlená data;
v praxi se na laboratorním PC importují skutečné exporty. Bez zálohy
by výpadek disku vzal roky měření. A bez .env (šifrovací klíč) jsou
uložená jména nečitelná i ze zálohy databáze – proto se bere i on.

Databáze se kopíruje zálohovacím rozhraním SQLite, takže je kopie
konzistentní, i když aplikace zrovna běží (režim WAL). Volá to příkaz
zalohovat (zalohovat.bat, deploy/pa-update.sh) i denní údržba
(apps/core/maintenance.py).

Místo na disku: nahraný soubor, který se od minulé zálohy nezměnil, se podruhé neukládá
(pevný odkaz), takže PDF článků zabírají místo jednou, ne v každé záloze. Účet na
PythonAnywhere má kvótu; když je plná, ``make_room`` nejdřív smaže nejstarší zálohy –
jinak by se nová záloha, a s ní i aktualizace, už nikdy nepovedla.
"""

import errno
import os
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.utils import timezone
from django.utils.text import slugify

from . import envfile

PREFIX = "ftvs-zaloha-"
DAILY = "denni"                     # podsložka denních záloh (apps/core/maintenance.py)
NO_SPACE = {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}
NO_SPACE_TEXT = "Na disku už není místo"


class BackupError(Exception):
    """Záloha se nepovedla nebo tu nedává smysl (databáze není SQLite v souboru)."""


@dataclass
class BackupResult:
    path: Path
    size_mb: float
    files: int
    has_env: bool
    removed: int
    freed: int = 0              # kolik starších záloh muselo pryč kvůli místu

    @property
    def text(self) -> str:
        return (f"{self.path} (databáze {self.size_mb:.1f} MB, nahraných souborů {self.files}, "
                f".env {'ano' if self.has_env else 'NE'})")


def default_root() -> Path:
    """Kam se zálohuje bez udání složky: BACKUP_DIR z .env, jinak ~/Zalohy-FTVS."""
    return Path(settings.BACKUP_DIR) if settings.BACKUP_DIR else Path.home() / "Zalohy-FTVS"


def database_file(database=None) -> Path:
    """Soubor databáze SQLite; BackupError, když databáze není SQLite v souboru."""
    if connection.vendor != "sqlite":
        raise BackupError("Tahle záloha je pro SQLite (laboratorní počítač, notebook). "
                          "Server zálohuje deploy/backup.sh.")
    source = str(database or connection.settings_dict["NAME"])
    if source.startswith("file:") or source == ":memory:":
        raise BackupError("Databáze není v souboru – není co zálohovat.")
    path = Path(source)
    if not path.is_absolute():
        path = Path(settings.BASE_DIR) / path
    if not path.exists():
        raise BackupError(f"Soubor databáze {path} neexistuje.")
    return path


def listed(root) -> list[Path]:
    """Zálohy ve složce od nejstarší (podle názvu = podle času)."""
    root = Path(root)
    return sorted(p for p in root.glob(f"{PREFIX}*") if p.is_dir()) if root.is_dir() else []


def _folders(root: Path) -> list[Path]:
    """Složky záloh téže instalace: před aktualizací a denní."""
    return [root.parent, root] if root.name == DAILY else [root, root / DAILY]


# --- místo na disku ---------------------------------------------------------------------------

def missing_space(folder: Path, size: int) -> int:
    """
    Kolik bajtů chybí, aby se do složky vešlo ještě ``size`` (0 = vejde se). Zkouší se to
    zápisem: volné místo disku o kvótě účtu nic neříká a při plné kvótě hlásí SQLite jen
    „disk I/O error“.
    """
    probe, block, written = folder / ".zkouska-mista", os.urandom(1 << 20), 0
    try:
        with open(probe, "wb", buffering=0) as f:
            while written < size:
                done = f.write(block[:size - written])
                if not done:
                    break
                written += done
            os.fsync(f.fileno())
    except OSError as exc:
        if exc.errno not in NO_SPACE:
            raise
        return max(size - written, 1)
    finally:
        probe.unlink(missing_ok=True)
    return size - written


def _size(folder: Path) -> int:
    """Kolik místa uvolní smazání zálohy – soubory sdílené s jinou zálohou nic."""
    stats = [p.stat() for p in folder.rglob("*") if p.is_file()]
    return sum(s.st_size for s in stats if s.st_nlink == 1)


def make_room(root: Path, size: int) -> int:
    """
    Smaže nejstarší zálohy, dokud se nevejde ``size`` bajtů. Nejnovější záloha před
    aktualizací i nejnovější denní zůstanou vždy; když by smazání nestačilo, nesmaže se
    nic. Vrací, kolik jich smazal.
    """
    removed = 0
    while missing := missing_space(root, size):
        old = sorted((p for folder in _folders(root) for p in listed(folder)[:-1]),
                     key=lambda p: p.name)
        if sum(_size(p) for p in old) < missing:
            raise BackupError(f"{NO_SPACE_TEXT}: chybí asi {missing / 1_000_000 + 1:.0f} MB "
                              "a smazání starších záloh by nestačilo.")
        for folder in old:
            missing -= _size(folder)
            shutil.rmtree(folder)
            removed += 1
            if missing <= 0:
                break
    return removed


# --- záloha -----------------------------------------------------------------------------------

def _links_work(previous: Path | None, folder: Path) -> bool:
    """Umí disk pevné odkazy (flash disk ne)? Bez předchozí zálohy není na co odkazovat."""
    probe = folder / ".zkouska-odkazu"
    try:
        os.link(previous / "db.sqlite3", probe)
        return True
    except (OSError, TypeError):
        return False
    finally:
        probe.unlink(missing_ok=True)


def _unchanged(src, media: Path, previous: Path | None) -> Path | None:
    """Týž soubor v předchozí záloze (stejná velikost a čas změny), nebo None."""
    if previous is None:
        return None
    old = previous / "media" / Path(src).relative_to(media)
    try:
        a, b = os.stat(src), os.stat(old)
    except OSError:
        return None
    return old if (a.st_size, int(a.st_mtime)) == (b.st_size, int(b.st_mtime)) else None


def _copy_file(media: Path, previous: Path | None):
    """Kopírování nahraných souborů: nezměněný soubor = odkaz na předchozí zálohu."""
    def copy(src, dst):
        if old := _unchanged(src, media, previous):
            os.link(old, dst)
            return dst
        return shutil.copy2(src, dst)
    return copy


def _failure(what: str, exc, target: Path, size: int) -> BackupError:
    """Srozumitelná chyba: když došlo místo, řekne to; jinak původní hlášení."""
    shutil.rmtree(target, ignore_errors=True)       # napůl hotová záloha by vypadala jako dobrá
    try:
        full = bool(missing_space(target.parent, size))
    except OSError:
        full = False
    if full:
        return BackupError(f"{NO_SPACE_TEXT}, záloha se nevešla. Uvolněte místo – třeba smažte "
                           f"nejstarší zálohy ve složce {target.parent}.")
    return BackupError(f"{what} se nepovedla: {exc}")


def backup_sqlite(*, root=None, keep: int = 10, label: str = "", database=None,
                  free_space: bool = False) -> BackupResult:
    """
    Udělá zálohu do nové podsložky ``root`` (ftvs-zaloha-DATUM[-popis]) a starší
    zálohy nad ``keep`` smaže. Vrací, co a kam se uložilo. ``free_space`` = když se
    záloha a následná úprava databáze na disk nevejdou, nejdřív smaže nejstarší zálohy.
    """
    source_path = database_file(database)
    root = Path(root) if root else default_root()
    stamp = f"{PREFIX}{timezone.localtime():%Y-%m-%d-%H%M%S}"
    if popis := slugify(label):
        stamp += f"-{popis}"
    target, n = root / stamp, 2
    while target.exists():                  # dvě zálohy v téže sekundě
        target, n = root / f"{stamp}-{n}", n + 1
    media, size, freed = Path(settings.MEDIA_ROOT), source_path.stat().st_size, 0
    try:
        root.mkdir(parents=True, exist_ok=True)
        previous = max((p for folder in _folders(root) for p in listed(folder)),
                       key=lambda p: p.name, default=None)
        if not _links_work(previous, root):
            previous = None
        need = 1_000_000 + size + (sum(
            p.stat().st_size for p in media.rglob("*")
            if p.is_file() and not _unchanged(p, media, previous)) if media.is_dir() else 0)
        if free_space:
            # + místo, které potřebuje úprava databáze po záloze (přestavění velké tabulky)
            freed = make_room(root, need + 2 * size + 10_000_000)
        target.mkdir()
    except OSError as exc:
        what = (f"{NO_SPACE_TEXT}, záloha se nevešla" if exc.errno in NO_SPACE
                else f"Složku pro zálohu {target} nejde vytvořit")
        raise BackupError(f"{what}: {exc}") from exc

    # Vlastní spojení: zálohovací rozhraní si databázi přečte konzistentně,
    # i když v ní aplikace zrovna zapisuje (WAL).
    try:
        src, copy = sqlite3.connect(source_path), sqlite3.connect(target / "db.sqlite3")
        try:
            src.backup(copy)
        finally:
            copy.close()
            src.close()
    except (sqlite3.Error, OSError) as exc:
        raise _failure("Kopie databáze", exc, target, need) from exc
    size_mb = (target / "db.sqlite3").stat().st_size / 1_000_000

    env_file, files = envfile.path(), 0
    has_env = env_file.exists()
    try:
        if has_env:
            shutil.copy2(env_file, target / ".env")
        if media.is_dir():
            shutil.copytree(media, target / "media", copy_function=_copy_file(media, previous))
            files = sum(1 for p in (target / "media").rglob("*") if p.is_file())
    except (shutil.Error, OSError) as exc:
        raise _failure("Kopie nahraných souborů", exc, target, need) from exc

    old = listed(root)[:-max(keep, 1)]
    for folder in old:
        shutil.rmtree(folder)
    return BackupResult(target, size_mb, files, has_env, len(old), freed)


def latest(root=None) -> Path | None:
    """Poslední záloha ve složce (podle názvu = podle času)."""
    folders = listed(root or default_root())
    return folders[-1] if folders else None
