"""
Produkty (Metodika testování → Produkty, dříve Druhy testů – docs/produkty.md).

- výchozí produkty (dřívější druhy) vzniknou migrací se stejnými kódy; formulář testu,
  testovací den a přístupy berou seznam z databáze;
- testy jsou samostatné, produkt je jejich výběr: test může být ve více produktech, na
  stránce produktu se přidá a odebere (Odebrat u každého testu), v úpravě testu se produkty
  zaškrtnou – test se tím nemění a naměřená data zůstávají;
- test nastavuje správce a metodik, který odpovídá za některý produkt, ve kterém test je;
- seznam řekne u každého produktu, jak daleko je, a má jedno tlačítko (Začít, Pokračovat,
  Otevřít), které vede tam, kde se má pokračovat; produkt má tři kroky (Pro klienta, Testy,
  Co zpráva řekne) a zbytek v Dalších možnostech;
- nový produkt založí kterýkoli metodik s nastavením testů a rovnou za něj odpovídá;
- upravit, seřadit, skládat testy a přidat nebo odebrat odpovědného metodika smí správce
  a odpovědný metodik; změna odpovědnosti je v historii přístupu kolegy;
- smazat jde produkt vždy: testy a data zůstanou, vlastní podoba zprávy produktu zmizí, moduly
  se osamostatní, testovací dny ho přestanou pamatovat, z přístupů kolegů zmizí;
- produkty se přenášejí s katalogem (popis, modul, testy v produktu) bez lidí; starší
  soubory platí dál;
- z vnějšího vchodu (internet) se přístupy kolegů nemění;
- Kdo za co odpovídá chce u produktu s testy popis pro klienta, pak čtyři otázky u výsledků
  (tests/test_odpovednosti.py, tests/test_metodika_produkt.py).
"""

import re

from django.urls import reverse

from apps.catalog import responsibility, transfer
from apps.catalog.models import MetricDef, Protocol, TestFamily, TestKind, kind_label
from apps.core import access
from apps.core.models import Role
from apps.measurements.models import TestSession
from apps.reports import blocks
from apps.reports.models import Audience, ReportTemplate
from tests.test_pristupy import _client, _user, lab  # noqa: F401  (fixtura)

URL = "/sporty/produkty/"


def _detail(code: str) -> str:
    return reverse("product_detail", args=[code])


def _kinds(user) -> set:
    """Produkty v rozsahu účtu, jak jsou teď v databázi (bez zapamatovaného přístupu)."""
    access.forget(user)
    return access.families(user)


def _metodik(org, username, families):
    return _user(org, Role.METHODOLOGIST, username, configured=True, all_families=False,
                 families=list(families))


def _row(page: str, code: str) -> str:
    """Řádek produktu v seznamu."""
    return page.split(f'data-produkt="{code}"')[1].split("</li>")[0]


def _codes(kind_code: str) -> set:
    return set(TestKind.objects.get(code=kind_code).protocols.values_list("code", flat=True))


def _test_form(name, products, **extra):
    """Formulář testu, jak ho pošle prohlížeč (zaškrtnuté produkty)."""
    return {"name": name, "produkty_vybrano": "1", "produkty": list(products), "trials": "3",
            "active": "on", "radek": ["0"], "m0_metric": "nova", "m0_new_name": f"{name} – max",
            "m0_new_unit": "Nm", "m0_new_dir": "higher", "m0_new_rule": "nejlepsi",
            "m0_new_decimals": "1", "m0_sides": ["L", "R"], "m0_primary": "on", **extra}


