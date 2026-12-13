"""
Hodnocení sportu → Doplnit návrhy z knihovny: jedno klepnutí naplánuje úkoly pro
buňky, které ve sportu chybějí (normy a MDC podle důležitosti schopnosti, pravidla
u rozhodujících a důležitých schopností, poznatky), a pustí je jeden po druhém.
Návrhy čekají ve frontách ke schválení; co z knihovny nevznikne, stránka řekne.
Smyšlená data.
"""

import json
import math
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.catalog import chain, chain_fill, thresholds
from apps.catalog.models import ChangeThreshold, Norm, SportFill
from apps.core import access
from apps.core.models import Role, User
from apps.evidence import ai_draft, lookup
from apps.evidence.models import Article
from apps.rules.models import Rule
from tests.test_genetika import org  # noqa: F401  (fixtura)
from tests.test_hodnoceni_sportu import _client, lab  # noqa: F401  (fixtura)
from tests.test_llm import model  # noqa: F401  (falešný model)

SEM = "The standard error of measurement of grip strength was 1.2 kg."


@pytest.fixture
def no_pubmed(monkeypatch):
    monkeypatch.setattr(lookup, "search_pubmed", lambda term, retmax=8: [])
    monkeypatch.setattr(lookup, "fetch_pubmed_many", lambda ids: [])


def _tennis_article(lab, metric, **extra):  # noqa: F811
    article = Article.objects.create(
        title="Grip strength in junior tennis", year=2023, authors="Dvorak C, Novy D",
        journal="J Tennis Sci", status=Article.Status.APPROVED,
        abstract="Grip strength of 40 junior tennis players was measured twice a week apart.",
        **extra)
    article.metrics.add(metric)
    article.sports.add(lab["tenis"])
    return article


def test_plan_podle_dulezitosti_a_poznamky(lab, monkeypatch):  # noqa: F811
    tenis = lab["tenis"]
    tasks, notes = chain_fill.plan(chain.build(tenis, lab["admin"]))
    # IR/ER má pásmo, chybí MDC; stisk má normu jen pro ženy – hledá se norma pro sport
    # i MDC; sprint má návrhy (čekají na schválení), výskok vše platné
    assert [(t["druh"], t["nazev"], t["kde"]) for t in tasks] == [
        ("mdc", "Poměr IR/ER", "Síla ramene · důležitá"),
        ("nor", "Síla stisku", "Síla stisku · doplňková"),
        ("mdc", "Síla stisku", "Síla stisku · doplňková")]
    assert notes == ["Poznatky: v knihovně není zařazený článek pro Tenis, ze kterého by "
                     "poznatek ještě nevznikl – přidejte článek s výsledky pro tento sport."]

    # pravidla: ukazatel důležité schopnosti bez pravidla; bez článku jen poznámka
    Rule.objects.filter(code="pokles_pomeru").delete()
    _, notes = chain_fill.plan(chain.build(tenis, lab["admin"]))
    assert notes[0].startswith("Pravidla pro Poměr IR/ER: v knihovně není zařazený článek "
                               "pro Tenis")
    _tennis_article(lab, lab["ratio"])
    tasks, notes = chain_fill.plan(chain.build(tenis, lab["admin"]))
    assert [t["druh"] for t in tasks] == ["mdc", "nor", "mdc", "pravidla", "poznatky"]
    assert tasks[3]["nazev"] == "Poměr IR/ER" and notes == []
    assert tasks[4]["nazev"] == "ze zařazených článků pro Tenis"

    # strop na jedno klepnutí – zbytek příště
    monkeypatch.setattr(chain_fill, "MAX_SEARCHES", 1)
    tasks, notes = chain_fill.plan(chain.build(tenis, lab["admin"]))
    assert [t["druh"] for t in tasks] == ["mdc", "pravidla", "poznatky"]
    assert "zbývající (2) doplní další klepnutí" in notes[0]


