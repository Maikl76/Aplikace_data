"""
Produkty (Metodika testování → Produkty, dříve Druhy testů – docs/produkty.md).

- výchozí produkty (dřívější druhy) vzniknou migrací se stejnými kódy; formulář testu,
  testovací den a přístupy berou seznam z databáze;
- produkt má co klient absolvuje, co dostane, testy (s ukazateli) a může být volitelným
  modulem jiného produktu (jedna úroveň; modul je na stránce pod svým produktem);
- test patří do jednoho produktu (jeho metodik ho nastavuje) a do dalších se jen přidá –
  přidání nedává právo test upravovat;
- nový produkt založí kterýkoli metodik s nastavením testů a rovnou za něj odpovídá;
- upravit, seřadit, skládat testy a přidat nebo odebrat odpovědného metodika smí správce
  a odpovědný metodik; změna odpovědnosti je v historii přístupu kolegy;
- smazat jde jen nepoužitý produkt; přejmenování nemění kód (přístupy platí);
- produkty se přenášejí s katalogem (popis, modul, testy z jiných produktů) bez lidí;
- z vnějšího vchodu (internet) se přístupy kolegů nemění;
- postup metodika testu a Kdo za co odpovídá chtějí u produktu s testy popis pro klienta.
"""

from django.urls import reverse

from apps.catalog import responsibility, transfer
from apps.catalog.models import MetricDef, Protocol, TestFamily, TestKind, kind_label
from apps.core import access
from apps.core.models import Role
from tests.test_pristupy import _client, _user, lab  # noqa: F401  (fixtura)

URL = "/sporty/produkty/"


def _kinds(user) -> set:
    """Produkty v rozsahu účtu, jak jsou teď v databázi (bez zapamatovaného přístupu)."""
    access.forget(user)
    return access.families(user)


def _metodik(org, username, families):
    return _user(org, Role.METHODOLOGIST, username, configured=True, all_families=False,
                 families=list(families))


def _card(page: str, code: str) -> str:
    return page.split(f'data-produkt="{code}"')[1].split("</section>")[0]


def test_vychozi_produkty_a_seznam_z_databaze(lab):  # noqa: F811
    assert [k.code for k in TestKind.objects.all()] == [
        "force_plate", "dynamometry", "spiro", "body_comp", "field", "other"]
    assert kind_label("spiro") == "Spiroergometrie" and kind_label("neznamy") == "neznamy"
    assert TestKind.default_code() == TestFamily.FIELD
    TestKind.objects.create(code="izokinetika", name="Izokinetika", order=7)
    admin = _client(lab["admin"])
    page = admin.get(reverse("test_new")).content.decode()
    assert '<option value="izokinetika"' in page and "Patří do produktu" in page
    page = admin.get(reverse("colleague_access", args=[lab["admin"].pk])).content.decode()
    assert 'value="izokinetika"' in page and "Produkty, za které odpovídá" in page
    tests_page = admin.get(reverse("test_list")).content.decode()
    assert reverse("products") in tests_page and "Force plate" in tests_page
    # záložka Produkty v Metodice a stará adresa Druhů testů vede sem
    assert 'href="/sporty/produkty/"' in tests_page
    response = admin.get("/sporty/testy/druhy/")
    assert response.status_code in (301, 302) and response["Location"] == URL
    # nový test z produktu má produkt předvybraný
    page = admin.get(reverse("test_new") + "?produkt=spiro").content.decode()
    assert '<option value="spiro" selected' in page


