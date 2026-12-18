"""
Čtení PDF článků Doclingem na serveru (docs/server.md): balíček ftvs-cteni-pdf s knihovnami
a modely se na serveru přetáhne na zapnout-cteni-pdf.bat – rozbalí se do cteni-pdf/,
nainstaluje do běžící verze bez internetu, vyzkouší a teprve pak zapne. Aktualizace a návrat
ho do verze doinstalují samy; když se to nepovede, aktualizace pokračuje a čte se jednoduše.
Pip a manage.py tu nahrazuje záznamník – nic se doopravdy neinstaluje.
"""

import json
import sqlite3
import subprocess
import time
import zipfile
from pathlib import Path

import pytest

from server import balicek, sprava
from tests import test_server_sprava as servers

READER_REQ = {"requirements/docling.txt": "docling>=2.159,<3\n"}


class Recorder:
    """Místo pipu a manage.py: zapíše příkaz i prostředí, zvolený krok nechá selhat."""

    def __init__(self, fail: str = ""):
        self.calls, self.envs, self.fail = [], [], fail

    def __call__(self, argv, **kwargs):
        text = " ".join(map(str, argv))
        self.calls.append(text)
        self.envs.append(kwargs.get("env") or {})
        return subprocess.CompletedProcess(argv, 1 if self.fail and self.fail in text else 0,
                                           "", "")

    def with_text(self, part: str) -> list[str]:
        return [call for call in self.calls if part in call]


def _models(tmp_path) -> Path:
    models = tmp_path / "docling-modely"
    (models / "layout").mkdir(parents=True)
    (models / "layout" / "model.safetensors").write_bytes(b"vahy-rozvrzeni" * 100)
    (models / "tableformer").mkdir()
    (models / "tableformer" / "config.json").write_text('{"model": "tableformer"}')
    (models / balicek.MODELS_MARKER).write_text("modely\n")
    return models


def _wheels(target, root, out):
    names = ["docling-2.159.1-py3-none-any.whl", "torch-2.9.1-cp311-cp311-win_amd64.whl"]
    for name in names:
        (target / name).write_bytes(name.encode() * 50)
    return [target / name for name in names]


def _reader_package(tmp_path, name="ven") -> Path:
    return balicek.build_reader(tmp_path / name, root=tmp_path, models=_models(tmp_path),
                                download=_wheels, out=lambda *_: None)


def _server(tmp_path) -> tuple[sprava.Server, str, Path]:
    """Server s jednou verzí (s requirements/docling.txt) a druhý balíček verze."""
    root = servers._repo(tmp_path, "v1", extra=READER_REQ)
    first = balicek.build(tmp_path / "ven", root=root, wheels=False, out=lambda *_: None)
    server = sprava.Server(tmp_path / "srv")
    server.data.mkdir(parents=True)
    database = server.data / "db.sqlite3"
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE zaznam (text TEXT)")
    server.env_file.write_text(f"DATABASE_URL=sqlite:///{database.as_posix()}\n", encoding="utf-8")
    version = sprava.update(server, first, online=True, run=Recorder(), starter=lambda s: None,
                            check=lambda s: True, out=lambda *_: None)
    second_root = servers._repo(tmp_path, "v2", extra={**READER_REQ, "nove.txt": "nová\n"})
    time.sleep(1.1)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                    "--allow-empty", "-m", "druhá"], cwd=second_root, check=True)
    second = balicek.build(tmp_path / "ven", root=second_root, wheels=False, out=lambda *_: None)
    return server, version, second


def test_balicek_nese_kola_a_modely(tmp_path):
    package = _reader_package(tmp_path)
    assert package.name.startswith("ftvs-cteni-pdf-") and package.suffix == ".zip"
    manifest = sprava.read_reader_manifest(package)
    assert manifest["format"] == "ftvs-cteni-pdf/1" and manifest["souboru"] == 5
    with zipfile.ZipFile(package) as archive:
        names = set(archive.namelist())
        assert {"cteni-pdf.json", "soubory.sha256", "modely/.stazeno",
                "kola/docling-2.159.1-py3-none-any.whl", "modely/layout/model.safetensors",
                "modely/tableformer/config.json"} <= names
        assert all(item.compress_type == zipfile.ZIP_STORED for item in archive.infolist())
    # modely nejsou stažené → poradí, co spustit
    (tmp_path / "prazdne").mkdir()
    with pytest.raises(balicek.PackageError, match="zapnout-cteni-pdf.bat"):
        balicek.build_reader(tmp_path / "ven", root=tmp_path, models=tmp_path / "prazdne",
                             download=_wheels, out=lambda *_: None)
    # kde jsou modely: DOCLING_DIR z .env, jinak docling-modely/ vedle aplikace
    assert balicek.models_dir(tmp_path) == tmp_path / "docling-modely"
    (tmp_path / ".env").write_text('LLM_ENABLED=1\nDOCLING_DIR="D:\\modely"\n', encoding="utf-8")
    assert balicek.models_dir(tmp_path) == Path("D:\\modely")


