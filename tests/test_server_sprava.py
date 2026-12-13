"""
Provoz na serveru (server/, docs/server.md): hlídač procesů, balíček verze, aktualizace
ze souboru s návratem, záloha. Skripty jsou v Pythonu, takže se dají vyzkoušet i mimo
Windows; části vázané na Windows (naplánovaná úloha, brána) se tu jen skládají, nespouštějí.
"""

import json
import sqlite3
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import pytest

from server import balicek, sprava, web, zkouska

PY = sys.executable


# --- soubor s nastavením --------------------------------------------------------------------

def test_nastaveni_se_cte_a_prepisuje(tmp_path):
    path = tmp_path / "server.env"
    path.write_text("# komentář\nA=1\nB = \"dvě slova\"\n\n# C=vypnuto\nD=\n", encoding="utf-8")
    assert sprava.parse_env(path) == {"A": "1", "B": "dvě slova", "D": ""}
    sprava.set_env_values(path, {"A": "2", "E": "nové", "D": "x"})
    text = path.read_text(encoding="utf-8")
    assert sprava.parse_env(path) == {"A": "2", "B": "dvě slova", "D": "x", "E": "nové"}
    assert "# komentář" in text and "# C=vypnuto" in text
    assert sprava.parse_env(tmp_path / "neni.env") == {}


def test_adresa_databaze(tmp_path):
    assert sprava.sqlite_path("sqlite:////srv/ftvs/data/db.sqlite3") == Path("/srv/ftvs/data/db.sqlite3")
    assert str(sprava.sqlite_path("sqlite:///C:/FTVS-server/data/db.sqlite3")).replace("\\", "/") == (
        "C:/FTVS-server/data/db.sqlite3")
    assert sprava.sqlite_path("postgres://ftvs:x@127.0.0.1:5432/ftvs") is None
    env, args, name = sprava._pg("postgres://ftvs:he%40slo@db.example:5433/ftvs")
    assert env["PGPASSWORD"] == "he@slo" and name == "ftvs"
    assert args == ["-h", "db.example", "-p", "5433", "-U", "ftvs", "-w"]   # na heslo se neptá


# --- co má běžet ----------------------------------------------------------------------------

def _server(tmp_path, version="20261213-1200-aaaaaaa", **settings) -> sprava.Server:
    server = sprava.Server(tmp_path / "srv")
    code = server.code(version)
    (code / "server").mkdir(parents=True)
    (code / ".hotovo").write_text("x")
    (server.root / "aktualni.txt").write_text(version + "\n")
    values = {"DATABASE_URL": "sqlite:///" + (server.data / "db.sqlite3").as_posix(), **settings}
    server.data.mkdir(parents=True, exist_ok=True)
    server.env_file.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    return server


def test_bez_vnejsiho_vchodu_bezi_jen_vnitrni_a_udrzba(tmp_path):
    server = _server(tmp_path)
    procs = sprava.processes(server)
    assert [p.name for p in procs] == ["vnitrni", "udrzba"]
    inner = procs[0]
    assert inner.argv[1].endswith("web.py") and inner.argv[2:] == [
        "--vchod", "vnitrni", "--adresa", "0.0.0.0:8000"]
    assert inner.env["FTVS_ENV_FILE"] == str(server.env_file)
    assert inner.env["DJANGO_SETTINGS_MODULE"] == "config.settings.server"
    assert Path(inner.env["MEDIA_ROOT"]) == server.data / "media"


def test_vnejsi_vchod_se_bez_sifrovani_nespusti(tmp_path):
    server = _server(tmp_path, SERVER_OUTER="0.0.0.0:8443")
    with pytest.raises(sprava.ServerError, match="bez šifrování nespustí"):
        sprava.processes(server)


def test_vnejsi_vchod_s_certifikatem_a_vlastnim_uctem_databaze(tmp_path):
    server = _server(tmp_path, SERVER_OUTER="0.0.0.0:8443", SERVER_OUTER_CERT="/c/cert.pem",
                     SERVER_OUTER_KEY="/c/key.pem",
                     DATABASE_URL_OUTER="postgres://ftvs_vnejsi:x@127.0.0.1/ftvs",
                     IMPORT_WATCH_DIR="/exporty", SERVER_EXTRA="ollama serve")
    procs = {p.name: p for p in sprava.processes(server)}
    assert set(procs) == {"vnitrni", "vnejsi", "udrzba", "slozka", "dalsi"}
    outer = procs["vnejsi"]
    assert outer.argv[-4:] == ["--cert", "/c/cert.pem", "--klic", "/c/key.pem"]
    assert outer.env["DATABASE_URL"] == "postgres://ftvs_vnejsi:x@127.0.0.1/ftvs"
    assert "DATABASE_URL" not in {k: v for k, v in procs["vnitrni"].env.items()
                                  if v == outer.env["DATABASE_URL"]}
    assert procs["dalsi"].argv == ["ollama", "serve"]


