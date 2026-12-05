"""
Barevné proměnné ve stylech.

Šablony a skripty smí přes var(--…) používat jen proměnné, které někde
definují (app.css, Tailwind, nebo inline „--sirka: 40 %“). Nedefinovaná
proměnná je neplatná hodnota a prohlížeč ji tiše zahodí: lepivé lišty
s tlačítkem Uložit měly var(--bg), které neexistovalo, takže byly průhledné
a jejich text přetékal přes tabulku pod nimi.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFINE = re.compile(r"(--[A-Za-z0-9_-]+)\s*:")
SET_PROPERTY = re.compile(r"setProperty\(\s*['\"](--[A-Za-z0-9_-]+)")
USE = re.compile(r"var\(\s*(--[A-Za-z0-9_-]+)\s*([,)])")


def _files():
    for pattern in ("templates/**/*.html", "static/css/*.css", "static/js/**/*.js",
                    "apps/**/*.py"):
        yield from ROOT.glob(pattern)


def test_pouzite_promenne_jsou_definovane():
    defined = set()
    for path in [*_files(), *ROOT.glob("static/vendor/*.css")]:
        text = path.read_text(encoding="utf-8", errors="replace")
        defined |= set(DEFINE.findall(text)) | set(SET_PROPERTY.findall(text))

    missing = {}
    for path in _files():
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in USE.finditer(text):
            name, after = match.groups()
            if after == ",":  # var(--x, náhradní hodnota) je platné i bez definice
                continue
            if name not in defined:
                missing.setdefault(name, []).append(str(path.relative_to(ROOT)))
    assert not missing, f"nedefinované proměnné: {missing}"


def test_lepive_listy_maji_pozadi_stranky():
    """Lišta s Uložit leží na stránce, ne v kartě – pozadí je barva stránky."""
    for path in ROOT.glob("templates/**/*.html"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if "sticky bottom-0" in line and "background" in line:
                assert "var(--page)" in line, f"{path.relative_to(ROOT)}: {line.strip()}"
