"""
Návrhy pravidel pomocí AI (apps.rules.ai): jen ze zařazených článků, kontrola
v kódu (zápis, práh v doslovné větě, čísla v textech), varování a zkouška na
posledních testovacích dnech, uložení jako návrh se zdrojem; schválení s důvodem,
odmítnutí do historie, opakovaný běh stejné nenavrhne; oprávnění a soukromí.
"""

import json
from datetime import date

import pytest
from django.urls import reverse

from apps.core import access
from apps.core.models import Role
from apps.evidence.models import Article
from apps.reports import llm
from apps.rules import ai, versions
from apps.rules.models import Rule, RuleArticle, RuleSuggestionRun
from apps.subjects.models import Sport, Subject
from tests.test_pravidla_nastaveni import _catalog, _measure, _user, org  # noqa: F401

Status = Rule.Status
SENTENCE = ("Players with an IR/ER ratio below 0.75 at 210 deg/s had a higher risk of "
            "shoulder injury during the season.")
VALID = {"nazev": "Nízký poměr IR/ER", "druh": "hodnota", "ukazatel": "ir_er_pomer",
         "operator": "<", "prah": 0.75, "rychlost": 210, "sport": "florbal",
         "zavaznost": "medium",
         "text_nalezu": "Poměr IR/ER {value_txt} při {speed_txt} °/s je pod {threshold_txt}.",
         "text_doporuceni": "Zvážit posílení zevních rotátorů ramene.",
         "citace": SENTENCE, "populace": "házenkáři, muži 18–30 let, n = 40",
         "proc": "Nízký poměr souvisí s rizikem zranění ramene."}


@pytest.fixture
def lab(org, monkeypatch):  # noqa: F811
    sport, protocol, ratio, height = _catalog(org)
    article = Article.objects.create(
        title="Shoulder rotation ratio and injury risk", authors="Novák J, Svoboda P",
        year=2021, status=Article.Status.APPROVED, abstract=f"Background text. {SENTENCE} "
        "Other results were not significant.", key_finding="Poměr IR/ER pod 0,75 – vyšší riziko.")
    article.metrics.add(ratio)
    article.sports.add(sport)
    draft = Article.objects.create(title="Unapproved study", year=2020,
                                   status=Article.Status.SUGGESTED,
                                   abstract="Ratio below 0.5 means trouble for everybody here.")
    draft.metrics.add(ratio)
    for code, value in (("FTVS-0001", 0.70), ("FTVS-0002", 0.90)):
        subject = Subject.objects.create(organization=org, code=code, sport=sport, sex="M")
        _measure(org, subject, protocol, date(2026, 3, 1), ratio, value, speed=210)
    asked = []
    reply = {"pravidla": [VALID]}

    def fake_chat(messages, *, model=None, temperature=None, timeout=None):
        asked.append(messages)
        return llm.LLMReply(text=json.dumps(reply["pravidla"] if isinstance(reply["pravidla"], str)
                                            else {"pravidla": reply["pravidla"]}),
                            model="test", seconds=1)

    monkeypatch.setattr(llm, "blocked_reason", lambda: "")
    monkeypatch.setattr(llm, "is_enabled", lambda: True)
    monkeypatch.setattr(llm, "chat", fake_chat)
    return {"org": org, "sport": sport, "ratio": ratio, "article": article, "draft": draft,
            "asked": asked, "reply": reply}