def test_vychozi_produkty_a_seznam_z_databaze(lab):  # noqa: F811
    assert [k.code for k in TestKind.objects.all()] == [
        "force_plate", "dynamometry", "spiro", "body_comp", "field", "other"]
    assert kind_label("spiro") == "Spiroergometrie" and kind_label("neznamy") == "neznamy"
    assert TestKind.default_code() == TestFamily.FIELD
    # testy startovního katalogu jsou ve svém výchozím produktu
    assert "cmj" in _codes("force_plate") and "spiro_ramp" in _codes("spiro")
    TestKind.objects.create(code="izokinetika", name="Izokinetika", order=7)
    admin = _client(lab["admin"])
    page = admin.get(reverse("test_new")).content.decode()
    assert 'name="produkty" value="izokinetika"' in page and "V produktech" in page
    page = admin.get(reverse("colleague_access", args=[lab["admin"].pk])).content.decode()
    assert 'value="izokinetika"' in page and "Produkty, za které odpovídá" in page
    tests_page = admin.get(reverse("test_list")).content.decode()
    assert "v produktech: " in tests_page and _detail("force_plate") in tests_page
    # záložka Produkty v Metodice a stará adresa Druhů testů vede sem
    assert 'href="/sporty/produkty/"' in tests_page
    response = admin.get("/sporty/testy/druhy/")
    assert response.status_code in (301, 302) and response["Location"] == URL
    # nový test z produktu má produkt zaškrtnutý a vrací se k produktu
    page = admin.get(reverse("test_new") + "?produkt=spiro").content.decode()
    assert 'name="produkty" value="spiro" checked' in page
    assert 'name="zpet_produkt" value="spiro"' in page and "Zpět k produktu" in page


def test_seznam_a_stranka_produktu(lab):  # noqa: F811
    org = lab["org"]
    jana = _metodik(org, "jana", [TestFamily.SPIROERGOMETRY])
    page = _client(jana).get(URL).content.decode()
    spiro = _row(page, "spiro")
    # u svého produktu jedno tlačítko, které vede na krok, kde se má začít
    assert "Začít" in spiro and f'{_detail("spiro")}?krok=1' in spiro and "btn-primary" in spiro
    assert 'value="smazat"' not in page                                # mazání není v seznamu
    # cizí produkty jsou sbalené a jen se otevřou
    assert "Produkty, za které odpovídají jiní" in page
    force = _row(page, "force_plate")
    assert "Otevřít" in force and "Začít" not in force
    # stránka produktu: tři kroky, zbytek v Dalších možnostech
    page = _client(jana).get(_detail("spiro")).content.decode()
    assert [m for m in re.findall(r'data-krok="(\d)"', page)] == ["1", "2", "3"]
    for marker in ('id="pro-klienta"', "data-upravit-produkt", 'id="dalsi-moznosti"',
                   'id="odpovida"', "Smazat produkt"):
        assert marker in page, marker
    page = _client(jana).get(_detail("spiro") + "?krok=2").content.decode()
    assert "data-testy-produktu" in page and "data-novy-test" in page
    assert _client(jana).get(_detail("spiro") + "?krok=3").status_code == 200
    # cizí produkt jen ke čtení ve všech třech krocích
    for step in "123":
        page = _client(jana).get(_detail("force_plate") + f"?krok={step}").content.decode()
        assert "data-upravit-produkt" not in page and "data-testy-produktu" not in page
        assert "Smazat produkt" not in page and "Odpovědět" not in page
    assert "upravuje správce nebo metodik" in _client(jana).get(
        _detail("force_plate") + "?krok=1").content.decode()
    assert _client(jana).get(_detail("neni")).status_code == 404


