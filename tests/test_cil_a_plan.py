"""
Cíl a plán u rezervy (apps/reports/goal_plan.py): zpráva z výsledků klienta spočítá, kam
výsledek dostat, řekne proč, co dělat a co čekat. Hlídá se hlavně, že plán s dávkou dostane jen
klient, na kterého sedí lidé ve studii a který nemá omezení zátěže, a že cíl sedí na čísla.
"""

from types import SimpleNamespace

import pytest

from apps.analytics.services import NormIndex
from apps.catalog.models import ChangeThreshold, MetricDef, Norm, SportDemand
from apps.evidence.models import Article, Insight
from apps.external.models import ExternalExam
from apps.measurements.models import Measurement, Trial
from apps.reports import adjust, advice, results, services, sport_profile
from apps.reports.models import Audience
from apps.rules.models import Rule, Severity
from apps.subjects.models import Goal
from tests.test_hrajici_paze import DAY2, _rameno
from tests.test_naroky_sportu import KEY, _demand, _insight, _profile, _two_days
from tests.test_zpravy_nove_bloky import lab, zmer  # noqa: F401  (fixtura)

PLAN = "Osm týdnů, dvakrát týdně po rozcvičce:\n• dřep s činkou, 3 série po 5"


@pytest.fixture
def sila(lab):  # noqa: F811
    """Florbalistka 20 let: IMTP 1700 N pod normou 2000 ± 300; k síle je plán ze studie."""
    _profile(lab)
    lab["subject"].birth_year = DAY2.year - 20
    lab["subject"].save()
    lab["insight"] = _insight(lab, "max-sila", "Zařadit těžký silový trénink.", plan=PLAN,
                              metric=MetricDef.objects.get(code="imtp_peak_force"), effect=3.0)
    return lab


def _goal(data, ability="Maximální síla") -> dict:
    session = data["subject"].sessions.order_by("-date").first() or _two_days(data)
    return next(r for r in sport_profile.build(session)["abilities"]
                if r["ability"] == ability).get("goal")


def test_cil_proc_plan_a_co_cekat(sila):
    goal = _goal(sila)
    # 25. percentil normy 2000 ± 300 je 1798 N; 3 % z 1700 N je 51 N, což je jen kus cesty
    assert goal["text"].split("\n") == [
        "Cíl: vrcholová síla (IMTP) z 1700 na 1798 N",
        "Proč: Tam začíná běžné rozmezí pro srovnávací skupinu.",
        "Co dělat: Osm týdnů, dvakrát týdně po rozcvičce:", "• dřep s činkou, 3 série po 5",
        "Co čekat: Ve studii to přineslo v průměru zlepšení o 3 %, u vás by to bylo asi 51 N. "
        "Na celý cíl bude potřeba víc času."]
    # člověk, který zprávu vydává, ví i to, co čtenáři netřeba
    metric = MetricDef.objects.get(code="imtp_peak_force")
    ChangeThreshold.objects.filter(metric=metric).delete()
    MetricDef.objects.filter(pk=metric.pk).update(mdc=100)
    assert "menší než chyba měření (100 N)" in _goal(sila)["notes"][0]

    # bez plánu a směru zůstane cíl a důvod, trénink si aplikace nevymyslí; ve zprávě není sám
    report = services.build_draft(sila["subject"].sessions.latest("date"), user=sila["user"])
    Insight.objects.all().delete()
    grip = next(o for o in advice.offers(report, services.report_context(report))
                if o["klic"] == "priorita:síla stisku")
    assert grip["text"] == ("Cíl: síla stisku ruky ze 41,0 na 45,0 kg\n"
                            "Proč: Cílové pásmo je 45,0–55,0 kg.") and not grip["on"]


