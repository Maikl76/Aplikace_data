"""
Aplikace ve vlastním okně: prohlížeč podle manifestu a ikon nabídne „Nainstalovat aplikaci“
(ikona na ploše, okno bez adresního řádku). Uvnitř je to stále tatáž webová aplikace.
"""

import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"


def _png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", path.name
    return struct.unpack(">II", data[16:24])


def test_manifest_popisuje_aplikaci_a_ikony_existuji():
    manifest = json.loads((STATIC / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "Funkční testování FTVS"
    assert manifest["display"] == "standalone" and manifest["start_url"] == "/" and manifest["scope"] == "/"
    sizes = set()
    for icon in manifest["icons"]:
        width, height = _png_size(STATIC / icon["src"])
        assert f"{width}x{height}" == icon["sizes"], icon["src"]
        sizes.add(icon["sizes"])
    assert {"192x192", "512x512"} <= sizes                        # co prohlížeč k instalaci chce
    assert any(icon.get("purpose") == "maskable" for icon in manifest["icons"])


def test_kazda_stranka_odkazuje_na_manifest_a_ikonu(client, db):
    html = client.get("/ucet/prihlaseni/").content.decode()
    assert 'rel="manifest"' in html and "manifest.json" in html
    assert 'rel="icon"' in html and "ikona-192.png" in html and 'rel="apple-touch-icon"' in html
    assert 'name="theme-color"' in html
