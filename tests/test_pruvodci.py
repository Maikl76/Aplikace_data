"""
Kroky napříč aplikací: společná součástka, Přehled jako „dnes“, co čeká
na správce, a připomínky. Kroky se počítají z dat, nic se neodškrtává.
"""

import re
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import (
    MetricDef,
    Protocol,
    ProtocolMetric,
    TestBattery,
    TestFamily,
    TestKind,
)
from apps.core import access
from apps.core.models import Organization, Remark, Role, User
from apps.core.steps import next_step, step
from apps.measurements.models import Measurement, ProtocolRun, TestSession, Trial
from apps.reports.models import Audience, Report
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


def _protocol(org, code="cmj", *, rpe=False, key=True, mdc=1.0):
    protocol = Protocol.objects.create(organization=org, code=code, name=code.upper(),
                                       family=TestFamily.FORCE_PLATE, rpe_after=rpe)
    metric = MetricDef.objects.create(organization=org, code=f"{code}_vyska", name="Výška",
                                      family=TestFamily.FORCE_PLATE, unit="cm", mdc=mdc,
                                      plausible_min=0, plausible_max=100)
    ProtocolMetric.objects.create(protocol=protocol, metric=metric, is_primary=key)
    return protocol, metric


def _session(org, subject, protocol, day=None):
    session = TestSession.objects.create(organization=org, subject=subject,
                                         date=day or timezone.localdate())
    run = ProtocolRun.objects.create(session=session, protocol=protocol)
    return session, run


def _measure(run, metric, *values):
    for n, value in enumerate(values, start=1):
        trial = Trial.objects.create(protocol_run=run, number=n)
        Measurement.objects.create(trial=trial, metric=metric, value=value)


# --- společná součástka ----------------------------------------------------------------

def test_dalsi_krok_preskoci_volitelne():
    steps = [step(1, "a", True), step(2, "b", False, optional=True), step(3, "c", False)]
    assert next_step(steps)["title"] == "c"
    steps = [step(1, "a", True), step(2, "b", False, optional=True)]
    assert next_step(steps)["title"] == "b"
    assert next_step([step(1, "a", True)]) is None


# --- přehled: dnes ------------------------------------------------------------------------

def test_prehled_vede_dnem(org):
    lab, client = _user(org, Role.LAB, "laborant")
    protocol, metric = _protocol(org, rpe=True)
    subject = Subject.objects.create(organization=org, code="FTVS-0001")

    page = client.get(reverse("dashboard"))
    assert page.status_code == 200
    dnes = page.context["dnes"]
    assert [s["title"] for s in dnes] == ["Kdo dnes přijde", "Hodnoty", "Kontrola", "Zprávy", "Předání", "Na řadě"]
    assert page.context["next_step"]["title"] == "Kdo dnes přijde"
    assert "Další krok: Kdo dnes přijde" in page.content.decode()

    session, run = _session(org, subject, protocol)
    page = client.get(reverse("dashboard"))
    assert page.context["next_step"]["title"] == "Hodnoty"
    assert page.context["next_step"]["url"] == reverse("session_detail", args=[session.pk])

    _measure(run, metric, 30, 31, 30.5)
    page = client.get(reverse("dashboard"))
    assert page.context["next_step"]["title"] == "Kontrola"  # chybí RPE po zátěžovém testu
    assert "chybí RPE" in page.context["next_step"]["text"]

    protocol.rpe_after = False
    protocol.save()
    page = client.get(reverse("dashboard"))
    assert page.context["next_step"]["title"] == "Zprávy"
    assert "Na zprávu čeká 1, připravených k vydání: 1." in page.context["next_step"]["text"]
    assert page.context["next_step"]["url"] == reverse("report_list")
    assert "Kdo čeká na zprávu" in page.content.decode()

    report = Report.objects.create(organization=org, subject=subject, session=session,
                                   report_number="FT-1", audience=Audience.CLINICIAN,
                                   status=Report.Status.RELEASED, released_at=timezone.now())
    page = client.get(reverse("dashboard"))
    assert page.context["next_step"] is None and "dnes nic nečeká" in page.content.decode()

    Consent.objects.create(subject=subject, scope=Consent.Scope.REPORT_HANDOVER,
                           granted_on=timezone.localdate())
    page = client.get(reverse("dashboard"))
    assert page.context["next_step"]["title"] == "Předání"
    assert page.context["next_step"]["url"] == reverse("report_detail", args=[report.pk])


