"""
Oprava knihoven při aktualizaci na PythonAnywhere (deploy/knihovny.py). Instalace přerušená plným
diskem nechala vedle sebe Django 5.1 a údaje o 5.2: pip tvrdil, že je vše v pořádku, a úprava
databáze spadla. Poškozená knihovna se musí poznat, nahradit, a když to nejde, vrátit.
"""

import importlib.util
import marshal
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("knihovny", ROOT / "deploy" / "knihovny.py")
knihovny = importlib.util.module_from_spec(spec)
spec.loader.exec_module(knihovny)


def _info(site, name, version, rows, *, parts=("METADATA", "RECORD")):
    info = site / f"{name}-{version}.dist-info"
    info.mkdir()
    if "METADATA" in parts:
        (info / "METADATA").write_text(f"Name: {name}\nVersion: {version}\n")
    if "RECORD" in parts:
        lines = [f"{path},sha256=x,{size}" for path, size in rows]
        lines += [f"{info.name}/METADATA,,", f"{info.name}/RECORD,,", "../../../bin/x,sha256=x,9"]
        (info / "RECORD").write_text("\n".join(lines) + "\n")
    return info


def _package(site, name, version, files):
    """Knihovna tak, jak ji nainstaluje pip: soubory a údaje s jejich velikostí."""
    for path, text in files.items():
        (site / path).parent.mkdir(parents=True, exist_ok=True)
        (site / path).write_text(text)
    return _info(site, name, version, [(p, len(t.encode())) for p, t in files.items()])


OLD = {"django/__init__.py": "VERSION = (5, 1)", "django/db/migrations.py": "stare operace"}
NEW = {"django/__init__.py": "VERSION = (5, 2)", "django/db/migrations.py": "nove operace i AlterConstraint"}


@pytest.fixture
def site(tmp_path):
    _package(tmp_path, "asgiref", "3.8", {"asgiref/sync.py": "sync"})
    _package(tmp_path, "pip", "24.0", {"pip/__init__.py": "pip"})
    return tmp_path


@pytest.fixture
def napul(site):
    """Stav z účtu: běží 5.1, ale vedle jsou údaje i o 5.2 a odložená složka po pipu."""
    _package(site, "Django", "5.1.15", OLD)
    _info(site, "django", "5.2.20", [(p, len(t)) for p, t in NEW.items()])
    (site / "~jango").mkdir()
    return site


def _tree(site):
    return {p.relative_to(site).as_posix(): p.read_text() for p in site.rglob("*") if p.is_file()}


def test_zdrave_prostredi_se_nemeni(site):
    _package(site, "Django", "5.2.20", NEW)
    before, calls = _tree(site), []
    assert knihovny.damage(site) == {}
    assert knihovny.install(site, "pozadavky.txt", pip=lambda r: calls.append(r) or 0) == 0
    assert _tree(site) == before and calls == ["pozadavky.txt"]


def test_dve_verze_vedle_sebe_se_nahradi(napul, capsys):
    assert knihovny.damage(napul) == {"django": "dvě verze vedle sebe"}

    def pip(requirements):
        # pip vidí prostředí bez Djanga – teprve teď ho opravdu nainstaluje
        assert not (napul / "django").exists() and not list(napul.glob("[Dd]jango-*"))
        _package(napul, "django", "5.2.20", NEW)
        return 0
    assert knihovny.install(napul, "x", pip=pip) == 0
    assert (napul / "django/__init__.py").read_text() == NEW["django/__init__.py"]
    assert [p.name for p in napul.glob("[Dd]jango-*")] == ["django-5.2.20.dist-info"]
    assert not list(napul.glob("~*")) and (napul / "asgiref/sync.py").exists()
    assert "Knihovna django je poškozená" in capsys.readouterr().out


@pytest.mark.parametrize("code", [knihovny.FAILED, knihovny.NO_SPACE])
def test_kdyz_instalace_nejde_vrati_se_puvodni(napul, code):
    before = _tree(napul)

    def pip(requirements):
        (napul / "django").mkdir()                       # nová verze se rozbalila jen zčásti
        (napul / "django/__init__.py").write_text("VER")
        _info(napul, "django", "5.2.21", [], parts=("METADATA",))
        return code
    assert knihovny.install(napul, "x", pip=pip) == code
    assert _tree(napul) == before                         # aplikace běží dál jako předtím
    assert not (napul / knihovny.ASIDE).exists()


