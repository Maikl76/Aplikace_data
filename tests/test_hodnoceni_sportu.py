"""
Hodnocení sportu (Metodika testování → Hodnocení sportu): pro jeden sport řetěz
nárok → postavení → změna → pravidla → poznatky a genetika jako kontext. Stav každé
buňky, dopad na zprávu, závislosti (pravidlo na změnu bez MDC, na z-skóre bez normy),
souhrn, další krok v pevném pořadí, odkazy v kontextu sportu s cestou zpět; genetiku
vidí jen účet s přístupem ke genetice. Smyšlená data.
"""

import pytest
from django.test import Client

from apps.catalog import chain, thresholds
from apps.catalog.models import (
    Ability,
    BatteryItem,
    ChangeThreshold,
    DemandIndicator,
    MetricDef,
    Norm,
    Protocol,
    ProtocolMetric,
    ReviewStatus,
    SportDemand,
    TestBattery,
    TestFamily,
)
from apps.core import access
from apps.core.models import Role, User
from apps.evidence.models import Article, Insight
from apps.genetics.models import Domain, GeneCard
from apps.rules.models import Rule
from apps.subjects.models import Sport
from tests.test_genetika import _card, _variant, org  # noqa: F401  (fixtura)

ACTIVE, PROPOSED = ReviewStatus.ACTIVE, ReviewStatus.PROPOSED


def _metric(code, name, unit, family=TestFamily.FIELD, decimals=1):
    return MetricDef.objects.create(code=code, name=name, unit=unit, family=family,
                                    decimals=decimals)


def _protocol(org, code, name, metric):  # noqa: F811
    protocol = Protocol.objects.create(organization=org, code=code, name=name,
                                       family=metric.family)
    ProtocolMetric.objects.create(protocol=protocol, metric=metric, is_primary=True)
    return protocol


def _ability(code, name):
    return Ability.objects.get_or_create(code=code, organization=None,
                                         defaults={"name": name, "client_text": name})[0]


def _rule(org, code, condition, status=ACTIVE, **extra):  # noqa: F811
    return Rule.objects.create(organization=org, code=code, name=code.replace("_", " "),
                               version=1, condition=condition, status=status,
                               finding_template="Nález.", **extra)


