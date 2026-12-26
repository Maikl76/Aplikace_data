"""
Souvislosti mezi metodikami (12/2026): pravidlo spojí výsledky z víc metodik (druhy testů,
dotazník, genotyp). Časové okno spojí hodnoty z různých dnů, pravidlo s genotypem dává
nálezy až po schválení garantem dotčené oblasti, zpráva z testování má vlastní kapitolu
(co se sešlo → co z toho plyne → další krok → zdroje), souvislost s genetikou vidí jen
klient a lékař se souhlasem a vydanou genetickou zprávou, model nedostane genotypy
a nepřípustné výroky zastaví schválení, úpravu i vydání.
"""

import json
from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import MetricDef, Protocol, ProtocolMetric, TestFamily
from apps.core import access
from apps.core.models import Role, User
from apps.genetics import report as genetics_report
from apps.genetics import services as genetics
from apps.genetics.models import ContextScenario, GeneCard
from apps.measurements.models import Measurement, ProtocolRun, TestSession, Trial
from apps.reports import adjust, blocks, narrative, readers
from apps.reports import services as report_services
from apps.reports import souvislosti as report_links
from apps.reports.models import Audience
from apps.rules import engine, souvislosti, versions
from apps.rules.engine import RuleError, validate_condition
from apps.rules.models import Rule, Severity
from tests.test_genetika_zprava import laborator, org  # noqa: F401  (fixtury)
from tests.test_llm import model  # noqa: F401  (fixtura: model na místním serveru)
from tests.zpravy import Stranka, formular, neklikaci_texty, podrobna

GENOTYP = {"genotype": "rs1815739", "in": ["CT"]}
VO2_NAD_50 = {"metric": "vo2max", "op": ">", "value": 50}
CMJ_POD_35 = {"metric": "cmj_height", "op": "<", "value": 35}
TEXT_GENETIKA = "Aerobní kapacita je vysoká; genetický výsledek je uveden vedle měření."
TEXT_SILA = "Vysoká aerobní kapacita při nízkém výskoku."


def _texts(response) -> str:
    return " | ".join(str(m) for m in response.context["messages"])


def _today(days_ago):
    return timezone.localdate() - timedelta(days=days_ago)


def _cmj(L, days_ago, value):
    """Výskok (Force plate) v jiný den než spiroergometrie z fixtury (před 40 dny)."""
    protocol, _ = Protocol.objects.get_or_create(
        code="cmj", defaults={"name": "CMJ", "family": TestFamily.FORCE_PLATE,
                              "default_trials": 1})
    metric, _ = MetricDef.objects.get_or_create(
        code="cmj_height", defaults={"name": "Výška výskoku", "family": TestFamily.FORCE_PLATE,
                                     "unit": "cm", "decimals": 1})
    ProtocolMetric.objects.get_or_create(protocol=protocol, metric=metric,
                                         defaults={"is_primary": True, "sides": ["B"]})
    session, _ = TestSession.objects.get_or_create(organization=L["org"], subject=L["subject"],
                                                   date=_today(days_ago))
    run = ProtocolRun.objects.create(session=session, protocol=protocol, is_primary=True)
    Measurement.objects.create(trial=Trial.objects.create(protocol_run=run, number=1),
                               metric=metric, side="B", value=value)
    return session


def _spiro_day(L):
    return TestSession.objects.get(subject=L["subject"], date=_today(40))


def _rule(code, condition, *, window=0, finding=TEXT_SILA,
          recommendation="Zařadit plyometrii.", **extra):
    return Rule.objects.create(code=code, name=f"Pravidlo {code}", severity=Severity.MEDIUM,
                               condition=condition, finding_template=finding,
                               recommendation_template=recommendation, window_days=window,
                               **extra)


def _genetic_rule(**extra):
    return _rule("actn3_vo2", {"all": [GENOTYP, VO2_NAD_50]}, finding=TEXT_GENETIKA,
                 recommendation="Aerobní kapacitu dál sledovat spiroergometrií.", **extra)


def _release_genetics(L, audience=Audience.ATHLETE):
    genetic = genetics_report.build_draft(L["sample"], user=L["lab"], audience=audience)
    report_services.release(genetic, user=L["lab"])
    return genetic