def test_metodik_zalozi_produkt_a_rovnou_za_nej_odpovida(lab):  # noqa: F811
    org = lab["org"]
    metodik = _metodik(org, "metodik", [TestFamily.FORCE_PLATE])
    client = _client(metodik)
    response = client.post(URL, {"akce": "novy", "name": "Izokinetika",
                                 "description": "Izokinetický dynamometr, koleno.",
                                 "output": "Moment síly, poměr stran."})
    kind = TestKind.objects.get(name="Izokinetika")
    # popis je vyplněný → rovnou na výběr testů
    assert response.url == _detail("izokinetika") + "?krok=2"
    assert kind.code == "izokinetika" and kind.order == 7
    assert (kind.description, kind.output) == ("Izokinetický dynamometr, koleno.",
                                               "Moment síly, poměr stran.")
    assert _kinds(metodik) == {"force_plate", "izokinetika"}
    history = " ".join(h["co"] for h in access.history(metodik))
    assert "Izokinetika" in history and "založil produkt" in history

    # Nový test v produktu: zaškrtnutý produkt, po uložení zpět na stránku produktu
    response = client.post(reverse("test_new"), _test_form(
        "Izokinetika kolene", ["izokinetika"], zpet_produkt="izokinetika"))
    assert response.url == _detail("izokinetika") + "?krok=2"
    protocol = Protocol.objects.get(name="Izokinetika kolene")
    assert protocol.family == "izokinetika" and _codes("izokinetika") == {protocol.code}
    assert MetricDef.objects.get(name="Izokinetika kolene – max").family == "izokinetika"
    # jen cizí produkt zaškrtnutý: metodik by test nemohl dál nastavovat – nevznikne
    page = client.post(reverse("test_new"), _test_form("Cizí", ["spiro"]),
                       follow=True).content.decode()
    assert "Zaškrtněte aspoň jeden produkt, za který odpovídáte" in page
    assert not Protocol.objects.filter(name="Cizí").exists()
    # starší formulář (jeden produkt v „family“) platí dál
    legacy = {k: v for k, v in _test_form("Starý formulář", []).items()
              if k not in ("produkty", "produkty_vybrano")}
    client.post(reverse("test_new"), {**legacy, "family": "izokinetika"})
    assert "izokinetika" in set(Protocol.objects.get(name="Starý formulář").products
                                .values_list("code", flat=True))

    # stejný název podruhé nevznikne; bez nastavení testů produkt nezaloží
    client.post(URL, {"akce": "novy", "name": "izokinetika"})
    assert TestKind.objects.filter(name__iexact="izokinetika").count() == 1
    laborant = _user(org, Role.LAB, "laborant", configured=True, settings_tests=False)
    assert _client(laborant).post(URL, {"akce": "novy", "name": "Tajný"}).status_code == 403
    assert not TestKind.objects.filter(name="Tajný").exists()


def test_testy_jsou_samostatne_pridat_odebrat_a_kdo_je_nastavuje(lab):  # noqa: F811
    org = lab["org"]
    jana = _metodik(org, "jana", [TestFamily.SPIROERGOMETRY])
    petr = _metodik(org, "petr", [TestFamily.FORCE_PLATE])
    cmj = Protocol.objects.get(code="cmj", organization=None)
    measured = TestSession.objects.filter(protocol_runs__protocol=cmj).count()
    assert measured                                       # cmj se měřil (data klientů)
    assert _client(jana).get(reverse("test_edit", args=[cmj.pk])).status_code == 302

    # Jana přidá Petrův test do svého produktu – je v obou a Jana ho teď smí nastavovat
    _client(jana).post(_detail("spiro"), {"akce": "pridat_test", "test": cmj.pk})
    assert "cmj" in _codes("spiro") and "cmj" in _codes("force_plate")
    assert _client(jana).get(reverse("test_edit", args=[cmj.pk])).status_code == 200
    page = _client(jana).get(_detail("spiro") + "?krok=2").content.decode()
    assert f'name="testy" value="{cmj.pk}" checked' in page
    # u testu je vidět, ve kterých produktech je; cizí produkt nejde zaškrtnout
    form = _client(jana).get(reverse("test_edit", args=[cmj.pk])).content.decode()
    assert 'name="produkty" value="spiro" checked' in form
    assert 'name="produkty" value="force_plate" checked disabled' in form
    assert "Spiroergometrie" in _client(jana).get(reverse("test_list")).content.decode()

    # Petr test ze svého produktu odebere: test zůstane (i data), jen už v produktu není
    response = _client(petr).post(_detail("force_plate"), {"akce": "odebrat_test",
                                                           "test": cmj.pk}, follow=True)
    assert "Test sám i naměřená data zůstávají" in response.content.decode()
    assert "cmj" not in _codes("force_plate") and "cmj" in _codes("spiro")
    assert Protocol.objects.filter(pk=cmj.pk, is_active=True).exists()
    assert TestSession.objects.filter(protocol_runs__protocol=cmj).count() == measured
    # teď ho nastavuje jen Jana (a správce)
    assert _client(petr).get(reverse("test_edit", args=[cmj.pk])).status_code == 302
    assert _client(lab["admin"]).get(reverse("test_edit", args=[cmj.pk])).status_code == 200

    # cizí produkt test nepřidá ani neodebere
    sprint = Protocol.objects.get(code="sprint30", organization=None)
    _client(petr).post(_detail("spiro"), {"akce": "pridat_test", "test": sprint.pk})
    _client(petr).post(_detail("spiro"), {"akce": "odebrat_test", "test": cmj.pk})
    assert "sprint30" not in _codes("spiro") and "cmj" in _codes("spiro")
    # test, který pracoviště neměří (vypnutý), do produktu přidat nejde
    Protocol.objects.filter(pk=sprint.pk).update(is_active=False)
    page = _client(jana).post(_detail("spiro"), {"akce": "pridat_test", "test": sprint.pk},
                              follow=True).content.decode()
    assert "pracoviště neměří" in page and "sprint30" not in _codes("spiro")
    Protocol.objects.filter(pk=sprint.pk).update(is_active=True)
    # Jana nemůže odškrtnout svůj poslední produkt (test by nemohla dál nastavovat)
    page = _client(jana).post(reverse("test_edit", args=[cmj.pk]), _test_form(
        cmj.name, [], m0_metric=str(MetricDef.objects.get(code="cmj_height").pk)),
        follow=True).content.decode()
    assert "Zaškrtněte aspoň jeden produkt" in page and "cmj" in _codes("spiro")
    # zaškrtnutím v úpravě testu se test do produktu přidá (správce smí všechny)
    admin = _client(lab["admin"])
    admin.post(reverse("test_edit", args=[sprint.pk]), _test_form(
        sprint.name, ["field", "spiro"],
        m0_metric=str(MetricDef.objects.get(code="sprint_30m").pk)))
    assert "sprint30" in _codes("spiro") and "sprint30" in _codes("field")


