"""
Co jsme v článku našli (Články → článek, docs/clanky.md, docs/metodika.md).

- nálezy AI (hodnoty skupin, chyba měření, hranice, zjištění) odpovídají na čtyři otázky
  u výsledku; u každého Použít, Upravit, Nepoužít, najednou Použít vše;
- co se použije, hned platí ve zprávách, když za výsledek odpovídá ten, kdo klikl – a je
  u toho kdo, kdy a podle které věty článku; od ostatních je to návrh;
- Vrátit záznam vyřadí a dřívější hodnoty zase platí; historie zůstane;
- vlastní informace: co AI nenašla, doplní člověk (i s větou, kterou aplikace v textu ověří),
  nebo poznámka jen pro laboratoř;
- Hotovo ukáže, kolik vět zpráva u výsledků umí, a vede dál;
- nové zpracování článku rozhodnutí neztratí; hodnoty se převedou na naše jednotky.
Smyšlená data.
"""

import pytest
from django.urls import reverse

from apps.catalog import norms, thresholds
from apps.catalog.models import ChangeThreshold, MetricDef, Norm
from apps.core.models import AuditLog, User
from apps.evidence import ai_draft, findings
from apps.evidence.models import Article
from apps.evidence.steps import waiting_step
from apps.rules.models import Rule
from tests.test_metodika_vysledek import _article, _client, lab  # noqa: F401  (fixtura)

ACTIVE = Norm.Status.ACTIVE


def _page(article):
    return reverse("article_findings", args=[article.pk])


def _found(lab, article, user="eva"):  # noqa: F811
    article = Article.objects.get(pk=article.pk)
    return {f.kind if f.kind != "srovnani" else f"srovnani{f.item['pohlavi']}": f
            for f in findings.found_in(article, User.objects.get(pk=lab[user].pk))}


def _post(client, article, action, found=None, **data):
    if found is not None:
        data["nalez"] = found.key
    return client.post(_page(article), {"akce": action, **data}, follow=True)


# --- použít ---------------------------------------------------------------------------------------

def test_nalezy_odpovidaji_na_otazky_a_pouziti_hned_plati(lab):  # noqa: F811
    eva, article, metric = _client(lab["eva"]), _article(), lab["height"]
    page = eva.get(_page(article)).content.decode()
    assert "Co jsme v článku našli" in page and "5 věcí do zpráv" in page
    for text in ("Je to hodně, nebo málo?", "Je změna skutečná?", "Kdy má zpráva upozornit",
                 "Co doporučit", "Ženy 18–30 let: 31,2 ± 4,4 cm", "Chyba měření 2,6 cm",
                 "Pod 25 cm: častější zranění nohou", "u výsledku Výška výskoku",
                 "Women jumped 31.2 ± 4.4 cm."):
        assert text in page, text

    found = _found(lab, article)
    _post(eva, article, "pouzit", found["srovnaniF"])
    norm = Norm.objects.get()
    assert (norm.status, norm.mean, norm.sd, norm.sex, norm.article) == (
        ACTIVE, 31.2, 4.4, "F", article)
    assert norm.decided_by == lab["eva"] and "Women jumped 31.2" in norm.detail
    _post(eva, article, "pouzit", found["zmena"])
    metric.refresh_from_db()
    assert metric.mdc == 2.6 and ChangeThreshold.objects.get().article == article
    _post(eva, article, "pouzit", found["hranice"])
    rule = Rule.objects.get()
    assert rule.is_active and rule.condition == {"metric": "cmj_height", "op": "<", "value": 25}
    assert rule.rule_articles.get().article == article
    # doporučení se připojí k upozornění výsledku (nová verze pravidla)
    _post(eva, article, "pouzit", found["doporuceni"])
    rule = Rule.objects.get(status="platna")
    assert rule.recommendation_template == "Výskok zlepší plyometrický trénink."
    assert rule.version == 2

    states = {k: f.state for k, f in _found(lab, article).items()}
    assert states == {"srovnaniF": "pouzito", "srovnaniM": "", "zmena": "pouzito",
                      "hranice": "pouzito", "doporuceni": "pouzito"}
    page = eva.get(_page(article)).content.decode()
    assert page.count(">použito</span>") == 4 and "Eva Metodička" in page
    article.refresh_from_db()
    assert metric in article.metrics.all()
    assert AuditLog.objects.filter(detail__akce="pouzit").count() == 4