@pytest.fixture
def lab(org):  # noqa: F811
    tenis = Sport.objects.create(organization=org, code="tenis", name="Tenis")
    cmj = _metric("cmj_height", "Výška výskoku", "cm", TestFamily.FORCE_PLATE)
    ratio = _metric("ir_er_ratio", "Poměr IR/ER", "-", TestFamily.DYNAMOMETRY, decimals=2)
    grip = _metric("grip_strength", "Síla stisku", "kg", TestFamily.DYNAMOMETRY)
    sprint = _metric("sprint_10m", "Sprint 10 m", "s", decimals=2)
    battery = TestBattery.objects.create(organization=org, sport=tenis)
    for i, (code, metric) in enumerate((("cmj", cmj), ("iso", ratio), ("sprint", sprint))):
        BatteryItem.objects.create(battery=battery, protocol=_protocol(org, code, code, metric),
                                   order=i)
    _protocol(org, "grip", "Stisk", grip)

    power = SportDemand.objects.create(sport=tenis, ability=_ability("vybusna-sila", "Výbušná "
                                       "síla nohou"), importance=3, status="plati")
    DemandIndicator.objects.create(demand=power, metric=cmj)
    shoulder = SportDemand.objects.create(sport=tenis, ability=_ability("rameno", "Síla ramene"),
                                          importance=2, status="plati")
    DemandIndicator.objects.create(demand=shoulder, metric=ratio, target_low=0.75,
                                   target_high=1.0, target_source="Dohoda pracoviště 2026")
    hand = SportDemand.objects.create(sport=tenis, ability=_ability("stisk", "Síla stisku"),
                                      importance=1, status="navrh")
    DemandIndicator.objects.create(demand=hand, metric=grip)

    Norm.objects.create(metric=cmj, mean=32.0, sd=4.0, status=ACTIVE,
                        source_citation="Novák et al. (2020)")
    Norm.objects.create(metric=grip, sport=tenis, sex="F", mean=30.0, status=ACTIVE,
                        source_citation="Malá (2019)")                     # jen ženy, bez SD
    Norm.objects.create(metric=sprint, mean=1.9, sd=0.1, status=PROPOSED,
                        source_citation="Návrh AI")
    # obecná MDC: po schválení se zrcadlí do ukazatele – odtud ji čte zpráva
    thresholds.activate(thresholds.propose(cmj, "mdc", value=2.0, source_kind="literatura",
                                           citation="Novák (2020)"))
    ChangeThreshold.objects.create(metric=sprint, kind="mdc", value=0.05, status=PROPOSED,
                                   source_kind="literatura")

    _rule(org, "nizky_vyskok", {"metric": "cmj_height", "op": "<", "value": 25})
    _rule(org, "pokles_pomeru", {"change": "ir_er_ratio", "op": "<", "value": -0.1,
                                 "require_mdc": True})
    _rule(org, "slaby_stisk", {"z": "grip_strength", "op": "<", "value": -1})
    _rule(org, "jiny_sport", {"metric": "sprint_10m", "op": ">", "value": 2},
          applies_to_sport=Sport.objects.create(organization=org, code="hokej", name="Hokej"))

    article = Article.objects.create(title="Smyšlená studie", year=2024,
                                     status=Article.Status.APPROVED)
    Insight.objects.create(article=article, kind=Insight.Kind.DEMAND, ability=power.ability,
                           statement="Zjištění.", client_text="Výbušnost rozhoduje o startu.",
                           status=Insight.Status.APPROVED)
    Insight.objects.create(article=article, kind=Insight.Kind.TRAINING, ability=hand.ability,
                           statement="Zjištění.", client_text="Trénink úchopu pomáhá.",
                           status=Insight.Status.PROPOSED)

    domain = Domain.objects.get(code="vykon")
    domain.metrics.add(cmj)
    variant = _variant(org)
    _card(variant, status=GeneCard.Status.APPROVED)
    genetic = _rule(org, "souvislost_actn3", {"all": [
        {"genotype": "rs1815739", "in": ["TT"]}, {"metric": "cmj_height", "op": "<", "value": 30}]},
        genetics_approvals=[{"oblast": "vykon"}])

    admin = User.objects.create(username="spravce", organization=org, role=Role.ADMIN)
    return {"org": org, "tenis": tenis, "cmj": cmj, "ratio": ratio, "grip": grip,
            "sprint": sprint, "admin": admin, "genetic": genetic, "domain": domain}


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def test_retez_pro_sport(lab):
    data = chain.build(lab["tenis"], lab["admin"])
    assert [a["demand"].ability.code for a in data["abilities"]] == ["vybusna-sila", "rameno",
                                                                      "stisk"]
    power, shoulder, hand = data["abilities"]
    cmj, ratio, grip = power["rows"][0], shoulder["rows"][0], hand["rows"][0]
    sprint = data["others"][0]
    assert [r["metric"].code for r in data["others"]] == ["sprint_10m"]   # bez nároku

    # postavení: pásmo > norma; norma jen pro ženy = jen zčásti; návrh normy
    assert (cmj["position"].state, cmj["position"].text) == (chain.OK, "obecná norma")
    assert cmj["position"].detail == "Novák et al (2020)"        # krátký zdroj normy
    assert ratio["position"].state == chain.OK
    assert ratio["position"].text == "cílové pásmo 0,75–1,00"
    assert grip["position"].state == chain.PARTIAL and "Tenis · ženy" in grip["position"].text
    assert sprint["position"].state == chain.PROPOSED

    # změna: MDC platí, SWC chybí; MDC chybí; návrh MDC
    assert cmj["change"].state == chain.OK and cmj["change"].text == "MDC 2,0 cm"
    assert "SWC chybí" in cmj["change"].detail
    assert ratio["change"].state == chain.MISSING
    assert sprint["change"].state == chain.PROPOSED

    # pravidla a závislosti; pravidlo jiného sportu ani souvislost s genotypem se nepočítá
    assert cmj["rules"].state == chain.OK and cmj["rules"].detail == "nizky vyskok"
    assert ratio["rules"].warnings == ["Pravidlo „pokles pomeru“ na změnu nesedne – chybí MDC."]
    assert "z-skóre nesedne" in grip["rules"].warnings[0]
    assert sprint["rules"].state == chain.OPTIONAL

    # poznatky u schopnosti
    assert power["insights"].state == chain.OK and power["insights"].text == "1 schválené"
    assert shoulder["insights"].state == chain.MISSING
    assert hand["insights"].state == chain.PROPOSED

    # genetika: oblast přes společný ukazatel, schválená karta, schválená souvislost
    assert power["genetics"].state == chain.OK
    assert power["genetics"].text.startswith(lab["domain"].name)
    assert "souvislost platí (1)" in power["genetics"].text
    assert "zpráva mluví o genech: ACTN3" == power["genetics"].detail
    assert shoulder["genetics"].state == chain.NONE

    summary = data["summary"]
    assert summary["metrics"] == 4 and summary["position"] == 2 and summary["change"] == 1
    assert summary["rules"] == 3 and summary["warnings"] == 2
    assert summary["demands"] == 2 and summary["demands_proposed"] == 1
    assert data["pending"] == {"normy": 1, "mdc": 1, "pravidla": 0}
    # další krok: první nevyřešené postavení podle důležitosti schopnosti
    assert data["next"]["step"] == "postaveni"
    assert data["next"]["text"] == ("Doplňte normu nebo cílové pásmo u výsledku Síla stisku – "
                                    "Síla stisku, doplňková.")


