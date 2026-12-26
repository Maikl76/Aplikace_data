"""
Sekce Klienti: seznam, karta a formulář dělají, co říkají.

- seznam ukáže všechny klienty (první tři sta hned, zbytek na kliknutí) a počítá jen dny, kdy se
  opravdu měřilo; po návratu z karty zůstane stejný výběr;
- tlačítko vidí jen účet, který ho smí použít;
- plán a cíl nejde nastavit do minulosti; pozvánka při výpadku pošty nespadne;
- odvolaný souhlas neplatí, ani když je v evidenci dvakrát;
- klient vedený jen pod kódem jde upravit bez jména.
"""

from datetime import date, timedelta

import pytest
from cryptography.fernet import Fernet
from django.test import Client
from django.utils import timezone

from apps.catalog.models import Direction, MetricDef, Protocol, TestKind
from apps.core import access
from apps.core.models import Organization, Role, User
from apps.measurements.models import Measurement, ProtocolRun, TestSession, Trial
from apps.subjects import accounts, goals, search, services, views
from apps.subjects.models import (
    AccountInvitation,
    Consent,
    Goal,
    Sport,
    Subject,
    SubjectIdentity,
)

DNES = timezone.localdate()


@pytest.fixture
def lab(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    sport = Sport.objects.create(organization=org, name="Tenis", code="tenis")
    return {"org": org, "sport": sport, "client": _client(org, Role.LAB, "lab")}


def _client(org, role, name, **rights):
    user = User.objects.create(username=name, organization=org, role=role)
    if rights:
        access.grant(user, **rights)
    client = Client()
    client.force_login(user)
    client.user = user
    return client


def _klient(lab, name="Jana Nováková", **extra):
    first, last = name.split()
    return services.create_subject(lab["org"], {
        "first_name": first, "last_name": last, "birth_date": date(2000, 5, 20), "sex": "F",
        "sport": lab["sport"], "level": "trained", "consents": ["testing"], **extra})


def _den(lab, subject, day, value=None):
    session = TestSession.objects.create(organization=lab["org"], subject=subject, date=day)
    if value is not None:
        run = ProtocolRun.objects.create(session=session, protocol=Protocol.objects.get_or_create(
            code="skok", defaults={"name": "Skok"})[0])
        Measurement.objects.create(trial=Trial.objects.create(protocol_run=run, number=1),
                                   value=value, metric=_metrika())
    return session


def _metrika(**extra):
    return MetricDef.objects.get_or_create(code="vyska", defaults={
        "name": "Výška výskoku", "unit": "cm", **extra})[0]


def _hlasky(response) -> str:
    return " ".join(str(m) for m in response.context["messages"])


# --- seznam --------------------------------------------------------------------------------------

def test_dlouhy_seznam_rekne_kolik_jich_je_a_ukaze_vsechny(lab, monkeypatch):
    monkeypatch.setattr(views, "LIST_ROWS", 3)
    for i in range(5):
        Subject.objects.create(organization=lab["org"], code=f"FTVS-{i:04d}", sport=lab["sport"],
                               next_test_date=DNES + timedelta(days=3))
    page = lab["client"].get("/klienti/").content.decode()
    assert page.count('class="cursor-pointer"') == 3 and "Zobrazeno 3 z 5 klientů" in page
    assert "jen na řadě (5)" in page                       # počítá se ze všech, ne ze zobrazených
    page = lab["client"].get("/klienti/?vse=1").content.decode()
    assert page.count('class="cursor-pointer"') == 5 and "Zobrazeno" not in page
    page = lab["client"].get("/klienti/?na_rade=1&vse=1").content.decode()
    assert page.count('class="cursor-pointer"') == 5
    # hledání najde i toho, kdo mezi prvními není, a počet na řadě na filtru nezávisí
    page = lab["client"].get("/klienti/?q=0004").content.decode()
    assert "FTVS-0004" in page and "jen na řadě (5)" in page


def test_naplanovany_den_se_nepocita_jako_mereni(lab):
    subject = _klient(lab)
    _den(lab, subject, date(2026, 3, 1), 30)
    _den(lab, subject, date(2026, 4, 1), 31)
    _den(lab, subject, DNES + timedelta(days=20))
    druhy = _klient(lab, "Petra Malá")
    _den(lab, druhy, date(2026, 5, 1), 30)
    bez = _klient(lab, "Karla Nová")
    _den(lab, bez, DNES)
    radky = {s.code: s for s in search.annotate(Subject.objects.all(), lab["client"].user)}
    assert (radky[subject.code].pocet_mereni, radky[subject.code].posledni_mereni) == (
        2, date(2026, 4, 1))
    assert (radky[bez.code].pocet_mereni, radky[bez.code].posledni_mereni) == (0, None)
    # našeptávač bez dotazu: naposledy měření, ne naplánovaní
    assert [s.pk for s in search.search(lab["client"].user, "")][:2] == [druhy.pk, subject.pk]
    page = lab["client"].get("/klienti/").content.decode()
    bunka = '<td class="tabular-nums">{:%d.%m.%Y}</td>'
    assert bunka.format(date(2026, 4, 1)) in page
    assert bunka.format(DNES + timedelta(days=20)) not in page


def test_filtr_zustane_v_adrese_a_vysek_neni_cela_stranka(lab):
    _klient(lab)
    response = lab["client"].get("/klienti/?q=nov&sport=&produkt=", headers={"HX-Request": "true"})
    assert response["HX-Replace-Url"] == "/klienti/?q=nov"
    assert "HX-Request" in response["Vary"] and "<html" not in response.content.decode()
    cela = lab["client"].get("/klienti/?q=nov")
    assert "HX-Request" in cela["Vary"] and 'value="nov"' in cela.content.decode()
    assert lab["client"].get("/klienti/?q=", headers={"HX-Request": "true"})[
        "HX-Replace-Url"] == "/klienti/"


def test_horni_hledani_oznaci_neaktivniho_a_da_ho_na_konec(lab):
    stary, novy = _klient(lab, "Jana Nováková"), _klient(lab, "Jan Novák")
    services.set_active(stary, False)
    page = lab["client"].get("/klienti/hledat/?q=nov").content.decode()
    assert page.index(novy.code) < page.index(stary.code) and page.count("neaktivní") == 1


def test_prazdny_seznam_nerika_ze_nikdo_neodpovida_hledani(lab):
    assert "Zatím tu nikdo není" in lab["client"].get("/klienti/").content.decode()
    assert "Nikdo neodpovídá hledání" in lab["client"].get("/klienti/?q=x").content.decode()


# --- tlačítka podle práv -------------------------------------------------------------------------

@pytest.mark.parametrize(("names", "edit"), [(True, False), (False, True), (True, True), (False, False)])
def test_tuzka_a_novy_klient_jen_kdo_je_smi_pouzit(lab, names, edit):
    subject = _klient(lab)
    client = _client(lab["org"], Role.LAB, "kolega", names=names, subjects_edit=edit)
    karta = client.get(f"/klienti/{subject.pk}/").content.decode()
    assert ('title="Upravit údaje klienta' in karta) is edit
    assert client.get(f"/klienti/{subject.pk}/upravit/").status_code == (200 if edit else 302)
    seznam = client.get("/klienti/").content.decode()
    assert ("Nový klient</a>" in seznam) is (names and edit)
    assert client.get("/klienti/novy/").status_code == (200 if names and edit else 302)


def test_zprava_a_dnesni_testovani_jen_kdo_je_smi_zalozit(lab):
    subject = _klient(lab)
    _den(lab, subject, date(2026, 3, 1), 30)
    for client, smi in ((lab["client"], True), (_client(lab["org"], Role.RESEARCHER, "v"), False)):
        assert ("Zpráva z posledního měření" in client.get(
            f"/klienti/{subject.pk}/").content.decode()) is smi
        assert ("Založit dnešní testování" in client.get(
            f"/klienti/{subject.pk}/dnes/").content.decode()) is smi


def test_vysetreni_zapise_i_kolega_ktery_nevidi_jmena(lab):
    subject = _klient(lab)
    url = f"/klienti/{subject.pk}/vysetreni/nove/"
    for i, (exams, edit, stav) in enumerate(((True, True, 200), (True, False, 403), (False, True, 403))):
        client = _client(lab["org"], Role.LAB, f"k{i}", names=False, exams=exams, subjects_edit=edit)
        assert client.get(url).status_code == stav, (exams, edit)
        nabidka = "Zapsat vyšetření" in client.get(f"/klienti/{subject.pk}/").content.decode()
        assert nabidka is (stav == 200), (exams, edit)


# --- plán, cíl, pozvánka, souhlasy ---------------------------------------------------------------

def test_termin_ani_cil_nejde_dat_do_minulosti(lab):
    subject, vcera = _klient(lab), (DNES - timedelta(days=1)).isoformat()
    page = lab["client"].post(f"/klienti/{subject.pk}/plan/", {"rezim": "datum", "datum": vcera},
                              follow=True)
    subject.refresh_from_db()
    assert "v minulosti" in _hlasky(page) and subject.next_test_date is None
    lab["client"].post(f"/klienti/{subject.pk}/plan/", {"rezim": "datum", "datum": DNES.isoformat()})
    subject.refresh_from_db()
    assert subject.next_test_date == DNES

    protocol = Protocol.objects.create(code="skok", name="Skok")
    metric = _metrika()
    protocol.protocol_metrics.create(metric=metric, is_primary=True)
    url = f"/klienti/{subject.pk}/cil/"
    for data, proc in (({"cil": "40", "do": vcera}, "v minulosti"), ({"cil": "nan"}, "jako číslo"),
                       ({"cil": "inf"}, "jako číslo"), ({"cil": ""}, "jako číslo")):
        page = lab["client"].post(url, {"metrika": metric.pk, **data}, follow=True)
        assert proc in _hlasky(page) and not Goal.objects.exists(), data
    lab["client"].post(url, {"metrika": metric.pk, "cil": "40,5", "do": DNES.isoformat()})
    assert Goal.objects.get().target_value == 40.5


def test_nesplneny_cil_u_casu_nerika_pod_cilem(db):
    metric = MetricDef(name="Sprint", unit="s", decimals=2, direction=Direction.LOWER, code="s30")
    goal = Goal(metric=metric, target_value=4.5, subject=Subject(code="X"))
    points = [(date(2026, 1, 1), 4.4), (date(2026, 6, 1), 4.9)]
    text = goals.Progress(goal, points).text()
    assert "Splněno už 01.01.2026, poslední měření cíl nesplňuje." in text


def test_plan_klienta_bez_sportu_neposila_do_balicku(lab):
    kind = TestKind.objects.create(code="fp", name="Force plate")
    subject = _klient(lab, sport=None, products=[kind])
    page = lab["client"].get(f"/klienti/{subject.pk}/").content.decode()
    assert "nastavte klientovi vlastní interval nebo termín" in page
    assert "podle balíčku pro sport" not in page and "bez pravidelného opakování" in page


def test_pozvanka_pri_vypadku_posty_nespadne(lab, settings, monkeypatch):
    settings.EMAIL_HOST = "posta.example"
    subject = _klient(lab, email="jana@example.cz")
    invitation = accounts.create_invitation(subject, "athlete", user=lab["client"].user)

    def vypadek(*args, **kwargs):
        raise ConnectionRefusedError

    monkeypatch.setattr("django.core.mail.send_mail", vypadek)
    page = lab["client"].post(f"/klienti/{subject.pk}/pozvanka/{invitation.pk}/",
                              {"akce": "email"}, follow=True)
    assert page.status_code == 200 and "nepodařilo odeslat" in _hlasky(page)


@pytest.mark.parametrize(("kind", "text"), [("athlete", "Pozvánka pro klienta <strong>"),
                                            ("guardian", "Pozvánka pro zákonného zástupce klienta <strong>")])
def test_pozvanka_je_cesky(lab, kind, text):
    invitation = accounts.create_invitation(_klient(lab), kind, user=None)
    page = Client().get(f"/ucet/pozvanka/{invitation.token}/").content.decode()
    assert text in page and AccountInvitation.objects.count() == 1


def test_odvolany_souhlas_neplati_ani_kdyz_je_dvakrat(lab):
    subject = _klient(lab)
    Consent.objects.create(subject=subject, scope="testing", granted_on=DNES, note="objednávka")
    assert subject.consents.filter(scope="testing").count() == 2
    lab["client"].post(f"/klienti/{subject.pk}/upravit/", {
        "first_name": "Jana", "last_name": "Nováková", "birth_date": "2000-05-20", "sex": "F",
        "sport": lab["sport"].pk, "level": "trained", "consents": ["longitudinal"]})
    assert not Consent.has(subject, "testing") and Consent.has(subject, "longitudinal")


# --- formulář ------------------------------------------------------------------------------------

def _udaje(lab, **extra):
    return {"sex": "F", "sport": lab["sport"].pk, "level": "trained", "consents": ["testing"], **extra}


def test_klient_jen_pod_kodem_jde_upravit_bez_jmena(lab):
    subject = Subject.objects.create(organization=lab["org"], code="FTVS-0009")
    url = f"/klienti/{subject.pk}/upravit/"
    assert "Jméno doplnit nemusíte" in lab["client"].get(url).content.decode()
    lab["client"].post(url, _udaje(lab, category="dorost"))
    subject.refresh_from_db()
    assert (subject.category, subject.sport) == ("dorost", lab["sport"])
    assert Consent.has(subject, "testing") and not SubjectIdentity.objects.exists()
    # napůl vyplněné jméno se neuloží
    page = lab["client"].post(url, _udaje(lab, first_name="Jana")).content.decode()
    assert page.count("nechte jméno, příjmení, datum narození") == 2
    assert not SubjectIdentity.objects.exists()
    lab["client"].post(url, _udaje(lab, first_name="Jana", last_name="Nová", birth_date="2001-02-03"))
    assert SubjectIdentity.objects.get().full_name == "Jana Nová"
    # jakmile jméno má, je zase povinné
    page = lab["client"].post(url, _udaje(lab)).content.decode()
    assert "Toto pole je třeba vyplnit" in page
    assert SubjectIdentity.objects.get().full_name == "Jana Nová"


def test_novy_sport_nabidne_jen_tomu_kdo_ho_smi_zalozit(lab):
    page = lab["client"].get("/klienti/novy/").content.decode()
    assert 'name="new_sport"' not in page and "Nový sport přidává správce" in page
    osoba = _udaje(lab, first_name="Ota", last_name="Nový", birth_date="2000-01-01", new_sport="Curling")
    lab["client"].post("/klienti/novy/", osoba)
    assert not Sport.objects.filter(name="Curling").exists()
    spravce = _client(lab["org"], Role.ADMIN, "sp")
    assert 'name="new_sport"' in spravce.get("/klienti/novy/").content.decode()
    spravce.post("/klienti/novy/", {**osoba, "last_name": "Druhý"})
    assert Sport.objects.filter(name="Curling").exists()


def test_chyba_se_ukaze_u_kazdeho_pole(lab):
    page = lab["client"].post("/klienti/novy/", _udaje(
        lab, first_name="Ota", last_name="Nový", birth_date="2000-01-01", sport="999999",
        category="x" * 80)).content.decode()
    assert "Vyberte platnou možnost" in page or "není z nabízených" in page or "není jednou z" in page
    assert "nejvýše 60 znaků" in page
