"""
Tenis – sborník TS1: soubor katalog/clanky/tenis-1.json je úplný (údaje,
abstrakty, kódy katalogu) a nacist_clanky z něj založí navržené články
připojené ke sportu Tenis, k ukazatelům a testům – jen jednou a jen u nových
článků (vazby existujícího článku nemění).
"""

import json
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command

from apps.catalog.models import MetricDef, Protocol
from apps.core.models import Organization
from apps.evidence.management.commands.nacist_clanky import load_file
from apps.evidence.models import Article, EvidenceLevel
from apps.subjects.models import Sport

SOUBOR = Path(settings.BASE_DIR) / "katalog" / "clanky" / "tenis-1.json"


def _data():
    return json.loads(SOUBOR.read_text(encoding="utf-8"))


def test_soubor_je_uplny(db):
    call_command("seed_catalog", verbosity=0)
    data = _data()
    assert data["format"] == "clanky/1"
    clanky = data["clanky"]
    assert len(clanky) == 20
    dois = [a["doi"].lower() for a in clanky if a["doi"]]
    assert len(dois) == len(set(dois))
    assert sum(1 for a in clanky if a["pmid"]) == 13
    levels = set(EvidenceLevel.values) | {""}
    metrics = set(MetricDef.objects.values_list("code", flat=True))
    protocols = set(Protocol.objects.values_list("code", flat=True))
    for a in clanky:
        assert a["title"] and a["authors"] and a["journal"] and a["year"], a["title"]
        assert len(a["abstract"]) > 400, a["title"]
        assert a["evidence_level"] in levels, a["title"]
        assert a["tags"][0] == "tenis" and a["sporty"] == ["Tenis"], a["title"]
        assert "TS1" in a["curator_note"], a["title"]
        assert set(a["metriky"]) <= metrics and set(a["testy"]) <= protocols, a["title"]
        assert a["population_sex"] in ("", "F", "M", "B")
        assert a["url"] or not (a["doi"] or a["pmid"]), a["title"]
    # práce mimo PubMed mají údaje z PDF, ne z odhadu (žádné vymyšlené DOI)
    mimo = [a for a in clanky if not a["pmid"]]
    assert {a["journal"] for a in mimo} >= {"Isokinetics and Exercise Science",
                                           "Journal of Applied Biomechanics"}
    assert all("v PubMedu není" in a["curator_note"] for a in mimo)


def test_nacteni_pripoji_tenis_ukazatele_a_testy(db):
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    tenis = Sport.objects.create(organization=org, code="tenis", name="Tenis")
    # článek, který už v knihovně je (kurátor ho upravil) – vazby se mu nemění
    mine = Article.objects.create(title="Biomechanics and tennis", year=2006,
                                  doi="10.1136/bjsm.2005.023150", status=Article.Status.APPROVED,
                                  key_finding="Kurátorovo shrnutí.")
    counts = load_file(_data())
    assert counts["nove"] == 19 and counts["existujici"] == 1 and counts["temata"] > 40
    age = Article.objects.get(pmid="12801211")            # Ellenbecker & Roetert 2003
    assert age.status == Article.Status.SUGGESTED and list(age.sports.all()) == [tenis]
    assert {m.code for m in age.metrics.all()} == {"shoulder_ir_torque", "shoulder_er_torque",
                                                   "ir_er_ratio"}
    assert {p.code for p in age.protocols.all()} == {"iso_shoulder"}
    assert (age.sample_size, age.population_age_min, age.population_age_max) == (147, 12, 21)
    serve = Article.objects.get(pmid="29324575")          # Hayes et al. 2021
    assert {m.code for m in serve.metrics.all()} == {"serve_speed", "imtp_peak_force",
                                                     "cmj_height"}
    mine.refresh_from_db()
    assert mine.key_finding == "Kurátorovo shrnutí." and not mine.sports.exists()
    assert mine.status == Article.Status.APPROVED
    # podruhé nic nového
    before = Article.objects.count()
    again = load_file(_data())
    assert again["nove"] == 0 and again["existujici"] == 20
    assert Article.objects.count() == before


def test_bez_sportu_v_aplikaci_zustane_tenis_v_textu(db):
    counts = load_file({"format": "clanky/1", "clanky": [dict(
        _data()["clanky"][0], metriky=["neexistuje"], testy=[])]})
    article = Article.objects.get()
    assert counts["nove"] == 1 and counts["temata"] == 0
    assert article.population_sport == "Tenis" and not article.metrics.exists()


@pytest.mark.parametrize("key", ["sporty", "metriky", "testy"])
def test_vazby_jsou_nepovinne(db, key):
    item = {k: v for k, v in _data()["clanky"][1].items() if k != key}
    assert load_file({"format": "clanky/1", "clanky": [item]})["nove"] == 1
