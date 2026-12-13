"""
Hlídá, aby se odlehčená sada knihoven pro ukázku nerozešla s plnou.

Ukázka má běžet na stejném kódu jako provoz. Kdyby v demo.txt přibyla
knihovna, která v base.txt není, ukázka by se od provozu tiše lišila.
"""

import re
from pathlib import Path

REQ = Path(__file__).resolve().parent.parent / "requirements"


def _packages(path: Path) -> set[str]:
    names = set()
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-r"):
            continue
        name = re.split(r"[<>=!;\[ ]", line, maxsplit=1)[0]
        names.add(name.lower().replace("_", "-"))
    return names


def test_demo_je_podmnozinou_base():
    navic = _packages(REQ / "demo.txt") - _packages(REQ / "base.txt")
    assert not navic, f"V demo.txt jsou knihovny, které base.txt nemá: {navic}"


def test_demo_obsahuje_to_co_se_importuje_pri_startu():
    """Bez těchto knihoven aplikace nenaběhne ani v ukázce."""
    demo = _packages(REQ / "demo.txt")
    for nutne in ("django", "django-environ", "django-axes", "whitenoise", "cryptography"):
        assert nutne in demo, f"{nutne} chybí v demo.txt"


def test_nepouzivane_sluzby_nejsou_v_knihovnach():
    """Celery, Redis a S3 se nepoužívají – nesmí se vracet potichu."""
    base = _packages(REQ / "base.txt")
    assert not base & {"celery", "redis", "boto3", "django-storages"}


def _pin(path: Path, package: str) -> str:
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line.lower().startswith(package.lower()):
            return line.replace(" ", "")
    return ""


def test_django_je_v_base_i_demo_stejna_podporovana_rada():
    """
    Server, ukázka i laboratorní počítač běží na téže řadě Djanga – a na takové,
    která dostává bezpečnostní opravy. Řada 5.1 je přestala dostávat v prosinci 2025;
    5.2 je řada s dlouhou podporou.
    """
    base, demo = _pin(REQ / "base.txt", "Django"), _pin(REQ / "demo.txt", "Django")
    assert base == demo == "Django>=5.2,<5.3"