def test_metodik_zalozi_produkt_a_rovnou_za_nej_odpovida(lab):  # noqa: F811
    org = lab["org"]
    metodik = _metodik(org, "metodik", [TestFamily.FORCE_PLATE])
    client = _client(metodik)
    client.post(URL, {"akce": "novy", "name": "Izokinetika",
                      "description": "Izokinetický dynamometr, koleno.",
                      "output": "Moment síly, poměr stran."})
    kind = TestKind.objects.get(name="Izokinetika")
    assert kind.code == "izokinetika" and kind.order == 7
    assert (kind.description, kind.output) == ("Izokinetický dynamometr, koleno.",
                                               "Moment síly, poměr stran.")
    assert _kinds(metodik) == {"force_plate", "izokinetika"}
    history = " ".join(h["co"] for h in access.history(metodik))
    assert "Izokinetika" in history and "založil produkt" in history

    # do nového produktu hned založí test; do cizího ne
    form = {"name": "Izokinetika kolene", "family": "izokinetika", "trials": "3",
            "active": "on", "radek": ["0"], "m0_metric": "nova", "m0_new_name": "Moment",
            "m0_new_unit": "Nm", "m0_new_dir": "higher", "m0_new_rule": "nejlepsi",
            "m0_new_decimals": "1", "m0_sides": ["L", "R"], "m0_primary": "on"}
    assert client.post(reverse("test_new"), form).status_code == 302
    protocol = Protocol.objects.get(name="Izokinetika kolene")
    assert protocol.family == "izokinetika"
    assert MetricDef.objects.get(name="Moment").family == "izokinetika"   # ukazatel po testu
    client.post(reverse("test_new"), {**form, "name": "Cizí", "family": "spiro"})
    assert not Protocol.objects.filter(name="Cizí").exists()

    # stejný název podruhé nevznikne; bez nastavení testů produkt nezaloží
    client.post(URL, {"akce": "novy", "name": "izokinetika"})
    assert TestKind.objects.filter(name__iexact="izokinetika").count() == 1
    laborant = _user(org, Role.LAB, "laborant", configured=True, settings_tests=False)
    assert _client(laborant).post(URL, {"akce": "novy", "name": "Tajný"}).status_code == 403
    assert not TestKind.objects.filter(name="Tajný").exists()


def test_sprava_produktu_jen_odpovedny_metodik_a_spravce(lab):  # noqa: F811
    org = lab["org"]
    jana = _metodik(org, "jana", [TestFamily.SPIROERGOMETRY])
    petr = _metodik(org, "petr", [TestFamily.FORCE_PLATE])
    spiro = TestKind.objects.get(code="spiro")
    page = _client(jana).get(URL).content.decode()
    card = _card(page, "spiro")
    assert "data-upravit-produkt" in card and "jana" in card and "Přidat metodika" in card
    assert "data-upravit-produkt" not in _card(page, "force_plate")   # cizí jen ke čtení

    # cizí produkt neupraví, svůj ano – kód zůstane
    _client(petr).post(URL, {"akce": "upravit", "produkt": "spiro", "name": "Spiro"})
    spiro.refresh_from_db()
    assert spiro.name == "Spiroergometrie"
    _client(jana).post(URL, {"akce": "upravit", "produkt": "spiro",
                             "name": "Zátěžový test pro tréninkové zóny",
                             "description": "Stupňovaný test na pásu nebo ergometru.",
                             "output": "VO2max, ventilační prahy a tréninkové zóny."})
    spiro.refresh_from_db()
    assert (spiro.code, spiro.name) == ("spiro", "Zátěžový test pro tréninkové zóny")
    assert spiro.output.startswith("VO2max")
    assert access.family_allowed(jana, "spiro")                   # přístup platí dál

    # přidat a odebrat kolegu (zapíše se do jeho historie přístupu)
    _client(jana).post(URL, {"akce": "pridat", "produkt": "spiro", "kolega": petr.pk})
    assert _kinds(petr) == {"force_plate", "spiro"}
    assert "Zátěžový test pro tréninkové zóny" in " ".join(h["co"] for h in access.history(petr))
    _client(petr).post(URL, {"akce": "odebrat", "produkt": "spiro", "kolega": jana.pk})
    assert _kinds(jana) == set()
    # pořadí
    _client(lab["admin"]).post(URL, {"akce": "nahoru", "produkt": "spiro"})
    assert [k.code for k in TestKind.objects.all()][:3] == ["force_plate", "spiro", "dynamometry"]


