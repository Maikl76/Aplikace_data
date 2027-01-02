"""Kroky u klienta, importu, metodiky, objednávek, článků a AI zpráv."""

from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.booking.models import Offer, Slot
from apps.catalog.models import (
    MetricDef,
    Protocol,
    ProtocolMetric,
    TestBattery,
    TestFamily,
    TestKind,
)
from apps.catalog.responsibility import method_steps
from apps.core.models import Organization, Role, User
from apps.evidence.models import Article
from apps.ingest.models import ImportBatch
from apps.measurements.models import Measurement, ProtocolRun, RawFile, TestSession, Trial
from apps.subjects.models import Consent, Sport, Subject


@pytest.fixture
def org(db):
    call_command("seed_roles", verbosity=0)
    return Organization.objects.create(name="FTVS", short_name="ftvs")


def _user(org, role, username):
    user = User.objects.create(username=username, organization=org, role=role)
    client = Client()
    client.force_login(user)
    return user, client


def _steps(page):
    return {s["title"]: s for s in page.context["steps"]}, page.context["next_step"]


def _protocol(org, code="cmj", mdc=1.0):
    protocol = Protocol.objects.create(organization=org, code=code, name=code.upper(),
                                       family=TestFamily.FORCE_PLATE)
    metric = MetricDef.objects.create(organization=org, code=f"{code}_m", name="Výška",
                                      family=TestFamily.FORCE_PLATE, unit="cm", mdc=mdc)
    ProtocolMetric.objects.create(protocol=protocol, metric=metric, is_primary=True)
    return protocol, metric


# --- klient ----------------------------------------------------------------------------

def test_sportovec_vede_kroky(org):
    lab, client = _user(org, Role.LAB, "laborant")
    subject = Subject.objects.create(organization=org, code="FTVS-0001")
    url = reverse("subject_detail", args=[subject.pk])
    steps, nxt = _steps(client.get(url))
    assert list(steps) == ["Údaje a souhlasy", "Účet v portálu", "Měření", "Zpráva",
                           "Předání nebo sdílení", "Externí vyšetření", "Cíle"]
    assert nxt["title"] == "Údaje a souhlasy" and "sport" in nxt["text"] and "souhlas" in nxt["text"]
    assert nxt["url"] == reverse("subject_edit", args=[subject.pk])

    subject.sport = Sport.objects.create(organization=org, name="Florbal", code="florbal")
    subject.birth_year = 1999
    subject.save()
    Consent.objects.create(subject=subject, scope=Consent.Scope.TESTING, granted_on=timezone.localdate())
    steps, nxt = _steps(client.get(url))
    assert steps["Údaje a souhlasy"]["done"] and nxt["title"] == "Měření"
    assert nxt["url"].startswith(reverse("session_create")) and nxt["button"] == "Nové měření"

    protocol, metric = _protocol(org)
    session = TestSession.objects.create(organization=org, subject=subject, date=timezone.localdate())
    run = ProtocolRun.objects.create(session=session, protocol=protocol)
    steps, nxt = _steps(client.get(url))
    assert nxt["title"] == "Měření" and nxt["button"] == "Zadat hodnoty"
    assert nxt["url"] == reverse("session_detail", args=[session.pk])

    trial = Trial.objects.create(protocol_run=run, number=1)
    Measurement.objects.create(trial=trial, metric=metric, value=30)
    steps, nxt = _steps(client.get(url))
    assert steps["Měření"]["done"] and nxt["title"] == "Zpráva"
    assert nxt["url"] == reverse("session_detail", args=[session.pk]) + "#nova-zprava"
    html = client.get(url).content.decode()
    assert 'id="mereni"' in html and 'id="zpravy"' in html and "Postup" in html

    # výzkumník vidí kroky bez tlačítek pro úpravy
    _, r_client = _user(org, Role.RESEARCHER, "vyzkumnik")
    steps, _ = _steps(r_client.get(url))
    assert steps["Údaje a souhlasy"]["button"] == ""


# --- import --------------------------------------------------------------------------------

def test_import_ukaze_co_na_koho_ceka(org):
    """Postup o krocích tu není: nahoře se nahrává, pod tím je jen to, na co se aplikace ptá."""
    lab, client = _user(org, Role.LAB, "laborant")
    page = client.get(reverse("import_list"))
    assert page.context["waiting"] == [] and "Čeká na vás" not in page.content.decode()

    raw = RawFile.objects.create(file=SimpleUploadedFile("export.xlsx", b"PK\x03\x04"),
                                 original_name="export.xlsx", size_bytes=4)
    batch = ImportBatch.objects.create(organization=org, raw_file=raw, adapter="legacy_excel",
                                       status=ImportBatch.Status.PARSED, uploaded_by=lab)
    (ceka,) = client.get(reverse("import_list")).context["waiting"]
    assert ceka.url == reverse("import_detail", args=[batch.pk]) and ceka.button == "Odpovědět"
    # soubor bez jediné hodnoty se uložit nedá a řekne proč
    page = client.get(ceka.url)
    assert "nejsou žádné hodnoty" in page.context["review"].problem

    batch.status = ImportBatch.Status.COMMITTED
    batch.save()
    assert client.get(ceka.url).url == f"{reverse('import_saved')}#import-{batch.pk}"
    batch.status = ImportBatch.Status.CANCELLED               # zahozený: zpátky na seznam, ne do kolečka
    batch.save()
    response = client.get(ceka.url, follow=True)
    assert response.redirect_chain == [(reverse("import_list"), 302)]
    assert "už na odpověď nečeká" in response.content.decode()