def test_volitelny_modul_jedna_uroven_a_pod_svym_produktem(lab):  # noqa: F811
    admin = _client(lab["admin"])
    admin.post(URL, {"akce": "novy", "name": "Laktátové prahy", "parent": "spiro",
                     "description": "Odběry laktátu při zátěžovém testu.",
                     "output": "Laktátová křivka a prahy."})
    lactate = TestKind.objects.get(name="Laktátové prahy")
    assert lactate.parent.code == "spiro" and list(TestKind.objects.get(code="spiro").modules
                                                   .all()) == [lactate]
    page = admin.get(URL).content.decode()
    # modul je v tabulce hned pod svým produktem a odkazuje na něj
    order = [part.split('"')[0] for part in page.split('data-produkt="')[1:]]
    assert order.index("laktatove-prahy") == order.index("spiro") + 1
    assert "volitelný modul k produktu Spiroergometrie" in _row(page, "laktatove-prahy")
    assert "Volitelné moduly" in admin.get(_detail("spiro")).content.decode()
    # modul se nastavuje v Dalších možnostech produktu; bez popisu a názvu ve formuláři
    page = admin.get(_detail("laktatove-prahy")).content.decode()
    assert "Volitelný modul k jinému produktu" in page and 'value="modul"' in page

    # modul moduly nemá a produkt s moduly modulem být nemůže
    admin.post(URL, {"akce": "novy", "name": "Modul modulu", "parent": "laktatove-prahy"})
    assert not TestKind.objects.filter(name="Modul modulu").exists()
    admin.post(_detail("spiro"), {"akce": "upravit", "name": "Spiroergometrie",
                                  "parent": "force_plate"})
    assert TestKind.objects.get(code="spiro").parent is None
    # šipky (v přehledu) posouvají modul jen u jeho produktu, pořadí zůstane souvislé
    admin.post(URL, {"akce": "novy", "name": "Moxy", "parent": "spiro"})
    response = admin.post(_detail("moxy"), {"akce": "nahoru", "zpet": "prehled"})
    assert response.url == URL
    page = admin.get(URL).content.decode()
    order = [part.split('"')[0] for part in page.split('data-produkt="')[1:]]
    assert order[order.index("spiro") + 1: order.index("spiro") + 3] == ["moxy",
                                                                       "laktatove-prahy"]
    assert sorted(TestKind.objects.values_list("order", flat=True)) == list(range(1, 9))
    admin.post(_detail("spiro"), {"akce": "nahoru", "zpet": "prehled"})
    assert [k.code for k in TestKind.objects.all()][:2] == ["force_plate", "spiro"]
    # uložit první krok modulu vazbu nezruší; zrušit modul = samostatný produkt
    admin.post(_detail("moxy"), {"akce": "upravit", "name": "Moxy", "krok": "1", "dal": "1"})
    assert TestKind.objects.get(code="moxy").parent.code == "spiro"
    admin.post(_detail("moxy"), {"akce": "modul", "parent": ""})
    assert TestKind.objects.get(code="moxy").parent is None
    admin.post(_detail("moxy"), {"akce": "modul", "parent": "laktatove-prahy"})
    assert TestKind.objects.get(code="moxy").parent is None         # modul modulu nejde