def test_nedopsana_instalace_neni_uspech(napul):
    """pip nic nenahlásil, ale soubor je useknutý (plný disk): nedostatek místa, ne „hotovo“."""
    before = _tree(napul)

    def pip(requirements):
        _package(napul, "django", "5.2.20", NEW)
        (napul / "django/db/migrations.py").write_text("nove op")
        return 0
    assert knihovny.install(napul, "x", pip=pip) == knihovny.NO_SPACE
    assert _tree(napul) == before


def test_preruseny_beh_se_nejdriv_uvede_do_puvodniho_stavu(napul):
    before = _tree(napul)
    knihovny.put_aside(napul, {"django"})
    assert not (napul / "django").exists()

    def pip(requirements):
        _info(napul, "django", "5.2.21", [], parts=("METADATA",))
        return knihovny.FAILED
    assert knihovny.install(napul, "x", pip=pip) == knihovny.FAILED
    assert _tree(napul) == before


def test_co_je_poskozene(site):
    info = _package(site, "Django", "5.2.20", NEW)
    (site / "django/db/migrations.py").write_text("jina delka")
    assert knihovny.damage(site) == {"django": "nesedí soubor django/db/migrations.py"}
    (site / "django/db/migrations.py").unlink()
    assert knihovny.damage(site) == {"django": "nesedí soubor django/db/migrations.py"}
    (info / "RECORD").unlink()
    assert knihovny.damage(site) == {"django": "chybí údaje o knihovně"}
    # nástroje prostředí se neposuzují – bez nich by nebylo čím opravovat
    (site / "pip/__init__.py").write_text("pip s jinou delkou")
    assert "pip" not in knihovny.damage(site)


def test_spolecnou_slozku_zdrave_knihovny_neodlozi(site):
    _package(site, "a_jedna", "1.0", {"spolecne/a.py": "a"})
    _package(site, "b_dva", "1.0", {"spolecne/b.py": "b"})
    (site / "spolecne/a.py").write_text("poskozene")
    assert set(knihovny.damage(site)) == {"a-jedna"}
    names = [p.name for p in knihovny.belongings(site, {"a-jedna"})]
    assert names == ["a_jedna-1.0.dist-info"]


def test_useknute_prelozene_soubory(site):
    cache = site / "asgiref/__pycache__"
    cache.mkdir()
    code = importlib.util.MAGIC_NUMBER + bytes(12) + marshal.dumps(compile("a = 1", "a", "exec"))
    (cache / "dobry.pyc").write_bytes(code)
    (cache / "useknuty.pyc").write_bytes(code[:-9])
    (cache / "prazdny.pyc").write_bytes(b"")
    (cache / "jiny.pyc").write_bytes(b"\x00\x01\x02\x03" + bytes(30))
    assert knihovny.clean_bytecode(site) == 2
    assert sorted(p.name for p in cache.iterdir()) == ["dobry.pyc", "jiny.pyc"]


@pytest.mark.parametrize("code, text, expected", [
    (0, "", 0), (1, "OSError: [Errno 122] Disk quota exceeded", 3),
    (1, "[Errno 28] No space left on device", 3), (1, "ERROR: No matching distribution found", 1)])
def test_pip_rozlisi_plny_disk_od_jine_chyby(monkeypatch, capsys, code, text, expected):
    """Zálohy se kvůli místu mažou jen tehdy, když opravdu nestačí místo, ne kvůli internetu."""
    asked = []
    monkeypatch.setattr(knihovny.subprocess, "run", lambda cmd, **kw: asked.append(cmd) or
                        subprocess.CompletedProcess(cmd, code, stderr=text))
    assert knihovny.pip_install("requirements/demo.txt") == expected
    assert asked[0][-2:] == ["-r", "requirements/demo.txt"] and "--no-cache-dir" in asked[0]
    assert capsys.readouterr().err.strip() == text


def test_skript_uvolnuje_misto_jen_pri_plnem_disku():
    script = (ROOT / "deploy" / "pa-update.sh").read_text(encoding="utf-8")
    part = script[script.index("local KOD=0"):script.index("knihovny se nepodařilo")]
    assert '[ "$KOD" = 3 ]' in part and part.count("deploy/knihovny.py") == 2
    assert part.index('"$KOD" = 3') < part.index("apps.core.misto")
