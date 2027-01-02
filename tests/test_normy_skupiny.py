"""
Normy jako MDC a SWC: pro jednu skupinu platí jen jedna norma, ostatní jsou
návrhy; nahrazení a vyřazení s odůvodněním, historie; Pro koho; kdo rozhoduje
(metodik sportu, u obecné normy správce nebo metodik se všemi sporty a druhem
testu); výběr pro klienta (jen platné, podle účelu, test, režim a rychlost);
percentily; zdroje norem ve zprávě a v podkladech pro AI; návrh z literatury;
přenos katalogu; převod dosavadních norem při aktualizaci.
"""

import importlib
import json

import pytest
from django.apps import apps as django_apps
from django.template.loader import render_to_string
from django.urls import reverse

from apps.analytics.services import NEED_PERCENTILES, NEED_SD, NormIndex, find_norm
from apps.catalog import norm_ai, thresholds
from apps.catalog.models import ChangeThreshold, Norm, Protocol, ThresholdSearch
from apps.core import access
from apps.core.models import Role, User
from apps.evidence import lookup
from apps.evidence.models import Article
from apps.subjects.models import Subject
from tests.test_llm import model  # noqa: F401  (falešný model)
from tests.test_mdc_skupiny import _two_days, lab  # noqa: F401  (fixtura)
from tests.test_mdc_skupiny_stranka import _client, _sport_methodologist
from tests.zpravy import podrobna

Status = Norm.Status
CITE = "Novák J, Svoboda P, Dvořák K (2021). Výška výskoku u florbalistů. Čes. kinantropologie."


def _norm(metric, *, status=Status.ACTIVE, **fields):
    data = {"mean": 30.0, "sd": 4.0, "source_citation": CITE, **fields}
    return Norm.objects.create(metric=metric, status=status, **data)


def _url(metric, sport=None):
    return reverse("norm_metric", args=[metric.pk]) + (f"?pro={sport.pk}" if sport else "")


def _form(metric, **extra):
    data = {"metric": str(metric.pk), "sport": "", "sex": "", "age_min": "", "age_max": "",
            "level": "", "side": "", "mode": "", "speed": "", "protocol": "", "mean": "31",
            "sd": "4", "sample_size": "80", "source_citation": CITE, "source_doi": "",
            "note": "", "article": "", "reason": ""}
    data.update({k: str(v) for k, v in extra.items()})
    return data


# --- co platí ------------------------------------------------------------------------------------

def test_bezna_rozmezi_skupin_jsou_na_jedne_ose(lab):  # noqa: F811
    metric, florbal = lab["metric"], lab["florbal"]
    _norm(metric, mean=30.0, sd=4.0)
    _norm(metric, sport=lab["hokej"], mean=None, sd=None, percentiles={"50": 40.0})
    _norm(metric, sport=florbal, sex="F", mean=None, sd=None,
          percentiles={"25": 28.0, "50": 31.0, "75": 34.0})
    page = _client(lab["admin"]).get(_url(metric, florbal))
    rows = page.context["rows"]
    assert [(r["head"], r["more"], r["text"]) for r in rows] == [
        ("Všichni", "", "27,3–32,7 cm"), ("Florbal", "ženy", "28,0–34,0 cm"),
        ("Hokej", "", "")]                                     # z jednoho percentilu rozmezí není
    # pruhy mají společnou osu: stejný rozdíl v cm je stejná délka
    everyone, women, hockey = rows
    assert float(women["width"]) / float(everyone["width"]) == pytest.approx(6 / 5.4, abs=.01)
    assert float(women["start"]) > float(everyone["start"]) and "start" not in hockey
    assert "Kdo do žádné" not in page.content.decode()           # jedna platí pro všechny
    Norm.objects.filter(sport=None).update(status=Status.RETIRED)
    for ours, words in ((False, "srovnání ve zprávě nedostane"), (True, "jen s našimi klienty")):
        lab["org"].reference_enabled = ours
        lab["org"].save()
        assert words in _client(lab["admin"]).get(_url(metric)).content.decode()


# --- převod a výběr ------------------------------------------------------------------------------

