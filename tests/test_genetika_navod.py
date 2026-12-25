"""
Průvodce genetikou: kapitoly v apps/genetics/navod/*.json jsou úplné, každý
krok má snímek (demo/navod/vyrobit.sh) a stránka kapitoly se ukáže i s čísly
značek, která odpovídají snímkům.
"""

import json
import re
from pathlib import Path

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse

from apps.core.models import Organization, Role, User
from apps.genetics import guide_content

CHAPTERS = sorted(guide_content.CONTENT.glob("*.json"))
PRIPRAVA = (Path(settings.BASE_DIR) / "demo" / "navod" / "priprava.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("path", CHAPTERS, ids=lambda p: p.stem)
def test_kapitola_je_uplna_a_ma_snimky(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["slug"] == path.stem and guide_content.SLUG.match(data["slug"])
    for key in ("nazev", "kratce", "uvod", "role", "kroky", "poradi"):
        assert data[key], key
    assert data.get("video", "https://").startswith("https://")   # odkaz na video kapitoly
    ids = [step["id"] for step in data["kroky"]]
    assert len(ids) == len(set(ids))
    for step in data["kroky"]:
        # adresa uvnitř aplikace (genetika, zprávy), nikdy jinam
        assert step["jako"] in data["role"] and re.match(r"^/[a-z]", step["url"])
        # cíle v adrese doplní demo/navod/priprava.py (pk karet, klíče úkolů)
        for target in re.findall(r"\{(\w+)\}", step["url"]):
            assert f'"{target}":' in PRIPRAVA, target
        assert step["nazev"] and step["text"] and step["znacky"]
        specs = step["znacky"] + step.get("vyrez", []) + [a["klik"] for a in step.get("akce", [])]
        for spec in specs:
            assert sum(key in spec for key in guide_content.LOCATORS) == 1, spec
        assert all(z["popis"] for z in step["znacky"] + step.get("akce", []))
        image = Path(settings.BASE_DIR) / "static" / guide_content.image_name(data["slug"], step["id"])
        assert image.exists(), f"chybí {image.name} – bash demo/navod/vyrobit.sh {data['slug']}"


@pytest.fixture
def client(db):
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    client = Client()
    client.force_login(User.objects.create(username="laborant", organization=org, role=Role.LAB))
    return client


def test_stranka_kapitoly_a_odkaz_z_navodu(client):
    data = guide_content.chapter("geny")
    html = client.get(reverse("genetics_guide_chapter", args=["geny"])).content.decode()
    for step in data["kroky"]:
        assert step["nazev"] in html and f'src="{step["obrazek"]}"' in html
    assert html.count('class="navod-cislo"') == sum(len(s["znacky"]) for s in data["kroky"])
    assert '<span class="badge">Garant</span>' in html
    index = client.get(reverse("genetics_guide")).content.decode()
    assert reverse("genetics_guide_chapter", args=["geny"]) in index
    assert f"({len(data['kroky'])} kroků)" in index


def test_neznama_kapitola(client):
    assert client.get(reverse("genetics_guide_chapter", args=["neni"])).status_code == 404
    assert guide_content.chapter("../geny") is None


def test_vsechny_kapitoly_v_poradi_se_snimky(client):
    chapters = guide_content.chapters()
    # tři krátké kapitoly: příprava, geny, klient
    assert [c["slug"] for c in chapters] == ["priprava", "geny", "klient"]
    assert len(CHAPTERS) == 3
    order = [c["poradi"] for c in chapters]
    assert order == sorted(set(order))                     # pořadí jednoznačné
    index = client.get(reverse("genetics_guide")).content.decode()
    links = [index.index(reverse("genetics_guide_chapter", args=[c["slug"]])) for c in chapters]
    assert links == sorted(links)
    for c in chapters:
        data = guide_content.chapter(c["slug"])
        html = client.get(reverse("genetics_guide_chapter", args=[c["slug"]])).content.decode()
        assert all(step["obrazek"] and f'src="{step["obrazek"]}"' in html for step in data["kroky"])
        assert "Kapitoly průvodce" in html                 # přepínání mezi kapitolami
