"""
Rozsah dat a oprávnění napříč aplikací (provozní zkouška, fáze 1 – role a přístupy):

- žádná stránka s klientem, jeho testovacím dnem, provedením testu ani zprávou
  neukáže klienta mimo sporty a týmy účtu – ani zadávání měření, kam šlo dřív
  zapisovat změnou čísla v adrese;
- účet bez oprávnění „Jména klientů“ nevidí ani nezmění šifrovanou identitu
  ve formuláři úprav a nového klienta nezakládá;
- výzkumný export genetiky jen s přístupem ke genetice i k exportům a jen
  z klientů v rozsahu účtu;
- nový kolega nesmí nic, dokud mu správce přístup nepotvrdí;
- rámeček Genetika na kartě klienta jen s přístupem ke genetice.
"""

import re
from datetime import date

from django.urls import URLPattern, URLResolver, get_resolver, reverse

from apps.core import access, colleagues
from apps.core.models import Role, User
from apps.genetics.models import GenePanel, GeneticSample
from apps.measurements.models import Measurement, ProtocolRun, TestSession
from apps.reports import services as report_services
from apps.reports.models import Audience
from apps.subjects.models import SubjectIdentity
from tests.test_pristupy import _client, _user, lab  # noqa: F401  (fixtura)

SUBJECT_ROUTES = ("klienti/<int:pk>", "genetika/klient/<int:pk>", "zpravy/za-obdobi/")
SESSION_ROUTES = ("mereni/<int:pk>", "zpravy/z-mereni/")


def _routes():
    out = []

    def walk(patterns, prefix=""):
        for p in patterns:
            if isinstance(p, URLResolver):
                walk(p.url_patterns, prefix + str(p.pattern))
            elif isinstance(p, URLPattern):
                out.append(prefix + str(p.pattern))
    walk(get_resolver().url_patterns)
    return out


def _fill(route, **values):
    for key, value in values.items():
        route = re.sub(rf"<(int|str|slug):{key}>", str(value), route)
    return "/" + route


def _foreign_urls(subject, session, run, report):
    """Všechny adresy s klientem (a jeho dnem, provedením, zprávou) z jiného sportu."""
    urls = []
    for route in _routes():
        if route.startswith(SUBJECT_ROUTES):
            url = _fill(route, pk=subject.pk, subject_pk=subject.pk, inv_pk=999999,
                        gpk=999999, epk=999999)
        elif route.startswith("mereni/provedeni/"):
            url = _fill(route, pk=run.pk)
        elif route.startswith(SESSION_ROUTES):
            url = _fill(route, pk=session.pk, session_pk=session.pk, code="rpe")
        elif route.startswith("zpravy/<int:pk>"):
            url = _fill(route, pk=report.pk)
        else:
            continue
        assert "<" not in url, url
        urls.append(url)
    return urls


def _scoped_lab(lab):  # noqa: F811
    """Laborant jen pro florbal – se vším ostatním (jména, genetika, měření, exporty)."""
    user = _user(lab["org"], Role.LAB, "laborant_florbal", all_sports=False, configured=True,
                 genetics=True, exports=True, reports_release=True)
    user.access.sports.set([lab["florbal"]])
    access.forget(user)
    return user


def test_sportovec_jineho_sportu_neni_k_videni_na_zadne_strance(lab):  # noqa: F811
    hana = lab["FTVS-0002"]                                   # hokej
    session = TestSession.objects.get(subject=hana)
    run = ProtocolRun.objects.get(session=session)
    report = report_services.build_draft(session, user=lab["admin"], audience=Audience.ATHLETE)
    client = _client(_scoped_lab(lab))
    urls = _foreign_urls(hana, session, run, report)
    assert len(urls) > 40                  # opravdu všechny – ne jen pár vybraných
    for url in urls:
        response = client.get(url)
        body = response.content.decode("utf-8", "replace")
        assert response.status_code in (302, 403, 404, 405), (url, response.status_code)
        assert "FTVS-0002" not in body and "Hana" not in body, url


