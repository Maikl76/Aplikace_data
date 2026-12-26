"""
Klíčový výsledek ve zprávě větami a víc srovnání najednou (docs/metodika.md, docs/postaveni.md).

- zpráva u výsledku řekne: co číslo znamená, jak vychází proti všem zvoleným srovnáním (hodnoty
  z článku, vlastní hodnoty laboratoře, naši klienti) a jestli je změna skutečná;
- o postavení rozhoduje první v pořadí: naši klienti, pak nejkonkrétnější norma;
- metodik může naše klienty u výsledku vypnout; klienti bez sportu mají vlastní skupinu;
- lékař popis pro klienta nedostane; větu jde ve zprávě upravit;
- shrnutí výskoku bez určené chyby měření netvrdí, že se výsledek nezměnil;
- nová pole (naši klienti, bez upozornění, vlastní hodnoty, rozhodnutí o nálezech) se
  přenášejí s katalogem.
Smyšlená data.
"""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.analytics import reference
from apps.analytics.services import NormIndex, find_norm
from apps.catalog import norms, transfer
from apps.catalog.models import MetricDef, Norm
from apps.core.models import Organization
from apps.evidence.models import Article
from apps.reports import facts as report_facts
from apps.reports import narrative, results, sentences
from apps.reports import services as report_services
from apps.reports.models import Audience
from apps.subjects.models import Subject
from tests.test_metodika_vysledek import VETA, _article, _client, _measure, lab  # noqa: F401
from tests.zpravy import podrobna

TODAY = timezone.localdate()


def _norm(lab, **values):  # noqa: F811
    data = {"sex": "F", "age_min": 18, "age_max": 30, "mean": 31.2, "sd": 4.4,
            "source_citation": "Novák J (2021). Jump height reference values.", **values}
    norm = norms.propose(lab["height"], user=lab["admin"], organization=lab["org"], **data)
    return norms.activate(norm, user=lab["admin"], reason="test")


def _woman(lab, code="FTVS-1000", **values):  # noqa: F811
    return Subject.objects.create(organization=lab["org"], code=code, sex="F",
                                  birth_year=TODAY.year - 24, **values)


def _group(lab, n=9, **values):  # noqa: F811
    """Devět žen 24 let s výskokem 24, 25, … 32 cm (dost lidí na vlastní srovnání)."""
    Organization.objects.update(reference_source="vsichni", reference_min_subjects=8)
    for i in range(n):
        _measure(lab, _woman(lab, f"FTVS-{i:04d}", **values), TODAY - timedelta(days=60), 24.0 + i)


def _row(session, **extra):
    index = NormIndex(own_data=Organization.objects.get(short_name="ftvs"))
    block = results.protocol_results(session, norms=index, **extra)[0]
    return next(r for r in block["rows"] if r["metric"].code == "cmj_height")


# --- víc srovnání -----------------------------------------------------------------------------------

