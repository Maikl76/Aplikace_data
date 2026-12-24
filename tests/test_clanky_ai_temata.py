"""
Zpracování článku pomocí AI, krok 2 – porovnání s katalogem pracoviště. Model
nedostane celý článek, jen výsledek kroku 1 (hlavní zjištění, abstrakt, měřené
veličiny) a katalog. Vybere ukazatele, testy a pravidla (zaškrtnou se k
dosavadnímu výběru, nic se neodškrtne, platí až po uložení) a veličiny, které
v katalogu chybějí, vrátí jako návrh nového ukazatele: Doplnit do katalogu
otevře formulář testu s předvyplněným řádkem a po uložení se článek naváže.
"""

import json
from datetime import timedelta

from django.test import Client
from django.utils import timezone

from apps.catalog.models import MetricDef, Protocol, ProtocolMetric, TestFamily
from apps.core import access
from apps.core.models import Organization, Role, User
from apps.evidence import ai_draft
from apps.evidence.models import Article
from apps.rules.models import Rule
from tests.test_clanky_ai import ODPOVED, _admin, _form
from tests.test_llm import mereni, model  # noqa: F401  (fixtury)

CTENI = {**ODPOVED, "mereno": [
    {"nazev": "Poměr vnitřní a zevní rotace", "v_clanku": "IR/ER ratio", "jednotka": "",
     "test": "izokinetický dynamometr", "lepsi": "", "citace": "IR/ER ratio below 1.0."},
    {"nazev": "Rychlost podání", "v_clanku": "serve velocity", "jednotka": "km/h",
     "test": "radar při podání", "lepsi": "vyssi",
     "citace": "Isokinetic IR/ER ratio below 1.0 was linked to shoulder pain."},
    {"nazev": "Poměr IR/ER", "jednotka": "", "test": "izokinetika"},
]}

NAVRH = {
    "ukazatele": [{"kod": "ir_er_ratio", "proc": "Studie měří poměr vnitřní a zevní rotace."},
                  {"kod": "neexistuje", "proc": "smyšlený kód"}],
    "testy": [{"kod": "ISO", "proc": "Izokinetika ramene."}, {"kod": "tajny"}],
    "pravidla": ["ir_er"],
    "nove": [{"mereno": 2, "test": "", "druh": "field", "podobny": "grip_max"},
             {"mereno": 3, "druh": "dynamometry"},          # v katalogu už je (stejný název)
             {"mereno": 9}, {"mereno": 2}, "nic"],          # mimo seznam, podruhé, nesmysl
}


def _article(**extra):
    return Article.objects.create(
        title="Shoulder rotation ratio in tennis",
        abstract="Isokinetic IR/ER ratio below 1.0 was linked to shoulder pain.",
        key_finding="Poměr IR/ER pod 1,0 souvisel s bolestí ramene.", **extra)


