"""
Pořadí rozhodování o postavení hodnoty (docs/postaveni.md): 1. vlastní data pracoviště
(interní reference – sportovci stejné skupiny, má-li skupina aspoň minimum sportovců),
2. norma, 3. cílové pásmo metodika; jinak „nelze posoudit“. Stejné pořadí ve zprávě
(tests/test_naroky_sportu.py), v Hodnocení sportu i ve Zkoušce na hodnotě – zkouška bere
vlastní data jen v laboratoři, zvenku se měření sportovců nečtou. Smyšlená data.
"""

from apps.catalog import chain, chain_try
from apps.catalog.models import MetricDef, Norm
from apps.core.models import Role
from apps.reports import sport_profile
from tests.test_genetika import org  # noqa: F401  (fixtura)
from tests.test_hodnoceni_sportu import lab  # noqa: F401  (fixtura)
from tests.test_reference import _user
from tests.test_reference import lab as reference_lab  # noqa: F401  (fixtura)
from tests.test_vchody import outer


def test_judge_poradi_a_ukazatel_bez_smeru():
    """Bez vlastních dat rozhodne norma, bez ní pásmo; ukazatel bez směru jen pásmo."""

    class Band:
        n, group_text = 12, "Florbal · ženy · 18–23 let"

        def __init__(self, tier):
            self.tier = tier
            self.p25, self.p50, self.p75 = 22.0, 24.0, 26.0

        def position(self, value):
            return {"text": "nad P75", "tier": self.tier}

    metric = MetricDef(code="x", name="X", unit="cm", direction="higher")
    row = {"metric": metric, "value": 28.0, "own": Band("top"), "norm": None, "norm_pct": None,
           "z_txt": "", "pct_txt": ""}
    judged = sport_profile.judge(row)
    assert (judged["kind"], judged["standing"]) == ("vlastni_data", "nad")
    assert judged["words"] == "nad úrovní skupiny pracoviště"
    assert judged["basis"] == "sportovci pracoviště: Florbal · ženy · 18–23 let, n = 12"
    # bez vlastních dat, normy i pásma: nelze posoudit
    row["own"] = None
    judged = sport_profile.judge(row)
    assert judged["standing"] == "nelze" and judged["kind"] == ""
    # ukazatel bez žádoucího směru: vlastní data neřeknou lépe/hůř – rozhodne až pásmo
    neutral = MetricDef(code="y", name="Y", unit="kg", direction="neutral")
    row = {**row, "metric": neutral, "own": Band("far")}
    judged = sport_profile.judge(row)
    assert judged["standing"] == "nelze" and judged["kind"] == "vlastni_data"


def test_hodnoceni_sportu_ukazuje_poradi(lab, monkeypatch):  # noqa: F811
    # cmj: obecná norma; s vlastními daty (dvě skupiny) jsou první ony a norma „jinak“
    data = chain.build(lab["tenis"], lab["admin"])
    cmj = data["abilities"][0]["rows"][0]
    assert (cmj["position"].state, cmj["position"].text) == (chain.OK, "obecná norma")
    monkeypatch.setattr(chain._Context, "_reference",
                        lambda self, ids: {lab["cmj"].pk: 2} if lab["cmj"].pk in ids else {})
    data = chain.build(lab["tenis"], lab["admin"])
    cmj = data["abilities"][0]["rows"][0]["position"]
    assert cmj.state == chain.OK
    assert cmj.text == "vlastní data (2 skupiny sportovců pracoviště)"
    assert cmj.detail.startswith("jinak obecná norma")
    assert cmj.url.startswith("/nastaveni/reference/?pro=")
    # poměr: pásmo metodika; s obecnou normou rozhodne norma a pásmo je až potom
    ratio = data["abilities"][1]["rows"][0]["position"]
    assert ratio.text == "cílové pásmo 0,75–1,00"
    Norm.objects.create(metric=lab["ratio"], mean=0.9, sd=0.1, source_citation="Smyšlená 2024",
                        status=Norm.Status.ACTIVE)
    ratio = chain.build(lab["tenis"], lab["admin"])["abilities"][1]["rows"][0]["position"]
    assert ratio.text == "obecná norma" and ratio.detail.startswith("jinak cílové pásmo 0,75–1,00")


def _trial(sport, metric, user, value="28"):
    inputs = chain_try.read({"zk_ukazatel": str(metric.pk), "zk_hodnota": value,
                             "zk_pohlavi": "F", "zk_vek": "20"}, [metric])
    return chain_try.evaluate(sport, inputs, user)