def test_plan_jen_pro_toho_na_koho_studie_sedi(sila):
    article, subject = sila["insight"].article, sila["subject"]

    def says_plan():
        return PLAN.split("\n")[1] in _goal(sila)["text"]

    assert says_plan()                                # dospělá a studie věk neuvádí
    subject.birth_year = DAY2.year - 15               # dítě: studie ho musí výslovně pokrývat
    subject.save()
    goal = _goal(sila)
    assert not says_plan() and "Co dělat: Zařadit těžký silový trénink." in goal["text"]
    assert "Co čekat" not in goal["text"] and "neodpovídá lidem ve studii" in goal["notes"][0]
    Article.objects.filter(pk=article.pk).update(population_age_min=14, population_age_max=17)
    assert says_plan()
    Article.objects.filter(pk=article.pk).update(population_sex="M")
    assert not says_plan()
    Article.objects.filter(pk=article.pk).update(population_sex="B")
    subject.birth_year = None                         # věk neznáme, není jak ověřit
    subject.save()
    assert not says_plan()


def test_stejny_plan_jednou_a_nejvys_dva(sila):
    """Síla, výskok i stisk jsou rezervy: společný trénink se neopisuje, třetí plán se nedá."""
    Norm.objects.filter(metric__code="cmj_height").update(mean=50)
    for ability in ("vybusna-sila", "stisk"):
        _insight(sila, ability, "Směr.", plan=PLAN, title=f"Studie {ability}")
    session = _two_days(sila)

    def goals():
        return [r["goal"] for r in sport_profile.build(session)["abilities"] if r.get("goal")]

    first, *others = goals()
    assert "dřep s činkou" in first["text"] and len(others) == 2
    for goal in others:
        assert "Co dělat: Stejný trénink jako u cíle vrcholová síla (IMTP)." in goal["text"]
        assert goal["on"] and "nechte zaškrtnutý i ten" in goal["notes"][0]
    Insight.objects.filter(ability__code="vybusna-sila").update(plan="Šest týdnů odrazů.")
    Insight.objects.filter(ability__code="stisk").update(plan="Čtyři týdny stisku.")
    texts = [g["text"] for g in goals()]
    assert "Šest týdnů odrazů." in texts[1]
    assert "Co dělat: Směr." in texts[2] and "stisku." not in texts[2].split("Co dělat")[1]


def test_omezeni_zateze_plan_zastavi(sila):
    _two_days(sila)
    ExternalExam.objects.create(
        subject=sila["subject"], date=DAY2, provider="Poliklinika",
        load_restriction=ExternalExam.Restriction.PARTIAL)
    goal = _goal(sila)
    assert "dřep" not in goal["text"] and "Zařadit těžký silový trénink. Platí omezení zátěže, " \
        "proberte to nejdřív s lékařem nebo fyzioterapeutem." in goal["text"]


def test_plan_pro_jiny_vysledek_se_nepouzije_a_domluveny_cil_ma_prednost(sila):
    Insight.objects.update(metric=MetricDef.objects.get(code="cmj_height"))
    assert "Co dělat" not in _goal(sila)["text"]
    metric = MetricDef.objects.get(code="imtp_peak_force")
    Goal.objects.create(subject=sila["subject"], metric=metric, target_value=1750)
    assert _goal(sila)["text"] == ("Cíl: vrcholová síla (IMTP) z 1700 na 1750 N\n"
                                   "Proč: Tenhle cíl máte domluvený.")
    Goal.objects.update(target_value=1650)            # splněný cíl už nikam nemíří
    assert "na 1798 N" in _goal(sila)["text"]


def test_slozeni_tela_ciselny_cil_nedostane(sila):
    """Dívce se nepředepíše „podíl tuku z 27 na 20 %“, ani když je mimo pásmo metodika."""
    _demand(sila, "slozeni-tela", KEY, ["body_fat_pct"], targets={"body_fat_pct": (None, 20)})
    _insight(sila, "slozeni-tela", "Jídelníček probrat s odborníkem.", plan="Jíst méně.")
    _two_days(sila)
    zmer(sila["subject"], DAY2, "bodycomp", "body_fat_pct", [27.0])
    session = sila["subject"].sessions.latest("date")
    profile = sport_profile.build(session)
    row = next(r for r in profile["abilities"] if r["ability"] == "Složení těla")
    assert row["standing"] == "rezerva" and "goal" not in row
    assert "Složení těla: Jídelníček probrat s odborníkem." in profile["parts"]["priority"]