def test_porovnani_s_katalogem_z_vysledku_cteni(mereni, model):  # noqa: F811
    _, session = mereni
    cizi = Organization.objects.create(name="Jiná laboratoř", short_name="jina")
    Protocol.objects.create(organization=cizi, code="tajny", name="Cizí test",
                            family=TestFamily.OTHER)
    grip = MetricDef.objects.create(code="grip_max", name="Síla stisku",
                                    family=TestFamily.DYNAMOMETRY, unit="kg")
    article = _article(ai_draft={"hlavni_zjisteni": "Starý nezkontrolovaný návrh."})
    article.metrics.add(grip)
    admin = _admin(session)
    model.replies = [json.dumps(CTENI, ensure_ascii=False),
                     "```json\n" + json.dumps(NAVRH, ensure_ascii=False) + "\n```"]
    response = admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai", metrics=[grip.pk]))
    assert response.url == f"/clanky/{article.pk}/nalezy/"
    assert len(model.requests) == 2

    body = model.requests[1]["body"]
    system, user = body["messages"][0]["content"], body["messages"][1]["content"]
    assert "vybereš, u kterých ukazatelů, testů" in system and '"nove"' in system
    assert "ir_er_ratio – Poměr IR/ER (testy: Izokinetika)" in user
    assert "iso – Izokinetika" in user and "tajny" not in user          # cizí pracoviště ne
    assert "ir_er – Poměr IR/ER: Poměr IR/ER < 1" in user              # podmínka slovy
    assert "PRODUKTY" in user and "field – " in user
    assert "Hlavní zjištění: Síla vnitřní rotace" in user and "Abstrakt:" in user
    assert "MĚŘENO V ČLÁNKU\n1. Poměr vnitřní a zevní rotace – v článku „IR/ER ratio“" in user
    assert "2. Rychlost podání [km/h] – v článku „serve velocity“; měřeno: radar" in user
    assert "Isokinetic IR/ER ratio below 1.0 was linked" in user           # abstrakt ano…
    assert user.count("Isokinetic IR/ER ratio below 1.0 was linked") == 1  # …citace z kroku 1 ne
    assert body["temperature"] == 0.2 and "max_tokens" not in body

    article.refresh_from_db()
    draft = article.ai_draft
    topics = draft[ai_draft.PART_TOPICS]
    assert draft["hlavni_zjisteni"].startswith("Síla vnitřní rotace")   # krok 1 zůstal
    assert "Starý nezkontrolovaný" not in json.dumps(draft, ensure_ascii=False)
    assert [i["kod"] for i in topics["ukazatele"]] == ["ir_er_ratio"]
    assert [i["kod"] for i in topics["testy"]] == ["iso"]      # kód bez ohledu na velikost
    assert [i["kod"] for i in topics["pravidla"]] == ["ir_er"]
    assert topics["nezname"] == ["neexistuje", "tajny"]
    assert topics["zdroj"] == ai_draft.SOURCE_READING and not article.ai_writing
    new = topics["nove"]
    assert [n["nazev"] for n in new] == ["Rychlost podání"]   # „Poměr IR/ER“ v katalogu je
    assert new[0]["druh"] == "field" and new[0]["test"] == "" and new[0]["jednotka"] == "km/h"
    assert new[0]["podobny_nazev"] == "Síla stisku" and new[0]["lepsi"] == "vyssi"
    assert list(article.metrics.all()) == [grip]               # zatím nic neplatí

    page = admin.get(f"/clanky/{article.pk}/")
    initial = page.context["form"].initial
    ratio = MetricDef.objects.get(code="ir_er_ratio")
    iso = Protocol.objects.get(code="iso")
    rule = Rule.objects.get(code="ir_er")
    assert initial["metrics"] == sorted([grip.pk, ratio.pk])    # k původnímu výběru
    assert initial["protocols"] == [iso.pk] and initial["rules"] == [rule.pk]
    assert initial["key_finding"].startswith("Síla vnitřní rotace")
    html = page.content.decode()
    assert "Návrh od modelu testovaci-model</strong> (porovnání s katalogem" in html
    assert "ukazatele 1, testy 1, pravidla 1" in html
    assert 'title="Navrhl model: Studie měří poměr vnitřní a zevní rotace."' in html
    assert "vynechané: neexistuje, tajny" in html
    assert 'id="nove-ukazatele"' in html and "Rychlost podání</strong> [km/h]" in html
    assert "Možná odpovídá ukazateli Síla stisku" in html
    assert f"/sporty/testy/novy/?clanek={article.pk}&amp;navrh=0" in html
    assert "Uložit a navrhnout ukazatele" not in html and 'value="ai_temata"' not in html

    admin.post(f"/clanky/{article.pk}/", _form(article, metrics=initial["metrics"],
                                                protocols=initial["protocols"],
                                                rules=initial["rules"]))
    article.refresh_from_db()
    assert article.ai_draft is None
    assert set(article.metrics.values_list("code", flat=True)) == {"grip_max", "ir_er_ratio"}
    assert list(article.protocols.all()) == [iso]
    assert article.rule_articles.filter(rule=rule).exists()


def test_chyba_kroku_2_necha_vysledek_kroku_1(mereni, model):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    article = _article()
    model.replies = [json.dumps(CTENI), "Tady JSON není.", "Pořád ne."]
    admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai"))
    article.refresh_from_db()
    assert len(model.requests) == 3 and "POUZE platným" in str(model.requests[2]["body"])
    assert "chyba" in article.ai_draft["temata"] and article.ai_writing_part == ""
    assert article.ai_draft["hlavni_zjisteni"].startswith("Síla vnitřní rotace")
    page = admin.get(f"/clanky/{article.pk}/")
    html = page.content.decode()
    assert "Návrh ukazatelů, testů a pravidel se nepovedl" in html
    assert "Návrh od AI se nepovedl" not in html                 # krok 1 je v pořádku
    assert page.context["form"].initial["key_finding"].startswith("Síla vnitřní rotace")

    model.replies = [json.dumps({**ODPOVED, "mereno": []}),
                     json.dumps({"ukazatele": [], "testy": [], "pravidla": [], "nove": []})]
    admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai"))
    html = admin.get(f"/clanky/{article.pk}/").content.decode()
    assert "nenašel nic, k čemu by článek patřil" in html and 'id="nove-ukazatele"' not in html
    admin.post(f"/clanky/{article.pk}/", {"akce": "zahodit"})
    article.refresh_from_db()
    assert article.ai_draft is None


