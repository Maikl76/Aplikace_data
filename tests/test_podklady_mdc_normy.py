"""
Podklady pro MDC a normy z celého textu článku.

- při zpracování článku AI vypíše čísla spolehlivosti měření (ICC, SEM, MDC, TE, CV,
  SWC, SD) a průměry skupin sportovců (± SD), vždy s doslovnou větou; aplikace ověří,
  že věta v textu stojí a čísla v ní;
- stránka článku je ukáže a řekne, kde z nich vzniknou návrhy;
- návrh MDC a normy z literatury je dostane spolu s abstraktem (články knihovny
  s podklady první, i článek bez abstraktu); citovat smí jen abstrakt a doslovné
  věty – souhrnný řádek, který k podkladům připsala AI, citovat nejde.
"""

import json
import math

from django.test import Client

from apps.catalog import norm_ai, threshold_ai
from apps.catalog.models import ChangeThreshold, Norm
from apps.evidence import ai_draft, lookup
from apps.evidence.models import Article
from apps.evidence.pdf_article import norm
from tests.test_clanky_ai import NIC, ODPOVED, _admin, _form, _pdf, media  # noqa: F401
from tests.test_llm import mereni, model  # noqa: F401  (fixtury)
from tests.test_mdc_skupiny import lab  # noqa: F401  (fixtura)

RELIABILITY = ("The standard error of measurement for jump height was 0.8 cm and the "
               "intraclass correlation coefficient was 0.94.")
REFERENCE = "Mean jump height of the junior players was 31.2 ± 4.4 cm."
TEXT = (["Twenty-four female floorball players (16-19 years) were tested twice.",
         "The standard error of measurement for jump height was 0.8 cm and the intra-",
         "class correlation coefficient was 0.94.",                    # rozdělené slovo v PDF
         REFERENCE, "Limitations: small sample."] * 3 + ["References", "Smith J 2001"])

SEM_ITEM = {"velicina": "Výška výskoku", "statistika": "SEM", "hodnota": 0.8, "jednotka": "cm",
            "populace": "florbalistky 16–19 let", "citace": RELIABILITY}
MEAN_ITEM = {"velicina": "Výška výskoku", "skupina": "juniorky florbalu", "prumer": 31.2,
             "sd": 4.4, "jednotka": "cm", "citace": REFERENCE}
CTENI = {**ODPOVED, "mereno": [], "prahy": [], "poznatky": [], "spolehlivost": [
    {**SEM_ITEM, "hodnota": "0,8"},
    {**SEM_ITEM, "statistika": "icc", "hodnota": 0.94, "jednotka": ""},
    {**SEM_ITEM, "statistika": "MDC", "hodnota": 2.2},                    # číslo ve větě není
    {**SEM_ITEM, "citace": "Reliability was excellent in every player."},  # věta v textu není
], "referencni_hodnoty": [
    MEAN_ITEM,
    {**MEAN_ITEM, "sd": 5.1},                                              # SD ve větě není
]}


def _podklady(**parts):
    return {"prahy": [], "poznatky": [], "spolehlivost": [], "referencni_hodnoty": [],
            "zahozeno": [], "model": "m", "zdroj": ai_draft.SOURCE_PDF,
            "vytvoreno": "2026-12-01T10:00:00", **parts}


# --- krok 1: čtení článku ------------------------------------------------------------------------

def test_cteni_spolehlivosti_a_referencnich_hodnot():
    data = ai_draft.parse_reply(json.dumps({**ODPOVED, "spolehlivost": [
        {"velicina": "CMJ", "statistika": "sdc", "hodnota": "2,4", "jednotka": "cm", "citace": "a"},
        {"statistika": "r", "hodnota": 0.9, "citace": "b"},                # neznámá statistika
        {"statistika": "ICC", "hodnota": "vysoká", "citace": "c"},         # bez čísla
        {"statistika": "ICC", "hodnota": 0.94},                            # bez věty
        "nic",
    ], "referencni_hodnoty": [
        {"velicina": "CMJ", "skupina": "junioři", "prumer": "31,2", "sd": "4,4", "citace": "d"},
        {"prumer": 30, "sd": 0, "citace": "e"},                            # SD 0 = bez SD
        {"prumer": "průměr", "citace": "f"},
    ]}))
    assert [(r["statistika"], r["hodnota"]) for r in data["spolehlivost"]] == [("MDC", 2.4)]
    assert [(r["prumer"], r["sd"]) for r in data["referencni_hodnoty"]] == [(31.2, 4.4), (30, None)]
    assert ai_draft.parse_reply(json.dumps(ODPOVED))["spolehlivost"] == []

    haystack = norm("\n".join(TEXT))
    kept, dropped = ai_draft.verify_basis(
        {"spolehlivost": ai_draft._reliability(CTENI["spolehlivost"]),
         "referencni_hodnoty": ai_draft._reference_values(CTENI["referencni_hodnoty"])}, haystack)
    assert [(r["statistika"], r["hodnota"]) for r in kept["spolehlivost"]] == [
        ("SEM", 0.8), ("ICC", 0.94)]
    assert [r["sd"] for r in kept["referencni_hodnoty"]] == [4.4]
    assert [d["duvod"] for d in dropped] == ["MDC 2.2 ve větě není", "věta v textu článku není",
                                            "SD 5.1 ve větě není"]
    assert {d["co"] for d in dropped} == {"spolehlivost", "referenční hodnota"}