def test_doplneni_jeden_po_druhem(lab, model, no_pubmed):  # noqa: F811
    tenis, grip = lab["tenis"], lab["grip"]
    article = _tennis_article(lab, grip, ai_podklady={
        "spolehlivost": [{"velicina": "Síla stisku", "statistika": "SEM", "hodnota": 1.2,
                          "jednotka": "kg", "populace": "junioři tenisu", "citace": SEM}],
        "zdroj": ai_draft.SOURCE_ABSTRACT, "model": "m", "vytvoreno": "2026-12-01"})
    finding = {"clanek": "A1", "populace": {"n": 40, "vek": "15-18 years", "pohlavi": "B",
                                           "sport": "tennis", "uroven": "junior"},
               "test": "dynamometr", "odstup": "7 dní", "sport_shoda": "stejny", "shoda": "",
               "vyhrady": "", "statistiky": [{"druh": "SEM", "hodnota": 1.2, "jednotka": "kg",
                                              "veta": SEM}]}
    model.replies = [json.dumps({"dotazy": ["ir er ratio reliability"]}),   # IR/ER: nic
                     json.dumps({"dotazy": ["grip strength normative"]}),   # norma stisku
                     json.dumps({"nalezy": []}),
                     json.dumps({"dotazy": ["grip strength reliability"]}),  # MDC stisku
                     json.dumps({"nalezy": [finding]}),
                     json.dumps({"poznatky": []})]
    admin = _client(lab["admin"])
    page = admin.get(f"/nastaveni/hodnoceni/?pro={tenis.pk}").content.decode()
    assert ("AI teď zkusí: <strong>MDC</strong> 2× · <strong>Norma</strong> 1× · "
            "<strong>Poznatky</strong> 1×") in page

    response = admin.post("/nastaveni/hodnoceni/doplnit/", {"pro": tenis.pk}, follow=True)
    html = response.content.decode()
    assert "Doplňování dokončeno – úkolů: 4, s návrhem: 1." in html
    fill = SportFill.objects.get()
    assert fill.status == SportFill.Status.DONE and fill.started_by == lab["admin"]
    assert [t["stav"] for t in fill.tasks] == ["nic", "nic", "navrh", "nic"]
    assert fill.tasks[0]["vysledek"] == ("V knihovně není k ukazateli článek s abstraktem "
                                         "nebo podklady a PubMed nic nenašel.")
    assert fill.tasks[1]["vysledek"].startswith("Prošlé články: 1 – číslo, které by šlo ověřit")
    assert fill.tasks[2]["vysledek"] == "1 návrh MDC čeká na schválení."
    assert fill.tasks[3]["vysledek"].startswith("Prošlé články: 1 – návrh nevznikl.")
    # jeden dotaz po druhém, v pořadí úkolů
    posted = [r["body"]["messages"][-1]["content"] for r in model.requests if "body" in r]
    assert len(posted) == 6 and "Poměr IR/ER" in posted[0] and "Síla stisku" in posted[1]
    assert SEM not in posted[2] and SEM in posted[4]      # norma nedostane čísla spolehlivosti

    proposal = ChangeThreshold.objects.get(metric=grip, status=ChangeThreshold.Status.PROPOSED)
    assert proposal.value == round(1.96 * math.sqrt(2) * 1.2, 2) and proposal.sport == tenis
    assert "data-posledni-doplneni" in html and "1 návrh MDC čeká na schválení." in html
    assert (f'href="/nastaveni/mdc/{grip.pk}/?pro={tenis.pk}&amp;zpet=hodnoceni">1 návrh MDC'
            in html)
    # buňka změny u stisku teď čeká na schválení; co skončilo bez návrhu, se znovu nezkouší,
    # dokud se v knihovně nic nezmění
    data = chain.build(tenis, lab["admin"])
    assert data["abilities"][2]["rows"][0]["change"].state == chain.PROPOSED
    tasks, notes = chain_fill.plan(data)
    assert tasks == [] and ("Bez návrhu už skončilo (od poslední změny v knihovně článků): "
                            "MDC – Poměr IR/ER; Norma – Síla stisku; Poznatky – ze zařazených "
                            "článků pro Tenis.") in notes[-1]
    page = admin.get(f"/nastaveni/hodnoceni/?pro={tenis.pk}").content.decode()
    assert "Z knihovny teď není co doplnit" in page and "Bez návrhu už skončilo" in page
    article.save()                                    # v knihovně se něco změnilo
    assert [t["nazev"] for t in chain_fill.plan(chain.build(tenis, lab["admin"]))[0]] == [
        "Poměr IR/ER", "Síla stisku", "ze zařazených článků pro Tenis"]