def test_pouzit_vse_a_hotovo_rekne_co_zprava_umi(lab):  # noqa: F811
    eva, article, metric = _client(lab["eva"]), _article(status="suggested"), lab["height"]
    assert waiting_step()["count"] == 1 and article.short_cite in waiting_step()["text"]
    html = _post(eva, article, "pouzit-vse").content.decode()
    assert "Použito: 5 nálezů." in html
    assert Norm.objects.filter(status=ACTIVE).count() == 2 and Rule.objects.filter(
        status="platna").count() == 1
    done = _post(eva, article, "hotovo")
    html = done.content.decode()
    assert done.redirect_chain[-1][0] == _page(article) + "?hotovo=1"
    assert "Použito: 5 věcí" in html and "zpráva umí 3 ze 4 vět" in html
    assert "chybí: co číslo znamená" in html
    assert done.context["next_url"] == reverse("result_setup", args=[metric.pk]) + "?otazka=popis"
    # článek je v knihovně a na nikoho nečeká
    article.refresh_from_db()
    assert article.status == Article.Status.APPROVED and waiting_step()["done"]
    assert article.nalezy["hotovo"]["kdo"] == "Eva Metodička"
    assert "použito u výsledku Výška výskoku" in eva.get("/clanky/").content.decode()


def test_knihovna_v_odpovednostech_pocita_jen_prectene_neprosle(lab):  # noqa: F811
    """Články, které nikdo nečetl, na nikoho nečekají – jen přečtené bez rozhodnutí."""
    from apps.catalog.responsibility import library_row

    Article.objects.create(title="Jen v knihovně", year=2020)
    row = library_row(lab["admin"])
    assert row.cells == {"total": 1, "waiting": 0} and not row.gaps
    article = _article(status="suggested")
    row = library_row(lab["admin"])
    assert row.cells == {"total": 2, "waiting": 1}
    assert [(g.text, g.url) for g in row.gaps] == [
        ("Přečtené články, u kterých zbývá říct, co použít: 1.", _page(article))]
    page = _client(lab["admin"]).get(reverse("responsibilities")).content.decode()
    assert "článků v knihovně: 2" in page and "zařazení" not in page
    _post(_client(lab["eva"]), article, "hotovo")
    assert not library_row(lab["admin"]).gaps


def test_znovu_precteny_clanek_zase_ceka(lab, monkeypatch):  # noqa: F811
    """Hotovo platí pro to, co se přečetlo; nové nálezy zase čekají a rozhodnutí zůstanou."""
    eva, article = _client(lab["eva"]), _article()
    _post(eva, article, "pouzit", _found(lab, article)["zmena"])
    _post(eva, article, "hotovo")
    article.refresh_from_db()
    assert not findings.is_waiting(article) and waiting_step()["count"] is None
    # ani když ho správce v Podrobnostech článku vrátí mezi navržené
    article.status = Article.Status.SUGGESTED
    assert not findings.is_waiting(article)

    basis = article.ai_podklady
    added = {"velicina": "Výška výskoku", "skupina": "senioři", "prumer": 20, "sd": 3,
             "vek_od": 60, "jednotka": "cm", "citace": "Older adults 20 ± 3 cm."}
    monkeypatch.setattr(ai_draft, "write", lambda *a, **k: {
        **basis, "referencni_hodnoty": [*basis["referencni_hodnoty"], added],
        "hlavni_zjisteni": "Výskok se liší podle věku.", "zdroj": ai_draft.SOURCE_PDF})
    monkeypatch.setattr(ai_draft, "write_topics", lambda *a, **k: {})
    ai_draft.process(article.pk, "model", "text", ai_draft.SOURCE_PDF)
    article.refresh_from_db()
    assert findings.is_waiting(article) and waiting_step()["count"] == 1
    states = {f.quote: f.state for f in findings.found_in(article, lab["eva"])}
    assert states["The MDC95 was 2.6 cm."] == "pouzito"
    assert states["Older adults 20 ± 3 cm."] == ""