def test_volitelny_modul_jedna_uroven_a_pod_svym_produktem(lab):  # noqa: F811
    admin = _client(lab["admin"])
    admin.post(URL, {"akce": "novy", "name": "Laktátové prahy", "parent": "spiro",
                     "description": "Odběry laktátu při zátěžovém testu.",
                     "output": "Laktátová křivka a prahy."})
    lactate = TestKind.objects.get(name="Laktátové prahy")
    assert lactate.parent.code == "spiro" and list(TestKind.objects.get(code="spiro").modules
                                                   .all()) == [lactate]
    page = admin.get(URL).content.decode()
    # modul je hned pod svým produktem (ne na konci podle pořadí) a odkazuje na něj
    order = [part.split('"')[0] for part in page.split('data-produkt="')[1:]]
    assert order.index("laktatove-prahy") == order.index("spiro") + 1
    assert 'data-modul-k="spiro"' in _card(page, "laktatove-prahy")
    assert "Volitelné moduly" in _card(page, "spiro")

    # modul moduly nemá a produkt s moduly modulem být nemůže
    admin.post(URL, {"akce": "novy", "name": "Modul modulu", "parent": "laktatove-prahy"})
    assert not TestKind.objects.filter(name="Modul modulu").exists()
    admin.post(URL, {"akce": "upravit", "produkt": "spiro", "name": "Spiroergometrie",
                     "parent": "force_plate"})
    assert TestKind.objects.get(code="spiro").parent is None
    # šipky posouvají modul jen u jeho produktu, pořadí zůstane souvislé
    admin.post(URL, {"akce": "novy", "name": "Moxy", "parent": "spiro"})
    admin.post(URL, {"akce": "nahoru", "produkt": "moxy"})
    page = admin.get(URL).content.decode()
    order = [part.split('"')[0] for part in page.split('data-produkt="')[1:]]
    assert order[order.index("spiro") + 1: order.index("spiro") + 3] == ["moxy",
                                                                       "laktatove-prahy"]
    assert sorted(TestKind.objects.values_list("order", flat=True)) == list(range(1, 9))
    # zrušit modul = samostatný produkt
    admin.post(URL, {"akce": "upravit", "produkt": "moxy", "name": "Moxy", "parent": ""})
    assert TestKind.objects.get(code="moxy").parent is None


def test_test_ve_vice_produktech_nastavuje_jen_jeho_produkt(lab):  # noqa: F811
    org = lab["org"]
    jana = _metodik(org, "jana", [TestFamily.SPIROERGOMETRY])
    petr = _metodik(org, "petr", [TestFamily.FORCE_PLATE])
    cmj = Protocol.objects.filter(family="force_plate").order_by("name").first()
    # Jana přidá Petrův test do svého produktu – měří se i tam
    _client(jana).post(URL, {"akce": "pridat_test", "produkt": "spiro", "test": cmj.pk})
    spiro = TestKind.objects.get(code="spiro")
    assert cmj in spiro.shared_tests.all() and cmj in spiro.tests()
    page = _client(jana).get(URL).content.decode()
    card = _card(page, "spiro")
    assert f'data-test="{cmj.pk}"' in card and "z produktu Force plate" in card
    assert reverse("test_edit", args=[cmj.pk]) not in card        # upravit ho nesmí
    # nastavení zůstává u produktu, kam test patří
    response = _client(jana).get(reverse("test_edit", args=[cmj.pk]))
    assert response.status_code == 302
    assert _client(petr).get(reverse("test_edit", args=[cmj.pk])).status_code == 200
    # u testu je, kde všude se měří
    form = _client(petr).get(reverse("test_edit", args=[cmj.pk])).content.decode()
    assert "Měří se i v: Spiroergometrie" in form
    tests_page = _client(petr).get(reverse("test_list")).content.decode()
    assert "(i v: Spiroergometrie)" in tests_page
    # cizí produkt test nepřidá; test, který do produktu patří, se odsud neodebere
    _client(petr).post(URL, {"akce": "pridat_test", "produkt": "spiro",
                             "test": Protocol.objects.filter(family="field").first().pk})
    assert spiro.shared_tests.count() == 1
    _client(petr).post(URL, {"akce": "odebrat_test", "produkt": "force_plate", "test": cmj.pk})
    assert Protocol.objects.get(pk=cmj.pk).family == "force_plate"
    # odebrat z produktu, kam test jen přidali
    _client(jana).post(URL, {"akce": "odebrat_test", "produkt": "spiro", "test": cmj.pk})
    assert not spiro.shared_tests.exists()


