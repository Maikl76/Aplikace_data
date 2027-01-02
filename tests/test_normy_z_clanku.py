"""
Normy z článku (Články → článek → Normy z článku; apps/catalog/article_norms.py,
apps/evidence/norm_views.py):

- hodnoty skupin, které AI vypsala z textu a z tabulek článku (věta ověřená v textu, čísla
  ve větě), jsou na stránce článku jako předvyplněné návrhy normy: ukazatel, podmínky
  platnosti (sport, pohlaví, věk, úroveň, hmotnost, n) a hodnoty (průměr ± SD, percentily);
- „Navrhnout normu“ uloží návrh do Norem ke schválení – článek je zdrojem, věta z článku
  v podkladech normy; u hodnoty je pak odkaz na normu místo formuláře;
- hodnoty, které článek ukazuje jen v grafu, se odečtou klikáním – norma je označená
  „odečteno z grafu“ a pamatuje si, kde v článku graf je; chyba nic neuloží a odečtené
  skupiny na stránce zůstanou;
- navrhovat smí jen ten, kdo smí navrhovat normy; jde to i vnějším vchodem.
"""

import json

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.catalog import article_norms
from apps.catalog import protocol_setup as setup
from apps.catalog.models import MetricDef, Norm
from apps.core import access
from apps.core.models import AuditLog, Organization, Role, User
from apps.evidence import ai_draft
from apps.evidence.models import Article
from apps.evidence.pdf_article import norm
from apps.subjects.models import Sport, Subject
from tests.test_vchody import _client as outer_client
from tests.test_vchody import outer

TEXT_QUOTE = ("Junior female floorball players (16-19 years, n = 24) reached a jump height "
              "of 31.2 ± 4.4 cm.")
TABLE_QUOTE = "Senior women ≤60 kg (n = 14) 31.2 35.0 38.9"
ITEM_TEXT = {"velicina": "Výška výskoku", "skupina": "juniorky florbalu 16–19 let",
             "sport": "florbal", "pohlavi": "F", "vek_od": 16, "vek_do": 19,
             "uroven": "národní", "hmotnost_od": None, "hmotnost_do": None, "n": 24,
             "prumer": 31.2, "sd": 4.4, "percentily": {}, "jednotka": "cm", "zdroj": "text",
             "citace": TEXT_QUOTE}
ITEM_TABLE = {"velicina": "CMJ", "skupina": "seniorky do 60 kg", "sport": "", "pohlavi": "F",
              "vek_od": None, "vek_do": None, "uroven": "", "hmotnost_od": None,
              "hmotnost_do": 60, "n": 14, "prumer": None, "sd": None,
              "percentily": {"25": 31.2, "50": 35.0, "75": 38.9}, "jednotka": "cm",
              "zdroj": "tabulka", "citace": TABLE_QUOTE}


def _podklady(*items):
    return {"prahy": [], "poznatky": [], "spolehlivost": [], "referencni_hodnoty": list(items),
            "zahozeno": [], "model": "m", "zdroj": ai_draft.SOURCE_PDF,
            "vytvoreno": "2026-12-01T10:00:00"}


def _user(org, username, role, *, sports=None, **grants):
    user = User.objects.create(username=username, organization=org, role=role,
                               is_staff=role == Role.ADMIN)
    if grants or sports is not None:
        acc = access.grant(user, all_sports=sports is None, **grants)
        if sports is not None:
            acc.sports.set(sports)
        access.forget(user)
    client = Client()
    client.force_login(user)
    return user, client


@pytest.fixture
def lab(db):
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    florbal = Sport.objects.create(organization=org, code="florbal", name="Florbal")
    hokej = Sport.objects.create(organization=org, code="hokej", name="Hokej")
    metric = MetricDef.objects.get(code="cmj_height")
    article = Article.objects.create(title="Jump height norms in floorball", year=2020,
                                     authors="Dvorak C, Novy D", journal="J Strength",
                                     doi="10.1000/skok", status=Article.Status.APPROVED,
                                     ai_podklady=_podklady(ITEM_TEXT, ITEM_TABLE))
    article.metrics.add(metric)
    admin, client = _user(org, "spravce", Role.ADMIN)
    return {"org": org, "florbal": florbal, "hokej": hokej, "metric": metric,
            "article": article, "admin": admin, "client": client}