def test_nedokoncene_zpracovani(mereni):  # noqa: F811
    stalled = timezone.now() - timedelta(hours=3)
    in_catalog = Article.objects.create(
        title="Visí v kroku 2", ai_writing_model="m", ai_writing_part=ai_draft.PART_CATALOG,
        ai_writing_started_at=stalled, ai_draft={"hlavni_zjisteni": "Zjištění z kroku 1."})
    assert ai_draft.clear_stalled(in_catalog)
    in_catalog.refresh_from_db()
    assert in_catalog.ai_draft["hlavni_zjisteni"] == "Zjištění z kroku 1."
    assert "nedokončilo" in in_catalog.ai_draft["temata"]["chyba"]
    assert not in_catalog.ai_writing and in_catalog.ai_writing_part == ""

    reading = Article.objects.create(
        title="Visí v kroku 1", ai_writing_model="m", ai_writing_part=ai_draft.PART_READING,
        ai_writing_started_at=stalled)
    assert ai_draft.clear_stalled(reading)
    reading.refresh_from_db()
    assert "nedokončilo" in reading.ai_draft["chyba"] and "temata" not in reading.ai_draft


# --- Doplnit do katalogu ----------------------------------------------------------------------

def _with_proposal(session, model, nove):  # noqa: F811
    """Článek s návrhem nových ukazatelů z kroku 2 a klient správce."""
    article = _article()
    admin = _admin(session)
    model.replies = [json.dumps(CTENI), json.dumps({**NAVRH, "nove": nove})]
    admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai"))
    article.refresh_from_db()
    return article, admin


def _test_form(name, family, row):
    data = {"name": name, "family": family, "trials": "3", "active": "on", "radek": ["clanek"]}
    data.update({f"mclanek_{key}": value for key, value in row.items()})
    return data


def test_novy_ukazatel_z_clanku_do_noveho_testu(mereni, model):  # noqa: F811
    _, session = mereni
    article, admin = _with_proposal(session, model, [{"mereno": 2, "druh": "field"}])
    url = f"/sporty/testy/novy/?clanek={article.pk}&navrh=0"
    page = admin.get(url)
    html = page.content.decode()
    assert "data-ukazatel-z-clanku" in html and "Rychlost podání" in html
    assert page.context["data"]["name"] == "Radar při podání"   # velké písmeno na začátku
    assert page.context["data"]["family"] == "field"
    row = page.context["rows"][0]
    assert row["key"] == "clanek" and row["metric"] == "nova" and row["primary"]
    assert row["new_name"] == "Rychlost podání" and row["new_unit"] == "km/h"
    assert row["new_dir"] == "higher"
    assert f'name="clanek" value="{article.pk}"' in html and 'name="navrh" value="0"' in html

    post = _test_form("Rychlost podání – radar", "field", {
        "metric": "nova", "new_name": "Rychlost podání", "new_unit": "km/h", "new_dir": "higher",
        "new_rule": "nejlepsi", "new_decimals": "1", "primary": "on", "sides": ["B"]})
    response = admin.post("/sporty/testy/novy/", {**post, "clanek": article.pk, "navrh": "0"},
                          follow=True)
    assert response.redirect_chain[-1][0] == f"/clanky/{article.pk}/nalezy/"
    metric = MetricDef.objects.get(name="Rychlost podání")
    protocol = Protocol.objects.get(name="Rychlost podání – radar")
    assert metric.family == "field" and metric.unit == "km/h" and metric.direction == "higher"
    assert ProtocolMetric.objects.filter(protocol=protocol, metric=metric).exists()
    article.refresh_from_db()
    assert list(article.metrics.all()) == [metric] and list(article.protocols.all()) == [protocol]
    assert article.ai_draft["temata"]["nove"][0]["zalozeno"] == metric.pk
    html = response.content.decode()
    assert "je v katalogu a článek je na něj navázaný" in html
    assert "přidáno: Rychlost podání" in html
    # podruhé už návrh není k dispozici – formulář testu je obyčejný
    again = admin.get(url, follow=True).content.decode()
    assert "už není k dispozici" in again and "data-ukazatel-z-clanku" not in again


