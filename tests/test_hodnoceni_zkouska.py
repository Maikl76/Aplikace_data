"""
Hodnocení sportu → Zkouška na hodnotě: metodik zadá hodnotu (a minulou) pro smyšleného
klienta – pohlaví, věk, úroveň – a uvidí, co by řekla zpráva: postavení (cílové pásmo,
jinak norma), změnu s MDC, která pravidla by dala nález a proč ostatní ne, a co to znamená
pro sport. Stejné výpočty jako zpráva, jen z nastavení metodiky – žádná data klientů,
takže to jde i na vnějším vchodu. Smyšlená data.
"""

import re

import pytest

from apps.catalog import chain_try
from apps.catalog.models import ChangeThreshold, Norm
from apps.rules.models import Rule
from tests.test_genetika import org  # noqa: F401  (fixtura)
from tests.test_hodnoceni_sportu import _client, _rule, lab  # noqa: F401  (fixtura)
from tests.test_vchody import _client as _outer_client
from tests.test_vchody import outer


def _try(lab, metric, **params):  # noqa: F811
    query = {"zk_ukazatel": str(lab[metric].pk), **params}
    inputs = chain_try.read(query, [lab["cmj"], lab["ratio"], lab["grip"], lab["sprint"]])
    return chain_try.evaluate(lab["tenis"], inputs, lab["admin"])


def test_hodnota_pod_normou_se_zmenou_a_nalezem(lab):  # noqa: F811
    Rule.objects.create(organization=lab["org"], code="skok_pod_hranici", name="Skok pod hranicí",
                        version=1, status="platna",
                        condition={"metric": "cmj_height", "op": "<", "value": 25},
                        finding_template="Výška výskoku {value_txt} cm je pod hranicí "
                                         "{threshold_txt} cm.",
                        recommendation_template="Zařadit plyometrii.")
    result = _try(lab, "cmj", zk_hodnota="24", zk_minule="27,0", zk_pohlavi="F", zk_vek="17")
    assert result["who"] == "žena · 17 let · věk neuveden".replace(" · věk neuveden", "")
    assert result["value_txt"] == "24,0 cm"
    position = result["position"]
    assert position["words"] == "pod úrovní srovnávací skupiny" and position["known"]
    assert position["z"] == "z = −2,0 (norma 32,0 ± 4,0 cm)"
    assert position["basis"].startswith("norma: obecná")

    change = result["change"]
    assert change["text"] == "−3,0 cm proti minulé hodnotě 27,0 cm – zhoršení"
    assert change["kind"] == "worse" and change["limits"] == "MDC 2,0 cm (obecná)"

    rules = result["rules"]
    fired = {f["rule"].code: f for f in rules["fired"]}
    assert set(fired) == {"nizky_vyskok", "skok_pod_hranici"}
    assert fired["skok_pod_hranici"]["finding"] == ("Výška výskoku 24,0 cm je pod hranicí "
                                                   "25,0 cm.")
    assert fired["skok_pod_hranici"]["recommendation"] == "Zařadit plyometrii."
    assert rules["other"] == 1                    # souvislost s genotypem se tu nezkouší

    meaning = result["meaning"]
    assert (meaning["ability"], meaning["importance"]) == ("Výbušná síla nohou", "rozhodující")
    assert meaning["standing_label"] == "rezerva" and "priority" in meaning["text"]
    assert meaning["why"] == "Výbušnost rozhoduje o startu." and not meaning["proposal"]
    # i doporučení, jak by stálo ve zprávě: 25. percentil normy 32 ± 4 je 29,3 cm
    assert meaning["goal"]["text"].startswith("Cíl: výška výskoku ze 24,0 na 29,3 cm\nProč: ")


