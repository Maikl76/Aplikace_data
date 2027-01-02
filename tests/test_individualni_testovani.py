"""
Individuální testování: položka v menu, sada testů (baterie sportu, jiná
baterie, jako minule, ručně), testy jen z katalogu pracoviště, pořadí podle
baterie dne a upozornění před měřením (omezení zátěže, souhlas, den už existuje).
"""

import re
from datetime import date, timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.catalog.models import BatteryItem, Protocol, TestBattery, TestFamily
from apps.core.models import Organization, Role, User
from apps.external.models import ExternalExam
from apps.measurements import views
from apps.measurements.models import ProtocolRun, TestSession
from apps.subjects.models import Consent, Sport, Subject

CHECKED = re.compile(r'name="protocols" value="(\d+)" checked')


@pytest.fixture
def lab(db, client):
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    user = User.objects.create(username="lab", organization=org, role=Role.LAB)
    hokej = Sport.objects.create(organization=org, code="hokej", name="Lední hokej")
    client.force_login(user)
    return org, user, hokej, client


def protocol(code):
    return Protocol.objects.get(code=code, organization=None)


def baterie(sport, category, codes, name=""):
    battery = TestBattery.objects.create(organization=sport.organization, sport=sport,
                                         category=category, name=name)
    for order, code in enumerate(codes, start=1):
        BatteryItem.objects.create(battery=battery, protocol=protocol(code), order=order)
    return battery


def checked_codes(html):
    pks = {int(pk) for pk in CHECKED.findall(html)}
    return sorted(Protocol.objects.filter(pk__in=pks).values_list("code", flat=True))


def test_menu_individualni_testovani_nad_tymovym(lab):
    *_, client = lab
    page = client.get("/").content.decode()
    nav = page[page.index("<nav"):page.index("</nav>")]
    assert nav.index('href="/mereni/novy/"') < nav.index('href="/testovani/"')
    assert "Individuální testování" in nav
    # tlačítko vpravo nahoře se jmenuje stejně
    header = page[page.index('<header class="app-topbar'):page.index("</header>")]
    assert "Individuální testování</span>" in header and "Nové měření" not in header


def test_genetika_je_v_menu_hned_pod_clanky(lab):
    *_, client = lab
    page = client.get("/").content.decode()
    nav = page[page.index("<nav"):page.index("</nav>")]
    names = re.findall(r"</svg>\s*<span>([^<]+)</span>", nav)
    assert names[names.index("Články") + 1] == "Genetika"
    # ve stejné skupině jako Metodika testování a Články, ne u testování a zpráv
    group = next(g for g in nav.split('class="nav-skupina"') if ">Genetika<" in g)
    assert ">Metodika testování<" in group and ">Zprávy<" not in group

    form = client.get("/mereni/novy/").content.decode()
    assert re.search(r'href="/mereni/novy/" class="nav-link active"', form)
    assert re.search(r'href="/mereni/" class="nav-link"', form)       # Přehled testování ne
    detail = client.get("/mereni/").content.decode()
    assert re.search(r'href="/mereni/" class="nav-link active"', detail)