def test_smazat_jde_jen_nepouzity_produkt(lab):  # noqa: F811
    admin = _client(lab["admin"])
    metodik = _metodik(lab["org"], "metodik", [TestFamily.FORCE_PLATE])
    admin.post(URL, {"akce": "smazat", "produkt": "force_plate"})
    assert TestKind.objects.filter(code="force_plate").exists()           # má testy
    _client(metodik).post(URL, {"akce": "novy", "name": "Rovnováha"})
    assert _kinds(metodik) == {"force_plate", "rovnovaha"}
    admin.post(URL, {"akce": "smazat", "produkt": "rovnovaha"})
    assert not TestKind.objects.filter(code="rovnovaha").exists()
    assert _kinds(metodik) == {"force_plate"}                    # z přístupu zmizí


def test_produkty_v_prenosu_katalogu_bez_lidi(lab):  # noqa: F811
    metodik = _metodik(lab["org"], "metodik", [])
    admin = _client(lab["admin"])
    _client(metodik).post(URL, {"akce": "novy", "name": "Izokinetika"})
    admin.post(URL, {"akce": "novy", "name": "Laktát", "parent": "spiro",
                     "description": "Odběry laktátu.", "output": "Laktátové prahy."})
    cmj = Protocol.objects.filter(family="force_plate").order_by("name").first()
    admin.post(URL, {"akce": "pridat_test", "produkt": "laktat", "test": cmj.pk})
    data = transfer.export_catalog()
    assert {"code": "izokinetika", "name": "Izokinetika", "order": 7, "description": "",
            "output": "", "parent": "", "shared_tests": []} in data["druhy_testu"]
    lactate = next(k for k in data["druhy_testu"] if k["code"] == "laktat")
    assert lactate["parent"] == "spiro" and lactate["output"] == "Laktátové prahy."
    assert lactate["shared_tests"] == [{"organizace": None, "test": cmj.code,
                                        "verze": cmj.version}]
    assert "metodik" not in str(data["druhy_testu"])

    # zpět: popis, modul i testy z jiných produktů; náhled změnu vazeb ukáže
    kind = TestKind.objects.get(code="laktat")
    TestKind.objects.filter(code="izokinetika").update(name="Jinak")
    kind.shared_tests.clear()
    TestKind.objects.filter(code="laktat").update(parent=None)
    counts = transfer.import_catalog(data)
    assert counts["produkty"]["zmenene"] == 2
    kind.refresh_from_db()
    assert TestKind.objects.get(code="izokinetika").name == "Izokinetika"
    assert kind.parent.code == "spiro" and list(kind.shared_tests.all()) == [cmj]

    # starší soubor bez popisu a vazeb nechá ty v databázi
    for item in data["druhy_testu"]:
        for key in ("description", "output", "parent", "shared_tests"):
            del item[key]
    transfer.import_catalog(data)
    kind.refresh_from_db()
    assert kind.output == "Laktátové prahy." and kind.parent.code == "spiro"
    assert list(kind.shared_tests.all()) == [cmj]
    # starší soubor bez produktů: neznámý kód u testu dostane produkt pod svým kódem
    del data["druhy_testu"]
    data["protokoly"][0]["family"] = "novy_druh"
    transfer.import_catalog(data)
    assert TestKind.objects.get(code="novy_druh").name == "novy_druh"


