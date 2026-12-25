"""
Provozní automatizace: denní údržba (záloha, úklid starých importů, připomínky
měření), týdenní stav správci e-mailem bez jmen, stránka Zálohy a provoz, co
z toho čeká na správce, příkaz udrzba a pojistka z Přehledu.
"""

import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.core import mail
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.core import attention, backup, maintenance
from apps.core.models import Organization, Role, User
from apps.ingest.models import ImportBatch
from tests.test_zaloha_a_importy import _batch

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def org(db, settings, tmp_path, monkeypatch):
    settings.EMAIL_HOST = "smtp.test"
    settings.STATUS_MAIL_WEEKDAY = timezone.localdate().weekday()

    def fake_backup(*, root=None, keep=10, label="", database=None, free_space=False,
                    by_day=False):
        # starší zálohy smí kvůli místu mazat jen ukázka, na počítači laboratoře rozhodne člověk
        assert free_space is settings.DEMO_MODE
        assert by_day                   # ruční zálohy nesmí vytlačit denní z dřívějška
        target = Path(root) / f"ftvs-zaloha-test-{label}"
        target.mkdir(parents=True, exist_ok=True)
        (target / "db.sqlite3").write_bytes(b"x" * 1000)
        return backup.BackupResult(target, 0.001, 0, True, 0)

    monkeypatch.setattr(maintenance, "_sqlite", lambda: True)      # počítač v laboratoři
    monkeypatch.setattr(backup, "backup_sqlite", fake_backup)
    monkeypatch.setattr(backup, "default_root", lambda: tmp_path / "zalohy")
    monkeypatch.setattr(maintenance.shutil, "disk_usage",
                        lambda path: SimpleNamespace(free=50e9, total=100e9, used=50e9))
    return Organization.objects.create(name="FTVS", short_name="ftvs")


def _user(org, role, username, email=""):
    user = User.objects.create(username=username, organization=org, role=role, email=email,
                               is_staff=role == Role.ADMIN)
    client = Client()
    client.force_login(user)
    return user, client


def _waiting(admin) -> dict:
    """Co čeká na správce: {klíč: položka}."""
    admin.organization.refresh_from_db()
    return {i.key: i for i in attention.items(admin)}


def test_denni_udrzba_zaloha_uklid_pripominky_a_stav_spravci(org):
    admin, _ = _user(org, Role.ADMIN, "spravce", "spravce@example.cz")
    lab, _ = _user(org, Role.LAB, "lab")
    old = _batch(org, lab, status=ImportBatch.Status.PARSED, days_old=31, name="a.xlsx")
    fresh = _batch(org, lab, status=ImportBatch.Status.PARSED, days_old=1, name="b.xlsx")
    today = timezone.localdate()

    out = maintenance.daily(org)
    assert out.log["zaloha"]["ok"] and out.log["importy_smazano"] == 1
    assert not ImportBatch.objects.filter(pk=old.pk).exists()
    assert ImportBatch.objects.filter(pk=fresh.pk).exists()
    org.refresh_from_db()
    assert org.maintenance_at and org.backup_at and "ftvs-zaloha-test-denni" in org.backup_note
    assert org.reminders_checked_on == today
    # stav správci: dnes je jeho den → odešel, jen správci, bez jmen
    assert org.status_mailed_on == today and len(mail.outbox) == 1
    message = mail.outbox[0]
    assert message.to == ["spravce@example.cz"] and "Stav pracoviště FTVS" in message.subject
    assert "Nováková" not in message.body and "Záloha: naposledy" in message.body
    assert "Čeká:" in message.body and "Chyby za týden: žádné" in message.body
    # podruhé týž den nic; znovu jen s force, stav podruhé neodejde
    assert maintenance.daily(org) is None
    assert maintenance.daily(org, force=True) is not None and len(mail.outbox) == 1

    info = maintenance.status(org)
    assert info["warnings"] == [] and info["backup"]["ok"] and info["errors"] == []
    assert not {"zaloha", "udrzba", "disk"} & set(_waiting(admin))