def test_sprava_a_odpovedni_jen_odpovedny_metodik_a_spravce(lab):  # noqa: F811
    org = lab["org"]
    jana = _metodik(org, "jana", [TestFamily.SPIROERGOMETRY])
    petr = _metodik(org, "petr", [TestFamily.FORCE_PLATE])
    spiro = TestKind.objects.get(code="spiro")
    # cizí produkt neupraví, svůj ano – kód zůstane
    _client(petr).post(_detail("spiro"), {"akce": "upravit", "name": "Spiro"})
    spiro.refresh_from_db()
    assert spiro.name == "Spiroergometrie"
    _client(jana).post(_detail("spiro"), {"akce": "upravit",
                                          "name": "Zátěžový test pro tréninkové zóny",
                                          "description": "Stupňovaný test na pásu.",
                                          "output": "VO2max, ventilační prahy a zóny."})
    spiro.refresh_from_db()
    assert (spiro.code, spiro.name) == ("spiro", "Zátěžový test pro tréninkové zóny")
    assert spiro.output.startswith("VO2max") and access.family_allowed(jana, "spiro")
    # přidat a odebrat kolegu (zapíše se do jeho historie přístupu)
    _client(jana).post(_detail("spiro"), {"akce": "pridat", "kolega": petr.pk})
    assert _kinds(petr) == {"force_plate", "spiro"}
    assert "Zátěžový test pro tréninkové zóny" in " ".join(h["co"] for h in access.history(petr))
    _client(petr).post(_detail("spiro"), {"akce": "odebrat", "kolega": jana.pk})
    assert _kinds(jana) == set()


def test_smazat_jde_vzdy_testy_a_data_zustanou(lab):  # noqa: F811
    org = lab["org"]
    admin = _client(lab["admin"])
    metodik = _metodik(org, "metodik", [TestFamily.FORCE_PLATE])
    kind = TestKind.objects.get(code="force_plate")
    cmj = Protocol.objects.get(code="cmj", organization=None)
    imtp = Protocol.objects.get(code="imtp", organization=None)
    TestKind.objects.get(code="spiro").protocols.add(cmj)        # cmj je i ve spiro
    admin.post(URL, {"akce": "novy", "name": "Rovnováha", "parent": "force_plate"})
    session = TestSession.objects.filter(protocol_runs__protocol=cmj).first()
    session.products.add(kind)
    ReportTemplate.objects.create(organization=org, kind=blocks.TESTING,
                                  audience=Audience.ATHLETE, product=kind,
                                  composition=blocks.default_composition())
    # potvrzení řekne předem, co se stane
    page = admin.get(_detail("force_plate")).content.decode()
    assert "Smaže se vlastní podoba zprávy pro produkt." in page
    assert "Testovací dny, kde se produkt měřil (1)" in page and "Rovnováha" in page

    response = admin.post(_detail("force_plate"), {"akce": "smazat"}, follow=True)
    assert response.redirect_chain[-1][0] == URL
    assert "zůstávají v Testech" in response.content.decode()
    assert not TestKind.objects.filter(code="force_plate").exists()
    # testy i data zůstanou; výchozí produkt testu přejde na jiný, kde test je
    assert Protocol.objects.filter(pk__in=[cmj.pk, imtp.pk]).count() == 2
    cmj.refresh_from_db()
    imtp.refresh_from_db()
    assert cmj.family == "spiro" and imtp.family == "force_plate"     # imtp jinde není
    assert not imtp.products.exists() and session.protocol_runs.filter(protocol=cmj).exists()
    # šablona zpráv produktu zmizela, den produkt nepamatuje, modul je samostatný
    assert not ReportTemplate.objects.filter(product__isnull=False).exists()
    assert not session.products.exists()
    assert TestKind.objects.get(code="rovnovaha").parent is None
    assert _kinds(metodik) == set()                             # z přístupu zmizí
    # metodik smí smazat jen svůj produkt
    _metodik(org, "cizi", ["spiro"])
    assert TestKind.objects.filter(code="dynamometry").exists()
    _client(metodik).post(_detail("dynamometry"), {"akce": "smazat"})
    assert TestKind.objects.filter(code="dynamometry").exists()