def test_navrh_z_clanku_kontrola_a_ulozeni(lab):
    admin, client = _user(lab["org"], Role.ADMIN, "spravce")
    lab["reply"]["pravidla"] = [
        VALID,
        {**VALID, "nazev": "Jiný práh", "prah": 0.8},                         # práh ve větě není
        {**VALID, "nazev": "Cizí ukazatel", "ukazatel": "neexistuje"},       # mimo katalog
        {**VALID, "nazev": "Čísla v textu", "prah": 0.75, "operator": "<=",
         "text_nalezu": "Poměr je pod 0,75."},                              # čísla mimo pole
        {**VALID, "nazev": "Vymyšlená věta", "operator": ">",
         "citace": "Ratio above 0.75 at 210 deg/s is always dangerous for players."},
    ]
    response = client.post(reverse("rules_ai_start"), {"clanek": lab["article"].pk})
    assert response.status_code == 302
    run = RuleSuggestionRun.objects.get()
    assert run.status == "hotovo" and run.proposed == 1 and run.articles == 1
    reasons = " | ".join(d["duvod"] for d in run.discarded)
    assert "práh 0.8 v citované větě není" in reasons and "„neexistuje“ v katalogu není" in reasons
    assert "čísla mimo pole" in reasons and "citovaná věta v článku není" in reasons

    rule = Rule.objects.get()
    assert rule.status == Status.PROPOSED and rule.applies_to_sport == lab["sport"]
    assert rule.condition == {"metric": "ir_er_pomer", "op": "<", "value": 0.75,
                              "where": {"speed": 210}}
    assert rule.contraindication == {"load_restriction": True}
    assert rule.proposed_by == admin and rule.proposed_by_name == "návrh AI (test)"
    assert rule.ai["citace"] == SENTENCE and rule.ai["zkouska"] == {"sedi": 1, "dnu": 2}
    assert rule.ai["zdroj_textu"] == "abstrakt"
    link = RuleArticle.objects.get(rule=rule)
    assert link.article == lab["article"] and SENTENCE[:40] in link.relevance_note

    # model dostal článek a katalog, nic o sportovcích
    prompt = json.dumps(lab["asked"][0], ensure_ascii=False)
    assert "ir_er_pomer" in prompt and "below 0.75" in prompt and "florbal" in prompt
    assert "FTVS-0001" not in prompt and "0.7" not in prompt.replace("0.75", "")

    # fronta Návrhy AI: karta s citací a zkouškou; v tabulce pravidel návrh není
    page = client.get(reverse("rules_settings"))
    html = page.content.decode()
    assert "1 k rozhodnutí" in html and "sedí u 1 z 2 posledních testovacích dnů" in html
    assert "Players with an IR/ER ratio below 0.75" in html and "Schválit – bude platné" in html
    assert rule not in page.context["rules"] and "zahozené kontrolou: 4" in html
    # náhled textu: práh a rychlost z podmínky, hodnota sportovce jen jako zástupný údaj
    assert "Poměr IR/ER ‹hodnota› při 210 °/s je pod 0,75." in html


def test_zvenku_navrh_vznikne_ale_na_datech_se_nezkousi(lab, settings):
    """Vnější vchod (internet): k testovacím dnům se nedostane, návrh to o sobě řekne."""
    from tests.test_vchody import _client, outer

    admin, inside = _user(lab["org"], Role.ADMIN, "spravce")
    with outer(settings):
        client = _client(admin)
        response = client.post(reverse("rules_ai_start"), {"clanek": lab["article"].pk})
        assert response.status_code == 302
        run = RuleSuggestionRun.objects.get()
        assert run.status == RuleSuggestionRun.Status.DONE, run.error
        assert run.proposed == 1
        rule = Rule.objects.get(status=Status.PROPOSED)
        assert rule.ai["zkouska"] == {"sedi": 0, "dnu": 0, "jen_v_laboratori": True}
        assert ai.NOT_TRIED in rule.ai["varovani"]
        assert not [w for w in rule.ai["varovani"] if "nesedlo" in w or "žádné testovací" in w]
        page = client.get(reverse("rules_settings")).content.decode()
        assert "Zkouška: neproběhla (návrh vznikl přes internet)" in page
        assert "zatím žádné testovací dny" not in page
        page = client.get(reverse("rule_edit", args=[rule.pk])).content.decode()
        assert "zkouška při návrhu: neproběhla (návrh vznikl přes internet)" in page
    # v laboratoři se tentýž článek zkouší na testovacích dnech jako dřív
    rule.delete()
    RuleSuggestionRun.objects.all().delete()
    inside.post(reverse("rules_ai_start"), {"clanek": lab["article"].pk})
    rule = Rule.objects.get(status=Status.PROPOSED)
    assert rule.ai["zkouska"] == {"sedi": 1, "dnu": 2}
    assert ai.NOT_TRIED not in rule.ai["varovani"]


