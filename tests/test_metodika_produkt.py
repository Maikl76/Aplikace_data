"""
Metodika testování jako tři místa – Produkty, Články, Další nastavení (docs/metodika.md).

- produkt má tři kroky: co klient dostane → které testy se měří → co zpráva řekne; seznam
  i stránka vedou jedním tlačítkem tam, kde se má pokračovat;
- co je hotové, počítají odpovědi na čtyři otázky u hlavních výsledků – z testů, které
  pracoviště opravdu měří (v produktech a bateriích), ne jen z baterií sportů;
- Další nastavení nabízí všechno ostatní; vypnuté části a na vnějším vchodu laboratorní
  stránky tam nejsou;
- článek jde založit podle DOI jedním polem; přečtené články čekají nahoře v seznamu.
Smyšlená data.
"""

import re

import pytest
from django.urls import reverse

from apps.catalog import answers, norms, steps, thresholds
from apps.catalog.models import MetricDef, Norm, Protocol, ProtocolMetric, TestKind
from apps.core.cestina import maly_zacatek, ze
from apps.core.models import AuditLog, Organization, User
from apps.evidence import lookup
from apps.evidence.models import Article
from tests.test_metodika_vysledek import _article, _client, lab  # noqa: F401  (fixtura)


def _detail(code="force_plate", step=""):
    return reverse("product_detail", args=[code]) + (f"?krok={step}" if step else "")


def _state(lab, code="force_plate", user="eva"):  # noqa: F811
    return answers.product(User.objects.get(pk=lab[user].pk), TestKind.objects.get(code=code))


# --- co je hotové ------------------------------------------------------------------------------------

def test_stav_produktu_pocita_odpovedi_ne_baterie(lab):  # noqa: F811
    """Testy produktu se počítají, i když nejsou v žádné baterii sportu."""
    assert set(steps.tests_in_use(lab["eva"])) == {lab["cmj"].pk, lab["grip"].pk}
    state = _state(lab)
    assert [r.metric.code for r in state.results] == ["cmj_height", "cmj_power"]    # jen hlavní
    assert (state.done, state.total, state.step, state.ready) == (0, 8, 3, False)
    assert state.status == "zpráva umí 0 z 8 vět"
    assert state.tests_text == "1 test, 2 hlavní výsledky"
    assert state.todo == "Výška výskoku: Co to číslo znamená?"
    MetricDef.objects.filter(code__startswith="cmj_").update(
        athlete_text="Popis.", mdc=2.0, own_data=True, no_alert=True)
    state = _state(lab)
    assert state.ready and state.status == "připraveno" and state.next_url == _detail(step=3)
    # naši klienti platí jako odpověď, jen když je pracoviště má zapnuté
    Organization.objects.update(reference_enabled=False)
    assert _state(lab).todo == "Výška výskoku: Je to hodně, nebo málo?"
    # norma bez použitelných hodnot odpověď není, s hodnotami ano
    norm = norms.propose(lab["height"], user=lab["admin"], organization=lab["org"], mean=30.0,
                         sd=4.0, source_citation="Studie, 2020, vzorek 80 dospělých")
    assert _state(lab).next_result.metric == lab["height"]          # návrh nestačí
    norms.activate(norm, user=lab["admin"], reason="ok")
    assert _state(lab).next_result.metric == lab["power"]


def test_kroky_produktu_podle_toho_co_chybi(lab):  # noqa: F811
    spiro = _state(lab, "spiro", "admin")
    assert not spiro.started and spiro.step == 1 and spiro.status == "bez testů"
    assert spiro.next_url == _detail("spiro", 1)
    TestKind.objects.filter(code="spiro").update(description="Test.", output="Zóny.")
    spiro = _state(lab, "spiro", "admin")
    assert spiro.started and spiro.step == 2 and spiro.next_url == _detail("spiro", 2)
    assert spiro.todo == "Vyberte testy, které do produktu patří."


# --- produkt krok za krokem -------------------------------------------------------------------------

