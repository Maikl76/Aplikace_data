"""
Sledovaná složka s exporty z přístroje. Hlídač s novým souborem udělá totéž co ruční
nahrání: jasný uloží, ostatní čekají v Importu na odpověď. Složka se nikam nepřesouvá,
totéž se nezpracuje dvakrát.
"""

import os
import time
from datetime import date, datetime
from io import StringIO

import pytest
from cryptography.fernet import Fernet
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.catalog.models import Protocol
from apps.core.models import AuditLog, Organization, Role, User
from apps.ingest import services, watch
from apps.ingest.models import ImportBatch, WatchedFile
from apps.measurements.models import Measurement, ProtocolRun, TestSession
from apps.subjects.models import Subject, SubjectExternalId
from tests.test_vald import T1, cmj, forcedecks


@pytest.fixture
def lab(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    user = User.objects.create(username="laborant", organization=org, role=Role.LAB)
    return org, user


def _planned(org, code="FTVS-0001", vald_id="uuid-1", day=date(2026, 8, 21)):
    """Klient, kterého VALD zná, s naplánovaným dnem (prázdný test CMJ)."""
    subject = Subject.objects.create(organization=org, code=code)
    SubjectExternalId.objects.create(subject=subject, system="vald", value=vald_id)
    session = TestSession.objects.create(organization=org, subject=subject, date=day)
    ProtocolRun.objects.create(session=session, protocol=Protocol.objects.get(code="cmj"))
    return subject, session


def _write(directory, name, data, *, old=True):
    path = directory / name
    path.write_bytes(data)
    if old:   # soubor, který přístroj už dopsal (hlídač čerstvé nechává na příště)
        stamp = time.time() - 60
        os.utime(path, (stamp, stamp))
    return path


def test_jednoznacny_export_se_ulozi_sam_ostatni_cekaji(lab, tmp_path):
    org, user = lab
    subject, session = _planned(org)
    _write(tmp_path, "export1.xlsx", forcedecks([
        ("Petr Novák", "uuid-1", "19.05.2003", T1, "Trial 1", cmj(33.0)),
        ("Petr Novák", "uuid-1", "19.05.2003", T1, "Trial 2", cmj(34.0)),
    ]))
    (tmp_path / "poznamky.txt").write_text("nic")
    _write(tmp_path, "~$export1.xlsx", b"zamek")

    outcomes = watch.scan(org, directory=tmp_path, settle=0)
    assert [(o.name, o.status) for o in outcomes] == [("export1.xlsx", "ulozeno")]
    assert outcomes[0].message == "Uloženo 14 hodnot, 1 test."
    run = session.protocol_runs.get()
    assert run.trials.count() == 2 and Measurement.objects.filter(trial__protocol_run=run).exists()
    batch = ImportBatch.objects.get()
    assert batch.status == ImportBatch.Status.COMMITTED
    assert batch.uploaded_by.username == watch.SYSTEM_USERNAME and not batch.uploaded_by.is_active
    assert AuditLog.objects.filter(action="create", object_type="ImportBatch",
                                   detail__sledovana_slozka="export1.xlsx").exists()
    org.refresh_from_db()
    assert org.import_checked_at is not None and watch.is_running(org)
    record = WatchedFile.objects.get()
    assert record.status == WatchedFile.Status.COMMITTED and record.batch == batch

    # podruhé nic: soubor je známý (název, velikost, čas změny)
    assert watch.scan(org, directory=tmp_path, settle=0) == []
    assert WatchedFile.objects.count() == 1

    # kopie téhož souboru = už uložený; neznámý klient čeká na odpověď
    _write(tmp_path, "export1_kopie.xlsx", (tmp_path / "export1.xlsx").read_bytes())
    _write(tmp_path, "export2.xlsx", forcedecks([
        ("Jana Nová", "uuid-2", "01.01.2005", T1, "Trial 1", cmj(28.0)),
    ]))
    outcomes = {o.name: o for o in watch.scan(org, directory=tmp_path, settle=0)}
    assert outcomes["export1_kopie.xlsx"].status == "preskoceno"
    assert "už je uložený" in outcomes["export1_kopie.xlsx"].message
    assert outcomes["export2.xlsx"].status == "ceka"
    assert outcomes["export2.xlsx"].message == "1 klienta neznám"
    waiting = outcomes["export2.xlsx"].batch
    assert waiting.status == ImportBatch.Status.PARSED and Subject.objects.count() == 1

    # známý klient, den naplánovaný není: uloží se stejně jako po ručním nahrání, den vznikne
    _write(tmp_path, "export3.xlsx", forcedecks([
        ("Petr Novák", "uuid-1", "19.05.2003", datetime(2026, 9, 2, 10, 0), "Trial 1", cmj(35.0)),
    ]))
    outcomes = {o.name: o for o in watch.scan(org, directory=tmp_path, settle=0)}
    assert outcomes["export3.xlsx"].status == "ulozeno"
    assert TestSession.objects.filter(subject=subject, date=date(2026, 9, 2)).exists()

    # číslo mimo obvyklé rozmezí se samo neuloží
    _write(tmp_path, "export4.xlsx", forcedecks([
        ("Petr Novák", "uuid-1", "19.05.2003", datetime(2026, 9, 9, 10, 0), "Trial 1", cmj(350)),
    ]))
    outcomes = {o.name: o for o in watch.scan(org, directory=tmp_path, settle=0)}
    assert outcomes["export4.xlsx"].message == "1 číslo nesedí"
    assert not TestSession.objects.filter(subject=subject, date=date(2026, 9, 9)).exists()

    # neznámý přístroj počká na vysvětlení, poznámky nejsou tabulka; čerstvý soubor počká na příště
    _write(tmp_path, "cizi.csv", b"Jmeno;Datum;Sila\nPetr;1.9.2026;3\n")
    _write(tmp_path, "seznam.csv", b"ahoj\nnic\n")
    _write(tmp_path, "prave_vznika.xlsx", b"PK", old=False)
    outcomes = {o.name: o for o in watch.scan(org, directory=tmp_path, settle=30)}
    assert outcomes["cizi.csv"].status == "ceka" and "nezná přístroj" in outcomes["cizi.csv"].message
    assert outcomes["seznam.csv"].status == "chyba"
    assert "není tabulka s výsledky" in outcomes["seznam.csv"].message
    assert "prave_vznika.xlsx" not in outcomes
    assert watch.scan(org, directory=tmp_path, settle=30) == []


def test_soubor_nahrany_i_rucne_hlidac_neulozi_za_toho_kdo_ho_nahral(lab, tmp_path):
    org, user = lab
    data = forcedecks([("Jana Nová", "uuid-2", "01.01.2005", T1, "Trial 1", cmj(28.0))])
    rucne = services.stage_file(uploaded_file=SimpleUploadedFile("rucne.xlsx", data), user=user,
                                organization=org)
    _write(tmp_path, "export.xlsx", data)
    (outcome,) = watch.scan(org, directory=tmp_path, settle=0)
    assert outcome.status == "ceka" and "nahrál ručně" in outcome.message
    assert ImportBatch.objects.get() == rucne and rucne.uploaded_by == user


def test_prikaz_a_stav_slozky_v_dalsim_nastaveni(lab, tmp_path, settings):
    org, user = lab
    _planned(org)
    _write(tmp_path, "export.xlsx", forcedecks([
        ("Petr Novák", "uuid-1", "19.05.2003", T1, "Trial 1", cmj(31.0))]))
    client = Client()
    client.force_login(user)

    settings.IMPORT_WATCH_DIR = ""
    out = StringIO()
    call_command("hlidat_slozku", "--jednou", stdout=out)
    assert "není nastavená" in out.getvalue()
    # kdo jen nahrává soubory, o složce nečte; jak ji zapnout, je v Dalším nastavení
    assert "IMPORT_WATCH_DIR" not in client.get(reverse("import_list")).content.decode()
    page = client.get(reverse("import_more")).content.decode()
    assert "Zatím není nastavená" in page and "IMPORT_WATCH_DIR" in page

    settings.IMPORT_WATCH_DIR = str(tmp_path)
    assert "hlídač neběží" in client.get(reverse("import_list")).content.decode()
    assert "hlídač neběží" in client.get(reverse("import_more")).content.decode()
    out = StringIO()
    call_command("hlidat_slozku", "--jednou", stdout=out)
    text = out.getvalue()
    assert "Sleduji složku" in text and "export.xlsx: uloženo samo" in text
    assert Measurement.objects.count() > 0

    assert "hlídač běží" in client.get(reverse("import_list")).content.decode()
    html = client.get(reverse("import_more")).content.decode()
    assert "hlídač běží" in html and "uloženo samo" in html and "export.xlsx" in html
    assert "Sledovaná složka" in client.get(reverse("import_saved")).content.decode()   # kdo nahrál
    # raise hodnoty bez pracoviště: příkaz skončí srozumitelně
    Organization.objects.create(name="Druhé", short_name="druhe")
    with pytest.raises(Exception, match="Pracoviště nejde určit"):
        call_command("hlidat_slozku", "--jednou", stdout=StringIO())
