"""
Pravidlo jednou větou (Metodika testování → Pravidla, docs/pravidla.md).

- formulář je věta „Když [ukazatel] [je menší než] [hodnota], napiš do zprávy [nález]
  a doporuč [doporučení]“; prázdný název a prázdný text nálezu doplní aplikace z věty,
  stejný název podruhé dostane volný kód;
- odkud hranice je: článek, nebo vlastní zkušenost jednou větou (krok Zdroje ji počítá,
  přehled ji ukáže; volba článku zkušenost smaže);
- chyby ve větě jsou řečené slovy věty;
- složitější podmínka (asymetrie, změna, dotazník, genotyp, víc podmínek, strana) je ve
  staviteli; pravidlo, které větou napsat nejde, se otevře ve staviteli; formulář bez volby
  (starší skripty) dál pracuje se stavitelem;
- z hranice v podkladech článku se pravidlo předvyplní (ukazatel článku, operátor, hodnota,
  článek jako zdroj s větou z článku, text nálezu i s významem hranice);
- zkušenost jde do nové verze pravidla i do přenosu katalogu.
"""

from datetime import date

from django.urls import reverse

from apps.catalog import answers, transfer
from apps.catalog.models import MetricDef
from apps.core.models import Role
from apps.evidence.models import Article
from apps.rules import engine
from apps.rules.models import Rule
from apps.subjects.models import Subject
from tests.test_pravidla_nastaveni import _catalog, _measure, _user, org  # noqa: F401

URL = "/nastaveni/pravidla/nove/"


def _sentence(**extra):
    """Formulář tak, jak ho pošle prohlížeč s jednoduchou větou."""
    data = {"podminka": "veta", "s_metric": "cmj_vyska", "s_op": "<", "s_value": "30",
            "finding_template": "", "recommendation_template": "Zařadit plyometrii.",
            "sport": "", "zdroj": "zkusenost",
            "zkusenost": "Z 40 měření juniorů v naší laboratoři: pod 30 cm častěji zranění.",
            "name": "", "code": "", "severity": "medium", "load_restriction": "on",
            "window_days": "", "duvod_zmeny": "", "zapnout_hned": "", "nra_count": "1",
            "nra0_article": "", "nra0_note": "",
            # skrytý stavitel se posílá také – při větě se nepoužije
            "row_count": "1", "r0_kind": "asymmetry", "r0_metric": "*", "r0_op": ">",
            "r0_value": "10", "group": "all"}
    data.update(extra)
    return data


def test_pravidlo_jednou_vetou_se_zkusenosti(org):  # noqa: F811
    user, client = _user(org, Role.ADMIN, "spravce")
    sport, protocol, _, height = _catalog(org)
    page = client.get(URL).content.decode()
    for text in ("Pravidlo jednou větou", "Když", "napiš do zprávy", "a doporuč",
                 "Odkud hranice je", "Z vlastní zkušenosti", "Další možnosti",
                 'name="podminka" value="veta"', "je menší než"):
        assert text in page, text

    response = client.post(URL, _sentence())
    rule = Rule.objects.get()
    assert response.status_code == 302
    # název, kód a text nálezu doplnila aplikace z věty; podmínka je hodnota ukazatele
    assert (rule.name, rule.code) == ("Výška výskoku pod 30 cm", "vyska_vyskoku_pod_30_cm")
    assert rule.condition == {"metric": "cmj_vyska", "op": "<", "value": 30}
    assert rule.finding_template == "{metric} {value_txt} cm je pod hranicí {threshold_txt} cm."
    assert rule.recommendation_template == "Zařadit plyometrii."
    assert rule.experience.startswith("Z 40 měření juniorů")
    assert not rule.rule_articles.exists() and not rule.is_active
    # přehled ukáže zkušenost jako zdroj; ukazatel tím má odpověď, kdy zpráva upozorní
    assert "data-zkusenost" in client.get(reverse("rules_settings")).content.decode()
    assert not answers.result(user, height).answers["upozorneni"]
    client.post(reverse("rule_edit", args=[rule.pk]), {"akce": "zapnout", "duvod": "ověřeno"})
    assert answers.result(user, height).answers["upozorneni"]
    # nález ve zprávě: věta s čísly
    subject = Subject.objects.create(organization=org, code="FTVS-0001", sport=sport, sex="M")
    session = _measure(org, subject, protocol, date(2026, 3, 1), height, 28.5)
    engine.evaluate_session(session)
    assert rule.findings.get().text == "Výška výskoku 28,5 cm je pod hranicí 30,0 cm."
    # stejná věta podruhé (třeba pro jiný sport): kód se doplní, neodmítne se
    client.post(URL, _sentence(sport=str(sport.pk)))
    assert Rule.objects.get(applies_to_sport=sport).code == "vyska_vyskoku_pod_30_cm_2"
    # u uloženého pravidla se formulář otevře zase jako věta
    page = client.get(reverse("rule_edit", args=[rule.pk]))
    assert page.context["data"]["mode"] == "veta"
    assert (page.context["data"]["s_metric"], page.context["data"]["s_value"]) == ("cmj_vyska",
                                                                                  "30")
    assert page.context["data"]["source"] == "zkusenost"