def test_prehled_kontrola_hlida_nestabilni_a_mimo_rozsah(org):
    _, client = _user(org, Role.LAB, "laborant")
    protocol, metric = _protocol(org)
    metric.trial_cv_limit = 10
    metric.save()
    subject = Subject.objects.create(organization=org, code="FTVS-0001")
    session, run = _session(org, subject, protocol)
    _measure(run, metric, 10, 40, 25)  # velký rozptyl pokusů
    page = client.get(reverse("dashboard"))
    krok = page.context["dnes"][2]
    assert not krok["done"] and krok["count"] == 1 and "nestabilní" in krok["text"]
    assert krok["url"] == reverse("session_detail", args=[session.pk])

    Measurement.objects.filter(trial__protocol_run=run).update(quality=Measurement.Quality.OUT_OF_RANGE)
    # čísla, která nesedí, se nepočítají – pokusy se tak už ani nemají mezi sebou v čem lišit
    krok = client.get(reverse("dashboard")).context["dnes"][2]
    assert "3 čísla nesedí a nepočítají se" in krok["text"] and krok["count"] == 3
    assert krok["url"] == reverse("session_detail", args=[session.pk])


def test_vyzkumnik_vidi_den_bez_tlacitek(org):
    _, client = _user(org, Role.RESEARCHER, "vyzkumnik")
    page = client.get(reverse("dashboard"))
    assert page.status_code == 200 and not page.context["may_act"]
    assert "Týmové testování</a>" not in page.content.decode()


# --- čeká na správce ------------------------------------------------------------------------

def test_prehled_rika_co_ceka_na_spravce(org):
    admin, client = _user(org, Role.ADMIN, "spravce")

    def waiting():
        return {i.key: i for i in client.get(reverse("dashboard")).context["ceka_na_spravce"]}

    # prázdné pracoviště: správce je tu sám a není žádný produkt
    assert waiting()["kolegove"].url == reverse("colleague_new")
    assert "Založte první produkt" in waiting()["produkty"].text
    html = client.get(reverse("dashboard")).content.decode()
    assert "data-ceka-na-spravce" in html and "Zatím jste tu jen vy" in html

    kolega = User.objects.create(username="kolega", organization=org, role=Role.LAB)
    access.grant(kolega, configured=True)
    sport = Sport.objects.create(organization=org, name="Florbal", code="florbal")
    protocol, metric = _protocol(org, mdc=None)
    battery = TestBattery.objects.create(organization=org, sport=sport)
    battery.items.create(protocol=protocol)
    # produkt s testem nejdřív chce popis pro klienta (co absolvuje a co dostane)
    assert waiting()["produkty"].text == \
        "Force plate: Doplňte, co klient absolvuje a co dostane."
    # bez metodiků nastavuje produkty i sporty správce – „nikdo neodpovídá“ není úkol
    assert "kolegove" not in waiting() and "odpovida" not in waiting()

    kind = TestKind.objects.get(code="force_plate")
    TestKind.objects.filter(pk=kind.pk).update(description="Co klient absolvuje.",
                                               output="Co klient dostane.")
    # pak otázky u výsledku, jedna po druhé, s odkazem přímo na ni
    answered = {"athlete_text": "Jak vysoko vyskočíte.", "own_data": True, "mdc": 1.5,
                "no_alert": True}
    for (field, value), question in zip(answered.items(), (
            "popis", "srovnani", "zmena", "upozorneni"), strict=True):
        assert f"otazka={question}&" in waiting()["produkty"].url, question
        MetricDef.objects.filter(pk=metric.pk).update(**{field: value})
    assert "produkty" not in waiting()

    # bez hlavního výsledku
    ProtocolMetric.objects.update(is_primary=False)
    now = waiting()["produkty"]
    assert "Vyberte hlavní výsledek testu CMJ." in now.text
    assert now.url == reverse("product_detail", args=["force_plate"]) + "?krok=3"


def test_co_ceka_na_spravce_nikdo_jiny_nevidi(org):
    """Laborant, metodik ani výzkumník na Přehledu práci správce nemají (dřív „kroky čekají“)."""
    for role in (Role.LAB, Role.METHODOLOGIST, Role.RESEARCHER):
        _, client = _user(org, role, role)
        page = client.get(reverse("dashboard"))
        assert page.status_code == 200 and not page.context["ceka_na_spravce"], role
        assert "data-ceka-na-spravce" not in page.content.decode(), role


