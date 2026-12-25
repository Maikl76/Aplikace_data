"""
Nahrání souboru z přístroje přímo z testu (hodnoty do přesně tohoto provedení,
návrat na test) a údaj „z přístroje: …“ / „zadává se ručně“ u testů dne.
"""

from datetime import datetime

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from apps.catalog.models import ImportProfile, Protocol, TestFamily
from apps.core.models import Organization, Role, User
from apps.ingest import capabilities
from apps.ingest.models import ImportBatch
from apps.measurements.models import ProtocolRun, TestSession
from apps.subjects.models import Sport, Subject
from tests.test_vald import cmj, forcedecks


@pytest.fixture
def lab(db):
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    user = User.objects.create(username="laborant", organization=org, role=Role.LAB)
    sport = Sport.objects.create(organization=org, name="Tenis", code="tenis")
    subject = Subject.objects.create(organization=org, code="FTVS-0001", sport=sport)
    session = TestSession.objects.create(organization=org, subject=subject,
                                         date=timezone.localdate())
    grip = Protocol.objects.create(organization=org, code="grip", name="Síla stisku ruky",
                                   family=TestFamily.DYNAMOMETRY, device="ruční dynamometr")
    client = Client()
    client.force_login(user)
    return org, user, client, session, grip


def test_u_testu_je_napsano_z_ceho_jde_nacist(lab):
    org, user, client, session, grip = lab
    cmj_p = Protocol.objects.get(code="cmj")
    first = ProtocolRun.objects.create(session=session, protocol=cmj_p)
    manual = ProtocolRun.objects.create(session=session, protocol=grip)

    sources = capabilities.import_sources([cmj_p, grip], org)
    assert sources[cmj_p.pk] == ["VALD ForceDecks"]
    assert grip.pk not in sources
    assert capabilities.hint(sources.get(grip.pk)) == "zadává se ručně"
    assert capabilities.hint(sources[cmj_p.pk]) == "z přístroje: VALD ForceDecks"

    html = client.get(f"/mereni/{session.pk}/").content.decode()
    assert "z přístroje: VALD ForceDecks" in html and "zadává se ručně" in html

    html = client.get(f"/mereni/provedeni/{first.pk}/").content.decode()
    assert "Hodnoty z přístroje" in html and "Nahrát soubor k tomuto testu" in html
    assert 'name="provedeni"' in html and f'name="protocol" value="{cmj_p.pk}"' in html
    assert "Nahrajte sem soubor z <strong>VALD ForceDecks</strong>" in html
    # test, ke kterému aplikace žádný přístroj nezná: nahrát jde i tak, zeptá se na sloupce
    html = client.get(f"/mereni/provedeni/{manual.pk}/").content.decode()
    assert "zadává se ručně" in html and "Nahrát soubor k tomuto testu" in html
    assert "aplikace se zeptá, co v něm je" in html
    # režim u přístroje má nahrání taky
    html = client.get(f"/mereni/provedeni/{first.pk}/u-pristroje/").content.decode()
    assert 'name="provedeni"' in html and "Nahrát soubor" in html

    # test s ručně zadanými hodnotami: nahrát jde, ale s upozorněním na další provedení
    from apps.catalog.models import MetricDef
    from apps.measurements.models import Measurement, Trial

    trial = Trial.objects.create(protocol_run=first, number=1)
    Measurement.objects.create(trial=trial, metric=MetricDef.objects.get(code="cmj_height"),
                               side="B", value=31)
    html = client.get(f"/mereni/provedeni/{first.pk}/").content.decode()
    assert "už má ručně zadané hodnoty" in html and "Nahrát soubor k tomuto testu" in html