def test_vsechna_zvolena_srovnani_vedle_sebe(lab):  # noqa: F811
    _norm(lab)
    _norm(lab, lab_value=True, mean=29.0, sd=3.0, source_citation="Vlastní hodnoty laboratoře")
    # vlastní hodnoty laboratoře normu z článku pro tutéž skupinu nenahradí, platí obě
    assert Norm.objects.filter(status=Norm.Status.ACTIVE).count() == 2
    _group(lab)
    session = _measure(lab, _woman(lab), TODAY, 33.0)
    row = _row(session)
    assert [c["kind"] for c in row["comparisons"]] == [results.OWN, results.NORM, results.LAB]
    assert row["own"] is not None and row["norm"].mean in (31.2, 29.0)
    own, *against = sentences.comparisons(row)
    assert own.startswith("Mezi našimi klienty nad běžným rozmezím (bez sportu, ženy")
    assert against == [
        "V běžném rozmezí pro ženy 18–30 let (28,2–34,2 cm).",
        "Podle hodnot naší laboratoře nad běžným rozmezím pro ženy 18–30 let (27,0–31,0 cm)."]

    # metodik naše klienty u výsledku vypne → zbydou normy a rozhoduje norma
    MetricDef.objects.filter(pk=lab["height"].pk).update(own_data=False)
    row = _row(session)
    assert row["own"] is None and [c["kind"] for c in row["comparisons"]] == ["norma", "laborator"]
    assert row["norm"].mean == 31.2                    # rozhoduje první zobrazené srovnání
    # konkrétnější vlastní hodnoty (jen pro tenis) jdou u tenistky dopředu a rozhodují ony
    _norm(lab, lab_value=True, sport=lab["tenis"], mean=35.0, sd=2.0,
          source_citation="Vlastní hodnoty laboratoře, tenistky")
    player = _measure(lab, _woman(lab, "T-1", sport=lab["tenis"]), TODAY, 33.0)
    row = _row(player)
    assert [c["kind"] for c in row["comparisons"]] == ["laborator", "norma"]
    assert row["norm"].mean == 35.0
    assert sentences.comparisons(row)[0] == ("Podle hodnot naší laboratoře pod běžným rozmezím "
                                             "pro ženy 18–30 let, Tenis (33,7–36,3 cm).")


def test_norma_podle_druhu_a_nejkonkretnejsi(lab):  # noqa: F811
    general, tennis = _norm(lab), _norm(lab, sport=lab["tenis"], mean=35.0)
    own = _norm(lab, lab_value=True, mean=29.0, source_citation="Vlastní hodnoty laboratoře")
    woman, player = _woman(lab), _woman(lab, "T-1", sport=lab["tenis"])
    metric, index = lab["height"], NormIndex()
    assert find_norm(metric, player, norms=index, lab=False) == tennis
    assert find_norm(metric, woman, norms=index, lab=False) == general
    assert find_norm(metric, woman, norms=index, lab=True) == own
    # nová norma z literatury nahradí jen normu z literatury
    newer = _norm(lab, mean=32.0, source_citation="Smith A (2023). New reference values.")
    general.refresh_from_db()
    own.refresh_from_db()
    assert general.status == Norm.Status.REPLACED and general.replaced_by == newer
    assert own.status == Norm.Status.ACTIVE
    # stejně konkrétní: rozhoduje literatura, ať vznikla dřív, nebo později
    index = NormIndex()
    assert find_norm(metric, woman, norms=index) == newer
    lab_new = _norm(lab, lab_value=True, mean=28.0, source_citation="Nové vlastní hodnoty lab.")
    assert find_norm(metric, woman, norms=NormIndex()) == newer and lab_new.pk > newer.pk


def test_klient_bez_sportu_ma_vlastni_skupinu(lab):  # noqa: F811
    _group(lab)
    org, metric = Organization.objects.get(short_name="ftvs"), lab["height"]
    index = reference.ReferenceIndex(org)
    band = index.band_for(_woman(lab), metric, {"side": "", "mode": "", "speed": None,
                                                "segment": ""}, day=TODAY)
    assert band.n == 9 and band.group_text.startswith("bez sportu · ženy")
    # hráčka tenisu se s klienty bez sportu nesrovnává
    assert index.band_for(_woman(lab, "T-1", sport=lab["tenis"]), metric,
                          {"side": "", "mode": "", "speed": None, "segment": ""}, day=TODAY) is None
    largest = index.largest(metric)
    assert largest["n"] == 9 and largest["sport_id"] is None and largest["sex"] == "F"
    # stránka jednoho výsledku nečte měření ostatních
    only = reference.ReferenceIndex(org, only=[lab["power"].pk])
    assert only.largest(metric) is None
    page = _client(lab["admin"]).get("/nastaveni/reference/").content.decode()
    assert "bez sportu" in page


# --- zpráva ---------------------------------------------------------------------------------------------

def _report(session, lab, audience=Audience.ATHLETE):  # noqa: F811
    report = report_services.build_draft(session, user=lab["laborant"], audience=audience)
    return report, report_services.render_html(report)