def test_vnejsi_vchod_za_branou_fakulty(tmp_path):
    server = _server(tmp_path, SERVER_OUTER="127.0.0.1:8443", SERVER_OUTER_BEHIND_PROXY="True")
    procs = {p.name: p for p in sprava.processes(server)}
    assert procs["vnejsi"].env["SERVER_BEHIND_PROXY"] == "True"
    assert procs["vnitrni"].env["SERVER_BEHIND_PROXY"] == "False"
    assert "--cert" not in procs["vnejsi"].argv


def test_webovy_server_pozna_vchod(monkeypatch):
    args = web.parse(["--vchod", "vnejsi", "--adresa", "0.0.0.0:8443", "--cert", "c.pem",
                      "--klic", "k.pem"])
    monkeypatch.delenv("OUTER_ENTRANCE", raising=False)
    monkeypatch.delenv("SERVER_HTTPS", raising=False)
    monkeypatch.delenv("DJANGO_SETTINGS_MODULE", raising=False)
    web.configure(args)
    import os

    assert os.environ["OUTER_ENTRANCE"] == "True" and os.environ["SERVER_HTTPS"] == "True"
    assert os.environ["DJANGO_SETTINGS_MODULE"] == "config.settings.server"
    web.configure(web.parse(["--vchod", "vnitrni"]))
    assert os.environ["OUTER_ENTRANCE"] == "False"
    with pytest.raises(SystemExit):
        web.parse(["--vchod", "vnejsi", "--cert", "jen-certifikat.pem"])


def test_nastaveni_serveru_sifruje_jen_kde_ma(tmp_path):
    """Vnitřní vchod přes http má obyčejné cookies, vnější (s certifikátem nebo za bránou) zabezpečené."""
    script = ("import django, json; from django.conf import settings; "
              "print(json.dumps([settings.SESSION_COOKIE_SECURE, settings.SECURE_SSL_REDIRECT, "
              "settings.SECURE_PROXY_SSL_HEADER is not None, settings.SESSION_COOKIE_NAME, "
              "settings.DEBUG, str(settings.MEDIA_ROOT)]))")
    base = {"DJANGO_SETTINGS_MODULE": "config.settings.server", "DJANGO_SECRET_KEY": "x" * 50,
            "DJANGO_ALLOWED_HOSTS": "localhost", "DATABASE_URL": "sqlite:///:memory:",
            "PATH": "/usr/bin:/bin", "FTVS_ENV_FILE": str(tmp_path / "neni.env"),
            "MEDIA_ROOT": str(tmp_path / "media")}

    def read(**extra):
        done = subprocess.run([PY, "-c", script], env={**base, **extra}, capture_output=True,
                              text=True, cwd=Path(__file__).resolve().parent.parent)
        assert done.returncode == 0, done.stderr[-600:]
        return json.loads(done.stdout.strip().splitlines()[-1])

    assert read() == [False, False, False, "sessionid", False, str(tmp_path / "media")]
    assert read(SERVER_HTTPS="True", OUTER_ENTRANCE="True")[:4] == [True, False, False,
                                                                     "sessionid_vnejsi"]
    assert read(SERVER_BEHIND_PROXY="True", OUTER_ENTRANCE="True")[:3] == [True, False, True]


# --- hlídač ---------------------------------------------------------------------------------