def _mine(findings, rule):
    return [f for f in findings if f.rule.code == rule.code]


# --- podmínka a vyhodnocení ---------------------------------------------------------------

def test_genotyp_jen_vedle_mereni_a_nikdy_v_any(laborator):  # noqa: F811
    L = laborator
    with pytest.raises(RuleError, match="stát sám"):
        validate_condition(GENOTYP)
    with pytest.raises(RuleError, match="any"):
        validate_condition({"any": [GENOTYP, VO2_NAD_50]})
    with pytest.raises(RuleError, match="any"):
        validate_condition({"all": [VO2_NAD_50, {"any": [GENOTYP, VO2_NAD_50]}]})
    validate_condition({"all": [GENOTYP, VO2_NAD_50]})
    variants = {"rs1815739": L["actn3"]}
    with pytest.raises(RuleError, match="neznámý genotyp RX"):      # jen kanonický zápis
        validate_condition({"all": [{"genotype": "rs1815739", "in": ["RX"]}, VO2_NAD_50]},
                           variants=variants)
    with pytest.raises(RuleError, match="v genetickém panelu není"):
        validate_condition({"all": [{"genotype": "rs1", "in": ["AA"]}, VO2_NAD_50]},
                           variants=variants)
    with pytest.raises(RuleError, match="jen „genotype“ a „in“"):
        validate_condition({"all": [{**GENOTYP, "op": "=="}, VO2_NAD_50]})
    # scénář genové karty genotyp nečte – karta sama je výklad genotypu
    with pytest.raises(RuleError, match="genotyp číst nesmí"):
        validate_condition({"all": [GENOTYP, VO2_NAD_50]}, genotype=False)
    scenario = ContextScenario(card=L["card_actn3"], kind="measurement", statement="Test",
                               condition={"all": [GENOTYP, VO2_NAD_50]})
    with pytest.raises(ValidationError, match="genotyp číst nesmí"):
        scenario.clean()
    guarantor = Client()              # průvodce kartou: garant oblasti
    guarantor.force_login(L["guarantor"])
    draft = GeneCard.objects.get(variant__gene="COL5A1")       # rozpracovaná karta z fixtury
    page = guarantor.get(reverse("genetics_card_step", args=[draft.pk, "kontext"]))
    assert page.status_code == 200 and "Genotyp (genetika)" not in page.content.decode()
    assert "Hodnota ukazatele" in page.content.decode()
    # metodiky: druh testu, genetika; souvislost = aspoň dvě
    assert souvislosti.methodologies({"all": [GENOTYP, VO2_NAD_50]}) == ["Genetika",
                                                                         "Spiroergometrie"]
    assert souvislosti.is_cross({"all": [VO2_NAD_50, CMJ_POD_35]}) is False   # cmj zatím není
    _cmj(L, 70, 31.0)
    assert souvislosti.methodologies({"all": [VO2_NAD_50, CMJ_POD_35]}) == ["Spiroergometrie",
                                                                            "Force plate"]
    assert not souvislosti.is_cross({"all": [VO2_NAD_50, {"z": "vo2max", "op": ">", "value": 1}]})


def test_okno_spoji_hodnoty_z_ruznych_dnu(laborator):  # noqa: F811
    L = laborator
    _cmj(L, 70, 31.0)                         # o 30 dní dřív než spiroergometrie
    day = _spiro_day(L)
    rule = _rule("vo2_cmj", {"all": [VO2_NAD_50, CMJ_POD_35]})
    assert _mine(engine.evaluate_session(day), rule) == []          # jen hodnoty dne
    rule.window_days = 20
    rule.save()
    assert _mine(engine.evaluate_session(day), rule) == []          # výskok je starší
    rule.window_days = 30
    rule.save()
    (finding,) = _mine(engine.evaluate_session(day), rule)
    assert finding.values["_souvislost"] is True and finding.values["_genetika"] is False
    parts = finding.values["_casti"]
    assert [(p["metodika"], p["co"], p["hodnota"], p["datum"]) for p in parts] == [
        ("Spiroergometrie", "VO2max", "52,3 ml/kg/min", engine._day(_today(40))),
        ("Force plate", "Výška výskoku", "31,0 cm", engine._day(_today(70)))]
    assert parts[0]["test"] == "Spiroergometrie" and parts[1]["test"] == "CMJ"
    assert engine._day(_today(0).replace(day=3, month=12)).startswith("3. 12. ")   # bez nul
    # novější hodnota v okně má přednost: výskok před 50 dny 40 cm → podmínka nesedí
    _cmj(L, 50, 40.0)
    assert _mine(engine.evaluate_session(day), rule) == []
    # okno se počítá ke dni zprávy, ne k dnešku: starší den nevidí pozdější měření
    older = _cmj(L, 90, 30.0)
    assert _mine(engine.evaluate_session(older, persist=False), rule) == []


