"""
Dávka 11: přístupy. Role je šablona, přístup se nastavuje u účtu: rozsah
dat (sporty, týmy, jména, genetika, vyšetření, objednávky) a oprávnění
(měření, klienti, koncepty, vydávání, nastavení, exporty, články).
Laborant vidí jen přidělené sporty a nevydává; metodik vydává pro své
sporty bez jmen; správce vše. Jeden modul rozhoduje, for_user filtruje,
middleware hlídá sekce.
"""

import importlib
import re
from datetime import date

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.catalog.models import MetricDef, Norm, Protocol, TestBattery, TestFamily
from apps.core import access, attention, colleagues
from apps.core.models import Access, AuditLog, Organization, Role, User
from apps.ingest import services as ingest
from apps.ingest.models import ImportBatch, StagedMeasurement
from apps.measurements.models import TestSession
from apps.reports import services as report_services
from apps.reports.models import Audience, Report
from apps.rules.models import Rule
from apps.subjects.models import Sport, Subject, SubjectIdentity, Team
from tests.test_tym import zmer
from tests.test_zaloha_a_importy import _batch


@pytest.fixture
def lab(db, settings):
    """Dva sporty, v každém sportovkyně s měřením; správce."""
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    florbal = Sport.objects.create(organization=org, code="florbal", name="Florbal")
    hokej = Sport.objects.create(organization=org, code="hokej", name="Hokej")
    subjects = {}
    for code, sport, name in (("FTVS-0001", florbal, "Flora"), ("FTVS-0002", hokej, "Hana")):
        s = Subject.objects.create(organization=org, code=code, sport=sport, sex="F",
                                   birth_year=2000)
        identity = SubjectIdentity.objects.create(subject=s)
        identity.set_names(name, "Testová")
        identity.save()
        zmer(s, date(2026, 3, 1), "cmj_height", [30.0, 31.0])
        subjects[code] = s
    admin = User.objects.create(username="spravce", organization=org, role=Role.ADMIN,
                                is_staff=True)
    return {"org": org, "florbal": florbal, "hokej": hokej, "admin": admin, **subjects}


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _user(org, role, username, **grant):
    user = User.objects.create(username=username, organization=org, role=role)
    if grant:
        access.grant(user, **grant)
    return user


def test_sablony_roli_a_spravce_ma_vse(lab):
    admin = lab["admin"]
    assert all(access.can(admin, key) for key in access.FLAGS) and access.manage(admin)
    laborant = _user(lab["org"], Role.LAB, "laborant")
    assert access.can(laborant, "measure") and access.can(laborant, "names")
    assert not access.can(laborant, "reports_release") and not access.can(laborant, "genetics")
    metodik = _user(lab["org"], Role.METHODOLOGIST, "metodik")
    assert access.can(metodik, "reports_release") and access.can(metodik, "settings_sports")
    assert not access.can(metodik, "names") and not access.can(metodik, "measure")
    assert not metodik.sees_identity and laborant.sees_identity
    researcher = _user(lab["org"], Role.RESEARCHER, "vyzkum")
    assert not any(access.can(researcher, key) for key in access.FLAGS)
    assert access.scope(laborant) is None            # bez nastavení: všechny sporty
    assert access.line(laborant) == "Laborant · všichni klienti se jmény"
    assert access.line(admin) == "Správce · může všechno"
    assert access.line(researcher) == "Výzkumník · všichni klienti bez jmen"