def test_hlidac_spusti_hlida_a_zastavi(tmp_path):
    server = sprava.Server(tmp_path)
    marker = tmp_path / "padl.txt"
    steady = sprava.Process("stale", [PY, "-c", "import time; time.sleep(60)"], dict(), tmp_path)
    crashing = sprava.Process("pada", [PY, "-c", (
        "import pathlib, sys; p = pathlib.Path(sys.argv[1]); "
        "p.write_text(p.read_text() + 'x' if p.exists() else 'x'); sys.exit(3)"), str(marker)],
        dict(), tmp_path)
    notes = []
    supervisor = sprava.Supervisor(server, [steady, crashing], "v1", out=notes.append)
    thread = threading.Thread(target=lambda: supervisor.run(poll=0.2), daemon=True)
    thread.start()
    deadline = time.time() + 20
    while time.time() < deadline and (not marker.exists() or len(marker.read_text()) < 2):
        time.sleep(0.2)
    assert len(marker.read_text()) >= 2                    # spadlý proces pustil znovu
    assert sprava.is_running(server)
    state = sprava.read_state(server)
    assert state["verze"] == "v1" and {p["jmeno"] for p in state["procesy"]} == {"stale", "pada"}
    assert next(p for p in state["procesy"] if p["jmeno"] == "stale")["bezi"]
    assert any("pada skončil" in note for note in notes)
    pid = steady.handle.pid
    assert sprava.stop(server, wait=20, out=notes.append) is True
    thread.join(timeout=20)
    assert not thread.is_alive() and not sprava.is_running(server)
    assert steady.handle.poll() is not None, pid           # děti hlídač ukončil
    assert (tmp_path / "protokoly" / "stale.log").exists()
    assert sprava.stop(server, out=notes.append) is False  # podruhé už nic neběží
    # hlídač si píše vlastní protokol – pod naplánovanou úlohou není okno, kde by to bylo vidět
    log = (tmp_path / "protokoly" / "hlidac.log").read_text(encoding="utf-8")
    assert "hlídač spuštěn, verze v1: stale, pada" in log and "pada skončil" in log
    assert log.rstrip().endswith("hlídač zastaven")


def test_hlidac_zalohuje_postgresql_jednou_denne(tmp_path, monkeypatch):
    server = _server(tmp_path, DATABASE_URL="postgres://ftvs:x@127.0.0.1:5432/ftvs")
    server.backups.mkdir(parents=True)
    for day in range(1, 20):                                       # staré denní zálohy
        (server.backups / f"202611{day:02d}-020000-denni.dump").write_text("x")
        (server.backups / f"202611{day:02d}-020000-denni-server.env").write_text("x")
    (server.backups / "20261101-090000-pred-aktualizaci.dump").write_text("x")
    made = []

    def fake(srv, label="zaloha", run=None):
        path = srv.backups / f"20991231-235959-{label}.dump"
        path.write_text("x")
        made.append(label)
        return path

    monkeypatch.setattr(sprava, "backup", fake)
    notes = []
    supervisor = sprava.Supervisor(server, [], "v1", out=notes.append)
    supervisor.daily_backup()
    supervisor.daily_backup()                                      # podruhé týž den nic
    assert made == ["denni"] and any("denní záloha" in note for note in notes)
    daily = sorted(p.name for p in server.backups.glob("*-denni.dump"))
    assert len(daily) == sprava.KEEP_DAILY and daily[-1].startswith("20991231")
    assert len(list(server.backups.glob("*-denni-server.env"))) == sprava.KEEP_DAILY - 1
    assert (server.backups / "20261101-090000-pred-aktualizaci.dump").exists()   # jiné zálohy nechá
    # SQLite zálohuje denní údržba aplikace – hlídač ji nechává
    other = _server(tmp_path / "sqlite")
    made.clear()
    sprava.Supervisor(other, [], "v1", out=notes.append).daily_backup()
    assert made == []


def test_nepovedenou_denni_zalohu_zkusi_hlidac_znovu(tmp_path, monkeypatch):
    server = _server(tmp_path, DATABASE_URL="postgres://ftvs:x@127.0.0.1:5432/ftvs")
    server.backups.mkdir(parents=True)
    attempts = []

    def failing(srv, label="zaloha", run=None):
        attempts.append(label)
        if len(attempts) == 1:
            raise sprava.ServerError("databáze neodpovídá")
        path = srv.backups / f"20991231-235959-{label}.dump"
        path.write_text("x")
        return path

    monkeypatch.setattr(sprava, "backup", failing)
    notes = []
    supervisor = sprava.Supervisor(server, [], "v1", out=notes.append)
    supervisor.daily_backup()
    assert attempts == ["denni"] and "nepovedla" in notes[-1] and "databáze neodpovídá" in notes[-1]
    supervisor.daily_backup()                                      # hned znovu ne – až za hodinu
    assert attempts == ["denni"]
    supervisor._backup_retry = 0.0                                 # hodina uplynula
    supervisor.daily_backup()
    assert attempts == ["denni", "denni"] and "denní záloha: " in notes[-1]
    supervisor.daily_backup()                                      # povedená se ten den neopakuje
    assert len(attempts) == 2


