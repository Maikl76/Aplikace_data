"""
Sledovaná složka s exporty z přístroje.

Místo ručního nahrávání: hlídač (příkaz ``hlidat_slozku``, spouští ho
spustit.bat) projde složku a s každým novým souborem udělá přesně totéž co
ruční nahrání (review.process): jasný uloží, u ostatních počká v Importu na
odpověď. Složka se nastavuje v .env (IMPORT_WATCH_DIR); soubory se nikam
nepřesouvají, složka patří přístroji.
"""

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from apps.core.models import AuditLog, Organization, Role, User

from . import review, services
from .models import ImportBatch, WatchedFile

logger = logging.getLogger(__name__)

EXTENSIONS = (".xlsx", ".xls", ".csv")
SYSTEM_USERNAME = "sledovana-slozka"
SETTLE_SECONDS = 5      # soubor mladší než tohle může přístroj ještě zapisovat
FRESH_MINUTES = 10      # kontrola starší než tohle = hlídač neběží


class WatchError(Exception):
    pass


@dataclass
class Outcome:
    name: str
    status: str
    message: str
    batch: ImportBatch | None = None

    @property
    def label(self) -> str:
        return WatchedFile.Status(self.status).label


class _Upload:
    """Soubor ze složky v podobě, jakou čeká stage_file (jméno a read())."""

    def __init__(self, name: str, data: bytes):
        self.name, self._data = name, data

    def read(self) -> bytes:
        return self._data


def folder() -> Path | None:
    raw = (settings.IMPORT_WATCH_DIR or "").strip()
    return Path(raw).expanduser() if raw else None


def system_user(organization):
    """Účet, pod kterým hlídač importuje. Nepřihlašuje se (není aktivní)."""
    user, _ = User.objects.get_or_create(
        username=SYSTEM_USERNAME,
        defaults={"organization": organization, "role": Role.LAB, "is_active": False,
                  "first_name": "Sledovaná", "last_name": "složka"})
    return user


def is_running(organization, now=None) -> bool:
    checked = organization.import_checked_at
    now = now or timezone.now()
    return checked is not None and (now - checked).total_seconds() < FRESH_MINUTES * 60


def _latest(organization) -> dict[str, WatchedFile]:
    out = {}
    for w in WatchedFile.objects.filter(organization=organization).order_by("created_at"):
        out[w.name] = w     # poslední záznam k názvu vyhraje
    return out


def scan(organization, *, user=None, directory=None, settle: float = SETTLE_SECONDS) -> list[Outcome]:
    """Jeden průchod složkou: nové nebo změněné soubory zpracuje, ostatní přeskočí."""
    directory = Path(directory) if directory else folder()
    if directory is None:
        raise WatchError("Sledovaná složka není nastavená (IMPORT_WATCH_DIR v .env).")
    if not directory.is_dir():
        raise WatchError(f"Sledovaná složka {directory} neexistuje nebo není dostupná.")
    user = user or system_user(organization)
    known = _latest(organization)
    outcomes = []
    for path in sorted(directory.iterdir()):
        if (not path.is_file() or path.suffix.lower() not in EXTENSIONS
                or path.name.startswith(("~$", "."))):
            continue
        stat = path.stat()
        if time.time() - stat.st_mtime < settle:
            continue
        modified = datetime.fromtimestamp(stat.st_mtime, tz=UTC)
        seen = known.get(path.name)
        if (seen and seen.size == stat.st_size
                and abs((seen.modified_at - modified).total_seconds()) < 1):
            continue
        outcomes.append(_process(organization, user, path, stat.st_size, modified))
    Organization.objects.filter(pk=organization.pk).update(import_checked_at=timezone.now())
    return outcomes


def _process(organization, user, path, size, modified) -> Outcome:
    data = path.read_bytes()
    entry = WatchedFile(organization=organization, name=path.name, size=size,
                        modified_at=modified, content_hash=services._hash_content(data))
    Status = WatchedFile.Status
    try:
        batch = services.stage_file(uploaded_file=_Upload(path.name, data), user=user,
                                    organization=organization)
        entry.batch = batch
        if batch.status == ImportBatch.Status.FAILED:
            entry.status = Status.FAILED
            entry.message = batch.error or "soubor se nepodařilo přečíst"
        elif batch.uploaded_by_id != user.pk:
            entry.status = Status.WAITING
            entry.message = "stejný soubor už někdo nahrál ručně a čeká na jeho odpověď"
        else:
            found, result = review.process(batch, user)
            if result is not None:
                from .views import result_text

                AuditLog.objects.create(
                    user=user, action=AuditLog.Action.CREATE, object_type="ImportBatch",
                    object_id=str(batch.pk), detail={**result, "sledovana_slozka": path.name})
                entry.status, entry.message = Status.COMMITTED, result_text(result)
            else:
                entry.status = Status.WAITING
                entry.message = (found.headline if found is not None else
                                 "aplikace zatím nezná přístroj nebo test, čeká na vysvětlení")
    except services.NothingNew as exc:
        entry.status, entry.message = Status.SKIPPED, str(exc)
    except services.ImportError_ as exc:
        entry.status, entry.message = Status.FAILED, str(exc)
    entry.message = entry.message[:255]
    entry.save()
    logger.info("Sledovaná složka: %s – %s (%s)", path.name, entry.get_status_display(),
                entry.message)
    return Outcome(path.name, entry.status, entry.message, entry.batch)