def test_rozsah_po_sportech_filtruje_vsude(lab):
    org, flora, hana = lab["org"], lab["FTVS-0001"], lab["FTVS-0002"]
    laborant = _user(org, Role.LAB, "laborant")
    profile = access.grant(laborant, all_sports=False)
    profile.sports.set([lab["florbal"]])
    access.forget(laborant)
    assert access.scope(laborant).sports == frozenset({lab["florbal"].pk})
    assert access.sees_subject(laborant, flora) and not access.sees_subject(laborant, hana)

    assert set(Subject.objects.for_user(laborant)) == {flora}
    assert set(Sport.objects.for_user(laborant)) == {lab["florbal"]}
    assert set(TestSession.objects.for_user(laborant)) == set(flora.sessions.all())
    client = _client(laborant)
    assert client.get(reverse("subject_detail", args=[flora.pk])).status_code == 200
    assert client.get(reverse("subject_detail", args=[hana.pk])).status_code == 404
    page = client.get(reverse("subject_list")).content.decode()
    assert "Flora" in page and "Hana" not in page
    assert "FTVS-0002" not in client.get(reverse("subject_search") + "?q=Hana").content.decode()
    assert "FTVS-0001" in client.get(reverse("subject_search") + "?q=Flora").content.decode()
    assert "Hokej" not in client.get(reverse("today")).content.decode()
    # sport a tým jiného sportu se sčítají: celý florbal a z hokeje jen Muži
    tym = Team.objects.create(organization=org, name="Muži", sport=lab["hokej"])
    jiny = Team.objects.create(organization=org, name="Dorost", sport=lab["hokej"])
    profile.teams.set([tym])
    access.forget(laborant)
    assert set(Subject.objects.for_user(laborant)) == {flora}
    Subject.objects.filter(pk=hana.pk).update(team=jiny)
    assert set(Subject.objects.for_user(laborant)) == {flora}
    Subject.objects.filter(pk=hana.pk).update(team=tym)
    hana.refresh_from_db()
    assert set(Subject.objects.for_user(laborant)) == {flora, hana}
    assert access.sees_subject(laborant, hana)
    assert set(TestSession.objects.for_user(laborant)) == {*flora.sessions.all(),
                                                           *hana.sessions.all()}
    assert set(Team.objects.for_user(laborant)) == {tym}              # Dorost do výběru nepatří
    assert access.scope_text(laborant) == "Florbal, tým Muži"
    # sport týmu zná kvůli výběrům a nastavení (nový klient do týmu, normy sportu)
    assert set(Sport.objects.for_user(laborant)) == {lab["florbal"], lab["hokej"]}
    assert access.sport_allowed(laborant, lab["hokej"].pk)
    # jen tým, bez sportů
    profile.sports.clear()
    access.forget(laborant)
    assert set(Subject.objects.for_user(laborant)) == {hana}
    # správce vidí vše, nový účet kolegy nic, dokud mu správce nepřidělí sporty
    assert Subject.objects.for_user(lab["admin"]).count() == 2
    novy = colleagues.create_colleague(org, role=Role.LAB, first_name="Nový", last_name="Kolega")
    assert not novy.access.all_sports and not novy.access.configured
    assert not Subject.objects.for_user(novy).exists() and not novy.is_staff


def test_smazany_tym_neotevre_ostatni_klienty(lab):
    """Účet, který vidí jen tým, po jeho smazání nevidí nikoho – ne všechny klienty sportu."""
    org, flora, hana = lab["org"], lab["FTVS-0001"], lab["FTVS-0002"]
    zeny, muzi = [Team.objects.create(organization=org, name=n, sport=lab["florbal"])
                  for n in ("Ženy A", "Muži")]
    Subject.objects.filter(pk=flora.pk).update(team=zeny)

    def vidi(user):
        return set(Subject.objects.for_user(User.objects.get(pk=user.pk)))

    jen_tym = _user(org, Role.LAB, "jen.tym", all_sports=False, configured=True)
    jen_tym.access.teams.set([zeny])
    dva_tymy = _user(org, Role.LAB, "dva.tymy", all_sports=False, configured=True)
    dva_tymy.access.teams.set([zeny, muzi])
    vsichni = _user(org, Role.LAB, "vsichni", configured=True)
    assert vidi(jen_tym) == vidi(dva_tymy) == {flora}

    page = _client(lab["admin"]).post(reverse("workplace_org"), {
        "nazev": org.name, "smazat_tym": zeny.pk}, follow=True).content.decode()
    assert not Team.objects.filter(pk=zeny.pk).exists()
    assert "jen.tym nevidí žádného klienta" in page and "dva.tymy nevidí" not in page
    assert vidi(jen_tym) == vidi(dva_tymy) == set() and vidi(vsichni) == {flora, hana}
    # správce to má na Přehledu, dokud neurčí, koho účet uvidí
    assert access.unconfigured(org) == [jen_tym]
    waiting = [i for i in attention.items(lab["admin"]) if i.key == "pristup"]
    assert [i.title for i in waiting] == ["jen.tym: určete, které klienty uvidí"]
    assert waiting[0].text == "Teď nevidí nikoho."
    assert waiting[0].url == reverse("colleague", args=[jen_tym.pk])