def test_mereni_mimo_rozsah_nejde_otevrit_ani_zapsat(lab):  # noqa: F811
    flora, hana = lab["FTVS-0001"], lab["FTVS-0002"]
    user = _scoped_lab(lab)
    client = _client(user)
    foreign = ProtocolRun.objects.get(session__subject=hana)
    own = ProtocolRun.objects.get(session__subject=flora)
    pm = foreign.protocol.protocol_metrics.get(metric__code="cmj_height")
    field = f"v|{pm.pk}|B||||3"                                # třetí pokus, výška výskoku
    before = Measurement.objects.filter(trial__protocol_run=foreign).count()
    for url in (f"/mereni/provedeni/{foreign.pk}/", f"/mereni/provedeni/{foreign.pk}/u-pristroje/"):
        assert client.get(url).status_code == 404
        assert client.post(url, {field: "99"}).status_code == 404
    assert client.post(f"/mereni/provedeni/{foreign.pk}/podminky/",
                       {"kofein_mg_kg": "3"}).status_code == 404
    foreign.refresh_from_db()
    assert Measurement.objects.filter(trial__protocol_run=foreign).count() == before
    assert not (foreign.conditions or {}).get("kofein_mg_kg")
    # u vlastního sportu jde zápis dál
    pm_own = own.protocol.protocol_metrics.get(metric__code="cmj_height")
    assert client.post(f"/mereni/provedeni/{own.pk}/",
                       {f"v|{pm_own.pk}|B||||3": "33"}).status_code == 302
    assert Measurement.objects.filter(trial__protocol_run=own, value=33).exists()


def test_uprava_sportovce_bez_jmen_identitu_neukaze_ani_nezmeni(lab):  # noqa: F811
    flora = lab["FTVS-0001"]
    identity = SubjectIdentity.objects.get(subject=flora)
    identity.set_birth_date(date(2001, 2, 3))
    identity.email_enc = __import__("apps.subjects.crypto", fromlist=["encrypt"]).encrypt(
        "flora@example.cz")
    identity.save()
    user = _user(lab["org"], Role.LAB, "bez_jmen", names=False, configured=True)
    client = _client(user)
    page = client.get(reverse("subject_edit", args=[flora.pk])).content.decode()
    assert "Flora" not in page and "Testová" not in page and "flora@example.cz" not in page
    assert "2001-02-03" not in page and "data-bez-identity" in page
    assert 'name="first_name"' not in page and 'name="category"' in page
    response = client.post(reverse("subject_edit", args=[flora.pk]), {
        "sex": "F", "sport": lab["florbal"].pk, "category": "junioři", "level": "trained",
        "consents": ["testing"]})
    assert response.status_code == 302
    flora.refresh_from_db()
    identity.refresh_from_db()
    assert flora.category == "junioři"
    assert (identity.first_name, identity.last_name) == ("Flora", "Testová")
    assert identity.birth_date == date(2001, 2, 3) and identity.email == "flora@example.cz"
    # nového klienta zakládá jen účet se jmény (jinak by duplicity prozradily, kdo tu je)
    response = client.get(reverse("subject_new"), follow=True)
    assert "oprávněním Jména klientů" in response.content.decode()
    assert response.redirect_chain[-1][0] == reverse("subject_list")


def test_vyzkumny_export_genetiky_jen_s_genetikou_a_v_rozsahu(lab, settings):  # noqa: F811
    from cryptography.fernet import Fernet
    from django.contrib.messages import get_messages
    from django.utils import timezone

    from apps.genetics import research
    from apps.genetics import services as genetics
    from apps.subjects.models import Consent

    settings.GENETICS_ENCRYPTION_KEY = Fernet.generate_key().decode()
    metodik = _user(lab["org"], Role.METHODOLOGIST, "metodik", configured=True)
    assert access.can(metodik, "exports") and not access.can(metodik, "genetics")
    page = _client(metodik).get("/genetika/vyzkum/export/")
    assert page.status_code == 403 and "přístupem ke genetice" in page.content.decode()

    panel = GenePanel.objects.create(organization=lab["org"], code="p", name="Panel")
    for s in (lab["FTVS-0001"], lab["FTVS-0002"]):
        genetics.grant_consent(s, by=lab["admin"])
        Consent.objects.create(subject=s, scope=Consent.Scope.RESEARCH,
                               granted_on=timezone.localdate())
        GeneticSample.objects.create(subject=s, panel=panel, status=GeneticSample.Status.VERIFIED)
    user = _scoped_lab(lab)                       # genetika i exporty, ale jen florbal
    codes = lambda rows: {s.code for s in rows}   # noqa: E731
    assert codes(research.eligible_subjects(lab["org"])) == {"FTVS-0001", "FTVS-0002"}
    assert codes(research.eligible_subjects(lab["org"], lab["admin"])) == {"FTVS-0001", "FTVS-0002"}
    assert codes(research.eligible_subjects(lab["org"], user)) == {"FTVS-0001"}
    response = _client(user).get("/genetika/vyzkum/export/")
    assert "(teď 1)" in " ".join(str(m) for m in get_messages(response.wsgi_request))


