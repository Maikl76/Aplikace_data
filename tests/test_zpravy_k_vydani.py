"""
Zprávy → K vydání a Vydané (docs/zpravy.md): kdo je změřený a na zprávu čeká, se počítá
z dat – nic se nezakládá ručně. Den jde odložit a vrátit, starší měření jsou sbalená,
„Vydat a další“ jde po připravených. Archiv hledá podle jména, kódu i čísla.
"""

from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.core import access
from apps.core.models import Organization, Role, User
from apps.measurements.models import ProtocolRun, TestSession, Trial
from apps.reports import period, readers, services, waiting
from apps.reports.models import Audience, Report
from apps.subjects.models import Sport, Subject, SubjectIdentity
from tests.test_koncept_a_doruceni import _day, _measure, _user
from tests.zpravy import formular


@pytest.fixture
def org(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    return Organization.objects.create(name="FTVS", short_name="ftvs")


@pytest.fixture
def world(org):
    """Tři klienti: první má dva testy (jeden zatím bez hodnot), ostatní jen výskok."""
    d = _day(org)
    access.grant(User.objects.create(username="laborant", organization=org, role=Role.LAB),
                 reports_release=True)
    user = User.objects.get(username="laborant")
    client = Client()
    client.force_login(user)
    return {**d, "org": org, "user": user, "client": client}


def _subject(world, code, **fields):
    return Subject.objects.create(organization=world["org"], code=code, sport=world["sport"],
                                  **fields)


def _measured(world, subject, days_ago, value=30.0):
    session = TestSession.objects.create(organization=world["org"], subject=subject,
                                         date=timezone.localdate() - timedelta(days=days_ago))
    _measure(ProtocolRun.objects.create(session=session, protocol=world["cmj"]),
             world["cmj_m"], value)
    return session


def _keys(user, **filters):
    return [i.key for i in waiting.items(user, **filters)]


def test_ceka_kazdy_zmereny_bez_zpravy(world):
    user, session = world["user"], world["session"]
    assert waiting.items(user) == []                     # den bez hodnot zprávu nepotřebuje
    _measure(world["run_cmj"], world["cmj_m"], 30)
    (item,) = waiting.items(user)
    assert item.session_id == session.pk and item.report_id is None and item.url == ""
    assert not item.ready and item.badge == ("badge-warn", "chybí hodnoty")
    assert "bez hodnot" in item.missing and item.button == "Otevřít"
    _measure(world["run_imtp"], world["imtp_m"], 2000)
    (item,) = waiting.items(user)
    assert item.ready and item.missing == "" and item.button == "Zkontrolovat a vydat"
    assert waiting.count(user)["ready"] == 1
    # rozepsaná zpráva řádek nezdvojí, vydáním zmizí
    report = services.build_draft(session, user=user)
    (item,) = waiting.items(user)
    assert item.report_id == report.pk and item.url == reverse("report_detail", args=[report.pk])
    readers.release(report, ["sportovec"], user=user)
    assert waiting.items(user) == []
    # oprava (rozepsaná nová verze) zase čeká
    services.supersede(report, user=user)
    assert len(waiting.items(user)) == 1


def test_neplatny_pokus_budouci_den_a_neaktivni_klient_necekaji(world):
    user = world["user"]
    _measured(world, _subject(world, "FTVS-0002"), -1)               # zítřek
    gone = _subject(world, "FTVS-0003", is_active=False)
    _measured(world, gone, 1)
    session = _measured(world, _subject(world, "FTVS-0004"), 1)
    assert _keys(user) == [f"den:{session.pk}"]
    Trial.objects.filter(protocol_run__session=session).update(is_valid=False)
    assert _keys(user) == []


def test_pripravene_nahore_a_starsi_sbalene(world):
    user, client = world["user"], world["client"]
    _measure(world["run_cmj"], world["cmj_m"], 30)                   # dnes, IMTP chybí
    today = f"den:{world['session'].pk}"
    b, c = _subject(world, "FTVS-0002"), _subject(world, "FTVS-0003")
    newer, older = _measured(world, b, 2), _measured(world, c, 5)
    old = _measured(world, b, waiting.RECENT_DAYS + 1)
    edge = _measured(world, c, waiting.RECENT_DAYS)
    assert _keys(user) == [f"den:{newer.pk}", f"den:{older.pk}", f"den:{edge.pk}", today]
    assert _keys(user, older=True) == [f"den:{old.pk}"]
    page = client.get(reverse("report_list")).content.decode()
    assert "Starší měření bez zprávy (1)" in page
    # modře (hlavní tlačítko) je jen první připravený
    assert page.count("btn btn-sm btn-primary") == 1
    # s filtrem na den i starší den
    assert _keys(user, day=old.date) == [f"den:{old.pk}"]


def test_dlouhy_seznam_starsich_rekne_kolik_jich_je(world, monkeypatch):
    monkeypatch.setattr(waiting, "MAX_ROWS", 2)
    for n in range(3):
        _measured(world, _subject(world, f"FTVS-010{n}"), 100 + n)
    page = world["client"].get(reverse("report_list")).content.decode()
    assert "Starší měření bez zprávy (3)" in page and "Vypsaných je 2 nejnovějších." in page
    world["client"].post(reverse("report_postpone_older"))      # odloží všechna, ne jen vypsaná
    assert waiting.postponed(world["user"]).count() == 3


def test_poradi_pro_vydat_a_dalsi(world):
    user = world["user"]
    _measure(world["run_cmj"], world["cmj_m"], 30)                   # dnes, IMTP chybí
    b, c, d = (_subject(world, f"FTVS-000{n}") for n in (2, 3, 4))
    first, second, third = _measured(world, b, 1), _measured(world, c, 2), _measured(world, d, 3)
    partial = TestSession.objects.create(organization=world["org"], subject=b,
                                         date=timezone.localdate() - timedelta(days=4))
    _measure(ProtocolRun.objects.create(session=partial, protocol=world["cmj"]), world["cmj_m"], 29)
    ProtocolRun.objects.create(session=partial, protocol=world["imtp"])
    ahead = [i.session_id for i in waiting.after(user, f"den:{second.pk}")]
    # napřed co je v seznamu pod ním, pak od začátku, nakonec dřívější nekompletní; dnešek ne
    assert ahead == [third.pk, first.pk, partial.pk]


def test_odlozit_a_vratit(world):
    user, client = world["user"], world["client"]
    session = _measured(world, _subject(world, "FTVS-0002"), 1)
    report = services.build_draft(session, user=user)
    postpone = reverse("report_postpone", args=[session.pk])
    assert client.get(postpone).url == reverse("report_list")        # GET nic nemění
    page = client.post(postpone, follow=True)
    assert "je odložené" in " ".join(str(m) for m in page.context["messages"])
    assert not Report.objects.filter(pk=report.pk).exists() and _keys(user) == []
    assert "Odložená, zpráva se k nim nedělá (1)" in page.content.decode()
    assert session.protocol_runs.get().trials.exists()               # měření zůstalo
    client.post(reverse("report_bring_back", args=[session.pk]))
    assert _keys(user) == [f"den:{session.pk}"] and not waiting.postponed(user).exists()
    # všechna starší najednou; rozepsané nechá být
    old = _measured(world, _subject(world, "FTVS-0003"), 90)
    written = _measured(world, _subject(world, "FTVS-0004"), 95)
    services.build_draft(written, user=user)
    client.post(reverse("report_postpone_older"))
    assert list(waiting.postponed(user)) == [old]
    assert _keys(user, older=True) == [f"den:{written.pk}"]
    written.refresh_from_db()
    assert not written.draft_deleted


def test_vydana_zprava_odlozit_nejde_smazat(world):
    """Odložení dne se zprávou vydanou zprávu nechá být."""
    user, client = world["user"], world["client"]
    session = _measured(world, _subject(world, "FTVS-0002"), 1)
    report = services.build_draft(session, user=user)
    readers.release(report, ["sportovec"], user=user)
    client.post(reverse("report_postpone", args=[session.pk]))
    report.refresh_from_db()
    assert report.status == Report.Status.RELEASED


def test_souhrn_za_obdobi_ceka_taky(world):
    user, client = world["user"], world["client"]
    subject = _subject(world, "FTVS-0002")
    for days, value in ((40, 30.0), (10, 33.0)):
        readers.release(services.build_draft(_measured(world, subject, days, value), user=user),
                        ["sportovec"], user=user)
    today = timezone.localdate()
    report = period.build_draft(subject, date_from=today - timedelta(days=60), date_to=today,
                                user=user)
    (item,) = waiting.items(user)
    assert item.kind == waiting.PERIOD and item.report_id == report.pk
    assert "souhrn za období" in item.detail
    assert _keys(user, day=today) == []                   # do fronty jednoho dne nepatří
    client.post(reverse("report_release", args=[report.pk]),
                formular(report, custom_note="Držet objem."))
    report.refresh_from_db()
    assert report.status == Report.Status.RELEASED and waiting.items(user) == []


def test_rozsah_uctu_a_prava(world):
    other = Sport.objects.create(organization=world["org"], name="Hokej", code="hokej")
    mine = _measured(world, _subject(world, "FTVS-0002"), 1)
    foreign = Subject.objects.create(organization=world["org"], code="FTVS-0009", sport=other)
    hidden = _measured(world, foreign, 1)
    limited, limited_client = _user(world["org"], Role.LAB, "jen-florbal")
    access.grant(limited, all_sports=False)
    limited.access.sports.set([world["sport"]])
    limited = User.objects.get(pk=limited.pk)
    assert _keys(limited) == [f"den:{mine.pk}"]
    for name in ("report_create", "report_postpone", "report_bring_back"):
        assert limited_client.post(reverse(name, args=[hidden.pk])).status_code == 404
    # kdo zprávy nepřipravuje, seznam jen čte
    reader, client = _user(world["org"], Role.RESEARCHER, "vyzkumnik")
    access.grant(reader, configured=True)
    page = client.get(reverse("report_list")).content.decode()
    assert "Zobrazit měření" in page and "Zkontrolovat a vydat" not in page
    assert client.post(reverse("report_postpone", args=[mine.pk])).status_code == 403
    assert client.post(reverse("report_postpone_older")).status_code == 403
    # totéž ve Vydaných: cizí zpráva v seznamu není a otevřít nejde
    ours, theirs = (readers.release(services.build_draft(s, user=world["user"]), ["sportovec"],
                                    user=world["user"])[0] for s in (mine, hidden))
    page = limited_client.get(reverse("report_archive"), {"vse": "1"}).content.decode()
    assert ours.report_number in page and theirs.report_number not in page
    assert limited_client.get(reverse("report_detail", args=[theirs.pk])).status_code == 404
    page = world["client"].get(reverse("report_archive")).content.decode()
    assert ours.report_number in page and theirs.report_number in page


def test_hledani_mezi_vydanymi(world):
    user, client = world["user"], world["client"]
    subject = _subject(world, "FTVS-0002")
    identity = SubjectIdentity.objects.create(subject=subject)
    identity.set_names("Petra", "Vzorová")
    identity.save()
    report = services.build_draft(_measured(world, subject, 1), user=user)
    athlete, coach = readers.release(report, ["sportovec", "trener"], user=user)
    other = services.build_draft(_measured(world, _subject(world, "FTVS-0003"), 2), user=user)
    readers.release(other, ["sportovec"], user=user)
    url = reverse("report_archive")

    def found(**query):
        page = client.get(url, query).content.decode()
        return {r.report_number for r in Report.objects.all()
                if f'data-zprava="{r.report_number}"' in page}

    everything = {athlete.report_number, coach.report_number, other.report_number}
    assert found() == everything
    assert found(q="0002") == found(q="vzorov") == {athlete.report_number, coach.report_number}
    assert found(q=other.report_number) == {other.report_number}
    assert found(pro="trener") == {coach.report_number}
    assert found(q="nikdo takový") == set()
    services.withdraw(other, user=user, reason="záměna klienta")
    assert found() == everything - {other.report_number} and found(vse="1") == everything


def test_dalsi_nastaveni_podle_prav(world):
    page = world["client"].get(reverse("report_more")).content.decode()
    assert reverse("report_templates") in page and f'href="{reverse("ai_settings")}' not in page
    _, admin = _user(world["org"], Role.ADMIN, "spravce")
    page = admin.get(reverse("report_more")).content.decode()
    assert reverse("ai_settings") in page and "Zprávy připravovat samy" in page
    # podoba zpráv: jedna na čtenáře, ne tabulka všech kombinací
    page = admin.get(reverse("report_templates")).content.decode()
    general = page.split('id="zvlast"')[0]
    assert general.count(">Upravit</a>") == 7               # 3 z měření, 3 za období, 1 týmová
    assert Audience.CLINICIAN in general and "podrobná, všechny tabulky a grafy" in general