def test_nahrani_je_videt_i_ve_zkusebnim_provozu(lab, settings):
    """Zkušební provoz na webu má umět totéž co laboratoř – i nahrání souboru z testu."""
    org, user, client, session, grip = lab
    run = ProtocolRun.objects.create(session=session, protocol=Protocol.objects.get(code="cmj"))
    settings.DEMO_MODE = True
    assert "Nahrát soubor z přístroje" in client.get(f"/mereni/{session.pk}/").content.decode()
    assert "Nahrát soubor k tomuto testu" in client.get(
        f"/mereni/provedeni/{run.pk}/").content.decode()


def test_export_k_testu_vyplni_prave_toto_provedeni_a_vrati_se(lab):
    org, user, client, session, grip = lab
    cmj_p = Protocol.objects.get(code="cmj")
    first = ProtocolRun.objects.create(session=session, protocol=cmj_p)
    second = ProtocolRun.objects.create(session=session, protocol=cmj_p, is_primary=False)
    when = datetime.combine(session.date, datetime.min.time().replace(hour=11))

    response = client.post("/import/nahrat/", {
        "adapter": "auto", "provedeni": second.pk, "protocol": cmj_p.pk,
        "file": SimpleUploadedFile("cmj.xlsx", forcedecks([
            ("Neznámý Hráč", "uuid-7", "19.05.2003", when, "Trial 1", cmj(33))]))})
    batch = ImportBatch.objects.get()
    assert response.status_code == 302 and response.url == f"/import/{batch.pk}/"
    assert batch.summary["cil"]["run"] == second.pk and batch.summary["cil"]["protokol"] == "cmj"
    assert batch.summary["cil"]["zpet"] == f"/mereni/provedeni/{second.pk}/"

    page = client.get(f"/import/{batch.pk}/")
    html = page.content.decode()
    assert f'href="/mereni/provedeni/{second.pk}/">k testu</a>' in html
    (osoba,) = page.context["review"].people
    assert osoba.candidates[0].subject == session.subject        # klient testu se nabídne…
    assert osoba.choice == ""                                    # …ale jméno nesedí, rozhodne člověk

    key = next(iter(batch.summary["subjects"]))
    response = client.post(f"/import/{batch.pk}/ulozit/", {f"kdo_{key}": session.subject.pk})
    assert response.url == f"/mereni/provedeni/{second.pk}/"
    first.refresh_from_db()
    second.refresh_from_db()
    assert second.external_ref.startswith("vald:") and second.trials.exists()
    assert first.external_ref == "" and not first.trials.exists()
    assert session.protocol_runs.filter(protocol=cmj_p).count() == 2


def test_soubor_s_jinym_testem_nez_odkud_se_nahral(lab):
    org, user, client, session, grip = lab
    cmj_p = Protocol.objects.get(code="cmj")
    run = ProtocolRun.objects.create(session=session, protocol=cmj_p)
    when = datetime.combine(session.date, datetime.min.time().replace(hour=11))
    # v souboru je SLS, nahraný ze stránky CMJ: kontrola to ukáže, hodnoty jdou k SLS dne
    profile = ImportProfile.objects.get(device="vald_forcedecks", protocol__code="sls")
    columns = [c.column for c in profile.columns.all()][:3]
    rows = [("Neznámý Hráč", "uuid-7", "19.05.2003", when, "Trial 1",
             {c: 10.0 for c in columns})]
    client.post("/import/nahrat/", {
        "adapter": "auto", "provedeni": run.pk, "protocol": cmj_p.pk,
        "file": SimpleUploadedFile("sls.xlsx", forcedecks(rows, test_type=profile.test_type,
                                                          columns=columns))})
    batch = ImportBatch.objects.get()
    html = client.get(f"/import/{batch.pk}/").content.decode()
    assert "Stoj na jedné noze" in html
    key = next(iter(batch.summary["subjects"]))
    client.post(f"/import/{batch.pk}/ulozit/", {f"kdo_{key}": session.subject.pk})
    run.refresh_from_db()
    assert run.external_ref == ""                                   # CMJ zůstal prázdný
    assert session.protocol_runs.filter(protocol__code="sls").exists()