def test_denni_zaloha_hlidace_nikdy_neshodi_a_nezdrzi(tmp_path, monkeypatch):
    """Záloha běží ve vlastním vlákně; ať selže čímkoli, hlídač procesů běží dál."""
    import threading

    server = _server(tmp_path, DATABASE_URL="postgres://ftvs:x@127.0.0.1:5432/ftvs")
    server.backups.mkdir(parents=True)
    gate, calls = threading.Event(), []

    def slow_and_broken(srv, label="zaloha", run=None):
        calls.append(label)
        gate.wait(5)                                              # záloha trvá…
        raise PermissionError("do složky zalohy nejde zapisovat")  # …a selže nečekaně

    monkeypatch.setattr(sprava, "backup", slow_and_broken)
    notes = []
    supervisor = sprava.Supervisor(server, [], "v1", out=notes.append)
    supervisor.backup_in_background()                             # nečeká na dokončení
    thread = supervisor._backup_thread
    assert thread is not None and thread.is_alive() and thread.daemon
    supervisor.backup_in_background()                             # druhá se vedle první nespustí
    assert supervisor._backup_thread is thread
    gate.set()
    thread.join(5)
    assert not thread.is_alive() and calls == ["denni"]
    assert "nepovedla" in notes[-1] and "nejde zapisovat" in notes[-1]
    supervisor.backup_in_background()                             # další pokus až za hodinu
    assert supervisor._backup_thread is thread and calls == ["denni"]
    # celý hlídač s takovou zálohou doběhne v klidu
    supervisor = sprava.Supervisor(server, [], "v1", out=notes.append)
    supervisor.run(poll=0.05, max_seconds=0.3)
    assert calls == ["denni", "denni"]


def test_nedokoncena_zaloha_postgresql_se_za_zalohu_nepocita(tmp_path, monkeypatch):
    server = _server(tmp_path, DATABASE_URL="postgres://ftvs:x@127.0.0.1:5432/ftvs")
    monkeypatch.setattr(sprava, "pg_tool", lambda srv, name: name)
    seen = []

    class Done:
        def __init__(self, code, stderr=""):
            self.returncode, self.stderr = code, stderr

    def dump(command, **kwargs):
        target = Path(command[command.index("-f") + 1])
        seen.append(target.name)
        target.write_text("záloha")
        return Done(0)

    saved = sprava.backup(server, "denni", run=dump)
    assert saved.suffix == ".dump" and saved.read_text() == "záloha"
    assert seen[0].endswith(".dump.cast") and not list(server.backups.glob("*.cast"))

    def broken(command, **kwargs):
        Path(command[command.index("-f") + 1]).write_text("půlka")
        return Done(1, "connection refused")

    with pytest.raises(sprava.ServerError, match="connection refused"):
        sprava.backup(server, "denni", run=broken)
    assert len(list(server.backups.glob("*.dump"))) == 1          # jen ta povedená
    assert not list(server.backups.glob("*.cast"))


# --- balíček verze --------------------------------------------------------------------------

def _repo(tmp_path, name="repo", extra=None) -> Path:
    root = tmp_path / name
    (root / "server").mkdir(parents=True)
    (root / "requirements").mkdir()
    (root / "manage.py").write_text("print('manage')\n")
    (root / "server" / "sprava.py").write_text("print('sprava')\n")
    (root / "requirements" / "server.txt").write_text("")
    (root / "tajne.sqlite3").write_text("data")
    (root / ".gitignore").write_text("*.sqlite3\n")
    for path, text in (extra or {}).items():
        (root / path).write_text(text)
    for command in (["init", "-q"], ["add", "-A"],
                    ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "verze"]):
        subprocess.run(["git", *command], cwd=root, check=True)
    return root


