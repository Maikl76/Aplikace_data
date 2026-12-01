"""
Kopie celé aplikace ze zkušebního provozu (PythonAnywhere) do lokální verze.

Ve zkušebním provozu jsou jen smyšlení sportovci, takže se nic neslaďuje po
položkách: lokální verze dostane přesnou kopii – databázi, nahrané soubory
a šifrovací klíče, kterými jsou v kopii zašifrovaná smyšlená jména a genotypy.
Přenese se tak úplně všechno včetně smazaného a přejmenovaného, účtů
(přihlašuje se stejně jako na webu) a připomínek kolegů. Přenos nastavení
po položkách (apps/catalog/transfer.py) zůstává pro instance se skutečnými daty.

Pojistky:
- kopii nabídne jen instance ve zkušebním provozu (DEMO_MODE) se SQLite,
- lokální databáze, nahrané soubory a .env se před načtením zazálohují,
- kopie z novější verze aplikace se nenačte (nejdřív spustit.bat),
- do databáze s výzkumnými daty PRODEF se kopie nenačte,
- lokální jazykové modely (AI zprávy → modely) zůstanou lokální.

Databáze se do lokálního souboru zapíše zálohovacím rozhraním SQLite: funguje
i s otevřeným spojením (údržba v okně na pozadí) a v režimu WAL, soubor se nemaže.
"""

import json
import re
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from django.conf import settings
from django.db import connection
from django.utils import timezone

FORMAT = "kopie-aplikace/1"
PREFIX = "ftvs-kopie-"
META = "kopie.json"
DB_NAME = "db.sqlite3"
MEDIA = "media"
KEYS = ("IDENTITY_ENCRYPTION_KEY", "GENETICS_ENCRYPTION_KEY")
LOCAL_MODEL_FIELDS = ("name", "label", "timeout", "is_default", "is_active")
LOCK_LIMIT = 30          # s – déle se na zamčenou databázi nečeká
SQLITE_BUSY, SQLITE_LOCKED = 5, 6


class CopyError(Exception):
    """Kopii nejde vytvořit nebo načíst – uživatel se musí dozvědět proč."""


def available() -> bool:
    """Kopie celé aplikace jen ze zkušebního provozu se smyšlenými daty (a ze SQLite)."""
    return bool(settings.DEMO_MODE) and connection.vendor == "sqlite"


def counts() -> dict:
    """Pár čísel pro přehled, co kopie nese."""
    from apps.catalog.models import Norm, Protocol
    from apps.core.models import User
    from apps.evidence.models import Article
    from apps.genetics.models import GeneCard
    from apps.subjects.models import Subject

    return {"sportovci": Subject.objects.count(), "testy": Protocol.objects.count(),
            "normy": Norm.objects.count(), "články": Article.objects.count(),
            "genové karty": GeneCard.objects.count(), "účty": User.objects.count()}


def _applied(db: sqlite3.Connection) -> list[list[str]]:
    return [list(row) for row in db.execute("SELECT app, name FROM django_migrations ORDER BY id")]


def _sqlite_copy(src: sqlite3.Connection, dst: sqlite3.Connection) -> None:
    """
    Zálohovací rozhraní SQLite, ale ne donekonečna: Python při zamčené databázi
    zkouší znovu bez konce a nejde ho přerušit ani Ctrl+C. Po LOCK_LIMIT to vzdá.
    """
    started = time.monotonic()

    def progress(status, remaining, total):
        if status in (SQLITE_BUSY, SQLITE_LOCKED) and time.monotonic() - started > LOCK_LIMIT:
            raise sqlite3.OperationalError("databázi drží zamčenou jiný program")

    src.backup(dst, progress=progress)


def _snapshot(target: Path) -> list[list[str]]:
    """Konzistentní kopie databáze této instance do ``target``; vrací provedené migrace."""
    from apps.core.backup import BackupError, database_file

    try:
        path = database_file()
    except BackupError:
        path = None           # databáze v paměti (testy) – jen přes spojení aplikace
    with closing(sqlite3.connect(target)) as copy:
        if path is not None:
            with closing(sqlite3.connect(path)) as src:
                _sqlite_copy(src, copy)
        else:
            connection.ensure_connection()
            _sqlite_copy(connection.connection, copy)
        return _applied(copy)