def test_genotyp_az_po_vydani_souhlasu_a_schvaleni_garantem(laborator):  # noqa: F811
    L = laborator
    day = _spiro_day(L)
    rule = _genetic_rule()
    assert souvislosti.uses_genetics(rule.condition) and souvislosti.is_cross(rule.condition)
    assert [d.code for d in souvislosti.domains_for(rule)] == ["vykon"]
    # bez vydané genetické zprávy genotyp nečte ani zkouška pravidla
    assert engine.evaluate_session(day, rules=[rule], persist=False) == []
    genetic = _release_genetics(L)
    (trial,) = engine.evaluate_session(day, rules=[rule], persist=False)   # zkouška bez schválení
    assert trial.values["_genetika"] and trial.values["_souvislost"]
    (part,) = [p for p in trial.values["_casti"] if p.get("genetika")]
    assert part["hodnota"] == "CT (RX)" and part["co"] == "ACTN3 (rs1815739)"
    assert part["test"] == f"genetická zpráva {genetic.report_number}, karta v1"
    # do zprávy jen se schválením garantem dotčené oblasti
    assert _mine(engine.evaluate_session(day), rule) == []
    with pytest.raises(souvislosti.ApprovalError, match="garant"):
        souvislosti.approve(rule, L["lab"])                 # laborant garantem není
    assert [d.code for d in souvislosti.approve(rule, L["guarantor"])] == ["vykon"]
    rule.refresh_from_db()
    assert souvislosti.genetics_ready(rule) and rule.genetics_approvals[0]["jmeno"]
    assert len(_mine(engine.evaluate_session(day), rule)) == 1
    # jiný genotyp nesedí
    rule.condition = {"all": [{"genotype": "rs1815739", "in": ["TT"]}, VO2_NAD_50]}
    rule.save()
    assert _mine(engine.evaluate_session(day), rule) == []
    # nová verze pravidla schválení nemá – posoudí se znovu
    new, bumped, _ = versions.change(rule, {"condition": {"all": [GENOTYP, VO2_NAD_50]},
                                            "window_days": 10}, user=L["lab"],
                                     reason="Zpět na CT, okno 10 dní.")
    assert bumped and new.window_days == 10 and new.genetics_approvals == []
    assert not souvislosti.genetics_ready(new)
    assert _mine(engine.evaluate_session(day), new) == []
    with pytest.raises(souvislosti.ApprovalError, match="starší verze"):
        souvislosti.approve(Rule.objects.get(pk=rule.pk), L["guarantor"])
    souvislosti.approve(new, L["guarantor"])
    assert len(_mine(engine.evaluate_session(day), new)) == 1
    # garant schválení vezme zpět; pak znovu schválí a klient odvolá souhlas
    assert souvislosti.withdraw_approval(new, L["guarantor"]) == 1
    assert _mine(engine.evaluate_session(day), new) == []
    souvislosti.approve(new, L["guarantor"])
    genetics.revoke_consent(L["subject"], by=L["lab"])
    assert _mine(engine.evaluate_session(day), new) == []


# --- kapitola ve zprávě, viditelnost, fakta pro model -----------------------------------

