"""
Co budete měřit? – jedna nabídka pro Individuální i Týmové testování (selection.py, co_merit.js).

- produkty, balíčky pro sport a jednotlivé testy jdou zaškrtnout dohromady; rozhodují
  zaškrtnuté testy, den si zapamatuje produkty i balíček a testy seřadí podle nich;
- předvybrané je, co se měřilo minule, produkty z karty, nebo balíček sportu klienta;
  volitelný modul přidá i svůj produkt;
- na testovacím dni jde přidat produkt i balíček;
- Týmové testování: předvybraný balíček sportu nebo produkt skupiny; po změně skupiny zůstane,
  co už někdo zaškrtl; starší odkazy s ?baterie= dál fungují;
- Zopakovat den a dnešek z QR kartičky si výběr berou z minula;
- vypnuté balíčky nabídka přizná, nezmizí mlčky.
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

CHECKED = re.compile(r'name="(?:protocols|testy)" value="(\d+)" checked')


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
    lactate.protocols.add(_protocol("sprint30"))
    client.force_login(user)
    return {"org": org, "user": user, "florbal": florbal, "team": team, "a": a, "b": b,
            "client": client, "lactate": lactate}


def _protocol(code):
    return Protocol.objects.get(code=code, organization=None)


def _codes(html):
    pks = {int(pk) for pk in CHECKED.findall(html)}
    return sorted(Protocol.objects.filter(pk__in=pks).values_list("code", flat=True))


def _spiro_codes(org):
    offer = selection.Offer(User.objects.get(username="lab"))
    return [p.code for p in offer.choose(products=["spiro"]).tests]


def _package(lab, codes, *, sport=None, category="", name=""):
    battery = TestBattery.objects.create(organization=lab["org"], sport=sport or lab["florbal"],
                                         category=category, name=name)
    for order, code in enumerate(codes, start=1):
        BatteryItem.objects.create(battery=battery, protocol=_protocol(code), order=order)
    return battery


def _pks(*codes):
    return [_protocol(code).pk for code in codes]


def _measured(session):
    """Kódy testů dne v pořadí, v jakém se měří."""
    from apps.measurements.views import _in_battery_order

    return [r.protocol.code for r in _in_battery_order(session, session.protocol_runs.all())]


def test_produkt_balicek_a_test_dohromady(lab):
    client, a, org = lab["client"], lab["a"], lab["org"]
    spiro = _spiro_codes(org)
    assert spiro and set(spiro) == {p.code for p in Protocol.objects.filter(family="spiro",
                                                                            is_active=True)}
    package = _package(lab, ["imtp", "cmj"])
    page = client.get(f"/mereni/novy/?klient={a.pk}")
    html, offer = page.content.decode(), page.context["setup"]["offer"]
    for title in ("Produkty", "Balíčky pro sport", "Jednotlivé testy"):
        assert f">{title}" in html
    # předvybraný je balíček sportu klienta a stránka řekne proč
    assert f'name="balicky" value="{package.pk}" checked' in html
    assert _codes(html) == ["cmj", "imtp"]
    assert "Předvybraný je balíček Florbal, sport klienta." in html
    assert [(r["label"], r["own"]) for r in offer["packages"]] == [("Florbal", True)]
    # každý produkt a balíček ví, které testy zaškrtne (klikání řeší co_merit.js)
    assert f'data-testy="{" ".join(str(pk) for pk in _pks("imtp", "cmj"))}"' in html
    row = next(r for r in offer["products"] if r["code"] == "spiro")
    assert row["tests"] == _pks(*spiro) and not row["checked"]
    # Bude se měřit: v pořadí balíčku a s tím, odkud test je
    assert [r["origin"] for r in offer["result"]] == ["balíček Florbal"] * 2
    assert html.index("Bude se měřit 2 testy") < html.index("Založit testovací den</button>")

    # balíček + produkt bez jednoho testu + samostatný test
    client.post("/mereni/novy/", {
        "subject": a.pk, "date": timezone.localdate().isoformat(), "produkty": "spiro",
        "balicky": package.pk, "protocols": _pks("grip", *spiro[1:], "cmj", "imtp")})
    session = TestSession.objects.get(subject=a)
    assert [k.code for k in session.products.all()] == ["spiro"] and session.battery == package
    # měří se nejdřív balíček ve svém pořadí, pak produkt, nakonec test přidaný zvlášť
    order = ["imtp", "cmj", *spiro[1:], "grip"]
    assert _measured(session) == order
    assert [r.protocol.code for r in session.protocol_runs.order_by("pk")] == order

    # příště se předvybere totéž a „Měřit totéž“ zaškrtne přesně to, co se měřilo
    later = (timezone.localdate() + timedelta(days=30)).isoformat()
    page = client.get(f"/mereni/novy/?klient={a.pk}&datum={later}")
    html, setup = page.content.decode(), page.context["setup"]
    assert 'name="produkty" value="spiro" checked' in html
    assert _codes(html) == sorted(["imtp", "cmj", *spiro])
    assert "Předvybrané je to, co se měřilo minule." in html and "data-totez" in html
    assert set(setup["again"]["tests"]) == set(_pks(*order))
    assert setup["again"]["products"] == ["spiro"] and setup["again"]["packages"] == [package.pk]


def test_vyber_se_drzi_a_u_jineho_klienta_se_predvybere_jeho(lab):
    client, a, b = lab["client"], lab["a"], lab["b"]
    _package(lab, ["cmj"])
    url = "/mereni/novy/vyber/"
    chosen = {"vybrano": "1", "upraveno": "1", "protocols": _pks("grip", "imtp")}
    # zaškrtnuté dřív než klient, nebo po změně data: zůstane
    for before in ("", str(a.pk)):
        html = client.get(url, {**chosen, "subject": a.pk, "pro_klienta": before}).content.decode()
        assert _codes(html) == ["grip", "imtp"] and 'name="upraveno" value="1"' in html
    # jiný klient, nebo nic neupravené: předvybere se klientův výběr
    for query in ({**chosen, "subject": b.pk, "pro_klienta": a.pk},
                  {**chosen, "upraveno": "", "subject": a.pk, "pro_klienta": a.pk}):
        html = client.get(url, query).content.decode()
        assert _codes(html) == ["cmj"] and 'name="upraveno" value=""' in html
    # odškrtnout všechno = nic (ne předvybraný balíček)
    html = client.get(url, {"vybrano": "1", "upraveno": "1", "subject": a.pk,
                            "pro_klienta": a.pk}).content.decode()
    assert _codes(html) == []


def test_modul_se_meri_se_svym_produktem(lab):
    client, a = lab["client"], lab["a"]
    html = client.get(f"/mereni/novy/?klient={a.pk}&produkty=laktat").content.decode()
    assert "měří se spolu s produktem Spiroergometrie. Proto je vybraný i ten." in html
    assert 'name="produkty" value="spiro" checked' in html and 'data-rodic="spiro"' in html
    assert set(_codes(html)) == {"sprint30", *_spiro_codes(lab["org"])}


def test_den_uz_existuje_a_pridat_produkt_i_balicek(lab):
    client, a, org = lab["client"], lab["a"], lab["org"]
    today, package = timezone.localdate(), _package(lab, ["imtp"])
    session = TestSession.objects.create(organization=org, subject=a, date=today)
    ProtocolRun.objects.create(session=session, protocol=_protocol("grip"))
    client.post("/mereni/novy/", {"subject": a.pk, "date": today.isoformat(),
                                  "produkty": "spiro",
                                  "protocols": _pks(_spiro_codes(org)[0])})
    assert TestSession.objects.filter(subject=a).count() == 1
    assert [k.code for k in session.products.all()] == ["spiro"]
    page = client.get(f"/mereni/{session.pk}/").content.decode()
    assert "data-produkty-dne" in page and "Přidat produkt nebo balíček" in page
    assert '<option value="laktat">' in page and '<option value="spiro">' not in page
    assert f'<option value="balicek-{package.pk}">Florbal</option>' in page
    # přidat produkt na testovacím dni: jeho testy (modul i se svým produktem)
    client.post(f"/mereni/{session.pk}/produkt/", {"produkt": "laktat"})
    assert {k.code for k in session.products.all()} == {"spiro", "laktat"}
    assert set(_measured(session)) == {"grip", "sprint30", *_spiro_codes(org)}
    # pořadí dne podle produktů: spiroergometrie, pak modul; grip (mimo produkty) na konci
    order = _measured(session)
    assert order[-1] == "grip" and order.index("sprint30") > max(
        order.index(c) for c in _spiro_codes(org))
    # balíček přidá své testy, den si ho zapamatuje a jeho testy jdou první
    client.post(f"/mereni/{session.pk}/produkt/", {"produkt": f"balicek-{package.pk}"})
    session.refresh_from_db()
    assert session.battery == package and _measured(session)[0] == "imtp"
    response = client.post(f"/mereni/{session.pk}/produkt/", {"produkt": "nic"}, follow=True)
    assert "Vyberte produkt nebo balíček." in response.content.decode()


def test_tymove_testovani_stejna_nabidka(lab):
    client, a, b, florbal, team = lab["client"], lab["a"], lab["b"], lab["florbal"], lab["team"]
    groups = [o["value"] for g in selection.groups(lab["user"]) for o in g["options"]]
    assert groups == [f"sport-{florbal.pk}", f"kat-{florbal.pk}-U19", f"tym-{team.pk}"]
    assert [s.code for s in selection.group_subjects(lab["user"], f"kat-{florbal.pk}-U19")[0]] \
        == ["FTVS-0001"]
    spiro, day = _spiro_codes(lab["org"]), timezone.localdate().isoformat()
    sport = {"skupina": f"sport-{florbal.pk}", "datum": day}

    # bez balíčku se nepředvybere nic a stránka řekne, co udělat
    page = client.get("/testovani/?" + urlencode(sport))
    html = page.content.decode()
    assert "data-vyberte" in html and page.context["rows"] == []
    assert "Florbal zatím balíček nemá" in html
    for title in ("Produkty", "Balíčky pro sport", "Jednotlivé testy"):
        assert f">{title}" in html
    # předvybraný je balíček sportu
    package = _package(lab, ["imtp", "cmj"])
    page = client.get("/testovani/?" + urlencode(sport))
    assert [p.code for p in page.context["protocols"]] == ["imtp", "cmj"]
    assert "sport skupiny" in page.content.decode()

    # balíček, produkt a test dohromady: sloupce tabulky, každý jde křížkem odebrat
    query = {**sport, "vybrano": "1", "upraveno": "1", "balicky": package.pk, "produkty": "spiro",
             "testy": _pks("imtp", "cmj", "grip", *spiro)}
    page = client.get("/testovani/?" + urlencode(query, doseq=True))
    html = page.content.decode()
    order = ["imtp", "cmj", *spiro, "grip"]
    assert [p.code for p in page.context["protocols"]] == order and len(page.context["rows"]) == 2
    assert html.count("data-bez=") == len(order)
    # obnovení jen tabulky (HTMX) a adresa výběru, která platí i po návratu
    assert 'hx-select="#tym-tabulka"' in html and 'data-adresa="?datum=' in html
    # založit vybraným: den s testy, produktem a balíčkem
    response = client.post("/testovani/", {**query, "sportovec": [a.pk]})
    assert response.status_code == 302 and "produkty=spiro" in response.url
    session = TestSession.objects.get(subject=a)
    assert [k.code for k in session.products.all()] == ["spiro"] and session.battery == package
    assert _measured(session) == order and not TestSession.objects.filter(subject=b).exists()
    page = client.get(response.url)                      # po založení je vidět tentýž výběr
    assert [p.code for p in page.context["protocols"]] == order


def test_zmena_skupiny_nezahodi_co_uz_nekdo_zaskrtl(lab):
    client, florbal, org = lab["client"], lab["florbal"], lab["org"]
    judo = Sport.objects.create(organization=org, code="judo", name="Judo")
    Subject.objects.create(organization=org, code="FTVS-0003", sport=judo)
    first, second = _package(lab, ["cmj"]), _package(lab, ["grip"], sport=judo)
    chosen = {"skupina": f"sport-{judo.pk}", "pro_skupinu": f"sport-{florbal.pk}",
              "vybrano": "1", "balicky": first.pk, "testy": _pks("cmj")}
    # nic neupravené: jiná skupina dostane svůj balíček
    page = client.get("/testovani/?" + urlencode(chosen, doseq=True))
    assert page.context["battery"] == second
    # upravené: zůstane, jak to je
    page = client.get("/testovani/?" + urlencode({**chosen, "upraveno": "1"}, doseq=True))
    assert page.context["battery"] == first and 'name="upraveno" value="1"' in \
        page.content.decode()


def test_starsi_odkazy_a_vypnute_balicky(lab):
    client, florbal, org = lab["client"], lab["florbal"], lab["org"]
    battery = _package(lab, ["cmj"])
    # starší odkaz (Přehled na týden, import, záložka): skupina i balíček podle baterie
    page = client.get(f"/testovani/?baterie={battery.pk}")
    assert page.context["battery"] == battery
    assert page.context["group"] == f"sport-{florbal.pk}"
    assert [p.code for p in page.context["protocols"]] == ["cmj"]
    for old, codes in (({"co": "sada", "sada": battery.pk}, ["cmj"]),
                       ({"co": "produkt", "produkty": "spiro"}, _spiro_codes(org)),
                       ({"co": "sada", "sada": "rucne", "testy": _pks("grip")}, ["grip"])):
        page = client.get("/testovani/?" + urlencode({"skupina": f"sport-{florbal.pk}", **old},
                                                     doseq=True))
        assert [p.code for p in page.context["protocols"]] == codes
    # vypnuté balíčky se nenabízejí, ale skupina nezmizí mlčky
    org.show_sports = False
    org.save()
    for url in (f"/testovani/?skupina=sport-{florbal.pk}", f"/mereni/novy/?klient={lab['b'].pk}"):
        html = client.get(url).content.decode()
        assert "Pracoviště má balíčky vypnuté." in html and 'name="balicky"' not in html
        assert "zatím balíček nemá" not in html


def test_balicek_jineho_sportu_prazdny_a_vypnuty_test(lab):
    client, org, a = lab["client"], lab["org"], lab["a"]
    judo = Sport.objects.create(organization=org, code="judo", name="Judo")
    other = _package(lab, ["grip"], sport=judo, name="Silový blok")
    _package(lab, [], sport=judo, category="děti")                   # prázdný: není co měřit
    mine = _package(lab, ["cmj", "dsi", "imtp"])
    Protocol.objects.filter(code="imtp").update(is_active=False)
    page = client.get(f"/mereni/novy/?klient={a.pk}")
    html, offer = page.content.decode(), page.context["setup"]["offer"]
    assert [r["label"] for r in offer["packages"]] == ["Florbal", "Judo: Silový blok"]
    assert "je vypnutý test" in html and "Dopočítá se samo, neměří se:" in html
    assert _codes(html) == ["cmj"]
    # test mimo nabídku se nezaloží ani podvrženým výběrem
    choice = selection.Offer(lab["user"]).choose(packages=[mine.pk, other.pk, 999],
                                                 products=["neznamy"], extra=_pks("imtp", "dsi"))
    assert [p.code for p in choice.tests] == ["cmj", "grip"] and choice.products == []


def test_zopakovat_a_dnesek_z_qr_berou_produkty_z_minula(lab):
    client, a, org = lab["client"], lab["a"], lab["org"]
    before = TestSession.objects.create(organization=org, subject=a,
                                        date=timezone.localdate() - timedelta(days=20))
    before.products.add(TestKind.objects.get(code="spiro"))
    ProtocolRun.objects.create(session=before, protocol=_protocol(_spiro_codes(org)[0]))
    # dnešek z QR kartičky: testy produktů z minula
    page = client.get(f"/klienti/{a.pk}/dnes/").content.decode()
    assert "Předvybrané je to, co se měřilo minule." in page
    client.post(f"/klienti/{a.pk}/dnes/")
    today = TestSession.objects.get(subject=a, date=timezone.localdate())
    assert [k.code for k in today.products.all()] == ["spiro"]
    assert set(today.protocol_runs.values_list("protocol__code", flat=True)) == \
        set(_spiro_codes(org))
    # zopakovat den přenese i produkty
    today.delete()
    client.post(f"/mereni/{before.pk}/zopakovat/", {"datum": timezone.localdate().isoformat()})
    again = TestSession.objects.get(subject=a, date=timezone.localdate())
    assert [k.code for k in again.products.all()] == ["spiro"]
