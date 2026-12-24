"""
Podklady pro pravidla a poznatky: při zpracování článku (krok 1) AI vypíše z celého
textu hranice pro rozhodnutí a poznatky s doslovnou větou; aplikace věty hned ověří
(na rozdělení slov a interpunkci nezáleží) a uloží je k článku – uložení formuláře je
nesmaže. Po zařazení článku jedno tlačítko navrhne pravidla i poznatky z podkladů,
i když PDF v aplikaci uložené není. Na stránce pravidla a poznatků vede odkaz zpět.
"""

import json

import pytest
from django.test import Client

from apps.catalog import transfer
from apps.catalog.models import Ability, MetricDef
from apps.core import access
from apps.core.models import Role, User
from apps.evidence import ai_draft, insight_ai
from apps.evidence.models import Article, Insight, InsightRun
from apps.rules import ai as rules_ai
from apps.rules.models import Rule, RuleArticle, RuleSuggestionRun
from apps.subjects.models import Sport
from tests.test_clanky_ai import NIC, ODPOVED, _admin, _form, _pdf, media  # noqa: F401
from tests.test_llm import mereni, model  # noqa: F401  (fixtury)

SENTENCE = "Players with an IR/ER ratio below 0.75 were associated with shoulder pain during the season."
TRAINING = "Eight weeks of external rotation training improved the IR/ER ratio in all players."
TEXT = (["Twelve male competitive tennis players volunteered (age 17.2 years).",
         "Players with an IR/ER ratio below 0.75 were associ-",          # slovo rozdělené v PDF
         "ated with shoulder pain during the season.",
         "Serve velocity correlated with shoulder internal rotation (r = 0.67).",
         TRAINING, "Limitations: small sample, isometric testing only."] * 3
        + ["References", "Smith J 2001"])

THRESHOLD = {"velicina": "Poměr IR/ER", "druh": "hodnota", "operator": "<", "prah": 0.75,
             "jednotka": "", "vyznam": "vyšší riziko bolesti ramene", "citace": SENTENCE}
INSIGHT = {"druh": "trenink", "schopnost": "síla ramene",
           "zjisteni": "Osm týdnů tréninku zevní rotace zlepšilo poměr IR/ER u 12 tenistů.",
           "pro_klienta": "Trénink zevní rotace ramene pomáhá vyrovnat sílu ramene.",
           "citace": TRAINING}
CTENI = {**ODPOVED, "mereno": [], "prahy": [
    THRESHOLD,
    {**THRESHOLD, "prah": 0.8},                                            # hranice ve větě není
    {**THRESHOLD, "velicina": "Síla", "operator": "≥", "prah": 50,
     "citace": "Strength above 50 N always prevents injuries in every player."},   # věta není
    {**THRESHOLD, "operator": "="},                                        # neplatný zápis
], "poznatky": [
    INSIGHT,
    {**INSIGHT, "druh": "nároky", "citace": "Serve speed is the only thing that matters."},
    {**INSIGHT, "druh": "jiný"},                                           # neznámý druh
]}

RULE_REPLY = {"pravidla": [{
    "nazev": "Nízký poměr IR/ER", "druh": "hodnota", "ukazatel": "ir_er_ratio", "operator": "<",
    "prah": 0.75, "sport": "", "zavaznost": "medium",
    "text_nalezu": "Poměr IR/ER {value_txt} je pod hranicí {threshold_txt}.",
    "text_doporuceni": "Zvážit posílení zevních rotátorů ramene.",
    "citace": SENTENCE.upper().rstrip("."),        # velikost písmen ani tečka na konci nevadí
    "populace": "tenisté, muži, n = 12", "proc": "Nízký poměr souvisel s bolestí ramene."}]}


def _ability():
    return Ability.objects.get_or_create(code="rameno", organization=None, defaults={
        "name": "Síla a vyváženost ramene", "client_text": "Síla ramene."})[0]


def _basis(**extra):
    return {"prahy": [THRESHOLD], "poznatky": [INSIGHT], "zahozeno": [], "model": "m",
            "zdroj": ai_draft.SOURCE_PDF, "vytvoreno": "2026-12-01T10:00:00", **extra}