def test_nepouzit_a_vratit_obnovi_drivejsi_hodnoty(lab):  # noqa: F811
    eva, metric = _client(lab["eva"]), lab["height"]
    before = norms.propose(metric, user=lab["eva"], organization=lab["org"], sex="F", age_min=18,
                           age_max=30, mean=29.0, sd=4.0,
                           source_citation="Starší studie, 2010, vzorek 60 žen")
    norms.activate(before, user=lab["eva"], reason="první")
    thresholds.set_value(metric, "mdc", 3.0, user=lab["eva"], citation="starší", reason="první",
                         source_kind=ChangeThreshold.SourceKind.EXPERT)
    article = _article()
    page = eva.get(_page(article)).content.decode()
    assert "nahradí 29 ± 4" in page.replace("29,0 ± 4,0", "29 ± 4") and "nahradí 3 cm" in page
    found = _found(lab, article)
    _post(eva, article, "pouzit", found["srovnaniF"])
    _post(eva, article, "pouzit", found["zmena"])
    before.refresh_from_db()
    assert before.status == Norm.Status.REPLACED

    found = _found(lab, article)
    _post(eva, article, "vratit", found["srovnaniF"])
    _post(eva, article, "vratit", found["zmena"])
    before.refresh_from_db()
    metric.refresh_from_db()
    assert before.status == ACTIVE and metric.mdc == 3.0
    assert Norm.objects.get(article=article).status == Norm.Status.RETIRED     # v historii
    assert all(f.open for f in _found(lab, article).values())

    # nepoužít: nenabízí se ani na stránce výsledku, vrátit jde
    _post(eva, article, "nepouzit", found["srovnaniM"])
    state = _found(lab, article)["srovnaniM"]
    assert state.state == "nepouzito" and state.who == "Eva Metodička"
    offered = [f.title for f in findings.for_metric(metric, lab["eva"], parts=(findings.GROUPS,))]
    assert offered == ["Ženy 18–30 let: 31,2 ± 4,4 cm"]
    _post(eva, article, "vratit", state)
    assert _found(lab, article)["srovnaniM"].open


def test_vratit_doporuceni_a_hranici(lab):  # noqa: F811
    eva, article = _client(lab["eva"]), _article()
    # samotné doporučení bez upozornění nemá kde být – aplikace řekne, co udělat dřív
    html = _post(eva, article, "pouzit", _found(lab, article)["doporuceni"]).content.decode()
    assert "Nejdřív použijte hranici nebo hodnoty skupiny" in html
    # s hodnotami skupiny z něj vznikne upozornění „horší než běžné rozmezí“
    _post(eva, article, "pouzit", _found(lab, article)["srovnaniF"])
    _post(eva, article, "pouzit", _found(lab, article)["doporuceni"])
    rule = Rule.objects.get()
    assert rule.condition == {"z": "cmj_height", "op": "<", "value": -0.6745}
    _post(eva, article, "pouzit", _found(lab, article)["hranice"])
    _post(eva, article, "vratit", _found(lab, article)["doporuceni"])
    texts = Rule.objects.filter(status="platna").values_list("recommendation_template", flat=True)
    assert not any("plyometrický" in t for t in texts)
    _post(eva, article, "vratit", _found(lab, article)["hranice"])
    assert not Rule.objects.filter(status="platna", condition__metric="cmj_height").exists()


