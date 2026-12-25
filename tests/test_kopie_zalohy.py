"""
Kopie zálohy na jiném místě (apps/core/backup_copy.py, docs/provoz.md): flash disk nebo
síťový disk, aby výpadek disku nevzal data i zálohu.

- místo se ověří tím, že se tam hned uloží první kopie; stejný disk se nepřijme;
- odpojený flash disk provoz nezastaví a po týdnu to řekne Přehled;
- disk, který dostal jiné písmeno, se najde podle značky; na cizí disk se nic nezakládá;
- několik ručních záloh za sebou nevytlačí zálohy z dřívějších dnů.
"""

import ctypes
import sqlite3
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from apps.core import attention, backup, backup_copy, maintenance
from apps.core.models import AuditLog, Organization, Role
from tests.test_pristupy import _client, _user
from tests.test_vchody import _client as _outer_client
from tests.test_vchody import outer


@pytest.fixture
def pc(db, settings, tmp_path, monkeypatch):
    """Počítač v laboratoři: aplikace na jednom disku, vedle dva flash disky (složky)."""
    app = tmp_path / "C"
    app.mkdir()
    settings.BASE_DIR, settings.MEDIA_ROOT = app, app / "media"
    settings.BACKUP_DIR = str(app / "zalohy")
    base = sqlite3.connect(app / "db.sqlite3")
    base.execute("create table t (x text)")
    base.execute("insert into t values ('data')")
    base.commit()
    base.close()
    monkeypatch.setattr(backup, "database_file", lambda database=None: app / "db.sqlite3")
    monkeypatch.setattr(maintenance, "_sqlite", lambda: True)
    monkeypatch.setattr(backup_copy, "available", lambda: True)
    monkeypatch.setattr(backup_copy, "same_disk", lambda folder: Path(folder).is_relative_to(app))
    disks = {name: tmp_path / name for name in ("E", "F")}
    disks["E"].mkdir()

    def mounted():
        return [backup_copy.Drive(str(path), "KINGSTON", "flash disk", 58.0)
                for path in disks.values() if path.exists()]
    monkeypatch.setattr(backup_copy, "drives", mounted)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    admin = _user(org, Role.ADMIN, "spravce")
    return SimpleNamespace(org=org, admin=admin, client=_client(admin), app=app, **disks)


def _copies(folder: Path) -> list[Path]:
    return backup.listed(folder)


def _waiting(admin) -> dict:
    admin.organization.refresh_from_db()
    return {i.key: i for i in attention.items(admin)}


# --- výběr místa ----------------------------------------------------------------------------------

def test_vyber_disku_hned_ulozi_prvni_kopii(pc):
    item = _waiting(pc.admin)["kopie"]
    assert item.title == "Záloha je jen na tomhle počítači" and item.url == reverse("backup_copy")
    page = pc.client.get(item.url).content.decode()
    target = pc.E / backup_copy.SUBDIR
    assert f'value="{target}"' in page and "KINGSTON" in page and "BitLocker" in page
    page = pc.client.post(item.url, {"akce": "vybrat", "disk": str(target)}, follow=True)
    assert page.redirect_chain == [(reverse("operations"), 302)]
    assert "První kopie je hotová." in page.content.decode()
    pc.org.refresh_from_db()
    assert pc.org.backup_copy_dir == str(target) and pc.org.backup_copy_at
    # v kopii je celá databáze a složka řekne, co v ní je
    (copy,) = _copies(target)
    with sqlite3.connect(copy / "db.sqlite3") as base:
        assert base.execute("select x from t").fetchone() == ("data",)
    assert "jména klientů" in (target / backup_copy.MARKER).read_text(encoding="utf-8")
    assert "kopie" not in _waiting(pc.admin)
    assert AuditLog.objects.filter(detail__nastaveni="kopie zálohy").count() == 1


@pytest.mark.parametrize(("folder", "reason"), [
    ("", "Vyberte disk, nebo napište celou cestu"),
    ("Zalohy", "Vyberte disk, nebo napište celou cestu"),
    ("{app}/jinam", "je na stejném disku jako data"),
    ("{zamceno}/Zalohy", "nejde zapisovat"),
])
def test_nevhodne_misto_se_neulozi_a_rekne_proc(pc, tmp_path, folder, reason):
    locked = tmp_path / "soubor"
    locked.write_text("tohle není složka")
    path = folder.format(app=pc.app, zamceno=locked)
    page = pc.client.post(reverse("backup_copy"), {"akce": "vybrat", "disk": "jina",
                                                   "slozka": path}).content.decode()
    assert reason in page
    pc.org.refresh_from_db()
    assert pc.org.backup_copy_dir == "" and "kopie" in _waiting(pc.admin)
    assert not (pc.app / "jinam").exists()
    if path:                                                 # napsaná cesta zůstane vyplněná
        assert f'name="slozka" value="{path}"' in page