def test_smazany_sport_s_tymy_neotevre_ostatni_klienty(lab):
    """Totéž, když týmy mizí jinudy (administrace) – i když jich účet měl z toho sportu víc."""
    org = lab["org"]
    tenis = Sport.objects.create(organization=org, code="tenis", name="Tenis")
    tymy = [Team.objects.create(organization=org, name=n, sport=tenis) for n in ("U14", "U16")]
    user = _user(org, Role.LAB, "tenis", all_sports=False, configured=True)
    user.access.teams.set(tymy)
    Team.objects.filter(sport=tenis).delete()
    tenis.delete()
    assert not Subject.objects.for_user(User.objects.get(pk=user.pk)).exists()


def test_migrace_rozsahu_zachova_koho_kdo_vidi(lab):
    """Tým dřív zužoval sporty, teď se k nim přičítá: po převodu vidí každý tytéž klienty."""
    from django.apps import apps

    org, flora, hana = lab["org"], lab["FTVS-0001"], lab["FTVS-0002"]
    florbal, hokej = lab["florbal"], lab["hokej"]
    zeny = Team.objects.create(organization=org, name="Ženy", sport=florbal)
    muzi = Team.objects.create(organization=org, name="Muži", sport=hokej)
    Subject.objects.filter(pk=flora.pk).update(team=zeny)
    Subject.objects.filter(pk=hana.pk).update(team=muzi)
    cases = {                          # dřívější nastavení → koho účet viděl
        "vse": (True, [], [], {flora, hana}), "vse.tym": (True, [], [zeny], {flora}),
        "sport": (False, [florbal], [], {flora}), "sport.tym": (False, [florbal, hokej], [muzi], {hana}),
        "mimo": (False, [florbal], [muzi], set()), "nic": (False, [], [], set())}
    users = {}
    for name, (everyone, sports, teams, _) in cases.items():
        users[name] = _user(org, Role.LAB, name, all_sports=everyone)
        users[name].access.sports.set(sports)
        users[name].access.teams.set(teams)
    migration = importlib.import_module("apps.core.migrations.0017_rozsah_sporty_a_tymy")
    migration.forwards(apps, None)
    for name, (*_, seen) in cases.items():
        assert set(Subject.objects.for_user(User.objects.get(pk=users[name].pk))) == seen, name


def test_vydava_metodik_sportu_laborant_jen_koncept(lab):
    org, flora, hana = lab["org"], lab["FTVS-0001"], lab["FTVS-0002"]
    laborant = _user(org, Role.LAB, "laborant")
    metodik = _user(org, Role.METHODOLOGIST, "metodik", all_sports=False)
    metodik.access.sports.set([lab["florbal"]])
    access.forget(metodik)
    report = report_services.build_draft(flora.sessions.get(), user=laborant,
                                         audience=Audience.ATHLETE)
    other = report_services.build_draft(hana.sessions.get(), user=lab["admin"],
                                        audience=Audience.ATHLETE)

    lab_client = _client(laborant)
    assert lab_client.post(reverse("report_release", args=[report.pk])).status_code == 403
    assert Report.objects.get(pk=report.pk).status == Report.Status.DRAFT
    detail = lab_client.get(reverse("report_detail", args=[report.pk])).content.decode()
    assert "Zprávy vydává správce nebo metodik sportu" not in detail   # stránka se otevře

    m_client = _client(metodik)
    assert m_client.get(reverse("report_detail", args=[other.pk])).status_code == 404  # cizí sport
    page = m_client.get(reverse("report_detail", args=[report.pk])).content.decode()
    assert "FTVS-0001" in page and "Flora" not in page                               # bez jmen
    m_client.post(reverse("report_release", args=[report.pk]))
    assert Report.objects.get(pk=report.pk).status == Report.Status.RELEASED
    # metodik neměří: bez tlačítka Nové měření a bez Importu, laborant naopak bez Objednávek
    menu = m_client.get(reverse("dashboard")).content.decode()
    assert 'href="/mereni/novy/"' not in menu and 'href="/import/"' not in menu
    assert m_client.post(reverse("session_create"), {}).status_code == 403
    access.grant(laborant, bookings=False)
    menu = lab_client.get(reverse("dashboard")).content.decode()
    assert 'href="/import/"' in menu and 'href="/objednavky/"' not in menu
    assert lab_client.get(reverse("booking_list")).status_code == 403


