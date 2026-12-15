"""
Testování podle produktů (Co budete měřit? – apps/measurements/selection.py).

- Individuální testování: produkt (i víc), nebo sada testů; testy produktů se předvyplní
  v pořadí produktů, nepotřebné jde odškrtnout; den si zapamatuje produkty; příště se
  předvyplní produkty z minula; volitelný modul přidá i svůj produkt;
- testovací den ukáže produkty, testy seřadí podle nich a produkt jde přidat;
- Týmové testování: skupina (sport, kategorie, tým) a stejný výběr – produkty, baterie,
  nebo testy ručně; starší odkazy s ?baterie= dál fungují;
- Zopakovat den a dnešek z QR kartičky si produkty berou z minula;
- se Zaměřením a bateriemi vypnutým se baterie nenabízejí.
"""

import re
from datetime import timedelta
from urllib.parse import urlencode

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.catalog.models import BatteryItem, Protocol, TestBattery, TestKind
from apps.core import modules
from apps.core.models import Organization, Role, User
from apps.measurements import selection
from apps.measurements.models import ProtocolRun, TestSession
from apps.subjects.models import Sport, Subject, Team

CHECKED = re.compile(r'name="protocols" value="(\d+)" id="[^"]+" checked')


@pytest.fixture(autouse=True)
def _flags():
    modules.forget()
    yield
    modules.forget()


@pytest.fixture
def lab(db, client):
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    user = User.objects.create(username="lab", organization=org, role=Role.LAB)
    florbal = Sport.objects.create(organization=org, code="florbal", name="Florbal")
    team = Team.objects.create(organization=org, sport=florbal, name="A")
    a = Subject.objects.create(organization=org, code="FTVS-0001", sport=florbal,
                               category="U19", team=team)
    b = Subject.objects.create(organization=org, code="FTVS-0002", sport=florbal)
    # produkt Spiroergometrie a modul Laktát (s jedním testem z jiného produktu)
    lactate = TestKind.objects.create(code="laktat", name="Laktátové prahy", order=20,
                                      parent=TestKind.objects.get(code="spiro"))
    lactate.shared_tests.add(_protocol("sprint30"))
    client.force_login(user)
    return {"org": org, "user": user, "florbal": florbal, "team": team, "a": a, "b": b,
            "client": client, "lactate": lactate}


def _protocol(code):
    return Protocol.objects.get(code=code, organization=None)


def _codes(html):
    pks = {int(pk) for pk in CHECKED.findall(html)}
    return sorted(Protocol.objects.filter(pk__in=pks).values_list("code", flat=True))


def _spiro_codes(org):
    kinds, _ = selection.chosen_products(User.objects.get(username="lab"), ["spiro"])
    return [p.code for p in selection.product_protocols(kinds, org)]


def test_individualne_produkt_predvyplni_testy_a_den_si_ho_zapamatuje(lab):
    client, a, org = lab["client"], lab["a"], lab["org"]
    spiro = _spiro_codes(org)
    assert spiro and set(spiro) == {p.code for p in Protocol.objects.filter(family="spiro",
                                                                            is_active=True)}
    # bez minula a bez baterie: Co budete měřit = produkt, nic nevybráno
    html = client.get(f"/mereni/novy/?sportovec={a.pk}").content.decode()
    assert 'name="co" value="produkt" checked' in html and _codes(html) == []
    assert 'name="produkty" value="spiro"' in html
    # vybraný produkt zaškrtne své testy (skupina pojmenovaná po produktu)
    part = client.get("/mereni/novy/baterie/", {"subject": a.pk, "co": "produkt",
                                                "produkty": "spiro", "produkty_vybrano": "1"})
    html = part.content.decode()
    assert _codes(html) == sorted(spiro) and "Spiroergometrie" in html
    # založit: jeden test odškrtnutý – den má jen zaškrtnuté a pamatuje si produkt
    keep = [_protocol(code).pk for code in spiro[:-1]]
    response = client.post("/mereni/novy/", {
        "subject": a.pk, "date": timezone.localdate().isoformat(), "co": "produkt",
        "produkty": "spiro", "produkty_vybrano": "1", "protocols": keep})
    session = TestSession.objects.get(subject=a)
    assert response.status_code == 302
    assert [k.code for k in session.products.all()] == ["spiro"]
    assert sorted(session.protocol_runs.values_list("protocol__code", flat=True)) == \
        sorted(spiro[:-1])
    # testovací den ukáže produkt a nabídne přidat další
    page = client.get(f"/mereni/{session.pk}/").content.decode()
    assert "data-produkty-dne" in page and 'id="pridat-produkt"' in page

    # příště se předvyplní produkty z minula
    html = client.get(f"/mereni/novy/?sportovec={a.pk}&datum="
                      f"{(timezone.localdate() + timedelta(days=30)).isoformat()}").content.decode()
    assert 'name="co" value="produkt" checked' in html
    assert 'name="produkty" value="spiro" checked' in html and _codes(html) == sorted(spiro)