def test_prevod_dosavadnich_norem(lab):  # noqa: F811
    """Víc norem jedné skupiny: platí ta, kterou zprávy používaly (nejstarší), ostatní návrhy."""
    module = importlib.import_module("apps.catalog.migrations.0021_normy_rozhodovani")
    metric, florbal = lab["metric"], lab["florbal"]
    older = _norm(metric, sport=florbal, sex="F", source_citation="Starší (2010). " + CITE)
    newer = _norm(metric, sport=florbal, sex="F", mean=35.0,
                  source_citation="Novější (2024). " + CITE)
    other = _norm(metric, sport=florbal, sex="M")
    module.prevod_norem(django_apps, None)
    for norm in (older, newer, other):
        norm.refresh_from_db()
    assert (older.status, newer.status, other.status) == (Status.ACTIVE, Status.PROPOSED,
                                                          Status.ACTIVE)
    assert "zprávy používaly tu" in newer.detail and "Starší (2010)" in newer.detail
    assert len({older.uid, newer.uid, other.uid}) == 3


def test_vyber_jen_platne_podle_ucelu_testu_veku_rezimu(lab):  # noqa: F811
    metric, florbal, junior, adult = lab["metric"], lab["florbal"], lab["junior"], lab["adult"]
    general = _norm(metric, mean=40.0, sd=5.0)
    pct = _norm(metric, sport=florbal, mean=None, sd=None,
                percentiles={"25": 28.0, "50": 31.0, "75": 34.0})
    _norm(metric, sport=florbal, sex="F", mean=20.0, status=Status.PROPOSED)   # návrh se nepoužije
    # percentilová norma nezastíní z-skóre z obecnější normy s průměrem ± SD
    assert find_norm(metric, junior, need=NEED_SD) == general
    assert find_norm(metric, junior, need=NEED_PERCENTILES) == pct
    assert find_norm(metric, junior) == pct
    assert find_norm(metric, junior, norms=NormIndex(), need=NEED_SD) == general

    # norma s testem platí jen pro měření tím testem
    cmj = Protocol.objects.get(code="cmj")
    other_test = Protocol.objects.exclude(pk=cmj.pk).first()
    with_test = _norm(metric, sport=florbal, protocol=cmj, mean=33.0)
    assert find_norm(metric, adult, need=NEED_SD, protocol=cmj) == with_test
    assert find_norm(metric, adult, need=NEED_SD, protocol="cmj") == with_test
    assert find_norm(metric, adult, need=NEED_SD, protocol=other_test) == general
    assert find_norm(metric, adult, need=NEED_SD) == general
    assert "test CMJ" in with_test.scope_label or "test " in with_test.scope_label

    # norma pro věk se nepoužije, když věk neznáme
    juniors = _norm(metric, sport=florbal, age_min=15, age_max=19, mean=29.0)
    unknown = Subject.objects.create(organization=lab["org"], code="FTVS-0099", sport=florbal,
                                     sex="F")
    assert find_norm(metric, unknown, need=NEED_SD) == general
    assert find_norm(metric, junior, need=NEED_SD) == juniors

    # režim a rychlost musí sedět (izokinetika)
    slow = _norm(metric, mode="con", speed=60.0, mean=150.0, sd=20.0)
    assert find_norm(metric, adult, need=NEED_SD, mode="con", speed=60) == slow
    assert find_norm(metric, adult, need=NEED_SD, mode="con", speed=180) == general
    assert find_norm(metric, adult, need=NEED_SD) == general
    assert slow.scope_label == "koncentricky · 60 °/s"


def test_mdc_skupina_s_rezimem_a_rychlosti(lab):  # noqa: F811
    metric, florbal, adult = lab["metric"], lab["florbal"], lab["adult"]
    record = thresholds.activate(thresholds.propose(
        metric, "mdc", value=1.1, sport=florbal, mode="con", speed=60.0,
        source_kind="literatura", citation="izokinetika"))
    index = thresholds.ThresholdIndex()
    assert index.mdc_value(metric, adult, mode="con", speed=60) == 1.1
    assert index.mdc_value(metric, adult, mode="con", speed=180) == 3.0      # obecná
    assert index.mdc_value(metric, adult) == 3.0
    assert record.scope_label == "Florbal · koncentricky · 60 °/s"
    # formulář skupiny MDC: režim a rychlost z formuláře
    client = _client(lab["admin"])
    client.post(reverse("mdc_metric", args=[metric.pk]),
                {"akce": "pridat", "kind": "mdc", "sport": florbal.pk, "mode": "ecc",
                 "speed": "180", "value": "1,4", "source_kind": "studie", "citation": "FTVS",
                 "platna": "1"})
    saved = ChangeThreshold.objects.get(metric=metric, mode="ecc")
    assert (saved.speed, saved.status) == (180.0, ChangeThreshold.Status.ACTIVE)


