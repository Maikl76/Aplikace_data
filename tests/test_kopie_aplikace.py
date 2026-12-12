"""
Kopie celé aplikace ze zkušebního provozu (PythonAnywhere) do lokální verze:
na webu jen ve zkušebním provozu; lokálně nahradí databázi, nahrané soubory
i klíče, nechá lokální nastavení a modely AI; cizí, poškozená nebo novější
kopie se nenačte. Na obsah lokální databáze se načtení neohlíží (zvláštní
pojistka pro data studie byla 12/2026 zrušena) – ptá se a zálohuje.
"""

import io
import json
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.utils import timezone

from apps.catalog.models import SettingsTransfer
from apps.core import kopie
from apps.core.models import AuditLog, Organization, Role, User
from apps.reports.models import AiModel
from apps.subjects.models import Sport, Subject


@pytest.fixture
def web(transactional_db, settings, tmp_path):
    """
    Zkušební provoz: smyšlená data, vlastní klíče a jeden nahraný soubor.
    Bez obalové transakce testu – zálohovací rozhraní SQLite by na databázi v paměti
    se zamčenými tabulkami čekalo (kopie to po LOCK_LIMIT vzdá, test by jen zbytečně čekal).
    """
    settings.DEMO_MODE = True
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    settings.GENETICS_ENCRYPTION_KEY = Fernet.generate_key().decode()
    settings.MEDIA_ROOT = str(tmp_path / "media-web")
    (tmp_path / "media-web" / "clanky").mkdir(parents=True)
    (tmp_path / "media-web" / "clanky" / "studie.pdf").write_bytes(b"%PDF smyslena studie")
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    Sport.objects.create(organization=org, code="florbal", name="Florbal z webu")
    admin = User.objects.create(username="spravce", organization=org, role=Role.ADMIN)
    client = Client()
    client.force_login(admin)
    return client


def _copy(tmp_path) -> Path:
    path = tmp_path / "ftvs-kopie-test.zip"
    with open(path, "wb") as handle:
        kopie.build_copy(handle)
    return path


def _zip(path: Path, members: dict) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


def test_web_stahne_kopii_jen_ve_zkusebnim_provozu(web, settings, tmp_path):
    assert "Stáhnout kopii celé aplikace" in web.get("/nastaveni/prenos/").content.decode()
    response = web.post("/nastaveni/prenos/", {"akce": "kopie"})
    assert response["Content-Disposition"].startswith('attachment; filename="ftvs-kopie-')
    with zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content))) as archive:
        names = set(archive.namelist())
        meta = json.loads(archive.read("kopie.json"))
        (tmp_path / "db.sqlite3").write_bytes(archive.read("db.sqlite3"))
    assert {"kopie.json", "db.sqlite3", "media/clanky/studie.pdf"} <= names
    assert meta["demo"] is True and meta["format"] == kopie.FORMAT and meta["migrace"]
    assert meta["klice"] == {name: getattr(settings, name) for name in kopie.KEYS}
    with closing(sqlite3.connect(tmp_path / "db.sqlite3")) as db:
        assert db.execute("SELECT name FROM subjects_sport").fetchall() == [("Florbal z webu",)]
    assert SettingsTransfer.objects.get().original_name.startswith("ftvs-kopie-")
    assert AuditLog.objects.filter(detail__prenos="kopie").exists()

    # Instance se skutečnými daty kopii nenabídne.
    settings.DEMO_MODE = False
    assert "Stáhnout kopii celé aplikace" not in web.get("/nastaveni/prenos/").content.decode()
    assert web.post("/nastaveni/prenos/", {"akce": "kopie"}).status_code == 404