def test_kopii_nechci(pc):
    page = pc.client.post(reverse("backup_copy"), {"akce": "nechci"}, follow=True)
    assert "Záloha zůstává jen na tomhle počítači." in page.content.decode()
    assert "kopie" not in _waiting(pc.admin)
    page = pc.client.get(reverse("operations")).content.decode()
    assert "Vypnutá, záloha je jen na tomhle počítači." in page
    # rozmyslet si to jde kdykoli
    backup_copy.choose(pc.org, str(pc.E / "Zalohy"))
    pc.org.refresh_from_db()
    assert pc.org.backup_copy_dir and not pc.org.backup_copy_off


# --- každý den --------------------------------------------------------------------------------------

def test_denni_udrzba_kopiruje_a_odpojeny_disk_nevadi(pc):
    backup_copy.choose(pc.org, str(pc.E / "Zalohy"))
    out = maintenance.daily(pc.org)
    assert out.log["kopie"] == {"ok": True, "cesta": str(pc.E / "Zalohy")}
    assert len(_copies(pc.E / "Zalohy")) == 2
    # flash disk odpojený: denní záloha se udělá, kopie napíše důvod a zkusí to příště
    pc.E.rename(pc.E.with_name("odpojeny"))
    out = maintenance.daily(pc.org, force=True)
    assert out.log["zaloha"]["ok"] and not out.log["kopie"]["ok"]
    assert not pc.E.exists()                                  # nic se nezakládá na cizím místě
    pc.org.refresh_from_db()
    assert "není dostupná" in pc.org.backup_copy_note
    # flash disk nemusí být připojený pořád: týden bez něj nikomu nevadí
    week = timezone.now() - timedelta(days=backup_copy.MAX_AGE_DAYS)
    Organization.objects.filter(pk=pc.org.pk).update(backup_copy_at=week)
    assert "kopie" not in _waiting(pc.admin)
    old = timezone.now() - timedelta(days=backup_copy.MAX_AGE_DAYS + 1)
    Organization.objects.filter(pk=pc.org.pk).update(backup_copy_at=old)
    item = _waiting(pc.admin)["kopie"]
    assert item.title == "Kopie zálohy na jiném místě je stará 8 dní"
    assert "není dostupná" in item.text and item.action == "zaloha"
    # po připojení stačí tlačítko na Přehledu
    pc.E.with_name("odpojeny").rename(pc.E)
    page = pc.client.post(item.url, {"akce": item.action, "zpet": "prehled"}, follow=True)
    assert "Záloha je hotová, i na jiném místě." in page.content.decode()
    assert "kopie" not in _waiting(pc.admin)


def test_zalohovat_ted_rekne_kdyz_kopie_nevysla(pc):
    backup_copy.choose(pc.org, str(pc.E / "Zalohy"))
    pc.E.rename(pc.E.with_name("odpojeny"))
    page = pc.client.post(reverse("operations"), {"akce": "zaloha"}, follow=True).content.decode()
    assert "Záloha na tomhle počítači je hotová" in page and "není dostupná" in page


def test_disk_s_jinym_pismenem_se_najde_podle_znacky(pc):
    backup_copy.choose(pc.org, str(pc.E / "Zalohy"))
    pc.E.rename(pc.F)
    pc.E.mkdir()                                              # pod starým písmenem je cizí disk
    result = backup_copy.run(pc.org)
    assert result == {"ok": True, "cesta": str(pc.F / "Zalohy")}
    pc.org.refresh_from_db()
    assert pc.org.backup_copy_dir == str(pc.F / "Zalohy") and len(_copies(pc.F / "Zalohy")) == 2
    assert list(pc.E.iterdir()) == []


def test_z_prehledu_se_kopiruje_na_pozadi(pc, monkeypatch):
    """První otevření Přehledu na pomalý flash disk nečeká; příkaz udrzba kopíruje rovnou."""
    calls = []
    monkeypatch.setattr(backup_copy, "run_later", lambda org: calls.append("pozadí"))
    monkeypatch.setattr(backup_copy, "run", lambda org: calls.append("hned"))
    maintenance.daily(pc.org, in_web=True)
    assert calls == ["pozadí"]
    maintenance.daily(pc.org, force=True)
    assert calls == ["pozadí", "hned"]
    # bez vybraného místa se vlákno ani nespustí
    monkeypatch.undo()
    monkeypatch.setattr(backup_copy.threading, "Thread", lambda **kw: calls.append("vlákno"))
    backup_copy.run_later(pc.org)
    assert "vlákno" not in calls