def _connections_setup(L):
    """Souvislost s genetikou (schválená) a bez genetiky (spiro + výskok v okně 30 dní)."""
    _cmj(L, 50, 31.0)
    genetic_rule = _genetic_rule()
    souvislosti.approve(genetic_rule, L["guarantor"])
    plain = _rule("vo2_cmj", {"all": [VO2_NAD_50, CMJ_POD_35]}, window=30)
    _rule("jen_vo2", VO2_NAD_50, finding="VO2max je nad 50.", recommendation="")
    return genetic_rule, plain


def test_kapitola_souvislosti_a_kdo_ji_vidi(laborator):  # noqa: F811
    L = laborator
    day = _spiro_day(L)
    genetic_rule, plain = _connections_setup(L)
    _release_genetics(L)
    athlete = report_services.build_draft(day, user=L["lab"], audience=Audience.ATHLETE)
    context = report_services.report_context(athlete)
    assert [f.rule_code for f in context["findings"]] == ["jen_vo2"]   # běžné nálezy zvlášť
    by_rule = {c["pravidlo"]: c for c in context["connections"]}
    assert set(by_rule) == {"actn3_vo2", "vo2_cmj"}
    linked = by_rule["actn3_vo2"]
    assert linked["genetika"] and linked["text"] == TEXT_GENETIKA
    assert linked["doporuceni"] == "Aerobní kapacitu dál sledovat spiroergometrií."
    assert [p["metodika"] for p in linked["casti"]] == ["Genetika", "Spiroergometrie"]
    assert [p["metodika"] for p in by_rule["vo2_cmj"]["casti"]] == ["Spiroergometrie",
                                                                    "Force plate"]
    assert "Zařadit plyometrii." in context["recommendations"]      # i v Doporučeních
    html = report_services.render_html(athlete)
    assert "Souvislosti mezi metodikami" in html and "Co se sešlo" in html
    assert "Co z toho plyne:" in html and "Další krok:" in html and "CT (RX)" in html
    assert genetics_report.MEASUREMENT_NOTE in html
    assert html.index("Co s tím</h2>") < html.index("Souvislosti mezi metodikami</h2>")
    detailed = report_services.render_html(podrobna(athlete))
    assert detailed.index("Nálezy</h2>") < detailed.index(
        "Souvislosti mezi metodikami</h2>") < detailed.index("Doporučení</h2>")
    readers.set_detailed(athlete, False)

    # společný text (čte ho i trenér) ani podklad pro model o genetice nic nemá
    _, facts = narrative.report_facts(athlete)
    assert [n["text"] for n in facts["nalezy"]] == ["VO2max je nad 50."]
    assert [c["co_z_toho_plyne"] for c in facts["souvislosti"]] == [TEXT_SILA]
    dump = json.dumps(facts, ensure_ascii=False)
    for word in ("rs1815739", "(RX)", "ACTN3", TEXT_GENETIKA, "genetic"):
        assert word not in dump, word
    assert TEXT_GENETIKA not in athlete.summary and "VO2max je nad 50." in athlete.summary
    assert narrative.verify_numbers(athlete.summary, *narrative.report_facts(athlete)) == []

    # trenér: jen souvislost bez genetiky; o genetice nic
    coach = report_services.build_draft(day, user=L["lab"], audience=Audience.COACH)
    context = report_services.report_context(coach)
    assert [c["pravidlo"] for c in context["connections"]] == ["vo2_cmj"]
    html = report_services.render_html(coach)
    assert "Souvislosti mezi metodikami" in html and "genetick" not in html.lower()
    _, facts = narrative.report_facts(coach)
    assert [c["co_z_toho_plyne"] for c in facts["souvislosti"]] == [TEXT_SILA]
    assert "Aerobní kapacitu dál sledovat" not in json.dumps(facts, ensure_ascii=False)
    # lékař bez vlastní vydané genetické zprávy také ne
    clinician = report_services.build_draft(day, user=L["lab"], audience=Audience.CLINICIAN)
    assert [c["pravidlo"] for c in report_services.report_context(clinician)["connections"]] == [
        "vo2_cmj"]

    # vydání: kapitola ve snímku a v příloze; vydaná zpráva se pozdější změnou nemění
    report_services.release(athlete, user=L["lab"])
    athlete.refresh_from_db()
    assert {c["pravidlo"] for c in athlete.snapshot["connections"]} == {"actn3_vo2", "vo2_cmj"}
    data = json.loads(athlete.data_json.read())
    linked = next(s for s in data["souvislosti"] if s["pravidlo"] == "actn3_vo2")
    assert linked["genetika"] and linked["dalsi_krok"].startswith("Aerobní kapacitu")
    assert [p["metodika"] for p in linked["co_se_seslo"]] == ["Genetika", "Spiroergometrie"]
    assert all(not k.startswith("_") for f in data["nalezy"] for k in f["hodnoty"])
    genetic_rule.status = Rule.Status.RETIRED
    genetic_rule.save()
    assert len(report_services.report_context(athlete)["connections"]) == 2


