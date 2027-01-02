"""
Metodika testování → Nároky sportu a Články → Poznatky z článků.

Nároky sportu spravuje metodik sportu (nebo správce): schopnosti navrhne podle baterie,
doplní důležitost, proč a cílová pásma a schválí je. Poznatky z článků navrhne model
(s doslovnou větou, kterou aplikace v textu ověří), nebo je někdo zapíše; do zpráv jdou až
po schválení a znění pro klienta nesmí obsahovat čísla ani dávkování – ta patří do plánu.
"""

import json

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.catalog import demands
from apps.catalog.models import (
    Ability,
    BatteryItem,
    DemandIndicator,
    MetricDef,
    Protocol,
    SportDemand,
    TestBattery,
)
from apps.core import access
from apps.core.models import Organization, Role, User
from apps.evidence import insight_ai, insights
from apps.evidence.models import Article, Insight, InsightRun
from apps.subjects.models import Sport
from tests.test_llm import model  # noqa: F401  (fixtura)

ABSTRAKT = ("Twelve male competitive tennis players volunteered. Serve velocity correlated with "
            "shoulder internal rotation strength (r = 0.67). Eight weeks of plyometric training "
            "improved countermovement jump height by 9%. Limitations: small sample.")


@pytest.fixture
def lab(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    tenis = Sport.objects.create(organization=org, code="tenis", name="Tenis")
    florbal = Sport.objects.create(organization=org, code="florbal", name="Florbal")
    battery = TestBattery.objects.create(organization=org, sport=tenis)
    for order, code in enumerate(("cmj", "imtp", "grip"), start=1):
        BatteryItem.objects.create(battery=battery, protocol=Protocol.objects.get(code=code),
                                   order=order)
    return {"org": org, "tenis": tenis, "florbal": florbal}


def _user(org, role, username, *, sports=None, name=("", ""), **grants):
    user = User.objects.create(username=username, organization=org, role=role,
                               first_name=name[0], last_name=name[1],
                               is_staff=role == Role.ADMIN)
    if sports is not None:
        acc = access.grant(user, all_sports=False, **grants)
        acc.sports.set(sports)
        access.forget(user)
    client = Client()
    client.force_login(user)
    return user, client


def _url(sport=None):
    """Stránka sportu na kroku Na čem záleží; bez sportu adresa, kam se ukládá."""
    return (reverse("sport_detail", args=[sport.pk]) + "?krok=2" if sport
            else reverse("sport_demands"))


def _article(title="Serve velocity and shoulder strength", status=Article.Status.APPROVED,
             sports=(), **fields):
    article = Article.objects.create(title=title, authors="Novák J", year=2021, status=status,
                                     abstract=fields.pop("abstract", ABSTRAKT), **fields)
    article.sports.set(sports)
    return article


# --- nároky sportu --------------------------------------------------------------------

def test_prehled_a_navrh_podle_baterie(lab):
    tenis = lab["tenis"]
    _, admin = _user(lab["org"], Role.ADMIN, "spravce")
    # dřívější stránka Nároky sportu vede na seznam sportů, se sportem na jeho druhý krok
    assert admin.get(_url()).url == reverse("sport_list")
    assert admin.get(_url() + f"?pro={tenis.pk}").url == _url(tenis)

    page = admin.get(_url(tenis)).content.decode()
    assert "Na čem ve sportu záleží" in page and "zatím nemá žádné nároky" in page
    assert "Navrhnout podle balíčku" in page
    names = {a.code for a in demands.from_battery(tenis)}
    assert {"max-sila", "vybusna-sila", "stisk"} <= names and "vytrvalost" not in names

    response = admin.post(_url(), {"pro": tenis.pk, "akce": "navrhnout"}, follow=True)
    assert "Schopnosti navržené podle testů v balíčku" in response.content.decode()
    created = SportDemand.objects.filter(sport=tenis)
    assert {d.ability.code for d in created} == names
    assert all(d.status == "navrh" and d.indicators.exists() for d in created)
    measured = demands.battery_metric_ids(tenis)
    assert all(i.metric_id in measured for d in created for i in d.indicators.all())
    # návrhy do zpráv nejdou, dokud je metodik neschválí
    assert not SportDemand.objects.filter(sport=tenis, status="plati").exists()
    assert "Uložit a schválit" in admin.get(_url(tenis) + "&stav=vse").content.decode()
    # rozbalený je první návrh, po schválení stránka přejde na další
    rows = [r["demand"] for r in demands.rows(tenis)]
    assert page.count('data-stav="navrh"') == 0 and admin.get(_url(tenis)).content.decode().count(
        'data-stav="navrh" open') == 1
    response = admin.post(_url(), {"pro": tenis.pk, "narok": rows[0].pk, "akce": "schvalit",
                                   "importance": "2"})
    assert response.url.endswith(f"#narok-{rows[1].pk}")
    SportDemand.objects.filter(pk=rows[0].pk).update(status="navrh")
    # druhé spuštění už nemá co navrhnout
    assert "není co navrhnout" in admin.post(
        _url(), {"pro": tenis.pk, "akce": "navrhnout"}, follow=True).content.decode()


def test_ulozeni_pasma_schvaleni_a_vyrazeni(lab):
    tenis = lab["tenis"]
    eva, client = _user(lab["org"], Role.METHODOLOGIST, "metodik", sports=[tenis],
                        name=("Eva", "Metodická"), settings_sports=True)
    demand = demands.propose(tenis, Ability.objects.get(code="stisk"), user=eva)
    item = demand.indicators.get()
    assert item.metric.code == "grip_strength"
    form = {"pro": tenis.pk, "narok": demand.pk, "importance": "3",
            "why": "Pevný stisk  drží raketu při  tvrdém úderu.", "note": "dohoda 12/2026",
            f"od_{item.pk}": "45,5", f"do_{item.pk}": "55", f"zdroj_{item.pk}": "dohoda trenérů"}

    # chyby se neuloží ani zčásti
    for bad, text in (({f"od_{item.pk}": "60"}, "musí být menší"),
                      ({f"od_{item.pk}": "hodně"}, "zadejte jako čísla")):
        page = client.post(_url(), {**form, **bad, "akce": "ulozit"}, follow=True)
        assert text in page.content.decode()
        demand.refresh_from_db()
        assert demand.importance == 2 and demand.why == ""

    page = client.post(_url(), {**form, "akce": "schvalit"}, follow=True).content.decode()
    assert "schváleno" in page
    demand.refresh_from_db()
    item.refresh_from_db()
    assert demand.status == "plati" and demand.importance == 3
    assert demand.why == "Pevný stisk drží raketu při tvrdém úderu."
    assert (item.target_low, item.target_high, item.target_source) == (45.5, 55.0,
                                                                      "dohoda trenérů")
    assert demand.decided_by == eva and demand.decider_label == "Eva Metodická"
    assert "cílové pásmo 45,5–55,0 kg" in page

    # další ukazatel přes výběr; odebrání zaškrtnutím
    cmj = MetricDef.objects.get(code="cmj_height")
    client.post(_url(), {**form, "akce": "ulozit", "novy_ukazatel": cmj.pk, "od_novy": "35"})
    added = demand.indicators.get(metric=cmj)
    assert added.target_low == 35.0 and added.target_high is None
    page = client.post(_url(), {**form, "akce": "ulozit", "novy_ukazatel": cmj.pk}, follow=True)
    assert "už u schopnosti je" in page.content.decode()
    client.post(_url(), {**form, "akce": "ulozit", f"odebrat_{added.pk}": "1"})
    assert not DemandIndicator.objects.filter(pk=added.pk).exists()

    # platný nárok nejde smazat, jen vyřadit; vyřazený jde smazat
    client.post(_url(), {"pro": tenis.pk, "narok": demand.pk, "akce": "smazat"})
    assert SportDemand.objects.filter(pk=demand.pk).exists()
    client.post(_url(), {"pro": tenis.pk, "narok": demand.pk, "akce": "vyradit"})
    demand.refresh_from_db()
    assert demand.status == "vyrazeno"
    client.post(_url(), {"pro": tenis.pk, "narok": demand.pk, "akce": "smazat"})
    assert not SportDemand.objects.filter(pk=demand.pk).exists()


def test_schopnost_bez_mereneho_ukazatele_nejde_schvalit(lab):
    tenis = lab["tenis"]
    _, admin = _user(lab["org"], Role.ADMIN, "spravce")
    ability = Ability.objects.get(code="vytrvalost")           # vo2max se v baterii neměří
    page = admin.post(_url(), {"pro": tenis.pk, "akce": "pridat", "ability": ability.pk,
                               "importance": "2"}, follow=True).content.decode()
    demand = SportDemand.objects.get(sport=tenis, ability=ability)
    assert not demand.indicators.exists() and "se v balíčcích pro sport Tenis neměří" in page
    page = admin.post(_url(), {"pro": tenis.pk, "narok": demand.pk, "akce": "schvalit",
                               "importance": "2"}, follow=True).content.decode()
    assert "přidejte aspoň jeden ukazatel" in page
    demand.refresh_from_db()
    assert demand.status == "navrh"
    vo2 = MetricDef.objects.get(code="vo2max")
    page = admin.post(_url(), {"pro": tenis.pk, "narok": demand.pk, "akce": "schvalit",
                               "importance": "2", "novy_ukazatel": vo2.pk},
                      follow=True).content.decode()
    demand.refresh_from_db()
    assert demand.status == "plati" and "v balíčcích pro sport se neměří" in page


def test_naroky_meni_jen_metodik_sportu_a_spravce(lab):
    tenis, florbal = lab["tenis"], lab["florbal"]
    admin_user, _ = _user(lab["org"], Role.ADMIN, "spravce")
    demand = demands.propose(tenis, Ability.objects.get(code="stisk"), user=admin_user)
    form = {"pro": tenis.pk, "narok": demand.pk, "akce": "schvalit", "importance": "3"}

    # laborant čte, nemění
    _, laborant = _user(lab["org"], Role.LAB, "laborant")
    page = laborant.get(_url(tenis))
    assert page.status_code == 200 and 'name="importance"' not in page.content.decode()
    assert laborant.post(_url(), form).status_code == 403
    # metodik jiného sportu tenis ani nevidí
    _, cizi = _user(lab["org"], Role.METHODOLOGIST, "metodik_florbal", sports=[florbal],
                    settings_sports=True)
    assert cizi.get(_url(tenis)).status_code == 404
    assert cizi.get(reverse("sport_demands") + f"?pro={tenis.pk}").url == _url(florbal)
    cizi.post(_url(), form)
    demand.refresh_from_db()
    assert demand.status == "navrh"
    # metodik tenisu bez nastavení sportů také ne
    _, bez = _user(lab["org"], Role.METHODOLOGIST, "bez_nastaveni", sports=[tenis],
                   settings_sports=False)
    assert bez.post(_url(), form).status_code == 403
    _, metodik = _user(lab["org"], Role.METHODOLOGIST, "metodik_tenis", sports=[tenis],
                       settings_sports=True)
    assert metodik.post(_url(), form).status_code == 302
    demand.refresh_from_db()
    assert demand.status == "plati"


# --- poznatky z článků ----------------------------------------------------------------

def _insight(lab, article, *, sport="tenis", ability="rameno", kind=Insight.Kind.DEMAND,
             text="Síla ramene souvisí s rychlostí podání.", **fields):
    return Insight.objects.create(
        article=article, kind=kind, sport=lab[sport] if sport else None,
        ability=Ability.objects.get(code=ability), client_text=text,
        statement=fields.pop("statement", "Rychlost podání korelovala se silou vnitřní rotace "
                                          "(r = 0,67; 12 tenistů)."),
        quote=fields.pop("quote", "Serve velocity correlated with shoulder internal rotation "
                                  "strength (r = 0.67)."), **fields)


def _form(insight, **changes):
    data = {"poznatek": insight.pk, "kind": insight.kind,
            "poznatek_sport": insight.sport_id or "", "ability": insight.ability_id,
            "statement": insight.statement, "client_text": insight.client_text,
            "quote": insight.quote}
    data.update(changes)
    return data


def test_fronta_schvaleni_zamitnuti_a_navrat(lab):
    tenis = lab["tenis"]
    eva, client = _user(lab["org"], Role.METHODOLOGIST, "metodik", sports=[tenis],
                        name=("Eva", "Metodická"), settings_sports=True, articles=True)
    article = _article(sports=[tenis])
    insight = _insight(lab, article, kind=Insight.Kind.TRAINING, ability="vybusna-sila",
                       text="Zařadit plyometrický trénink 2× týdně.",
                       quote="Eight weeks of plyometric training improved countermovement "
                             "jump height by 9%.")
    url = reverse("insight_list")
    page = client.get(url).content.decode()
    card = page.split(f'id="poznatek-{insight.pk}"')[1].split("</article>")[0]
    assert "Co funguje v tréninku" in card and "Uložit a schválit" in card
    assert "bez čísel a bez dávkování" in card           # upozornění už u návrhu

    # dávkování ve znění pro klienta schválit nejde
    page = client.post(url, {**_form(insight), "akce": "schvalit"}, follow=True)
    assert "bez čísel a bez dávkování" in page.content.decode()
    insight.refresh_from_db()
    assert insight.status == "navrh"
    for wrong in ("Zařadit plyometrii dvakrát týdně.", "Tři série výskoků."):
        client.post(url, {**_form(insight, client_text=wrong), "akce": "schvalit"})
        insight.refresh_from_db()
        assert insight.status == "navrh"

    page = client.post(url, {**_form(insight, client_text="Zařadit plyometrický trénink."),
                             "akce": "schvalit"}, follow=True).content.decode()
    insight.refresh_from_db()
    assert insight.status == "schvaleno" and insight.decided_by == eva
    assert insight.client_text == "Zařadit plyometrický trénink." and "Poznatek schválen" in page
    assert insights.for_sport(tenis)["count"] == 1

    # úprava schváleného poznatku, která by pustila dávkování, ho vrátí mezi návrhy
    client.post(url, {**_form(insight, client_text="Plyometrie 3× týdně."), "akce": "ulozit",
                      "stav": "schvaleno"})
    insight.refresh_from_db()
    assert insight.status == "navrh"

    client.post(url, {**_form(insight), "akce": "zamitnout", "reason": "malý vzorek"})
    insight.refresh_from_db()
    assert insight.status == "zamitnuto" and insight.reason == "malý vzorek"
    page = client.get(url + "?stav=zamitnuto").content.decode()
    assert "Důvod zamítnutí: malý vzorek" in page and "Vrátit mezi návrhy" in page
    client.post(url, {"poznatek": insight.pk, "akce": "vratit"})
    insight.refresh_from_db()
    assert insight.status == "navrh" and insight.decided_by is None
    client.post(url, {"poznatek": insight.pk, "akce": "smazat"})
    assert not Insight.objects.exists()


def test_plan_u_poznatku_a_na_cem_schopnost_stoji(lab):
    tenis = lab["tenis"]
    eva, client = _user(lab["org"], Role.METHODOLOGIST, "metodik", sports=[tenis],
                        name=("Eva", "Metodická"), settings_sports=True, articles=True)
    for code in ("vybusna-sila", "stisk", "max-sila"):
        demands.approve(demands.propose(tenis, Ability.objects.get(code=code), user=eva), user=eva)
    demands.retire(SportDemand.objects.get(ability__code="max-sila"), user=eva)
    jump = MetricDef.objects.get(code="cmj_height")
    insight = _insight(lab, _article(sports=[tenis]), kind=Insight.Kind.TRAINING,
                       ability="vybusna-sila", text="Zařadit odrazy.")
    url = reverse("insight_list")
    page = client.get(url).content.decode()
    assert "U článku není vyplněný věk od a do" in page      # dítě by plán nedostalo

    plan = {"plan": " Osm týdnů,  dvakrát týdně:\r\n\r\n• odraz snožmo, 3 série po 6 ",
            "plan_metric": str(jump.pk), "effect": "9,5 %"}
    for bad, text in (({"effect": "hodně"}, "zadejte číslem"), ({"effect": "950"}, "od 0 do 100"),
                      ({"plan_metric": ""}, "Vyberte i výsledek")):
        page = client.post(url, {**_form(insight, **plan, **{}), **bad, "akce": "schvalit"},
                           follow=True).content.decode()
        assert text in page
        insight.refresh_from_db()
        assert insight.status == "navrh" and not insight.plan
    client.post(url, {**_form(insight, **plan), "akce": "schvalit"})
    insight.refresh_from_db()
    assert insight.status == "schvaleno" and (insight.metric, insight.effect) == (jump, 9.5)
    assert insight.plan == "Osm týdnů, dvakrát týdně:\n• odraz snožmo, 3 série po 6"
    # stránka otevřená před aktualizací plán v poli nemá – uložením se neztratí
    client.post(url, {**_form(insight), "akce": "ulozit", "stav": "schvaleno"})
    insight.refresh_from_db()
    assert insight.plan and insight.status == "schvaleno"

    # na čem schopnost stojí: jen ostatní platné schopnosti sportu
    demand = SportDemand.objects.get(ability__code="vybusna-sila")
    page = client.get(_url(tenis)).content.decode()
    assert "Schválené poznatky z článků (1)" in page and "Na čem stojí?" in page
    client.post(_url(), {"pro": tenis.pk, "narok": demand.pk, "importance": "3", "akce": "ulozit",
                         "stoji_na": ["stisk", "max-sila", "vybusna-sila", "neznama"]})
    demand.refresh_from_db()
    assert demand.rests_on == ["stisk"]


def test_schvaleni_poznatku_zaradi_navrzeny_clanek_jen_s_opravnenim(lab):
    tenis = lab["tenis"]
    article = _article(status=Article.Status.SUGGESTED, sports=[tenis])
    insight = _insight(lab, article)
    url = reverse("insight_list")
    _, bez = _user(lab["org"], Role.METHODOLOGIST, "bez_clanku", sports=[tenis],
                   settings_sports=True, articles=False)
    page = bez.get(url).content.decode()
    assert "článek čeká na zařazení" in page and "disabled" in page
    page = bez.post(url, {**_form(insight), "akce": "schvalit"}, follow=True).content.decode()
    assert "není zařazený v knihovně" in page
    insight.refresh_from_db()
    article.refresh_from_db()
    assert insight.status == "navrh" and article.status == Article.Status.SUGGESTED
    # neschválený článek do zpráv nedá ani dřív schválený poznatek
    assert insights.for_sport(tenis)["count"] == 0

    _, metodik = _user(lab["org"], Role.METHODOLOGIST, "metodik", sports=[tenis],
                       settings_sports=True, articles=True)
    assert "Schválit a zařadit článek" in metodik.get(url).content.decode()
    metodik.post(url, {**_form(insight), "akce": "schvalit"})
    insight.refresh_from_db()
    article.refresh_from_db()
    assert insight.status == "schvaleno" and article.status == Article.Status.APPROVED


def test_o_poznatku_rozhoduje_metodik_sportu_obecny_metodik_produktu(lab):
    tenis, florbal = lab["tenis"], lab["florbal"]
    article = _article(sports=[tenis])
    tennis_insight = _insight(lab, article)
    general = _insight(lab, article, sport=None, ability="max-sila",
                       text="Silnější sportovci jsou rychlejší.", quote="")
    url = reverse("insight_list")

    _, laborant = _user(lab["org"], Role.LAB, "laborant")
    page = laborant.get(url).content.decode()
    assert "Síla ramene souvisí s rychlostí podání." in page and 'name="client_text"' not in page
    assert "Zapsat poznatek ručně" not in page
    laborant.post(url, {**_form(tennis_insight), "akce": "schvalit"})
    _, cizi = _user(lab["org"], Role.METHODOLOGIST, "metodik_florbal", sports=[florbal],
                    settings_sports=True, articles=True)
    cizi.post(url, {**_form(tennis_insight), "akce": "schvalit"})
    # metodik tenisu (bez produktů) nesmí poznatek přepsat na obecný ani rozhodnout obecný
    _, metodik = _user(lab["org"], Role.METHODOLOGIST, "metodik_tenis", sports=[tenis],
                       settings_sports=True, settings_tests=False, articles=True)
    metodik.post(url, {**_form(tennis_insight, poznatek_sport=""), "akce": "schvalit"})
    metodik.post(url, {**_form(general), "akce": "schvalit"})
    tennis_insight.refresh_from_db()
    general.refresh_from_db()
    assert tennis_insight.status == "navrh" and general.status == "navrh"
    assert tennis_insight.sport == tenis
    # stejně tak zamítnout, vrátit ani smazat nesmí nikdo, kdo o poznatku nerozhoduje
    for action in ("zamitnout", "smazat"):
        cizi.post(url, {"poznatek": tennis_insight.pk, "akce": action})
        metodik.post(url, {"poznatek": general.pk, "akce": action})
    assert Insight.objects.filter(status="navrh").count() == 2
    insights.approve(tennis_insight, user=User.objects.get(username="metodik_tenis"))
    cizi.post(url, {"poznatek": tennis_insight.pk, "akce": "vratit"})
    tennis_insight.refresh_from_db()
    assert tennis_insight.status == "schvaleno"
    insights.reopen(tennis_insight)

    _, admin = _user(lab["org"], Role.ADMIN, "spravce")
    admin.post(url, {**_form(general), "akce": "schvalit"})
    general.refresh_from_db()
    assert general.status == "schvaleno"
    # obecný poznatek platí pro tenis i florbal
    assert insights.for_sport(florbal)["count"] == 1


def test_rucni_zapis_overi_doslovnou_vetu(lab):
    tenis = lab["tenis"]
    _, client = _user(lab["org"], Role.METHODOLOGIST, "metodik", sports=[tenis],
                      settings_sports=True, articles=True)
    article = _article(sports=[tenis])
    url = reverse("insight_list")
    form = {"akce": "pridat", "article": article.pk, "kind": "naroky", "poznatek_sport": tenis.pk,
            "ability": Ability.objects.get(code="rameno").pk,
            "statement": "Rychlost podání korelovala se silou vnitřní rotace (r = 0,67).",
            "client_text": "Síla ramene souvisí s rychlostí podání.",
            "quote": "serve velocity correlated with   shoulder internal rotation strength"}
    client.post(url, form)
    first = Insight.objects.get()
    assert first.status == "navrh" and first.source == "rucne" and first.quote_verified
    client.post(url, {**form, "ability": Ability.objects.get(code="stisk").pk,
                      "quote": "Grip strength predicted ranking."})
    second = Insight.objects.exclude(pk=first.pk).get()
    assert not second.quote_verified
    page = client.get(url).content.decode()
    assert "věta nalezena v textu článku" in page and "nepodařilo najít" in page
    # bez schopnosti nebo bez zjištění se nezapíše
    client.post(url, {**form, "ability": "", "statement": ""})
    assert Insight.objects.count() == 2


def _reply(*items):
    return json.dumps({"poznatky": list(items)}, ensure_ascii=False)


DOBRY = {"druh": "naroky", "schopnost": "rameno", "sport": "tenis",
         "zjisteni": "Rychlost podání korelovala se silou vnitřní rotace ramene (r = 0,67; "
                     "12 tenistů).",
         "pro_klienta": "Síla svalů, které otáčejí ramenem dovnitř, souvisí s rychlostí podání.",
         "citace": "Serve velocity correlated with shoulder internal rotation strength "
                   "(r = 0.67)."}


def test_ai_navrhne_poznatky_a_kontrola_je_v_kodu(lab, model):  # noqa: F811
    tenis = lab["tenis"]
    eva, client = _user(lab["org"], Role.METHODOLOGIST, "metodik", sports=[tenis],
                        name=("Eva", "Metodická"), settings_sports=True, articles=True)
    article = _article(sports=[tenis])
    model.reply = _reply(
        DOBRY,
        {**DOBRY, "druh": "trenink", "schopnost": "vybusna-sila",
         "pro_klienta": "Zařadit plyometrický trénink.",
         "citace": "Plyometric training doubled jump height."},          # věta v článku není
        {**DOBRY, "schopnost": "obratnost"},                               # schopnost není
        {**DOBRY, "druh": "prevence"})                                     # neznámý druh
    url = reverse("insight_list")
    page = client.post(url, {"akce": "ai", "ai_clanek": article.pk, "clanek": article.pk},
                       follow=True).content.decode()
    run = InsightRun.objects.get()
    assert run.status == "hotovo" and (run.articles, run.proposed) == (1, 1)
    assert [d["duvod"] for d in run.discarded] == [
        "doslovná věta v textu článku není", "schopnost není v seznamu",
        "neznámý druh poznatku"]
    assert "1 návrh z 1 článku, 3 zahozeno kontrolou" in page
    insight = Insight.objects.get()
    assert (insight.kind, insight.sport, insight.ability.code) == ("naroky", tenis, "rameno")
    assert insight.status == "navrh" and insight.source == "ai" and insight.quote_verified
    assert insight.ai_model == "testovaci-model" and insight.proposed_by_name == "Eva Metodická"
    # model dostal seznam schopností, sportů a text článku – a žádný strop délky odpovědi
    body = model.requests[-1]["body"]
    system, sent = body["messages"][0]["content"], body["messages"][1]["content"]
    assert "DOSLOVNOU větu" in system and "bez čísel a bez" in system
    assert "- rameno – Síla a vyváženost ramene" in sent and "- tenis – Tenis" in sent
    assert "Serve velocity correlated" in sent and "max_tokens" not in body

    # stejný poznatek podruhé nevznikne; zamítnutý model znovu nenavrhne
    model.reply = _reply(DOBRY)
    insight_ai.start(user=eva, article=article)
    assert Insight.objects.count() == 1
    assert InsightRun.objects.first().discarded[0]["duvod"].startswith("poznatek pro tuto")
    insights.reject(insight, user=eva)
    insight_ai.start(user=eva, article=article)
    assert InsightRun.objects.first().discarded[0]["duvod"] == "stejný poznatek už metodik zamítl"
    assert Insight.objects.count() == 1


def test_ai_navrhne_plan_jen_s_cisly_z_clanku(lab, model):  # noqa: F811
    eva, _ = _user(lab["org"], Role.METHODOLOGIST, "metodik", sports=[lab["tenis"]],
                   settings_sports=True, articles=True)
    good = {**DOBRY, "druh": "trenink", "schopnost": "vybusna-sila",
            "pro_klienta": "Zařadit odrazy.", "plan": "8 týdnů:\n\n• odrazy  snožmo",
            "citace": "Eight weeks of plyometric training improved countermovement jump height "
                      "by 9%."}
    model.reply = _reply(good, {**good, "schopnost": "rychlost", "plan": "8 týdnů, 3× týdně"},
                         {**DOBRY, "plan": "8 týdnů"})       # co rozhoduje, plán nemá
    run = insight_ai.start(user=eva, article=_article(sports=[lab["tenis"]]))
    plans = {p.ability.code: p.plan for p in Insight.objects.all()}
    assert plans == {"vybusna-sila": "8 týdnů:\n• odrazy snožmo", "rychlost": "", "rameno": ""}
    assert "jeho čísla v textu článku nejsou" in run.notes[0]["text"]


def test_ai_pro_sport_projde_jen_zarazene_clanky_bez_poznatku(lab, model):  # noqa: F811
    tenis = lab["tenis"]
    eva, client = _user(lab["org"], Role.METHODOLOGIST, "metodik", sports=[tenis],
                        settings_sports=True, articles=True)
    hotovy = _article("Už zpracovaný", sports=[tenis])
    _insight(lab, hotovy)
    _article("Navržený", status=Article.Status.SUGGESTED, sports=[tenis])
    _article("Jiný sport", sports=[lab["florbal"]])
    novy = _article("Nový článek", sports=[tenis])
    assert insight_ai.waiting_articles(tenis) == [novy]
    model.replies = ["tohle není JSON", _reply({**DOBRY, "sport": ""})]
    url = reverse("insight_list")
    client.post(url, {"akce": "ai", "ai_sport": tenis.pk})
    run = InsightRun.objects.get()
    assert (run.articles, run.proposed, run.sport) == (1, 1, tenis)
    assert len(model.requests) == 2 and "POUZE platným" in str(model.requests[1]["body"])
    # běh pro sport dává poznatkům ten sport, i když ho model neuvedl
    assert Insight.objects.get(article=novy).sport == tenis
    # nic dalšího ke zpracování
    page = client.post(url, {"akce": "ai", "ai_sport": tenis.pk}, follow=True).content.decode()
    assert "už poznatky mají" in page

    # z nezařazeného článku ani bez oprávnění to nejde
    with pytest.raises(insight_ai.SuggestError):
        insight_ai.start(user=eva, article=Article.objects.get(title="Navržený"))
    _, laborant = _user(lab["org"], Role.LAB, "laborant")
    laborant.post(url, {"akce": "ai", "ai_sport": tenis.pk})
    assert InsightRun.objects.count() == 1


# --- podklady aplikace (pilot tenis) a přenos katalogu ---------------------------------

def _tennis_seed():
    from pathlib import Path

    from django.conf import settings as django_settings

    base = Path(django_settings.BASE_DIR) / "katalog"
    seed = json.loads((base / "naroky" / "tenis.json").read_text(encoding="utf-8"))
    articles = json.loads((base / "clanky" / "tenis-1.json").read_text(encoding="utf-8"))
    return seed, articles


def test_podklady_tenisu_jsou_uplne_a_overitelne(lab):
    """Každá schopnost a ukazatel v katalogu je; každý poznatek má větu doslova v abstraktu."""
    from apps.rules.ai import _quote_in

    seed, articles = _tennis_seed()
    assert seed["format"] == "naroky/1" and seed["sport"]["code"] == "tenis"
    abilities = set(Ability.objects.values_list("code", flat=True))
    metrics = set(MetricDef.objects.values_list("code", flat=True))
    assert len(seed["naroky"]) == 8 and len(seed["poznatky"]) == 12
    for item in seed["naroky"]:
        assert item["schopnost"] in abilities and set(item["ukazatele"]) <= metrics, item
        assert item["dulezitost"] in (1, 2, 3) and item["proc"]
        assert not any(ch.isdigit() for ch in item["proc"]), item["proc"]
        # podklady žádná cílová pásma (čísla) nenesou – ta si laboratoř doplní sama
        assert set(item) == {"schopnost", "dulezitost", "proc", "ukazatele"}
    assert len({i["schopnost"] for i in seed["naroky"]}) == 8

    def abstract(key):
        for a in articles["clanky"]:
            if (key.get("doi") and a.get("doi") == key["doi"]) or (
                    key.get("title") and a["title"] == key["title"] and a["year"] == key["year"]):
                return a["abstract"]
        raise AssertionError(f"článek z podkladů není v knihovně: {key}")

    for item in seed["poznatky"]:
        assert item["druh"] in Insight.Kind.values and item["schopnost"] in abilities
        assert _quote_in(item["citace"], abstract(item["clanek"])), item["citace"][:60]
        assert insights.client_problem(item["pro_klienta"]) == "", item["pro_klienta"]
        assert item["zjisteni"] and len(item["pro_klienta"]) <= insights.MAX_CLIENT
    # jeden článek dá pro schopnost a druh nejvýš jeden poznatek
    keys = [(json.dumps(i["clanek"], sort_keys=True), i["druh"], i["schopnost"])
            for i in seed["poznatky"]]
    assert len(keys) == len(set(keys))


def test_podklady_se_nactou_jen_na_tlacitko_a_jen_co_chybi(lab):
    from apps.catalog import demand_seeds
    from apps.evidence.management.commands.nacist_clanky import load_file

    tenis, florbal = lab["tenis"], lab["florbal"]
    _, articles = _tennis_seed()
    load_file(articles)                                  # 20 navržených článků u sportu Tenis
    eva, client = _user(lab["org"], Role.METHODOLOGIST, "metodik", sports=[tenis, florbal],
                        name=("Eva", "Metodická"), settings_sports=True, articles=True)
    assert demand_seeds.pending(florbal) is None
    assert demand_seeds.pending(tenis) == {**demand_seeds.pending(tenis), "demands": 8,
                                           "insights": 12}
    page = client.get(_url(tenis)).content.decode()
    assert "Připravený návrh pro sport Tenis" in page and "Načíst návrhy z podkladů" in page
    assert "Připravený návrh" not in client.get(_url(florbal)).content.decode()
    # samo se nenačte nic
    assert not SportDemand.objects.exists() and not Insight.objects.exists()

    page = client.post(_url(), {"pro": tenis.pk, "akce": "podklady"}, follow=True)
    assert "schopností 8, poznatků z článků 12" in page.content.decode()
    created = SportDemand.objects.filter(sport=tenis)
    assert created.count() == 8 and all(d.status == "navrh" for d in created)
    assert {d.proposer_label for d in created} == {"podklady aplikace"}
    shoulder = created.get(ability__code="rameno")
    assert shoulder.importance == 3 and "rameno chrání" in shoulder.why
    assert [i.metric.code for i in shoulder.indicators.all()] == [
        "shoulder_ir_torque", "shoulder_er_torque", "ir_er_ratio"]
    assert all(i.target_low is None and i.target_high is None
               for d in created for i in d.indicators.all())
    found = Insight.objects.filter(sport=tenis)
    assert found.count() == 12
    assert all(p.status == "navrh" and p.source == "podklad" and p.quote_verified for p in found)
    assert found.filter(kind="trenink").count() == 1
    # nic nezačalo platit: zprávy tenistů část zatím nemají, článek je jen navržený
    assert insights.for_sport(tenis) == {"approved": {}, "pending": 12, "count": 0}
    assert "Připravený návrh" not in client.get(_url(tenis)).content.decode()

    # smazaný návrh se nabídne znovu, zamítnutý poznatek ne
    client.post(_url(), {"pro": tenis.pk, "narok": shoulder.pk, "akce": "smazat"})
    insights.reject(found.first(), user=eva)
    assert demand_seeds.pending(tenis)["demands"] == 1
    assert demand_seeds.pending(tenis)["insights"] == 0
    client.post(_url(), {"pro": tenis.pk, "akce": "podklady"})
    assert SportDemand.objects.filter(sport=tenis).count() == 8
    assert Insight.objects.filter(sport=tenis).count() == 12

    # schválení poznatku ve frontě zařadí i jeho navržený článek
    training = found.get(kind="trenink")
    page = client.get(reverse("insight_list") + f"?sport={tenis.pk}&druh=trenink").content.decode()
    assert "Schválit a zařadit článek" in page and "návrh z podkladů aplikace" in page
    client.post(reverse("insight_list"), {**_form(training), "akce": "schvalit"})
    training.refresh_from_db()
    assert training.status == "schvaleno" and training.article.status == Article.Status.APPROVED


def test_naroky_a_poznatky_se_prenesou_s_katalogem(lab):
    from apps.catalog.transfer import export_catalog, import_catalog, preview_catalog

    tenis = lab["tenis"]
    eva, _ = _user(lab["org"], Role.METHODOLOGIST, "metodik", sports=[tenis],
                   name=("Eva", "Metodická"), settings_sports=True, articles=True)
    demand = demands.propose(tenis, Ability.objects.get(code="stisk"), user=eva,
                             importance=3, why="Pevný stisk drží raketu.")
    item = demand.indicators.get()
    item.target_low, item.target_high, item.target_source = 45.0, 55.0, "dohoda trenérů"
    item.save()
    demands.approve(demand, user=eva)
    SportDemand.objects.filter(pk=demand.pk).update(rests_on=["vybusna-sila"])
    proposal = demands.propose(tenis, Ability.objects.get(code="vybusna-sila"), user=eva)
    article = _article(sports=[tenis], doi="10.1/serve")
    approved = _insight(lab, article)
    insights.approve(approved, user=eva)
    rejected = _insight(lab, article, kind=Insight.Kind.TRAINING, ability="vybusna-sila",
                        text="Zařadit plyometrický trénink.", plan="Osm týdnů:\n• odrazy",
                        effect=9.0, metric=MetricDef.objects.get(code="cmj_height"))
    insights.reject(rejected, user=eva, reason="malý vzorek")

    data = json.loads(json.dumps(export_catalog(), default=str))
    assert len(data["naroky_sportu"]) == 2 and len(data["poznatky"]) == 2
    assert "metodik" not in json.dumps(data["naroky_sportu"] + data["poznatky"])   # žádná přihlašovací jména
    # stejný balíček podruhé nic nemění
    counts = preview_catalog(data)
    assert counts["nároky sportu"] == {"nove": 0, "zmenene": 0, "beze_zmeny": 2, "smazane": 0}
    assert counts["poznatky z článků"]["beze_zmeny"] == 2

    Insight.objects.all().delete()
    SportDemand.objects.all().delete()
    # místní změna, kterou balíček přepíše: jiný ukazatel u schopnosti
    local = demands.propose(tenis, Ability.objects.get(code="stisk"), user=eva)
    local.indicators.all().delete()
    DemandIndicator.objects.create(demand=local, metric=MetricDef.objects.get(code="cmj_height"))

    import_catalog(data)
    back = SportDemand.objects.get(sport=tenis, ability__code="stisk")
    assert back.pk == local.pk and str(back.uid) == str(demand.uid)
    assert back.status == "plati" and back.importance == 3 and back.why == "Pevný stisk drží raketu."
    assert back.decider_label == "Eva Metodická" and back.decided_by is None
    indicator = back.indicators.get()
    assert (indicator.metric.code, indicator.target_low, indicator.target_high,
            indicator.target_source) == ("grip_strength", 45.0, 55.0, "dohoda trenérů")
    assert SportDemand.objects.get(ability__code="vybusna-sila").status == "navrh"
    assert str(SportDemand.objects.get(ability__code="vybusna-sila").uid) == str(proposal.uid)
    got = {p.status: p for p in Insight.objects.all()}
    assert got["schvaleno"].client_text == approved.client_text
    assert got["schvaleno"].article == article and got["schvaleno"].sport == tenis
    assert got["schvaleno"].ability.code == "rameno" and got["schvaleno"].quote_verified is False
    assert got["zamitnuto"].reason == "malý vzorek" and back.rests_on == ["vybusna-sila"]
    assert (got["zamitnuto"].plan, got["zamitnuto"].effect, got["zamitnuto"].metric.code) == (
        "Osm týdnů:\n• odrazy", 9.0, "cmj_height")
    # soubor ze starší verze plán nezná – načtením se nesmaže
    for item in data["poznatky"]:
        for key in ("plan", "effect", "metrika"):
            del item[key]
    # neúplný soubor (jen na čem schopnost stojí) nechá ukazatele být
    stisk = next(d for d in data["naroky_sportu"] if d["schopnost"] == "stisk")
    data["naroky_sportu"] = [{"sport": stisk["sport"], "schopnost": "stisk", "rests_on": []}]
    import_catalog(data)
    assert Insight.objects.get(pk=got["zamitnuto"].pk).metric.code == "cmj_height"
    back.refresh_from_db()
    assert back.rests_on == [] and back.why and back.indicators.count() == 1
    assert got["zamitnuto"].decided_by_name == "Eva Metodická"