def _approved(**extra):
    return Article.objects.create(
        title="Shoulder rotation ratio in tennis", year=2021, status=Article.Status.APPROVED,
        abstract="Isokinetic testing of tennis players. Other results were not significant.",
        key_finding="Poměr IR/ER pod 0,75 souvisel s bolestí ramene.", **extra)


# --- krok 1: podklady z celého textu -------------------------------------------------------

def test_podklady_z_celeho_textu_preziji_ulozeni(mereni, model, media):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    article = Article.objects.create(title="Shoulder rotation ratio in tennis", year=2021,
                                     authors="Novak P", journal="J Sports Sci")
    model.replies = [json.dumps(CTENI, ensure_ascii=False), NIC]
    admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai", pdf_soubor=_pdf(TEXT)))
    system = model.requests[0]["body"]["messages"][0]["content"]
    assert '"prahy"' in system and '"poznatky"' in system and "opiš z textu přesně" in system

    article.refresh_from_db()
    basis = article.ai_podklady
    assert [t["prah"] for t in basis["prahy"]] == [0.75]       # rozdělené slovo nevadí
    assert [i["druh"] for i in basis["poznatky"]] == ["trenink"]
    assert basis["zdroj"] == ai_draft.SOURCE_PDF and basis["model"] == "testovaci-model"
    reasons = [d["duvod"] for d in basis["zahozeno"]]
    assert reasons == ["hranice 0.8 ve větě není", "věta v textu článku není",
                       "věta v textu článku není"]
    assert "prahy" not in article.ai_draft and "poznatky" not in article.ai_draft
    assert not article.pdf                                     # PDF se neukládalo

    html = admin.get(f"/clanky/{article.pk}/").content.decode()
    assert "Podklady z celého textu článku" in html and html.count("data-hranice") == 1
    assert "data-poznatek-podklad" in html and "Zahozeno kontrolou: 3" in html
    assert "Poměr IR/ER</strong>" in html and SENTENCE in html
    assert "půjde, až bude článek zařazený" in html              # sám, jakmile se z něj něco použije
    assert "Navrhnout pravidla a poznatky</button>" not in html

    admin.post(f"/clanky/{article.pk}/", _form(article))      # kurátor uloží formulář
    article.refresh_from_db()
    assert article.ai_draft is None and article.ai_podklady == basis

    # nové zpracování jen z abstraktu podklady z celého textu nepřepíše
    article.abstract = "Short abstract without any threshold for decisions at all."
    article.save()
    model.replies = [json.dumps({**ODPOVED, "mereno": [], "prahy": [], "poznatky": []}), NIC]
    admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai", jen_abstrakt="1"))
    article.refresh_from_db()
    assert article.ai_podklady == basis and article.ai_draft["podklady_ponechany"]
    # i podklady bez data (třeba z katalogu jiné verze) se ponechají
    Article.objects.filter(pk=article.pk).update(ai_podklady={**basis, "vytvoreno": ""})
    model.replies = [json.dumps({**ODPOVED, "mereno": [], "prahy": [], "poznatky": []}), NIC]
    admin.post(f"/clanky/{article.pk}/", _form(article, akce="ai", jen_abstrakt="1"))
    article.refresh_from_db()
    assert article.ai_podklady["prahy"] == basis["prahy"]