def test_balicek_podle_kategorie_jiny_balicek_a_poradi(lab):
    org, _, hokej, client = lab
    obecna = baterie(hokej, "", ["cmj", "imtp"])
    dorost = baterie(hokej, "dorost", ["wingate", "sj"])
    florbal = Sport.objects.create(organization=org, code="florbal", name="Florbal")
    host = baterie(florbal, "", ["grip"])
    hrac = Subject.objects.create(organization=org, code="FTVS-0001", sport=hokej,
                                  category="Dorost")

    page = client.get(f"/mereni/novy/?klient={hrac.pk}")
    html, offer = page.content.decode(), page.context["setup"]["offer"]
    assert checked_codes(html) == ["sj", "wingate"]                    # balíček kategorie
    assert "Předvybraný je balíček Lední hokej – dorost, sport klienta." in html
    # balíček klienta je první, pak ostatní jeho sportu, nakonec jiné sporty
    assert [r["pk"] for r in offer["packages"]] == [dorost.pk, obecna.pk, host.pk]
    assert [r["label"] for r in offer["result"]][0].startswith("Wingate")     # pořadí balíčku

    # odkaz s vybraným balíčkem ho zaškrtne místo předvybraného
    html = client.get(f"/mereni/novy/?klient={hrac.pk}&balicky={obecna.pk}").content.decode()
    assert checked_codes(html) == ["cmj", "imtp"]

    # založení podle obecného balíčku + test mimo něj: den si balíček zapamatuje,
    # pořadí testů dne je pořadí balíčku, ostatní za ním
    response = client.post("/mereni/novy/", {
        "subject": hrac.pk, "date": "2026-09-01", "balicky": obecna.pk,
        "protocols": [protocol("grip").pk, protocol("imtp").pk, protocol("cmj").pk]})
    session = TestSession.objects.get(subject=hrac)
    assert response.status_code == 302 and session.battery == obecna
    assert [r.protocol.code for r in views._session_runs(session)] == ["cmj", "imtp", "grip"]
    assert [r.protocol.code for r in session.protocol_runs.order_by("pk")] == [
        "cmj", "imtp", "grip"]
    page = client.get(f"/mereni/{session.pk}/").content.decode()
    assert "balíček Lední hokej" in page            # jiný balíček, než jaký mu patří


def test_stejne_testy_jako_minule(lab):
    org, _, hokej, client = lab
    baterie(hokej, "", ["cmj"])
    hrac = Subject.objects.create(organization=org, code="FTVS-0001", sport=hokej)
    minule = TestSession.objects.create(organization=org, subject=hrac,
                                        date=timezone.localdate() - timedelta(days=40))
    for code in ("sprint30", "grip"):
        ProtocolRun.objects.create(session=minule, protocol=protocol(code))

    # předvybraný je balíček, co se měřilo minule, jde zaškrtnout jedním klepnutím
    page = client.get(f"/mereni/novy/?klient={hrac.pk}")
    html = page.content.decode()
    assert checked_codes(html) == ["cmj"] and "Měřit totéž</button>" in html
    assert f"Poslední testovací den {minule.date:%d.%m.%Y}" in html
    assert set(page.context["setup"]["again"]["tests"]) == {protocol("sprint30").pk,
                                                            protocol("grip").pk}

    # sport bez balíčku: předvybrané jsou testy jako minule
    bez = Sport.objects.create(organization=org, code="judo", name="Judo")
    hrac.sport = bez
    hrac.save()
    html = client.get(f"/mereni/novy/?klient={hrac.pk}").content.decode()
    assert checked_codes(html) == ["grip", "sprint30"]
    assert "Předvybrané jsou stejné testy jako minule." in html
    assert "Judo zatím balíček nemá" in html


def test_testy_ciziho_pracoviste_se_nenabizeji(lab):
    org, _, hokej, client = lab
    cizi = Organization.objects.create(name="Jiná laboratoř", short_name="jina")
    tajny = Protocol.objects.create(organization=cizi, code="tajny", name="Cizí test",
                                    family=TestFamily.OTHER)
    vlastni = Protocol.objects.create(organization=org, code="vlastni", name="Náš test",
                                      family=TestFamily.OTHER)
    hrac = Subject.objects.create(organization=org, code="FTVS-0001", sport=hokej)

    html = client.get(f"/mereni/novy/?klient={hrac.pk}").content.decode()
    assert "Náš test" in html and "Cizí test" not in html
    response = client.post("/mereni/novy/", {"subject": hrac.pk, "date": "2026-09-01",
                                             "protocols": [tajny.pk]})
    assert response.status_code == 200 and not TestSession.objects.exists()

    session = TestSession.objects.create(organization=org, subject=hrac, date=date(2026, 9, 2))
    page = client.get(f"/mereni/{session.pk}/").content.decode()
    assert "Náš test" in page and "Cizí test" not in page        # přidání testu do dne
    client.post(f"/mereni/{session.pk}/protokol/", {"protocol": tajny.pk})
    assert not session.protocol_runs.exists()
    client.post(f"/mereni/{session.pk}/protokol/", {"protocol": vlastni.pk})
    assert session.protocol_runs.get().protocol == vlastni