def test_na_cem_schopnost_stoji(sila):
    SportDemand.objects.filter(ability__code="max-sila").update(
        rests_on=["vybusna-sila", "stisk", "vytrvalost"])
    # výskok nad normou, stisk pod pásmem, vytrvalost se neměřila
    assert ("V pořádku už je výbušná síla nohou, tam brzda nejspíš není. "
            "Rezerva je i tady: síla stisku.") in _goal(sila)["text"]


def test_v_poradku_neni_co_vyvraci_vyrazeny_vysledek(sila):
    """Vyřazený výsledek ve zprávě není, ale ani ona nesmí tvrdit opak."""
    SportDemand.objects.filter(ability__code="max-sila").update(rests_on=["vybusna-sila"])
    session = _two_days(sila)
    tests = results.protocol_results(session, norms=NormIndex())
    rows = [{**r, "value": 30.0} if r["metric"].code == "cmj_height" else r        # v normě
            for block in tests for r in block["rows"]]
    lost = [{**r, "value": 20.0} for r in rows if r["metric"].code == "cmj_height"]

    def why(removed):
        return sport_profile.build(session, rows, [], removed=removed)["parts"]["priority"][0]

    assert "V pořádku už je výbušná síla nohou" in why([])
    assert "V pořádku" not in why(lost)            # druhý výsledek pod normou, jen vyřazený


def _zevni(report, side, speed, value, mode="con"):
    trial = Trial.objects.get(protocol_run__session=report.session,
                              protocol_run__protocol__code="iso_shoulder")
    Measurement.objects.create(trial=trial, side=side, mode=mode, speed=speed, value=value,
                               metric=MetricDef.objects.get(code="shoulder_er_torque"))


def test_pomer_se_zlepsuje_slabsi_silou(lab):  # noqa: F811
    report = _rameno(lab)
    name = "Síla a vyváženost ramene"
    # bez zevní rotace není co zvednout – cíl je poměr sám
    assert _goal(lab, name)["title"].startswith("Poměr IR/ER (pravá · 210°/s) z 1,81 na 1,50")
    # 38,0 ÷ 21,0 = 1,81; na 1,50 je potřeba 25,3 Nm
    _zevni(report, "R", 210, 21.0)
    _zevni(report, "R", 210, 30.0, mode="ecc")        # jiný režim k poměru nepatří
    text = _goal(lab, name)["text"]
    assert "(pravá · 210°/s) ze 21,0 na 25,3 Nm\n" in text and "točivý moment" in text
    assert "Poměr IR/ER máte 1,81, má být nejvýš 1,50. Zlepší ho slabší ze dvou sil" in text
    # přístroj režim u poměru neuvedl – počítá ho z koncentrických hodnot, ne z excentrických
    Measurement.objects.filter(metric__code="ir_er_ratio").update(mode="")
    assert "ze 21,0 na 25,3 Nm\n" in _goal(lab, name)["text"]
    # složky, které poměru neodpovídají (jiný test), se nepoužijí
    Measurement.objects.filter(metric__code="shoulder_er_torque", mode="con").update(value=30.0)
    assert _goal(lab, name)["title"].startswith("Poměr IR/ER")


def test_hranice_ktera_se_zobrazenim_ztrati(sila):
    Norm.objects.filter(metric__code="imtp_peak_force").update(mean=1902.7, sd=300)
    assert _goal(sila) is None                        # 1700 a 1700,4 N: cíl by nic neříkal
    report = services.build_draft(sila["subject"].sessions.latest("date"), user=sila["user"])
    profile = services.report_context(report)["sport_profile"]
    assert "Maximální síla: Zařadit těžký silový trénink." in profile["parts"]["priority"]


def test_dlouhy_plan_projde_do_pdf(sila):
    """Plán delší než stránka PDF neshodí (se zlomem uvnitř mřížky měl WeasyPrint potíže)."""
    pytest.importorskip("weasyprint")
    Insight.objects.update(plan="\n".join(f"• cvik {n}, 3 série po 12" for n in range(40)))
    report = services.build_draft(_two_days(sila), user=sila["user"], audience=Audience.CLINICIAN)
    assert "• cvik 39" in services.render_html(report)
    assert services.render_pdf(report).startswith(b"%PDF")