def test_chyby_ve_vete_jsou_receny_slovy_vety(org):  # noqa: F811
    _, client = _user(org, Role.ADMIN, "spravce")
    _catalog(org)
    for extra, error in ((dict(s_metric=""), "Ve větě vyberte ukazatel."),
                         (dict(s_value=""), "Ve větě doplňte hodnotu"),
                         (dict(s_value="hodně"), "Hodnota ve větě musí být číslo"),
                         (dict(zkusenost=""), "Napište jednou větou, z jaké zkušenosti")):
        text = client.post(URL, _sentence(**extra), follow=True).content.decode()
        assert error in text, error
        assert "Doplňte název" not in text and "Podmínka 1" not in text
    assert not Rule.objects.exists()


def test_slozitejsi_podminka_ve_staviteli(org):  # noqa: F811
    _, client = _user(org, Role.ADMIN, "spravce")
    _catalog(org)
    # stavitel (podminka=stavitel): asymetrie všech ukazatelů – věta ji neumí
    client.post(URL, _sentence(podminka="stavitel", finding_template="Rozdíl stran {index_txt} %.",
                               zdroj="clanek", zkusenost="už neplatí"))
    rule = Rule.objects.get()
    assert rule.condition == {"asymmetry": "*", "op": ">", "value": 10}
    assert rule.name == "asymetrie všech ukazatelů > 10 %" and rule.experience == ""
    page = client.get(reverse("rule_edit", args=[rule.pk]))
    html = page.content.decode()
    assert page.context["data"]["mode"] == "stavitel" and not page.context["sentence_ok"]
    assert 'name="podminka" value="stavitel"' in html and "Zpět na jednoduchou větu" in html
    # vnořená podmínka (any uvnitř all) se otevře ve staviteli jako JSON, ne jako prázdná věta
    nested = Rule.objects.create(
        organization=org, code="vnorena", name="Vnořená", finding_template="Nález.",
        condition={"all": [{"metric": "cmj_vyska", "op": "<", "value": 30},
                           {"any": [{"metric": "ir_er_pomer", "op": "<", "value": 1},
                                    {"asymmetry": "*", "op": ">", "value": 15}]}]})
    page = client.get(reverse("rule_edit", args=[nested.pk]))
    assert page.context["data"]["json_mode"] and page.context["data"]["mode"] == "stavitel"
    assert 'name="podminka" value="stavitel"' in page.content.decode()
    # bez textu nálezu stavitel neuloží – větu sám nevymyslí
    text = client.post(URL, _sentence(podminka="stavitel", finding_template=""),
                       follow=True).content.decode()
    assert "Doplňte text nálezu" in text and Rule.objects.count() == 2


