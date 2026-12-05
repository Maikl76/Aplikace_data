"""
MDC a SWC pro skupiny sportovců.

- pro sportovce platí nejkonkrétnější platná hodnota, která na něj sedí
  (sport, pohlaví, věk v den měření, úroveň, strana, test); jinak obecná
  hodnota ukazatele – stejně jako u norem;
- pro jednu skupinu platí jen jedna hodnota; nahrazení a vyřazení chce
  odůvodnění a staré hodnoty zůstávají v historii;
- obecná hodnota se zrcadlí do ukazatele (MetricDef), který čte zbytek aplikace;
- návrh nic nemění, dokud ho nepřijme odpovědný metodik nebo správce.
"""

from datetime import date

import pytest
from django.core.management import call_command

from apps.catalog import thresholds
from apps.catalog.models import ChangeThreshold, MetricDef, Protocol
from apps.core import access
from apps.core.models import Organization, Role, User
from apps.subjects.models import Sport, Subject

Status = ChangeThreshold.Status
DAY = date(2026, 10, 1)


@pytest.fixture
def lab(db):
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    florbal = Sport.objects.create(organization=org, code="florbal", name="Florbal")
    hokej = Sport.objects.create(organization=org, code="hokej", name="Hokej")
    metric = MetricDef.objects.get(code="cmj_height")
    metric.mdc, metric.mdc_source = 3.0, "obecná literatura"
    metric.save()
    junior = Subject.objects.create(organization=org, code="FTVS-0001", sport=florbal, sex="F",
                                    birth_year=2009, level=Subject.Level.NATIONAL)
    adult = Subject.objects.create(organization=org, code="FTVS-0002", sport=florbal, sex="M",
                                   birth_year=1995)
    hokejista = Subject.objects.create(organization=org, code="FTVS-0003", sport=hokej, sex="M",
                                       birth_year=2000)
    admin = User.objects.create(username="spravce", organization=org, role=Role.ADMIN)
    return {"org": org, "florbal": florbal, "hokej": hokej, "metric": metric, "junior": junior,
            "adult": adult, "hokejista": hokejista, "admin": admin}


def _group(metric, value, user=None, **scope):
    record = thresholds.propose(metric, "mdc", value=value, user=user,
                                source_kind=ChangeThreshold.SourceKind.LITERATURE,
                                citation=f"studie {value}", **scope)
    return thresholds.activate(record, user=user)


def test_nejkonkretnejsi_hodnota_ktera_sedi(lab):
    metric, florbal = lab["metric"], lab["florbal"]
    _group(metric, 2.5, sport=florbal)
    _group(metric, 2.0, sport=florbal, sex="F", age_min=15, age_max=19)
    _group(metric, 1.0, sport=florbal, level=Subject.Level.INTERNATIONAL)   # úroveň nesedí
    index = thresholds.ThresholdIndex()

    junior = index.mdc(metric, lab["junior"], day=DAY)                  # 17 let, žena
    assert (junior.value, junior.scope) == (2.0, "Florbal · ženy · 15–19 let")
    assert junior.source == "studie 2.0" and junior.label == junior.scope
    assert index.mdc(metric, lab["adult"], day=DAY).value == 2.5        # florbal, dospělý
    general = index.mdc(metric, lab["hokejista"], day=DAY)
    assert (general.value, general.is_general, general.label) == (3.0, True, "")
    assert general.source == "obecná literatura"
    assert index.mdc(metric, None).value == 3.0                         # bez sportovce obecná
    # věk se bere v den měření: v 19 letech do skupiny 15–19 ještě patří, ve 20 už ne
    assert index.mdc(metric, lab["junior"], day=date(2028, 10, 1)).value == 2.0
    assert index.mdc(metric, lab["junior"], day=date(2029, 10, 1)).value == 2.5


def test_strana_a_test(lab):
    metric, florbal = lab["metric"], lab["florbal"]
    cmj = Protocol.objects.get(code="cmj")
    _group(metric, 2.2, sport=florbal, side="L")
    _group(metric, 1.8, sport=florbal, protocol=cmj)
    index = thresholds.ThresholdIndex()
    adult = lab["adult"]
    assert index.mdc_value(metric, adult, side="L") == 2.2
    assert index.mdc_value(metric, adult, side="R") == 3.0            # pravá: jen obecná
    assert index.mdc_value(metric, adult, side="", protocol="cmj") == 1.8
    assert index.mdc_value(metric, adult, protocol=cmj) == 1.8
    assert index.mdc_value(metric, adult, protocol="jiny_test") == 3.0  # jiný test: obecná
    assert index.mdc_value(metric, adult) == 3.0                      # test neznámý: obecná