def test_podklady_z_pdf_na_strance_clanku(mereni, model, media):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    article = Article.objects.create(title="Jump reliability in floorball", year=2024,
                                     authors="Novak P", journal="J Sports Sci")
    model.replies = [json.dumps(CTENI, ensure_ascii=False), NIC]
    admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai", pdf_soubor=_pdf(TEXT)))
    system = model.requests[0]["body"]["messages"][0]["content"]
    assert '"spolehlivost"' in system and '"referencni_hodnoty"' in system

    article.refresh_from_db()
    basis = article.ai_podklady
    assert [r["statistika"] for r in basis["spolehlivost"]] == ["SEM", "ICC"]
    assert [r["prumer"] for r in basis["referencni_hodnoty"]] == [31.2]
    assert len(basis["zahozeno"]) == 3
    assert "spolehlivost" not in article.ai_draft

    html = admin.get(f"/clanky/{article.pk}/").content.decode()
    assert html.count("data-spolehlivost") == 2 and html.count("data-referencni-hodnota") == 1
    assert "spolehlivost měření (2)" in html and "referenční hodnoty (1)" in html
    assert "Doplnit návrhy z knihovny" in html and "/nastaveni/hodnoceni/" in html
    # bez hranic a poznatků stránka řekne, že pravidlo ani poznatek z článku nevzniknou
    assert "nenašla hranici pro rozhodnutí ani poznatek" in html


def test_text_podkladu_pro_mdc_a_normy(lab):  # noqa: F811
    article = Article(title="x", ai_podklady=_podklady(spolehlivost=[SEM_ITEM],
                                                       referencni_hodnoty=[MEAN_ITEM]))
    text = ai_draft.basis_text(article, "spolehlivost")
    assert text.startswith("SPOLEHLIVOST MĚŘENÍ Z ČLÁNKU (vypsala ji AI z celého textu")
    assert "- Výška výskoku: SEM 0.8 cm; populace: florbalistky 16–19 let" in text
    assert f"  Věta: {RELIABILITY}" in text and REFERENCE not in text
    text = ai_draft.basis_text(article, "referencni_hodnoty")
    assert "- Výška výskoku: průměr 31.2 ± 4.4 cm; skupina: juniorky florbalu" in text
    assert ai_draft.basis_quotes(article, "referencni_hodnoty") == [REFERENCE]
    assert ai_draft.basis_quotes(Article(title="bez"), "spolehlivost") == []


# --- návrhy MDC a norem z literatury -------------------------------------------------------------

def _library_article(metric, **extra):
    article = Article.objects.create(title="Jump reliability in floorball", year=2020,
                                     authors="Dvorak C, Novy D", journal="J Strength",
                                     status=Article.Status.APPROVED, **extra)
    article.metrics.add(metric)
    return article


def _no_pubmed(monkeypatch):
    monkeypatch.setattr(lookup, "search_pubmed", lambda term, retmax=8: [])
    monkeypatch.setattr(lookup, "fetch_pubmed_many", lambda ids: [])


def _mdc_finding(sentence):
    return {"clanek": "A1", "populace": {"n": 24, "vek": "16-19 years", "pohlavi": "F",
                                        "sport": "floorball", "uroven": ""},
            "test": "CMJ", "odstup": "7 dní", "sport_shoda": "stejny", "shoda": "florbalistky",
            "vyhrady": "", "statistiky": [{"druh": "SEM", "hodnota": 0.8, "jednotka": "cm",
                                           "veta": sentence}]}


