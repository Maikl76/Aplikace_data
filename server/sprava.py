"""
Správa serveru v laboratoři (docs/server.md). Jeden počítač, na něm všechno, dva vchody.

    python sprava.py instalovat          první instalace z rozbaleného balíčku
    python sprava.py spustit             hlídač: spustí oba vchody a údržbu, spadlé pustí znovu
    python sprava.py zastavit            zastaví hlídače i vchody
    python sprava.py stav                co běží, která verze, zda vchody odpovídají
    python sprava.py aktualizovat X.zip  nová verze z balíčku (flash disk); při chybě se vrátí
    python sprava.py zpet                návrat k předchozí verzi
    python sprava.py cteni-pdf X.zip     čtení PDF článků Doclingem (balíček ftvs-cteni-pdf)
    python sprava.py zaloha              záloha databáze a nastavení
    python sprava.py sluzba zapnout      samočinné spouštění po zapnutí počítače (Windows)

Složka serveru (--slozka, jinak se pozná podle umístění tohoto souboru):

    server.env      nastavení a klíče – jediný soubor, který se upravuje ručně
    aktualni.txt    označení běžící verze        predchozi.txt  verze pro návrat
    verze/<ozn>/    kód verze a její knihovny    data/          nahrané soubory, databáze SQLite
    zalohy/         zálohy před aktualizací      protokoly/     výpisy procesů
    cteni-pdf/      knihovny a modely Doclingu (čtení PDF článků) – společné pro všechny verze

Verze leží vedle sebe: aktualizace starou nepřepisuje, jen přepne ukazatel. Když se nová
verze nerozběhne, ukazatel i databáze se vrátí. Tenhle soubor používá jen standardní
knihovnu – běží systémovým Pythonem ještě předtím, než existují knihovny aplikace.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

FORMAT = "ftvs-verze/1"
WINDOWS = os.name == "nt"
KEEP_VERSIONS = 3
KEEP_DAILY = 14              # kolik denních záloh PostgreSQL hlídač nechává
BACKUP_RETRY_SECONDS = 3600  # nepovedenou denní zálohu zkusí hlídač znovu za hodinu
TASK = "FTVS server"
HEALTH_SECONDS = 120
SETTINGS = "config.settings.server"
REQUIREMENTS = "requirements/server.txt"
# Čtení PDF článků Doclingem: balíček ftvs-cteni-pdf (knihovny a modely) se rozbalí jednou do
# cteni-pdf/ a do každé verze se z něj nainstaluje bez internetu – verze ho nenesou.
READER_FORMAT = "ftvs-cteni-pdf/1"
READER_REQUIREMENTS = "requirements/docling.txt"
READER_MARKER = ".cteni-pdf"     # ve složce verze: Docling je do ní nainstalovaný
# Co se má stát po nasazení verze (stejné kroky jako spustit.bat na laboratorním počítači).
MANAGE_STEPS = (
    ("check",),                      # nová verze se s tímhle nastavením vůbec načte
    ("zajisti_klic",),
    ("migrate", "--noinput"),
    ("seed_catalog", "--jen-chybejici"),
    ("nacist_navrhy_karet",),
    ("nacist_clanky",),
    ("seed_roles", "--verbosity", "0"),
    ("prepocitat_odvozene",),
    ("collectstatic", "--noinput", "--verbosity", "0"),
)


class ServerError(Exception):
    """Chyba, kterou má člověk u serveru dostat jako srozumitelnou větu."""


# --- soubor s nastavením ------------------------------------------------------------------

def parse_env(path: Path) -> dict:
    """KLÍČ=hodnota po řádcích; komentáře a prázdné řádky se přeskočí, uvozovky odstraní."""
    values = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def set_env_values(path: Path, values: dict) -> None:
    """Zapíše hodnoty do souboru s nastavením: existující řádek přepíše, nový přidá na konec."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    left = dict(values)
    for index, line in enumerate(lines):
        key = line.split("=", 1)[0].strip().lstrip("#").strip()
        if "=" in line and key in left and not line.lstrip().startswith("# "):
            lines[index] = f"{key}={left.pop(key)}"
    lines += [f"{key}={value}" for key, value in left.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# --- složka serveru -----------------------------------------------------------------------

class Server:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.env_file = self.root / "server.env"
        self.versions_dir = self.root / "verze"
        self.data = self.root / "data"
        self.backups = self.root / "zalohy"
        self.logs = self.root / "protokoly"
        self.state_file = self.logs / "stav.json"
        self.stop_flag = self.root / "zastavit.txt"
        self.reader_dir = self.root / "cteni-pdf"

    def _pointer(self, name: str) -> str:
        path = self.root / name
        return path.read_text(encoding="utf-8").strip() if path.exists() else ""

    def current(self) -> str:
        return self._pointer("aktualni.txt")

    def previous(self) -> str:
        return self._pointer("predchozi.txt")

    def versions(self) -> list[str]:
        if not self.versions_dir.exists():
            return []
        return sorted(p.name for p in self.versions_dir.iterdir()
                      if p.is_dir() and (p / ".hotovo").exists())

    def code(self, version: str) -> Path:
        return self.versions_dir / version

    def python(self, version: str) -> Path:
        venv = self.code(version) / ".venv"
        return venv / ("Scripts/python.exe" if WINDOWS else "bin/python")

    def settings(self) -> dict:
        return parse_env(self.env_file)

    def child_env(self, extra: dict | None = None) -> dict:
        """Prostředí procesů aplikace: kde je nastavení, kam patří nahrané soubory."""
        env = dict(os.environ)
        env.update({"FTVS_ENV_FILE": str(self.env_file), "DJANGO_SETTINGS_MODULE": SETTINGS,
                    "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"})
        env.setdefault("MEDIA_ROOT", self.settings().get("MEDIA_ROOT")
                       or str(self.data / "media"))
        env.update(extra or {})
        return env

    def switch(self, version: str) -> None:
        """Přepne ukazatel na verzi; dosavadní si zapamatuje pro návrat."""
        old = self.current()
        if old and old != version:
            (self.root / "predchozi.txt").write_text(old + "\n", encoding="utf-8")
        (self.root / "aktualni.txt").write_text(version + "\n", encoding="utf-8")


def find_root(explicit: str = "") -> Path:
    """Složka serveru: zadaná, nebo o dvě úrovně nad verzí, ze které tenhle soubor běží."""
    if explicit:
        return Path(explicit).resolve()
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "server.env").exists() or (parent / "aktualni.txt").exists():
            return parent
    raise ServerError("Nevím, kde je složka serveru. Zadejte ji: --slozka C:\\FTVS-server")


# --- procesy a hlídač ----------------------------------------------------------------------

