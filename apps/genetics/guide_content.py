"""
Průvodce genetikou po kapitolách se snímky.

Obsah kapitol je v apps/genetics/navod/<kapitola>.json, snímky kroků
v static/navod/genetika/<kapitola>-<krok>.webp. Ze stejného souboru vyrábí
snímky i video skript demo/navod/vyrobit.sh, takže návod v aplikaci a video
se nerozejdou. Krok, ke kterému snímek zatím není, se ukáže bez něj.
"""

import json
import re
from pathlib import Path

from django.conf import settings
from django.templatetags.static import static

CONTENT = Path(__file__).resolve().parent / "navod"
IMAGES = "navod/genetika"
SLUG = re.compile(r"^[a-z0-9-]+$")
LOCATORS = ("prvek", "tlacitko", "radek", "karta", "napis")


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def image_name(slug: str, step_id: str) -> str:
    return f"{IMAGES}/{slug}-{step_id}.webp"


def _image(slug: str, step_id: str) -> str:
    name = image_name(slug, step_id)
    return static(name) if (Path(settings.BASE_DIR) / "static" / name).exists() else ""


def chapters() -> list[dict]:
    """Kapitoly v pořadí: slug, název, krátký popis a počet kroků."""
    from apps.reports.narrative import plural

    out = []
    for path in CONTENT.glob("*.json"):
        data = _read(path)
        n = len(data["kroky"])
        out.append({"slug": data["slug"], "nazev": data["nazev"], "kratce": data["kratce"],
                    "poradi": data["poradi"], "video": data.get("video", ""),
                    "kroku": f"{n} {plural(n, 'krok', 'kroky', 'kroků')}"})
    return sorted(out, key=lambda c: (c["poradi"], c["slug"]))


def chapter(slug: str) -> dict | None:
    """Kapitola i s pořadím kroků, kdo je dělá, a adresou snímku (nebo None)."""
    if not SLUG.match(slug or ""):
        return None
    path = CONTENT / f"{slug}.json"
    if not path.exists():
        return None
    data = _read(path)
    for n, step in enumerate(data["kroky"], start=1):
        step["n"] = n
        step["kdo"] = data["role"].get(step["jako"], "")
        step["obrazek"] = _image(data["slug"], step["id"])
    return data