def test_zapnuti_na_serveru_nainstaluje_vyzkousi_a_zapne(tmp_path):
    server, version, _ = _server(tmp_path)
    package = _reader_package(tmp_path)
    runner, started, notes = Recorder(), [], []
    sprava.enable_reader(server, package, run=runner, starter=started.append,
                         check=lambda s: True, stopper=lambda s, out=None: True, out=notes.append)
    reader = server.reader_dir
    assert (reader / "kola" / "docling-2.159.1-py3-none-any.whl").exists()
    assert (reader / "modely" / "layout" / "model.safetensors").read_bytes().startswith(b"vahy")
    assert (reader / "cteni-pdf.json").exists()
    # Docling do běžící verze z přiložených kol, bez internetu
    pip = runner.with_text("pip install")
    assert len(pip) == 1 and "--no-index" in pip[0] and str(reader / "kola") in pip[0]
    assert str(server.code(version) / "requirements" / "docling.txt") in pip[0]
    assert pip[0].startswith(str(server.python(version)))
    # zkouška čtení s modely ze složky serveru, teprve pak zapnutí v server.env
    trial = runner.calls.index(next(c for c in runner.calls if "pripravit_cteni_pdf" in c))
    assert "--jen-zkouska" in runner.calls[trial]
    env = runner.envs[trial]
    assert env["PDF_READER"] == "docling" and env["DOCLING_DIR"] == str(reader / "modely")
    settings = server.settings()
    assert settings["PDF_READER"] == "docling" and settings["DOCLING_DIR"] == str(reader / "modely")
    assert (server.code(version) / sprava.READER_MARKER).exists()
    assert started == [server] and "Hotovo" in notes[-1]


def test_nepovedene_zapnuti_nic_nezapne(tmp_path):
    server, version, _ = _server(tmp_path)
    package = _reader_package(tmp_path)
    for fail, message in (("pripravit_cteni_pdf", "Zkouška čtení se nepovedla"),
                          ("pip install", "nepodařilo nainstalovat")):
        with pytest.raises(sprava.ServerError, match=message):
            sprava.enable_reader(server, package, run=Recorder(fail), starter=lambda s: None,
                                 check=lambda s: True, stopper=lambda s, out=None: False,
                                 out=lambda *_: None)
        assert "PDF_READER" not in server.settings()
    # nový balíček místo dosavadního: server se nejdřív zastaví a při chybě zase pustí
    events = []
    with pytest.raises(sprava.ServerError):
        sprava.enable_reader(server, package, run=Recorder("pripravit_cteni_pdf"),
                             starter=lambda s: events.append("start"), check=lambda s: True,
                             stopper=lambda s, out=None: events.append("stop") or True,
                             out=lambda *_: None)
    assert events == ["stop", "start"]
    # poškozený, cizí, s cestou ven, pro jiný Python, bez verze na serveru
    broken = tmp_path / "poskozeny.zip"
    with zipfile.ZipFile(package) as source, zipfile.ZipFile(broken, "w") as target:
        for item in source.infolist():
            data = source.read(item.filename)
            target.writestr(item, b"podvrh" if item.filename.endswith("config.json") else data)
    with pytest.raises(sprava.ServerError, match="poškozený"):
        sprava.enable_reader(server, broken, run=Recorder(), starter=lambda s: None,
                             check=lambda s: True, stopper=lambda s, out=None: False,
                             out=lambda *_: None)
    manifest = sprava.read_reader_manifest(package)
    escaping = tmp_path / "ven.zip"
    with zipfile.ZipFile(escaping, "w") as target:
        target.writestr("cteni-pdf.json", json.dumps(manifest))
        target.writestr("soubory.sha256", "0" * 64 + "  modely/../../mimo.txt\n")
        target.writestr("modely/../../mimo.txt", "x")
    with pytest.raises(sprava.ServerError, match="nečekanou cestu"):
        sprava.unpack_reader(escaping, server, manifest)
    assert not (server.root.parent / "mimo.txt").exists()
    with pytest.raises(sprava.ServerError, match="není balíček pro čtení PDF"):
        sprava.read_reader_manifest(tmp_path / "ven" / next(
            p.name for p in (tmp_path / "ven").glob("ftvs-verze-*.zip")))
    other_python = tmp_path / "jiny-python.zip"
    with zipfile.ZipFile(other_python, "w") as target:
        target.writestr("cteni-pdf.json", json.dumps({**manifest, "python": "2.7"}))
    with pytest.raises(sprava.ServerError, match="stejnou verzí Pythonu"):
        sprava.read_reader_manifest(other_python)
    empty = sprava.Server(tmp_path / "prazdny")
    empty.root.mkdir()
    with pytest.raises(sprava.ServerError, match="nejdřív ho nainstalujte"):
        sprava.enable_reader(empty, package, run=Recorder(), out=lambda *_: None)