def test_pravidlo_z_hranice_clanku(org):  # noqa: F811
    _, client = _user(org, Role.ADMIN, "spravce")
    _, _, _, height = _catalog(org)
    quote = "Athletes jumping below 30 cm had a higher injury rate."
    article = Article.objects.create(
        title="Jump height and injuries", authors="Novák J.", journal="J Sports Sci",
        year=2024, doi="10.1234/vyskok", status=Article.Status.APPROVED,
        ai_podklady={"prahy": [
            {"velicina": "výška výskoku", "druh": "hodnota", "operator": "<", "prah": 30,
             "jednotka": "cm", "vyznam": "vyšší riziko zranění", "citace": quote},
            {"velicina": "asymetrie", "druh": "asymetrie", "operator": ">", "prah": 15,
             "jednotka": "%", "vyznam": "nad 15 % riziko", "citace": "Asymmetry above 15 %."},
            {"velicina": "skok z místa", "druh": "hodnota", "operator": ">=", "prah": 45.5,
             "jednotka": "cm", "vyznam": "o 10 % rychlejší start",
             "citace": "Jumps of 45.5 cm or more."}]})
    article.metrics.add(height)
    page = client.get(reverse("article_edit", args=[article.pk])).content.decode()
    link = f"{URL}?clanek={article.pk}&amp;hranice=0"
    assert "data-pravidlo-z-hranice" in page and link in page

    data = client.get(f"{URL}?clanek={article.pk}&hranice=0").context["data"]
    assert (data["mode"], data["s_metric"], data["s_op"], data["s_value"]) == (
        "veta", "cmj_vyska", "<", "30")
    assert data["finding_template"] == ("{metric} {value_txt} cm je pod hranicí "
                                        "{threshold_txt} cm. Vyšší riziko zranění.")
    assert data["source"] == "clanek"
    assert data["new_articles"] == [{"article": str(article.pk), "note": quote}]
    assert quote in data["reason"]
    # význam s číslem do textu nálezu nejde; asymetrie jde do stavitele
    data = client.get(f"{URL}?clanek={article.pk}&hranice=1").context["data"]
    assert data["mode"] == "stavitel" and data["rows"][0]["kind"] == "asymmetry"
    assert data["rows"][0]["value"] == "15" and data["finding_template"] == ""
    # název nesedí, článek má jediný ukazatel → ten; význam s číslem do nálezu nejde
    data = client.get(f"{URL}?clanek={article.pk}&hranice=2").context["data"]
    assert (data["s_metric"], data["s_op"], data["s_value"]) == ("cmj_vyska", ">=", "45,5")
    assert data["finding_template"] == ("{metric} {value_txt} cm je na hranici nebo nad ní "
                                        "{threshold_txt} cm.")
    # neexistující hranice: prázdný formulář
    assert client.get(f"{URL}?clanek={article.pk}&hranice=7").context["data"]["s_metric"] == ""

    # uložení předvyplněného formuláře: pravidlo s článkem jako zdrojem, cesta zpět k článku
    response = client.post(URL, _sentence(
        finding_template="{metric} {value_txt} cm je pod hranicí {threshold_txt} cm.",
        zdroj="clanek", nra0_article=str(article.pk), nra0_note=quote, clanek=str(article.pk)))
    rule = Rule.objects.get()
    assert response.url.startswith(reverse("rule_edit", args=[rule.pk]) + f"?clanek={article.pk}")
    assert list(rule.rule_articles.values_list("article", "relevance_note")) == [
        (article.pk, quote)]
    assert rule.experience == ""
    # víc ukazatelů a žádný se nejmenuje jako veličina: ukazatel vybere metodik
    article.metrics.add(MetricDef.objects.get(code="ir_er_pomer"))
    data = client.get(f"{URL}?clanek={article.pk}&hranice=2").context["data"]
    assert data["s_metric"] == "" and data["s_value"] == "45,5"
    # článek, který není zařazený, tlačítko nemá
    article.status = Article.Status.SUGGESTED
    article.save()
    page = client.get(reverse("article_edit", args=[article.pk])).content.decode()
    assert "data-pravidlo-z-hranice" not in page


def test_zkusenost_v_nove_verzi_a_v_prenosu(org):  # noqa: F811
    _, client = _user(org, Role.ADMIN, "spravce")
    _catalog(org)
    client.post(URL, _sentence(zapnout_hned="on"))
    rule = Rule.objects.get()
    assert rule.is_active
    # změna hranice platného pravidla = nová verze; zkušenost jde s ní
    edit = reverse("rule_edit", args=[rule.pk])
    client.post(edit, _sentence(s_value="28", duvod_zmeny="přísnější hranice",
                                name=rule.name))
    new = Rule.objects.get(status=Rule.Status.ACTIVE)
    assert new.version == 2 and new.condition["value"] == 28
    assert new.experience == rule.experience
    # přenos katalogu: zkušenost tam i zpět
    data = transfer.export_catalog()
    item = next(r for r in data["pravidla"] if r["version"] == 2)
    assert item["experience"] == rule.experience
    Rule.objects.filter(pk=new.pk).update(experience="")
    transfer.import_catalog(data)
    new.refresh_from_db()
    assert new.experience == rule.experience
    # volba „z článku“ zkušenost smaže (jen u verze bez podstatné změny)
    client.post(reverse("rule_edit", args=[new.pk]), _sentence(
        s_value="28", zdroj="clanek", name=new.name))
    new.refresh_from_db()
    assert new.experience == "" and new.version == 2