def test_cteni_hranic_a_poznatku():
    data = ai_draft.parse_reply(json.dumps(CTENI))
    assert [t["operator"] for t in data["prahy"]] == ["<", "<", ">="]   # „=“ vypadne, ≥ → >=
    assert data["prahy"][2]["prah"] == 50 and data["prahy"][0]["prah"] == 0.75
    assert [i["druh"] for i in data["poznatky"]] == ["trenink", "naroky"]
    assert ai_draft._thresholds([{"operator": "<", "prah": "pod", "citace": "x"},
                                 {"operator": "<", "prah": "nan", "citace": "x"},
                                 {"operator": "<", "prah": 1}, "nic"]) == []
    assert ai_draft.threshold_in(0.75, "a ratio below 75 % of body mass")   # 0,75 = 75 %
    assert ai_draft.threshold_in(15, "asymmetry above 0.15 was common")
    assert not ai_draft.threshold_in(0.8, SENTENCE)
    # kontrola věty u návrhů pravidel a poznatků: rozdělené slovo, uvozovky a pomlčky z PDF
    assert rules_ai._quote_in("were associated with “shoulder pain” – during",
                              "ratio were associ-\nated with \"shoulder pain\" - during the")
    assert not rules_ai._quote_in("were associated with knee pain", "were associated with pain")
    assert not rules_ai._quote_in("...", "cokoli")


def test_text_podkladu_pro_model(mereni):  # noqa: F811
    article = _approved(ai_podklady=_basis())
    rules_text = ai_draft.basis_text(article, "prahy")
    assert rules_text.startswith("HRANICE Z ČLÁNKU (vypsala je AI z celého textu článku")
    assert "- Poměr IR/ER < 0.75 – vyšší riziko bolesti ramene" in rules_text
    assert f"  Věta: {SENTENCE}" in rules_text and TRAINING not in rules_text
    insight_text = ai_draft.basis_text(article, "poznatky")
    assert "POZNATKY Z ČLÁNKU" in insight_text and "co funguje v tréninku: síla ramene" in insight_text
    assert ai_draft.basis_text(Article(title="x"), "prahy") == ""
    odd = Article(title="z katalogu jiné verze", ai_podklady={"prahy": [{"velicina": "x"}, "nic",
                                                                        {"citace": SENTENCE}]})
    assert ai_draft.basis_text(odd, "prahy").count("Věta:") == 1    # bez věty se nepoužije

    assert not ai_draft.nothing_in_basis(article, "prahy")
    empty = _approved(ai_podklady=_basis(prahy=[], poznatky=[]))
    assert ai_draft.nothing_in_basis(empty, "prahy") and ai_draft.nothing_in_basis(empty, "poznatky")
    from_abstract = _approved(ai_podklady=_basis(prahy=[], zdroj=ai_draft.SOURCE_ABSTRACT))
    assert not ai_draft.nothing_in_basis(from_abstract, "prahy")   # z abstraktu – zkusí se znovu
    assert not ai_draft.nothing_in_basis(Article(title="bez podkladů"), "prahy")


# --- návrhy pravidel a poznatků z podkladů --------------------------------------------------