def test_schvaleni_odmitnuti_a_opakovany_beh(lab):
    _, client = _user(lab["org"], Role.ADMIN, "spravce")
    start = reverse("rules_ai_start")
    client.post(start, {"clanek": lab["article"].pk})
    rule = Rule.objects.get()
    decide = reverse("rule_ai_decide", args=[rule.pk])
    text = client.post(decide, {"akce": "schvalit", "duvod": ""}, follow=True).content.decode()
    rule.refresh_from_db()
    assert rule.status == Status.PROPOSED and "proč návrh schvalujete" in text
    client.post(decide, {"akce": "schvalit", "duvod": "práh ověřen, sedí na florbal"})
    rule.refresh_from_db()
    assert rule.status == Status.ACTIVE and rule.decision_reason == "práh ověřen, sedí na florbal"

    # stejný návrh podruhé: pravidlo už existuje → zahodí se
    client.post(start, {"clanek": lab["article"].pk})
    last = RuleSuggestionRun.objects.first()
    assert last.proposed == 0 and last.discarded[0]["duvod"] == "stejné pravidlo už existuje"

    # jiný návrh odmítnout – zůstane v historii a příště se nenavrhne
    lab["reply"]["pravidla"] = [{**VALID, "nazev": "Přísnější", "operator": "<="}]
    client.post(start, {"clanek": lab["article"].pk})
    other = Rule.objects.get(status=Status.PROPOSED)
    client.post(reverse("rule_ai_decide", args=[other.pk]),
                {"akce": "odmitnout", "duvod": "zbytečně přísné"})
    other.refresh_from_db()
    assert other.status == Status.REJECTED and other.decision_reason == "zbytečně přísné"
    page = client.get(reverse("rules_settings"))
    assert "Odmítnuté návrhy (1)" in page.content.decode()
    assert other not in page.context["rules"]
    client.post(start, {"clanek": lab["article"].pk})
    assert RuleSuggestionRun.objects.first().discarded[0]["duvod"] == "stejný návrh už byl odmítnut"


def test_upraveny_navrh_zustane_ve_fronte_s_podklady(lab):
    admin, client = _user(lab["org"], Role.ADMIN, "spravce")
    client.post(reverse("rules_ai_start"), {"clanek": lab["article"].pk})
    v1 = Rule.objects.get()
    v2, bumped, _ = versions.change(v1, {"severity": "high"}, user=admin)
    assert bumped and v2.status == Status.PROPOSED and v2.ai["upraveno"] is True
    assert v2.ai["citace"] == SENTENCE and v2.rule_articles.get().article == lab["article"]
    page = client.get(reverse("rules_settings"))
    assert [r.pk for r in page.context["proposals"]] == [v2.pk]
    # na stránce pravidla jsou podklady AI; zapnout jde jen s důvodem
    edit = reverse("rule_edit", args=[v2.pk])
    assert "Podklady návrhu AI" in client.get(edit).content.decode()
    client.post(edit, {"akce": "zapnout", "duvod": ""})
    v2.refresh_from_db()
    assert v2.status == Status.PROPOSED
    client.post(edit, {"akce": "zapnout", "duvod": "upraveno a ověřeno"})
    v2.refresh_from_db()
    assert v2.status == Status.ACTIVE