def test_druhe_upozorneni_na_stejnou_stranu_jen_vedome(lab):  # noqa: F811
    """Použít vše nepřidá k platnému upozornění druhé; u nálezu je to napsané a jde to vědomě."""
    eva, article, metric = _client(lab["eva"]), _article(), lab["height"]
    eva.post(reverse("result_setup", args=[metric.pk]) + "?otazka=upozorneni", {
        "akce": "pouzit", "operator": "<", "prah": "22", "doporuceni": "Odraz."})
    assert "výsledek už upozorňuje, když je menší než 22 cm" in eva.get(_page(article)
                                                                       ).content.decode()
    html = _post(eva, article, "pouzit-vse").content.decode()
    assert "Použito: 4 nálezy." in html and "Chcete-li obě, dejte Použít u nálezu." in html
    assert "O jedné věci jste ještě nerozhodli, vrátit se k ní můžete kdykoli." in html
    assert Rule.objects.filter(status="platna").count() == 1
    _post(eva, article, "pouzit", _found(lab, article)["hranice"])
    assert Rule.objects.filter(status="platna").count() == 2


def test_clanek_zvenku_od_zacatku_do_konce(lab, settings):  # noqa: F811
    """Vnější vchod (metodik doma): nálezy, použití, vlastní informace i Hotovo bez dat sportovců."""
    from tests.test_vchody import _client as outer_client
    from tests.test_vchody import outer

    article = _article()
    with outer(settings):
        eva = outer_client(lab["eva"])
        for step in ({"akce": "pouzit-vse"},
                     {"akce": "doplnit", "druh": "poznamka", "text": "Hodí se pro nábor."},
                     {"akce": "vratit", "nalez": _found(lab, article)["zmena"].key},
                     {"akce": "hotovo"}):
            response = eva.post(_page(article), step, follow=True)
            assert response.status_code == 200, step
            assert "data-jen-v-laboratori" not in response.content.decode(), step
        assert "zpráva umí" in response.content.decode()
        assert eva.get("/clanky/").status_code == 200
        assert eva.get(reverse("method_settings")).status_code == 200
    assert Norm.objects.filter(status=ACTIVE).count() == 2


# --- upravit a vlastní informace -------------------------------------------------------------------

def test_upravit_nalez_a_pouzit(lab):  # noqa: F811
    eva, article = _client(lab["eva"]), _article()
    found = _found(lab, article)["srovnaniF"]
    form = {"vysledek": lab["power"].pk, "pohlavi": "F", "vek_od": "20", "vek_do": "35",
            "prumer": "31", "sd": "4,5", "n": "100", "sport": "0"}
    for change, text in (({"sd": ""}, "Doplňte rozptyl"), ({"vysledek": ""}, "Vyberte, kterého")):
        assert text in _post(eva, article, "upravit", found, **{**form, **change}).content.decode()
    assert not Norm.objects.exists()
    _post(eva, article, "upravit", found, **form)
    norm = Norm.objects.get()
    assert (norm.metric, norm.mean, norm.sd, norm.age_min, norm.age_max) == (
        lab["power"], 31.0, 4.5, 20, 35)
    again = next(f for f in findings.found_in(Article.objects.get(), lab["eva"])
                 if f.key == found.key)
    assert again.state == "pouzito" and again.title == "Ženy 20–35 let: 31 ± 4,5 W/kg"
    # upravit použité: dosavadní přestane platit, platí nové
    _post(eva, article, "upravit", again, **{**form, "prumer": "32"})
    norm.refresh_from_db()
    assert norm.status == Norm.Status.RETIRED and Norm.objects.get(status=ACTIVE).mean == 32