def test_genetika_bez_souvislosti_a_zavislost_na_norme(lab):
    Rule.objects.filter(pk=lab["genetic"].pk).update(genetics_approvals=[])
    data = chain.build(lab["tenis"], lab["admin"])
    assert data["abilities"][0]["genetics"].state == chain.PROPOSED   # čeká na garanta
    Rule.objects.filter(pk=lab["genetic"].pk).delete()
    Norm.objects.filter(metric=lab["cmj"]).delete()
    data = chain.build(lab["tenis"], lab["admin"])
    cell = data["abilities"][0]["genetics"]
    assert cell.state == chain.PARTIAL and "zpráva mluví o genech ACTN3" in cell.text
    assert "souvislost (pravidlo s genotypem) zatím není" in cell.detail
    assert cell.warnings == ["Genetická zpráva u oblasti neřekne, kde klient stojí "
                             "v ukazateli Výška výskoku – chybí norma."]


def test_dalsi_krok_v_poradi(lab):
    tenis = lab["tenis"]
    SportDemand.objects.filter(sport=tenis).update(status="navrh")
    assert chain.build(tenis, lab["admin"])["next"]["text"].startswith("Schvalte nároky sportu")
    SportDemand.objects.filter(sport=tenis).delete()
    nxt = chain.build(tenis, lab["admin"])["next"]
    assert nxt["step"] == "naroky" and "Začněte nároky sportu" in nxt["text"]
    assert nxt["url"] == f"/nastaveni/naroky/?pro={tenis.pk}&zpet=hodnoceni"


def test_stranka_odkazy_a_cesta_zpet(lab):
    tenis = lab["tenis"]
    admin = _client(lab["admin"])
    response = admin.get(f"/nastaveni/hodnoceni/?pro={tenis.pk}")
    html = response.content.decode()
    assert response.status_code == 200
    assert "data-zpet-dalsi" in html                # stránka patří do Dalšího nastavení
    assert 'data-schopnost="vybusna-sila"' in html and 'data-bez-naroku' in html
    assert "Genetika (kontext, hodnocení nemění)" in html
    # pět otázek: co už zpráva umí, a odkaz rovnou na to, co chybí
    questions = {q["key"]: q for q in response.context["questions"]}
    assert list(questions) == ["naroky", "postaveni", "zmena", "pravidla", "poznatky"]
    assert questions["naroky"]["done"] and questions["naroky"]["text"] == (
        "Na 2 schopnostech. 1 návrh čeká na schválení.")
    assert questions["postaveni"]["text"] == "Zpráva to řekne u 2 ze 4 výsledků."
    assert questions["postaveni"]["url"] == response.context["data"]["next"]["url"]
    assert "Neukáže se 2, chybí k tomu MDC nebo norma." in questions["pravidla"]["text"]
    assert html.count('data-hotovo="1"') == 1 and "Je to hodně, nebo málo?" in html
    assert f'href="/nastaveni/normy/ukazatel/{lab["grip"].pk}/?pro={tenis.pk}&amp;zpet=hodnoceni"' \
        in html
    assert f'href="/nastaveni/mdc/{lab["ratio"].pk}/?pro={tenis.pk}&amp;zpet=hodnoceni"' in html
    # cílová stránka ukáže cestu zpět na přehled
    target = admin.get(f"/nastaveni/mdc/{lab['ratio'].pk}/?pro={tenis.pk}&zpet=hodnoceni")
    assert f'href="/nastaveni/hodnoceni/?pro={tenis.pk}"' in target.content.decode()
    assert "data-zpet-hodnoceni" in target.content.decode()
    assert "data-zpet-hodnoceni" not in admin.get(
        f"/nastaveni/mdc/{lab['ratio'].pk}/?pro={tenis.pk}").content.decode()
    insights = admin.get(f"/clanky/poznatky/?sport={tenis.pk}&stav=vse&zpet=hodnoceni")
    assert "data-zpet-hodnoceni" in insights.content.decode()

    # bez přístupu ke genetice sloupec genetiky není
    metodik = User.objects.create(username="metodik", organization=lab["org"],
                                  role=Role.METHODOLOGIST)
    access.grant(metodik, configured=True, genetics=False, all_sports=True)
    html = _client(metodik).get(f"/nastaveni/hodnoceni/?pro={tenis.pk}").content.decode()
    assert "Genetika (kontext" not in html and "ACTN3" not in html
    assert 'data-schopnost="vybusna-sila"' in html


def test_vnejsi_vchod_necte_data_sportovcu(lab, monkeypatch):
    from apps.analytics import reference

    def forbidden(*args, **kwargs):
        raise AssertionError("na vnějším vchodu se interní reference nepočítá")

    monkeypatch.setattr(reference, "ReferenceIndex", forbidden)
    data = chain.build(lab["tenis"], lab["admin"], outer=True)
    assert data["others"][0]["position"].state == chain.PROPOSED


def test_sport_bez_baterie_a_naroku(lab):
    empty = Sport.objects.create(organization=lab["org"], code="golf", name="Golf")
    data = chain.build(empty, lab["admin"])
    assert data["abilities"] == [] and data["others"] == [] and not data["has_battery"]
    html = _client(lab["admin"]).get(f"/nastaveni/hodnoceni/?pro={empty.pk}").content.decode()
    assert "Zatím není určeno." in html and "nemá nároky ani balíček testů" in html