def test_pro_ukazatel_jen_zarazene_clanky(lab):
    _, client = _user(lab["org"], Role.ADMIN, "spravce")
    assert ai.topic_articles(metric=lab["ratio"]) == [lab["article"]]
    client.post(reverse("rules_ai_start"), {"ukazatel": lab["ratio"].pk})
    run = RuleSuggestionRun.objects.get()
    assert run.metric == lab["ratio"] and run.articles == 1 and run.proposed == 1
    prompts = json.dumps(lab["asked"], ensure_ascii=False)
    assert "Shoulder rotation ratio" in prompts and "Unapproved study" not in prompts
    # z nezařazeného článku návrh nejde
    text = client.post(reverse("rules_ai_start"), {"clanek": lab["draft"].pk},
                       follow=True).content.decode()
    assert "jen ze zařazeného článku" in text and RuleSuggestionRun.objects.count() == 1


def test_bez_prahu_v_clanku_nic_a_chyba_modelu_se_zapise(lab, monkeypatch):
    _, client = _user(lab["org"], Role.ADMIN, "spravce")
    lab["reply"]["pravidla"] = []
    client.post(reverse("rules_ai_start"), {"clanek": lab["article"].pk})
    run = RuleSuggestionRun.objects.get()
    assert run.proposed == 0 and "nenašel práh" in run.notes[0]["text"]

    def broken(*args, **kwargs):
        raise llm.LLMError("Model není dostupný.")

    monkeypatch.setattr(llm, "chat", broken)
    client.post(reverse("rules_ai_start"), {"clanek": lab["article"].pk})
    run = RuleSuggestionRun.objects.first()
    assert run.status == "hotovo" and "Model není dostupný" in run.notes[0]["text"]
    monkeypatch.setattr(llm, "is_enabled", lambda: False)
    text = client.post(reverse("rules_ai_start"), {"clanek": lab["article"].pk},
                       follow=True).content.decode()
    assert "Jazykový model není zapnutý" in text


def test_opravneni_metodika_a_laboranta(lab):
    hockey = Sport.objects.create(organization=lab["org"], code="hokej", name="Hokej")
    eva, client = _user(lab["org"], Role.METHODOLOGIST, "metodik_florbal")
    acc = access.grant(eva, settings_sports=True, all_sports=False)
    acc.sports.set([lab["sport"]])
    access.forget(eva)
    _, lab_client = _user(lab["org"], Role.LAB, "laborant")
    start = reverse("rules_ai_start")
    assert lab_client.post(start, {"clanek": lab["article"].pk}).status_code == 403
    # obecná pravidla (bez sportu) ani cizí sport metodik florbalu nespouští
    text = client.post(start, {"ukazatel": lab["ratio"].pk}, follow=True).content.decode()
    assert "Vyberte sport ze svého rozsahu" in text
    text = client.post(start, {"ukazatel": lab["ratio"].pk, "sport": hockey.pk},
                       follow=True).content.decode()
    assert "Vyberte sport ze svého rozsahu" in text and not RuleSuggestionRun.objects.exists()
    # pro florbal ano; návrh florbalu schválí, návrh hokeje ne
    client.post(start, {"ukazatel": lab["ratio"].pk, "sport": lab["sport"].pk})
    rule = Rule.objects.get()
    assert rule.applies_to_sport == lab["sport"]
    foreign = Rule.objects.create(organization=lab["org"], code="cizi", name="Hokejové",
                                  applies_to_sport=hockey, status=Status.PROPOSED,
                                  condition={"metric": "ir_er_pomer", "op": "<", "value": 0.5},
                                  finding_template="Pod {threshold_txt}.", ai={"citace": "x"})
    assert client.post(reverse("rule_ai_decide", args=[foreign.pk]),
                       {"akce": "schvalit", "duvod": "ne"}).status_code == 403
    client.post(reverse("rule_ai_decide", args=[rule.pk]), {"akce": "schvalit", "duvod": "ano"})
    rule.refresh_from_db()
    assert rule.status == Status.ACTIVE and rule.decided_by == eva