def test_produkty_v_prenosu_katalogu_bez_lidi(lab):  # noqa: F811
    metodik = _metodik(lab["org"], "metodik", [])
    admin = _client(lab["admin"])
    _client(metodik).post(URL, {"akce": "novy", "name": "Izokinetika"})
    admin.post(URL, {"akce": "novy", "name": "Laktát", "parent": "spiro",
                     "description": "Odběry laktátu.", "output": "Laktátové prahy."})
    cmj = Protocol.objects.get(code="cmj", organization=None)
    admin.post(_detail("laktat"), {"akce": "pridat_test", "test": cmj.pk})
    data = transfer.export_catalog()
    assert {"code": "izokinetika", "name": "Izokinetika", "order": 7, "description": "",
            "output": "", "parent": "", "testy": []} in data["druhy_testu"]
    lactate = next(k for k in data["druhy_testu"] if k["code"] == "laktat")
    assert lactate["parent"] == "spiro" and lactate["output"] == "Laktátové prahy."
    assert lactate["testy"] == [{"organizace": None, "test": "cmj", "verze": cmj.version}]
    force = next(k for k in data["druhy_testu"] if k["code"] == "force_plate")
    assert {t["test"] for t in force["testy"]} == _codes("force_plate")
    assert "metodik" not in str(data["druhy_testu"])

    # zpět: popis, modul i testy v produktu přesně podle souboru
    kind = TestKind.objects.get(code="laktat")
    TestKind.objects.filter(code="izokinetika").update(name="Jinak")
    kind.protocols.clear()
    TestKind.objects.get(code="force_plate").protocols.remove(cmj)
    TestKind.objects.filter(code="laktat").update(parent=None)
    counts = transfer.import_catalog(data)
    assert counts["produkty"]["zmenene"] == 3
    kind.refresh_from_db()
    assert TestKind.objects.get(code="izokinetika").name == "Izokinetika"
    assert kind.parent.code == "spiro" and list(kind.protocols.all()) == [cmj]
    assert "cmj" in _codes("force_plate")

    # starší soubor (testy v produktu podle výchozího produktu + přidané z jiných)
    for item in data["druhy_testu"]:
        item["shared_tests"] = [t for t in item.pop("testy")
                                if not Protocol.objects.filter(code=t["test"],
                                                               family=item["code"]).exists()]
    kind.protocols.clear()
    transfer.import_catalog(data)
    assert list(kind.protocols.all()) == [cmj] and "cmj" in _codes("force_plate")
    # ještě starší soubor bez popisu a vazeb nechá ty v databázi
    for item in data["druhy_testu"]:
        for key in ("description", "output", "parent", "shared_tests"):
            del item[key]
    transfer.import_catalog(data)
    kind.refresh_from_db()
    assert kind.output == "Laktátové prahy." and kind.parent.code == "spiro"
    assert list(kind.protocols.all()) == [cmj]
    # soubor bez produktů: neznámý kód u testu dostane produkt pod svým kódem a test v něm
    del data["druhy_testu"]
    data["protokoly"][0]["family"] = "novy_druh"
    Protocol.objects.filter(code=data["protokoly"][0]["code"]).update(family="jiny")
    for kind_ in TestKind.objects.all():
        kind_.protocols.remove(*Protocol.objects.filter(code=data["protokoly"][0]["code"]))
    transfer.import_catalog(data)
    assert TestKind.objects.get(code="novy_druh").name == "novy_druh"
    assert data["protokoly"][0]["code"] in _codes("novy_druh")


