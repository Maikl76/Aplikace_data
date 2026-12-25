"""
Místo na disku a zálohy – bez Djanga, protože to deploy/pa-update.sh potřebuje i dřív, než jsou
knihovny v pořádku (``python -m apps.core.misto <složka záloh> <MB> [<stačí i MB>…]``).

Účet na PythonAnywhere má kvótu. Volné místo disku o ní nic neříká a při plné kvótě hlásí
SQLite jen „disk I/O error“, proto se místo zkouší zápisem.
"""

import errno
import os
import shutil
import sys
from pathlib import Path

PREFIX = "ftvs-zaloha-"
DAILY = "denni"                     # podsložka denních záloh (apps/core/maintenance.py)
NO_SPACE = {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}
NO_SPACE_TEXT = "Na disku už není místo"


class NoRoom(Exception):
    """Místo nejde uvolnit ani smazáním starších záloh."""


def listed(root) -> list[Path]:
    """Zálohy ve složce od nejstarší (podle názvu = podle času)."""
    root = Path(root)
    return sorted(p for p in root.glob(f"{PREFIX}*") if p.is_dir()) if root.is_dir() else []


def folders(root) -> list[Path]:
    """Složky záloh téže instalace: před aktualizací a denní."""
    root = Path(root)
    return [root.parent, root] if root.name == DAILY else [root, root / DAILY]


def missing_space(folder: Path, size: int) -> int:
    """Kolik bajtů chybí, aby se do složky vešlo ještě ``size`` (0 = vejde se)."""
    probe, block, written = Path(folder) / ".zkouska-mista", os.urandom(1 << 20), 0
    try:
        with open(probe, "wb", buffering=0) as f:
            while written < size:
                done = f.write(block[:size - written])
                if not done:
                    break
                written += done
            os.fsync(f.fileno())
    except OSError as exc:
        if exc.errno not in NO_SPACE:
            raise
        return max(size - written, 1)
    finally:
        probe.unlink(missing_ok=True)
    return size - written


def freed_by(folder: Path) -> int:
    """Kolik místa uvolní smazání zálohy – soubory sdílené s jinou zálohou nic."""
    stats = [p.stat() for p in folder.rglob("*") if p.is_file()]
    return sum(s.st_size for s in stats if s.st_nlink == 1)


def make_room(root, size: int) -> int:
    """
    Smaže nejstarší zálohy, dokud se nevejde ``size`` bajtů. Nejnovější záloha před
    aktualizací i nejnovější denní zůstanou vždy; když by smazání nestačilo, nesmaže se
    nic. Vrací, kolik jich smazal.
    """
    root, removed = Path(root), 0
    while missing := missing_space(root, size):
        old = sorted((p for folder in folders(root) for p in listed(folder)[:-1]),
                     key=lambda p: p.name)
        if sum(freed_by(p) for p in old) < missing:
            raise NoRoom(f"{NO_SPACE_TEXT}: chybí asi {missing / 1_000_000 + 1:.0f} MB "
                         "a smazání starších záloh by nestačilo.")
        for folder in old:
            missing -= freed_by(folder)
            shutil.rmtree(folder)
            removed += 1
            if missing <= 0:
                break
    return removed


def main(argv) -> int:
    root, problem = Path(argv[0]), ""
    root.mkdir(parents=True, exist_ok=True)
    for size in argv[1:]:
        try:
            removed = make_room(root, int(size) * 1_000_000)
        except (NoRoom, OSError) as exc:
            problem = exc
            continue
        if removed:
            print(f"Na disku docházelo místo, smazáno nejstarších záloh: {removed}.")
        return 0
    print(problem)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