def test_na_kazdy_text_souvislosti_se_da_kliknout(laborator):  # noqa: F811
    L = laborator
    day = _spiro_day(L)
    _connections_setup(L)
    _release_genetics(L)
    report = report_services.build_draft(day, user=L["lab"], audience=Audience.ATHLETE)
    for pro in Audience.values:
        page = Stranka(L["client"], report, pro)
        for tisk in (False, True):
            assert neklikaci_texty(page.zprava(tisk=tisk)) == [], (pro, tisk)
    # text souvislosti i její další krok jdou přepsat, část z genetických karet řekne proč ne
    klient = Stranka(L["client"], report)
    assert klient.jednotka(TEXT_GENETIKA)["druh"] == "nalez"
    klient.prepis(TEXT_GENETIKA, "Genetiku probereme osobně.")
    assert "Genetiku probereme osobně." in klient.zprava(upravy=False)
    assert "Genetiku probereme osobně." not in klient.zprava(pro="trener", upravy=False)
    assert readers.genetics_in_text(report) == []       # trenér tuhle větu nemá, vydat jde


def test_souvislost_bez_genetiky_skryti_a_otisk_souhrnu(laborator):  # noqa: F811
    L = laborator
    day = _spiro_day(L)
    _cmj(L, 50, 31.0)
    _rule("vo2_cmj", {"all": [VO2_NAD_50, CMJ_POD_35]}, window=30)
    coach = report_services.build_draft(day, user=L["lab"], audience=Audience.COACH)
    # souvislost má vlastní část, text ji neopakuje
    assert "Souvislosti mezi metodikami</h2>" in report_services.render_html(coach)
    assert "Souvislosti" not in coach.summary
    assert report_services.summary_state(coach) == ""
    # skrytá kapitola (s důvodem): fakta pro model ji nemají a souhrn je ze starší skladby
    composition = [dict(e, zap=False, duvod="Probereme osobně.") if e["blok"] == "souvislosti"
                   else e for e in blocks.composition_of(coach)]
    coach.composition = composition
    coach.save()
    _, facts = narrative.report_facts(coach)
    assert "souvislosti" not in facts
    assert report_services.summary_state(coach) == report_services.SUMMARY_COMPOSITION
    assert "Souvislosti mezi metodikami</h2>" not in report_services.render_html(coach)
    report_services.rebuild_summary(coach)          # text znovu podle dnešní skladby
    assert report_services.summary_state(coach) == ""
    # skladba uložená před touto kapitolou: stejný otisk – žádné falešné upozornění
    default = blocks.default_composition(blocks.TESTING)
    older = [e for e in default if e["blok"] != "souvislosti"]
    assert blocks.facts_signature(older) == blocks.facts_signature(default)
    assert any(e["blok"] == "souvislosti" and e["zap"] for e in blocks.normalize(older))
    # zpráva bez souvislostí: fakta beze změny (otisk souhrnu dřívějších konceptů platí)
    Rule.objects.filter(code="vo2_cmj").update(status=Rule.Status.RETIRED)
    report_services.data_changed(day)
    _, facts = narrative.report_facts(coach)
    assert "souvislosti" not in facts


# --- pojistky: nepřípustné výroky ----------------------------------------------------------