def test_modul_se_meri_se_svym_produktem(lab):
    client, a = lab["client"], lab["a"]
    part = client.get("/mereni/novy/baterie/", {"subject": a.pk, "co": "produkt",
                                                "produkty": "laktat", "produkty_vybrano": "1"})
    html = part.content.decode()
    assert "měří se spolu s produktem Spiroergometrie" in html
    assert 'name="produkty" value="spiro" checked' in html
    assert "sprint30" in _codes(html) and set(_spiro_codes(lab["org"])) <= set(_codes(html))
    # odškrtnout všechno = nic (ne „jako minule“)
    part = client.get("/mereni/novy/baterie/", {"subject": a.pk, "co": "produkt",
                                                "produkty_vybrano": "1"})
    assert _codes(part.content.decode()) == []


def test_den_uz_existuje_a_pridat_produkt(lab):
    client, a, org = lab["client"], lab["a"], lab["org"]
    today = timezone.localdate()
    session = TestSession.objects.create(organization=org, subject=a, date=today)
    ProtocolRun.objects.create(session=session, protocol=_protocol("grip"))
    client.post("/mereni/novy/", {"subject": a.pk, "date": today.isoformat(), "co": "produkt",
                                  "produkty": "spiro", "produkty_vybrano": "1",
                                  "protocols": [_protocol(_spiro_codes(org)[0]).pk]})
    assert TestSession.objects.filter(subject=a).count() == 1
    assert [k.code for k in session.products.all()] == ["spiro"]
    # přidat produkt na testovacím dni: jeho testy (modul i se svým produktem)
    client.post(f"/mereni/{session.pk}/produkt/", {"produkt": "laktat"})
    assert {k.code for k in session.products.all()} == {"spiro", "laktat"}
    codes = set(session.protocol_runs.values_list("protocol__code", flat=True))
    assert {"grip", "sprint30"} | set(_spiro_codes(org)) == codes
    # pořadí dne podle produktů: spiroergometrie, pak modul; grip (mimo produkty) na konci
    from apps.measurements.views import _in_battery_order

    order = [r.protocol.code for r in _in_battery_order(session, session.protocol_runs.all())]
    assert order[-1] == "grip" and order.index("sprint30") > max(
        order.index(c) for c in _spiro_codes(org))


