"""
Kopie zálohy na jiném místě (Nastavení → Zálohy): flash disk nebo síťový disk.

Denní záloha leží na stejném disku jako data – když se pokazí, zmizí obojí. Správce jednou
vybere druhé místo a denní údržba tam zálohu ukládá taky. Když to nejde (disk není připojený,
došlo na něm místo), napíše to a zkusí to příště; po týdnu bez kopie to řekne Přehled.

Jen pro databázi SQLite mimo zkušební provoz: na serveru v laboratoři zálohuje hlídač serveru
a PythonAnywhere žádný druhý disk nemá.
"""

import logging
import os
import shutil
import string
import threading
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.utils import timezone

from . import backup

logger = logging.getLogger(__name__)

SUBDIR = "Zalohy-FTVS"
MARKER = "ftvs-zalohy.txt"        # podle něj se flash disk najde i pod jiným písmenem
MAX_AGE_DAYS = 7                  # flash disk nemusí být připojený pořád
MARKER_TEXT = ("Zálohy aplikace Funkční testování (FTVS UK). Obsahují jména klientů a šifrovací "
               "klíče, nenechávejte je ležet.\n")
WINDOWS_KINDS = {2: "flash disk", 3: "disk v počítači", 4: "síťový disk"}


class CopyError(Exception):
    """Srozumitelná chyba pro správce."""


@dataclass(frozen=True)
class Drive:
    path: str                     # „E:\\“
    label: str                    # „KINGSTON“
    kind: str                     # „flash disk“
    free_gb: float

    @property
    def folder(self) -> str:
        return str(Path(self.path) / SUBDIR)


def available() -> bool:
    """Má druhé místo na téhle instalaci smysl?"""
    from . import entrance

    return (connection.vendor == "sqlite" and not settings.DEMO_MODE and not entrance.is_outer())


# --- disky počítače -----------------------------------------------------------------------

def drives() -> list[Drive]:
    """Jiné disky, než na kterém jsou data (z nich se vybírá kliknutím)."""
    found = _windows_drives() if os.name == "nt" else _mounted_drives()
    return [d for d in found if not same_disk(Path(d.path))]


def _windows_drives() -> list[Drive]:
    import ctypes

    kernel = ctypes.windll.kernel32
    kernel.SetErrorMode(1)                       # prázdná čtečka karet nemá otevírat okno
    mask, out = kernel.GetLogicalDrives(), []
    for i, letter in enumerate(string.ascii_uppercase):
        root = f"{letter}:\\"
        kind = WINDOWS_KINDS.get(kernel.GetDriveTypeW(root)) if mask >> i & 1 else None
        if kind is None or letter in "AB":
            continue
        try:
            free = shutil.disk_usage(root).free
        except OSError:                          # čtečka bez karty, odpojený síťový disk
            continue
        name = ctypes.create_unicode_buffer(261)
        kernel.GetVolumeInformationW(root, name, 261, None, None, None, None, 0)
        out.append(Drive(root, name.value, kind, free / 1e9))
    return out


def _mounted_drives() -> list[Drive]:
    out = []
    for base in ("/Volumes/*", "/media/*/*", "/run/media/*/*", "/mnt/*"):
        for path in sorted(Path("/").glob(base[1:])):
            try:
                if path.is_mount() and os.access(path, os.W_OK):
                    out.append(Drive(str(path), path.name, "připojený disk",
                                     shutil.disk_usage(path).free / 1e9))
            except OSError:
                continue
    return out


def same_disk(folder: Path) -> bool:
    """Je složka na disku, na kterém jsou data? (Pak by kopie před vadou disku nechránila.)"""
    try:
        data = backup.database_file()
    except backup.BackupError:
        return False
    if os.name == "nt":
        return Path(folder).drive.lower() == data.drive.lower()
    try:
        return _existing(folder).stat().st_dev == data.stat().st_dev
    except OSError:
        return False


def _existing(folder: Path) -> Path:
    """Nejbližší složka na cestě, která už existuje."""
    folder = Path(folder)
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    return folder


# --- výběr a kopírování ---------------------------------------------------------------------