def test_zkouska_bere_vlastni_data_jen_v_laboratori(reference_lab, settings):  # noqa: F811
    org_, sport, _, _ = reference_lab
    admin, _ = _user(org_, Role.ADMIN, "spravce")
    metric = MetricDef.objects.get(code="cmj_height")
    Norm.objects.filter(metric=metric).delete()
    Norm.objects.create(metric=metric, mean=30.0, sd=4.0, source_citation="Smyšlená 2024",
                        status=Norm.Status.ACTIVE)
    # v laboratoři: skupina devíti sportovkyň (22–26 cm) – 28 cm je nad, i když norma říká „na úrovni“
    position = _trial(sport, metric, admin)["position"]
    assert position["kind"] == "vlastni_data" and position["kind_label"] == "vlastní data"
    assert position["words"] == "nad úrovní skupiny pracoviště"
    assert position["own"] == "nad P75 – P25–P75 22,0–26,0 cm"
    # zvenku se měření nečtou (strážce by dotaz shodil) – rozhodne norma
    with outer(settings):
        position = _trial(sport, metric, admin)["position"]
    assert position["kind"] == "norma" and position["own"] == ""
    assert position["words"] == "na úrovni srovnávací skupiny"


# --- podmínky platnosti normy: hmotnost v den měření ---------------------------------------

def test_norma_s_hmotnosti_v_den_mereni(reference_lab):  # noqa: F811
    from datetime import date

    from apps.analytics.services import find_norm
    from tests.test_tym import zmer

    org_, sport, _, women = reference_lab
    metric = MetricDef.objects.get(code="cmj_height")
    Norm.objects.filter(metric=metric).delete()
    general = Norm.objects.create(metric=metric, mean=30.0, sd=4.0, source_citation="Obecná 2024",
                                  status=Norm.Status.ACTIVE)
    heavy = Norm.objects.create(metric=metric, mean=40.0, sd=4.0, mass_min=70, mass_max=80,
                                source_citation="Těžší 2024", status=Norm.Status.ACTIVE)
    assert heavy.scope_label == "hmotnost 70–80 kg" and heavy.specificity == 1
    heavy.sport = sport
    heavy.save()
    assert heavy.scope_label == "Florbal · hmotnost 70–80 kg"
    athlete, day = women[0], date(2026, 3, 1)
    # bez vážení ten den norma s hmotností nesedí – platí obecná
    assert find_norm(metric, athlete, day=day) == general
    zmer(athlete, day, "body_mass", [74.0, 74.4], protocol="bodycomp")
    assert find_norm(metric, athlete, day=day) == heavy
    zmer(women[1], day, "body_mass", [62.0], protocol="bodycomp")
    assert find_norm(metric, women[1], day=day) == general          # 62 kg mimo 70–80
    assert find_norm(metric, athlete, day=day, mass=None) == general  # zadáno: neznámá


def test_formular_normy_podminky_platnosti(reference_lab):  # noqa: F811
    from django.urls import reverse

    org_, _, _, _ = reference_lab
    _, admin = _user(org_, Role.ADMIN, "spravce")
    metric = MetricDef.objects.get(code="cmj_height")
    page = admin.get(reverse("norm_new") + f"?ukazatel={metric.pk}").content.decode()
    assert "Podmínky platnosti" in page and 'name="mass_min"' in page
    data = {"metric": str(metric.pk), "mean": "35", "sd": "4", "mass_min": "80",
            "mass_max": "70", "source_citation": "Smyšlený autor (2024). Norma. Časopis."}
    page = admin.post(reverse("norm_new"), data).content.decode()
    assert "Hmotnost od je větší než hmotnost do." in page
    admin.post(reverse("norm_new"), {**data, "mass_min": "70", "mass_max": "80,5",
                                     "platna": "1"})
    norm = Norm.objects.get(metric=metric, mass_min=70)
    assert norm.mass_max == 80.5 and norm.status == Norm.Status.ACTIVE
    page = admin.get(reverse("norm_metric", args=[metric.pk])).content.decode()
    assert "Podmínky platnosti" in page and "hmotnost 70–80,5 kg" in page


def test_zkouska_s_hmotnosti(reference_lab):  # noqa: F811
    org_, sport, _, _ = reference_lab
    admin, _ = _user(org_, Role.ADMIN, "spravce")
    org_.reference_enabled = False                     # rozhodne norma
    org_.save()
    metric = MetricDef.objects.get(code="cmj_height")
    Norm.objects.filter(metric=metric).delete()
    Norm.objects.create(metric=metric, mean=30.0, sd=4.0, source_citation="Obecná 2024",
                        status=Norm.Status.ACTIVE)
    Norm.objects.create(metric=metric, mean=40.0, sd=4.0, mass_min=70, mass_max=80,
                        source_citation="Těžší 2024", status=Norm.Status.ACTIVE)
    inputs = chain_try.read({"zk_ukazatel": str(metric.pk), "zk_hodnota": "32",
                             "zk_hmotnost": "75"}, [metric])
    result = chain_try.evaluate(sport, inputs, admin)
    assert result["who"].endswith("75 kg") and result["position"]["standing"] == "pod"
    assert "hmotnost 70–80 kg" in result["position"]["basis"]
    inputs = chain_try.read({"zk_ukazatel": str(metric.pk), "zk_hodnota": "32"}, [metric])
    assert chain_try.evaluate(sport, inputs, admin)["position"]["standing"] == "uroven"