def test_zprava_rekne_ctyri_vety(lab):  # noqa: F811
    MetricDef.objects.filter(pk=lab["height"].pk).update(athlete_text=VETA, mdc=2.6)
    _norm(lab)
    _norm(lab, lab_value=True, mean=29.0, sd=3.0, source_citation="Vlastní hodnoty laboratoře")
    woman = _woman(lab)
    _measure(lab, woman, TODAY - timedelta(days=90), 33.0)
    session = _measure(lab, woman, TODAY, 29.5)
    report, html = _report(session, lab)
    # krátká zpráva: karta výsledku s týmiž větami; podrobná je má nad tabulkou testu
    card = " ".join(html.split("Co jsme naměřili</h2>")[1].split())
    assert "29,5 <span>cm</span>" in card and f"<p><span>{VETA}</span></p>" in card
    assert "V běžném rozmezí pro ženy 18–30 let (28,2–34,2 cm)." in card
    assert "Proti minulému měření skutečné zhoršení o 3,5 cm" in card
    text = " ".join(report_services.render_html(podrobna(report)).replace(
        "<span>", "").replace("</span>", "").split())
    assert f"Výška výskoku: 29,5 cm.</strong> {VETA}" in text
    assert "V běžném rozmezí pro ženy 18–30 let (28,2–34,2 cm)." in text
    assert "Podle hodnot naší laboratoře v běžném rozmezí pro ženy 18–30 let (27,0–31,0 cm)." \
        in text
    assert "Proti minulému měření skutečné zhoršení o 3,5 cm (víc než chyba měření 2,6 cm)." \
        in text
    assert "Běžné rozmezí = prostřední polovina srovnávací skupiny (25.–75. percentil)." in text
    assert "<th>Sport</th>" not in text                    # klientka bez sportu, žádný „—“
    # oba zdroje jsou pod tabulkou
    assert "Jump height reference values" in text and "Vlastní hodnoty laboratoře" in text
    # lékař: bez laického popisu, srovnání a změna zůstávají
    _, doctor = _report(session, lab, Audience.CLINICIAN)
    assert VETA not in doctor and "skutečné zhoršení o 3,5 cm" in doctor
    # číslům ve větách věří i kontrola souhrnu
    facts = report_facts.build(session, [], [])
    assert narrative.verify_numbers(narrative.compose(session, [], [], facts), [], facts) == []


def test_zmena_bez_chyby_mereni_se_neposoudi(lab):  # noqa: F811
    woman = _woman(lab)
    _measure(lab, woman, TODAY - timedelta(days=90), 33.0)
    session = _measure(lab, woman, TODAY, 29.5)
    row = _row(session)
    assert sentences.change(row) == ("Proti minulému měření o 3,5 cm méně. Jestli je to skutečná "
                                     "změna, zatím nejde říct.")
    # první měření a stejná hodnota
    first = _measure(lab, _woman(lab, "N-1"), TODAY, 30.0)
    assert sentences.change(_row(first)) == "První měření, změna bude vidět příště."
    MetricDef.objects.filter(pk=lab["height"].pk).update(mdc=2.6)
    same = _measure(lab, woman, TODAY + timedelta(days=1), 29.5)
    assert sentences.change(_row(same)) == "Stejně jako minule."
    noise = _measure(lab, woman, TODAY + timedelta(days=2), 30.5)
    assert sentences.change(_row(noise)) == (
        "Proti minulému měření bez skutečné změny (rozdíl 1,0 cm je menší než chyba měření "
        "2,6 cm).")


def test_vypnute_mdc_jen_o_kolik(lab):  # noqa: F811
    MetricDef.objects.filter(pk=lab["height"].pk).update(mdc=2.6)
    Organization.objects.update(show_mdc=False)
    woman = _woman(lab)
    _measure(lab, woman, TODAY - timedelta(days=90), 33.0)
    session = _measure(lab, Subject.objects.get(pk=woman.pk), TODAY, 29.5)
    text = sentences.change(_row(session))
    assert text == "Proti minulému měření o 3,5 cm méně."