def test_postaveni_v_percentilech(lab):  # noqa: F811
    from apps.reports.facts import _percentile_words

    metric = lab["metric"]
    norm = _norm(metric, mean=None, sd=None, percentiles={"10": 24.0, "50": 30.0, "90": 36.0})
    assert [norm.percentile_position(v)["text"] for v in (20, 24, 27, 40)] == [
        "pod P10", "P10", "P10–P50", "nad P90"]
    quartiles = _norm(metric, mean=None, sd=None,
                      percentiles={"25": 28.0, "50": 31.0, "75": 34.0})
    assert _percentile_words(quartiles, 35, metric) == "nad 75. percentilem (příznivě, nad P75)"
    assert _percentile_words(quartiles, 27, metric) == "pod 25. percentilem (nepříznivě, pod P25)"
    assert _percentile_words(quartiles, 30, metric).startswith("mezi 25. a 75. percentilem")
    assert _percentile_words(norm, 27, metric) == "v percentilech normy P10–P50"
    assert norm.values_text == "percentily P10 24, P50 30, P90 36"


# --- zpráva a podklady ---------------------------------------------------------------------------

def test_zprava_a_podklady_maji_normy_se_zdrojem(lab):  # noqa: F811
    from apps.reports import facts, results, services

    metric, florbal, junior = lab["metric"], lab["florbal"], lab["junior"]
    general = _norm(metric, mean=30.0, sd=4.0, sample_size=120,
                    source_citation="Obecná studie (2019). Normy výskoku. J Sports Sci.")
    pct = _norm(metric, sport=florbal, sex="F", mean=None, sd=None,
                percentiles={"25": 28.0, "50": 31.0, "75": 34.0})
    session = _two_days(junior, 30.0, 32.4)

    blocks = results.protocol_results(session)
    row = next(r for b in blocks for r in b["rows"] if r["metric"].code == "cmj_height")
    assert (row["norm"], row["norm_pct"]) == (general, pct)
    assert (row["norm_txt"], row["z_txt"], row["pct_txt"]) == ("30,0 ± 4,0", "+0,6", "P50–P75")
    sources = results.norm_sources(blocks)
    assert [s["norm"] for s in sources] == [general, pct]
    assert (row["norm_ref"], row["pct_ref"]) == (1, 2)
    html = render_to_string("reports/_norm_sources.html", {"norm_sources": sources})
    assert "Normy použité ve zprávě" in html and "obecná norma" in html
    assert "pro Florbal · ženy" in html and "(n = 120)" in html

    item = next(i for i in facts._key_metrics(session) if i["metrika"] == metric.name)
    assert (item["z_skore_vuci_norme"], item["norma_zdroj"]) == (0.6, "Obecná studie (2019)")
    assert "norma_plati_pro" not in item                    # obecná norma
    assert item["percentil_vuci_norme"] == "P50–P75"
    assert item["postaveni_v_percentilech"].startswith("mezi 25. a 75. percentilem")
    assert (item["percentily_plati_pro"], item["percentily_zdroj"]) == (
        "Florbal · ženy", "Novák J et al. (2021)")

    report = services.build_draft(session, user=lab["admin"])
    # krátká zpráva řekne srovnání větou, normy se zdrojem má podrobná
    assert "běžn" in services.render_html(report)
    text = services.render_html(podrobna(report))
    assert "Normy použité ve zprávě" in text and "Obecná studie (2019)" in text
    assert "30,0 ± 4,0<sup>1</sup>" in text and "P50–P75<sup>2</sup>" in text


# --- stránky a rozhodování -----------------------------------------------------------------------