def test_kdo_smi_a_kdy_to_nejde(lab, model, settings):  # noqa: F811
    tenis = lab["tenis"]
    laborant = User.objects.create(username="laborant", organization=lab["org"], role=Role.LAB)
    assert _client(laborant).post("/nastaveni/hodnoceni/doplnit/",
                                  {"pro": tenis.pk}).status_code == 403
    metodik = User.objects.create(username="metodik", organization=lab["org"],
                                  role=Role.METHODOLOGIST)
    access.grant(metodik, configured=True, all_sports=True, settings_sports=False)
    assert not chain_fill.may_fill(metodik, tenis)
    html = _client(metodik).get(f"/nastaveni/hodnoceni/?pro={tenis.pk}").content.decode()
    assert "Návrhy doplňuje správce nebo metodik tohoto sportu." in html
    with pytest.raises(chain_fill.FillError, match="správce nebo metodik"):
        chain_fill.start(tenis, metodik)

    # běžící doplnění se nespustí podruhé; po restartu (bez pohybu) se uzavře
    running = SportFill.objects.create(sport=tenis, started_by=lab["admin"], tasks=[
        {"druh": "mdc", "metric": lab["ratio"].pk, "nazev": "Poměr IR/ER", "kde": "",
         "stav": "bezi", "zaznam": None, "vysledek": ""},
        {"druh": "mdc", "metric": lab["grip"].pk, "nazev": "Síla stisku", "kde": "",
         "stav": "ceka", "zaznam": None, "vysledek": ""}])
    with pytest.raises(chain_fill.FillError, match="už běží"):
        chain_fill.start(tenis, lab["admin"])
    admin = _client(lab["admin"])
    page = admin.get(f"/nastaveni/hodnoceni/?pro={tenis.pk}").content.decode()
    assert "AI doplňuje návrhy:</strong> hotovo 0 z 2 · právě MDC – Poměr IR/ER" in page
    assert f'hx-get="/nastaveni/hodnoceni/doplnit/{running.pk}/stav/"' in page
    state = admin.get(f"/nastaveni/hodnoceni/doplnit/{running.pk}/stav/")
    assert "hotovo 0 z 2" in state.content.decode() and "HX-Refresh" not in state
    SportFill.objects.filter(pk=running.pk).update(
        updated_at=timezone.now() - timedelta(minutes=chain_fill.STALLED_MINUTES + 1))
    state = admin.get(f"/nastaveni/hodnoceni/doplnit/{running.pk}/stav/")
    assert state["HX-Refresh"] == "true"
    running.refresh_from_db()
    assert running.status == SportFill.Status.FAILED and "nedokončilo" in running.notes[-1]

    # bez jazykového modelu tlačítko není a stránka řekne proč
    settings.LLM_ENABLED = False
    page = admin.get(f"/nastaveni/hodnoceni/?pro={tenis.pk}").content.decode()
    assert "Jazykový model není zapnutý" in page and "Doplnit návrhy z knihovny</button>" not in page
    response = admin.post("/nastaveni/hodnoceni/doplnit/", {"pro": tenis.pk}, follow=True)
    assert "Jazykový model není zapnutý" in response.content.decode()
    assert SportFill.objects.count() == 1


def test_neni_co_doplnit(lab, model):  # noqa: F811
    tenis = lab["tenis"]
    for metric in (lab["ratio"], lab["grip"]):
        thresholds.activate(thresholds.propose(metric, "mdc", value=0.1,
                                               source_kind="literatura", citation="studie"))
    Norm.objects.create(metric=lab["grip"], sport=tenis, mean=31.0, sd=4.0, status="platna",
                        source_citation="studie")             # norma pro celý sport
    with pytest.raises(chain_fill.FillError, match="Z knihovny teď není co doplnit. Poznatky"):
        chain_fill.start(tenis, lab["admin"])
    html = _client(lab["admin"]).get(f"/nastaveni/hodnoceni/?pro={tenis.pk}").content.decode()
    assert "Z knihovny teď není co doplnit – návrhy čekají na schválení." in html
    assert "Doplnit návrhy z knihovny</button>" not in html