def test_kdo_za_co_chce_nejdriv_popis_produktu(lab):  # noqa: F811
    admin = lab["admin"]
    rows = {r.key: r for r in responsibility.kind_rows(admin)}
    # produkt s testy bez popisu: první věc na řadě; produkt bez testů, který nikdo nezačal, nic
    assert rows["force_plate"].next.text == "Doplňte, co klient absolvuje a co dostane."
    assert rows["force_plate"].next.url == _detail("force_plate") + "?krok=1"
    assert not rows["other"].gaps and rows["force_plate"].url == _detail("force_plate")
    for kind in TestKind.objects.all():
        kind.description, kind.output = "Co klient dělá.", "Co dostane."
        kind.save()
    rows = {r.key: r for r in responsibility.kind_rows(admin)}
    assert "?otazka=" in rows["force_plate"].next.url            # teď otázka u výsledku
    assert rows["other"].next.text.startswith("Vyberte testy")   # začatý produkt bez testů
    page = _client(admin).get(reverse("responsibilities")).content.decode()
    assert 'data-odpovednost="produkty"' in page and "zpráva umí" in page


def test_zvenku_se_pristupy_kolegu_nemeni(lab, settings):  # noqa: F811
    """Vnější vchod: stránka řekne předem, co jde jen z laboratoře, a nic takového neprovede."""
    from tests.test_vchody import _client as outer_client
    from tests.test_vchody import outer

    org = lab["org"]
    metodik = _metodik(org, "metodik", [TestFamily.FORCE_PLATE])
    kolega = _metodik(org, "kolega", ["spiro"])
    TestKind.objects.create(code="prazdny", name="Prázdný produkt", order=9)
    with outer(settings):
        client = outer_client(metodik)
        page = client.get(URL).content.decode()
        assert 'data-jen-laborator="novy-produkt"' in page and 'id="novy-produkt"' not in page
        page = client.get(_detail("force_plate") + "?krok=1").content.decode()
        assert 'data-jen-laborator="smazat"' in page and 'value="smazat"' not in page
        assert not [a for a in ("pridat", "odebrat") if f'value="{a}"' in page]
        assert "Odpovědné metodiky určíte z počítače v laboratoři" in page
        assert 'value="upravit"' in page and 'value="nahoru"' in page
        assert "data-testy-produktu" in client.get(
            _detail("force_plate") + "?krok=2").content.decode()
        # nový produkt by metodikovi přidal oprávnění → jen z laboratoře, nic nevznikne
        response = client.post(URL, {"akce": "novy", "name": "Izokinetika"}, follow=True)
        assert response.status_code == 200
        assert "Nový produkt založte z počítače v laboratoři" in response.content.decode()
        assert not TestKind.objects.filter(name="Izokinetika").exists()
        # odpovědnost kolegy
        response = client.post(_detail("force_plate"), {"akce": "pridat", "kolega": kolega.pk},
                               follow=True)
        assert response.status_code == 200
        assert "přístupy kolegů se z internetu nemění" in response.content.decode()
        # upravit a skládat testy jde i zvenku
        client.post(_detail("force_plate"), {"akce": "upravit", "name": "Silové plošiny"})
        assert TestKind.objects.get(code="force_plate").name == "Silové plošiny"
        # správce: nový produkt ano (jeho přístup se tím nemění), smazat a odpovědnost ne
        admin = outer_client(lab["admin"])
        page = admin.get(URL).content.decode()
        assert 'id="novy-produkt"' in page
        admin.post(URL, {"akce": "novy", "name": "Izokinetika"})
        assert TestKind.objects.filter(name="Izokinetika").exists()
        response = admin.post(_detail("prazdny"), {"akce": "smazat"}, follow=True)
        assert "Smazat produkt jde jen z počítače v laboratoři" in response.content.decode()
        response = admin.post(_detail("spiro"), {"akce": "odebrat", "kolega": kolega.pk},
                              follow=True)
        assert "Určit odpovědného metodika jde jen z počítače" in response.content.decode()
    assert TestKind.objects.filter(code="prazdny").exists()
    assert _kinds(kolega) == {"spiro"} and _kinds(metodik) == {"force_plate"}
    # v laboratoři beze změny
    _client(lab["admin"]).post(_detail("prazdny"), {"akce": "smazat"})
    assert not TestKind.objects.filter(code="prazdny").exists()