def test_produkt_krok_za_krokem(lab):  # noqa: F811
    admin = _client(lab["admin"])
    page = admin.get(reverse("products")).content.decode()
    row = page.split('data-produkt="spiro"')[1].split("</li>")[0]
    assert "Začít" in row and f'href="{_detail("spiro", 1)}"' in row
    # 1. co klient dostane → rovnou testy
    response = admin.post(_detail("spiro"), {
        "akce": "upravit", "krok": "1", "dal": "1", "name": "Zátěžový test",
        "description": "Stupňovaný test.", "output": "Zóny."})
    assert response.url == _detail("spiro", 2)
    # 2. testy: aspoň jeden; test bez hlavního výsledku se zeptá, který to je
    html = admin.post(_detail("spiro"), {"akce": "testy"}, follow=True).content.decode()
    assert "Vyberte aspoň jeden test" in html
    ramp = Protocol.objects.create(organization=lab["org"], code="ramp", name="Rampový test",
                                   family="spiro")
    vo2 = MetricDef.objects.create(organization=lab["org"], code="vo2", name="VO2max",
                                   family="spiro", unit="ml/kg/min")
    ProtocolMetric.objects.create(protocol=ramp, metric=vo2)
    TestKind.objects.get(code="spiro").protocols.clear()
    response = admin.post(_detail("spiro"), {"akce": "testy", "testy": [ramp.pk]}, follow=True)
    html = response.content.decode()
    assert response.redirect_chain[-1][0] == _detail("spiro", 2)
    assert "Ještě vyberte hlavní výsledek: Rampový test." in html
    assert f'data-hlavni-vysledek="{ramp.pk}"' in html
    html = admin.post(_detail("spiro"), {"akce": "hlavni", "test": ramp.pk}, follow=True
                      ).content.decode()
    assert "Vyberte, který výsledek testu je hlavní." in html
    response = admin.post(_detail("spiro"), {"akce": "hlavni", "test": ramp.pk,
                                             "ukazatel": vo2.pk}, follow=True)
    # 3. co zpráva řekne: výsledek se čtyřmi tečkami, ukázka zprávy a jedno hlavní tlačítko
    html = response.content.decode()
    assert response.redirect_chain[-1][0] == _detail("spiro", 3)
    assert "Zpráva umí 0 ze 4 vět" in html and "Začít odpovídat" in html
    assert f'href="{answers.result_url(vo2, "popis", TestKind.objects.get(code="spiro"))}"' \
        in html.replace("&amp;", "&")
    assert html.count('class="ukazka-veta neni') == 4
    main = html.split('id="vysledky-produktu"')[1].split("</main>")[0]
    assert main.count("btn-primary") == 1                     # jedno hlavní tlačítko
    assert ProtocolMetric.objects.get(protocol=ramp).is_primary


def test_vyber_testu_neni_mazani(lab):  # noqa: F811
    admin = _client(lab["admin"])
    page = admin.get(_detail(step=2)).content.decode()
    assert f'value="{lab["cmj"].pk}" checked' in page and "hlavní výsledek: Výška výskoku" in page
    html = admin.post(_detail(), {"akce": "testy", "testy": [lab["grip"].pk]}, follow=True
                      ).content.decode()
    assert "Odebrané testy zůstávají v Testech i s naměřenými daty." in html
    kind = TestKind.objects.get(code="force_plate")
    assert list(kind.protocols.all()) == [lab["grip"]]
    assert Protocol.objects.filter(pk=lab["cmj"].pk, is_active=True).exists()
    # cizí test (podvržené číslo) se nepřidá
    foreign = Protocol.objects.create(
        organization=Organization.objects.create(name="Jiná", short_name="jina"), code="x",
        name="Cizí", family="field")
    admin.post(_detail(), {"akce": "testy", "testy": [lab["grip"].pk, foreign.pk, "abc"]})
    assert list(kind.protocols.all()) == [lab["grip"]]


def test_cizi_produkt_neupravi(lab):  # noqa: F811
    jan = _client(lab["jan"])
    page = jan.get(reverse("products")).content.decode()
    # svoje nahoře, ostatní sbalené a jen k otevření
    own, others = page.split("data-ostatni-produkty")
    assert 'data-produkt="dynamometry"' in own and 'data-produkt="force_plate"' in others
    for data in ({"akce": "testy", "testy": [lab["grip"].pk]},
                 {"akce": "hlavni", "test": lab["cmj"].pk, "ukazatel": lab["extra"].pk},
                 {"akce": "upravit", "name": "Moje", "description": "x", "output": "y"}):
        html = jan.post(_detail(), data, follow=True).content.decode()
        assert "upravuje správce nebo metodik" in html, data["akce"]
    kind = TestKind.objects.get(code="force_plate")
    assert kind.name == "Force plate" and list(kind.protocols.all()) == [lab["cmj"]]