class Process:
    def __init__(self, name: str, argv: list[str], env: dict, cwd: Path | None = None):
        self.name, self.argv, self.env, self.cwd = name, argv, env, cwd
        self.handle = None
        self.restarts = 0
        self.next_start = 0.0


def processes(server: Server, version: str = "") -> list[Process]:
    """Co má na serveru běžet: vnitřní vchod, vnější vchod, denní údržba, případně další."""
    version = version or server.current()
    if not version:
        raise ServerError("Server ještě není nainstalovaný (chybí aktualni.txt).")
    settings = server.settings()
    code = server.code(version)
    python, web, manage = str(server.python(version)), str(code / "server" / "web.py"), str(
        code / "manage.py")
    result = []

    def entrance(name, label, address, extra):
        cert = settings.get(f"SERVER_{label}_CERT", "")
        key = settings.get(f"SERVER_{label}_KEY", "")
        argv = [python, web, "--vchod", name, "--adresa", address]
        if cert and key:
            argv += ["--cert", cert, "--klic", key]
        return Process(name, argv, server.child_env(extra), code), bool(cert and key)

    inner, _ = entrance("vnitrni", "INNER", settings.get("SERVER_INNER") or "0.0.0.0:8000",
                        {"SERVER_BEHIND_PROXY": "False"})
    result.append(inner)
    if settings.get("SERVER_OUTER"):
        proxy = settings.get("SERVER_OUTER_BEHIND_PROXY", "").lower() in ("1", "true", "yes", "ano")
        extra = {"SERVER_BEHIND_PROXY": "True" if proxy else "False"}
        if settings.get("DATABASE_URL_OUTER"):
            # vlastní databázový účet bez práv na data sportovců (manage.py vnejsi_prava)
            extra["DATABASE_URL"] = settings["DATABASE_URL_OUTER"]
        outer, encrypted = entrance("vnejsi", "OUTER", settings["SERVER_OUTER"], extra)
        if not encrypted and not proxy:
            raise ServerError(
                "Vnější vchod se bez šifrování nespustí. V server.env doplňte certifikát "
                "(SERVER_OUTER_CERT a SERVER_OUTER_KEY), nebo SERVER_OUTER_BEHIND_PROXY=True, "
                "když šifrování zajišťuje brána fakulty před serverem.")
        result.append(outer)
    env = server.child_env()
    result.append(Process("udrzba", [python, manage, "udrzba"], env, code))
    if settings.get("IMPORT_WATCH_DIR"):
        result.append(Process("slozka", [python, manage, "hlidat_slozku"], env, code))
    if settings.get("SERVER_EXTRA"):     # např. jazykový model: ollama serve
        result.append(Process("dalsi", shlex.split(settings["SERVER_EXTRA"], posix=not WINDOWS),
                              dict(os.environ)))
    return result


class Supervisor:
    """Spustí procesy, hlídá je a spadlý pustí znovu (s rostoucí prodlevou)."""

    def __init__(self, server: Server, procs: list[Process], version: str = "", out=print):
        self.server, self.procs, self.version, self.out = server, procs, version, out
        self.stopping = False
        self.started = dt.datetime.now().isoformat(timespec="seconds")
        self._backed_up = ""
        self._backup_retry = 0.0
        self._backup_thread = None

    def _start(self, proc: Process) -> None:
        self.server.logs.mkdir(parents=True, exist_ok=True)
        log = open(self.server.logs / f"{proc.name}.log", "a", encoding="utf-8")  # noqa: SIM115
        log.write(f"\n--- {dt.datetime.now():%d.%m.%Y %H:%M:%S} spouštím: {proc.name}\n")
        log.flush()
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if WINDOWS else 0
        try:
            proc.handle = subprocess.Popen(proc.argv, env=proc.env, cwd=proc.cwd, stdout=log,
                                           stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                           creationflags=flags)
        except OSError as exc:
            log.write(f"nejde spustit: {exc}\n")
            proc.handle = None
        finally:
            log.close()

    def write_state(self, running: bool = True) -> None:
        state = {"pid": os.getpid(), "verze": self.version, "spusteno": self.started,
                 "bezi": running, "zapsano": dt.datetime.now().isoformat(timespec="seconds"),
                 "procesy": [{"jmeno": p.name, "pid": p.handle.pid if p.handle else None,
                              "bezi": bool(p.handle and p.handle.poll() is None),
                              "restartu": p.restarts} for p in self.procs]}
        self.server.logs.mkdir(parents=True, exist_ok=True)
        temporary = self.server.state_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, self.server.state_file)

    def say(self, text: str) -> None:
        """Hlášení hlídače: do okna a vždy i do protokoly/hlidac.log (bez okna by zmizelo)."""
        now = dt.datetime.now()
        try:
            self.out(f"{now:%H:%M:%S} {text}")
        except (UnicodeError, OSError, ValueError):
            pass                      # okno zmizelo nebo neumí znak – hlídač běží dál
        try:
            self.server.logs.mkdir(parents=True, exist_ok=True)
            with open(self.server.logs / "hlidac.log", "a", encoding="utf-8") as log:
                log.write(f"{now:%Y-%m-%d %H:%M:%S} {text}\n")
        except OSError:
            pass                      # protokol je pomůcka – hlídače kvůli němu nezastavit

    def daily_backup(self) -> None:
        """
        Jednou denně záloha databáze PostgreSQL do zalohy/ (posledních 14). Databázi SQLite
        zálohuje denní údržba aplikace sama, tu hlídač nechává být.
        """
        today = dt.date.today().strftime("%Y%m%d")
        if self._backed_up == today or time.time() < self._backup_retry:
            return
        self._backed_up = today
        if not self.server.settings().get("DATABASE_URL", "").startswith("postgres"):
            return
        if any(self.server.backups.glob(f"{today}-*-denni.dump")):
            return
        try:
            saved = backup(self.server, "denni")
            self.say(f"denní záloha: {saved.name}")
            old = sorted(self.server.backups.glob("*-denni.dump"))[:-KEEP_DAILY]
            for path in old:
                path.unlink(missing_ok=True)
                Path(str(path)[:-len(".dump")] + "-server.env").unlink(missing_ok=True)
        except Exception as exc:      # záloha nesmí hlídače shodit, ať selže čímkoli
            self._backed_up, self._backup_retry = "", time.time() + BACKUP_RETRY_SECONDS
            self.say(f"denní záloha se nepovedla (další pokus za hodinu): {exc}")

    def backup_in_background(self) -> None:
        """Denní záloha běží ve vlastním vlákně – hlídání procesů na ni nečeká."""
        if self._backup_thread is not None and self._backup_thread.is_alive():
            return
        if (self._backed_up == dt.date.today().strftime("%Y%m%d")
                or time.time() < self._backup_retry):
            return                    # dnes hotovo nebo se čeká na další pokus
        self._backup_thread = threading.Thread(target=self.daily_backup, daemon=True,
                                               name="denni-zaloha")
        self._backup_thread.start()

    def stop_all(self) -> None:
        for proc in self.procs:
            if proc.handle and proc.handle.poll() is None:
                proc.handle.terminate()
        deadline = time.time() + 10
        for proc in self.procs:
            if proc.handle is None:
                continue
            try:
                proc.handle.wait(timeout=max(0.1, deadline - time.time()))
            except subprocess.TimeoutExpired:
                proc.handle.kill()

    def run(self, *, poll: float = 1.0, max_seconds: float | None = None) -> None:
        self.server.stop_flag.unlink(missing_ok=True)
        for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            if hasattr(signal, name):
                try:
                    signal.signal(getattr(signal, name), lambda *_: setattr(self, "stopping", True))
                except ValueError:      # mimo hlavní vlákno (testy)
                    pass
        begun = time.time()
        self.say(f"hlídač spuštěn, verze {self.version}: "
                 + (", ".join(proc.name for proc in self.procs) or "bez procesů"))
        try:
            for proc in self.procs:
                self._start(proc)
            self.write_state()
            while not self.stopping and not self.server.stop_flag.exists():
                if max_seconds is not None and time.time() - begun > max_seconds:
                    break
                now = time.time()
                for proc in self.procs:
                    if proc.handle is not None and proc.handle.poll() is None:
                        continue
                    if proc.next_start == 0.0:      # právě spadl: naplánovat nový start
                        proc.restarts += 1
                        proc.next_start = now + min(60, 2 ** min(proc.restarts, 6))
                        self.say(f"{proc.name} skončil – znovu za "
                                 f"{int(proc.next_start - now)} s (viz protokoly/{proc.name}.log)")
                    elif now >= proc.next_start:
                        proc.next_start = 0.0
                        self._start(proc)
                self.write_state()
                self.backup_in_background()
                time.sleep(poll)
        finally:
            self.stop_all()
            self.write_state(running=False)
            self.server.stop_flag.unlink(missing_ok=True)
            self.say("hlídač zastaven")