def test_postup_a_kdo_za_co_chteji_popis_produktu(lab):  # noqa: F811
    admin = lab["admin"]
    rows = {r.key: r for r in responsibility.kind_rows(admin)}
    # produkty s testy bez popisu: mezera v Kdo za co a první krok postupu není hotový
    assert any(g.text == responsibility.UNDESCRIBED for g in rows["force_plate"].gaps)
    assert not any(g.text == responsibility.UNDESCRIBED for g in rows["other"].gaps)    # bez testů nic
    lane = {s["title"]: s for s in responsibility.test_lane(admin)}
    assert list(lane) == ["Produkt", "Testy", "Ukazatele", "MDC", "Popisy pro klienta"]
    assert not lane["Produkt"]["done"] and "chybí, co klient absolvuje" in lane["Produkt"]["text"]
    for kind in TestKind.objects.all():
        kind.description, kind.output = "Co klient dělá.", "Co dostane."
        kind.save()
    lane = {s["title"]: s for s in responsibility.test_lane(admin)}
    assert lane["Produkt"]["done"]
    page = _client(admin).get(reverse("responsibilities")).content.decode()
    assert "Produkty – metodik testu" in page and 'data-odpovednost="produkty"' in page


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
        assert 'data-jen-laborator="odpovedni"' in page
        assert not [a for a in ("pridat", "odebrat", "smazat") if f'value="{a}"' in page]
        assert 'value="upravit"' in page and 'value="nahoru"' in page
        # nový produkt by metodikovi přidal oprávnění → jen z laboratoře, nic nevznikne
        response = client.post(URL, {"akce": "novy", "name": "Izokinetika"}, follow=True)
        assert response.status_code == 200
        assert "Nový produkt založte z počítače v laboratoři" in response.content.decode()
        assert not TestKind.objects.filter(name="Izokinetika").exists()
        # odpovědnost kolegy
        response = client.post(URL, {"akce": "pridat", "produkt": "force_plate",
                                     "kolega": kolega.pk}, follow=True)
        assert response.status_code == 200
        assert "přístupy kolegů se z internetu nemění" in response.content.decode()
        # upravit a seřadit jde i zvenku
        client.post(URL, {"akce": "upravit", "produkt": "force_plate", "name": "Silové plošiny"})
        assert TestKind.objects.get(code="force_plate").name == "Silové plošiny"
        # správce: nový produkt ano (jeho přístup se tím nemění), smazat a odpovědnost ne
        admin = outer_client(lab["admin"])
        page = admin.get(URL).content.decode()
        assert 'id="novy-produkt"' in page and 'value="smazat"' not in page
        admin.post(URL, {"akce": "novy", "name": "Izokinetika"})
        assert TestKind.objects.filter(name="Izokinetika").exists()
        response = admin.post(URL, {"akce": "smazat", "produkt": "prazdny"}, follow=True)
        assert "Smazat produkt jde jen z počítače v laboratoři" in response.content.decode()
        response = admin.post(URL, {"akce": "odebrat", "produkt": "spiro", "kolega": kolega.pk},
                              follow=True)
        assert "Určit odpovědného metodika jde jen z počítače" in response.content.decode()
    assert TestKind.objects.filter(code="prazdny").exists()
    assert _kinds(kolega) == {"spiro"} and _kinds(metodik) == {"force_plate"}
    # v laboratoři beze změny
    _client(lab["admin"]).post(URL, {"akce": "smazat", "produkt": "prazdny"})
    assert not TestKind.objects.filter(code="prazdny").exists()