def test_aktualizace_a_navrat_doinstaluji_docling(tmp_path):
    server, first, second = _server(tmp_path)
    package = _reader_package(tmp_path)
    # bez zapnutého čtení se Docling do nové verze neinstaluje
    plain = Recorder()
    assert sprava.reader_into(server, first, run=plain, out=lambda *_: None) is None
    assert plain.calls == []
    sprava.enable_reader(server, package, run=Recorder(), starter=lambda s: None,
                         check=lambda s: True, stopper=lambda s, out=None: False,
                         out=lambda *_: None)

    runner, notes = Recorder(), []
    version = sprava.update(server, second, online=True, run=runner, starter=lambda s: None,
                            check=lambda s: True, out=notes.append)
    reader_pip = [c for c in runner.with_text("--find-links") if "docling.txt" in c]
    assert len(reader_pip) == 1 and str(server.code(version)) in reader_pip[0]
    assert str(server.reader_dir / "kola") in reader_pip[0]
    assert (server.code(version) / sprava.READER_MARKER).exists()
    again = Recorder()                       # verze, která Docling už má, se znovu neinstaluje
    sprava.reader_into(server, version, run=again, out=lambda *_: None)
    assert again.calls == []
    # Docling se instaluje ještě před zastavením serveru (před zálohou a úpravou databáze)
    assert runner.calls.index(reader_pip[0]) < runner.calls.index(
        next(c for c in runner.calls if "manage.py" in c))
    launcher = (server.root / "zapnout-cteni-pdf.bat").read_bytes()
    assert launcher.isascii() and b"cteni-pdf %*" in launcher and b"\n" not in launcher.replace(
        b"\r\n", b"")

    # návrat: do předchozí verze bez Doclingu se doinstaluje
    (server.code(first) / sprava.READER_MARKER).unlink()
    back = Recorder()
    assert sprava.rollback(server, starter=lambda s: None, check=lambda s: True, run=back,
                           out=lambda *_: None) == first
    assert any(str(server.code(first)) in c and "docling.txt" in c for c in back.calls)

    # čtení vypnuté (PDF_READER=pypdf), balíček na serveru zůstal: do verze se nic neinstaluje
    sprava.set_env_values(server.env_file, {"PDF_READER": "pypdf"})
    (server.code(version) / sprava.READER_MARKER).unlink()
    off = Recorder()
    sprava.reader_into(server, version, run=off, out=lambda *_: None)
    assert off.calls == [] and not (server.code(version) / sprava.READER_MARKER).exists()


def test_nepovedena_instalace_doclingu_aktualizaci_nezastavi(tmp_path):
    server, first, second = _server(tmp_path)
    sprava.enable_reader(server, _reader_package(tmp_path), run=Recorder(),
                         starter=lambda s: None, check=lambda s: True,
                         stopper=lambda s, out=None: False, out=lambda *_: None)
    notes = []
    version = sprava.update(server, second, online=True, run=Recorder("docling.txt"),
                            starter=lambda s: None, check=lambda s: True, out=notes.append)
    assert server.current() == version != first                   # aktualizace doběhla
    assert not (server.code(version) / sprava.READER_MARKER).exists()
    assert any("Upozornění: čtení PDF Doclingem" in note for note in notes)


def test_prikaz_cteni_pdf(tmp_path, monkeypatch):
    server, _, _ = _server(tmp_path)
    calls = []
    monkeypatch.setattr(sprava, "enable_reader", lambda srv, package: calls.append((srv, package)))
    assert sprava.main(["--slozka", str(server.root), "cteni-pdf", '"E:\\ftvs-cteni-pdf.zip"']) == 0
    assert calls[0][0].root == server.root and calls[0][1] == Path("E:\\ftvs-cteni-pdf.zip")


def test_balicek_stahuje_knihovny_doclingu(tmp_path, monkeypatch):
    seen = []

    def fake(target, root, out, requirements=balicek.REQUIREMENTS):
        seen.append(requirements)
        return _wheels(target, root, out)

    monkeypatch.setattr(balicek, "download_wheels", fake)
    balicek.build_reader(tmp_path / "ven", root=tmp_path, models=_models(tmp_path),
                         out=lambda *_: None)
    assert seen == ["requirements/docling.txt"]