@pytest.mark.parametrize("direction, value, where", [
    ("lower", 20.0, "Lepší než běžné rozmezí"), ("lower", 40.0, "Horší než běžné rozmezí"),
    ("context", 20.0, "Pod běžným rozmezím"), ("higher", 40.0, "Nad běžným rozmezím")])
def test_slova_podle_smeru_ukazatele(lab, direction, value, where):  # noqa: F811
    MetricDef.objects.filter(pk=lab["height"].pk).update(direction=direction)
    _norm(lab)
    row = _row(_measure(lab, _woman(lab), TODAY, value))
    assert sentences.comparisons(row)[0].startswith(where + " pro ženy 18–30 let")


def test_shrnuti_vyskoku_bez_mdc_netvrdi_ze_se_nezmenil():
    """Dřív zpráva napsala „prokazatelně se nezměnil“, i když chyba měření určená nebyla."""
    metric = MetricDef(code="cmj_height", name="Výška výskoku (CMJ)", unit="cm", decimals=1)
    row = {"metric": metric, "verdict_kind": "unknown", "verdict": "nelze posoudit",
           "delta_txt": "−3,5"}
    groups = {"vysledek": [row], "pricina": [], "strategie": []}
    text = results.ods_interpretation(groups)
    assert "nezměnil" not in text
    assert text == ("Proti minulému měření: výška výskoku o 3,5 cm míň. Jestli je to skutečná "
                    "změna, zatím nejde říct – není určená chyba měření.")
    row["verdict_kind"] = "noise"
    assert "prokazatelně nezměnil" in results.ods_interpretation(groups)
    # o hnacích ukazatelích se mluví, jen když se měřily
    row["verdict_kind"] = "worse"
    assert results.ods_interpretation(groups) == "Skutečná změna výsledku (výška výskoku)."
    groups["pricina"] = [{**row, "verdict_kind": "noise"}]
    assert "U hnacích a strategických ukazatelů" in results.ods_interpretation(groups)


# --- přenos katalogu -------------------------------------------------------------------------------------

def test_nova_pole_v_prenosu_katalogu(lab):  # noqa: F811
    metric = lab["height"]
    MetricDef.objects.filter(pk=metric.pk).update(own_data=False, no_alert=True)
    _norm(lab, lab_value=True, source_citation="Vlastní hodnoty laboratoře: měření 2019–2024")
    decisions = {"rozhodnuti": {"ref-1": {"stav": "nepouzito", "kdo": "Eva Metodička",
                                          "kdy": "2026-03-01T10:00:00+00:00"}},
                 "vlastni": [], "hotovo": {"kdo": "Eva Metodička",
                                           "kdy": "2026-03-01T10:00:00+00:00"}}
    article = _article(doi="10.1/abc", nalezy=decisions)
    data = transfer.export_catalog()
    assert "eva" not in str(data).lower().replace("eva metodička", "")       # bez loginů
    MetricDef.objects.filter(pk=metric.pk).update(own_data=None, no_alert=False)
    Norm.objects.all().delete()
    Article.objects.filter(pk=article.pk).update(nalezy=None)
    transfer.import_catalog(data)
    metric.refresh_from_db()
    article.refresh_from_db()
    assert metric.own_data is False and metric.no_alert
    assert Norm.objects.get().lab_value and article.nalezy == decisions
    # podruhé už beze změny
    counts = transfer.import_catalog(data)
    assert counts["normy"]["zmenene"] == counts["ukazatele" if "ukazatele" in counts else
                                               "metriky"]["zmenene"] == 0


def test_starsi_soubor_bez_novych_poli_nic_nezmeni(lab):  # noqa: F811
    metric = lab["height"]
    MetricDef.objects.filter(pk=metric.pk).update(own_data=False, no_alert=True)
    data = transfer.export_catalog()
    for item in data["metriky"]:
        item.pop("own_data", None)
        item.pop("no_alert", None)
    transfer.import_catalog(data)
    metric.refresh_from_db()
    assert metric.own_data is False and metric.no_alert