def test_sekce_podle_pristupu(lab):
    org, flora = lab["org"], lab["FTVS-0001"]
    laborant = _user(org, Role.LAB, "laborant")
    client = _client(laborant)
    # genetika: texty genů ano, klienti jen s přístupem
    assert client.get("/genetika/").url == reverse("genetics_genes")
    assert client.get(reverse("genetics_genes")).status_code == 200
    assert client.get(reverse("genetics_clients")).status_code == 403
    assert client.get(reverse("genetics_subject", args=[flora.pk])).status_code == 403
    access.grant(laborant, genetics=True)
    assert client.get("/genetika/").url == reverse("genetics_clients")
    assert client.get(reverse("genetics_clients")).status_code == 200
    assert client.get(reverse("genetics_subject", args=[flora.pk])).status_code == 200
    # nastavení: číst ano, měnit ne
    assert client.get(reverse("norms_settings")).status_code == 200
    assert client.get(reverse("norm_new")).status_code == 403
    assert client.post(reverse("sport_list"), {"name": "Tenis"}).status_code == 403
    assert client.get(reverse("mdc_settings")).status_code == 200
    assert client.post(reverse("mdc_settings"), {}).status_code == 403
    # vyšetření a exporty
    assert client.get(reverse("exam_new", args=[flora.pk])).status_code == 200
    access.grant(laborant, exams=False)
    assert client.get(reverse("exam_new", args=[flora.pk])).status_code == 403
    assert "Zapsat vyšetření" not in client.get(reverse("subject_detail", args=[flora.pk])).content.decode()
    TestBattery.objects.create(organization=org, sport=lab["florbal"])
    assert client.get(reverse("team") + "?format=csv").status_code == 403
    access.grant(laborant, exports=True)
    assert client.get(reverse("team") + "?format=csv").status_code == 200
    # správa jen správce
    assert client.get(reverse("colleagues")).status_code == 403
    assert client.get(reverse("workplace_org")).status_code == 403
    assert client.get("/zpravy/ai/").status_code == 403
    metodik = _user(org, Role.METHODOLOGIST, "metodik")
    m_client = _client(metodik)
    assert m_client.get(reverse("norm_new")).status_code == 200
    assert m_client.get(reverse("import_list")).status_code == 403
    assert m_client.post(reverse("subject_new"), {}).status_code == 403


def test_import_mimo_rozsah_se_neulozi(lab):
    org = lab["org"]
    laborant = _user(org, Role.LAB, "laborant", all_sports=False)
    laborant.access.sports.set([lab["florbal"]])
    access.forget(laborant)
    batch = _batch(org, laborant, status=ImportBatch.Status.PARSED, days_old=0)
    assert "noví klienti, které smí založit jen účet, který vidí všechny (1)" in \
        ingest.scope_problem(batch, laborant)
    StagedMeasurement.objects.filter(batch=batch).update(subject=lab["FTVS-0002"])
    assert "klienti, které váš účet nevidí (1)" in ingest.scope_problem(batch, laborant)
    StagedMeasurement.objects.filter(batch=batch).update(subject=lab["FTVS-0001"])
    assert ingest.scope_problem(batch, laborant) == ""
    assert ingest.scope_problem(batch, lab["admin"]) == ""
    # náhledy importů jiných lidí účet s rozsahem nevidí (nesou jména ze souboru)
    cizi = _batch(org, lab["admin"], status=ImportBatch.Status.PARSED, days_old=0, name="b.xlsx")
    assert set(ImportBatch.objects.for_user(laborant)) == {batch}
    assert cizi in ImportBatch.objects.for_user(lab["admin"])