def test_metodik_sportu_rozhoduje_o_normach_sveho_sportu(lab):  # noqa: F811
    metric, florbal = lab["metric"], lab["florbal"]
    eva = _sport_methodologist(lab, "eva", florbal)
    client = _client(eva)
    page = client.get(_url(metric)).content.decode()
    assert "Zatím nic." in page and "Přidat hodnoty" in page
    form = client.get(reverse("norm_new") + f"?ukazatel={metric.pk}").content.decode()
    assert f'<option value="{florbal.pk}" selected>' in form and "Hokej" not in form
    assert "všichni (jen jako návrh)" in form

    client.post(reverse("norm_new"), _form(metric, sport=florbal.pk, platna=1))
    own = Norm.objects.get(sport=florbal)
    assert own.status == Status.ACTIVE and own.decided_by == eva and own.proposed_by == eva
    row, = client.get(_url(metric)).context["rows"]
    assert row["head"] == "Florbal" and row["may_decide"]

    # obecnou normu jen navrhne; přijmout ji nemůže
    client.post(reverse("norm_new"), _form(metric, platna=1, mean=33))
    general = Norm.objects.get(sport=None)
    assert general.status == Status.PROPOSED
    response = client.post(_url(metric), {"akce": "prijmout", "zaznam": general.pk}, follow=True)
    assert "Tady jen navrhujete" in response.content.decode()
    # cizí sport nezadá
    response = client.post(reverse("norm_new"), _form(metric, sport=lab["hokej"].pk), follow=True)
    assert "Vyberte sport ze svého rozsahu" in response.content.decode()

    # o obecné normě rozhoduje metodik odpovědný za produkt – i bez nastavení sportů
    # (zápis do norem hlídá pohled, ne middleware); sport má v rozsahu jen hokej
    fp = User.objects.create(username="fp", first_name="Petr", last_name="Vzorový",
                             organization=lab["org"], role=Role.METHODOLOGIST)
    access.grant(fp, configured=True, all_families=False, families=[metric.family],
                 settings_sports=False, all_sports=False)
    fp.access.sports.set([lab["hokej"]])
    access.forget(fp)
    fp_client = _client(fp)
    page = fp_client.get(_url(metric)).content.decode()
    assert 'value="prijmout"' in page                       # o návrhu obecné normy rozhodne
    assert "Jen ke čtení, hodnoty mění Eva Metodická." in page      # o florbalu ne
    fp_client.post(_url(metric), {"akce": "prijmout", "zaznam": general.pk,
                                  "reason": "větší vzorek"})
    general.refresh_from_db()
    assert general.status == Status.ACTIVE and general.decided_by == fp
    # o normě florbalu nerozhoduje (florbal nemá v rozsahu účtu)
    response = fp_client.post(_url(metric), {"akce": "vyradit", "zaznam": own.pk,
                                             "reason": "x"}, follow=True)
    assert "Tady jen navrhujete" in response.content.decode()

    laborant = User.objects.create(username="lab", organization=lab["org"], role=Role.LAB)
    assert _client(laborant).get(_url(metric)).status_code == 200      # číst může
    assert _client(laborant).post(_url(metric), {"akce": "vyradit",
                                                 "zaznam": own.pk}).status_code == 403
    assert _client(laborant).get(reverse("norm_new")).status_code == 403


def test_navrh_prijeti_nahrazeni_a_historie(lab):  # noqa: F811
    metric, florbal, admin = lab["metric"], lab["florbal"], lab["admin"]
    client = _client(admin)
    current = _norm(metric, sport=florbal)
    client.post(reverse("norm_new"), _form(metric, sport=florbal.pk, mean=32))   # návrh
    proposal = Norm.objects.get(status=Status.PROPOSED)
    page = client.get(_url(metric)).content.decode()
    assert "Čeká na rozhodnutí" in page and "Teď platí 30 ± 4 cm, Novák J et al. (2021)." in page
    # přijetí bez odůvodnění nejde – pro skupinu už norma platí
    response = client.post(_url(metric), {"akce": "prijmout", "zaznam": proposal.pk}, follow=True)
    assert "napište, proč ji nahrazujete" in response.content.decode()
    client.post(_url(metric), {"akce": "prijmout", "zaznam": proposal.pk,
                               "reason": "novější studie"})
    current.refresh_from_db()
    proposal.refresh_from_db()
    assert current.status == Status.REPLACED and current.replaced_by == proposal
    assert proposal.status == Status.ACTIVE and proposal.reason == "novější studie"
    # odmítnutý návrh zůstane v historii
    client.post(reverse("norm_new"), _form(metric, sport=florbal.pk, mean=50))
    bad = Norm.objects.get(status=Status.PROPOSED)
    client.post(_url(metric), {"akce": "odmitnout", "zaznam": bad.pk, "reason": "jiná metoda"})
    bad.refresh_from_db()
    assert bad.status == Status.REJECTED
    history = client.get(_url(metric)).content.decode().split('id="historie"')[1]
    assert "novější studie" in history and "jiná metoda" in history and "odmítnutý návrh" in history


