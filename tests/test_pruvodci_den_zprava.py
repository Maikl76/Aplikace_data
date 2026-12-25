"""Kroky testovacího dne a zprávy – fáze 2 průvodců."""

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import (
    MetricDef,
    Protocol,
    ProtocolMetric,
    Question,
    Questionnaire,
    TestBattery,
    TestFamily,
)
from apps.core import access
from apps.core.models import Organization, Role, User
from apps.measurements import questionnaires
from apps.measurements.models import (
    Measurement,
    ProtocolRun,
    QuestionnaireResponse,
    TestSession,
    Trial,
)
from apps.reports import services as report_services
from apps.reports.models import Audience, Report
from apps.subjects.models import Consent, Sport, Subject
from tests.zpravy import formular


@pytest.fixture
def org(db):
    call_command("seed_roles", verbosity=0)
    return Organization.objects.create(name="FTVS", short_name="ftvs")


def _user(org, role, username):
    user = User.objects.create(username=username, organization=org, role=role)
    client = Client()
    client.force_login(user)
    return user, client


def _protocol(org, code, *, rpe=False):
    protocol = Protocol.objects.create(organization=org, code=code, name=code.upper(),
                                       family=TestFamily.FORCE_PLATE, rpe_after=rpe)
    metric = MetricDef.objects.create(organization=org, code=f"{code}_m", name=f"Ukazatel {code}",
                                      family=TestFamily.FORCE_PLATE, unit="cm", mdc=1.0,
                                      trial_cv_limit=10)
    ProtocolMetric.objects.create(protocol=protocol, metric=metric, is_primary=True)
    return protocol, metric


def _measure(run, metric, *values):
    for n, value in enumerate(values, start=1):
        trial = Trial.objects.create(protocol_run=run, number=n)
        Measurement.objects.create(trial=trial, metric=metric, value=value)


@pytest.fixture
def den(org):
    """Florbal s baterií CMJ (s RPE) + IMTP, klient a dnešní testovací den jen s CMJ."""
    sport = Sport.objects.create(organization=org, name="Florbal", code="florbal")
    cmj, cmj_m = _protocol(org, "cmj", rpe=True)
    imtp, imtp_m = _protocol(org, "imtp")
    battery = TestBattery.objects.create(organization=org, sport=sport)
    battery.items.create(protocol=cmj, order=1)
    battery.items.create(protocol=imtp, order=2)
    subject = Subject.objects.create(organization=org, code="FTVS-0001", sport=sport)
    session = TestSession.objects.create(organization=org, subject=subject, date=timezone.localdate())
    run = ProtocolRun.objects.create(session=session, protocol=cmj)
    rpe = Questionnaire.objects.create(organization=None, code=questionnaires.RPE, name="RPE")
    Question.objects.create(questionnaire=rpe, code="rpe", text="RPE", order=1)
    return {"sport": sport, "cmj": cmj, "cmj_m": cmj_m, "imtp": imtp, "imtp_m": imtp_m,
            "subject": subject, "session": session, "run": run, "rpe": rpe}


def _steps(client, session):
    page = client.get(reverse("session_detail", args=[session.pk]))
    assert page.status_code == 200
    return {s["title"]: s for s in page.context["steps"]}, page.context["next_step"], page


def test_testovaci_den_vede_kroky(org, den):
    lab, client = _user(org, Role.LAB, "laborant")
    session, run = den["session"], den["run"]

    steps, nxt, page = _steps(client, session)
    assert list(steps) == ["Testy podle baterie", "Prostředí a únava", "Hodnoty", "RPE", "Kontrola", "Zpráva",
                           "Doporučení z minula"]
    assert nxt["title"] == "Testy podle baterie" and "chybí IMTP" in nxt["text"]
    assert "Postup dne" in page.content.decode() and 'id="nova-zprava"' in page.content.decode()
    assert steps["Prostředí a únava"]["optional"] and not steps["RPE"]["optional"]

    imtp_run = ProtocolRun.objects.create(session=session, protocol=den["imtp"])
    steps, nxt, _ = _steps(client, session)
    assert steps["Testy podle baterie"]["done"]
    assert nxt["title"] == "Hodnoty" and nxt["count"] == 2
    assert nxt["url"] == reverse("run_entry", args=[run.pk])  # první v pořadí baterie

    _measure(run, den["cmj_m"], 30, 31, 30.5)
    steps, nxt, _ = _steps(client, session)
    assert nxt["title"] == "Hodnoty" and nxt["url"] == reverse("run_entry", args=[imtp_run.pk])

    _measure(imtp_run, den["imtp_m"], 2000, 2050, 1990)
    steps, nxt, _ = _steps(client, session)
    assert steps["Hodnoty"]["done"] and steps["Kontrola"]["done"]
    assert nxt["title"] == "RPE" and "CMJ" in nxt["text"] and nxt["url"] == "#dotazniky"

    question = den["rpe"].questions.get()
    questionnaires.save(session, den["rpe"], {question: 7}, run=run,
                        source=QuestionnaireResponse.Source.OPERATOR)
    steps, nxt, _ = _steps(client, session)
    assert steps["RPE"]["done"] and nxt["title"] == "Zpráva"
    assert nxt["url"] == "#nova-zprava" and nxt["button"] == "Připravit zprávu"

    report = report_services.build_draft(session, user=lab, audience=Audience.ATHLETE)
    steps, nxt, _ = _steps(client, session)
    assert nxt["title"] == "Zpráva" and nxt["url"] == reverse("report_detail", args=[report.pk])
    report_services.release(report, user=lab)
    steps, nxt, _ = _steps(client, session)
    assert steps["Zpráva"]["done"] and nxt["title"] == "Prostředí a únava"  # jen volitelné zbývá

    session.temperature_c = 21
    session.save()
    steps, nxt, page = _steps(client, session)
    assert nxt is None and "vše hotovo" in page.content.decode()