# --- sporty a testy ---------------------------------------------------------------------------

def test_metodika_ma_jeden_dalsi_krok(org):
    """Asistentka: produkty (co je na řadě) a nepovinné sporty – každému jen to jeho."""
    admin, client = _user(org, Role.ADMIN, "spravce")

    def steps(who):
        return {s["title"]: s for s in method_steps(User.objects.get(pk=who.pk))}

    sport = Sport.objects.create(organization=org, name="Florbal", code="florbal")
    assert steps(admin)["Sporty"]["optional"]
    assert "Florbal: Vyberte testy, které se ve sportu měří." in steps(admin)["Sporty"]["text"]
    assert steps(admin)["Sporty"]["url"] == reverse("sport_detail", args=[sport.pk]) + "?krok=1"

    protocol, metric = _protocol(org, mdc=None)
    battery = TestBattery.objects.create(organization=org, sport=sport)
    battery.items.create(protocol=protocol)
    assert "na čem ve sportu záleží" in steps(admin)["Sporty"]["text"]       # balíček už je
    TestKind.objects.update(description="Co klient absolvuje.", output="Co klient dostane.")
    products = steps(admin)["Produkty"]
    assert "Co to číslo znamená?" in products["text"]
    assert products["mine"] and products["owner"] == "správce"               # bez metodiků vše správce
    assert not steps(admin)["Produkty"]["done"]
    # jakmile je metodik (šablona role: všechny produkty i sporty), je to jeho krok
    methodologist_user, _ = _user(org, Role.METHODOLOGIST, "metodik")
    mine = steps(methodologist_user)
    assert mine["Produkty"]["mine"] and mine["Produkty"]["owner"] == "metodik"
    # a správce ho mezi svými nemá: nic dalšího u produktů na něj nečeká
    assert steps(admin)["Produkty"]["done"] and steps(admin)["Sporty"]["done"]
    html = client.get(reverse("dashboard")).content.decode()
    assert 'data-ceka="produkty"' not in html and 'data-ceka="odpovida"' not in html


# --- objednávky -----------------------------------------------------------------------------------

def test_objednavky_vedou_kroky(org):
    lab, client = _user(org, Role.LAB, "laborant")
    steps, nxt = _steps(client.get(reverse("booking_list")))
    assert list(steps) == ["Nabídka a ceny", "Volné termíny", "Odkaz pro klienty", "Žádosti ke schválení", "Po schválení"]
    assert nxt["title"] == "Nabídka a ceny"

    Offer.objects.create(organization=org, name="CMJ", price=500)
    steps, nxt = _steps(client.get(reverse("booking_offers")))
    assert steps["Nabídka a ceny"]["done"] and nxt["title"] == "Volné termíny"

    Slot.objects.create(organization=org, start=timezone.now() + timedelta(days=3))
    steps, nxt = _steps(client.get(reverse("booking_slots")))
    assert steps["Volné termíny"]["done"] and steps["Odkaz pro klienty"]["done"]
    assert "http://testserver" + reverse("booking_form") in steps["Odkaz pro klienty"]["text"]
    assert steps["Žádosti ke schválení"]["done"] and nxt["title"] == "Po schválení"


# --- články ---------------------------------------------------------------------------------------

def test_clanky_cekaji_az_kdyz_je_co_rozhodnout(org):
    admin, client = _user(org, Role.ADMIN, "spravce")

    def waiting():
        return {s["title"]: s for s in method_steps(admin)}["Články"]

    assert waiting()["done"]                                  # prázdná knihovna nikoho nezdrží
    article = Article.objects.create(title="Studie CMJ", doi="10.1/x", year=2020,
                                     status=Article.Status.SUGGESTED)
    assert waiting()["done"]                                  # navržený, ale AI ho ještě nečetla
    article.ai_podklady = {"poznatky": [], "prahy": []}
    article.save()
    assert not waiting()["done"] and waiting()["count"] == 1
    assert waiting()["url"] == reverse("article_findings", args=[article.pk])

    page = client.get(reverse("article_edit", args=[article.pk]))
    steps = {s["title"]: s for s in page.context["steps"]}
    assert steps["Identifikace"]["done"] and not steps["Co dostane model"]["done"]
    assert "hlavní zjištění" in steps["Co dostane model"]["text"]
    assert not steps["Zařazení"]["done"] and "Stav článku" in page.content.decode()


# --- AI zprávy ------------------------------------------------------------------------------------

def test_ai_zpravy_vedou_kroky(org, settings):
    settings.LLM_ENABLED = False
    admin, client = _user(org, Role.ADMIN, "spravce")
    page = client.get(reverse("ai_settings"))
    assert page.status_code == 200
    steps, nxt = _steps(page)
    assert list(steps) == ["Model běží", "Pokyny pro model", "Vzorové zprávy", "Hodnocení textů", "Zkušební sada"]
    assert nxt["title"] == "Model běží" and "vypnutý" in nxt["text"]
    assert steps["Pokyny pro model"]["optional"] and steps["Zkušební sada"]["optional"]
    assert "Umělá inteligence ve zprávách" in page.content.decode()