# --- návrh z literatury ----------------------------------------------------------------------------

ABSTRACT = ("Normative data were collected in 120 female floorball players aged 15-19 years. "
            "Countermovement jump height measured on a force plate was 31.2 ± 4.4 cm. "
            "The 25th, 50th and 75th percentiles were 28.1, 31.0 and 34.2 cm.")
CANDIDATE = {"pmid": "333", "title": "Normative jump height in youth floorball",
             "authors": "Novak A, Svoboda B", "journal": "J Sports Sci", "year": 2025,
             "doi": "10.1000/norm", "abstract": ABSTRACT,
             "url": "https://pubmed.ncbi.nlm.nih.gov/333/"}
MEAN = "Countermovement jump height measured on a force plate was 31.2 ± 4.4 cm."
PCT = "The 25th, 50th and 75th percentiles were 28.1, 31.0 and 34.2 cm."


@pytest.fixture
def pubmed(monkeypatch):
    monkeypatch.setattr(lookup, "search_pubmed", lambda term, retmax=8: ["333"])
    monkeypatch.setattr(lookup, "fetch_pubmed_many", lambda ids: [CANDIDATE] if ids else [])


def _finding(*values, study="normativni", method="stejna", n=120):
    return {"clanek": "A1", "populace": {"n": n, "vek": "15-19 years", "pohlavi": "F",
                                        "sport": "floorball", "uroven": ""},
            "metoda": "CMJ na silové plošině", "typ_studie": study,
            "hodnoty": [dict(zip(("druh", "hodnota", "jednotka", "veta"), v, strict=True))
                        for v in values],
            "sport_shoda": "stejny", "metoda_shoda": method, "shoda": "florbalistky",
            "vyhrady": ""}


def test_navrh_normy_z_literatury(lab, model, pubmed):  # noqa: F811
    metric, admin = lab["metric"], lab["admin"]
    model.replies = [json.dumps({"dotazy": ['"countermovement jump" AND normative']}),
                     json.dumps({"nalezy": [_finding(
                         ("PRUMER", 31.2, "cm", MEAN), ("SD", 4.4, "cm", MEAN),
                         ("P25", 28.1, "cm", PCT), ("P50", 31.0, "cm", PCT),
                         ("P75", 34.2, "cm", PCT))]}, ensure_ascii=False)]
    client = _client(admin)
    response = client.post(_url(metric), {"akce": "navrh_ai", "sport": lab["florbal"].pk,
                                          "sex": "F", "age_min": "15", "age_max": "19"},
                           follow=True)
    assert "1 návrh" in response.content.decode()
    proposal = Norm.objects.get(metric=metric, status=Status.PROPOSED)
    assert (proposal.mean, proposal.sd, proposal.sample_size) == (31.2, 4.4, 120)
    assert proposal.percentiles == {"25": 28.1, "50": 31.0, "75": 34.2}
    assert proposal.scope_label == "Florbal · ženy · 15–19 let"
    assert proposal.source_doi == "10.1000/norm"
    assert proposal.source_citation.startswith("Novak A et al. (2025)")
    assert "normativní studie" in proposal.detail and MEAN in proposal.detail
    assert proposal.ai["shoda"][-2:] == ["stejná metoda", "normativní studie"]
    search = ThresholdSearch.objects.get()
    assert (search.kind, search.status, search.found) == ("nor", "hotovo", 1)
    sent = json.dumps([r["body"] for r in model.requests], ensure_ascii=False)
    assert "Florbal" in sent and lab["junior"].code not in sent

    # přijetí: platí a článek je v knihovně jako navržený, k ověření
    client.post(_url(metric), {"akce": "prijmout", "zaznam": proposal.pk})
    proposal.refresh_from_db()
    assert proposal.status == Status.ACTIVE
    article = Article.objects.get(pmid="333")
    assert article.status == Article.Status.SUGGESTED and proposal.article == article
    assert find_norm(metric, lab["junior"], need=NEED_SD) == proposal