def test_jedna_platna_hodnota_pro_skupinu_a_historie(lab):
    metric, florbal, admin = lab["metric"], lab["florbal"], lab["admin"]
    first = _group(metric, 2.5, admin, sport=florbal)
    second = thresholds.propose(metric, "mdc", value=2.1, sport=florbal,
                                source_kind=ChangeThreshold.SourceKind.OWN_STUDY,
                                citation="vlastní studie 2026", sample_size=24)
    assert thresholds.ThresholdIndex().mdc_value(metric, lab["adult"]) == 2.5   # návrh nic nemění
    with pytest.raises(thresholds.ThresholdError, match="napište, proč"):
        thresholds.activate(second, user=admin)
    thresholds.activate(second, user=admin, reason="vlastní studie na našich florbalistech")
    first.refresh_from_db()
    assert (first.status, first.replaced_by_id) == (Status.REPLACED, second.pk)
    # jméno do katalogu jen celé (přihlašovací se nepřenáší); k zobrazení účet
    assert second.decided_by_name == "" and second.decider_label == "spravce"
    assert second.decided_at is not None
    assert second.source_label == "vlastní studie 2026 (n = 24)"
    assert thresholds.ThresholdIndex().mdc_value(metric, lab["adult"]) == 2.1

    with pytest.raises(thresholds.ThresholdError, match="proč"):
        thresholds.retire(second, user=admin)
    thresholds.retire(second, user=admin, reason="studie měla chybu v protokolu")
    assert thresholds.ThresholdIndex().mdc_value(metric, lab["adult"]) == 3.0   # zpět obecná
    assert ChangeThreshold.objects.filter(metric=metric, sport=florbal).count() == 2


def test_obecna_hodnota_se_zrcadli_do_ukazatele(lab):
    metric, admin = lab["metric"], lab["admin"]
    # hodnota zadaná dřív bez záznamu (administrace) se při nahrazení uloží do historie
    record = thresholds.propose(metric, "mdc", value=2.4, typical_error=0.9, mdc_level=95,
                                source_kind=ChangeThreshold.SourceKind.LITERATURE,
                                citation="Novák 2024", doi="10.1/abc")
    with pytest.raises(thresholds.ThresholdError):
        thresholds.activate(record, user=admin)
    thresholds.activate(record, user=admin, reason="novější studie s větším vzorkem")
    metric.refresh_from_db()
    assert (metric.mdc, metric.typical_error) == (2.4, 0.9)
    assert metric.mdc_source == "Novák 2024, DOI 10.1/abc"
    earlier = ChangeThreshold.objects.get(metric=metric, status=Status.REPLACED)
    assert (earlier.value, earlier.citation, earlier.source_kind) == (3.0, "obecná literatura",
                                                                     "drive")
    thresholds.retire(record, user=admin, reason="nespolehlivé")
    metric.refresh_from_db()
    assert metric.mdc is None and metric.mdc_source == ""
    assert not thresholds.has_any(metric)
    _group(metric, 2.0, sport=lab["florbal"])
    assert thresholds.has_any(metric)                      # aspoň pro jednu skupinu


def test_set_value_nezdvoji_stejnou_hodnotu(lab):
    metric = lab["metric"]
    src = ChangeThreshold.SourceKind.OWN_DATA
    a = thresholds.set_value(metric, "swc", 1.1, source_kind=src, sport=lab["florbal"])
    b = thresholds.set_value(metric, "swc", 1.1, source_kind=src, sport=lab["florbal"])
    assert a.pk == b.pk
    c = thresholds.set_value(metric, "swc", 1.3, source_kind=src, sport=lab["florbal"])
    a.refresh_from_db()
    assert a.status == Status.REPLACED and c.status == Status.ACTIVE
    assert "nová hodnota" in c.reason
    assert thresholds.ThresholdIndex().swc(metric, lab["adult"]).value == 1.3
    assert thresholds.ThresholdIndex().swc(metric, lab["hokejista"]) is None