def test_testovaci_den_kontrola_nestabilnich_pokusu(org, den):
    _, client = _user(org, Role.LAB, "laborant")
    session, run = den["session"], den["run"]
    ProtocolRun.objects.create(session=session, protocol=den["imtp"])
    _measure(run, den["cmj_m"], 10, 40, 25)
    steps, nxt, page = _steps(client, session)
    assert not steps["Kontrola"]["done"] and "liší víc" in steps["Kontrola"]["text"]
    assert steps["Kontrola"]["url"] == "#pokusy" and 'id="pokusy"' in page.content.decode()


def test_stranka_zpravy_se_zepta_nez_vyda(org, den):
    """Místo postupu o šesti krocích tři otázky; co chybí, připomene až tlačítko Vydat."""
    lab, client = _user(org, Role.LAB, "laborant")
    access.grant(lab, reports_release=True)
    session, run = den["session"], den["run"]
    _measure(run, den["cmj_m"], 30, 31, 30.5)
    report = report_services.build_draft(session, user=lab)
    url = reverse("report_detail", args=[report.pk])
    release = reverse("report_release", args=[report.pk])
    page = client.get(url).content.decode()
    for question in ("1. Co je hlavní?", "2. Co má dělat?", "3. Komu zpráva půjde?"):
        assert question in page
    # lékař bez souhlasu nejde ani zaškrtnout
    doctor = page.split('data-ctenar-radek="lekar"')[1].split("</label>")[0]
    assert "disabled" in doctor and "chybí souhlas klienta" in doctor

    # číslo bez opory a chybějící doporučení: otázka, ne zákaz – text se neztratí
    form = formular(report, summary="Výskok 99 cm je skvělý.")
    page = client.post(release, form)
    assert page.status_code == 200
    text = page.content.decode().split("data-dotaz")[1].split("</div>")[0]
    assert "Zpráva neříká, co má klient dělat." in text and "99" in text
    report.refresh_from_db()
    assert report.is_editable and report.summary == "Výskok 99 cm je skvělý."
    assert "Vydat přesto" in page.content.decode()
    # doplněné doporučení a opravené číslo: vydá se bez ptaní
    form = formular(report, summary="Výskok je skvělý.", custom_note="Odpočinek.")
    response = client.post(release, form)
    assert response.status_code == 302
    report.refresh_from_db()
    assert report.status == Report.Status.RELEASED and "Odpočinek." in report.rendered_html


def test_vydana_zprava_pro_lekare_vede_k_predani(org, den):
    lab, client = _user(org, Role.LAB, "laborant")
    access.grant(lab, reports_release=True)
    _measure(den["run"], den["cmj_m"], 30, 31, 30.5)
    Consent.objects.create(subject=den["subject"], scope=Consent.Scope.REPORT_HANDOVER,
                           granted_on=timezone.localdate())
    report = report_services.build_draft(den["session"], user=lab)
    client.post(reverse("report_release", args=[report.pk]),
                formular(report, komu=["sportovec", "lekar"], custom_note="Odpočinek."))
    doctor = Report.objects.get(audience=Audience.CLINICIAN)
    page = client.get(reverse("report_detail", args=[doctor.pk])).content.decode()
    assert 'id="predani"' in page and "Zapsat předání" in page and "zatím nepředaná" in page
    report_services.deliver(doctor, recipient="AKESO", channel="handover", user=lab)
    page = client.get(reverse("report_detail", args=[doctor.pk])).content.decode()
    assert "předaná: AKESO" in page
    # u klientovy zprávy se nic předávat nemá
    report.refresh_from_db()
    page = client.get(reverse("report_detail", args=[report.pk])).content.decode()
    assert 'id="predani"' not in page and "Komu zpráva šla" in page
