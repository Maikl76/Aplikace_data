"""
Druhy testů v aplikaci (Metodika testování → Testy → Druhy testů).

- výchozí druhy vzniknou migrací se stejnými kódy; formulář testu, testovací
  den a přístupy berou seznam z databáze;
- nový druh založí kterýkoli metodik s nastavením testů a rovnou za něj
  odpovídá (může do něj hned přidat test); bez nastavení testů ne;
- přejmenovat, seřadit, přidat a odebrat odpovědného metodika smí správce
  a odpovědný metodik; změna odpovědnosti je v historii přístupu kolegy;
- smazat jde jen nepoužitý druh; přejmenování nemění kód (přístupy platí);
- druhy se přenášejí s katalogem bez lidí;
- z vnějšího vchodu (internet) se přístupy kolegů nemění: odpovědné metodiky,
  smazání a nový druh metodika s výběrem druhů jen z laboratoře.
"""

from django.urls import reverse

from apps.catalog import transfer
from apps.catalog.models import MetricDef, Protocol, TestFamily, TestKind, kind_label
from apps.core import access
from apps.core.models import Role
from tests.test_pristupy import _client, _user, lab  # noqa: F401  (fixtura)

URL = "/sporty/testy/druhy/"


def _kinds(user) -> set:
    """Druhy v rozsahu účtu, jak jsou teď v databázi (bez zapamatovaného přístupu)."""
    access.forget(user)
    return access.families(user)


def _metodik(org, username, families):
    return _user(org, Role.METHODOLOGIST, username, configured=True, all_families=False,
                 families=list(families))


def test_vychozi_druhy_a_seznam_z_databaze(lab):  # noqa: F811
    assert [k.code for k in TestKind.objects.all()] == [
        "force_plate", "dynamometry", "spiro", "body_comp", "field", "other"]
    assert kind_label("spiro") == "Spiroergometrie" and kind_label("neznamy") == "neznamy"
    assert TestKind.default_code() == TestFamily.FIELD
    TestKind.objects.create(code="izokinetika", name="Izokinetika", order=7)
    admin = _client(lab["admin"])
    page = admin.get(reverse("test_new")).content.decode()
    assert '<option value="izokinetika"' in page and "Izokinetika" in page
    page = admin.get(reverse("colleague_access", args=[lab["admin"].pk])).content.decode()
    assert 'value="izokinetika"' in page and "Druhy testů, za které odpovídá" in page
    tests_page = admin.get(reverse("test_list")).content.decode()
    assert reverse("test_kinds") in tests_page and "Force plate" in tests_page


def test_metodik_zalozi_druh_a_rovnou_za_nej_odpovida(lab):  # noqa: F811
    org = lab["org"]
    metodik = _metodik(org, "metodik", [TestFamily.FORCE_PLATE])
    client = _client(metodik)
    client.post(URL, {"akce": "novy", "name": "Izokinetika"})
    kind = TestKind.objects.get(name="Izokinetika")
    assert kind.code == "izokinetika" and kind.order == 7
    assert _kinds(metodik) == {"force_plate", "izokinetika"}
    history = " ".join(h["co"] for h in access.history(metodik))
    assert "Izokinetika" in history and "založil druh testu" in history

    # do nového druhu hned založí test; do cizího druhu ne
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

    # stejný název podruhé nevznikne; bez nastavení testů druh nezaloží
    client.post(URL, {"akce": "novy", "name": "izokinetika"})
    assert TestKind.objects.filter(name__iexact="izokinetika").count() == 1
    laborant = _user(org, Role.LAB, "laborant", configured=True, settings_tests=False)
    assert _client(laborant).post(URL, {"akce": "novy", "name": "Tajný"}).status_code == 403
    assert not TestKind.objects.filter(name="Tajný").exists()


def test_sprava_druhu_jen_odpovedny_metodik_a_spravce(lab):  # noqa: F811
    org = lab["org"]
    jana = _metodik(org, "jana", [TestFamily.SPIROERGOMETRY])
    petr = _metodik(org, "petr", [TestFamily.FORCE_PLATE])
    spiro = TestKind.objects.get(code="spiro")
    page = _client(jana).get(URL).content.decode()
    card = page.split('data-druh="spiro"')[1].split("</section>")[0]
    assert "přejmenovat" in card and "jana" in card and "Přidat metodika" in card
    card = page.split('data-druh="force_plate"')[1].split("</section>")[0]
    assert "přejmenovat" not in card                             # cizí druh jen ke čtení

    # cizí druh nepřejmenuje, svůj ano – kód zůstane
    _client(petr).post(URL, {"akce": "prejmenovat", "druh": "spiro", "name": "Spiro"})
    spiro.refresh_from_db()
    assert spiro.name == "Spiroergometrie"
    _client(jana).post(URL, {"akce": "prejmenovat", "druh": "spiro", "name": "Spiroergometrie a laktát"})
    spiro.refresh_from_db()
    assert (spiro.code, spiro.name) == ("spiro", "Spiroergometrie a laktát")
    assert access.family_allowed(jana, "spiro")                   # přístup platí dál

    # přidat a odebrat kolegu (zapíše se do jeho historie přístupu)
    _client(jana).post(URL, {"akce": "pridat", "druh": "spiro", "kolega": petr.pk})
    assert _kinds(petr) == {"force_plate", "spiro"}
    assert "Spiroergometrie a laktát" in " ".join(h["co"] for h in access.history(petr))
    _client(petr).post(URL, {"akce": "odebrat", "druh": "spiro", "kolega": jana.pk})
    assert _kinds(jana) == set()
    # pořadí
    _client(lab["admin"]).post(URL, {"akce": "nahoru", "druh": "spiro"})
    assert [k.code for k in TestKind.objects.all()][:3] == ["force_plate", "spiro", "dynamometry"]