def test_kdo_rozhoduje_a_kdo_navrhuje(lab):
    org, metric = lab["org"], lab["metric"]                      # cmj_height = force plate
    sila = User.objects.create(username="sila", organization=org, role=Role.METHODOLOGIST)
    access.grant(sila, configured=True, all_families=False, families=["force_plate"])
    spiro = User.objects.create(username="spiro", organization=org, role=Role.METHODOLOGIST)
    access.grant(spiro, configured=True, all_families=False, families=["spiro"])
    laborant = User.objects.create(username="lab", organization=org, role=Role.LAB)
    assert thresholds.may_decide(lab["admin"], metric) and thresholds.may_decide(sila, metric)
    assert not thresholds.may_decide(spiro, metric) and thresholds.may_propose(spiro)
    assert not thresholds.may_propose(laborant)


# --- skupinová MDC ve výstupech --------------------------------------------------------------

def _two_days(subject, before, after):
    from tests.test_tym import zmer

    zmer(subject, date(2026, 3, 1), "cmj_height", [before, before])
    zmer(subject, date(2026, 9, 1), "cmj_height", [after, after])
    from apps.measurements.models import TestSession

    return TestSession.objects.get(subject=subject, date=date(2026, 9, 1))


def test_skupinova_mdc_ve_zprave_podkladech_pravidlech_a_cilech(lab):
    from apps.reports import facts, results
    from apps.rules import engine
    from apps.subjects import goals as goals_module
    from apps.subjects.models import Goal

    metric = lab["metric"]                                    # obecná MDC 3,0 cm
    _group(metric, 2.0, sport=lab["florbal"])                 # florbal 2,0 cm
    florbal = _two_days(lab["junior"], 30.0, 32.4)            # +2,4 cm
    hokej = _two_days(lab["hokejista"], 30.0, 32.4)

    def verdict(session):
        rows = [r for b in results.protocol_results(session) for r in b["rows"]
                if r["metric"].code == "cmj_height"]
        return rows[0]["verdict"], rows[0]["mdc"]

    text, mdc = verdict(florbal)
    assert text == "zlepšení" and (mdc.value, mdc.label) == (2.0, "Florbal")
    text, mdc = verdict(hokej)
    assert text == "v pásmu chyby měření" and mdc.is_general

    item = next(i for i in facts._key_metrics(florbal) if i["metrika"] == metric.name)
    assert (item["mdc"], item["mdc_plati_pro"]) == (2.0, "Florbal")
    assert "přesahující chybu měření" in item["zmena_posouzeni"]
    item = next(i for i in facts._key_metrics(hokej) if i["metrika"] == metric.name)
    assert item["mdc"] == 3.0 and "mdc_plati_pro" not in item

    condition = {"change": "cmj_height", "op": ">", "value": 1, "require_mdc": True}
    assert engine.evaluate(condition, engine.build_context(florbal))[0]["mdc"] == 2.0
    assert engine.evaluate(condition, engine.build_context(hokej)) == []

    # cíl: „v dosahu“ = zbývá méně než MDC, která pro sportovce platí
    Goal.objects.create(subject=lab["junior"], metric=metric, target_value=35.0)
    Goal.objects.create(subject=lab["hokejista"], metric=metric, target_value=35.0)
    junior = goals_module.goals_for(lab["junior"])[0]
    assert (junior.mdc, junior.status) == (2.0, "open")             # zbývá 2,6 > 2,0
    hokejista = goals_module.goals_for(lab["hokejista"])[0]
    assert (hokejista.mdc, hokejista.status) == (3.0, "near")       # zbývá 2,6 < 3,0