def test_stranka_kolegy_nastavi_pristup(lab):
    org, admin = lab["org"], lab["admin"]
    laborant = _user(org, Role.LAB, "laborant")
    client = _client(admin)
    # starší účet se šablonou role: běží dál, ale správce má určit, koho uvidí
    assert [i.title for i in attention.items(admin) if i.key == "pristup"] == [
        "laborant: určete, které klienty uvidí"]
    page = client.get(reverse("colleagues")).content.decode()
    row = re.search(r'data-ucet="laborant">(.*?)</li>', page, re.S).group(1)
    assert "určete, koho uvidí" in row and "Laborant · všichni klienti se jmény" in row

    url = reverse("colleague", args=[laborant.pk])
    assert _client(laborant).get(url).status_code == 403
    assert "3. Které klienty uvidí?" in client.get(url).content.decode()

    def uloz(role, **data):
        return client.post(url, {"first_name": "Lída", "last_name": "Laborantová", "role": role,
                                 "pro_roli": role, "klienti": "vybrane",
                                 "sporty": [lab["hokej"].pk], "produkty": "vse", **data})

    uloz(Role.LAB, names="on", measure="on", reports_draft="on")
    laborant.refresh_from_db()
    a = Access.objects.get(user=laborant)
    assert a.configured and not a.all_sports and list(a.sports.all()) == [lab["hokej"]]
    assert a.names and a.measure and not a.exams and not a.bookings and not a.reports_release
    assert set(Subject.objects.for_user(laborant)) == {lab["FTVS-0002"]}
    log = AuditLog.objects.filter(action=AuditLog.Action.UPDATE, detail__nastaveni="pristup").get()
    assert log.detail["sporty"] == ["Hokej"] and log.detail["exams"] is False
    assert log.detail["udaje"] == "změněné jméno" and "Laborantová" not in str(log.detail)
    assert not [i for i in attention.items(admin) if i.key == "pristup"]

    # změna role i s oprávněními, která pro ni stránka ukázala
    uloz(Role.METHODOLOGIST, produkty="vybrane", produkt=["force_plate"], reports_release="on",
         settings_tests="on", settings_sports="on")
    laborant = User.objects.get(pk=laborant.pk)   # čerstvý objekt bez zapamatovaného přístupu
    a.refresh_from_db()
    assert laborant.role == Role.METHODOLOGIST and not laborant.is_staff
    assert a.reports_release and a.settings_sports and not a.names and a.families == ["force_plate"]
    assert access.families(laborant) == {"force_plate"}
    assert access.line(laborant) == "Metodik · hokej, bez jmen · odpovídá za Force plate"
    # vlastní roli správce nemění
    client.post(reverse("colleague", args=[admin.pk]), {
        "first_name": "Eva", "last_name": "Správcová", "role": Role.LAB, "pro_roli": Role.LAB,
        "klienti": "nikdo"})
    admin.refresh_from_db()
    assert admin.role == Role.ADMIN and admin.last_name == "Správcová" and admin.is_staff


def test_migrace_zachova_dnesni_chovani(db):
    from django.apps import apps

    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    stary = User.objects.create(username="stary", organization=org, role=Role.LAB, is_staff=True)
    vyzkum = User.objects.create(username="v", organization=org, role=Role.RESEARCHER, is_staff=True)
    migration = importlib.import_module("apps.core.migrations.0009_pristupy")
    migration.forwards(apps, None)
    stary.refresh_from_db()
    a = Access.objects.get(user=stary)
    assert a.all_sports and not a.configured and a.genetics and a.reports_release and a.names
    assert not stary.is_staff and not vyzkum.access.names and not User.objects.get(pk=vyzkum.pk).is_staff
    assert access.unconfigured(org) == [stary, vyzkum]


