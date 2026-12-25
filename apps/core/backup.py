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

import os
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.utils import timezone
from django.utils.text import slugify

from . import envfile, misto
from .misto import DAILY, NO_SPACE, NO_SPACE_TEXT, PREFIX, folders, listed  # noqa: F401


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
        full = bool(misto.missing_space(target.parent, size))
    except OSError:
        full = False
    if full:
        return BackupError(f"{NO_SPACE_TEXT}, záloha se nevešla. Uvolněte místo – třeba smažte "
                           f"nejstarší zálohy ve složce {target.parent}.")
    return BackupError(f"{what} se nepovedla: {exc}")


def superseded(root, keep: int, *, by_day: bool = False) -> list[Path]:
    """
    Zálohy, které už nejsou potřeba: nad posledních ``keep``. ``by_day`` = posledních ``keep``
    dní, z každého staršího dne jen ta poslední – několik záloh za sebou v jeden den tak
    nevytlačí ty z minulých dnů.
    """
    keep, everything = max(keep, 1), listed(root)
    if not by_day:
        return everything[:-keep]
    days: dict[str, list[Path]] = {}
    for folder in everything:                      # ftvs-zaloha-2026-12-25-220037-denni
        days.setdefault(folder.name[len(PREFIX):][:10], []).append(folder)
    order = sorted(days)
    out = [folder for day in order[:-keep] for folder in days[day]]
    return out + [folder for day in order[-keep:-1] for folder in days[day][:-1]]


def backup_sqlite(*, root=None, keep: int = 10, label: str = "", database=None,
                  free_space: bool = False, by_day: bool = False) -> BackupResult:
    """
    Udělá zálohu do nové podsložky ``root`` (ftvs-zaloha-DATUM[-popis]) a starší
    zálohy nad ``keep`` smaže (``by_day`` = počítá dny, ne kusy). Vrací, co a kam se uložilo.
    ``free_space`` = když se záloha a následná úprava databáze na disk nevejdou, nejdřív
    smaže nejstarší zálohy.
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
        previous = max((p for folder in folders(root) for p in listed(folder)),
                       key=lambda p: p.name, default=None)
        if not _links_work(previous, root):
            previous = None
        need = 1_000_000 + size + (sum(
            p.stat().st_size for p in media.rglob("*")
            if p.is_file() and not _unchanged(p, media, previous)) if media.is_dir() else 0)
        if free_space:
            # + místo, které potřebuje úprava databáze po záloze (přestavění velké tabulky)
            freed = misto.make_room(root, need + 2 * size + 10_000_000)
        target.mkdir()
    except misto.NoRoom as exc:
        raise BackupError(str(exc)) from exc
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

    old = superseded(root, keep, by_day=by_day)
    for folder in old:
        shutil.rmtree(folder)
    return BackupResult(target, size_mb, files, has_env, len(old), freed)


def latest(root=None) -> Path | None:
    """Poslední záloha ve složce (podle názvu = podle času)."""
    folders = listed(root or default_root())
    return folders[-1] if folders else None
