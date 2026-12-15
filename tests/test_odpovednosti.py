"""
Kdo za co odpovídá (Metodika testování → Kdo za co odpovídá) a dva postupy: metodik testu
(produkt → testy → ukazatele → MDC → popisy) a metodik sportu (zaměření → baterie →
nároky → postavení → MDC pro sport → pravidla a poznatky). U kroku je, kdo za něj
odpovídá; kdo neodpovídá, vidí „Čeká na“. Za co nikdo neodpovídá, nastavuje jen správce.
Smyšlená data.
"""

import re

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.assistant import todo
from apps.catalog import responsibility
from apps.catalog.models import (
    MetricDef,
    Protocol,
    ProtocolMetric,
    TestBattery,
    TestFamily,
    TestKind,
)
from apps.core import access
from apps.core.models import Organization, Role, User
from apps.core.workplace import workplace_steps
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
    # produkty mají popis pro klienta – testy tu hlídají odpovědnosti (popis: test_produkty)
    TestKind.objects.update(description="Co klient absolvuje.", output="Co klient dostane.")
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
    assert [g.text for g in force.gaps] == [
        "Klíčové ukazatele bez MDC: cmj hlavní – zpráva neřekne, zda je změna skutečná.",
        "Klíčové ukazatele bez popisu pro klienta: cmj hlavní."]
    assert force.gaps[0].url == reverse("mdc_metric", args=[lab["cmj_m"].pk])
    assert not force.done and force.next.text.startswith("Klíčové ukazatele bez MDC")
    assert dyn.done and dyn.gaps[0].optional                           # chybí jen popis
    # terénní test v baterii a nikdo za produkt neodpovídá → úkol správce
    assert field.nobody and field.mine and field.gaps[0].text.startswith("Nikdo za produkt")
    assert field.cells == {"tests": 2, "in_use": 1, "no_key": 0, "key": 1, "no_mdc": 0,
                           "no_text": 0}
    # metodik vidí jako své jen produkty, za které odpovídá
    mine = {r.key for r in responsibility.kind_rows(lab["eva"]) if r.mine}
    assert mine == {TestFamily.FORCE_PLATE}


def test_postup_metodika_testu_kdo_a_ceka_na(lab):
    for user, mine in ((lab["eva"], True), (lab["jan"], False), (lab["laborant"], False)):
        lane = {s["title"]: s for s in responsibility.test_lane(user)}
        assert list(lane) == ["Produkt", "Testy", "Ukazatele", "MDC", "Popisy pro klienta"]
        mdc = lane["MDC"]
        assert not mdc["done"] and mdc["owner"] == "Eva Metodička" and mdc["mine"] is mine
        assert mdc["url"] == reverse("mdc_metric", args=[lab["cmj_m"].pk])
    first = responsibility.test_lane(lab["admin"])[0]
    assert not first["done"] and "Bez odpovědného metodika: Terénní test" in first["text"]
    assert first["owner"] == "správce" and first["mine"]
    # na stránce: kdo neodpovídá, čeká; kdo odpovídá, má hlavní tlačítko
    html = _client(lab["jan"]).get(reverse("test_list")).content.decode()
    assert "Další krok: Produkt – čeká na: správce" in html
    assert "Čeká na: Eva Metodička" in html
    html = _client(lab["eva"]).get(reverse("mdc_settings")).content.decode()
    assert "Odpovídá: Eva Metodička" in html
    # Produkty: první krok postupu
    html = _client(lab["eva"]).get(reverse("products")).content.decode()
    assert "Produkt je diagnostika" in html and 'data-asist-postup="Postup metodika testu"' in html


