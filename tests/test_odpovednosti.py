"""
Kdo za co odpovídá (vidět v seznamu produktů a sportů) a jeden další krok: produkty počítají
čtyři otázky u výsledků (apps/catalog/answers.py), sporty čtyři kroky (sport_state.py) a jsou jen
upřesnění. U kroku je, kdo za něj odpovídá; kdo neodpovídá, vidí „Čeká na“. Za co nikdo
neodpovídá, nastavuje jen správce. Smyšlená data.
"""

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.assistant import todo
from apps.catalog import answers, responsibility
from apps.catalog.models import (
    MetricDef,
    Protocol,
    ProtocolMetric,
    TestBattery,
    TestFamily,
    TestKind,
)
from apps.core import access, attention
from apps.core.models import Organization, Role, User
from apps.subjects.models import Sport
from tests.test_vchody import _client as _outer_client
from tests.test_vchody import outer


def _test(org, code, family, *, mdc=None, text=""):
    protocol = Protocol.objects.create(organization=org, code=code, name=code.upper(),
                                       family=family)
    metric = MetricDef.objects.create(organization=org, code=f"{code}_m", name=f"{code} hlavní",
                                      family=family, unit="cm", mdc=mdc, athlete_text=text)
    ProtocolMetric.objects.create(protocol=protocol, metric=metric, is_primary=True)
    return protocol, metric


def _describe():
    """Produkty, ve kterých je nějaký test, dostanou popis pro klienta."""
    used = TestKind.protocols.through.objects.values_list("testkind_id", flat=True)
    TestKind.objects.filter(pk__in=list(used)).update(description="Co klient absolvuje.",
                                                      output="Co klient dostane.")


def _person(org, username, first, last, role=Role.METHODOLOGIST, **rights):
    user = User.objects.create(username=username, first_name=first, last_name=last,
                               organization=org, role=role)
    sports = rights.pop("sports", None)
    if rights:
        profile = access.grant(user, configured=True, **rights)
        if sports is not None:
            profile.sports.set(sports)
            access.forget(user)
    return user