def _form(lab, **values):
    """Formulář „Navrhnout normu“ pro první hodnotu (z textu) – jak ho stránka předvyplní."""
    return {"polozka": "0", "metric": str(lab["metric"].pk), "sport": str(lab["florbal"].pk),
            "sex": "F", "level": Subject.Level.NATIONAL, "sample_size": "24", "age_min": "16",
            "age_max": "19", "mass_min": "", "mass_max": "", "mean": "31,2", "sd": "4,4",
            **{f"p{p}": "" for p in ("5", "10", "25", "50", "75", "90", "95")}, **values}


def _messages(response) -> list[str]:
    return [str(m) for m in response.context["messages"]]


# --- čtení článku: hodnoty skupin s podmínkami a percentily ----------------------------------

def test_cteni_hodnot_skupin_s_podminkami_a_percentily():
    values = ai_draft._reference_values([
        {**ITEM_TEXT, "pohlavi": "female", "vek_od": "16", "zdroj": "Text"},
        {**ITEM_TABLE, "percentily": {"P25": "31,2", "p50": 35, "75": 38.9, "P30": 33,
                                      "90": "hodně"}, "zdroj": "Tabulka 2"},
        {**ITEM_TABLE, "percentily": {}},                    # bez průměru i percentilů
        {**ITEM_TEXT, "citace": ""},                         # bez věty
    ])
    assert len(values) == 2
    text, table = values
    assert (text["pohlavi"], text["vek_od"], text["vek_do"], text["n"]) == ("F", 16, 19, 24)
    assert (text["uroven"], text["sport"], text["zdroj"]) == ("národní", "florbal", "text")
    assert table["prumer"] is None and table["sd"] is None
    assert table["percentily"] == {"25": 31.2, "50": 35.0, "75": 38.9}
    assert (table["hmotnost_do"], table["zdroj"]) == (60.0, "tabulka")


def test_cisla_hodnot_musi_stat_ve_vete_i_percentily():
    haystack = norm(f"Methods. {TEXT_QUOTE} Table 2. {TABLE_QUOTE} Discussion.")
    wrong = {**ITEM_TABLE, "percentily": {"25": 31.2, "50": 35.0, "75": 39.9}}
    kept, dropped = ai_draft.verify_basis(
        {"referencni_hodnoty": [ITEM_TEXT, ITEM_TABLE, wrong]}, haystack)
    assert kept["referencni_hodnoty"] == [ITEM_TEXT, ITEM_TABLE]
    assert dropped == [{"co": ai_draft.LABELS["referencni_hodnoty"], "text": "CMJ",
                        "duvod": "P75 39.9 ve větě není"}]


def test_podklady_pro_navrh_z_literatury_uvadeji_percentily():
    text = ai_draft.basis_text(Article(title="x", ai_podklady=_podklady(ITEM_TABLE)),
                               "referencni_hodnoty")
    assert "- CMJ: percentily P25 31.2, P50 35.0, P75 38.9 cm; skupina: seniorky do 60 kg" in text
    assert f"  Věta: {TABLE_QUOTE}" in text


# --- předvyplněné návrhy na stránce článku ---------------------------------------------------

def test_hodnoty_z_clanku_jsou_predvyplnene(lab):
    metrics = list(setup.available_metrics(lab["org"]))
    first, second = article_norms.candidates(lab["article"], metrics, [lab["florbal"], lab["hokej"]])
    assert {k: first["data"][k] for k in ("metric", "sport", "sex", "age_min", "age_max", "level",
                                          "mean", "sd", "sample_size", "mass_max")} == {
        "metric": str(lab["metric"].pk), "sport": str(lab["florbal"].pk), "sex": "F",
        "age_min": "16", "age_max": "19", "level": Subject.Level.NATIONAL, "mean": "31.2",
        "sd": "4.4", "sample_size": "24", "mass_max": ""}
    assert first["origin"] == article_norms.FROM_TEXT and first["norm"] is None
    # z tabulky: ukazatel podle zkratky, bez sportu, percentily a hmotnost
    assert second["origin"] == article_norms.FROM_TABLE
    assert second["data"]["metric"] == str(lab["metric"].pk) and second["data"]["sport"] == ""
    assert (second["data"]["p25"], second["data"]["p50"], second["data"]["p75"]) == (
        "31.2", "35", "38.9")
    assert (second["data"]["mean"], second["data"]["mass_max"]) == ("", "60")