def test_mdc_z_podkladu_clanku_v_knihovne(lab, model, monkeypatch):  # noqa: F811
    metric = lab["metric"]
    _no_pubmed(monkeypatch)
    newer = Article.objects.create(title="Newer jump study", year=2025, abstract="Jump abstract.",
                                   status=Article.Status.APPROVED)
    newer.metrics.add(metric)
    article = _library_article(metric, ai_podklady=_podklady(spolehlivost=[SEM_ITEM]))

    rows = threshold_ai._library(metric)
    assert [r["title"] for r in rows] == [article.title, newer.title]   # s podklady první
    assert "SPOLEHLIVOST MĚŘENÍ Z ČLÁNKU" in rows[0]["abstract"]       # i bez abstraktu
    assert RELIABILITY in rows[0]["citovatelne"] and "SEM 0.8" not in rows[0]["citovatelne"]
    # pro normy podklady spolehlivosti nejsou – článek bez abstraktu vypadne
    assert [r["title"] for r in threshold_ai._library(metric, part="referencni_hodnoty")] == [
        newer.title]

    # souhrnný řádek AI citovat nejde, doslovná věta z článku ano
    labelled = {"A1": rows[0]}
    computed, issues = threshold_ai.verify(_mdc_finding("Výška výskoku: SEM 0.8 cm"), labelled,
                                           metric, "mdc")
    assert computed is None and "doslova není" in issues[0]
    computed, _ = threshold_ai.verify(_mdc_finding(RELIABILITY), labelled, metric, "mdc")
    assert computed["value"] == round(1.96 * math.sqrt(2) * 0.8, 2)

    model.replies = [json.dumps({"dotazy": ["cmj reliability"]}),
                     json.dumps({"nalezy": [_mdc_finding(RELIABILITY)]}, ensure_ascii=False)]
    search = threshold_ai.start(metric, kind="mdc", scope={"sport": lab["florbal"]})
    assert search.found == 1
    sent = model.requests[1]["body"]["messages"][1]["content"]
    assert "SPOLEHLIVOST MĚŘENÍ Z ČLÁNKU" in sent and RELIABILITY in sent
    proposal = ChangeThreshold.objects.get(metric=metric, status=ChangeThreshold.Status.PROPOSED)
    assert proposal.value == 2.22 and proposal.citation.startswith("Dvorak C et al. (2020)")


def test_norma_z_referencnich_hodnot_clanku(lab, model, monkeypatch):  # noqa: F811
    metric = lab["metric"]
    _no_pubmed(monkeypatch)
    _library_article(metric, ai_podklady=_podklady(referencni_hodnoty=[MEAN_ITEM]))
    finding = {"clanek": "A1", "populace": {"n": 60, "vek": "16-19 years", "pohlavi": "F",
                                           "sport": "floorball", "uroven": "junior"},
               "metoda": "CMJ", "typ_studie": "normativni", "sport_shoda": "stejny",
               "metoda_shoda": "stejna", "shoda": "juniorky", "vyhrady": "",
               "hodnoty": [{"druh": "PRUMER", "hodnota": 31.2, "jednotka": "cm", "veta": REFERENCE},
                           {"druh": "SD", "hodnota": 4.4, "jednotka": "cm", "veta": REFERENCE}]}
    model.replies = [json.dumps({"dotazy": ["cmj normative"]}),
                     json.dumps({"nalezy": [finding]}, ensure_ascii=False)]
    search = norm_ai.start(metric, scope={"sport": lab["florbal"]})
    assert search.found == 1
    sent = model.requests[1]["body"]["messages"][1]["content"]
    assert "REFERENČNÍ HODNOTY Z ČLÁNKU" in sent and REFERENCE in sent
    proposal = Norm.objects.get(metric=metric, status=Norm.Status.PROPOSED)
    assert (proposal.mean, proposal.sd) == (31.2, 4.4)


def test_stranka_clanku_bez_novych_podkladu(lab):  # noqa: F811
    """Starší podklady (jen hranice a poznatky) se ukážou jako dřív."""
    article = Article.objects.create(title="Older article", year=2019,
                                     ai_podklady={"prahy": [], "poznatky": [], "zahozeno": [],
                                                  "model": "m", "zdroj": ai_draft.SOURCE_PDF})
    client = Client()
    client.force_login(lab["admin"])
    html = client.get(f"/clanky/{article.pk}/").content.decode()
    assert "data-podklady" in html and "data-spolehlivost" not in html
    assert "Doplnit návrhy z knihovny" not in html