def test_smazat_jde_jen_nepouzity_druh(lab):  # noqa: F811
    admin = _client(lab["admin"])
    metodik = _metodik(lab["org"], "metodik", [TestFamily.FORCE_PLATE])
    admin.post(URL, {"akce": "smazat", "druh": "force_plate"})
    assert TestKind.objects.filter(code="force_plate").exists()           # má testy
    _client(metodik).post(URL, {"akce": "novy", "name": "Rovnováha"})
    assert _kinds(metodik) == {"force_plate", "rovnovaha"}
    admin.post(URL, {"akce": "smazat", "druh": "rovnovaha"})
    assert not TestKind.objects.filter(code="rovnovaha").exists()
    assert _kinds(metodik) == {"force_plate"}                    # z přístupu zmizí


def test_druhy_v_prenosu_katalogu_bez_lidi(lab):  # noqa: F811
    metodik = _metodik(lab["org"], "metodik", [])
    _client(metodik).post(URL, {"akce": "novy", "name": "Izokinetika"})
    data = transfer.export_catalog()
    assert {"code": "izokinetika", "name": "Izokinetika", "order": 7} in data["druhy_testu"]
    assert all(set(k) == {"code", "name", "order"} for k in data["druhy_testu"])
    assert "metodik" not in str(data["druhy_testu"])

    TestKind.objects.filter(code="izokinetika").update(name="Jinak")
    transfer.import_catalog(data)
    assert TestKind.objects.get(code="izokinetika").name == "Izokinetika"
    # starší soubor bez druhů: neznámý kód druhu u testu dostane druh pod svým kódem
    del data["druhy_testu"]
    data["protokoly"][0]["family"] = "novy_druh"
    transfer.import_catalog(data)
    assert TestKind.objects.get(code="novy_druh").name == "novy_druh"


def test_zvenku_se_pristupy_kolegu_nemeni(lab, settings):  # noqa: F811
    """Vnější vchod: stránka řekne předem, co jde jen z laboratoře, a nic takového neprovede."""
    from tests.test_vchody import _client as outer_client
    from tests.test_vchody import outer

    org = lab["org"]
    metodik = _metodik(org, "metodik", [TestFamily.FORCE_PLATE])
    kolega = _metodik(org, "kolega", ["spiro"])
    TestKind.objects.create(code="prazdny", name="Prázdný druh", order=9)
    with outer(settings):
        client = outer_client(metodik)
        page = client.get(URL).content.decode()
        assert 'data-jen-laborator="novy-druh"' in page and 'id="novy-druh"' not in page
        assert 'data-jen-laborator="odpovedni"' in page
        assert not [a for a in ("pridat", "odebrat", "smazat") if f'value="{a}"' in page]
        assert 'value="prejmenovat"' in page and 'value="nahoru"' in page
        # nový druh by metodikovi přidal oprávnění → jen z laboratoře, nic nevznikne
        response = client.post(URL, {"akce": "novy", "name": "Izokinetika"}, follow=True)
        assert response.status_code == 200
        assert "Nový druh testu založte z počítače v laboratoři" in response.content.decode()
        assert not TestKind.objects.filter(name="Izokinetika").exists()
        # odpovědnost kolegy
        response = client.post(URL, {"akce": "pridat", "druh": "force_plate",
                                     "kolega": kolega.pk}, follow=True)
        assert response.status_code == 200
        assert "přístupy kolegů se z internetu nemění" in response.content.decode()
        # přejmenovat a seřadit jde i zvenku
        client.post(URL, {"akce": "prejmenovat", "druh": "force_plate", "name": "Silové plošiny"})
        assert TestKind.objects.get(code="force_plate").name == "Silové plošiny"
        # správce: nový druh ano (jeho přístup se tím nemění), smazat a odpovědnost ne
        admin = outer_client(lab["admin"])
        page = admin.get(URL).content.decode()
        assert 'id="novy-druh"' in page and 'value="smazat"' not in page
        admin.post(URL, {"akce": "novy", "name": "Izokinetika"})
        assert TestKind.objects.filter(name="Izokinetika").exists()
        response = admin.post(URL, {"akce": "smazat", "druh": "prazdny"}, follow=True)
        assert "Smazat druh testu jde jen z počítače v laboratoři" in response.content.decode()
        response = admin.post(URL, {"akce": "odebrat", "druh": "spiro", "kolega": kolega.pk},
                              follow=True)
        assert "Určit odpovědného metodika jde jen z počítače" in response.content.decode()
    assert TestKind.objects.filter(code="prazdny").exists()
    assert _kinds(kolega) == {"spiro"} and _kinds(metodik) == {"force_plate"}
    # v laboratoři beze změny
    _client(lab["admin"]).post(URL, {"akce": "smazat", "druh": "prazdny"})
    assert not TestKind.objects.filter(code="prazdny").exists()