@pytest.mark.parametrize("kind", ["srovnani", "zmena", "hranice", "doporuceni", "vyznam"])
def test_vlastni_informace(lab, kind):  # noqa: F811
    eva, metric = _client(lab["eva"]), lab["height"]
    article = _article(ai_podklady=None, abstract="Jump height in youth was 25.1 cm (SD 3.2).")
    fields = {"srovnani": {"pohlavi": "M", "vek_od": "12", "vek_do": "15", "prumer": "25,1",
                           "sd": "3,2"},
              "zmena": {"mdc": "2,2"}, "hranice": {"operator": "<", "prah": "20",
                                                   "doporuceni": "Odraz."},
              "doporuceni": {"text": "Zařadit odrazy."},
              "vyznam": {"text": "Souvisí se zrychlením."}}
    if kind == "doporuceni":                    # doporučení patří k upozornění výsledku
        eva.post(reverse("result_setup", args=[metric.pk]) + "?otazka=upozorneni", {
            "akce": "pouzit", "operator": "<", "prah": "20", "doporuceni": "Síla."})
    html = _post(eva, article, "doplnit", druh=kind, vysledek=metric.pk,
                 citace="Jump height in youth was 25.1 cm (SD 3.2).", **fields[kind]
                 ).content.decode()
    assert "použito u výsledku Výška výskoku" in html and "vaše informace" in html
    metric.refresh_from_db()
    if kind == "srovnani":
        assert Norm.objects.get(status=ACTIVE).article == article
    elif kind == "zmena":
        assert metric.mdc == 2.2
    elif kind == "hranice":
        assert Rule.objects.get().rule_articles.get().article == article
    elif kind == "doporuceni":
        assert Rule.objects.get(status="platna").recommendation_template == "Síla. Zařadit odrazy."
    else:
        assert metric.athlete_text == "Souvisí se zrychlením."
    article.refresh_from_db()
    item = article.nalezy["vlastni"][0]
    assert item["overeno"] and item["kdo"] == "Eva Metodička"
    # odebrat: pryč je informace i to, co z ní platilo
    found = findings.found_in(article, lab["eva"])[0]
    _post(eva, article, "odebrat", found)
    article.refresh_from_db()
    metric.refresh_from_db()
    assert not article.nalezy["vlastni"] and not Norm.objects.filter(status=ACTIVE).exists()
    assert metric.mdc is None and "Souvisí" not in metric.athlete_text


def test_vlastni_informace_neoverena_veta_poznamka_a_chyby(lab):  # noqa: F811
    eva, article, metric = _client(lab["eva"]), _article(ai_podklady=None), lab["height"]
    html = _post(eva, article, "doplnit", druh="zmena", vysledek=metric.pk, mdc="2",
                 citace="This sentence is not there.").content.decode()
    assert "tahle věta v textu článku není" in html
    # poznámka zůstane u článku, do zpráv nejde
    html = _post(eva, article, "doplnit", druh="poznamka", text="Ptát se na protokol."
                 ).content.decode()
    article.refresh_from_db()
    assert "Poznámka je u článku uložená." in html
    assert article.curator_note == "Ptát se na protokol."
    assert len(article.nalezy["vlastni"]) == 1
    for data, text in (({"druh": "cizi"}, "Vyberte, co chcete doplnit"),
                       ({"druh": "zmena", "mdc": "2"}, "Vyberte výsledek"),
                       ({"druh": "vyznam", "vysledek": metric.pk, "text": " "}, "Napište větu"),
                       ({"druh": "poznamka"}, "Napište poznámku")):
        assert text in _post(eva, article, "doplnit", **data).content.decode(), data


# --- kdo rozhoduje ----------------------------------------------------------------------------------

def test_kdo_za_vysledek_neodpovida_jen_navrhne(lab):  # noqa: F811
    jan, eva, article, metric = (_client(lab["jan"]), _client(lab["eva"]), _article(),
                                 lab["height"])
    page = jan.get(_page(article)).content.decode()
    assert "Použít = navrhnout; rozhodne Eva Metodička." in page
    html = _post(jan, article, "pouzit", _found(lab, article, "jan")["srovnaniF"]).content.decode()
    assert "navrženo. Rozhodne Eva Metodička" in html
    norm = Norm.objects.get()
    assert norm.status == Norm.Status.PROPOSED and norm.proposed_by == lab["jan"]
    _post(jan, article, "pouzit", _found(lab, article, "jan")["zmena"])
    metric.refresh_from_db()
    assert metric.mdc is None                                      # zpráva návrh nepoužívá
    # Eva návrh vidí u výsledku i u článku a jedním kliknutím ho přijme
    compare = eva.get(reverse("result_setup", args=[metric.pk]) + "?otazka=srovnani"
                      ).context["compare"]
    assert "návrh (Jan Novák)" in [c.note for c in compare.literature]
    _post(eva, article, "pouzit", _found(lab, article)["srovnaniF"])
    norm.refresh_from_db()
    assert norm.status == ACTIVE and norm.decided_by == lab["eva"]
    # rozhodnuté už Jan nevrátí; laborant nemění nic
    html = _post(jan, article, "vratit", _found(lab, article, "jan")["srovnaniF"]).content.decode()
    norm.refresh_from_db()
    assert norm.status == ACTIVE and "rozhoduje Eva Metodička" in html
    laborant = _client(lab["laborant"])
    assert "data-pouzit" not in laborant.get(_page(article)).content.decode()
    _post(laborant, article, "pouzit", _found(lab, article)["srovnaniM"])
    assert not Norm.objects.filter(sex="M").exists()


