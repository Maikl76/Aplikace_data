"""
Živá verze zprávy v portálu: tytéž bloky jako tisková zpráva, pro telefon –
karty klíčových ukazatelů se změnou proti chybě měření, interaktivní grafy,
vysvětlivky na dotek. Zmrazí se při vydání; portál klienta i trenéra ukáže
živou verzi, PDF a na požádání tiskovou podobu. Starší zpráva bez živé verze
se ukáže jako dřív.
"""

from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from django.test import Client
from django.urls import reverse

from apps.core import access
from apps.core.models import Organization, Role, User
from apps.measurements.models import Measurement, ProtocolRun, TestSession
from apps.reports import services
from apps.reports.models import Audience, Report
from apps.subjects.models import Sharing
from tests.test_koncept_a_doruceni import _account, _day, _measure, _user
from tests.zpravy import podrobna


@pytest.fixture
def org(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    return Organization.objects.create(name="FTVS", short_name="ftvs")


def _two_days(org):
    d = _day(org)
    earlier = TestSession.objects.create(organization=org, subject=d["subject"],
                                         date=d["session"].date - timedelta(days=60))
    _measure(ProtocolRun.objects.create(session=earlier, protocol=d["cmj"]), d["cmj_m"], 30)
    _measure(ProtocolRun.objects.create(session=earlier, protocol=d["imtp"]), d["imtp_m"], 50)
    _measure(d["run_cmj"], d["cmj_m"], 33)          # +3 cm, MDC 1 → skutečné zlepšení
    _measure(d["run_imtp"], d["imtp_m"], 50.4)      # +0,4 → v pásmu chyby měření
    return d


def _clients(d):
    _, athlete = _account(d["subject"])
    coach = User.objects.create(username="trener", organization=d["subject"].organization,
                                role=Role.COACH)
    Sharing.objects.create(subject=d["subject"], coach=coach, status=Sharing.Status.ACTIVE)
    athlete_client, coach_client = Client(), Client()
    athlete_client.force_login(athlete)
    coach_client.force_login(coach)
    return athlete_client, coach_client


def test_vydani_zmrazi_zivou_verzi_s_kartami_a_grafy(org):
    lab, _ = _user(org, Role.LAB, "laborant")
    access.grant(lab, reports_release=True)
    d = _two_days(org)
    # krátká: to hlavní, výsledky ve větách a pod nimi všechny naměřené hodnoty k rozkliknutí
    short = services.build_draft(d["session"], user=lab, audience=Audience.COACH)
    services.release(short, user=lab)
    web = short.rendered_web
    assert "data-ziva-zprava" in web and "data-hlavni" in web
    assert "Proti minulému měření skutečné zlepšení o 3" in web and "bez skutečné změny" in web
    assert "Všechny naměřené hodnoty" in web and "zz-chip" not in web
    # podrobná: karty s proužkem chyby měření a grafy
    report = services.release(podrobna(services.build_draft(d["session"], user=lab)), user=lab)
    web = report.rendered_web
    assert "data-ziva-zprava" in web and "zz-hero" in web
    # karta klíčového ukazatele: hodnota, změna, šum nebo skutečná změna
    assert "Ukazatel cmj" in web and "zz-chip better" in web and "zz-chip noise" in web
    assert "chyba měření ±1" in web and "Je změna skutečná?" in web
    # interaktivní graf vývoje (plotly.js jako na kartě klienta)
    assert 'class="js-graf"' in web and "-data-dark" in web
    # zmrazená: pozdější oprava hodnoty ji nezmění
    Measurement.objects.filter(trial__protocol_run=d["run_cmj"]).update(value=40)
    report.refresh_from_db()
    assert report.rendered_web == web


def test_portal_sportovce_a_trenera_ukaze_zivou_verzi_pdf_a_tisk(org):
    lab, _ = _user(org, Role.LAB, "laborant")
    access.grant(lab, reports_release=True)
    d = _two_days(org)
    athlete, coach = _clients(d)
    for_athlete = services.release(services.build_draft(d["session"], user=lab,
                                                        audience=Audience.ATHLETE), user=lab)
    for_coach = services.release(services.build_draft(d["session"], user=lab,
                                                      audience=Audience.COACH), user=lab)
    url = reverse("portal_report", args=[d["subject"].pk, for_athlete.pk])
    page = athlete.get(url).content.decode()
    assert "data-ziva-zprava" in page and "Tisková podoba" in page and "plotly" in page
    assert reverse("portal_subject", args=[d["subject"].pk]) in page
    printed = athlete.get(url + "?tisk=1").content.decode()
    assert "<!DOCTYPE html>" in printed
    assert "data-ziva-zprava" not in printed
    # tisková podoba v portálu je čitelná i na telefonu a má lištu zpět na zprávu a tisk;
    # uložená (zmrazená) podoba zprávy se tím nemění
    assert 'name="viewport"' in printed and "Vytisknout nebo uložit jako PDF" in printed
    assert f'<a href="{url}">← Zpět na zprávu</a>' in printed
    for_athlete.refresh_from_db()
    assert "lista-obrazovka" not in for_athlete.rendered_html
    assert 'name="viewport"' not in for_athlete.rendered_html
    coach_page = coach.get(reverse("coach_report", args=[d["subject"].pk, for_coach.pk]))
    assert coach_page.status_code == 200 and "data-ziva-zprava" in coach_page.content.decode()
    # trenér zprávu pro klienta neotevře (a obráceně)
    assert coach.get(reverse("coach_report", args=[d["subject"].pk, for_athlete.pk])).status_code == 404


def test_starsi_zprava_bez_zive_verze_jako_driv(org):
    lab, _ = _user(org, Role.LAB, "laborant")
    access.grant(lab, reports_release=True)
    d = _two_days(org)
    athlete, _ = _clients(d)
    report = services.release(services.build_draft(d["session"], user=lab,
                                                   audience=Audience.ATHLETE), user=lab)
    Report.objects.filter(pk=report.pk).update(rendered_web="")
    page = athlete.get(reverse("portal_report", args=[d["subject"].pk, report.pk])).content.decode()
    assert "<!DOCTYPE html>" in page and "data-ziva-zprava" not in page
    # bez živé verze (starší nebo genetická zpráva) vede lišta rovnou zpět do portálu
    back = reverse("portal_subject", args=[d["subject"].pk])
    assert f'<a href="{back}">← Zpět</a>' in page and 'name="viewport"' in page


def test_tiskova_podoba_na_obrazovce_nabidne_pdf_jen_kdyz_existuje():
    html = "<html><head><title>x</title></head><body><h1>Zpráva</h1></body></html>"
    with_pdf = services.screen_html(html, back_url="/muj/1/", pdf_url="/muj/1/zprava/2/pdf/")
    assert '<a href="/muj/1/zprava/2/pdf/">Stáhnout PDF</a>' in with_pdf
    assert with_pdf.index("lista-obrazovka") < with_pdf.index("<h1>Zpráva</h1>")
    without = services.screen_html(html, back_url="/muj/1/")
    assert "Stáhnout PDF" not in without and "Vytisknout nebo uložit jako PDF" in without
    # lišta se netiskne
    assert "@media print { .lista-obrazovka { display: none; } }" in without


def test_nahled_zive_verze_v_aplikaci(org, settings):
    lab, client = _user(org, Role.LAB, "laborant")
    d = _two_days(org)
    report = services.build_draft(d["session"], user=lab, audience=Audience.COACH)
    detail = client.get(reverse("report_detail", args=[report.pk])).content.decode()
    assert "zive=1" in detail and "Takhle zprávu dostane" in detail
    page = client.get(reverse("report_preview", args=[report.pk]) + "?zive=1").content.decode()
    # v rámečku vedle formuláře je jen zpráva, bez nabídky aplikace
    assert "data-ziva-zprava" in page and "nav-link" not in page
    assert "Zatím nevydaná" in page
    # celá zpráva v samostatném okně má lištu s tiskem; náhled ve skladateli (bez ?okno) ne
    assert "?okno=1" in detail
    window = client.get(reverse("report_preview", args=[report.pk]) + "?okno=1").content.decode()
    assert "Vytisknout nebo uložit jako PDF" in window and "← Zpět na stránku zprávy" in window
    assert reverse("report_detail", args=[report.pk]) in window
    assert "lista-obrazovka" not in client.get(reverse("report_preview", args=[report.pk])).content.decode()
    # lékař účet nemá – jeho náhled je tisková podoba, ne živá verze
    script = (settings.BASE_DIR / "static/js/zprava.js").read_text(encoding="utf-8")
    assert '(kdo === "lekar" || nahled.dataset.zive === "0" ? "" : "&zive=1")' in script


def test_vydana_zprava_bez_zive_verze_se_v_aplikaci_neprepocita(org):
    """Vydaná zpráva je zmrazená: bez uložené živé verze se ukáže tisková podoba, ne přepočet."""
    lab, client = _user(org, Role.LAB, "laborant")
    access.grant(lab, reports_release=True)
    d = _two_days(org)
    report = services.release(services.build_draft(d["session"], user=lab,
                                                   audience=Audience.ATHLETE), user=lab)
    Report.objects.filter(pk=report.pk).update(rendered_web="")
    detail = client.get(reverse("report_detail", args=[report.pk])).content.decode()
    assert "zive=1" not in detail
    page = client.get(reverse("report_preview", args=[report.pk]) + "?zive=1").content.decode()
    assert "data-ziva-zprava" not in page and "<!DOCTYPE html>" in page
    # se zmrazenou živou verzí odkaz je a ukáže právě ji
    Report.objects.filter(pk=report.pk).update(rendered_web='<article data-ziva-zprava>zmrazeno</article>')
    detail = client.get(reverse("report_detail", args=[report.pk])).content.decode()
    assert "zive=1" in detail
    page = client.get(reverse("report_preview", args=[report.pk]) + "?zive=1").content.decode()
    assert "zmrazeno" in page