def test_upozorneni_pred_merenim(lab):
    org, _, hokej, client = lab
    baterie(hokej, "", ["cmj"])
    hrac = Subject.objects.create(organization=org, code="FTVS-0001", sport=hokej)
    today = timezone.localdate()

    html = client.get(f"/mereni/novy/?klient={hrac.pk}").content.decode()
    assert "nemá platný souhlas s funkčním testováním" in html
    assert "Platné omezení zátěže" not in html
    assert "Zatím žádný testovací den" in html

    Consent.objects.create(subject=hrac, scope=Consent.Scope.TESTING,
                           granted_on=today - timedelta(days=1))
    ExternalExam.objects.create(subject=hrac, exam_type=ExternalExam.ExamType.MEDICAL,
                                date=today - timedelta(days=3),
                                load_restriction=ExternalExam.Restriction.FULL,
                                restriction_valid_until=today + timedelta(days=10),
                                note="bez skoků")
    den = TestSession.objects.create(organization=org, subject=hrac, date=today)
    ProtocolRun.objects.create(session=den, protocol=protocol("cmj"))
    html = client.get(f"/mereni/novy/?klient={hrac.pk}").content.decode()
    assert "nemá platný souhlas" not in html
    assert "Platné omezení zátěže (plné omezení zátěže)" in html and "bez skoků." in html
    assert "border-left-color: var(--bad)" in html
    assert f"Na {today:%d.%m.%Y} už testovací den existuje (1 test)" in html
    assert f"Před {today:%d.%m.%Y} žádný testovací den." in html
    # i v testovacím dni, kde se měří
    page = client.get(f"/mereni/{den.pk}/").content.decode()
    assert "Platné omezení zátěže" in page and "bez skoků" in page

    # po změně data zůstane zaškrtnutí, jak ho operátor upravil
    part = client.get("/mereni/novy/vyber/", {
        "subject": hrac.pk, "pro_klienta": hrac.pk, "vybrano": "1", "upraveno": "1",
        "date": (today + timedelta(days=1)).isoformat(),
        "protocols": [protocol("grip").pk]}).content.decode()
    assert checked_codes(part) == ["grip"] and "už testovací den existuje" not in part


def test_den_uz_existuje_doplni_testy_i_baterii(lab):
    org, _, hokej, client = lab
    battery = baterie(hokej, "", ["cmj", "sj"])
    hrac = Subject.objects.create(organization=org, code="FTVS-0001", sport=hokej)
    den = TestSession.objects.create(organization=org, subject=hrac, date=date(2026, 9, 1))
    ProtocolRun.objects.create(session=den, protocol=protocol("cmj"))

    client.post("/mereni/novy/", {"subject": hrac.pk, "date": "2026-09-01",
                                  "balicky": battery.pk,
                                  "protocols": [protocol("cmj").pk, protocol("sj").pk]})
    den.refresh_from_db()
    assert TestSession.objects.count() == 1 and den.battery == battery
    assert sorted(r.protocol.code for r in den.protocol_runs.all()) == ["cmj", "sj"]


def test_chyba_ve_formulari_zachova_zaskrtnute_testy(lab):
    org, _, hokej, client = lab
    baterie(hokej, "", ["cmj", "imtp"])
    response = client.post("/mereni/novy/", {"date": "2026-09-01",
                                             "protocols": [protocol("grip").pk]})
    assert response.status_code == 200
    assert checked_codes(response.content.decode()) == ["grip"]


def test_tymove_testovani_zapamatuje_baterii(lab):
    org, _, hokej, client = lab
    battery = baterie(hokej, "", ["cmj"])
    hrac = Subject.objects.create(organization=org, code="FTVS-0001", sport=hokej)
    client.post("/testovani/", {"datum": "2026-09-01", "baterie": battery.pk,
                                "sportovec": [hrac.pk]})
    assert TestSession.objects.get(subject=hrac).battery == battery