def test_tymove_testovani_podle_produktu_a_skupiny(lab):
    client, a, b, florbal, team = lab["client"], lab["a"], lab["b"], lab["florbal"], lab["team"]
    groups = [o["value"] for g in selection.groups(lab["user"]) for o in g["options"]]
    assert groups == [f"sport-{florbal.pk}", f"kat-{florbal.pk}-U19", f"tym-{team.pk}"]
    assert [s.code for s in selection.group_subjects(lab["user"], f"kat-{florbal.pk}-U19")[0]] \
        == ["FTVS-0001"]

    day = timezone.localdate().isoformat()
    query = {"skupina": f"sport-{florbal.pk}", "co": "produkt", "produkty": "spiro",
             "datum": day}
    page = client.get("/testovani/?" + urlencode(query))
    html = page.content.decode()
    assert [p.code for p in page.context["protocols"]] == _spiro_codes(lab["org"])
    assert len(page.context["rows"]) == 2 and 'class="vyber-cip je-vybrany"' in html
    # založit vybraným: den s testy produktu a se zapamatovaným produktem
    response = client.post("/testovani/", {**query, "sportovec": [a.pk]})
    assert response.status_code == 302 and "produkty=spiro" in response.url
    session = TestSession.objects.get(subject=a)
    assert [k.code for k in session.products.all()] == ["spiro"]
    assert not TestSession.objects.filter(subject=b).exists()
    # bez výběru produktu výzva, žádná tabulka
    page = client.get("/testovani/?" + urlencode({"skupina": f"tym-{team.pk}", "co": "produkt"}))
    assert "data-vyberte" in page.content.decode() and page.context["rows"] == []

    # sada testů ručně
    grip = _protocol("grip")
    page = client.get("/testovani/?" + urlencode({"skupina": f"tym-{team.pk}", "co": "sada",
                                                   "sada": "rucne", "testy": grip.pk}))
    assert [p.code for p in page.context["protocols"]] == ["grip"]
    assert [r["subject"].code for r in page.context["rows"]] == ["FTVS-0001"]


def test_tymove_testovani_baterie_a_starsi_odkazy(lab):
    client, florbal = lab["client"], lab["florbal"]
    battery = TestBattery.objects.create(organization=lab["org"], sport=florbal)
    BatteryItem.objects.create(battery=battery, protocol=_protocol("cmj"), order=1)
    # starší odkaz (Přehled na týden, import): skupina i sada podle baterie
    page = client.get(f"/testovani/?baterie={battery.pk}")
    assert page.context["co"] == "sada" and page.context["battery"] == battery
    assert page.context["group"] == f"sport-{florbal.pk}"
    assert [p.code for p in page.context["protocols"]] == ["cmj"]
    client.post("/testovani/", {"skupina": f"sport-{florbal.pk}", "co": "sada",
                                "sada": battery.pk, "sportovec": [lab["a"].pk]})
    assert TestSession.objects.get(subject=lab["a"]).battery == battery
    # Zaměření a baterie vypnuté: baterie se nenabízí, jen testy ručně
    org = lab["org"]
    org.show_sports = False
    org.save()
    page = client.get("/testovani/?" + urlencode({"skupina": f"sport-{florbal.pk}",
                                                   "co": "sada"}))
    assert page.context["batteries"] == [] and page.context["sada"] == "rucne"
    html = client.get(f"/mereni/novy/?sportovec={lab['b'].pk}").content.decode()
    assert "Baterie sportu" not in html and "nemá baterii testů" not in html


def test_zopakovat_a_dnesek_z_qr_berou_produkty_z_minula(lab):
    client, a, org = lab["client"], lab["a"], lab["org"]
    before = TestSession.objects.create(organization=org, subject=a,
                                        date=timezone.localdate() - timedelta(days=20))
    before.products.add(TestKind.objects.get(code="spiro"))
    ProtocolRun.objects.create(session=before, protocol=_protocol(_spiro_codes(org)[0]))
    # dnešek z QR kartičky: testy produktů z minula
    page = client.get(f"/sportovci/{a.pk}/dnes/").content.decode()
    assert "Založí se s produkty jako minule – Spiroergometrie" in page
    client.post(f"/sportovci/{a.pk}/dnes/")
    today = TestSession.objects.get(subject=a, date=timezone.localdate())
    assert [k.code for k in today.products.all()] == ["spiro"]
    assert set(today.protocol_runs.values_list("protocol__code", flat=True)) == \
        set(_spiro_codes(org))
    # zopakovat den přenese i produkty
    today.delete()
    client.post(f"/mereni/{before.pk}/zopakovat/", {"datum": timezone.localdate().isoformat()})
    again = TestSession.objects.get(subject=a, date=timezone.localdate())
    assert [k.code for k in again.products.all()] == ["spiro"]