def test_stranka_clanku_ukaze_normy_z_clanku(lab):
    html = lab["client"].get(f"/clanky/{lab['article'].pk}/").content.decode()
    assert "data-normy-z-clanku" in html and 'id="norma-0"' in html and 'id="norma-1"' in html
    assert TEXT_QUOTE in html and "z tabulky" in html
    assert html.count("Navrhnout normu</button>") == 2 and "data-odecist-z-grafu" in html
    assert reverse("article_norm", args=[lab["article"].pk]) in html


# --- návrh normy z hodnoty v textu nebo tabulce ----------------------------------------------

def test_navrh_normy_z_textu_clanku(lab):
    article, client = lab["article"], lab["client"]
    response = client.post(reverse("article_norm", args=[article.pk]), _form(lab), follow=True)
    assert response.redirect_chain[-1][0].endswith(f"/clanky/{article.pk}/#norma-0")
    assert any("Návrh normy" in m and "je u výsledku" in m for m in _messages(response))

    proposal = Norm.objects.get(article=article)
    assert proposal.status == Norm.Status.PROPOSED and proposal.proposed_by == lab["admin"]
    assert (proposal.metric, proposal.sport, proposal.sex) == (lab["metric"], lab["florbal"], "F")
    assert (proposal.age_min, proposal.age_max, proposal.level) == (16, 19, "national")
    assert (proposal.mean, proposal.sd, proposal.sample_size) == (31.2, 4.4, 24)
    assert proposal.source_citation.startswith("Dvorak C, Novy D. (2020). Jump height norms")
    assert proposal.source_doi == "10.1000/skok"
    assert proposal.detail.startswith(f"Z textu článku: „{TEXT_QUOTE}“")
    assert "Skupina ve studii: juniorky florbalu 16–19 let." in proposal.detail
    assert proposal.ai == {"z_clanku": "text", "clanek_polozka": 0, "citace": TEXT_QUOTE,
                           "skupina": "juniorky florbalu 16–19 let"}
    assert AuditLog.objects.filter(action=AuditLog.Action.CREATE, object_id=str(proposal.pk))\
        .exists()
    assert proposal.article_origin == "z textu článku" and not proposal.from_graph

    # u hodnoty je teď odkaz na návrh místo formuláře
    html = client.get(f"/clanky/{article.pk}/").content.decode()
    assert "návrh uložen" in html and html.count("Navrhnout normu</button>") == 1
    assert reverse("norm_metric", args=[lab["metric"].pk]) in html


def test_navrh_normy_z_tabulky_s_hmotnosti_a_percentily(lab):
    form = _form(lab, polozka="1", sport="", level="", age_min="", age_max="", mean="", sd="",
                 sample_size="14", mass_max="60", p25="31,2", p50="35", p75="38,9")
    lab["client"].post(reverse("article_norm", args=[lab["article"].pk]), form)
    proposal = Norm.objects.get(article=lab["article"])
    assert proposal.sport is None and proposal.mean is None
    assert (proposal.mass_min, proposal.mass_max) == (None, 60.0)
    assert proposal.percentiles == {"25": 31.2, "50": 35.0, "75": 38.9}
    assert proposal.detail.startswith(f"Z tabulky článku: „{TABLE_QUOTE}“")
    assert proposal.ai["z_clanku"] == "tabulka" and proposal.ai["clanek_polozka"] == 1