def test_navrhy_z_podkladu_jednim_tlacitkem(mereni, model):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    _ability()
    article = _approved(ai_podklady=_basis())                 # PDF uložené není
    html = admin.get(f"/clanky/{article.pk}/").content.decode()
    assert f'action="/clanky/{article.pk}/pravidla-a-poznatky/"' in html
    assert "Navrhnout pravidla a poznatky</button>" in html

    model.replies = [json.dumps(RULE_REPLY), json.dumps({"poznatky": [
        {"druh": "trenink", "schopnost": "rameno", "sport": "", "zjisteni": INSIGHT["zjisteni"],
         "pro_klienta": INSIGHT["pro_klienta"], "citace": TRAINING}]})]
    response = admin.post(f"/clanky/{article.pk}/pravidla-a-poznatky/", follow=True)
    assert response.redirect_chain[-1][0] == f"/clanky/{article.pk}/#pravidla-poznatky"
    assert len(model.requests) == 2                            # pravidla, pak poznatky
    rules_prompt = model.requests[0]["body"]["messages"][1]["content"]
    assert "HRANICE Z ČLÁNKU" in rules_prompt and SENTENCE in rules_prompt
    assert "POZNATKY Z ČLÁNKU" not in rules_prompt
    assert "vycházej hlavně z nich" in model.requests[0]["body"]["messages"][0]["content"]
    insight_prompt = model.requests[1]["body"]["messages"][1]["content"]
    assert "POZNATKY Z ČLÁNKU" in insight_prompt and TRAINING in insight_prompt

    rule = Rule.objects.get(name="Nízký poměr IR/ER")
    assert rule.status == Rule.Status.PROPOSED and rule.condition["value"] == 0.75
    assert RuleArticle.objects.filter(rule=rule, article=article).exists()
    assert rule.ai["zdroj_textu"] == "podklady z textu článku + abstrakt"
    insight = Insight.objects.get(article=article)
    assert insight.status == Insight.Status.PROPOSED and insight.quote == TRAINING

    html = response.content.decode()
    messages = " ".join(str(m) for m in response.context["messages"])
    assert "Pravidla: Hotovo: 1 návrh" in messages and "Poznatky:" in messages
    assert "data-vysledek-navrhu" in html and "1 návrh" in html
    assert f'href="/nastaveni/pravidla/{rule.pk}/?clanek={article.pk}"' in html
    assert "návrh – vypnuté" in html and INSIGHT["pro_klienta"] in html

    # stránka pravidla: cesta zpět k článku i po schválení
    page = admin.get(f"/nastaveni/pravidla/{rule.pk}/?clanek={article.pk}").content.decode()
    assert "data-zpet-k-clanku" in page and f'href="/clanky/{article.pk}/#pravidla-poznatky"' in page
    assert f'name="clanek" value="{article.pk}"' in page
    decided = admin.post(f"/nastaveni/pravidla/{rule.pk}/", {"akce": "zapnout",
                                                            "duvod": "Ověřený práh.",
                                                            "clanek": article.pk})
    assert decided.url == f"/nastaveni/pravidla/{rule.pk}/?clanek={article.pk}#stav"
    rule.refresh_from_db()
    assert rule.is_active
    # stránka poznatků článku: cesta zpět
    insights_page = admin.get(f"/clanky/poznatky/?clanek={article.pk}&stav=vse").content.decode()
    assert "data-zpet-k-clanku" in insights_page
    assert f'href="/clanky/{article.pk}/#pravidla-poznatky"' in insights_page


def test_bez_hranic_v_celem_textu_se_model_nevola(mereni, model):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    article = _approved(ai_podklady=_basis(prahy=[], poznatky=[]))
    html = admin.get(f"/clanky/{article.pk}/").content.decode()
    assert "AI v celém textu článku nenašla hranici pro rozhodnutí ani poznatek" in html
    admin.post(f"/clanky/{article.pk}/pravidla-a-poznatky/")
    assert model.requests == []                                # nic nového by nevzniklo
    rule_run = RuleSuggestionRun.objects.get(article=article)
    insight_run = InsightRun.objects.get(article=article)
    assert rule_run.status == "hotovo" and rule_run.proposed == 0
    assert "žádnou hranici pro rozhodnutí nenašla" in rule_run.notes[0]["text"]
    assert "žádný poznatek nenašla" in insight_run.notes[0]["text"]
    html = admin.get(f"/clanky/{article.pk}/").content.decode()
    assert "žádnou hranici pro rozhodnutí nenašla" in html and "0 návrhů" in html


def test_hromadne_navrhy_berou_nejdriv_clanky_s_hranicemi(mereni, model):  # noqa: F811
    _, session = mereni
    ratio = MetricDef.objects.get(code="ir_er_ratio")
    sport = Sport.objects.create(organization=session.organization, code="tenis", name="Tenis")
    nothing = _approved(ai_podklady=_basis(prahy=[], poznatky=[]), evidence_level="meta")
    plain = _approved(evidence_level="meta")                  # bez podkladů – zkusí se abstrakt
    with_threshold = _approved(ai_podklady=_basis(zdroj=ai_draft.SOURCE_ABSTRACT),
                               evidence_level="case")
    for article in (nothing, plain, with_threshold):
        article.metrics.add(ratio)
        article.sports.add(sport)
    assert rules_ai.topic_articles(ratio) == [with_threshold, plain]
    assert insight_ai.waiting_articles(sport) == [with_threshold, plain]

    plain.metrics.clear()
    with_threshold.metrics.clear()
    admin = User.objects.create(username="sp2", organization=session.organization,
                                role=Role.ADMIN)
    with pytest.raises(rules_ai.SuggestError, match="hranici pro rozhodnutí neuvádějí"):
        rules_ai.start(user=admin, metric=ratio)
    assert model.requests == []