def test_novy_ukazatel_z_clanku_do_existujiciho_testu(mereni, model):  # noqa: F811
    _, session = mereni
    article, admin = _with_proposal(session, model, [{"mereno": 2, "test": "iso"}])
    item = article.ai_draft["temata"]["nove"][0]
    iso = Protocol.objects.get(code="iso")
    assert item["test_pk"] == iso.pk and item["druh"] == "dynamometry"   # druh podle testu
    html = admin.get(f"/clanky/{article.pk}/").content.decode()
    assert f"/sporty/testy/{iso.pk}/?clanek={article.pk}&amp;navrh=0" in html
    assert "do testu Izokinetika" in html
    page = admin.get(f"/sporty/testy/{iso.pk}/?clanek={article.pk}&navrh=0")
    keys = [r["key"] for r in page.context["rows"]]
    assert len(keys) == 2 and keys[-1] == "clanek" and not page.context["rows"][-1]["primary"]

    ratio = MetricDef.objects.get(code="ir_er_ratio")
    post = {"name": "Izokinetika", "family": "dynamometry", "trials": "3", "active": "on",
            "radek": [keys[0], "clanek"], f"m{keys[0]}_metric": str(ratio.pk),
            f"m{keys[0]}_primary": "on", f"m{keys[0]}_sides": ["B"],
            "mclanek_metric": "nova", "mclanek_new_name": "Rychlost podání",
            "mclanek_new_unit": "km/h", "mclanek_new_dir": "higher", "mclanek_sides": ["B"],
            "clanek": article.pk, "navrh": "0"}
    response = admin.post(f"/sporty/testy/{iso.pk}/", post)
    assert response.url == f"/clanky/{article.pk}/nalezy/"
    metric = MetricDef.objects.get(name="Rychlost podání")
    assert set(iso.protocol_metrics.values_list("metric__name", flat=True)) == {
        "Poměr IR/ER", "Rychlost podání"}
    article.refresh_from_db()
    assert metric in article.metrics.all() and iso in article.protocols.all()


def test_kdo_smi_doplnit_ukazatel(mereni, model):  # noqa: F811
    _, session = mereni
    article, _ = _with_proposal(session, model, [{"mereno": 2, "druh": "field"}])
    metodik = User.objects.create(username="metodik", organization=session.organization,
                                  role=Role.METHODOLOGIST)
    # testy jsou samostatné: nový test založí metodik, který odpovídá za některý produkt
    # (test dá do svého produktu) – bez produktů ne
    access.grant(metodik, configured=True, all_families=False, families=[],
                 articles=True)
    client = Client()
    client.force_login(metodik)
    html = client.get(f"/clanky/{article.pk}/").content.decode()
    assert 'id="nove-ukazatele"' in html and "Doplnit do katalogu</a>" not in html
    assert "doplní správce nebo metodik, který odpovídá za některý produkt<" in html
    access.grant(metodik, families=["spiro"])
    html = client.get(f"/clanky/{article.pk}/").content.decode()
    assert f"/sporty/testy/novy/?clanek={article.pk}&amp;navrh=0" in html


def test_ulozeni_testu_bez_radku_z_clanku_clanek_nemeni(mereni, model):  # noqa: F811
    _, session = mereni
    article, admin = _with_proposal(session, model, [{"mereno": 2, "druh": "field"}])
    grip = MetricDef.objects.create(code="grip_max", name="Síla stisku",
                                    family=TestFamily.FIELD, unit="kg")
    post = {"name": "Stisk", "family": "field", "trials": "3", "active": "on",
            "radek": ["0"], "m0_metric": str(grip.pk), "m0_primary": "on", "m0_sides": ["B"],
            "clanek": article.pk, "navrh": "0"}
    response = admin.post("/sporty/testy/novy/", post, follow=True)
    assert response.redirect_chain[-1][0] == f"/clanky/{article.pk}/nalezy/"
    assert "Ukazatel z článku nepřibyl" in response.content.decode()
    article.refresh_from_db()
    assert not article.metrics.exists() and "zalozeno" not in article.ai_draft["temata"]["nove"][0]