@pytest.fixture
def lab(db):
    call_command("seed_roles", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    tenis = Sport.objects.create(organization=org, code="tenis", name="Tenis")
    hokej = Sport.objects.create(organization=org, code="hokej", name="Hokej")
    golf = Sport.objects.create(organization=org, code="golf", name="Golf")
    cmj, cmj_m = _test(org, "cmj", TestFamily.FORCE_PLATE)                      # bez MDC
    grip, grip_m = _test(org, "grip", TestFamily.DYNAMOMETRY, mdc=2.0)          # bez popisu
    sprint, sprint_m = _test(org, "sprint", TestFamily.FIELD, mdc=0.05, text="Rychlost.")
    _test(org, "box", TestFamily.FIELD)                     # mimo baterie – nic u něj nechybí
    for sport, tests in ((tenis, (cmj, grip, sprint)), (hokej, (grip,))):
        battery = TestBattery.objects.create(organization=org, sport=sport)
        for i, protocol in enumerate(tests):
            battery.items.create(protocol=protocol, order=i)
    admin = User.objects.create(username="spravce", organization=org, role=Role.ADMIN)
    eva = _person(org, "eva", "Eva", "Metodička", all_families=False,
                  families=[TestFamily.FORCE_PLATE], settings_tests=True,
                  all_sports=False, sports=[tenis], settings_sports=True)
    jan = _person(org, "jan", "Jan", "Novák", all_families=False,
                  families=[TestFamily.DYNAMOMETRY], settings_tests=True, settings_sports=False,
                  all_sports=False, sports=[hokej])
    # metodik bez nastavení testů i sportů za nic neodpovídá
    _person(org, "petr", "Petr", "Čtenář", settings_tests=False, settings_sports=False)
    laborant = User.objects.create(username="laborant", organization=org, role=Role.LAB)
    # produkty s testy mají popis pro klienta – tady se hlídají odpovědnosti
    _describe()
    return {"org": org, "tenis": tenis, "hokej": hokej, "golf": golf, "cmj": cmj,
            "cmj_m": cmj_m, "grip": grip, "grip_m": grip_m, "admin": admin, "eva": eva,
            "jan": jan, "laborant": laborant}


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def test_kdo_odpovida_jen_s_opravnenim(lab):
    resp = access.Responsibility(lab["org"])
    assert resp.for_family(TestFamily.FORCE_PLATE) == ["Eva Metodička"]
    assert resp.for_family(TestFamily.DYNAMOMETRY) == ["Jan Novák"]
    assert resp.for_family(TestFamily.FIELD) == []
    assert resp.for_sport(lab["tenis"].pk) == ["Eva Metodička"]
    assert resp.for_sport(lab["hokej"].pk) == []          # Jan nemá nastavení sportů
    assert resp.family_is_mine(lab["jan"], TestFamily.DYNAMOMETRY)
    assert not resp.family_is_mine(lab["eva"], TestFamily.DYNAMOMETRY)
    assert resp.active
    # stránka Testy ukazuje u testu stejné odpovědné
    html = _client(lab["admin"]).get(reverse("test_list")).content.decode()
    assert "metodik: Jan Novák" in html and "Petr" not in html


def test_produkty_co_chybi(lab):
    rows = {r.key: r for r in responsibility.kind_rows(lab["admin"])}
    force, dyn, field = rows[TestFamily.FORCE_PLATE], rows[TestFamily.DYNAMOMETRY], \
        rows[TestFamily.FIELD]
    assert force.people == ["Eva Metodička"] and not force.mine          # správce: jen „nikdo“
    # jedna věta: první otázka, na kterou výsledek ještě nemá odpověď – a rovnou tam vede
    assert [g.text for g in force.gaps] == ["cmj hlavní: Co to číslo znamená?"]
    assert force.next.url == answers.result_url(lab["cmj_m"], "popis",
                                                TestKind.objects.get(code="force_plate"))
    assert force.cells == {"tests": 1, "in_use": 1, "results": 1, "done": 0, "total": 4,
                           "status": "zpráva umí 0 ze 4 vět", "ready": False}
    assert dyn.cells["done"] == 1 and "Co to číslo znamená?" in dyn.next.text    # MDC už má
    # terénní testy a nikdo za produkt neodpovídá → úkol správce
    assert field.nobody and field.mine and field.gaps[0].text.startswith("Nikdo za produkt")
    assert field.gaps[0].url.endswith("#dalsi-moznosti")
    assert field.gaps[1].text == "box hlavní: Co to číslo znamená?"
    assert field.cells["done"] == 2 and field.cells["total"] == 8        # sprint má popis i MDC
    # metodik vidí jako své jen produkty, za které odpovídá
    mine = {r.key for r in responsibility.kind_rows(lab["eva"]) if r.mine}
    assert mine == {TestFamily.FORCE_PLATE}
    # produkt bez testů, který nikdo nezačal, na nikoho nečeká; začatý ano
    assert not rows["spiro"].gaps and not rows["spiro"].mine
    TestKind.objects.filter(code="spiro").update(description="Zátěžový test.", output="VO2max.")
    begun = next(r for r in responsibility.kind_rows(lab["admin"]) if r.key == "spiro")
    assert begun.mine and begun.next.text == "Vyberte testy, které do produktu patří."


def test_dalsi_krok_u_produktu_kdo_a_ceka_na(lab):
    # správce: nejdřív to, co je jen na něm (produkt bez odpovědného)
    first = responsibility.product_step(lab["admin"])
    assert not first["done"] and first["text"].startswith("Terénní test: Nikdo za produkt")
    assert first["owner"] == "správce" and first["mine"]
    # metodik: první věc u jeho produktu, s odkazem přímo na otázku
    eva = responsibility.product_step(lab["eva"], only_mine=True)
    assert eva["text"] == "Force plate: cmj hlavní: Co to číslo znamená?" and eva["mine"]
    assert eva["url"].startswith(reverse("result_setup", args=[lab["cmj_m"].pk]))
    jan = responsibility.product_step(lab["jan"], only_mine=True)
    assert jan["text"].startswith("Dynamometrie: grip hlavní:") and jan["mine"]
    # kdo za nic neodpovídá, vidí, na koho se čeká
    step = responsibility.product_step(lab["laborant"])
    assert not step["mine"] and step["owner"]
    # na stránce produktů je u cizího produktu, kdo za něj odpovídá
    html = _client(lab["jan"]).get(reverse("products")).content.decode()
    assert "odpovídá Eva Metodička" in html and "co klient dostane, které testy se měří" in html


def test_sporty_jsou_jen_upresneni(lab):
    rows = {r.title: r for r in responsibility.sport_rows(lab["admin"])}
    # hokej a golf nemají odpovědného – to je úkol správce; všechno ostatní je nepovinné
    assert rows["Tenis"].people == ["Eva Metodička"] and rows["Tenis"].done
    assert [g.optional for g in rows["Tenis"].gaps] == [True] * len(rows["Tenis"].gaps)
    assert rows["Tenis"].gaps[0].text == "Určete, na čem ve sportu záleží."
    assert [g.text[:23] for g in rows["Golf"].gaps if not g.optional] == [
        "Nikdo za sport neodpoví"]
    golf = reverse("sport_detail", args=[lab["golf"].pk])
    assert any(g.text == "Vyberte testy, které se ve sportu měří." and g.optional
               and g.url == golf + "?krok=1" for g in rows["Golf"].gaps)
    step = responsibility.sport_step(lab["admin"])
    assert step["optional"] and not step["done"] and step["owner"] == "správce"
    # Eva vidí jen tenis (rozsah účtu)
    eva = responsibility.sport_step(lab["eva"], only_mine=True)
    assert eva["text"].startswith("Tenis:") and eva["mine"] and eva["optional"]
    assert "data-asist-postup" not in _client(lab["admin"]).get(reverse("sport_list")).content.decode()


def test_kdo_odpovida_je_v_seznamu_produktu_a_sportu(lab):
    admin = _client(lab["admin"])

    def row(html, mark):
        return html.split(mark)[1].split("</li>")[0]

    html = admin.get(reverse("products")).content.decode()
    assert "odpovídá Eva Metodička" in row(html, 'data-produkt="force_plate"')
    assert "nikdo neodpovídá" in row(html, 'data-produkt="field"')
    html = admin.get(reverse("sport_list")).content.decode()
    assert "odpovídá Eva Metodička" in row(html, 'data-zamereni="tenis"')
    for code in ("golf", "hokej"):
        assert "nikdo neodpovídá" in row(html, f'data-zamereni="{code}"'), code
    # laborant si to přečte, nic nemění; dřívější stránka vede k produktům
    laborant = _client(lab["laborant"])
    html = laborant.get(reverse("sport_list")).content.decode()
    assert "odpovídá Eva Metodička" in html and "Pokračovat" not in html and "Začít" not in html
    assert laborant.get(reverse("responsibilities")).url == reverse("products")


def test_bez_metodiku_vse_nastavuje_spravce(db):
    call_command("seed_roles", verbosity=0)
    org = Organization.objects.create(name="Malá", short_name="mala")
    admin = User.objects.create(username="sam", organization=org, role=Role.ADMIN)
    sport = Sport.objects.create(organization=org, code="beh", name="Běh")
    protocol, _ = _test(org, "cmj", TestFamily.FORCE_PLATE, mdc=1.0, text="Výskok.")
    TestBattery.objects.create(organization=org, sport=sport).items.create(protocol=protocol)
    _describe()
    assert responsibility.without_owner(admin) is None
    assert not any(g.text.startswith("Nikdo") for g in [
        gap for r in responsibility.kind_rows(admin) + responsibility.sport_rows(admin)
        for gap in r.gaps])
    assert "nikdo neodpovídá" not in _client(admin).get(reverse("products")).content.decode()
    # produkt čeká na odpovědi, ale nikdo se neohlašuje jako chybějící
    step = responsibility.product_step(admin)
    assert step["owner"] == "správce" and step["text"] == "Force plate: cmj hlavní: Je to hodně, nebo málo?"
    # správce na Přehledu: rovnou další krok u produktu, ne „chybí odpovědný metodik“
    waiting = {i.key: i for i in attention.items(admin)}
    assert "odpovida" not in waiting and waiting["produkty"].text == step["text"]
    assert waiting["produkty"].url == step["url"]


def test_prehled_spravce_a_asistentka(lab):
    """Za co neodpovídá žádný metodik, čeká na správce; co má metodik, se správci neukazuje."""
    assert responsibility.without_owner(lab["admin"]) == ["Terénní test", "Golf", "Hokej"]
    item = {i.key: i for i in attention.items(lab["admin"])}["odpovida"]
    assert "Terénní test" in item.text and item.url == reverse("colleagues")
    assert "Force plate" not in item.text                   # za ten odpovídá Eva
    # metodika = tři kroky: produkty, články, sporty (nepovinné)
    steps = {s["title"]: s for s in responsibility.method_steps(lab["admin"])}
    assert list(steps) == ["Produkty", "Články", "Sporty"]
    products = steps["Produkty"]
    assert not products["done"] and products["owner"] == "správce" and not products["optional"]
    assert "Force plate" not in products["text"] and steps["Sporty"]["optional"]
    admin = {g["key"]: g for g in todo.overview(lab["admin"])["groups"]}
    assert "Chybí odpovědný metodik" in [i["title"] for i in admin["spravce"]["required"]]
    item = next(i for i in admin["metodika"]["required"] if i["title"] == "Produkty")
    assert item["owner"] == "správce" and not item["blocked"] and item["url"]
    # asistentka radí metodikovi jen jeho produkty; Jan sporty nenastavuje, krok nemá
    groups = {g["key"]: g for g in todo.overview(lab["jan"])["groups"]}
    assert [i["title"] for i in groups["metodika"]["required"]] == ["Produkty"]
    assert "Dynamometrie" in groups["metodika"]["required"][0]["text"]
    assert "Sporty" not in [i["title"] for i in groups["metodika"]["optional"]]
    eva = {g["key"]: g for g in todo.overview(lab["eva"])["groups"]}
    item = eva["metodika"]["required"][0]
    assert "Force plate" in item["text"] and not item["blocked"] and item["url"]
    assert "Sporty" in [i["title"] for i in eva["metodika"]["optional"]]
    assert all(todo.why("metodika", i["title"]) for g in (eva["metodika"], groups["metodika"])
               for i in g["required"] + g["optional"])


def test_vnejsi_vchod(lab, settings):
    with outer(settings):
        client = _outer_client(lab["admin"])
        for path in ("test_list", "sport_list", "products", "method_settings"):
            assert client.get(reverse(path)).status_code == 200, path
        # počet klientů ani odkaz na Kolegové (jen v laboratoři) se zvenku neukazuje
        html = client.get(reverse("sport_list")).content.decode()
        assert " klient" not in html.split('id="sporty"')[1].split("</section>")[0]
        page = client.get(reverse("sport_detail", args=[lab["golf"].pk]))
        assert page.status_code == 200 and reverse("colleagues") not in page.content.decode()


def test_dalsi_krok_je_nejdriv_vlastni(lab):
    from apps.core.steps import next_step, step

    steps = [step(1, "Cizí", False, "") | {"mine": False, "owner": "Eva"},
             step(2, "Můj", False, "") | {"mine": True},
             step(3, "Volitelný", False, "", optional=True)]
    assert next_step(steps)["title"] == "Můj"
    assert next_step([steps[0], steps[2]])["title"] == "Cizí"      # povinný před volitelným
    # řádek přihlášeného má přednost i před tím, co je v seznamu dřív
    jan = responsibility.product_step(lab["jan"])
    assert jan["text"].startswith("Dynamometrie:") and jan["owner"] == "Jan Novák" and jan["mine"]
    # hotový produkt metodika: krok je splněný, cizí produkty ho nezdrží
    MetricDef.objects.filter(pk=lab["grip_m"].pk).update(
        athlete_text="Síla stisku.", own_data=True, no_alert=True)
    lab["org"].reference_enabled = True
    lab["org"].save()
    done = responsibility.product_step(User.objects.get(pk=lab["jan"].pk), only_mine=True)
    assert done["done"] and "řeknou u hlavních výsledků všechno" in done["text"]