def test_cil_s_planem_nahradi_obecnou_radu_z_pravidla(sila):
    """
    „Zvážit silový trénink“ vedle cíle s plánem ke stejnému výsledku nic neříká. Zmizet ale
    nesmí doporučení k závažnému nálezu ani věta, kterou někdo přepsal.
    """
    vague, goal = "Zvážit silový trénink.", "priorita:maximální síla"
    rule = Rule.objects.create(
        code="sila", name="Síla pod normou", severity=Severity.MEDIUM,
        condition={"metric": "imtp_peak_force", "op": "<", "value": 1900},
        finding_template="Síla {value_txt} N.", recommendation_template=vague)
    session = _two_days(sila)

    def report_says():
        report = services.build_draft(session, user=sila["user"])
        context = services.report_context(report)
        return report, context, advice.offers(report, context)

    report, context, offers = report_says()
    assert vague not in context["recommendations"] and vague not in [o["text"] for o in offers]
    # kdo zprávu vydává, vidí, co cíl nahradil
    assert f"místo obecné rady z pravidla „{vague}“" in next(
        o["proc"] for o in offers if o["klic"] == goal)
    # s odškrtnutým cílem se rada vrátí
    advice.save(report, [], context=context, user=sila["user"])
    assert services.report_context(report)["recommendations"] == [vague]

    report, context, _ = report_says()
    key = context["advice_rules"][0]["key"]
    adjust.save(report, kind=adjust.DOPORUCENI, key=key, action=adjust.PREPSAT, original=vague,
                text="Sílu probrat s kondičním trenérem.", user=sila["user"])
    assert "Sílu probrat s kondičním trenérem." in services.report_context(report)["recommendations"]
    Insight.objects.update(plan="")                   # cíl jen se směrem radu nenahradí
    assert vague in report_says()[1]["recommendations"]
    Insight.objects.update(plan=PLAN)
    assert vague not in report_says()[1]["recommendations"]
    Rule.objects.filter(pk=rule.pk).update(severity=Severity.HIGH)
    assert vague in report_says()[1]["recommendations"]


def test_cil_z_minule_zpravy_se_znovu_nenabizi():
    """Cíl se počítá z dnešních výsledků, ten z minula má stará čísla."""
    rows = [{"text": "Cíl: rychlost podání ze 157 na 169 km/h\nProč: …", "index": 0},
            {"text": "Zařadit plyometrii.", "index": 1}]
    report = SimpleNamespace(pk=5, snapshot={})
    offered = advice._previous({"previous_recommendations": {"report": report, "rows": rows}})
    assert [o["text"] for o in offered] == ["Zařadit plyometrii."]


def test_cil_je_videt_ve_zprave_a_jde_upravit(sila):
    report = services.build_draft(_two_days(sila), user=sila["user"], audience=Audience.COACH)
    html = services.render_html(report)
    assert 'cil">Cíl: vrcholová síla (IMTP) z 1700 na 1798 N</strong><br>' in html
    assert "<strong>Co dělat:</strong> Osm týdnů" in html and 'bod">• dřep s činkou' in html
    assert report.advice is None
    # přepsané doporučení si řádky nechá a příští zpráva staré číslo cíle znovu nenabídne
    key = "priorita:maximální síla"
    new = "Cíl: 1750 N\nCo dělat:   posilovat <b>dvakrát</b> týdně\n\n"
    assert advice.rewrite(report, key, new).startswith("Cíl: vrcholová síla")
    report.refresh_from_db()
    assert report.advice[0]["text"] == "Cíl: 1750 N\nCo dělat: posilovat <b>dvakrát</b> týdně"
    html = services.render_html(report)
    assert "<strong>Co dělat:</strong> posilovat &lt;b&gt;dvakrát&lt;/b&gt; týdně" in html