def test_postup_metodika_sportu(lab):
    lane = {s["title"]: s for s in responsibility.sport_lane(lab["admin"])}
    assert list(lane) == ["Zaměření", "Baterie", "Nároky sportu", "Postavení",
                          "MDC pro sport", "Pravidla a poznatky"]
    assert not lane["Baterie"]["done"] and "Bez testů: Golf" in lane["Baterie"]["text"]
    assert lane["Baterie"]["url"] == reverse("sport_list") + "#zamereni-golf"
    assert lane["Baterie"]["owner"] == "správce"                  # za golf nikdo neodpovídá
    assert not lane["Nároky sportu"]["done"] and lane["Nároky sportu"]["count"] == 3
    # tenis má Evu, hokej a golf nikoho – ty nastavuje správce
    assert lane["Nároky sportu"]["owner"] == "Eva Metodička, správce"
    # Eva vidí jen tenis (rozsah) – postup jí patří
    eva_lane = {s["title"]: s for s in responsibility.sport_lane(lab["eva"])}
    assert eva_lane["Zaměření"]["text"] == "1 sport." and eva_lane["Nároky sportu"]["mine"]
    html = _client(lab["admin"]).get(reverse("sport_list")).content.decode()
    assert 'data-asist-postup="Postup metodika sportu"' in html and "data-poradi" in html


def test_stranka_kdo_za_co_odpovida(lab):
    admin = _client(lab["admin"])
    page = admin.get(reverse("responsibilities"))
    html = page.content.decode()
    assert page.status_code == 200 and 'data-zalozka="odpovednosti"' in html
    assert 'aria-current="page"' in html and "Kdo za co odpovídá" in html
    # pořadí záložek: kdo za co, pak co měříme – testy, dotazníky, zaměření a baterie
    assert re.findall(r'data-zalozka="([^"]+)"', html)[:6] == [
        "odpovednosti", "produkty", "testy", "dotazniky", "sporty", "hodnoceni"]
    assert 'data-odpovednost="produkty"' in html and 'data-odpovednost="sporty"' in html
    assert 'data-krok-postupu="Produkt"' in html and 'data-krok-postupu="Pravidla a poznatky"' in html
    # bez odpovědného: terénní test, hokej a golf – zvýrazněné, úkol správce
    assert "Bez odpovědného metodika – nastavujete jen vy: <strong>Terénní test, Golf, Hokej" in html
    assert html.count("od-nikdo") >= 3 and "data-nikdo" in html
    # jen moje: správce vidí řádky bez odpovědného
    mine = admin.get(reverse("responsibilities") + "?moje=1")
    assert [r.title for r in mine.context["data"]["kinds"]] == ["Terénní test"]
    assert [r.title for r in mine.context["data"]["sports"]] == ["Golf", "Hokej"]

    eva = _client(lab["eva"]).get(reverse("responsibilities"))
    text = eva.content.decode()
    assert eva.context["data"]["my_kinds"] == ["Force plate"]
    assert eva.context["data"]["my_sports"] == ["Tenis"]
    assert "produkty: <strong>Force plate</strong>" in " ".join(text.split())
    eva_mine = _client(lab["eva"]).get(reverse("responsibilities") + "?moje=1").context["data"]
    assert [r.key for r in eva_mine["kinds"]] == [TestFamily.FORCE_PLATE]
    assert [r.title for r in eva_mine["sports"]] == ["Tenis"]
    # laborant si přehled přečte, nic nemění
    assert _client(lab["laborant"]).get(reverse("responsibilities")).status_code == 200


def test_bez_metodiku_vse_nastavuje_spravce(db):
    call_command("seed_roles", verbosity=0)
    org = Organization.objects.create(name="Malá", short_name="mala")
    admin = User.objects.create(username="sam", organization=org, role=Role.ADMIN)
    sport = Sport.objects.create(organization=org, code="beh", name="Běh")
    protocol, _ = _test(org, "cmj", TestFamily.FORCE_PLATE, mdc=1.0, text="Výskok.")
    TestBattery.objects.create(organization=org, sport=sport).items.create(protocol=protocol)
    TestKind.objects.update(description="Co klient absolvuje.", output="Co klient dostane.")
    data = responsibility.overview(admin)
    assert data["nobody"] == [] and not data["has_methodologists"]
    assert not any(g.text.startswith("Nikdo") for r in data["kinds"] + data["sports"]
                   for g in r.gaps)
    assert responsibility.test_lane(admin)[0]["done"]
    steps = {s["title"]: s for s in workplace_steps(admin)}
    assert steps["Kdo za co odpovídá"]["done"]
    assert "nastavuje správce" in steps["Kdo za co odpovídá"]["text"]