def test_kdo_a_kdy_smi_navrhovat(mereni, model):  # noqa: F811
    _, session = mereni
    admin = _admin(session)
    waiting = Article.objects.create(title="Nezařazený", year=2020, ai_podklady=_basis())
    response = admin.post(f"/clanky/{waiting.pk}/pravidla-a-poznatky/", follow=True)
    assert "jen ze zařazeného článku" in " ".join(str(m) for m in response.context["messages"])
    assert not RuleSuggestionRun.objects.exists()

    curator = User.objects.create(username="kurator", organization=session.organization,
                                  role=Role.METHODOLOGIST)
    access.grant(curator, configured=True, articles=True, settings_sports=False,
                 settings_tests=False)
    client = Client()
    client.force_login(curator)
    article = _approved(ai_podklady=_basis())
    html = client.get(f"/clanky/{article.pk}/").content.decode()
    assert "navrhuje správce nebo metodik s nastavením testů nebo sportů" in html
    assert "Navrhnout pravidla a poznatky</button>" not in html
    response = client.post(f"/clanky/{article.pk}/pravidla-a-poznatky/", follow=True)
    assert "navrhuje správce nebo metodik s nastavením testů nebo sportů" in " ".join(
        str(m) for m in response.context["messages"])
    assert not RuleSuggestionRun.objects.exists() and model.requests == []
    # metodik produktu (nastavení testů) navrhovat smí – o svých výsledcích rozhoduje sám
    access.grant(curator, settings_tests=True)
    access.forget(curator)
    assert "Navrhnout pravidla a poznatky</button>" in client.get(
        f"/clanky/{article.pk}/").content.decode()


def test_stav_navrhu_na_strance_clanku(mereni):  # noqa: F811
    user, session = mereni
    admin = _admin(session)
    article = _approved()
    url = f"/clanky/{article.pk}/pravidla-a-poznatky/stav/"
    rules_run = RuleSuggestionRun.objects.create(organization=session.organization,
                                                 article=article, model="m")
    insights_run = InsightRun.objects.create(organization=session.organization,
                                             article=article, model="m")
    assert admin.get(url).content.decode().startswith("navrhuje pravidla · 0 min")
    page = admin.get(f"/clanky/{article.pk}/").content.decode()
    assert "data-navrhy-bezi" in page and "Navrhnout pravidla a poznatky</button>" not in page
    RuleSuggestionRun.objects.filter(pk=rules_run.pk).update(status="hotovo")
    assert admin.get(url).content.decode().startswith("navrhuje poznatky")
    InsightRun.objects.filter(pk=insights_run.pk).update(status="hotovo")
    done = admin.get(url)
    assert done["HX-Refresh"] == "true" and done.content == b""


def test_podklady_v_prenosu_katalogu(mereni):  # noqa: F811
    _, session = mereni
    article = _approved(ai_podklady=_basis())
    data = transfer.export_catalog()
    item = next(a for a in data["clanky"] if a["title"] == article.title)
    assert item["ai_podklady"]["prahy"][0]["citace"] == SENTENCE
    assert "ai_draft" not in item and "pdf" not in item

    # soubor bez podkladů (jiný počítač je nemá) podklady nesmaže
    item["ai_podklady"] = None
    transfer.import_catalog(data, default_org=session.organization)
    article.refresh_from_db()
    assert article.ai_podklady["prahy"][0]["prah"] == 0.75
    # soubor s podklady je doplní
    Article.objects.filter(pk=article.pk).update(ai_podklady=None)
    item["ai_podklady"] = _basis(poznatky=[])
    transfer.import_catalog(data, default_org=session.organization)
    article.refresh_from_db()
    assert article.ai_podklady["poznatky"] == [] and article.ai_podklady["prahy"]