def test_prenos_s_katalogem_i_s_historii_bez_prihlasovacich_jmen(lab):
    import json

    from apps.catalog.transfer import export_catalog, import_catalog
    from apps.evidence.models import Article

    metric, florbal = lab["metric"], lab["florbal"]
    eva = User.objects.create(username="eva.login", first_name="Eva", last_name="Metodická",
                              organization=lab["org"], role=Role.METHODOLOGIST)
    article = Article.objects.create(title="CMJ reliability", doi="10.1/cmj", year=2024)
    old = _group(metric, 2.5, eva, sport=florbal)
    new = thresholds.propose(metric, "mdc", value=2.1, sport=florbal, article=article,
                             source_kind=ChangeThreshold.SourceKind.LITERATURE, citation="Novák")
    thresholds.activate(new, user=eva, reason="novější studie")
    thresholds.propose(metric, "swc", value=0.9, sport=florbal, user=eva,
                       source_kind=ChangeThreshold.SourceKind.NORM, citation="norma")
    data = json.loads(json.dumps(export_catalog(), default=str))
    text = json.dumps(data["mdc_skupiny"], ensure_ascii=False)
    assert "eva.login" not in text and "Eva Metodická" in text
    assert len(data["mdc_skupiny"]) == 3

    ChangeThreshold.objects.all().delete()
    import_catalog(data)
    restored = ChangeThreshold.objects.get(uid=new.uid)
    assert (restored.status, restored.value, restored.reason, restored.decided_by_name) == (
        Status.ACTIVE, 2.1, "novější studie", "Eva Metodická")
    assert restored.sport == florbal and restored.article == article
    assert ChangeThreshold.objects.get(uid=old.uid).replaced_by == restored
    assert thresholds.ThresholdIndex().mdc_value(metric, lab["adult"]) == 2.1
    counts = import_catalog(data)                          # podruhé nic nového
    assert counts["MDC a SWC skupin"]["nove"] == 0 and ChangeThreshold.objects.count() == 3


# --- SWC ve zprávách -----------------------------------------------------------------------

def test_swc_ve_zprave_podkladech_a_souhrnu(lab):
    from apps.analytics import queries
    from apps.catalog.models import Direction
    from apps.reports import facts, period, results

    metric = lab["metric"]                                    # obecná MDC 3,0, bez SWC
    _group(metric, 2.0, sport=lab["florbal"])
    swc = thresholds.activate(thresholds.propose(
        metric, "swc", value=3.0, sport=lab["florbal"], source_kind="norma", citation="norma"))
    florbal = _two_days(lab["junior"], 30.0, 32.4)            # +2,4: nad MDC 2,0, pod SWC 3,0

    def verdict(session):
        rows = [r for b in results.protocol_results(session) for r in b["rows"]
                if r["metric"].code == "cmj_height"]
        return rows[0]["verdict"]

    assert verdict(florbal) == "zlepšení, ale prakticky malé (pod SWC)"
    item = next(i for i in facts._key_metrics(florbal) if i["metrika"] == metric.name)
    assert item["zmena_posouzeni"] == ("zlepšení přesahující chybu měření, ale menší než nejmenší "
                                       "prakticky významná změna (SWC)")
    assert (item["swc"], item["swc_plati_pro"]) == (3.0, "Florbal")
    series = queries.primary_metric_series(lab["junior"])
    assert series[0]["swc"].value == 3.0
    overview = period.overview(lab["junior"], date(2026, 1, 1), date(2026, 12, 31))
    assert overview[0]["verdict"] == "zlepšení, ale prakticky malé (pod SWC)"

    thresholds.activate(thresholds.propose(metric, "swc", value=1.0, sport=lab["florbal"],
                                           source_kind="norma", citation="jiná norma"),
                        reason="novější norma")
    assert verdict(florbal) == "zlepšení, prakticky významné"
    item = next(i for i in facts._key_metrics(florbal) if i["metrika"] == metric.name)
    assert item["zmena_posouzeni"].endswith(", prakticky významná změna (nad SWC)")
    swc.refresh_from_db()
    assert swc.status == Status.REPLACED

    # bez SWC pro sportovce se praktická významnost neposuzuje
    hokej = _two_days(lab["hokejista"], 30.0, 34.0)
    assert verdict(hokej) == "zlepšení"
    item = next(i for i in facts._key_metrics(hokej) if i["metrika"] == metric.name)
    assert "SWC" not in item["zmena_posouzeni"] and "swc" not in item

    # ukazatel bez směru: „skutečný posun, prakticky významný“
    metric.direction = Direction.NEUTRAL
    assert results.change_verdict(metric, 4.0, 3.0, 1.0) == ("skutečný posun, prakticky významný",
                                                             "shift")
    assert results.change_verdict(metric, 4.0, 3.0, 5.0)[0] == ("skutečný posun, ale prakticky "
                                                                "malý (pod SWC)")
    assert results.change_verdict(metric, 1.0, 3.0, 0.5)[0] == "v pásmu chyby měření"