def test_lokalne_kopie_nahradi_databazi_soubory_i_klice(web, settings, tmp_path):
    path = _copy(tmp_path)
    web_keys = {name: getattr(settings, name) for name in kopie.KEYS}
    # Lokální verze: jiná databáze, jiné nahrané soubory, vlastní .env s modelem AI.
    local_db = tmp_path / "lokal.sqlite3"
    with closing(sqlite3.connect(local_db)) as db:
        db.execute("CREATE TABLE lokalni_pokus (x)")
        db.commit()
    media = tmp_path / "media-lokal"
    (media / "raw").mkdir(parents=True)
    (media / "raw" / "stary.csv").write_text("x", encoding="utf-8")
    env = tmp_path / ".env"
    env.write_text("LLM_MODEL=google/gemma-4-e4b\nIDENTITY_ENCRYPTION_KEY=lokalni-klic\n"
                   "DJANGO_SECRET_KEY=lokalni-tajemstvi\n", encoding="utf-8")

    workdir = tmp_path / "rozbaleno"
    workdir.mkdir()
    copy = kopie.open_copy(path, workdir)
    kopie.check_versions(copy)
    files = kopie.install(copy, database=local_db, media_dir=media, env_file=env)

    with closing(sqlite3.connect(local_db)) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "lokalni_pokus" not in tables
        assert db.execute("SELECT name FROM subjects_sport").fetchall() == [("Florbal z webu",)]
    assert files == 1 and (media / "clanky" / "studie.pdf").read_bytes().startswith(b"%PDF")
    assert not (media / "raw").exists() and not (tmp_path / "media-lokal-pred-kopii").exists()
    text = env.read_text(encoding="utf-8")
    for name, value in web_keys.items():
        assert f"{name}={value}" in text
    assert "LLM_MODEL=google/gemma-4-e4b" in text and "DJANGO_SECRET_KEY=lokalni-tajemstvi" in text
    assert "lokalni-klic" not in text


def test_cizi_poskozena_nebo_novejsi_kopie_se_nenacte(web, tmp_path):
    workdir = tmp_path / "rozbaleno"
    workdir.mkdir()
    good = _copy(tmp_path)
    with zipfile.ZipFile(good) as archive:
        meta = json.loads(archive.read("kopie.json"))
        database = archive.read("db.sqlite3")

    cases = {
        "bez-popisu.zip": ({"db.sqlite3": database}, "není kopie celé aplikace"),
        "cesta.zip": ({"kopie.json": json.dumps(meta), "db.sqlite3": database,
                       "media/../../mimo.txt": "x"}, "podezřelou cestu"),
        "ostra.zip": ({"kopie.json": json.dumps({**meta, "demo": False}), "db.sqlite3": database},
                      "není ze zkušebního provozu"),
        "klic.zip": ({"kopie.json": json.dumps({**meta, "klice": {
            "IDENTITY_ENCRYPTION_KEY": "x\nDEBUG=True"}}), "db.sqlite3": database}, None),
    }
    for name, (members, message) in cases.items():
        path = _zip(tmp_path / name, members)
        if message:
            with pytest.raises(kopie.CopyError, match=message):
                kopie.open_copy(path, workdir)
        else:   # klíč, který není klíčem (pokus dostat do .env něco jiného), se nezapíše
            copy = kopie.open_copy(path, workdir)
            with pytest.raises(kopie.CopyError, match="poškozený"):
                kopie.install(copy, database=tmp_path / "x.sqlite3", media_dir=tmp_path / "m",
                              env_file=tmp_path / "x.env")
            assert not (tmp_path / "x.env").exists()

    # Kopie z novější verze aplikace: nejdřív spustit.bat (stáhne novou verzi).
    newer = tmp_path / "novejsi.sqlite3"
    newer.write_bytes(database)
    with closing(sqlite3.connect(newer)) as db:
        db.execute("INSERT INTO django_migrations (app, name, applied) "
                   "VALUES ('core', '9999_z_budoucnosti', '2030-01-01')")
        db.commit()
    path = _zip(tmp_path / "novejsi.zip", {"kopie.json": json.dumps(meta),
                                            "db.sqlite3": newer.read_bytes()})
    copy = kopie.open_copy(path, workdir)
    with pytest.raises(kopie.CopyError, match="novější verze.*spustit.bat"):
        kopie.check_versions(copy)