def test_balicek_nese_ulozenou_verzi_a_kontrolni_soucty(tmp_path):
    root = _repo(tmp_path)
    (root / "manage.py").write_text("print('rozpracováno')\n")       # neuložená úprava
    notes = []
    package = balicek.build(tmp_path / "ven", root=root, wheels=False, out=notes.append)
    assert package.name.startswith("ftvs-verze-") and package.suffix == ".zip"
    assert any("neuložené úpravy" in note for note in notes)
    manifest = sprava.read_manifest(package)
    assert manifest["format"] == "ftvs-verze/1" and manifest["kola"] is False
    assert package.name == f"ftvs-verze-{manifest['oznaceni']}.zip"
    with zipfile.ZipFile(package) as archive:
        names = set(archive.namelist())
        assert {"verze.json", "soubory.sha256", "kod/manage.py", "kod/server/sprava.py"} <= names
        assert "kod/tajne.sqlite3" not in names                    # co není v gitu, do balíčku nejde
        assert archive.read("kod/manage.py") == b"print('manage')\n"   # uložená verze, ne rozpracovaná
    server = sprava.Server(tmp_path / "srv")
    target = sprava.unpack(package, server, manifest)
    assert (target / "manage.py").read_text() == "print('manage')\n"
    assert (target / "verze.json").exists() and not (target / ".hotovo").exists()


def test_poskozeny_nebo_cizi_balicek_se_nenacte(tmp_path):
    root = _repo(tmp_path)
    package = balicek.build(tmp_path / "ven", root=root, wheels=False, out=lambda *_: None)
    manifest = sprava.read_manifest(package)
    broken = tmp_path / "poskozeny.zip"
    with zipfile.ZipFile(package) as source, zipfile.ZipFile(broken, "w") as target:
        for item in source.infolist():
            data = source.read(item.filename)
            target.writestr(item, b"print('podvrh')\n" if item.filename == "kod/manage.py" else data)
    with pytest.raises(sprava.ServerError, match="poškozený"):
        sprava.unpack(broken, sprava.Server(tmp_path / "srv1"), manifest)
    escaping = tmp_path / "ven.zip"
    with zipfile.ZipFile(escaping, "w") as target:
        target.writestr("verze.json", json.dumps(manifest))
        target.writestr("soubory.sha256", "0" * 64 + "  kod/../../mimo.txt\n")
        target.writestr("kod/../../mimo.txt", "x")
    with pytest.raises(sprava.ServerError, match="nečekanou cestu"):
        sprava.unpack(escaping, sprava.Server(tmp_path / "srv2"), manifest)
    assert not (tmp_path / "mimo.txt").exists()
    other = tmp_path / "jiny.zip"
    with zipfile.ZipFile(other, "w") as target:
        target.writestr("neco.txt", "x")
    with pytest.raises(sprava.ServerError, match="není balíček"):
        sprava.read_manifest(other)
    with pytest.raises(sprava.ServerError):
        sprava.read_manifest(tmp_path / "neexistuje.zip")


# --- aktualizace a návrat ------------------------------------------------------------------

class Runner:
    """Místo pipu a manage.py: zapisuje, co se spouštělo, a umí nechat zvolený krok selhat."""

    def __init__(self, fail: str = "", change_db=None):
        self.calls, self.fail, self.change_db = [], fail, change_db

    def __call__(self, argv, **kwargs):
        text = " ".join(map(str, argv))
        self.calls.append(text)
        if "migrate" in text and self.change_db:
            self.change_db()
        return subprocess.CompletedProcess(argv, 1 if self.fail and self.fail in text else 0, "", "")


def _installed(tmp_path):
    """Server s jednou běžící verzí a databází SQLite s jedním řádkem."""
    root = _repo(tmp_path, "v1")
    first = balicek.build(tmp_path / "ven", root=root, wheels=False, out=lambda *_: None)
    server = sprava.Server(tmp_path / "srv")
    server.data.mkdir(parents=True)
    database = server.data / "db.sqlite3"
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE zaznam (text TEXT)")
        conn.execute("INSERT INTO zaznam VALUES ('před aktualizací')")
    server.env_file.write_text(f"DATABASE_URL=sqlite:///{database.as_posix()}\n", encoding="utf-8")
    runner = Runner()
    version = sprava.update(server, first, online=True, run=runner, starter=lambda s: None,
                            check=lambda s: True, out=lambda *_: None)
    second_root = _repo(tmp_path, "v2", extra={"nove.txt": "nová verze\n"})
    time.sleep(1.1)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                    "--allow-empty", "-m", "druhá"], cwd=second_root, check=True)
    second = balicek.build(tmp_path / "ven", root=second_root, wheels=False, out=lambda *_: None)
    return server, version, second, database