def test_nepripustny_vyrok_zastavi_schvaleni_upravu_i_vydani(laborator):  # noqa: F811
    L = laborator
    day = _spiro_day(L)
    bad = _rule("spatne", {"all": [GENOTYP, VO2_NAD_50]},
                finding="Podle genotypu jste univerzální typ.")
    assert souvislosti.forbidden_problems(bad) == ["jste univerzální typ"]
    with pytest.raises(souvislosti.ApprovalError, match="nepřípustný výrok"):
        souvislosti.approve(bad, L["guarantor"])
    bad.delete()
    rule = _genetic_rule()
    souvislosti.approve(rule, L["guarantor"])
    _release_genetics(L)
    athlete = report_services.build_draft(day, user=L["lab"], audience=Audience.ATHLETE)
    (linked,) = report_services.report_context(athlete)["connections"]
    item = adjust.resolve(athlete, adjust.NALEZ, linked["klic"])
    assert item["genetika"] and item["nazev"] == linked["text"]
    assert adjust.resolve(athlete, adjust.DOPORUCENI, linked["doporuceni_klic"])["genetika"]
    with pytest.raises(adjust.AdjustError, match="nepřípustný"):
        adjust.save(athlete, kind=adjust.NALEZ, key=linked["klic"], action=adjust.PREPSAT,
                    text="Jste univerzální typ.", original=linked["text"],
                    reason="Zkouška pojistky.", genetic=True)
    # klik přímo ve zprávě totéž – na větu souvislosti i na text vedle ní
    client = L["client"]
    page = Stranka(client, athlete)
    chyba = page.odmitne("prepsat", druh="nalez", klic=linked["klic"],
                         text="Jste univerzální typ.")
    assert "nepřípustný výrok" in chyba
    vedle = page.jednotka("Souvislost 1", druh="veta")
    chyba = page.odmitne("prepsat", druh="veta", klic=vedle["klic"], puvodni=vedle["puvodni"],
                         text="Jste univerzální typ.")
    assert "nepřípustný výrok" in chyba
    athlete.refresh_from_db()
    assert not athlete.adjustments
    # jinde ve zprávě: uložit jde, vydat ne
    page.uprav("pridat", blok="text", za=page.cast("To hlavní"),
               **{"v-nadpis": "Poznámka", "v-text": "Podle genů jste univerzální typ."})
    assert report_links.text_problems(athlete) == ["jste univerzální typ"]
    page.uprav("zpet")
    assert report_links.text_problems(athlete) == []
    # souhrn s nepřípustným výrokem: stránka upozorní, vydání neprojde
    athlete.summary = "Aerobní kapacita je vysoká a jste univerzální typ."
    athlete.save()
    assert report_links.text_problems(athlete) == ["jste univerzální typ"]
    page = client.post(reverse("report_release", args=[athlete.pk]),
                       formular(athlete, komu=["sportovec"], presto="1"), follow=True)
    assert "nepřípustný výrok: „jste univerzální typ“" in _texts(page)
    athlete.refresh_from_db()
    assert athlete.is_editable
    with pytest.raises(report_services.ReportError, match="nepřípustný výrok"):
        report_services.release(athlete, user=L["lab"])
    # zpráva pro trenéra souvislost s genetikou nemá – kontrola se jí netýká
    coach = report_services.build_draft(day, user=L["lab"], audience=Audience.COACH)
    coach.summary = athlete.summary
    coach.save()
    assert report_links.text_problems(coach) == []
    report_services.release(coach, user=L["lab"])