def test_po_nacteni_zustanou_lokalni_modely_a_vsichni_se_odhlasi(web):
    AiModel.objects.create(name="cloudovy-model-z-webu", label="Cloud", is_default=True)
    local = [{"name": "google/gemma-4-e4b", "label": "Gemma", "timeout": 300,
              "is_default": True, "is_active": True}]
    Organization.objects.update(backup_at=timezone.now(), backup_note="~/Zalohy-FTVS na webu")
    assert Session.objects.exists()

    kopie.after_install(models=local, meta={"instance": "https://ukazka.example.cz",
                                            "vytvoreno": "2026-12-01T10:00:00+00:00"})
    assert list(AiModel.objects.values_list("name", flat=True)) == ["google/gemma-4-e4b"]
    org = Organization.objects.get()
    assert org.backup_at is None and org.backup_note == ""
    assert not Session.objects.exists()
    assert AuditLog.objects.get(object_type="kopie aplikace").detail["zdroj"] == (
        "https://ukazka.example.cz")


def test_prikaz_nacte_kopii_at_je_v_lokalni_databazi_cokoli(web, tmp_path, monkeypatch):
    """
    Kopii z webu má jít načíst vždy: příkaz ukáže, co nahradí, zazálohuje a nahradí –
    i když v lokální databázi zůstali sportovci z dřívějšího importu studie.
    """
    from types import SimpleNamespace

    from apps.core import backup

    assert not hasattr(kopie, "research_data_reason")
    path = _copy(tmp_path)
    Subject.objects.create(organization=Organization.objects.get(), code="PRODEF-P01",
                           sport=Sport.objects.get(), source_key="prodef:1")
    done = []
    monkeypatch.setattr(backup, "database_file", lambda: tmp_path / "lokal.sqlite3")
    monkeypatch.setattr(backup, "backup_sqlite",
                        lambda label="": done.append("záloha") or SimpleNamespace(path=tmp_path / "z.zip"))
    monkeypatch.setattr(kopie, "install", lambda copy, **where: done.append("kopie") or 1)
    out = io.StringIO()
    call_command("nacist_kopii", str(path), "--ano", stdout=out)
    text = out.getvalue()
    assert done == ["záloha", "kopie"]                         # nejdřív záloha, pak teprve kopie
    assert "Tady je teď: sportovci 1," in text and "původní stav se předtím zazálohuje" in text
    assert "Hotovo: lokální verze je kopií PythonAnywhere" in text and "PRODEF" not in text
    assert not path.exists()                                   # stažený soubor s klíči se smaže


def test_prikaz_bez_kopie_rekne_kde_ji_vzit(web, monkeypatch):
    monkeypatch.setattr(kopie, "find_copy", lambda: None)
    with pytest.raises(CommandError, match="nenašel"):
        call_command("nacist_kopii", "--ano", stdout=io.StringIO())


def test_bez_potvrzeni_se_nic_nezmeni(web, tmp_path, monkeypatch):
    from apps.core import backup

    path = _copy(tmp_path)
    monkeypatch.setattr(backup, "database_file", lambda: tmp_path / "lokal.sqlite3")
    monkeypatch.setattr(backup, "backup_sqlite", lambda label="": pytest.fail("bez potvrzení se nezálohuje"))
    monkeypatch.setattr(kopie, "install", lambda copy, **where: pytest.fail("bez potvrzení se nic nenahrazuje"))
    monkeypatch.setattr("builtins.input", lambda prompt="": "ne")
    out = io.StringIO()
    call_command("nacist_kopii", str(path), stdout=out)
    assert "Nic jsem nezměnil." in out.getvalue() and path.exists()