def choose(organization, folder: str) -> backup.BackupResult:
    """Ověří místo tím, že tam rovnou udělá první kopii; uloží se jen, když se to povede."""
    folder = (folder or "").strip().strip('"')
    path = Path(folder)
    if not folder or not path.is_absolute():
        raise CopyError("Vyberte disk, nebo napište celou cestu ke složce, třeba E:\\Zalohy-FTVS.")
    if same_disk(path):
        raise CopyError("Tahle složka je na stejném disku jako data. Kdyby se pokazil, přijdete "
                        "o obojí. Vyberte jiný disk.")
    result = _copy(path)
    organization.backup_copy_dir = str(path)
    organization.backup_copy_off = False
    _done(organization)
    return result


def refuse(organization) -> None:
    """Správce druhé místo nechce: přestane se kopírovat i připomínat."""
    organization.backup_copy_dir = ""
    organization.backup_copy_off = True
    organization.backup_copy_note = ""
    organization.save(update_fields=["backup_copy_dir", "backup_copy_off", "backup_copy_note",
                                     "updated_at"])


def run(organization) -> dict | None:
    """Denní kopie na vybrané místo; None, když žádné vybrané není."""
    if not organization.backup_copy_dir or not available():
        return None
    try:
        folder = locate(Path(organization.backup_copy_dir))
        _copy(folder)
    except CopyError as exc:
        organization.backup_copy_note = str(exc)[:300]
        organization.save(update_fields=["backup_copy_note", "updated_at"])
        logger.warning("Kopie zálohy na druhé místo: %s", exc)
        return {"ok": False, "chyba": str(exc)}
    organization.backup_copy_dir = str(folder)
    _done(organization)
    return {"ok": True, "cesta": str(folder)}


def run_later(organization) -> None:
    """
    Totéž na pozadí: když údržbu spustí první otevření Přehledu, stránka na pomalý flash
    disk nečeká.
    """
    if organization.backup_copy_dir and available():
        threading.Thread(target=_in_background, args=(organization.pk,), daemon=True).start()


def _in_background(pk: int) -> None:
    from .models import Organization

    try:
        run(Organization.objects.get(pk=pk))
    except Exception:
        logger.exception("Kopie zálohy na druhé místo selhala")
    finally:
        connection.close()


def locate(folder: Path) -> Path:
    """
    Vybraná složka; flash disk, který dostal jiné písmeno, se pozná podle značky. Chybějící
    složka se tu nezakládá: pod stejným písmenem může být cizí disk.
    """
    if folder.exists():
        return folder
    # část cesty uvnitř disku: ve Windows za písmenem, jinde název složky
    rest = folder.relative_to(folder.anchor) if folder.drive else Path(folder.name)
    for drive in drives():
        if (Path(drive.path) / rest / MARKER).exists():
            return Path(drive.path) / rest
    if folder.drive.endswith(":") and not Path(folder.anchor).exists():
        raise CopyError(f"Disk {folder.drive} není připojený.")
    raise CopyError(f"Složka {folder} není dostupná.")


def _copy(folder: Path) -> backup.BackupResult:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        marker = folder / MARKER
        if not marker.exists():
            marker.write_text(MARKER_TEXT, encoding="utf-8")
    except OSError as exc:
        raise CopyError(f"Do složky {folder} nejde zapisovat ({exc.strerror or exc}).") from exc
    try:
        return backup.backup_sqlite(root=folder, keep=settings.BACKUP_KEEP_DAILY, label="kopie",
                                    free_space=settings.DEMO_MODE, by_day=True)
    except backup.BackupError as exc:
        raise CopyError(str(exc)) from exc


def _done(organization) -> None:
    organization.backup_copy_at = timezone.now()
    organization.backup_copy_note = ""
    organization.save(update_fields=["backup_copy_dir", "backup_copy_off", "backup_copy_at",
                                     "backup_copy_note", "updated_at"])


def state(organization, today=None) -> dict:
    """Pro stránku Zálohy a Přehled: kde kopie je, jak je stará a co jí vadí."""
    today = today or timezone.localdate()
    at = organization.backup_copy_at if organization.backup_copy_dir else None
    age = (today - timezone.localtime(at).date()).days if at else None
    return {"available": available(), "dir": organization.backup_copy_dir, "at": at,
            "age_days": age, "off": organization.backup_copy_off,
            "problem": organization.backup_copy_note,
            "missing": not organization.backup_copy_dir and not organization.backup_copy_off,
            "old": bool(organization.backup_copy_dir) and (age is None or age > MAX_AGE_DAYS)}