# --- čtení čísel ------------------------------------------------------------------------------------

def test_jednotky_chyba_ze_sem_a_co_nejde(lab):  # noqa: F811
    article = _article(ai_podklady={
        "referencni_hodnoty": [
            {"velicina": "Výška výskoku", "skupina": "ženy", "prumer": 0.312, "sd": 0.044,
             "jednotka": "m", "citace": "0.312 m"},
            {"velicina": "Výška výskoku", "skupina": "junioři", "prumer": 300, "sd": 40,
             "jednotka": "kcal", "citace": "300 kcal"},
            {"velicina": "Výška výskoku", "skupina": "dívky", "prumer": 28, "jednotka": "cm",
             "citace": "28 cm"},
            {"velicina": "Něco jiného", "skupina": "muži", "prumer": 5, "sd": 1,
             "jednotka": "W/kg", "citace": "5 W/kg"}],
        "spolehlivost": [{"velicina": "Výška výskoku", "statistika": "SEM", "hodnota": 1.0,
                          "jednotka": "cm", "citace": "SEM 1.0 cm"},
                         {"velicina": "Výkon", "statistika": "ICC", "hodnota": 0.9,
                          "jednotka": "", "citace": "ICC 0.90"}]})
    found = findings.found_in(article, lab["eva"])
    by_quote = {f.quote: f for f in found}
    assert by_quote["0.312 m"].title == "Ženy: 31,2 ± 4,4 cm"
    assert "přepočteno z m" in by_quote["0.312 m"].notes
    assert "převod neznám" in by_quote["300 kcal"].problem and not by_quote["300 kcal"].ready
    assert "neuvádí rozptyl" in by_quote["28 cm"].problem
    assert by_quote["5 W/kg"].metric is None                        # výsledek vybere člověk
    sem = by_quote["SEM 1.0 cm"]
    assert sem.item["mdc"] == pytest.approx(2.772, abs=1e-3)      # 1,96 × √2 × SEM
    assert sem.title == "Chyba měření 2,772 cm (spočítáno ze SEM 1)"
    assert len(found) == 5                                        # samotné ICC na chybu nestačí
    # výsledek se vybere přímo u nálezu
    eva = _client(lab["eva"])
    page = eva.get(_page(article)).content.decode()
    assert "Kterého výsledku se to týká?" in page
    html = _post(eva, article, "pouzit", by_quote["5 W/kg"], vysledek=lab["height"].pk
                 ).content.decode()
    assert "převod neznám" in html and not Norm.objects.exists()       # cm a W/kg
    _post(eva, article, "pouzit", by_quote["5 W/kg"], vysledek=lab["power"].pk)
    assert Norm.objects.get().metric == lab["power"]


def test_sport_z_clanku_plati_jen_pro_sport(lab):  # noqa: F811
    article = _article()
    article.ai_podklady["referencni_hodnoty"][0].update(sport="tenis")
    article.save()
    found = _found(lab, article)["srovnaniF"]
    assert found.sport == lab["tenis"] and "Tenis".lower() in found.title
    eva = _client(lab["eva"])
    assert "platí jen pro" in eva.get(_page(article)).content.decode()
    _post(eva, article, "pouzit", found)
    assert Norm.objects.get().sport == lab["tenis"]
    # přes Upravit jde použít pro všechny
    found = _found(lab, article)["srovnaniF"]
    _post(eva, article, "upravit", found, vysledek=lab["height"].pk, pohlavi="F", vek_od="18",
          vek_do="30", prumer="31,2", sd="4,4", sport="0")
    assert Norm.objects.get(status=ACTIVE).sport is None
    assert ("sport ve studii: tenis, platí pro všechny klienty"
            in eva.get(_page(article)).content.decode())