def test_selhana_zaloha_je_videt_ve_stavu_i_na_prehledu(org, monkeypatch):
    admin, client = _user(org, Role.ADMIN, "spravce")
    fake = backup.backup_sqlite

    def failing(**kwargs):
        raise backup.BackupError("disk je plný")

    monkeypatch.setattr(backup, "backup_sqlite", failing)
    out = maintenance.daily(org)
    assert out.log["zaloha"] == {"ok": False, "chyba": "disk je plný"}
    info = maintenance.status(org)
    assert info["warnings"] == ["Poslední záloha se nepovedla. disk je plný."]
    assert "záloha selhala" in info["errors"]
    item = _waiting(admin)["zaloha"]
    assert (item.title, item.text) == ("Poslední záloha se nepovedla", "disk je plný.")
    # tlačítko na Přehledu zálohuje hned; když se to nepovede, řekne proč a položka zůstane
    page = client.post(item.url, {"akce": item.action, "zpet": "prehled"}, follow=True)
    assert page.redirect_chain == [(reverse("dashboard"), 302)]
    assert "Záloha se nepovedla: disk je plný" in page.content.decode()
    assert "zaloha" in _waiting(admin)
    # povedená ruční záloha chybu z denní údržby napravila
    monkeypatch.setattr(backup, "backup_sqlite", fake)
    page = client.post(item.url, {"akce": item.action, "zpet": "prehled"}, follow=True)
    assert "Záloha je hotová." in page.content.decode() and "zaloha" not in _waiting(admin)


def test_co_nesedi_rika_kazda_vec_jednou(org, settings, monkeypatch):
    """Pracoviště, kde údržba ještě neběžela, málo místa a nehlídaná složka – větami a tlačítky."""
    admin, _ = _user(org, Role.ADMIN, "spravce")
    # nezálohuje se, protože údržba neběží: na Přehledu to stojí jednou, na stránce obojí
    warnings = maintenance.status(org)["warnings"]
    assert any(w.startswith("Záloha ještě neproběhla.") for w in warnings)
    assert any(w.startswith("Denní údržba ještě neběžela.") for w in warnings)
    waiting = _waiting(admin)
    assert waiting["zaloha"].button == "Zálohovat teď" and waiting["zaloha"].action == "zaloha"
    assert "udrzba" not in waiting

    maintenance.daily(org)
    past = timezone.now() - timezone.timedelta(days=5)
    Organization.objects.filter(pk=org.pk).update(backup_at=past, maintenance_at=past)
    assert _waiting(admin)["zaloha"].title == "Poslední záloha je stará 5 dní"
    Organization.objects.filter(pk=org.pk).update(backup_at=timezone.now())
    assert _waiting(admin)["udrzba"].title == "Denní údržba neběžela 5 dní"

    monkeypatch.setattr(maintenance.shutil, "disk_usage",
                        lambda path: SimpleNamespace(free=1.2e9, total=100e9, used=98.8e9))
    settings.IMPORT_WATCH_DIR = "C:/pristroje"
    waiting = _waiting(admin)
    assert waiting["disk"].title == "Na disku zbývá jen 1,2 GB"
    assert waiting["slozka"].title == "Sledovaná složka se nehlídá"
    assert all(i.why and i.url for i in waiting.values())
    # kdo není správce, nemá nic
    lab, _ = _user(org, Role.LAB, "laborant")
    assert attention.items(lab) == []


def test_stranka_zalohy_a_provoz_a_prikaz_udrzba(org):
    _, admin = _user(org, Role.ADMIN, "spravce", "spravce@example.cz")
    _, lab = _user(org, Role.LAB, "laborant")
    page = admin.get(reverse("operations")).content.decode()
    assert "Zálohy a provoz" in page and "Zálohovat teď" in page
    assert "Co je v týdenním e‑mailu" in page and 'data-stav="nesedi"' in page
    assert "Denní údržba ještě neběžela." in page and "Všechno běží." not in page
    # stránka je jen pro správce – ostatní ji ani neotevřou (ani ke čtení)
    response = lab.get(reverse("operations"))
    assert response.status_code == 403 and "Zálohovat teď" not in response.content.decode()
    assert lab.post(reverse("operations"), {"akce": "stav"}).status_code == 403

    text = admin.post(reverse("operations"), {"akce": "stav"}, follow=True).content.decode()
    assert len(mail.outbox) == 1 and "odešel správcům (1)" in text
    text = admin.post(reverse("operations"), {"akce": "zaloha"}, follow=True).content.decode()
    org.refresh_from_db()
    assert org.backup_at and "Záloha je hotová." in text and "rucni" in org.backup_note
    admin.post(reverse("operations"), {"akce": "udrzba"})
    org.refresh_from_db()
    assert org.maintenance_at and org.maintenance_log["zaloha"]["ok"]
    page = admin.get(reverse("operations")).content.decode()
    assert 'data-stav="ok"' in page and "Všechno běží." in page

    out = io.StringIO()
    call_command("udrzba", "--jednou", stdout=out)
    assert "dnes už údržba proběhla" in out.getvalue()
    call_command("udrzba", "--jednou", "--znovu", stdout=out)
    assert "záloha" in out.getvalue() and "ftvs-zaloha-test-denni" in out.getvalue()
    call_command("udrzba", "--stav", stdout=out)
    assert len(mail.outbox) == 2 and "odeslán (1 adres)" in out.getvalue()