def test_novy_kolega_nesmi_nic_dokud_spravce_nepotvrdi(lab):  # noqa: F811
    novy = colleagues.create_colleague(lab["org"], role=Role.LAB, first_name="Nový",
                                       last_name="Kolega")
    assert access.waiting(novy) and not any(access.can(novy, key) for key in access.FLAGS)
    client = _client(novy)
    assert client.get(reverse("booking_list")).status_code == 403
    assert "data-ceka-na-pristup" in client.get(reverse("dashboard")).content.decode()
    admin = _client(lab["admin"])
    page = admin.get(reverse("colleague", args=[novy.pk])).content.decode()
    assert "Vyberte, které klienty uvidí" in page                       # bez odpovědi se neuloží
    assert re.search(r'name="measure" class="mt-1" checked', page)      # šablona role nabídnutá
    data = {"first_name": "Nový", "last_name": "Kolega", "role": Role.LAB, "pro_roli": Role.LAB,
            **dict.fromkeys(("names", "measure", "subjects_edit", "reports_draft"), "on")}
    page = admin.post(reverse("colleague", args=[novy.pk]), data).content.decode()
    assert "Vyberte, které klienty uvidí." in page
    access.forget(novy)
    assert access.waiting(User.objects.get(pk=novy.pk))
    admin.post(reverse("colleague", args=[novy.pk]), {
        **data, "klienti": "vybrane", "sporty": [lab["florbal"].pk]})
    novy = User.objects.get(pk=novy.pk)
    access.forget(novy)
    assert not access.waiting(novy) and access.can(novy, "measure")
    assert not access.can(novy, "bookings")
    assert "data-ceka-na-pristup" not in client.get(reverse("dashboard")).content.decode()
    # správce nikdy „nečeká“ a staré účty se šablonou role běží dál
    spravce = colleagues.create_colleague(lab["org"], role=Role.ADMIN, first_name="Eva",
                                          last_name="Správcová")
    assert not access.waiting(spravce) and access.can(spravce, "bookings")
    stary = _user(lab["org"], Role.LAB, "stary_laborant")
    assert not access.profile(stary).configured and access.can(stary, "measure")
    # starý výzkumník nemá žádné oprávnění, ale čte všechny sporty – „nečeká“, běží dál
    vyzkumnik = _user(lab["org"], Role.RESEARCHER, "stary_vyzkumnik")
    assert not access.waiting(vyzkumnik) and access.profile(vyzkumnik).all_sports
    page = admin.get(reverse("colleagues")).content.decode()
    row = re.search(r'data-ucet="stary_vyzkumnik">(.*?)</li>', page, re.S).group(1)
    assert "určete, koho uvidí" in row and "všichni klienti bez jmen" in row


def test_genetika_na_karte_sportovce_jen_s_pristupem(lab):  # noqa: F811
    flora = lab["FTVS-0001"]
    panel = GenePanel.objects.create(organization=lab["org"], code="p", name="Panel laboratoře")
    GeneticSample.objects.create(subject=flora, panel=panel, status=GeneticSample.Status.VERIFIED)
    bez = _client(_user(lab["org"], Role.LAB, "bez_genetiky", configured=True))
    page = bez.get(reverse("subject_detail", args=[flora.pk])).content.decode()
    assert "data-genetika-skryta" in page and "Panel laboratoře" not in page
    s = _client(_user(lab["org"], Role.LAB, "s_genetikou", configured=True, genetics=True))
    page = s.get(reverse("subject_detail", args=[flora.pk])).content.decode()
    assert "Panel laboratoře" in page and "data-genetika-skryta" not in page
    assert "Genotypy vidí jen účet s přístupem ke genetice" in page