def build_copy(target) -> dict:
    """Zapíše kopii (zip) do souborového objektu ``target``; vrací popis bez klíčů."""
    from apps.catalog.transfer import instance_label

    if not available():
        raise CopyError("Kopie celé aplikace je jen ze zkušebního provozu se smyšlenými daty.")
    files = 0
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / DB_NAME
        try:
            migrations = _snapshot(snapshot)   # konzistentní, i když se zrovna zapisuje
        except sqlite3.Error as exc:
            raise CopyError(f"Kopii databáze se nepodařilo pořídit ({exc}). Zkuste to za chvíli.") from exc
        meta = {"format": FORMAT, "vytvoreno": timezone.localtime().isoformat(timespec="seconds"),
                "instance": instance_label(), "demo": True, "migrace": migrations,
                "pocty": counts(),
                "klice": {name: getattr(settings, name, "") or "" for name in KEYS}}
        with ZipFile(target, "w", ZIP_DEFLATED) as archive:
            archive.writestr(META, json.dumps(meta, ensure_ascii=False, indent=1))
            archive.write(snapshot, DB_NAME)
            media = Path(settings.MEDIA_ROOT)
            if media.is_dir():
                for path in sorted(media.rglob("*")):
                    if path.is_file() and not path.is_symlink():
                        archive.write(path, f"{MEDIA}/{path.relative_to(media).as_posix()}")
                        files += 1
    return {k: v for k, v in meta.items() if k != "klice"} | {"soubory": files}


def find_copy() -> Path | None:
    """Poslední stažená kopie: ve Stažených souborech, nebo ve složce aplikace."""
    places = [Path.home() / "Downloads", Path(settings.BASE_DIR)]
    found = [p for place in places if place.is_dir() for p in place.glob(f"{PREFIX}*.zip")]
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


@dataclass
class Copy:
    path: Path        # stažený zip
    meta: dict        # kopie.json
    db: Path          # rozbalená databáze
    media: Path       # rozbalené nahrané soubory (nemusí existovat)


def _safe(name: str) -> bool:
    parts = PurePosixPath(name).parts
    return bool(parts) and "\\" not in name and not name.startswith("/") \
        and ".." not in parts and ":" not in parts[0]