def test_zopakovani_dne_prenese_baterii(lab):
    from apps.measurements import planning

    org, user, hokej, _ = lab
    battery = baterie(hokej, "", ["cmj"])
    hrac = Subject.objects.create(organization=org, code="FTVS-0001", sport=hokej)
    minule = TestSession.objects.create(organization=org, subject=hrac, date=date(2026, 9, 1),
                                        battery=battery)
    ProtocolRun.objects.create(session=minule, protocol=protocol("cmj"))
    session, created, added = planning.repeat_session(minule, day=date(2026, 10, 1), user=user)
    assert created and added == 1 and session.battery == battery


def test_baterie_nabizi_jen_testy_katalogu_pracoviste(lab):
    from apps.core import access

    org, user, hokej, client = lab
    access.grant(user, settings_sports=True)
    battery = baterie(hokej, "", ["cmj"])
    cizi = Organization.objects.create(name="Jiná laboratoř", short_name="jina")
    tajny = Protocol.objects.create(organization=cizi, code="tajny", name="Cizí test",
                                    family=TestFamily.OTHER)
    page = client.get(f"/sporty/{hokej.pk}/?krok=1").content.decode()
    assert "Cizí test" not in page and "Sprint 30 m" in page
    response = client.post(f"/sporty/baterie/{battery.pk}/pridat/", {"protocol": tajny.pk})
    assert response.status_code == 404 and not battery.items.filter(protocol=tajny).exists()


def _sportovci_data(html):
    import json

    match = re.search(r'<script id="sportovci-data" type="application/json">(.*?)</script>',
                      html, re.S)
    return {item["id"]: item for item in json.loads(match.group(1))}


def test_vyber_sportovce_psanim_prijmeni(lab, settings):
    """Našeptávač dostane „Příjmení Jméno (kód)“ a slova bez diakritiky k hledání."""
    from cryptography.fernet import Fernet

    from apps.subjects.models import SubjectIdentity

    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    org, user, hokej, client = lab
    jana = Subject.objects.create(organization=org, code="FTVS-0001", sport=hokej,
                                  category="Dorost")
    identity = SubjectIdentity(subject=jana)
    identity.set_names("Jana Marie", "Svobodová-Nováková")
    identity.save()
    bez_jmena = Subject.objects.create(organization=org, code="FTVS-0002", sport=hokej)
    Subject.objects.create(organization=org, code="FTVS-0003", sport=hokej, is_active=False)

    html = client.get("/mereni/novy/").content.decode()
    data = _sportovci_data(html)
    assert set(data) == {jana.pk, bez_jmena.pk}                  # neaktivní se nenabízí
    item = data[jana.pk]
    assert item["label"] == "Svobodová-Nováková Jana Marie (FTVS-0001)"
    assert item["prijmeni"] == ["svobodova", "novakova"]
    assert item["jmeno"] == ["jana", "marie", "svobodova", "novakova"]
    assert item["kod"] == "ftvs-0001" and item["kde"] == "Lední hokej · Dorost"
    assert data[bez_jmena.pk]["label"] == "FTVS-0002" and data[bez_jmena.pk]["jmeno"] == []
    assert 'name="subject" x-ref="hodnota" value=""' in html and "js/vyber_sportovce.js" in html

    # z karty klienta předvybraný; po chybě formuláře zůstane vybraný
    html = client.get(f"/mereni/novy/?klient={jana.pk}").content.decode()
    assert f"vyberSportovce('{jana.pk}')" in html and f'x-ref="hodnota" value="{jana.pk}"' in html
    html = client.post("/mereni/novy/", {"subject": jana.pk, "date": "zítra"}).content.decode()
    assert f"vyberSportovce('{jana.pk}')" in html

    # účet bez práva na jména hledá jen podle kódu
    from apps.core import access

    access.grant(user, names=False)
    data = _sportovci_data(client.get("/mereni/novy/").content.decode())
    assert data[jana.pk]["label"] == "FTVS-0001" and data[jana.pk]["jmeno"] == []
    assert "Nováková" not in client.get("/mereni/novy/").content.decode()