def _rows(database):
    with sqlite3.connect(database) as conn:
        return [row[0] for row in conn.execute("SELECT text FROM zaznam")]


def test_aktualizace_prepne_verzi_a_starou_necha(tmp_path):
    server, first, second, database = _installed(tmp_path)
    assert server.current() == first and server.previous() == ""
    runner, notes = Runner(), []
    version = sprava.update(server, second, online=True, run=runner, starter=lambda s: None,
                            check=lambda s: True, out=notes.append)
    assert version != first and server.current() == version and server.previous() == first
    assert (server.code(version) / "nove.txt").exists() and (server.code(first) / "manage.py").exists()
    steps = [c for c in runner.calls if "manage.py" in c]
    assert [s.split("manage.py ")[1].split()[0] for s in steps] == [
        "check", "zajisti_klic", "migrate", "seed_catalog", "nacist_navrhy_karet", "nacist_clanky",
        "seed_roles", "prepocitat_odvozene", "collectstatic"]
    assert all(str(server.code(version)) in s for s in steps)       # kroky běží z NOVÉ verze
    # server předtím stál: hlášení neříká „běží“, ale že je verze připravená a jak ji spustit
    assert f"verze {version} je připravená" in notes[-1] and "spustit-server.bat" in notes[-1]
    backups = sorted(p.name for p in server.backups.iterdir())
    assert any(name.endswith("pred-aktualizaci.sqlite3") for name in backups)
    assert any(name.endswith("pred-aktualizaci-server.env") for name in backups)
    launcher = (server.root / "aktualizovat-server.bat").read_bytes()
    assert launcher.isascii() and b"\n" not in launcher.replace(b"\r\n", b"")
    assert b'cd /d "%~dp0"' in launcher and b"set /p VERZE=<aktualni.txt" in launcher
    # stejný balíček podruhé nic nedělá
    again = Runner()
    sprava.update(server, second, run=again, starter=lambda s: None, check=lambda s: True,
                  out=notes.append)
    assert again.calls == [] and any("už na serveru běží" in note for note in notes)


def test_nepovedena_aktualizace_vrati_verzi_i_databazi(tmp_path):
    server, first, second, database = _installed(tmp_path)

    def spoil():
        with sqlite3.connect(database) as conn:
            conn.execute("INSERT INTO zaznam VALUES ('půlka nové verze')")

    for runner, check in ((Runner(fail="seed_catalog", change_db=spoil), lambda s: True),
                          (Runner(change_db=spoil), lambda s: False)):
        started = []
        # druhý průchod: kroky projdou, ale nová verze se „nerozběhne“ (kontrola selže)
        (server.logs).mkdir(exist_ok=True)
        with pytest.raises(sprava.ServerError, match="běží dál verze"):
            sprava.update(server, second, online=True, run=runner, starter=started.append,
                          check=check, stopper=lambda s, out=None: True, out=lambda *_: None)
        assert server.current() == first
        assert started and started[-1] is server                    # stará verze zase běží
        assert server.versions() == [first]                         # nepovedená po sobě nic nenechá
        assert _rows(database) == ["před aktualizací"]              # databáze je zpět ze zálohy
        assert (server.code(first) / "manage.py").exists()


def test_navrat_k_predchozi_verzi(tmp_path):
    server, first, second, database = _installed(tmp_path)
    version = sprava.update(server, second, online=True, run=Runner(), starter=lambda s: None,
                            check=lambda s: True, out=lambda *_: None)
    notes = []
    assert sprava.rollback(server, starter=lambda s: None, check=lambda s: True,
                           out=notes.append) == first
    assert server.current() == first and server.previous() == version
    assert any("Databáze zůstala" in note for note in notes)
    lonely = sprava.Server(tmp_path / "prazdny")
    lonely.root.mkdir()
    with pytest.raises(sprava.ServerError, match="Předchozí verze"):
        sprava.rollback(lonely)


def test_bez_knihoven_v_balicku_jen_se_svolenim(tmp_path):
    root = _repo(tmp_path)
    package = balicek.build(tmp_path / "ven", root=root, wheels=False, out=lambda *_: None)
    server = sprava.Server(tmp_path / "srv")
    server.data.mkdir(parents=True)
    server.env_file.write_text("DATABASE_URL=sqlite:///" + (server.data / "db.sqlite3").as_posix() + "\n")
    with pytest.raises(sprava.ServerError, match="nenese knihovny"):
        sprava.update(server, package, run=Runner(), starter=lambda s: None,
                      check=lambda s: True, out=lambda *_: None)
    assert server.current() == ""