# --- Další nastavení ------------------------------------------------------------------------------------

def _links(page) -> list:
    return re.findall(r'data-dalsi="([^"]+)"', page)


def test_dalsi_nastaveni_ma_jen_co_se_meni_obcas(lab, settings):  # noqa: F811
    from tests.test_vchody import _client as outer_client
    from tests.test_vchody import outer

    url = reverse("method_settings")
    eva = _client(lab["eva"])
    page = eva.get(url)
    assert _links(page.content.decode()) == ["testy", "pristroje", "dotazniky", "sablony",
                                             "reference", "pravidla"]
    for item in page.context["items"]:                            # každý odkaz se otevře
        assert eva.get(item.url).status_code == 200, item.key
    # z internetu není srovnání s našimi klienty (počítá se z měření) ani přístroje
    with outer(settings):
        client = outer_client(User.objects.get(pk=lab["eva"].pk))
        assert _links(client.get(url).content.decode()) == ["testy", "dotazniky", "sablony",
                                                           "pravidla"]


def test_cekajici_navrh_je_videt_u_produktu(lab):  # noqa: F811
    """Návrh normy, chyby měření nebo upozornění má svůj výsledek – i vedlejší, který v seznamu není."""
    def pages():
        eva = _client(lab["eva"])
        return [eva.get(u).content.decode() for u in (
            reverse("products"), reverse("product_detail", args=["force_plate"]) + "?krok=3")]

    assert not any("čeká návrh" in html for html in pages())
    norm = norms.propose(lab["height"], user=lab["jan"], organization=lab["org"], mean=30.0, sd=4.0,
                         source_citation="Studie, 2020, vzorek 80 dospělých")
    products, detail = pages()
    assert "data-ceka-navrh" in products and answers.result_url(
        lab["height"], "srovnani", TestKind.objects.get(code="force_plate")).replace(
        "&", "&amp;") in detail.split("data-navrhy")[1].split("</p>")[0]
    norms.reject(norm, user=lab["eva"])
    side = MetricDef.objects.create(organization=lab["org"], code="vedlejsi", name="Hloubka dřepu",
                                    family="force_plate", unit="cm")
    lab["height"].protocol_metrics.first().protocol.protocol_metrics.create(metric=side, order=9)
    thresholds.propose(side, "mdc", value=2.0, user=lab["jan"], source_kind="expert")
    products, detail = pages()
    assert "data-ceka-navrh" in products
    assert "Hloubka dřepu" in detail.split("data-navrhy")[1].split("</p>")[0]


# --- seznam článků ---------------------------------------------------------------------------------------

FOUND = {"title": "Jump height in tennis", "authors": "Novak P", "journal": "J Sports Sci",
         "year": 2019, "doi": "10.1080/1", "pmid": "31234567", "source": "PubMed", "url": "",
         "abstract": "Jump height was 31.2 cm.", "evidence_level": ""}


def test_clanek_podle_doi_jednim_polem(lab, monkeypatch):  # noqa: F811
    eva = _client(lab["eva"])
    monkeypatch.setattr(lookup, "lookup", lambda text: dict(FOUND))
    assert "Vložte DOI" in eva.post(reverse("article_from_doi"), {"hledat": " "}, follow=True
                                    ).content.decode()
    response = eva.post(reverse("article_from_doi"), {"hledat": "10.1080/1"}, follow=True)
    article = Article.objects.get()
    assert response.redirect_chain[-1][0] == reverse("article_findings", args=[article.pk])
    assert (article.title, article.year, article.abstract) == (
        "Jump height in tennis", 2019, "Jump height was 31.2 cm.")
    assert article.status == Article.Status.SUGGESTED
    # bez AI jde rovnou doplnit vlastní informaci
    html = response.content.decode()
    assert "AI není zapnutá" in html and "Doplnit vlastní informaci" in html
    assert AuditLog.objects.filter(detail__z_doi=True).exists()
    # podruhé se otevře ten samý
    response = eva.post(reverse("article_from_doi"), {"hledat": "31234567"}, follow=True)
    assert "Tento článek už v knihovně je." in response.content.decode()
    assert Article.objects.count() == 1

    def broken(text):
        raise lookup.LookupError_("PubMed neodpovídá.")

    monkeypatch.setattr(lookup, "lookup", broken)
    html = eva.post(reverse("article_from_doi"), {"hledat": "10.1/x"}, follow=True)
    assert "PubMed neodpovídá." in html.content.decode()
    # laborant články nepřidává
    monkeypatch.setattr(lookup, "lookup", lambda text: {**FOUND, "doi": "10.9/9", "pmid": "9"})
    _client(lab["laborant"]).post(reverse("article_from_doi"), {"hledat": "10.9/9"})
    assert Article.objects.count() == 1