# --- připomínky -----------------------------------------------------------------------------

def test_pripominka_vznikne_kde_ji_kolega_napadne_a_spravce_ji_vyridi(org):
    lab, lab_client = _user(org, Role.LAB, "laborant")
    admin, admin_client = _user(org, Role.ADMIN, "spravce")
    html = lab_client.get(reverse("genetics_genes")).content.decode()
    assert reverse("remark_new") in html and "Připomínka" in html

    url = reverse("remark_new") + "?stranka=/genetika/&oddil=Pr%C5%AFvodce+nastaven%C3%ADm&krok=2+Karty"
    page = lab_client.get(url)
    assert page.status_code == 200 and page.context["context_text"] == "Průvodce nastavením · 2 Karty"
    resp = lab_client.post(reverse("remark_new"), {
        "stranka": "/genetika/", "oddil": "Průvodce nastavením · 2 Karty",
        "text": "Načtení z Wordu by mělo říct, co se změnilo."})
    assert resp.status_code == 302 and resp.url == "/genetika/"
    remark = Remark.objects.get()
    assert (remark.user, remark.organization, remark.page) == (lab, org, "/genetika/")
    assert remark.status == Remark.Status.OPEN
    # prázdná se neuloží, cizí adresa se nepoužije jako cíl návratu
    lab_client.post(reverse("remark_new"), {"stranka": "/genetika/", "text": "  "})
    resp = lab_client.post(reverse("remark_new"), {"stranka": "https://jinde.cz/x", "text": "x"})
    assert Remark.objects.count() == 2 and resp.url == reverse("dashboard")
    assert Remark.objects.latest("pk").page == ""

    # seznam jen správce; počet nových má v menu u Nastavení a poslední na Přehledu
    assert lab_client.get(reverse("remarks")).status_code == 403
    page = admin_client.get(reverse("dashboard"))
    html = page.content.decode()
    menu = html.split("<nav", 1)[1].split("</nav>", 1)[0]
    assert re.search(r'href="/kolegove/"[^>]*>.*?Nastavení.*?nav-pocet[^>]*>2<', menu, re.S)
    item = {i.key: i for i in page.context["ceka_na_spravce"]}["pripominky"]
    assert item.title == "2 nové připomínky" and item.url == reverse("remarks")
    assert item.text == "Poslední: x"
    page = admin_client.get(reverse("remarks"))
    assert page.status_code == 200 and "Načtení z Wordu" in page.content.decode()
    admin_client.post(reverse("remarks"), {"pripominka": remark.pk, "akce": "vyridit",
                                          "odpoved": "Hotovo: hlášení po načtení."})
    remark.refresh_from_db()
    assert remark.status == Remark.Status.DONE and remark.resolved_by == admin
    assert remark.answer.startswith("Hotovo") and remark.seen_at is None
    assert "Načtení z Wordu" not in admin_client.get(reverse("remarks")).content.decode()
    assert "Načtení z Wordu" in admin_client.get(reverse("remarks") + "?stav=done").content.decode()


def test_pripominku_posle_i_sportovec_z_portalu(org):
    athlete, client = _user(org, Role.ATHLETE, "sportovec")
    page = client.get(reverse("remark_new") + "?stranka=/muj/")
    assert page.status_code == 200
    resp = client.post(reverse("remark_new"), {"stranka": "/muj/", "text": "Nerozumím souhlasům."})
    assert resp.status_code == 302 and resp.url == "/muj/"
    assert Remark.objects.filter(user=athlete).exists()
    assert client.get(reverse("remarks")).status_code == 302  # seznam není pro portál


def test_stare_koncepty_drzi_krok_zpravy_i_bez_dnesniho_mereni(org):
    _, client = _user(org, Role.LAB, "laborant")
    protocol, metric = _protocol(org)
    subject = Subject.objects.create(organization=org, code="FTVS-0001")
    session, run = _session(org, subject, protocol, day=timezone.localdate() - timedelta(days=3))
    _measure(run, metric, 30, 31, 30.5)
    Report.objects.create(organization=org, subject=subject, session=session, report_number="FT-2",
                          audience=Audience.ATHLETE, status=Report.Status.DRAFT)
    dnes = client.get(reverse("dashboard")).context["dnes"]
    zpravy = dnes[3]
    assert not zpravy["done"] and zpravy["count"] == 1 and "Na zprávu čeká 1" in zpravy["text"]