def test_stare_verze_se_uklizeji(tmp_path):
    server = sprava.Server(tmp_path)
    for index in range(1, 7):
        folder = server.code(f"2026010{index}-0000-abcdef{index}")
        folder.mkdir(parents=True)
        (folder / ".hotovo").write_text("x")
    versions = server.versions()
    (server.root / "aktualni.txt").write_text(versions[-1])
    (server.root / "predchozi.txt").write_text(versions[0])        # i hodně stará předchozí zůstane
    removed = sprava.cleanup(server)
    assert removed == versions[1:3]
    assert server.versions() == [versions[0], *versions[3:]]


# --- zkouška dvou vchodů a databáze --------------------------------------------------------

def test_zkouska_pusti_vnitrni_i_vnejsi_vchod():
    (inner_label, inner, inner_env), (outer_label, outer, outer_env) = zkouska.commands("127.0.0.1")
    assert inner[-1] == "127.0.0.1:8000" and outer[-1] == "127.0.0.1:8001"
    assert "runserver" in inner and "--noreload" in inner
    assert inner_env["OUTER_ENTRANCE"] == "False" and inner_env["OUTER_URL"] == "http://localhost:8001"
    assert outer_env["OUTER_ENTRANCE"] == "True" and outer_env["DJANGO_DEBUG"] == "False"


def test_vypis_s_neznamym_znakem_program_neshodi(tmp_path, monkeypatch):
    """Okno nebo soubor ve starém kódování (cp1250) neumí třeba šipku – výpis ji nahradí."""
    import io

    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1250"))
    with pytest.raises(UnicodeEncodeError):
        print("Můj účet → Kód z telefonu")
    for module in (sprava, zkouska, balicek, web):
        module._safe_output()
    print("Můj účet → Kód z telefonu")
    sys.stdout.flush()
    assert raw.getvalue().decode("cp1250").strip().endswith("Můj účet ? Kód z telefonu")
    monkeypatch.setattr(sys, "stdout", None)                       # bez okna: nic se nestane
    sprava._safe_output()

    # hlášení hlídače: i když výpis selže, hlídač běží dál a protokol řádek dostane
    def broken(text):
        raise UnicodeEncodeError("cp1250", text, 0, 1, "znak nejde zapsat")

    supervisor = sprava.Supervisor(sprava.Server(tmp_path), [], "v1", out=broken)
    supervisor.say("záloha → hotovo")
    assert "záloha → hotovo" in (tmp_path / "protokoly" / "hlidac.log").read_text(encoding="utf-8")


def test_zkouska_pozna_obsazenou_adresu(monkeypatch, capsys):
    """Běžící aplikace ze spustit.bat drží adresu 8000 – zkouška to řekne a nic nespustí."""
    import socket

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        assert zkouska.busy(port)
    assert not zkouska.busy(port)                                # po zavření je adresa volná
    started = []
    monkeypatch.setattr(zkouska, "busy", lambda port, host="127.0.0.1": port == zkouska.INNER)
    monkeypatch.setattr(zkouska.subprocess, "Popen", lambda *a, **k: started.append(a))
    assert zkouska.main(["--bez-prohlizece"]) == zkouska.BUSY
    out = capsys.readouterr().out
    assert "http://localhost:8000 je obsazená" in out and "spustit.bat" in out
    assert "8001" not in out and started == []


def test_prikazy_pro_zalozeni_databaze():
    from server import databaze

    first = [s.as_string(None) for s in databaze.statements("heslo'1", "heslo2", set(), False)]
    assert first[0].startswith('CREATE ROLE "ftvs" LOGIN NOSUPERUSER')
    assert "'heslo''1'" in first[0]                              # heslo jde do příkazu bezpečně
    assert first[1].startswith('CREATE ROLE "ftvs_vnejsi"') and "NOINHERIT" in first[1]
    assert first[2] == """CREATE DATABASE "ftvs" OWNER "ftvs" ENCODING 'UTF8'"""
    again = [s.as_string(None) for s in databaze.statements("a", "b", {"ftvs", "ftvs_vnejsi"}, True)]
    assert again[0].startswith('ALTER ROLE "ftvs"') and len(again) == 3
    assert not any("CREATE DATABASE" in s for s in again)