def test_model_s_nepripustnym_vyrokem_dostane_opravu_jinak_sablona(laborator, model):  # noqa: F811
    L = laborator
    day = _spiro_day(L)
    rule = _genetic_rule()
    souvislosti.approve(rule, L["guarantor"])
    _release_genetics(L)
    athlete = report_services.build_draft(day, user=L["lab"], audience=Audience.ATHLETE)
    findings, citations = adjust.findings_and_citations(athlete)
    model.replies = ["Aerobní kapacita je vysoká, jste univerzální typ.",
                     "Aerobní kapacita je vysoká; měření má přednost před genotypem."]
    composition = narrative.compose_report(day, findings, citations)
    assert composition.source != "šablona" and "univerzální" not in composition.text
    retry = model.requests[-1]["body"]["messages"][-1]["content"]
    assert "nepřípustný výrok" in retry and "jste univerzální typ" in retry
    model.replies = ["Jste univerzální typ.", "Pořád jste univerzální typ."]
    composition = narrative.compose_report(day, findings, citations)
    assert composition.source == "šablona" and "nepřípustný výrok" in composition.note
    # bez souvislosti s genetikou (trenér) se výroky z genetiky nekontrolují
    coach = report_services.build_draft(day, user=L["lab"], audience=Audience.COACH)
    findings, citations = adjust.findings_and_citations(coach)
    model.replies = ["Jste univerzální typ."]
    composition = narrative.compose_report(day, findings, citations)
    assert composition.source != "šablona"


# --- stránky ----------------------------------------------------------------------------------

def _account(organization, username, role, **flags):
    user = User.objects.create(username=username, organization=organization, role=role,
                               first_name="Jan", last_name=username.capitalize())
    if flags:
        access.grant(user, **flags)
    client = Client()
    client.force_login(user)
    return user, client


def test_formular_pravidla_s_genotypem_a_oknem(laborator):  # noqa: F811
    L = laborator
    _cmj(L, 50, 31.0)
    _, admin = _account(L["org"], "spravce", Role.ADMIN)
    page = admin.get(reverse("rule_new")).content.decode()
    assert "Genotyp (genetika)" in page and 'name="window_days"' in page
    assert "ACTN3 (rs1815739)" in page and 'data-zname="CC (RR), CT (RX), TT (XX)"' in page
    data = {"name": "Výkonnost a ACTN3", "code": "", "sport": "", "severity": "medium",
            "finding_template": TEXT_GENETIKA, "recommendation_template": "Sledovat.",
            "group": "all", "row_count": "2", "window_days": "30",
            "r0_kind": "genotype", "r0_variant": "rs1815739", "r0_genotypes": "RX, ct",
            "r1_kind": "metric", "r1_metric": "vo2max", "r1_op": ">", "r1_value": "50",
            "duvod_zmeny": "Souvislost výkonu a ACTN3."}
    for key in ("metric", "op", "value", "side", "mode", "speed", "segment", "question"):
        data.setdefault(f"r0_{key}", "")
    for key in ("side", "mode", "speed", "segment", "question", "variant", "genotypes"):
        data.setdefault(f"r1_{key}", "")
    admin.post(reverse("rule_new"), data)
    rule = Rule.objects.get(name="Výkonnost a ACTN3")
    assert rule.condition == {"all": [GENOTYP, {"metric": "vo2max", "op": ">", "value": 50}]}
    assert rule.window_days == 30
    page = admin.get(reverse("rule_edit", args=[rule.pk])).content.decode()
    assert "Schválení garanty genetiky" in page and "čeká na garanta" in page
    assert "napříč metodikami" in page and "Genetika + Spiroergometrie" in page
    assert "Výkon a trénink" in page and "Stránka pro garanta" in page
    # neznámý genotyp a okno mimo rozsah se nahlásí
    bad = {**data, "name": "Špatně", "r0_genotypes": "XY", "window_days": "400"}
    page = admin.post(reverse("rule_new"), bad, follow=True).content.decode()
    assert "nemá genotyp „XY“" in page and "0 až 365 dní" in page
    alone = {**data, "name": "Sám", "row_count": "1"}
    page = admin.post(reverse("rule_new"), alone, follow=True).content.decode()
    assert "nesmí v pravidle stát sám" in page
    assert not Rule.objects.filter(name__in=["Špatně", "Sám"]).exists()

    # přehled: filtr napříč metodikami a s genotypem, stav schválení
    _rule("jen_vo2", VO2_NAD_50, finding="VO2max je nad 50.")
    page = admin.get(reverse("rules_settings") + "?druh=genetika").content.decode()
    assert "Výkonnost a ACTN3" in page and "Pravidlo jen_vo2" not in page
    assert "čeká na garanta genetiky" in page and "s genotypem (1)" in page
    page = admin.get(reverse("rules_settings") + "?druh=napric").content.decode()
    assert "Výkonnost a ACTN3" in page and "Genetika + Spiroergometrie" in page
    assert "Pravidlo jen_vo2" in admin.get(reverse("rules_settings")).content.decode()

    # garant (bez oprávnění k pravidlům) schvaluje na stránce v Genetice
    guarantor = Client()
    guarantor.force_login(L["guarantor"])
    more = guarantor.get(reverse("genetics_testing")).content.decode()
    assert "Pravidla, která spojují gen s testem" in more and "Ke schválení" in more
    url = reverse("rule_genetics", args=[rule.pk])
    page = guarantor.get(url).content.decode()
    assert "Schválit za Výkon a trénink" in page and "prošly kontrolou" in page
    guarantor.post(url, {"akce": "schvalit"})
    rule.refresh_from_db()
    assert souvislosti.genetics_ready(rule)
    page = guarantor.get(url).content.decode()
    assert "Vzít schválení zpět" in page and "schválil(a)" in page
    assert "genetika schválena" in admin.get(reverse("rules_settings")).content.decode()
    guarantor.post(url, {"akce": "zrusit"})
    rule.refresh_from_db()
    assert rule.genetics_approvals == []
    # správce garantem není – schválit nemůže; laborant bez nastavení pravidel stránku nevidí
    admin.post(url, {"akce": "schvalit"})
    rule.refresh_from_db()
    assert rule.genetics_approvals == []
    _, stranger = _account(L["org"], "cizi", Role.LAB, genetics=True)
    assert stranger.get(url).status_code == 403