def test_stav_pracoviste_a_asistentka(lab):
    steps = {s["title"]: s for s in workplace_steps(lab["admin"])}
    who = steps["Kdo za co odpovídá"]
    assert not who["done"] and who["count"] == 3 and who["url"] == reverse("responsibilities")
    assert "Terénní test" in who["text"]
    lane = steps["Postup metodika testu"]
    assert not lane["done"] and lane["text"].startswith("Hotovo 2 z 4 kroků. Další: Produkt")
    # kdo za další krok odpovídá, ukáže krok (ne věta v textu navíc)
    assert lane["owner"] == "správce" and "Odpovídá:" not in lane["text"]
    admin = {g["key"]: g for g in todo.overview(lab["admin"])["groups"]}
    item = next(i for i in admin["pracoviste"]["required"] if i["title"] == "Postup metodika testu")
    assert item["owner"] == "správce" and not item["blocked"] and item["url"]
    assert "Postup metodika sportu" in steps
    assert [s["n"] for s in workplace_steps(lab["admin"])] == list(
        range(1, len(workplace_steps(lab["admin"])) + 1))
    # asistentka: Jan (metodik testu bez nastavení sportů) má postup metodika testu;
    # krok, za který odpovídá Eva, mu „čeká na“
    groups = {g["key"]: g for g in todo.overview(lab["jan"])["groups"]}
    assert "testy" in groups and "sporty" not in groups
    mdc = next(i for i in groups["testy"]["required"] if i["title"] == "MDC")
    assert mdc["blocked"] == "čeká na: Eva Metodička" and mdc["url"] == ""
    eva = {g["key"]: g for g in todo.overview(lab["eva"])["groups"]}
    mdc = next(i for i in eva["testy"]["required"] if i["title"] == "MDC")
    assert not mdc["blocked"] and mdc["url"]
    assert all(todo.why(key, i["title"]) for key, g in eva.items()
               for i in g["required"] + g["optional"] if key in ("testy", "sporty"))


def test_vnejsi_vchod(lab, settings):
    with outer(settings):
        client = _outer_client(lab["admin"])
        page = client.get(reverse("responsibilities"))
        assert page.status_code == 200 and "data-jen-v-laboratori" not in page.content.decode()
        # odkaz na Kolegové (jen v laboratoři) se zvenku nenabízí
        assert reverse("colleagues") not in page.content.decode()
        for path in ("test_list", "sport_list", "mdc_settings", "products"):
            assert client.get(reverse(path)).status_code == 200, path


def test_dalsi_krok_je_nejdriv_vlastni(lab):
    from apps.core.steps import next_step, step

    steps = [step(1, "Cizí", False, "") | {"mine": False, "owner": "Eva"},
             step(2, "Můj", False, "") | {"mine": True},
             step(3, "Volitelný", False, "", optional=True)]
    assert next_step(steps)["title"] == "Můj"
    assert next_step([steps[0], steps[2]])["title"] == "Cizí"      # povinný před volitelným
    # Jan má vlastní krok MDC (grip bez MDC) – ten je jeho další, produkt čeká na správce
    lab["grip_m"].mdc = None
    lab["grip_m"].save()
    MetricDef.objects.filter(code="sprint_m").update(athlete_text="")
    lane = {s["title"]: s for s in responsibility.test_lane(lab["jan"])}
    assert lane["MDC"]["owner"] == "Eva Metodička, Jan Novák" and lane["MDC"]["mine"]
    # řádek bez odpovědného (terénní test) přidá ke jménům správce
    assert lane["Popisy pro klienta"]["owner"] == "Eva Metodička, Jan Novák, správce"
    html = _client(lab["jan"]).get(reverse("test_list")).content.decode()
    assert "Další krok: MDC" in html and "čeká na: správce" not in html
    assert "Čeká na: správce" in html                                 # krok 1 u kroku