def test_sport_ktery_pracoviste_nema_nalez_rekne(lab):  # noqa: F811
    """Hodnoty hráček florbalu by platily všem – metodik to vidí dřív, než klikne."""
    article = _article()
    article.ai_podklady["referencni_hodnoty"][0].update(sport="florbal")
    article.save()
    found = _found(lab, article)["srovnaniF"]
    assert found.sport is None and found.title.startswith("Ženy 18–30 let, florbal")
    eva, note = _client(lab["eva"]), "sport ve studii: florbal, platí pro všechny klienty"
    assert note in eva.get(_page(article)).content.decode()
    question = reverse("result_setup", args=[lab["height"].pk]) + "?otazka=srovnani"
    assert note in eva.get(question).content.decode()
    _post(eva, article, "pouzit", found)
    norm = Norm.objects.get(status=ACTIVE)
    assert norm.sport is None and "Sport ve studii: florbal" in norm.detail


def test_nove_zpracovani_rozhodnuti_neztrati(lab):  # noqa: F811
    eva, article = _client(lab["eva"]), _article()
    _post(eva, article, "pouzit", _found(lab, article)["srovnaniF"])
    _post(eva, article, "nepouzit", _found(lab, article)["srovnaniM"])
    article.refresh_from_db()
    # model vypsal totéž znovu, v jiném pořadí a s jednou hodnotou navíc
    items = article.ai_podklady["referencni_hodnoty"]
    article.ai_podklady["referencni_hodnoty"] = [
        {**items[1]}, {"velicina": "Výška výskoku", "skupina": "senioři", "prumer": 20, "sd": 3,
                       "vek_od": 60, "jednotka": "cm", "citace": "Older adults 20 ± 3 cm."},
        {**items[0]}]
    article.save()
    states = {f.quote: f.state for f in findings.found_in(article, lab["eva"])}
    assert states["Women jumped 31.2 ± 4.4 cm."] == "pouzito"
    assert states["Men jumped 40.1 ± 5.2 cm."] == "nepouzito"
    assert states["Older adults 20 ± 3 cm."] == ""


def test_hodnota_zapsana_drive_jinudy_je_pouzita(lab):  # noqa: F811
    """Norma ze stejného článku založená v Normách se u článku nenabízí podruhé."""
    article = _article()
    norm = norms.propose(lab["height"], user=lab["admin"], organization=lab["org"], sex="F",
                         age_min=18, age_max=30, mean=31.2, sd=4.4, article=article,
                         source_citation="Novák J (2021). Jump height reference values.")
    assert _found(lab, article)["srovnaniF"].state == "navrh"
    norms.activate(norm, user=lab["admin"], reason="ok")
    found = _found(lab, article)["srovnaniF"]
    assert found.state == "pouzito" and found.record == norm
    # když ji někdo vyřadí v Normách, nález zase čeká
    norms.retire(Norm.objects.get(pk=norm.pk), user=lab["admin"], reason="chyba")
    assert _found(lab, article)["srovnaniF"].open


def test_smazany_nalez_a_neznama_akce(lab):  # noqa: F811
    eva, article = _client(lab["eva"]), _article()
    html = eva.post(_page(article), {"akce": "pouzit", "nalez": "ref-neexistuje"},
                    follow=True).content.decode()
    assert "Tenhle nález už v článku není" in html
    html = _post(eva, article, "neco", _found(lab, article)["zmena"]).content.decode()
    assert "Neznámá akce." in html
    assert not MetricDef.objects.get(pk=lab["height"].pk).mdc