def test_chybny_navrh_se_neulozi(lab):
    url = reverse("article_norm", args=[lab["article"].pk])
    client = lab["client"]
    response = client.post(url, _form(lab, age_min="19", age_max="16"), follow=True)
    assert response.redirect_chain[-1][0].endswith("#norma-0")
    assert "Věk od je větší než věk do." in _messages(response)
    response = client.post(url, _form(lab, polozka="7"), follow=True)
    assert any("už nejde najít" in m for m in _messages(response))
    response = client.post(url, _form(lab, sport=str(lab["hokej"].pk), metric=""), follow=True)
    assert "Vyberte ukazatel." in _messages(response)
    assert not Norm.objects.filter(article=lab["article"]).exists()
    assert client.get(url).status_code == 302                     # jen POST


def test_navrhovat_smi_jen_kdo_navrhuje_normy(lab):
    article = lab["article"]
    _, laborant = _user(lab["org"], "laborant", Role.LAB, articles=True, settings_tests=False,
                        settings_sports=False)
    html = laborant.get(f"/clanky/{article.pk}/").content.decode()
    assert "Normy z článku navrhuje správce nebo metodik" in html and 'id="norma-0"' not in html
    for response in (laborant.post(reverse("article_norm", args=[article.pk]), _form(lab),
                                   follow=True),
                     laborant.get(reverse("article_graph", args=[article.pk]), follow=True)):
        assert any("navrhuje správce nebo metodik" in m for m in _messages(response))
    assert not Norm.objects.exists()

    # metodik sportu navrhuje jen pro svůj sport
    _, metodik = _user(lab["org"], "metodik", Role.METHODOLOGIST, sports=[lab["florbal"]],
                       articles=True, settings_sports=True)
    url = reverse("article_norm", args=[article.pk])
    response = metodik.post(url, _form(lab, sport=str(lab["hokej"].pk)), follow=True)
    assert "Vyberte sport ze svého rozsahu." in _messages(response)
    metodik.post(url, _form(lab))
    assert Norm.objects.get().sport == lab["florbal"]


# --- odečet z grafu --------------------------------------------------------------------------

GROUPS = [{"prumer": 31.23456, "sd": 4.38, "popis": "juniorky U19", "pohlavi": "F",
           "vek_od": "16", "vek_do": "19", "n": "24"},
          {"prumer": 36.9, "sd": 5.1, "popis": "", "pohlavi": "M", "vek_od": "", "vek_do": "",
           "n": ""}]
CALIBRATION = {"osa": [{"y": 400, "hodnota": 0}, {"y": 100, "hodnota": 40}],
               "body": [{"x": 50, "prumer": 166, "sd": 133}], "obrazek": {"sirka": 600,
                                                                          "vyska": 450}}


def _graph(lab, **values):
    return {"metric": str(lab["metric"].pk), "sport": str(lab["florbal"].pk), "level": "",
            "kde": "Obr. 2, str. 5", "osa1": "0", "osa2": "40", "body": json.dumps(GROUPS),
            "kalibrace": json.dumps(CALIBRATION), **values}


def test_stranka_odectu_z_grafu(lab):
    response = lab["client"].get(reverse("article_graph", args=[lab["article"].pk]))
    html = response.content.decode()
    assert response.status_code == 200 and "data-odecet" in html
    assert "Odečíst hodnoty z grafu" in html and "js/odecet-grafu.js" in html
    assert 'name="body" value="[]"' in html and "Nejvýš 12 skupin" in html


def test_normy_odectene_z_grafu(lab):
    article, client = lab["article"], lab["client"]
    response = client.post(reverse("article_graph", args=[article.pk]), _graph(lab), follow=True)
    assert response.redirect_chain[-1][0].endswith(f"/clanky/{article.pk}/nalezy/#z-grafu")
    assert "Odečteno, zkontrolujte čísla a řekněte, jestli je použít (2)." in _messages(response)
    assert "Hodnoty odečtené z grafu" in response.content.decode()

    first, second = Norm.objects.filter(article=article).order_by("pk")
    assert (first.mean, first.sd, first.sex, first.age_min, first.age_max, first.sample_size) == (
        31.2346, 4.38, "F", 16, 19, 24)
    assert (second.mean, second.sd, second.sex, second.age_min) == (36.9, 5.1, "M", None)
    assert {first.sport, second.sport} == {lab["florbal"]}
    assert first.status == Norm.Status.PROPOSED
    assert first.detail == ("Odečteno z grafu (Obr. 2, str. 5) – přibližná hodnota. "
                            "Skupina: juniorky U19.")
    assert first.ai == {"z_clanku": "graf", "kde": "Obr. 2, str. 5", "skupina": "juniorky U19",
                        "kalibrace": CALIBRATION}
    assert first.source_citation.startswith("Dvorak C") and first.source_doi == "10.1000/skok"
    # v Podrobnostech článku je seznam odečtených norem s označením
    html = client.get(reverse("article_edit", args=[article.pk])).content.decode()
    assert "odečteno z grafu</span>" in html and html.count("data-norma-z-clanku") == 2
    # kdo o návrhu rozhoduje, vidí, že hodnota je odečtená z grafu (ne „AI z literatury“)
    url = reverse("norm_metric", args=[lab["metric"].pk]) + f"?pro={lab['florbal'].pk}"
    html = client.get(url).content.decode()
    assert html.count("data-z-clanku>odečteno z grafu</span>") == 2
    assert html.count("číslo z grafu je jen přibližné") == 2 and "Našla AI" not in html