# --- kde to smysl nemá ------------------------------------------------------------------------------

def test_jen_na_pocitaci_v_laboratori(db, settings, monkeypatch):
    """Zkušební provoz na PythonAnywhere, server s PostgreSQL ani vnější vchod místo nenabízejí."""
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    admin = _user(org, Role.ADMIN, "spravce")
    client, sqlite = _client(admin), connection.vendor == "sqlite"
    settings.DEMO_MODE = False
    assert backup_copy.available() is sqlite
    settings.DEMO_MODE = True
    assert not backup_copy.available() and "kopie" not in _waiting(admin)
    assert "data-kopie" not in client.get(reverse("operations")).content.decode()
    assert client.get(reverse("backup_copy")).url == reverse("operations")
    assert client.post(reverse("backup_copy"), {"disk": "/tmp/x"}).url == reverse("operations")
    org.refresh_from_db()
    assert org.backup_copy_dir == ""
    settings.DEMO_MODE = False
    monkeypatch.setattr(backup_copy, "connection", SimpleNamespace(vendor="postgresql"))
    assert not backup_copy.available()
    with outer(settings):
        assert _outer_client(admin).get(reverse("backup_copy")).status_code == 403


def test_stejny_disk_se_pozna(tmp_path, monkeypatch):
    base = tmp_path / "db.sqlite3"
    base.write_bytes(b"x")
    monkeypatch.setattr(backup, "database_file", lambda database=None: base)
    assert backup_copy.same_disk(tmp_path / "ještě" / "neexistuje")
    other = SimpleNamespace(stat=lambda: SimpleNamespace(st_dev=-1))
    monkeypatch.setattr(backup_copy, "_existing", lambda folder: other)
    assert not backup_copy.same_disk(tmp_path)


def test_disky_ve_windows(monkeypatch):
    """Flash disk, síťový disk a druhý pevný disk ano; mechanika, prázdná čtečka a A: ne."""
    kinds = {"A:\\": 2, "C:\\": 3, "D:\\": 5, "E:\\": 2, "F:\\": 2, "Z:\\": 4}

    def label(root, name, size, *rest):
        name.value = {"E:\\": "KINGSTON"}.get(root, "")

    kernel = SimpleNamespace(
        SetErrorMode=lambda mode: 0, GetVolumeInformationW=label,
        GetDriveTypeW=lambda root: kinds[root],
        GetLogicalDrives=lambda: sum(1 << (ord(r[0]) - ord("A")) for r in kinds))
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=kernel), raising=False)

    def usage(root):
        if root == "F:\\":
            raise OSError("The device is not ready")
        return SimpleNamespace(free=58e9)
    monkeypatch.setattr(backup_copy.shutil, "disk_usage", usage)
    assert [(d.path, d.label, d.kind) for d in backup_copy._windows_drives()] == [
        ("C:\\", "", "disk v počítači"), ("E:\\", "KINGSTON", "flash disk"),
        ("Z:\\", "", "síťový disk")]


# --- kolik záloh se nechává -------------------------------------------------------------------------

def _zalohy(root: Path, *stamps) -> None:
    for stamp in stamps:
        (root / f"{backup.PREFIX}{stamp}").mkdir(parents=True)


def test_rucni_zalohy_nevytlaci_starsi_dny(tmp_path):
    _zalohy(tmp_path, "2026-12-20-220000-denni", "2026-12-21-220000-denni",
            "2026-12-22-080000-rucni", "2026-12-22-220000-denni", "2026-12-23-080000-rucni",
            "2026-12-23-080100-rucni", "2026-12-23-080200-rucni")

    def stays(keep, **kw):
        gone = backup.superseded(tmp_path, keep, **kw)
        return [p.name[len(backup.PREFIX):] for p in backup.listed(tmp_path) if p not in gone]

    # tři poslední dny: z dřívějších ta poslední, ze dneška všechny
    assert stays(3, by_day=True) == [
        "2026-12-21-220000-denni", "2026-12-22-220000-denni", "2026-12-23-080000-rucni",
        "2026-12-23-080100-rucni", "2026-12-23-080200-rucni"]
    assert stays(1, by_day=True) == ["2026-12-23-080000-rucni", "2026-12-23-080100-rucni",
                                     "2026-12-23-080200-rucni"]
    # podle kusů (zálohy před aktualizací) jako dřív
    assert stays(2) == ["2026-12-23-080100-rucni", "2026-12-23-080200-rucni"]
    assert stays(0, by_day=True) == stays(1, by_day=True)        # poslední den zůstane vždy