def open_copy(path: Path, workdir: Path) -> Copy:
    """Zkontroluje a rozbalí kopii do ``workdir``; CopyError, když to není naše kopie."""
    try:
        archive = ZipFile(path)
    except (BadZipFile, OSError) as exc:
        raise CopyError(f"„{path.name}“ není kopie aplikace – nejde otevřít ({exc}).") from exc
    with archive:
        names = archive.namelist()
        for name in names:
            if not _safe(name):
                raise CopyError(f"Kopie obsahuje podezřelou cestu „{name}“ – nenačtu ji.")
            if name not in (META, DB_NAME) and not name.startswith(f"{MEDIA}/"):
                raise CopyError(f"Kopie obsahuje neočekávaný soubor „{name}“ – nenačtu ji.")
        if META not in names or DB_NAME not in names:
            raise CopyError(f"„{path.name}“ není kopie celé aplikace (chybí popis nebo databáze).")
        try:
            meta = json.loads(archive.read(META).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise CopyError("Popis kopie je poškozený – stáhněte kopii znovu.") from exc
        if not isinstance(meta, dict) or meta.get("format") != FORMAT:
            raise CopyError("Neznámý formát kopie – stáhněte ji znovu z aktuální verze aplikace.")
        if meta.get("demo") is not True:
            raise CopyError("Kopie není ze zkušebního provozu se smyšlenými daty – nenačtu ji.")
        archive.extractall(workdir)
    db = workdir / DB_NAME
    try:
        with closing(sqlite3.connect(db)) as check:
            result = check.execute("PRAGMA integrity_check").fetchone()[0]
    except sqlite3.Error as exc:
        raise CopyError(f"Databáze v kopii nejde otevřít ({exc}) – stáhněte kopii znovu.") from exc
    if result != "ok":
        raise CopyError("Databáze v kopii je poškozená – stáhněte kopii znovu.")
    return Copy(path, meta, db, workdir / MEDIA)


def check_versions(copy: Copy) -> None:
    """Kopie z novější verze aplikace (neznámé úpravy databáze) se načíst nedá."""
    from django.db.migrations.loader import MigrationLoader

    loader = MigrationLoader(None, ignore_no_migrations=True)
    with closing(sqlite3.connect(copy.db)) as db:
        applied = {tuple(row) for row in _applied(db)}
    newer = sorted((app, name) for app, name in applied
                   if app in loader.migrated_apps and (app, name) not in loader.disk_migrations)
    if newer:
        app, name = newer[0]
        raise CopyError(f"Kopie je z novější verze aplikace (úprava databáze {app}.{name}). "
                        "Spusťte nejdřív spustit.bat – stáhne novou verzi –, zavřete okno "
                        "aplikace a načtěte kopii znovu.")


def research_data_reason() -> str:
    """Výzkumná data PRODEF se kopií ze zkušebního provozu nesmí přepsat."""
    from apps.ingest.prodef import SOURCE_PREFIX
    from apps.subjects.models import Subject

    if Subject.objects.filter(source_key__startswith=SOURCE_PREFIX).exists():
        return ("V této databázi jsou výzkumná data PRODEF – kopie z PythonAnywhere by je "
                "přepsala. Kopii sem nenačtu.")
    return ""


def local_models() -> list[dict]:
    """Jazykové modely této instance (LM Studio, Ollama) – po načtení kopie se vrátí."""
    from apps.reports.models import AiModel

    return list(AiModel.objects.values(*LOCAL_MODEL_FIELDS))


def install(copy: Copy, *, database: Path, media_dir: Path, env_file: Path) -> int:
    """
    Zapíše kopii do lokální instance: databázi, nahrané soubory a klíče do .env.
    Vrací počet nahraných souborů. Zálohu má udělat volající předem.
    """
    keys = _keys(copy.meta)
    connection.close()
    # Nahrané soubory nejdřív jen odsunout: když jsou zamčené, nezmění se nic.
    old_media = media_dir.with_name(media_dir.name + "-pred-kopii")
    if old_media.exists():
        shutil.rmtree(old_media, ignore_errors=True)
    if media_dir.exists():
        try:
            media_dir.rename(old_media)
        except OSError as exc:
            raise CopyError(f"Nahrané soubory ve složce {media_dir} nejde nahradit ({exc}). "
                            "Nemáte některý otevřený? Zavřete ho a zkuste to znovu.") from exc
    try:
        with closing(sqlite3.connect(copy.db)) as src, \
                closing(sqlite3.connect(database, timeout=LOCK_LIMIT)) as dst:
            _sqlite_copy(src, dst)
    except sqlite3.Error as exc:
        if old_media.exists() and not media_dir.exists():
            old_media.rename(media_dir)
        raise CopyError(f"Databázi se nepodařilo zapsat ({exc}). Zavřete okna aplikace "
                        "(i „Denni udrzba“ a „Sledovana slozka“) a zkuste to znovu.") from exc
    if copy.media.is_dir():
        shutil.copytree(copy.media, media_dir)
    else:
        media_dir.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(old_media, ignore_errors=True)
    _write_keys(env_file, keys)
    return sum(1 for p in media_dir.rglob("*") if p.is_file())


def _keys(meta: dict) -> dict:
    """Klíče z kopie; jen platné klíče Fernet (do .env se nesmí dostat nic jiného)."""
    from cryptography.fernet import Fernet

    found = {}
    for name in KEYS:
        value = str((meta.get("klice") or {}).get(name) or "").strip()
        if not value:
            continue
        try:
            Fernet(value.encode())
        except (ValueError, TypeError) as exc:
            raise CopyError(f"Klíč {name} v kopii je poškozený – stáhněte kopii znovu.") from exc
        found[name] = value
    return found


def _write_keys(env_file: Path, keys: dict) -> None:
    text = env_file.read_text(encoding="utf-8") if env_file.exists() else ""
    for name, value in keys.items():
        line = f"{name}={value}"
        pattern = re.compile(rf"^{name}=.*$", re.MULTILINE)
        if pattern.search(text):
            text = pattern.sub(lambda _match, line=line: line, text, count=1)
        else:
            text = (text.rstrip("\n") + "\n\n# Klíč z kopie PythonAnywhere – jím jsou zašifrovaná "
                    f"smyšlená jména a genotypy v kopii.\n{line}\n")
        setattr(settings, name, value)
    env_file.write_text(text, encoding="utf-8")


def after_install(*, models: list[dict], meta: dict) -> None:
    """Po načtení (a migraci): lokální modely zpět, údaje o provozu webu pryč, odhlásit."""
    from django.contrib.sessions.models import Session

    from apps.core.models import AuditLog, Organization
    from apps.reports.models import AiModel

    AiModel.objects.all().delete()
    AiModel.objects.bulk_create([AiModel(**row) for row in models])
    # Zálohy a údržba patří k počítači, ne k databázi – na webu znamenaly něco jiného.
    Organization.objects.update(backup_at=None, backup_note="", maintenance_at=None,
                                maintenance_log={}, import_checked_at=None, status_mailed_on=None)
    Session.objects.all().delete()
    try:
        from axes.models import AccessAttempt, AccessFailureLog, AccessLog
    except ImportError:  # pragma: no cover – axes je v requirements
        pass
    else:
        for model in (AccessAttempt, AccessFailureLog, AccessLog):
            model.objects.all().delete()
    AuditLog.objects.create(action=AuditLog.Action.UPDATE, object_type="kopie aplikace",
                            object_id="", detail={"zdroj": meta.get("instance", ""),
                                                  "vytvoreno": meta.get("vytvoreno", "")})