def test_server_s_postgresql_hlida_denni_zalohy_hlidace(org, settings, tmp_path, monkeypatch):
    """Na serveru v laboratoři zálohuje PostgreSQL hlídač; aplikace hlídá, že je záloha čerstvá."""
    import os
    import time

    assert maintenance.server_backups() is None                    # mimo server se nic nehlídá
    root = tmp_path / "FTVS-server"
    (root / "zalohy").mkdir(parents=True)
    settings.ENV_FILE = str(root / "server.env")
    monkeypatch.setattr(maintenance, "_sqlite", lambda: False)
    user, admin = _user(org, Role.ADMIN, "spravce", "spravce@example.cz")

    info = maintenance.status(org)
    assert info["backup"]["server"]["count"] == 0 and not info["backup"]["ok"]
    assert any(w.startswith("Záloha databáze ještě neproběhla.") for w in info["warnings"])
    page = admin.get(reverse("operations")).content.decode()
    assert "data-zaloha-serveru" in page and "Zatím neproběhla." in page
    assert "Zálohovat teď" not in page and "data-kopie" not in page     # dělá to hlídač serveru

    old = root / "zalohy" / "20260101-020000-denni.dump"
    old.write_bytes(b"PGDMP")
    stale = time.time() - 5 * 86400
    os.utime(old, (stale, stale))
    (root / "zalohy" / "20260101-090000-pred-aktualizaci.dump").write_bytes(b"PGDMP")  # nepočítá se
    info = maintenance.status(org)
    assert info["backup"]["server"]["count"] == 1 and info["backup"]["server"]["age_days"] == 5
    assert any("stará 5 dní" in w and "hlidac.log" in w for w in info["warnings"])
    item = {i.key: i for i in attention.items(user)}["zaloha"]
    assert not item.action and item.button == "Podrobnosti"

    (root / "zalohy" / "20260106-020000-denni.dump").write_bytes(b"PGDMP")
    info = maintenance.status(org)
    assert info["backup"]["ok"] and info["backup"]["server"]["age_text"] == "dnes"
    assert not [w for w in info["warnings"] if "záloha databáze" in w.lower()]
    page = admin.get(reverse("operations")).content.decode()
    assert "denních záloh je tam 2" in page and str(root / "zalohy") in page
    assert not [i for i in attention.items(user) if i.key == "zaloha"]
    _, body = maintenance.status_message(org, info)
    assert "Záloha databáze (hlídač serveru): naposledy" in body and "denních záloh ve složce: 2" in body


def test_prehled_spusti_udrzbu_jako_pojistku(org, settings):
    _, lab = _user(org, Role.LAB, "laborant")
    lab.get(reverse("dashboard"))
    org.refresh_from_db()
    assert org.maintenance_at is not None and org.reminders_checked_on == timezone.localdate()

    settings.MAINTENANCE_IN_WEB = False
    org.maintenance_at = None
    org.reminders_checked_on = None
    org.save()
    lab.get(reverse("dashboard"))
    org.refresh_from_db()
    assert org.maintenance_at is None and org.reminders_checked_on == timezone.localdate()


def test_spustit_bat_spousti_udrzbu():
    text = (ROOT / "spustit.bat").read_text()
    assert 'start "Denni udrzba" /min python manage.py udrzba' in text
    assert "pripomenout_mereni" not in text