def test_cilove_pasmo_a_zavislosti_pravidel(lab):  # noqa: F811
    result = _try(lab, "ratio", zk_hodnota="0,7")
    assert result["position"]["words"] == "pod cílovým pásmem (0,75–1,00)"
    assert result["position"]["basis"] == "zdroj pásma: Dohoda pracoviště 2026"
    assert result["change"] is None
    assert [q["why"] for q in result["rules"]["quiet"]] == [
        "pravidlo na změnu – zadejte minulou hodnotu"]
    result = _try(lab, "ratio", zk_hodnota="0,7", zk_minule="0,85")
    assert result["change"]["text"].endswith("nelze posoudit (není určená chyba měření)")
    assert result["change"]["limits"] == ""
    assert [q["why"] for q in result["rules"]["quiet"]] == [
        "chybí MDC – pravidlo na změnu nesedne"]
    # s MDC pravidlo na změnu sedne
    ChangeThreshold.objects.create(metric=lab["ratio"], kind="mdc", value=0.1, status="platna",
                                   source_kind="literatura", sport=lab["tenis"])
    result = _try(lab, "ratio", zk_hodnota="0,7", zk_minule="0,85")
    assert result["change"]["limits"] == "MDC 0,10 (Tenis)"
    assert [f["rule"].code for f in result["rules"]["fired"]] == ["pokles_pomeru"]
    assert result["meaning"]["standing_label"] == "rezerva"

    # norma jen pro ženy bez SD: pravidlo na z-skóre nesedne, postavení nelze posoudit
    result = _try(lab, "grip", zk_hodnota="20", zk_pohlavi="F")
    assert not result["position"]["known"]
    assert result["rules"]["quiet"][0]["why"] == ("chybí norma s průměrem a SD – pravidlo na "
                                                  "z-skóre nesedne")
    assert result["meaning"]["standing_label"] == "nelze posoudit"
    assert result["meaning"]["proposal"]                    # nárok je jen návrh
    Norm.objects.filter(metric=lab["grip"]).update(sd=4.0)
    result = _try(lab, "grip", zk_hodnota="20", zk_pohlavi="F", zk_uroven="national")
    assert result["who"] == "žena · věk neuveden · národní úroveň"
    assert [f["rule"].code for f in result["rules"]["fired"]] == ["slaby_stisk"]
    assert _try(lab, "grip", zk_hodnota="20", zk_pohlavi="M")["rules"]["fired"] == []

    # ukazatel bez nároku: pro sport nic; pravidlo jiného sportu se nezkouší
    result = _try(lab, "sprint", zk_hodnota="2,5")
    assert result["meaning"] is None and result["rules"]["fired"] == []
    assert Rule.objects.filter(code="jiny_sport").exists()


@pytest.mark.parametrize("params, message", [
    ({"zk_hodnota": ""}, "Zadejte hodnotu."),
    ({"zk_hodnota": "hodně"}, "Hodnota musí být číslo."),
    ({"zk_hodnota": "1", "zk_minule": "x"}, "Minulá hodnota musí být číslo."),
    ({"zk_hodnota": "1", "zk_vek": "300"}, "Věk zadejte v letech (5–100)."),
])
def test_chybne_zadani(lab, params, message):  # noqa: F811
    with pytest.raises(chain_try.TryError, match=re.escape(message)):
        _try(lab, "cmj", **params)
    with pytest.raises(chain_try.TryError, match="Vyberte ukazatel"):
        chain_try.read({"zk_ukazatel": "99999", "zk_hodnota": "1"}, [lab["cmj"]])
    assert chain_try.read({}, [lab["cmj"]]) is None


def test_stranka_a_vnejsi_vchod(lab, settings):  # noqa: F811
    tenis, cmj = lab["tenis"], lab["cmj"]
    url = (f"/nastaveni/hodnoceni/?pro={tenis.pk}&zk_ukazatel={cmj.pk}&zk_hodnota=24"
           "&zk_minule=27&zk_pohlavi=F&zk_vek=17")
    admin = _client(lab["admin"])
    html = admin.get(url).content.decode()
    assert 'id="zkouska"' in html and "data-zkouska-vysledek" in html
    assert "<strong>Výška výskoku 24,0 cm</strong>" in html and "žena · 17 let" in html
    assert "data-pravidlo-sedi" in html and f'value="{cmj.pk}" selected' in html
    assert "−3,0 cm proti minulé hodnotě 27,0 cm – zhoršení" in html
    bad = admin.get(f"/nastaveni/hodnoceni/?pro={tenis.pk}&zk_ukazatel={cmj.pk}&zk_hodnota=x")
    assert "Hodnota musí být číslo." in bad.content.decode()

    # vnější vchod: zkouška ani přehled nesáhnou na data klientů (strážce dotazů)
    with outer(settings):
        response = _outer_client(lab["admin"]).get(url)
        assert response.status_code == 200
        assert "data-zkouska-vysledek" in response.content.decode()