def test_metodik_nastavuje_jen_sve_sporty_a_metodiky(lab):
    org, admin, florbal, hokej = lab["org"], lab["admin"], lab["florbal"], lab["hokej"]
    metodik = _user(org, Role.METHODOLOGIST, "metodik", all_sports=False, all_families=False,
                    families=[TestFamily.FORCE_PLATE])
    metodik.first_name, metodik.last_name = "Eva", "Metodická"
    metodik.save()
    metodik.access.sports.set([florbal])
    access.forget(metodik)
    client = _client(metodik)
    cmj = Protocol.objects.get(code="cmj")
    other = Protocol.objects.exclude(family=TestFamily.FORCE_PLATE).order_by("code").first()

    # testy: jen rodina v rozsahu, odpovědnost u testu i sportu
    assert client.get(reverse("test_edit", args=[cmj.pk])).status_code == 200
    assert client.get(reverse("test_edit", args=[other.pk])).status_code == 302
    page = client.get(reverse("test_list")).content.decode()
    assert "jen čtení" in page and "metodik: Eva Metodická" in page
    sports_page = _client(admin).get(reverse("sport_list")).content.decode()
    assert "Odpovídá metodik: Eva Metodická" in sports_page and "Bez metodika" in sports_page
    assert "Přidat sport" not in client.get(reverse("sport_list")).content.decode()
    client.post(reverse("sport_list"), {"name": "Tenis"})
    assert not Sport.objects.filter(name="Tenis").exists()

    # MDC: o svých ukazatelích rozhoduje metodik produktu sám – obecně i pro svůj sport;
    # ukazatel cizího produktu ani cizí sport nezmění
    from apps.catalog.models import ChangeThreshold

    cmj_height = MetricDef.objects.get(code="cmj_height")
    vo2max = MetricDef.objects.get(code="vo2max")
    assert "Uložit MDC</button>" in client.get(reverse("mdc_settings")).content.decode()
    client.post(reverse("mdc_settings"), {
        f"mdc_{cmj_height.pk}": "2,5", f"zdroj_{cmj_height.pk}": "studie",
        f"mdc_{vo2max.pk}": "3", f"zdroj_{vo2max.pk}": "studie"})
    assert MetricDef.objects.get(pk=cmj_height.pk).mdc == 2.5
    assert MetricDef.objects.get(pk=vo2max.pk).mdc is None
    florbal_url = reverse("mdc_settings") + f"?pro={florbal.pk}"
    assert "Uložit MDC – Florbal" in client.get(florbal_url).content.decode()
    client.post(florbal_url, {"pro": florbal.pk, f"mdc_{cmj_height.pk}": "1,5",
                              f"zdroj_{cmj_height.pk}": "studie"})
    own = ChangeThreshold.objects.get(metric=cmj_height, sport=florbal)
    assert (own.value, own.status) == (1.5, ChangeThreshold.Status.ACTIVE)
    client.post(reverse("mdc_settings") + f"?pro={hokej.pk}",
                {"pro": hokej.pk, f"mdc_{cmj_height.pk}": "2", f"zdroj_{cmj_height.pk}": "x"})
    assert not ChangeThreshold.objects.filter(metric=cmj_height, sport=hokej).exists()

    # normy: cizí sport jen ke čtení; obecnou normu svého ukazatele metodik produktu zapíše sám
    mine = Norm.objects.create(organization=org, metric=cmj_height, sport=florbal, mean=30, sd=3,
                               source_citation="Citace dostatečně dlouhá pro normu florbal")
    theirs = Norm.objects.create(organization=org, metric=cmj_height, sport=hokej, mean=40, sd=3,
                                 source_citation="Citace dostatečně dlouhá pro normu hokej")
    assert client.get(reverse("norm_edit", args=[mine.pk])).status_code == 200
    assert client.get(reverse("norm_edit", args=[theirs.pk])).status_code == 403
    metric_url = reverse("norm_metric", args=[cmj_height.pk])
    text = client.post(metric_url, {"akce": "vyradit", "zaznam": theirs.pk, "reason": "x"},
                       follow=True).content.decode()
    assert "Tady jen navrhujete" in text
    assert Norm.objects.get(pk=theirs.pk).status == Norm.Status.ACTIVE
    assert "jen ke čtení" in client.get(metric_url).content.decode()
    overview = client.get(reverse("norms_settings") + f"?pro={florbal.pk}").content.decode()
    assert "Normy – Florbal" in overview and "Obecné normy (všichni)" in overview
    client.post(reverse("norm_new"), {"metric": cmj_height.pk, "sport": "", "mean": "31", "sd": "2",
                                      "platna": "1",
                                      "source_citation": "Citace dostatečně dlouhá pro normu napříč"})
    general = Norm.objects.get(sport=None)
    assert general.status == Norm.Status.ACTIVE and general.decided_by == metodik
    client.post(reverse("norm_new"), {"metric": vo2max.pk, "sport": "", "mean": "50", "sd": "5",
                                      "platna": "1",
                                      "source_citation": "Citace dostatečně dlouhá pro cizí produkt"})
    foreign = Norm.objects.get(metric=vo2max)              # cizí produkt jen navrhne
    assert foreign.status == Norm.Status.PROPOSED
    client.post(reverse("norm_new"), {"metric": cmj_height.pk, "sport": florbal.pk, "mean": "31",
                                      "sd": "2", "platna": "1", "reason": "novější studie",
                                      "source_citation": "Citace dostatečně dlouhá pro normu"})
    assert Norm.objects.filter(sport=florbal).count() == 2
    mine.refresh_from_db()                                 # metodik florbalu svou normu nahradí
    assert mine.status == Norm.Status.REPLACED
    assert Norm.objects.get(sport=florbal, status=Norm.Status.ACTIVE).reason == "novější studie"
    rule = Rule.objects.create(organization=org, code="hokej_r", name="Hokej", applies_to_sport=hokej,
                               condition={"metric": "cmj_height", "op": "<", "value": 20},
                               finding_template="nález")
    assert client.get(reverse("rule_edit", args=[rule.pk])).status_code == 403
    assert "jen čtení" in client.get(reverse("rules_settings")).content.decode()
    # obecné pravidlo: k ukazateli svého produktu ano, k cizímu ne; cizí sport se nenabízí
    page = client.get(reverse("rule_new")).content.decode()
    assert "všechny sporty" in page and ">Hokej<" not in page
    sentence = {"podminka": "veta", "s_op": "<", "s_value": "20", "sport": "", "severity": "medium",
                "finding_template": "", "recommendation_template": "Odraz.", "name": "", "code": "",
                "zdroj": "zkusenost", "zkusenost": "Z měření v naší laboratoři.", "nra_count": "0"}
    client.post(reverse("rule_new"), {**sentence, "s_metric": "cmj_height"})
    assert Rule.objects.filter(applies_to_sport=None, condition__metric="cmj_height").count() == 1
    client.post(reverse("rule_new"), {**sentence, "s_metric": "vo2max"})
    assert not Rule.objects.filter(condition__metric="vo2max", organization=org).exists()

    # Přehled říká rozsah
    home = client.get(reverse("dashboard")).content.decode()
    assert "Vidíte jen klienty z výběru: <strong>Florbal</strong>, bez jmen." in home


def test_ukazkovy_ucet_metodika(lab):
    from apps.portal.demo import create_demo_accounts

    org = lab["org"]
    Subject.objects.create(organization=org, code="FTVS-0003", sport=lab["hokej"])
    created = create_demo_accounts(org, "kontrola-heslo-123")
    assert "metodik" in created
    metodik = User.objects.get(username="metodik")
    assert metodik.role == Role.METHODOLOGIST and not metodik.is_staff
    a = metodik.access
    assert a.configured and not a.all_sports and a.families == ["force_plate"]
    assert set(a.sports.all()) == {lab["florbal"], lab["hokej"]}
    assert not access.can(metodik, "names") and access.can(metodik, "reports_release")
    assert create_demo_accounts(org, "x") == []           # podruhé nic nezakládá