def test_seznam_rekne_co_ceka_a_kde_se_clanek_pouzil(lab):  # noqa: F811
    eva = _client(lab["eva"])
    read = _article(status="suggested", title="Přečtený a nerozhodnutý")
    Article.objects.create(title="Jen navržený, nikdo ho nečetl", status="suggested")
    page = eva.get("/clanky/")
    assert [a.pk for a in page.context["waiting"]] == [read.pk]
    html = page.content.decode()
    assert "Čeká na vás" in html and "5 věcí k rozhodnutí" in html
    assert "Jen navržený" not in html.split('id="knihovna"')[0]
    eva.post(reverse("article_findings", args=[read.pk]), {"akce": "pouzit-vse"})
    eva.post(reverse("article_findings", args=[read.pk]), {"akce": "hotovo"})
    page = eva.get("/clanky/")
    assert not page.context["waiting"]
    assert "použito u výsledku Výška výskoku" in page.content.decode()


def test_hodnoty_z_grafu_cekaji_u_clanku(lab):  # noqa: F811
    eva, article = _client(lab["eva"]), _article(ai_podklady=None)
    graph = eva.post(reverse("article_graph", args=[article.pk]), {
        "metric": lab["height"].pk, "sport": "", "level": "", "kde": "Obr. 2, str. 5",
        "osa1": "0", "osa2": "40", "kalibrace": "{}",
        "body": '[{"prumer": 31.2, "sd": 4.1, "pohlavi": "F", "vek_od": 18, "vek_do": 30, '
                '"n": 40, "popis": "ženy"}, {"prumer": 40.0, "sd": 5.0, "pohlavi": "M", '
                '"vek_od": 18, "vek_do": 30, "n": 38, "popis": "muži"}]'}, follow=True)
    assert graph.redirect_chain[-1][0] == reverse("article_findings", args=[article.pk]) + "#z-grafu"
    html = graph.content.decode()
    assert "Hodnoty odečtené z grafu" in html and "zkontrolujte čísla" in html
    assert not Norm.objects.filter(status=Norm.Status.ACTIVE).exists()       # nic hned neplatí
    women, men = Norm.objects.get(sex="F"), Norm.objects.get(sex="M")
    page = _client(lab["jan"]).get(reverse("article_findings", args=[article.pk])).content.decode()
    assert "rozhodne Eva Metodička" in page                     # Jan za výskok neodpovídá
    eva.post(reverse("article_findings", args=[article.pk]), {
        "akce": "graf", "norma": women.pk, "jak": "pouzit"})
    eva.post(reverse("article_findings", args=[article.pk]), {
        "akce": "graf", "norma": men.pk, "jak": "nepouzit"})
    women.refresh_from_db()
    men.refresh_from_db()
    assert women.status == Norm.Status.ACTIVE and men.status == Norm.Status.REJECTED


# --- slova -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("n, text", [(1, "z 1"), (2, "ze 2"), (4, "ze 4"), (5, "z 5"), (6, "ze 6"),
                                     (7, "ze 7"), (8, "z 8"), (12, "ze 12"), (13, "ze 13"),
                                     (14, "ze 14"), (15, "z 15"), (24, "ze 24"), (30, "ze 30")])
def test_predlozka_podle_cislovky(n, text):
    assert ze(n) == text


def test_maly_zacatek_nerozbije_zkratku():
    assert maly_zacatek("Výška výskoku") == "výška výskoku"
    assert maly_zacatek("VO2max") == "VO2max" and maly_zacatek("RSI") == "RSI"
