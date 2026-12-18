"""
Balíček verze pro server (docs/server.md). Vzniká na počítači, kde se verze vyzkoušela:

    python server/balicek.py                 do složky Stažené soubory
    python server/balicek.py E:\\             rovnou na flash disk
    python server/balicek.py --bez-knihoven  menší balíček (server pak potřebuje internet)
    python server/balicek.py --cteni-pdf E:\\ balíček pro čtení PDF Doclingem (jednou)

Balíček nese přesně tu verzi, která je v téhle složce uložená (poslední stažená z gitu),
a k ní knihovny – server se tak nepřipojuje ke GitHubu ani pro knihovny na internet.
Na serveru ho načte aktualizovat-server.bat. Uvnitř: verze.json (označení verze),
kod/ (soubory aplikace), kola/ (knihovny) a soubory.sha256 (kontrola, že se nic
cestou nepoškodilo).
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORMAT = "ftvs-verze/1"
REQUIREMENTS = "requirements/server.txt"
# Čtení PDF článků Doclingem na serveru (docs/server.md): knihovny a modely jedním balíčkem,
# na serveru se přetáhne na zapnout-cteni-pdf.bat. Verze ho pak nenesou – doinstaluje se sám.
READER_FORMAT = "ftvs-cteni-pdf/1"
READER_REQUIREMENTS = "requirements/docling.txt"
MODELS_MARKER = ".stazeno"           # modely stažené celé (zapisuje pripravit_cteni_pdf)


class PackageError(Exception):
    pass


def git(*args: str, root: Path = ROOT) -> str:
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                          encoding="utf-8")
    if done.returncode != 0:
        raise PackageError("git " + " ".join(args) + ": " + (done.stderr or "").strip())
    return done.stdout.strip()


def describe(root: Path = ROOT) -> dict:
    """Která verze v téhle složce je: označení podle času a čísla poslední změny v gitu."""
    commit = git("rev-parse", "HEAD", root=root)
    stamp = dt.datetime.fromtimestamp(int(git("log", "-1", "--format=%ct", root=root)))
    return {"format": FORMAT, "oznaceni": f"{stamp:%Y%m%d-%H%M}-{commit[:7]}", "commit": commit,
            "vetev": git("rev-parse", "--abbrev-ref", "HEAD", root=root),
            "vytvoreno": dt.datetime.now().isoformat(timespec="seconds"),
            "python": f"{sys.version_info.major}.{sys.version_info.minor}",
            "platforma": sys.platform}


def code_files(root: Path = ROOT, *, working_tree: bool = False) -> dict[str, bytes]:
    """Soubory verze: přesně to, co je uložené v gitu (HEAD). Rozpracované změny se nepřibalí."""
    if working_tree:        # jen pro zkoušky: i soubory, které ještě nejsou v gitu uložené
        names = git("ls-files", "-co", "--exclude-standard", root=root).splitlines()
        return {name: (root / name).read_bytes() for name in names if (root / name).is_file()}
    done = subprocess.run(["git", "archive", "--format=tar", "HEAD"], cwd=root, capture_output=True)
    if done.returncode != 0:
        raise PackageError("git archive: " + done.stderr.decode("utf-8", "replace").strip())
    files = {}
    with tarfile.open(fileobj=io.BytesIO(done.stdout)) as archive:
        for member in archive:
            if member.isfile():
                files[member.name] = archive.extractfile(member).read()
    return files


def download_wheels(target: Path, root: Path = ROOT, out=print,
                    requirements: str = REQUIREMENTS) -> list[Path]:
    """Knihovny pro server jako hotová kola – pro stejný systém a Python, na jakém to běží."""
    out("Stahuji knihovny pro server (několik minut)…")
    command = [sys.executable, "-m", "pip", "download", "--quiet", "--disable-pip-version-check",
               "-r", str(root / requirements), "-d", str(target)]
    done = subprocess.run([*command, "--only-binary=:all:"])
    if done.returncode != 0:
        out("Některá knihovna nemá hotové kolo – zkouším i zdrojové balíčky.")
        if subprocess.run(command).returncode != 0:
            raise PackageError("Knihovny se nepodařilo stáhnout. Zkuste to znovu s připojením "
                               "k internetu, nebo vytvořte balíček s volbou --bez-knihoven.")
    return sorted(path for path in target.iterdir() if path.is_file())


def build(target_dir: Path, *, root: Path = ROOT, wheels: bool = True,
          working_tree: bool = False, out=print) -> Path:
    """Vytvoří balíček ftvs-verze-<označení>.zip a vrátí cestu k němu."""
    manifest = describe(root)
    if not working_tree and git("status", "--porcelain", "--untracked-files=no", root=root):
        out("Pozor: ve složce jsou neuložené úpravy souborů aplikace. Balíček nese verzi "
            "uloženou v gitu, bez nich.")
    files = code_files(root, working_tree=working_tree)
    if "manage.py" not in files or "server/sprava.py" not in files:
        raise PackageError("V téhle verzi chybí soubory pro server – nejdřív aktualizujte "
                           "(spustit.bat).")
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"ftvs-verze-{manifest['oznaceni']}.zip"
    sums = []
    with tempfile.TemporaryDirectory() as temporary, \
            zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name, data in sorted(files.items()):
            archive.writestr(f"kod/{name}", data)
            sums.append(f"{hashlib.sha256(data).hexdigest()}  kod/{name}")
        manifest["kola"] = False
        if wheels:
            for path in download_wheels(Path(temporary), root, out):
                data = path.read_bytes()
                archive.writestr(f"kola/{path.name}", data, zipfile.ZIP_STORED)
                sums.append(f"{hashlib.sha256(data).hexdigest()}  kola/{path.name}")
                manifest["kola"] = True
        manifest["souboru"] = len(sums)
        archive.writestr("soubory.sha256", "\n".join(sums) + "\n")
        archive.writestr("verze.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    size = target.stat().st_size / 1e6
    out(f"Balíček verze {manifest['oznaceni']} je hotový: {target} ({size:.0f} MB).")
    return target


def models_dir(root: Path = ROOT) -> Path:
    """Modely Doclingu na tomto počítači: DOCLING_DIR z .env, jinak docling-modely/."""
    env = root / ".env"
    for line in env.read_text(encoding="utf-8").splitlines() if env.exists() else []:
        key, _, value = line.partition("=")
        if key.strip() == "DOCLING_DIR" and value.strip().strip("\"'"):
            return Path(value.strip().strip("\"'"))
    return root / "docling-modely"


def build_reader(target_dir: Path, *, root: Path = ROOT, models: Path | None = None,
                 download=None, out=print) -> Path:
    """
    Balíček ftvs-cteni-pdf-<datum>.zip pro server: knihovny Doclingu (kola pro tento systém
    a Python – na serveru musí být stejný) a jeho modely (rozvržení, tabulky, OCR).
    """
    models = Path(models or models_dir(root))
    if not (models / MODELS_MARKER).exists():
        raise PackageError("Modely Doclingu na tomto počítači nejsou. Spusťte nejdřív "
                           "zapnout-cteni-pdf.bat (nainstaluje Docling, stáhne modely a vyzkouší "
                           "je) a pak tento balíček znovu.")
    download = download or (lambda target, root, out: download_wheels(
        target, root, out, requirements=READER_REQUIREMENTS))
    manifest = {"format": READER_FORMAT,
                "vytvoreno": dt.datetime.now().isoformat(timespec="seconds"),
                "python": f"{sys.version_info.major}.{sys.version_info.minor}",
                "platforma": sys.platform}
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"ftvs-cteni-pdf-{dt.datetime.now():%Y%m%d-%H%M}.zip"
    sums = []
    # kola i modely jsou už zabalené – ukládají se bez komprese (rychleji, stejně velké)
    with tempfile.TemporaryDirectory() as temporary, \
            zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as archive:
        wheels = download(Path(temporary), root, out)
        if not wheels:
            raise PackageError("Knihovny Doclingu se nepodařilo stáhnout.")
        files = [(path, f"kola/{path.name}") for path in wheels]
        files += [(path, "modely/" + path.relative_to(models).as_posix())
                  for path in sorted(models.rglob("*")) if path.is_file()]
        out(f"Balím {len(files)} souborů (knihovny a modely)…")
        for path, name in files:
            archive.write(path, name)
            sums.append(f"{_file_hash(path)}  {name}")
        manifest["souboru"] = len(sums)
        archive.writestr("soubory.sha256", "\n".join(sums) + "\n")
        archive.writestr("cteni-pdf.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    size = target.stat().st_size / 1e6
    out(f"Balíček pro čtení PDF je hotový: {target} ({size:.0f} MB).")
    return target


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Vytvoří balíček verze pro server.")
    parser.add_argument("kam", nargs="?", default="", help="složka nebo flash disk (výchozí Stažené)")
    parser.add_argument("--bez-knihoven", action="store_true",
                        help="nepřibalovat knihovny (server je pak stáhne z internetu)")
    parser.add_argument("--cteni-pdf", action="store_true",
                        help="balíček pro čtení PDF Doclingem (knihovny a modely) místo verze")
    args = parser.parse_args(argv)
    target = Path(args.kam) if args.kam else Path.home() / "Downloads"
    if not target.exists():
        target = ROOT
    try:
        if args.cteni_pdf:
            package = build_reader(target)
            print("\nNa serveru: zkopírujte soubor z flash disku a přetáhněte ho na "
                  f"zapnout-cteni-pdf.bat ve složce serveru.\n({package.name})")
            return 0
        package = build(target, wheels=not args.bez_knihoven)
    except PackageError as exc:
        print(f"\n{exc}", file=sys.stderr)
        return 1
    print("\nNa serveru: zkopírujte soubor z flash disku a přetáhněte ho na "
          "aktualizovat-server.bat.")
    print(f"První instalace serveru: balíček rozbalte a spusťte kod\\server\\instalovat-server.bat"
          f"\n({package.name})")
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