def read_state(server: Server) -> dict:
    try:
        return json.loads(server.state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def is_running(server: Server) -> bool:
    """Běží hlídač? (stav zapisuje každou vteřinu – starší než 15 s znamená, že neběží)"""
    state = read_state(server)
    if not state.get("bezi"):
        return False
    try:
        written = dt.datetime.fromisoformat(state.get("zapsano", ""))
    except ValueError:
        return False
    return (dt.datetime.now() - written).total_seconds() < 15


def stop(server: Server, *, wait: float = 40, out=print) -> bool:
    """Požádá hlídače o zastavení a počká; vrací, zda předtím běžel."""
    if not is_running(server):
        return False
    server.stop_flag.write_text("zastavit\n", encoding="utf-8")
    deadline = time.time() + wait
    while time.time() < deadline:
        if not read_state(server).get("bezi"):
            out("Server je zastavený.")
            return True
        time.sleep(0.5)
    raise ServerError("Server se nepodařilo zastavit do 40 s. Zavřete jeho okno, nebo ho "
                      "ukončete ve Správci úloh, a zkuste to znovu.")


def start_detached(server: Server, out=print) -> None:
    """Pustí hlídače na pozadí (po aktualizaci): přes úlohu Windows, nebo jako samostatný proces."""
    if WINDOWS and task_exists():
        subprocess.run(["schtasks", "/Run", "/TN", TASK], check=False, capture_output=True)
        return
    script = server.code(server.current()) / "server" / "sprava.py"
    kwargs = ({"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
              if WINDOWS else {"start_new_session": True})
    server.logs.mkdir(parents=True, exist_ok=True)
    with open(server.logs / "hlidac.log", "a", encoding="utf-8") as log:
        # hlídač si do protokolu zapisuje sám (Supervisor.say); sem jdou jen jeho chyby
        subprocess.Popen([sys.executable, str(script), "--slozka", str(server.root), "spustit"],
                         stdout=subprocess.DEVNULL, stderr=log, stdin=subprocess.DEVNULL, **kwargs)


def health_url(server: Server) -> str:
    address = server.settings().get("SERVER_INNER") or "0.0.0.0:8000"
    port = address.rpartition(":")[2]
    scheme = "https" if server.settings().get("SERVER_INNER_CERT") else "http"
    return f"{scheme}://127.0.0.1:{port}/zdravi/"


def healthy(server: Server, *, wait: float = HEALTH_SECONDS) -> bool:
    """Odpovídá vnitřní vchod a dostane se k databázi?"""
    import ssl

    url, deadline = health_url(server), time.time() + wait
    context = ssl._create_unverified_context() if url.startswith("https") else None
    while True:
        try:
            request = urllib.request.Request(url, headers={"Host": "localhost"})
            with urllib.request.urlopen(request, timeout=5, context=context) as response:
                if response.status == 200 and b'"ok"' in response.read():
                    return True
        except (urllib.error.URLError, OSError, ValueError):
            pass
        if time.time() >= deadline:
            return False
        time.sleep(1)


# --- záloha a obnova ----------------------------------------------------------------------

def sqlite_path(url: str) -> Path | None:
    if not url.startswith("sqlite"):
        return None
    path = unquote(urlsplit(url).path)
    if path.startswith("//"):                    # sqlite:////srv/…  → /srv/… (absolutní)
        path = path[1:]
    elif re.match(r"^/[A-Za-z]:[\\/]", path):   # sqlite:///C:/…   → C:/…
        path = path[1:]
    else:                                        # sqlite:///db.sqlite3 → vedle aplikace
        path = path.lstrip("/")
    return Path(path)


def pg_tool(server: Server, name: str) -> str:
    exe = name + (".exe" if WINDOWS else "")
    folder = server.settings().get("PG_BIN", "")
    candidates = [Path(folder) / exe] if folder else []
    if WINDOWS:
        base = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PostgreSQL"
        if base.exists():
            candidates += sorted(base.glob(f"*/bin/{exe}"), reverse=True)
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    found = shutil.which(name)
    if not found:
        raise ServerError(f"Nenašel jsem program {exe} pro zálohu PostgreSQL. Do server.env "
                          "doplňte PG_BIN=složka s programy PostgreSQL (…\\PostgreSQL\\16\\bin).")
    return found


def _pg(url: str) -> tuple[dict, list[str], str]:
    parts = urlsplit(url)
    env = dict(os.environ, PGPASSWORD=unquote(parts.password or ""))
    args = ["-h", parts.hostname or "127.0.0.1", "-p", str(parts.port or 5432),
            "-U", unquote(parts.username or ""), "-w"]     # -w: na heslo se nikdy neptat
    return env, args, parts.path.lstrip("/")


def backup(server: Server, label: str = "zaloha", run=subprocess.run) -> Path:
    """Záloha databáze a souboru s nastavením do zalohy/; vrací cestu k záloze databáze."""
    url = server.settings().get("DATABASE_URL", "")
    server.backups.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    base = server.backups / f"{stamp}-{label}"
    if (source := sqlite_path(url)) is not None:
        target = base.with_suffix(".sqlite3")
        if source.exists():
            with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
                src.backup(dst)
        else:
            target.write_bytes(b"")
    elif url.startswith("postgres"):
        env, args, name = _pg(url)
        target = base.with_suffix(".dump")
        partial = Path(str(target) + ".cast")     # nedokončená záloha se za zálohu nepočítá
        done = run([pg_tool(server, "pg_dump"), *args, "-Fc", "-f", str(partial), name],
                   env=env, capture_output=True, text=True)
        if done.returncode != 0:
            partial.unlink(missing_ok=True)
            raise ServerError("Záloha databáze se nepovedla: " + (done.stderr or "").strip()[-400:])
        os.replace(partial, target)
    else:
        raise ServerError("V server.env chybí DATABASE_URL – nevím, kterou databázi zálohovat.")
    if server.env_file.exists():
        shutil.copy2(server.env_file, Path(str(base) + "-server.env"))
    return target


def restore(server: Server, saved: Path, run=subprocess.run) -> None:
    """Vrátí databázi ze zálohy (jen když server stojí – po nepovedené aktualizaci)."""
    url = server.settings().get("DATABASE_URL", "")
    if (target := sqlite_path(url)) is not None:
        if saved.stat().st_size:
            shutil.copy2(saved, target)
        elif target.exists():
            target.unlink()
        for suffix in ("-wal", "-shm"):
            Path(str(target) + suffix).unlink(missing_ok=True)
        return
    env, args, name = _pg(url)
    done = run([pg_tool(server, "pg_restore"), *args, "--clean", "--if-exists", "--no-owner",
                "-d", name, str(saved)], env=env, capture_output=True, text=True)
    if done.returncode != 0:
        raise ServerError("Obnova databáze ze zálohy se nepovedla: "
                          + (done.stderr or "").strip()[-400:] + f"\nZáloha je v {saved}.")


# --- balíček verze ------------------------------------------------------------------------

def read_manifest(package: Path) -> dict:
    """Přečte a zkontroluje balíček (zip, nebo už rozbalenou složku)."""
    package = Path(package)
    try:
        if package.is_dir():
            manifest = json.loads((package / "verze.json").read_text(encoding="utf-8"))
        else:
            with zipfile.ZipFile(package) as archive:
                manifest = json.loads(archive.read("verze.json").decode("utf-8"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        raise ServerError(f"{package.name} není balíček verze aplikace ({exc}).") from exc
    if manifest.get("format") != FORMAT or not re.fullmatch(r"[0-9A-Za-z._-]{6,60}",
                                                           manifest.get("oznaceni", "")):
        raise ServerError(f"{package.name}: neznámý formát balíčku.")
    return manifest


def _checksums(text: str) -> dict:
    return {name: digest for digest, name in
            (line.split("  ", 1) for line in text.splitlines() if "  " in line)}


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def unpack(package: Path, server: Server, manifest: dict) -> Path:
    """Rozbalí kód (a přiložené knihovny) do verze/<označení> a ověří každý soubor."""
    package = Path(package)
    target = server.code(manifest["oznaceni"])
    if (target / ".hotovo").exists():
        return target
    work = Path(str(target) + ".rozbaluji")
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(target, ignore_errors=True)
    work.mkdir(parents=True)
    if package.is_dir():
        sums = _checksums((package / "soubory.sha256").read_text(encoding="utf-8"))
        for name in sums:
            destination = _place(work, name)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(package / name, destination)
    else:
        with zipfile.ZipFile(package) as archive:
            sums = _checksums(archive.read("soubory.sha256").decode("utf-8"))
            for name in sums:
                destination = _place(work, name)
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(name) as source, open(destination, "wb") as out:
                    shutil.copyfileobj(source, out)
    for name, digest in sums.items():
        if file_hash(_place(work, name)) != digest:
            shutil.rmtree(work, ignore_errors=True)
            raise ServerError(f"Balíček je poškozený (soubor {name} nesedí). Zkopírujte ho "
                              "na flash disk znovu.")
    (work / "verze.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                     encoding="utf-8")
    os.replace(work, target)
    return target


def _place(work: Path, name: str) -> Path:
    """kod/… patří do složky verze, kola/… do její podsložky; nic nesmí vést ven."""
    parts = Path(name).parts
    if not parts or parts[0] not in ("kod", "kola") or ".." in parts or Path(name).is_absolute():
        raise ServerError(f"Balíček obsahuje nečekanou cestu: {name}")
    relative = Path(*parts[1:]) if parts[0] == "kod" else Path(".kola", *parts[1:])
    return work / relative


def system_python() -> str:
    """Python, kterým se zakládají prostředí verzí (ne ten z prostředí některé verze)."""
    return getattr(sys, "_base_executable", "") or sys.executable


def prepare_env(server: Server, version: str, *, online: bool = False, run=subprocess.run,
                out=print) -> None:
    """Prostředí verze: vlastní knihovny z přiložených kol, jinak (se svolením) z internetu."""
    code = server.code(version)
    if (code / ".hotovo").exists():
        return
    out("Zakládám prostředí verze a instaluji knihovny (několik minut)…")
    _must(run([system_python(), "-m", "venv", str(code / ".venv")]), "Prostředí verze nejde založit")
    python = str(server.python(version))
    wheels = code / ".kola"
    command = [python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
               "-r", str(code / REQUIREMENTS)]
    if wheels.exists() and any(wheels.iterdir()):
        done = run([*command, "--no-index", "--find-links", str(wheels)])
        if done.returncode != 0:
            if not online:
                raise ServerError(
                    "Knihovny z balíčku se nepodařilo nainstalovat – nejspíš je na serveru jiná "
                    "verze Pythonu než na počítači, kde balíček vznikl. Nainstalujte stejnou, "
                    "nebo spusťte aktualizaci s volbou --z-internetu.")
            _must(run(command), "Knihovny se nepodařilo nainstalovat ani z internetu")
    elif online:
        _must(run(command), "Knihovny se nepodařilo nainstalovat z internetu")
    else:
        raise ServerError("Balíček nenese knihovny. Vytvořte ho znovu (s knihovnami), nebo "
                          "spusťte aktualizaci s volbou --z-internetu.")
    (code / ".hotovo").write_text(dt.datetime.now().isoformat(timespec="seconds") + "\n",
                                  encoding="utf-8")


def _must(done, message: str) -> None:
    if done.returncode != 0:
        raise ServerError(f"{message} (kód {done.returncode}).")


def manage(server: Server, version: str, *args: str, run=subprocess.run, env: dict | None = None):
    code = server.code(version)
    done = run([str(server.python(version)), str(code / "manage.py"), *args], cwd=code,
               env=env or server.child_env())
    _must(done, "Krok „" + " ".join(args) + "“ se nepovedl")
    return done


def after_deploy(server: Server, version: str, *, run=subprocess.run, out=print) -> None:
    """Úprava databáze na novou verzi, doplnění katalogu, statické soubory, práva vnějšího vchodu."""
    for step in MANAGE_STEPS:
        out("  " + " ".join(step))
        manage(server, version, *step, run=run)
    settings = server.settings()
    outer = settings.get("DATABASE_URL_OUTER", "")
    if outer.startswith("postgres"):
        role = unquote(urlsplit(outer).username or "")
        out(f"  práva databázového účtu vnějšího vchodu ({role})")
        manage(server, version, "vnejsi_prava", role, "--pouzit", run=run)


def cleanup(server: Server) -> list[str]:
    """Nechá běžící, předchozí a nejnovější verze; starší smaže."""
    keep = {server.current(), server.previous()}
    removed = []
    versions = server.versions()
    for version in versions[:-KEEP_VERSIONS] if len(versions) > KEEP_VERSIONS else []:
        if version not in keep:
            shutil.rmtree(server.code(version), ignore_errors=True)
            removed.append(version)
    return removed


def update(server: Server, package: Path, *, online: bool = False, run=subprocess.run,
           starter=start_detached, check=healthy, stopper=stop, out=print) -> str:
    """
    Nová verze z balíčku. Starou nepřepisuje: rozbalí novou vedle, zastaví server, zálohuje,
    upraví databázi a přepne ukazatel. Když se nová verze nerozběhne, vrátí ukazatel
    i databázi a pustí zpět starou – server mezitím stál, takže se nic neztratí.
    """
    manifest = read_manifest(package)
    version, old = manifest["oznaceni"], server.current()
    if version == old:
        out(f"Verze {version} už na serveru běží.")
        return version
    out(f"Nová verze {version} (dosud {old or 'žádná'}).")
    unpack(package, server, manifest)
    prepare_env(server, version, online=online, run=run, out=out)
    reader_into(server, version, run=run, out=out)       # ještě za běhu staré verze
    was_running = stopper(server, out=out)
    saved = backup(server, "pred-aktualizaci", run=run)
    out(f"Záloha databáze: {saved.name}")
    try:
        after_deploy(server, version, run=run, out=out)
        server.switch(version)
        write_launchers(server)
        if was_running:
            starter(server)
            if not check(server):
                raise ServerError("Nová verze se do dvou minut nerozběhla.")
    except Exception as exc:
        out(f"Aktualizace se nepovedla ({exc}). Vracím verzi {old or '—'} a databázi ze zálohy.")
        try:
            stopper(server, out=out)
        except ServerError:
            pass
        restore(server, saved, run=run)
        if old:
            (server.root / "aktualni.txt").write_text(old + "\n", encoding="utf-8")
            write_launchers(server)
            if was_running:
                starter(server)
        shutil.rmtree(server.code(version), ignore_errors=True)    # nepovedená verze nezůstává
        raise ServerError(f"Aktualizace na {version} se nepovedla, běží dál verze "
                          f"{old or '—'}. Příčina: {exc}") from exc
    removed = cleanup(server)
    done = (f"Hotovo – běží verze {version}." if was_running else
            f"Hotovo – verze {version} je připravená. Server předtím neběžel: spusťte "
            "spustit-server.bat (se samočinným spouštěním naběhne po zapnutí počítače).")
    out(done + (f" Smazané staré verze: {', '.join(removed)}." if removed else ""))
    return version


def rollback(server: Server, *, starter=start_detached, check=healthy, run=subprocess.run,
             out=print) -> str:
    """Návrat ke kódu předchozí verze. Databázi nevrací – mezitím se pracovalo."""
    previous = server.previous()
    if not previous or not (server.code(previous) / ".hotovo").exists():
        raise ServerError("Předchozí verze na serveru není.")
    current = server.current()
    reader_into(server, previous, run=run, out=out)
    was_running = stop(server, out=out)
    server.switch(previous)
    write_launchers(server)
    if was_running:
        starter(server)
        if not check(server):
            raise ServerError(f"Verze {previous} se nerozběhla – podívejte se do protokoly/.")
    out(f"Běží znovu verze {previous} (místo {current}). Databáze zůstala, jak byla: pokud ji "
        "nová verze stihla změnit, opravte chybu raději novou verzí.")
    return previous


# --- čtení PDF článků Doclingem -------------------------------------------------------------

def read_reader_manifest(package: Path) -> dict:
    """Přečte a zkontroluje balíček pro čtení PDF (ftvs-cteni-pdf-….zip)."""
    package = Path(package)
    try:
        with zipfile.ZipFile(package) as archive:
            manifest = json.loads(archive.read("cteni-pdf.json").decode("utf-8"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        raise ServerError(f"{package.name} není balíček pro čtení PDF ({exc}). Vytvoří ho "
                          "vytvorit-balicek-cteni-pdf.bat.") from exc
    if manifest.get("format") != READER_FORMAT:
        raise ServerError(f"{package.name}: neznámý formát balíčku.")
    here = f"{sys.version_info.major}.{sys.version_info.minor}"
    if manifest.get("python") and manifest["python"] != here:
        raise ServerError(f"Balíček vznikl pro Python {manifest['python']}, na serveru je "
                          f"{here}. Vytvořte ho na počítači se stejnou verzí Pythonu.")
    return manifest


def _reader_place(work: Path, name: str) -> Path:
    """kola/… a modely/… – nic jiného a nic, co by vedlo ven."""
    parts = Path(name).parts
    if (not parts or parts[0] not in ("kola", "modely") or ".." in parts
            or Path(name).is_absolute()):
        raise ServerError(f"Balíček obsahuje nečekanou cestu: {name}")
    return work.joinpath(*parts)


def unpack_reader(package: Path, server: Server, manifest: dict) -> Path:
    """Rozbalí knihovny a modely do cteni-pdf/ a ověří každý soubor; dosavadní nahradí."""
    target = server.reader_dir
    work = target.with_name(target.name + ".rozbaluji")
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    with zipfile.ZipFile(package) as archive:
        sums = _checksums(archive.read("soubory.sha256").decode("utf-8"))
        for name in sums:
            destination = _reader_place(work, name)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as source, open(destination, "wb") as out:
                shutil.copyfileobj(source, out)
    for name, digest in sums.items():
        if file_hash(_reader_place(work, name)) != digest:
            shutil.rmtree(work, ignore_errors=True)
            raise ServerError(f"Balíček je poškozený (soubor {name} nesedí). Zkopírujte ho "
                              "na flash disk znovu.")
    (work / "cteni-pdf.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                         encoding="utf-8")
    old = target.with_name(target.name + ".stary")
    shutil.rmtree(old, ignore_errors=True)
    if target.exists():
        os.replace(target, old)
    os.replace(work, target)
    shutil.rmtree(old, ignore_errors=True)
    return target


def install_reader(server: Server, version: str, *, run=subprocess.run) -> bool:
    """Docling do prostředí verze z kol v cteni-pdf/ – bez internetu. Vrací, zda se povedlo."""
    wheels = server.reader_dir / "kola"
    requirements = server.code(version) / READER_REQUIREMENTS
    if not (wheels.is_dir() and any(wheels.iterdir())) or not requirements.exists():
        return False
    done = run([str(server.python(version)), "-m", "pip", "install", "--quiet",
                "--disable-pip-version-check", "--no-index", "--find-links", str(wheels),
                "-r", str(requirements)])
    if done.returncode != 0:
        return False
    (server.code(version) / READER_MARKER).write_text(
        dt.datetime.now().isoformat(timespec="seconds") + "\n", encoding="utf-8")
    return True


def reader_into(server: Server, version: str, *, run=subprocess.run, out=print) -> None:
    """
    Je-li zapnuté čtení PDF Doclingem, nainstaluje ho i do verze (aktualizace, návrat).
    Nepovedená instalace aktualizaci nezastaví – aplikace pak čte PDF jednoduše a řekne to.
    """
    if server.settings().get("PDF_READER", "").strip().lower() != "docling":
        return
    if (server.code(version) / READER_MARKER).exists():
        return
    out("Instaluji do verze čtení PDF (Docling, bez internetu)…")
    if not install_reader(server, version, run=run):
        out("Upozornění: čtení PDF Doclingem se do verze nepodařilo nainstalovat – články se "
            "budou číst jednoduše. Vytvořte novou verzí balíček vytvorit-balicek-cteni-pdf.bat "
            "a přetáhněte ho na zapnout-cteni-pdf.bat.")


def enable_reader(server: Server, package: Path, *, run=subprocess.run, starter=start_detached,
                  check=healthy, stopper=stop, out=print) -> None:
    """
    Čtení PDF článků Doclingem na serveru: rozbalí balíček do cteni-pdf/, nainstaluje Docling
    do běžící verze, vyzkouší čtení bez internetu a teprve pak ho zapne v server.env a server
    restartuje. Platí pro oba vchody – i pro metodiky, kteří články nahrávají z internetu.
    """
    manifest = read_reader_manifest(package)
    version = server.current()
    if not version:
        raise ServerError("Na serveru zatím žádná verze neběží – nejdřív ho nainstalujte.")
    # nový balíček místo dosavadního: běžící server může mít soubory Doclingu otevřené
    stopped = stopper(server, out=out) if server.reader_dir.exists() else False
    models = server.reader_dir / "modely"
    try:
        out("Rozbaluji knihovny a modely pro čtení PDF (pár minut)…")
        unpack_reader(package, server, manifest)
        out("Instaluji Docling do běžící verze (bez internetu)…")
        if not install_reader(server, version, run=run):
            raise ServerError("Knihovny pro čtení PDF se nepodařilo nainstalovat – nejspíš "
                              "balíček vznikl pro jiný systém nebo verzi aplikace. Vytvořte "
                              "ho znovu.")
        out("Zkouším čtení bez internetu…")
        try:
            manage(server, version, "pripravit_cteni_pdf", "--jen-zkouska", run=run,
                   env=server.child_env({"PDF_READER": "docling", "DOCLING_DIR": str(models)}))
        except ServerError as exc:
            raise ServerError("Zkouška čtení se nepovedla (podrobnosti výše) – čtení PDF "
                              "zůstává, jak bylo.") from exc
    except ServerError:
        if stopped:
            starter(server)          # server zase běží a čte PDF jako předtím
        raise
    set_env_values(server.env_file, {"PDF_READER": "docling", "DOCLING_DIR": str(models)})
    if stopped or stopper(server, out=out):
        starter(server)
        if not check(server):
            raise ServerError("Server se po restartu nerozběhl – podívejte se do protokoly/.")
        out("Server běží znovu.")
    else:
        out("Server neběžel – čtení platí od jeho příštího spuštění.")
    out("Hotovo – články teď čte Docling: tabulky zůstanou tabulkami a sken se přečte. Platí "
        "pro oba vchody. Další aktualizace ho do nové verze nainstalují samy.")


# --- spouštěče a Windows -------------------------------------------------------------------

LAUNCHERS = {
    "spustit-server.bat": ("spustit", "Spusti server v tomto okne (oba vchody). Okno nechte otevrene."),
    "zastavit-server.bat": ("zastavit", "Zastavi server."),
    "stav-serveru.bat": ("stav", "Ukaze, co na serveru bezi."),
    "zalohovat-server.bat": ("zaloha", "Zaloha databaze a nastaveni do slozky zalohy."),
    "aktualizovat-server.bat": ("aktualizovat", "Nova verze z balicku: pretahnete soubor ftvs-verze-...zip na tento soubor."),
    "vratit-verzi.bat": ("zpet", "Navrat k predchozi verzi."),
    "zapnout-cteni-pdf.bat": (
        "cteni-pdf", "Cteni PDF clanku Doclingem: pretahnete soubor ftvs-cteni-pdf-...zip na tento soubor."),
    "zapnout-samocinne-spousteni.bat": (
        "sluzba zapnout", "Server se bude spoustet sam po zapnuti pocitace. Spustte jako spravce."),
    "vypnout-samocinne-spousteni.bat": (
        "sluzba vypnout", "Zrusi samocinne spousteni serveru. Spustte jako spravce."),
}


def write_launchers(server: Server) -> None:
    """Dávkové soubory ve složce serveru: běží vždy z právě platné verze (aktualni.txt)."""
    python = system_python()
    for name, (command, note) in LAUNCHERS.items():
        pause = "" if command == "spustit" else "pause\r\n"
        text = ("@echo off\r\n"
                f"rem {note}\r\n"
                'cd /d "%~dp0"\r\n'
                "set /p VERZE=<aktualni.txt\r\n"
                f'"{python}" "verze\\%VERZE%\\server\\sprava.py" --slozka "%~dp0." {command} %*\r\n'
                f"{pause}")
        (server.root / name).write_bytes(text.encode("ascii", "replace"))


def task_exists() -> bool:
    return WINDOWS and subprocess.run(["schtasks", "/Query", "/TN", TASK],
                                      capture_output=True).returncode == 0


def service(server: Server, action: str, out=print) -> None:
    """Samočinné spouštění po zapnutí počítače: naplánovaná úloha Windows pod účtem bez práv správce."""
    if not WINDOWS:
        raise ServerError("Samočinné spouštění se nastavuje jen na Windows. Jinde použijte "
                          "službu systému (systemd) s příkazem: sprava.py spustit")
    if action == "vypnout":
        subprocess.run(["schtasks", "/End", "/TN", TASK], capture_output=True)
        done = subprocess.run(["schtasks", "/Delete", "/TN", TASK, "/F"], capture_output=True,
                              text=True)
        out("Samočinné spouštění je vypnuté." if done.returncode == 0
            else "Úloha nebyla nastavená.")
        return
    launcher = server.root / "spustit-server.bat"
    account = "NT AUTHORITY\\LOCALSERVICE"
    # účet služby musí smět do složky serveru zapisovat (databáze, protokoly, zálohy)
    subprocess.run(["icacls", str(server.root), "/grant", "*S-1-5-19:(OI)(CI)M", "/T", "/Q"],
                   capture_output=True)
    done = subprocess.run(["schtasks", "/Create", "/TN", TASK, "/SC", "ONSTART", "/RU", account,
                           "/TR", f'"{launcher}"', "/F"], capture_output=True, text=True)
    if done.returncode != 0:
        raise ServerError("Úlohu se nepodařilo založit – spusťte tento soubor jako správce "
                          "(pravé tlačítko → Spustit jako správce).\n" + (done.stderr or "").strip())
    out(f"Hotovo: server se spustí sám po zapnutí počítače (úloha „{TASK}“, účet Local Service).")
    out("Spustit hned: schtasks /Run /TN \"" + TASK + "\"   nebo restartujte počítač.")


def firewall(server: Server, out=print) -> None:
    """Povolí ve Windows příchozí spojení na porty vchodů (jen při instalaci, jako správce)."""
    if not WINDOWS:
        return
    settings = server.settings()
    for key, label in (("SERVER_INNER", "vnitrni vchod"), ("SERVER_OUTER", "vnejsi vchod")):
        port = (settings.get(key) or "").rpartition(":")[2]
        if not port:
            continue
        name = f"FTVS server - {label}"
        subprocess.run(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={name}"],
                       capture_output=True)
        done = subprocess.run(["netsh", "advfirewall", "firewall", "add", "rule", f"name={name}",
                               "dir=in", "action=allow", "protocol=TCP", f"localport={port}"],
                              capture_output=True, text=True)
        out(f"Brána Windows: port {port} ({label}) "
            + ("povolen." if done.returncode == 0 else "se nepodařilo povolit – povolte ho ručně."))


# --- první instalace ----------------------------------------------------------------------

ENV_TEMPLATE = """# Nastavení serveru (docs/server.md). Po změně server zastavte a spusťte znovu.

# --- klíče (vytvořila instalace; NEMĚŇTE a zálohujte zvlášť – bez nich nejdou přečíst jména) ---
DJANGO_SECRET_KEY={secret}

# --- adresy --------------------------------------------------------------------------------
# Jména a adresy, na kterých je server dostupný (laboratoř i internet), oddělené čárkou.
DJANGO_ALLOWED_HOSTS={hosts}
# Adresa vnějšího vchodu z internetu, např. https://diagnostika.ftvs.cuni.cz (zatím prázdné =
# vnější vchod se nenabízí). Stejnou adresu dejte i do DJANGO_CSRF_TRUSTED_ORIGINS.
OUTER_URL=
DJANGO_CSRF_TRUSTED_ORIGINS=

# --- vchody --------------------------------------------------------------------------------
# Vnitřní vchod: počítače v laboratoři, celá aplikace.
SERVER_INNER=0.0.0.0:8000
# Vnější vchod: z internetu, jen nastavení. Prázdné = neběží. Spustí se jen šifrovaně:
# buď s certifikátem (dva soubory od IT), nebo za bránou fakulty, která šifrování zajišťuje.
SERVER_OUTER=
SERVER_OUTER_CERT=
SERVER_OUTER_KEY=
SERVER_OUTER_BEHIND_PROXY=False
# Kód z telefonu chtít i při přihlášení v laboratoři (na vnějším vchodu je povinný vždy).
TWO_FACTOR_INSIDE=False

# --- databáze a soubory ----------------------------------------------------------------------
DATABASE_URL={database}
# Účet vnějšího vchodu bez práv na data sportovců (jen PostgreSQL; nastavuje instalace).
DATABASE_URL_OUTER={database_outer}
MEDIA_ROOT={media}
BACKUP_DIR={backups}

# --- jazykový model (lokální) ----------------------------------------------------------------
LLM_ENABLED=False
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=gemma3:4b
# Další program, který má hlídač držet spuštěný, např. jazykový model: ollama serve
SERVER_EXTRA=

# --- e-maily (volitelné) ---------------------------------------------------------------------
EMAIL_HOST=
"""


def ask(question: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        answer = input(f"{question}{suffix}: ").strip()
    except EOFError:
        answer = ""
    return answer or default


def install(args, out=print) -> None:
    """První instalace z rozbaleného balíčku: složka serveru, prostředí, nastavení, databáze."""
    import socket

    package = Path(__file__).resolve().parents[2]       # …/balíček/kod/server/sprava.py
    manifest = read_manifest(package)
    default = r"C:\FTVS-server" if WINDOWS else str(Path.home() / "ftvs-server")
    server = Server(args.slozka or ask("Složka serveru (mimo OneDrive a síťové disky)", default))
    if server.current():
        raise ServerError(f"Ve složce {server.root} už server je (verze {server.current()}). "
                          "Novou verzi nahrajte souborem aktualizovat-server.bat.")
    for folder in (server.versions_dir, server.data / "media", server.backups, server.logs):
        folder.mkdir(parents=True, exist_ok=True)
    version = manifest["oznaceni"]
    out(f"Instaluji verzi {version} do {server.root}")
    unpack(package, server, manifest)
    prepare_env(server, version, online=args.z_internetu, out=out)

    if not server.env_file.exists():
        host = socket.gethostname()
        hosts = ask("Jména a adresy serveru v síti laboratoře (oddělené čárkou)",
                    f"localhost,127.0.0.1,{host}")
        database = "sqlite:///" + (server.data / "db.sqlite3").as_posix()
        database_outer = ""
        if ask("Databáze: PostgreSQL (doporučeno, musí být nainstalovaný), nebo SQLite? "
               "Napište p nebo s", "p").lower().startswith("p"):
            database, database_outer = postgres_setup(server, version, out=out)
        server.env_file.write_text(ENV_TEMPLATE.format(
            secret=secrets.token_urlsafe(50), hosts=hosts, database=database,
            database_outer=database_outer, media=(server.data / "media").as_posix(),
            backups=server.backups.as_posix()), encoding="utf-8")
        out(f"Nastavení zapsáno do {server.env_file}")
    out("Připravuji databázi a katalog…")
    after_deploy(server, version, out=out)
    server.switch(version)
    write_launchers(server)
    out("\nZaložte účet správce (přihlašovací jméno a heslo aspoň 12 znaků):")
    subprocess.run([str(server.python(version)), str(server.code(version) / "manage.py"),
                    "createsuperuser"], cwd=server.code(version), env=server.child_env())
    firewall(server, out=out)
    out("\nHotovo. Co dál:")
    out(f"  1. Spusťte {server.root / 'spustit-server.bat'} a otevřete http://localhost:8000")
    out("  2. Když vše funguje, zapněte samočinné spouštění: zapnout-samocinne-spousteni.bat "
        "(pravým tlačítkem → Spustit jako správce).")
    out("  3. Vnější vchod: doplňte v server.env SERVER_OUTER a šifrování (docs/server.md).")


def postgres_setup(server: Server, version: str, out=print) -> tuple[str, str]:
    """Založí v PostgreSQL databázi a dva účty; vrací adresy pro vnitřní a vnější vchod."""
    import getpass

    host = ask("PostgreSQL – adresa", "127.0.0.1")
    port = ask("PostgreSQL – port", "5432")
    admin = ask("PostgreSQL – účet správce databáze", "postgres")
    password = getpass.getpass(f"Heslo účtu {admin} (zadali jste ho při instalaci PostgreSQL; "
                               "nikam se neukládá): ")
    owner, outer = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    script = server.code(version) / "server" / "databaze.py"
    env = dict(os.environ, FTVS_PG_ADMIN_PASSWORD=password, FTVS_PG_OWNER_PASSWORD=owner,
               FTVS_PG_OUTER_PASSWORD=outer)
    done = subprocess.run([str(server.python(version)), str(script), "--adresa", host,
                           "--port", port, "--spravce", admin], env=env)
    if done.returncode != 0:
        raise ServerError("Databázi v PostgreSQL se nepodařilo založit – zkontrolujte heslo "
                          "a že PostgreSQL běží, a spusťte instalaci znovu.")
    out("Databáze ftvs a účty ftvs (vnitřní vchod) a ftvs_vnejsi (vnější vchod) jsou založené.")
    return (f"postgres://ftvs:{owner}@{host}:{port}/ftvs",
            f"postgres://ftvs_vnejsi:{outer}@{host}:{port}/ftvs")


# --- příkazová řádka -----------------------------------------------------------------------

def status(server: Server, out=print) -> None:
    out(f"Složka serveru: {server.root}")
    out(f"Běžící verze: {server.current() or '—'}   předchozí: {server.previous() or '—'}   "
        f"nainstalované: {', '.join(server.versions()) or '—'}")
    state = read_state(server)
    if not is_running(server):
        out("Server neběží.")
        return
    out(f"Hlídač běží od {state.get('spusteno', '?')} (proces {state.get('pid')}).")
    for proc in state.get("procesy", []):
        out(f"  {proc['jmeno']:10s} {'běží' if proc['bezi'] else 'NEBĚŽÍ'}"
            + (f", spuštěn znovu {proc['restartu']}×" if proc["restartu"] else ""))
    out("Vnitřní vchod odpovídá a vidí databázi." if healthy(server, wait=5)
        else "Vnitřní vchod NEODPOVÍDÁ – podívejte se do protokoly/vnitrni.log.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Správa serveru v laboratoři.")
    parser.add_argument("--slozka", default="", help="složka serveru (jinak se pozná sama)")
    commands = parser.add_subparsers(dest="prikaz", required=True)
    commands.add_parser("instalovat").add_argument("--z-internetu", action="store_true")
    commands.add_parser("spustit")
    commands.add_parser("zastavit")
    commands.add_parser("stav")
    commands.add_parser("zaloha")
    commands.add_parser("zpet")
    updating = commands.add_parser("aktualizovat")
    updating.add_argument("balicek", nargs="?", default="")
    updating.add_argument("--z-internetu", action="store_true",
                          help="knihovny stáhnout z internetu, když je balíček nenese")
    commands.add_parser("cteni-pdf").add_argument("balicek", nargs="?", default="")
    commands.add_parser("sluzba").add_argument("akce", choices=("zapnout", "vypnout"))
    args = parser.parse_args(argv)
    try:
        if args.prikaz == "instalovat":
            install(args)
            return 0
        server = Server(find_root(args.slozka))
        if args.prikaz == "spustit":
            if is_running(server):
                raise ServerError("Server už běží (viz stav-serveru.bat).")
            version = server.current()
            print(f"Server běží (verze {version}). Okno nechte otevřené; ukončení: Ctrl+C.")
            Supervisor(server, processes(server), version).run()
        elif args.prikaz == "zastavit":
            if not stop(server):
                print("Server neběžel.")
        elif args.prikaz == "stav":
            status(server)
        elif args.prikaz == "zaloha":
            print(f"Záloha: {backup(server)}")
        elif args.prikaz == "zpet":
            rollback(server)
        elif args.prikaz == "aktualizovat":
            package = args.balicek or ask("Cesta k balíčku ftvs-verze-….zip")
            update(server, Path(package.strip('"')), online=args.z_internetu)
        elif args.prikaz == "cteni-pdf":
            package = args.balicek or ask("Cesta k balíčku ftvs-cteni-pdf-….zip")
            enable_reader(server, Path(package.strip('"')))
        elif args.prikaz == "sluzba":
            service(server, args.akce)
    except ServerError as exc:
        print(f"\n{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


def _safe_output() -> None:
    """Výpis nesmí program shodit: znak, který okno nebo soubor neumí, se nahradí otazníkem."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):    # proud chybí nebo je nahrazený
            pass


if __name__ == "__main__":
    _safe_output()
    raise SystemExit(main())