def test_zkouska_pravidla_s_genotypem_jen_s_pristupem_ke_genetice(laborator):  # noqa: F811
    L = laborator
    rule = _genetic_rule()
    _release_genetics(L)
    _, methodologist = _account(L["org"], "metodik_sportu", Role.METHODOLOGIST,
                                settings_sports=True, all_sports=True, genetics=False)
    page = methodologist.get(reverse("rule_test", args=[rule.pk])).content.decode()
    assert "zkoušku na datech klientů spouští jen účet s přístupem ke genetice" in page
    assert "Sedí u" not in page and TEXT_GENETIKA not in page
    page = methodologist.get(reverse("rules_settings")).content.decode()
    assert "Počet nálezů pravidla s genotypem vidí jen" in page
    # s přístupem ke genetice: co se sešlo i proč nesedí
    _, admin = _account(L["org"], "spravce", Role.ADMIN)
    page = admin.get(reverse("rule_test", args=[rule.pk])).content.decode()
    assert "Sedí u <strong>1</strong>" in page and TEXT_GENETIKA in page
    assert "Genetika · genetická zpráva" in page and "CT (RX)" in page
    rule.condition = {"all": [{"genotype": "rs1815739", "in": ["TT"]}, VO2_NAD_50]}
    rule.save()
    page = admin.get(reverse("rule_test", args=[rule.pk])).content.decode()
    assert "genotyp ACTN3 (rs1815739) je CT (RX), podmínka chce TT" in page


def test_prenos_katalogu_nese_okno_a_schvaleni_bez_uctu(laborator):  # noqa: F811
    from apps.catalog import transfer

    L = laborator
    rule = _genetic_rule(window=21)
    souvislosti.approve(rule, L["guarantor"])
    data = transfer.export_catalog()
    (item,) = [r for r in data["pravidla"] if r["code"] == "actn3_vo2"]
    assert item["window_days"] == 21
    (approval,) = item["genetics_approvals"]
    assert "kdo" not in approval and approval["oblast"] == "vykon" and approval["jmeno"]
    Rule.objects.filter(pk=rule.pk).update(window_days=0, genetics_approvals=[])
    transfer.import_catalog(json.loads(json.dumps(data, default=str)))
    rule.refresh_from_db()
    assert rule.window_days == 21 and souvislosti.genetics_ready(rule)
    # přenesené schválení (jen jméno) vezme zpět garant té oblasti se stejným jménem
    assert souvislosti.withdraw_approval(rule, L["guarantor"]) == 1