@pytest.mark.parametrize(("values", "error"), [
    ({"kde": "  "}, "Napište, kde v článku graf je"),
    ({"body": "[]"}, "Odečtěte aspoň jednu skupinu"),
    ({"body": json.dumps([{"prumer": "hodně", "sd": 1}])}, "Skupina 1: průměr nebo SD není číslo."),
    ({"body": json.dumps([{"prumer": 30, "sd": 0}])}, "Skupina 1: průměr nebo SD nejde použít."),
    ({"body": json.dumps([{"prumer": 30, "sd": None}])}, "Skupina 1: chybí SD"),
    ({"body": json.dumps([GROUPS[1], {**GROUPS[0], "vek_od": "19", "vek_do": "16"}])},
     "Skupina juniorky U19: Věk od je větší než věk do."),
    ({"metric": ""}, "Skupina juniorky U19: Vyberte ukazatel."),
])
def test_chyba_v_odectu_nic_neulozi_a_skupiny_zustanou(lab, values, error):
    response = lab["client"].post(reverse("article_graph", args=[lab["article"].pk]),
                                  _graph(lab, **values))
    assert response.status_code == 200
    assert any(m.startswith(error) for m in _messages(response)), _messages(response)
    assert not Norm.objects.exists()
    # co prohlížeč odečetl, se vrátí do stránky – po opravě stačí odeslat znovu
    kept = json.loads(response.context["posted"]["body"])
    assert all(isinstance(g["prumer"], float) for g in kept)
    assert json.loads(response.context["posted"]["kalibrace"]) == (
        CALIBRATION if "kalibrace" not in values else {})
    assert response.context["posted"]["kde"] == values.get("kde", "Obr. 2, str. 5")


def test_skupiny_z_grafu_kontroluje_server():
    groups, errors = article_norms.graph_groups(
        [{"prumer": 1, "sd": 1}] * (article_norms.MAX_GRAPH_GROUPS + 3) + ["nesmysl"])
    assert len(groups) == article_norms.MAX_GRAPH_GROUPS and not errors
    groups, errors = article_norms.graph_groups({"prumer": 1, "sd": 1})
    assert groups == [] and errors[0].startswith("Odečtěte aspoň jednu skupinu")
    groups, _ = article_norms.graph_groups([{"prumer": "12.345678", "sd": "2", "pohlavi": "X",
                                            "popis": "  hráči \n U18 "}])
    assert groups == [{"popis": "hráči U18", "prumer": 12.3457, "sd": 2.0, "pohlavi": "",
                       "vek_od": "", "vek_do": "", "uroven": "", "n": ""}]


# --- vnější vchod ----------------------------------------------------------------------------

def test_normy_z_clanku_jdou_i_vnejsim_vchodem(lab, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    article = lab["article"]
    with outer(settings):
        client = outer_client(lab["admin"])
        assert 'id="norma-0"' in client.get(f"/clanky/{article.pk}/").content.decode()
        client.post(reverse("article_norm", args=[article.pk]), _form(lab))
        client.post(reverse("article_graph", args=[article.pk]), _graph(lab))
    assert Norm.objects.filter(article=article).count() == 3
