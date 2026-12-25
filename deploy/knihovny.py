"""
Knihovny ve virtuálním prostředí: kontrola, instalace a oprava (deploy/pa-update.sh).

    python deploy/knihovny.py requirements/demo.txt

Když při instalaci dojde místo na disku, zůstane knihovna napůl: vedle sebe údaje staré i nové
verze, soubory jedné a údaje druhé, nebo useknuté přeložené soubory. pip pak podle údajů tvrdí
„už je nainstalováno“, ale běží stará verze a aplikace skončí nesrozumitelnou chybou. Skript
proto porovná seznam souborů knihovny (RECORD) s tím, co na disku opravdu je. Poškozené knihovny
odloží, nechá je nainstalovat znovu, a když se to nepovede (plný disk, internet), vrátí je zpátky.
Končí kódem 0 = v pořádku, 3 = nestačí místo na disku, 1 = jiná chyba.

Jen standardní knihovna Pythonu: běží i tehdy, když Django nejde spustit.
"""

import csv
import importlib.util
import marshal
import re
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

SKIP = {"pip", "setuptools", "wheel"}       # nástroje prostředí, bez nich by nebylo čím opravovat
ASIDE = "~oprava"                           # složky od vlnovky Python ani pip nepoužívají
OK, FAILED, NO_SPACE = 0, 1, 3
NO_SPACE_ERRORS = ("Errno 122", "Errno 28", "Disk quota exceeded", "No space left")


def package(info: Path) -> str:
    """„Django-5.1.15.dist-info“ → „django“."""
    return re.sub(r"[-_.]+", "-", info.name[:-len(".dist-info")].partition("-")[0]).lower()


def record(info: Path) -> list[tuple[str, int | None]]:
    """Soubory knihovny a jejich velikost podle RECORD; přeložené soubory velikost nemají."""
    try:
        with open(info / "RECORD", encoding="utf-8", newline="") as f:
            return [(row[0], int(row[2]) if len(row) > 2 and row[2] else None)
                    for row in csv.reader(f) if row]
    except (OSError, ValueError):
        return []


def damage(site: Path) -> dict[str, str]:
    """{knihovna: co je na ní špatně}."""
    infos: dict[str, list[Path]] = {}
    for info in sorted(site.glob("*.dist-info")):
        infos.setdefault(package(info), []).append(info)
    out = {}
    for name, found in infos.items():
        if name in SKIP:
            continue
        if len(found) > 1:
            out[name] = "dvě verze vedle sebe"
            continue
        rows = record(found[0])
        if not rows or not (found[0] / "METADATA").is_file():
            out[name] = "chybí údaje o knihovně"
            continue
        for path, size in rows:
            if size is None or path.startswith(".."):
                continue
            try:
                real = (site / path).stat().st_size
            except OSError:
                real = None
            if real != size:
                out[name] = f"nesedí soubor {path}"
                break
    return out


def belongings(site: Path, names) -> list[Path]:
    """Složky, soubory a údaje knihoven; co používá i zdravá knihovna, mezi nimi není."""
    owners: dict[str, set] = {}
    for info in site.glob("*.dist-info"):
        own = {Path(path).parts[0] for path, _ in record(info) if not path.startswith("..")}
        for top in own or {package(info).replace("-", "_"), info.name}:
            owners.setdefault(top, set()).add(package(info))
    tops = {top for top, who in owners.items() if who <= set(names)}
    tops |= {info.name for info in site.glob("*.dist-info") if package(info) in names}
    return [site / top for top in sorted(tops) if (site / top).exists()]


def _delete(path: Path) -> None:
    shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)


def put_aside(site: Path, names) -> None:
    """Odloží knihovny; přeložené soubory rovnou smaže (udělají místo a vytvoří se znovu)."""
    (site / ASIDE).mkdir(exist_ok=True)
    for path in belongings(site, names):
        for cache in list(path.rglob("__pycache__")):
            shutil.rmtree(cache)
        path.rename(site / ASIDE / path.name)


def put_back(site: Path, names=()) -> None:
    """Vrátí odložené; co po nepovedené instalaci zůstalo z nové verze, smaže."""
    if not (site / ASIDE).is_dir():
        return
    for info in list(site.glob("*.dist-info")):
        if package(info) in names:
            _delete(info)
    for path in list((site / ASIDE).iterdir()):
        _delete(site / path.name)
        path.rename(site / path.name)
    _delete(site / ASIDE)


def clean_bytecode(site: Path) -> int:
    """Useknuté přeložené soubory („marshal data too short“); Python si je vytvoří znovu."""
    bad = 0
    for path in site.rglob("*.pyc"):
        try:
            data = path.read_bytes()
            if len(data) < 16:
                raise EOFError
            if data[:4] == importlib.util.MAGIC_NUMBER:     # jinou verzi Pythonu nepoužije
                marshal.loads(data[16:])
        except (EOFError, ValueError, TypeError):
            path.unlink(missing_ok=True)
            bad += 1
        except OSError:
            continue
    return bad


def pip_install(requirements: str) -> int:
    # --no-compile: přeloží se jen to, co se opravdu použije, a ušetří se desítky MB
    done = subprocess.run([sys.executable, "-m", "pip", "install", "--no-cache-dir",
                           "--no-compile", "--quiet", "--disable-pip-version-check",
                           "-r", requirements], check=False, stderr=subprocess.PIPE,
                          encoding="utf-8", errors="replace")
    if done.returncode == 0:
        return OK
    print(done.stderr.strip(), file=sys.stderr, flush=True)
    return NO_SPACE if any(e in done.stderr for e in NO_SPACE_ERRORS) else FAILED


def install(site: Path, requirements: str, *, pip=pip_install) -> int:
    """Doinstaluje knihovny a poškozené nahradí."""
    put_back(site)                          # minulý běh někdo přerušil uprostřed opravy
    if bad := clean_bytecode(site):
        print(f"Smazáno useknutých přeložených souborů: {bad}.", flush=True)
    broken = damage(site)
    for name, what in broken.items():
        print(f"Knihovna {name} je poškozená ({what}), instaluji ji znovu.", flush=True)
    if broken:
        put_aside(site, broken)
    result = pip(requirements)
    if result == OK and (left := damage(site)):
        print("Po instalaci nesedí: " + ", ".join(f"{n} ({w})" for n, w in left.items()) + ".",
              flush=True)
        result = NO_SPACE                   # pip nic nenahlásil a soubory chybí = nedopsané
    if result != OK:
        put_back(site, broken)
        return result
    for rest in site.glob("~*"):            # odložené a zbytky přerušených instalací
        _delete(rest)
    return OK


def main(argv) -> int:
    if sys.prefix == sys.base_prefix:
        print("Knihovny se instalují jen do virtuálního prostředí.")
        return FAILED
    return install(Path(sysconfig.get_paths()["purelib"]), argv[0])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