def test_vymyslene_cislo_ani_chyba_prumeru_neprojdou(lab, model, pubmed):  # noqa: F811
    model.replies = [json.dumps({"dotazy": ["cmj normative"]}), json.dumps({"nalezy": [
        _finding(("PRUMER", 33.0, "cm", MEAN), ("SD", 4.4, "cm", MEAN)),     # číslo ve větě není
        _finding(("PRUMER", 31.2, "cm", "Jump height was 31.2 cm.")),        # věta v abstraktu není
        _finding(("PRUMER", 31.2, "cm", MEAN)),                              # průměr bez SD
    ]})]
    search = norm_ai.start(lab["metric"], scope={"sport": lab["florbal"]})
    assert search.found == 0 and "nenašel hodnoty" in search.note
    assert not Norm.objects.filter(status=Status.PROPOSED).exists()
    computed, issues = norm_ai.verify(_finding(("PRUMER", 31.2, "mm", MEAN),
                                               ("SD", 4.4, "mm", MEAN)),
                                      {"A1": CANDIDATE}, lab["metric"])
    assert (computed["mean"], computed["sd"]) == (3.12, 0.44)                # mm → cm
    score, words, warnings = norm_ai.match(_finding(study="popis_vzorku", method="jina", n=12),
                                           {"sport": lab["florbal"]})
    assert "jiná metoda" in words and any("Malý vzorek" in w for w in warnings)
    assert any("popis vzorku" in w for w in warnings)


# --- přenos katalogu -------------------------------------------------------------------------------

def test_prenos_norem_s_historii_a_jednou_platnou(lab):  # noqa: F811
    from apps.catalog.transfer import export_catalog, import_catalog

    metric, florbal = lab["metric"], lab["florbal"]
    old = _norm(metric, sport=florbal, mean=29.0, decided_by_name="Eva Metodická")
    new = _norm(metric, sport=florbal, protocol=Protocol.objects.get(code="cmj"),
                status=Status.PROPOSED)
    new.status, new.reason = Status.ACTIVE, "novější"
    new.save()
    old.status, old.replaced_by = Status.REPLACED, new
    old.save()
    data = json.loads(json.dumps(export_catalog(), default=str))
    items = {item["uid"]: item for item in data["normy"]}
    assert items[str(old.uid)]["nahrazena"] == str(new.uid)
    assert items[str(new.uid)]["test"] == "cmj" and items[str(new.uid)]["status"] == "platna"
    # kdo rozhodl, jen celým jménem – přihlašovací jména v souboru nejsou
    assert items[str(old.uid)]["decided_by_name"] == "Eva Metodická"
    assert not any(key in items[str(old.uid)] for key in ("decided_by", "proposed_by"))

    Norm.objects.all().delete()
    local = _norm(metric, sport=florbal, protocol=Protocol.objects.get(code="cmj"), mean=40.0)
    import_catalog(data)
    old_i, new_i = Norm.objects.get(uid=old.uid), Norm.objects.get(uid=new.uid)
    assert old_i.status == Status.REPLACED and old_i.replaced_by == new_i
    assert new_i.status == Status.ACTIVE and new_i.protocol.code == "cmj"
    local.refresh_from_db()                    # platná norma téže skupiny ze souboru vyhrává
    assert local.status == Status.REPLACED and local.replaced_by == new_i

    # starší soubor bez uid: norma podle skupiny, jako platná
    Norm.objects.all().delete()
    legacy = {key: value for key, value in items[str(new.uid)].items()
              if key not in ("uid", "status", "nahrazena", "test")}
    import_catalog({**data, "normy": [legacy]})
    imported = Norm.objects.get()
    assert imported.status == Status.ACTIVE and imported.sport == florbal
