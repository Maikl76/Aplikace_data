"""
Stránka sportu a volba Pro koho (docs/metodika.md): sport ve čtyřech krocích (apps/catalog/
sport_state.py) a u otázek k výsledku odpověď, která platí jen pro jeden sport. Hlídá, že hodnota
pro tenis nezmění ostatní, že se sport umí vrátit ke společné hodnotě a že ze sportu nejde změnit
nic, co platí pro všechny. Smyšlená data.
"""

import pytest
from django.urls import reverse

from apps.catalog import answers, demands, norms, result_setup, sport_state, thresholds
from apps.catalog.models import Ability, ChangeThreshold, Norm, SportDemand, TestBattery
from apps.evidence.models import Insight
from apps.rules import simple
from apps.rules.models import Rule
from tests.test_metodika_vysledek import OWN, _article, _client, _url, lab  # noqa: F401  (fixtura)


def _page(sport, step=""):
    return reverse("sport_detail", args=[sport.pk]) + (f"?krok={step}" if step else "")


def _battery(lab, sport="tenis"):  # noqa: F811
    battery = TestBattery.objects.create(organization=lab["org"], sport=lab[sport])
    battery.items.create(protocol=lab["cmj"])
    return battery


def _ability(lab, sport="tenis", metrics=("height",)):  # noqa: F811
    ability, _ = Ability.objects.get_or_create(code="vybusna", defaults={"name": "Výbušná síla"})
    demand = demands.propose(lab[sport], ability, user=lab["admin"])
    demand.indicators.all().delete()
    for name in metrics:
        demand.indicators.create(metric=lab[name])
    return demand


def _insight(lab, **extra):  # noqa: F811
    values = {"article": _article(), "sport": lab["tenis"],
              "ability": Ability.objects.get(code="vybusna"), "kind": Insight.Kind.TRAINING,
              "statement": "Plyometrie zvyšuje výskok.", "quote": "Plyometric training improved.",
              "client_text": "Výskok zlepší plyometrický trénink.",
              "status": Insight.Status.APPROVED}
    return Insight.objects.create(**{**values, **extra})


# --- čtyři kroky ---------------------------------------------------------------------------------------

def test_kroky_sportu_rikaji_co_je_na_rade(lab):  # noqa: F811
    tenis, ota = lab["tenis"], lab["ota"]

    def state():
        return sport_state.sport(ota, tenis)

    assert state().status == "zatím nic" and state().step == "1" and state().mine
    assert state().todo["1"] == "Vyberte testy, které se ve sportu měří."
    _battery(lab)
    assert state().step == "2" and state().todo["2"] == "Určete, na čem ve sportu záleží."
    assert [r.metric for r in state().results] == [lab["height"], lab["power"]]
    demand = _ability(lab)
    assert state().todo["2"] == "1 návrh čeká na schválení."
    demands.approve(demand, user=ota)
    assert state().step == "3" and state().status == "hotové 2 ze 4 kroků"
    assert state().todo["3"] == "Výška výskoku: Je to hodně, nebo málo?"
    # odpověď pro všechny platí i ve sportu; věta pro klienta ani upozornění sportu nechybí
    for metric in (lab["height"], lab["power"]):
        metric.own_data, metric.mdc = True, 2.0
        metric.save()
    assert state().todo["3"] == "" and state().step == "4"
    assert state().todo["4"] == "Zatím chybí u: Výbušná síla."
    insight = _insight(lab, status=Insight.Status.PROPOSED)
    assert state().todo["4"] == "1 návrh čeká na schválení."
    Insight.objects.filter(pk=insight.pk).update(status=Insight.Status.APPROVED)
    assert state().ready and state().status == "hotovo" and state().step == "1"
    # obecný návrh poznatku ani návrh pro jiný sport na metodika tenisu nečeká
    _insight(lab, status=Insight.Status.PROPOSED, sport=None)
    norms.propose(lab["height"], user=lab["jan"], organization=lab["org"], sport=lab["hokej"],
                  mean=33.0, sd=4.0, source_citation="Hokejová studie, 2020, vzorek 80")
    assert state().ready
    # čekající návrh hodnoty pro tenis krok zase otevře, pro hokej ne
    norms.propose(lab["height"], user=lab["jan"], organization=lab["org"], sport=tenis, mean=33.0,
                  sd=4.0, source_citation="Tenisová studie, 2020, vzorek 80")
    assert state().todo["3"] == "Výška výskoku: čeká návrh ke schválení."


def test_vedlejsi_vysledek_s_hodnotou_sportu_je_v_kroku_3(lab):  # noqa: F811
    _battery(lab)
    thresholds.set_value(lab["extra"], "mdc", 4.0, user=lab["admin"], sport=lab["tenis"],
                         source_kind="expert", citation="zkušenost")
    page = _client(lab["ota"]).get(_page(lab["tenis"], 3))
    assert [v["metric"] for v in page.context["vysledky"]] == [lab["height"], lab["power"]]
    extra, = page.context["dalsi_vysledky"]
    assert extra["metric"] == lab["extra"] and extra["own"] == ["chyba měření 4,0 cm"]


def test_cilove_pasmo_z_kroku_2_staci_misto_normy(lab):  # noqa: F811
    _battery(lab)
    demand = _ability(lab)
    demand.indicators.update(target_low=35.0, target_source="dohoda laboratoře")

    def first():
        return _client(lab["ota"]).get(_page(lab["tenis"], 3)).context["vysledky"][0]

    assert [q.key for q in first()["missing"]] == ["srovnani", "zmena"]      # návrh ještě neplatí
    demands.approve(demand, user=lab["ota"])
    assert [q.key for q in first()["missing"]] == ["zmena"] and first()["own"] == ["cílové pásmo"]


def test_seznam_sportu_ma_stejny_pocet_dotazu(lab, django_assert_num_queries):  # noqa: F811
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from apps.subjects.models import Sport

    for name in ("tenis", "hokej"):
        _battery(lab, name)
        _ability(lab, name)
    sport_state.sports(lab["admin"])                  # přístupy účtu se načtou jen poprvé
    with CaptureQueriesContext(connection) as few:
        sport_state.sports(lab["admin"])
    for n in range(6):
        sport = Sport.objects.create(organization=lab["org"], code=f"sport{n}", name=f"Sport {n}")
        lab[sport.code] = sport
        _battery(lab, sport.code)
        _ability(lab, sport.code)
    with django_assert_num_queries(len(few)):
        sport_state.sports(lab["admin"])


def test_stranku_sportu_cte_kdokoli_a_meni_jen_jeho_metodik(lab):  # noqa: F811
    tenis = lab["tenis"]
    _battery(lab)
    demands.approve(_ability(lab), user=lab["ota"])
    _insight(lab, status=Insight.Status.PROPOSED)
    for name, edits in (("ota", True), ("admin", True), ("laborant", False)):
        client = _client(lab[name])
        pages = {n: client.get(_page(tenis, n)) for n in "1234"}
        assert all(p.status_code == 200 for p in pages.values()), name
        html = {n: p.content.decode() for n, p in pages.items()}
        assert ("Přidat test…" in html["1"]) is edits, name
        assert ('name="importance"' in html["2"]) is edits, name
        assert ('value="schvalit"' in html["4"]) is edits, name
        assert all("Ukázka zprávy" in h for h in html.values()), name
    # cizí sport metodik tenisu neotevře a neznámý krok ukáže, co je na řadě
    ota = _client(lab["ota"])
    assert ota.get(_page(lab["hokej"])).status_code == 404
    assert ota.get(_page(tenis, 9)).context["step"] == "3"


def test_ukazka_sportu_rika_co_zprava_zatim_nerekne(lab):  # noqa: F811
    tenis, client = lab["tenis"], _client(lab["ota"])
    lines = lambda: client.get(_page(tenis)).context["ukazka"]["lines"]  # noqa: E731
    assert lines()[0]["missing"] == "v čem je klient silný a kde má rezervu"
    demands.approve(_ability(lab), user=lab["ota"])
    assert "k výsledkům chybí srovnání" in lines()[0]["missing"]
    norm = norms.propose(lab["height"], user=lab["ota"], organization=lab["org"], sport=tenis,
                         sex="F", mean=33.0, sd=4.0,
                         source_citation="Tenisová studie, 2020, vzorek 80")
    norms.activate(norm, user=lab["ota"], reason="tenis")
    found = lines()
    assert found[0]["label"] == "Kde je rezerva" and "ýbušná síla" in found[0]["text"]
    assert found[-1]["missing"] == "co v tréninku pomáhá"
    _insight(lab)
    assert any("plyometrický trénink" in line.get("text", "") for line in lines())


# --- pro koho ------------------------------------------------------------------------------------------

def test_srovnani_jen_pro_sport_a_zpet_ke_spolecnemu(lab):  # noqa: F811
    metric, tenis, admin = lab["height"], lab["tenis"], _client(lab["admin"])
    _article()
    metric.own_data = True
    metric.save()
    general = norms.propose(metric, user=lab["eva"], organization=lab["org"], mean=30.0, sd=4.0,
                            source_citation="Obecná studie, 2019, vzorek 200")
    norms.activate(general, user=lab["eva"], reason="obecná")
    url = _url(metric, "srovnani", kind=None, pro=tenis.pk)
    page = admin.get(url)
    assert page.context["sport"] == tenis and not any(
        c.checked for c in page.context["compare"].literature)      # tenis zatím vlastní nemá
    women = next(c for c in page.context["compare"].literature if "Ženy" in c.title)
    admin.post(url, {"akce": "pouzit", "srovnani": [women.value, "vlastni"],
                     **{**OWN, "pohlavi": "M", "prumer": "38"}})
    own = Norm.objects.filter(metric=metric, sport=tenis, status=Norm.Status.ACTIVE)
    assert sorted((n.sex, n.mean, n.lab_value) for n in own) == [("F", 31.2, False),
                                                                 ("M", 38.0, True)]
    general.refresh_from_db()
    metric.refresh_from_db()
    assert general.status == Norm.Status.ACTIVE and metric.own_data       # ostatním se nic nezměnilo
    # společná nabídka hodnoty tenisu neukazuje a volba Pro koho tenis nabízí
    page = admin.get(_url(metric, "srovnani"))
    assert [c.title for c in page.context["compare"].literature if c.checked] == ["Všichni: 30 ± 4 cm"]
    assert [s for s, _ in page.context["pro_koho"]["sporty"]] == [tenis]
    # odškrtnutím všeho se sport vrátí ke společným hodnotám (v historii zůstanou)
    admin.post(url, {"akce": "pouzit"})
    assert not own.all().exists() and Norm.objects.filter(sport=tenis).count() == 2
    assert Norm.objects.get(pk=general.pk).status == Norm.Status.ACTIVE
    # podruhé už není co odškrtnout
    assert "Vyberte aspoň jedno srovnání" in admin.post(url, {"akce": "pouzit"}).content.decode()


def test_hodnota_jednoho_sportu_neodpovida_za_jiny(lab):  # noqa: F811
    metric, org = lab["stisk"], lab["org"]
    thresholds.set_value(metric, "mdc", 2.0, user=lab["admin"], sport=lab["tenis"],
                         source_kind="expert", citation="tenis")
    norms.propose(metric, user=lab["admin"], organization=org, sport=lab["tenis"], mean=40.0, sd=5.0,
                  source_citation="Tenisová studie, 2020, vzorek 80")
    by_sport = {name: answers.result(lab["admin"], metric, lab[name]) for name in ("tenis", "hokej")}
    assert {n: (r.answers["zmena"], r.own, r.waiting) for n, r in by_sport.items()} == {
        "tenis": (True, ["zmena"], ["srovnani"]), "hokej": (False, [], [])}
    assert answers.result(lab["admin"], metric).waiting == []            # čeká u sportu, ne u všech


def test_chyba_mereni_jen_pro_sport_a_zpet_ke_spolecne(lab):  # noqa: F811
    metric, tenis, admin = lab["height"], lab["tenis"], _client(lab["admin"])
    thresholds.set_value(metric, "mdc", 3.0, user=lab["eva"], source_kind="expert", citation="obecná")
    url = _url(metric, "zmena", kind=None, pro=tenis.pk)

    def now():
        metric.refresh_from_db()
        own = ChangeThreshold.objects.filter(metric=metric, sport=tenis, kind="mdc",
                                             status=ChangeThreshold.Status.ACTIVE)
        return metric.mdc, [row.value for row in own]

    assert admin.get(url).context["change"]["default"] == "spolecna"
    admin.post(url, {"akce": "pouzit", "zmena": "rucne", "mdc": "1,5", "odkud": "naše měření"})
    assert now() == (3.0, [1.5])
    state = admin.get(url).context["change"]
    assert state["default"] == "soucasna" and [o.title for o in state["options"]][:2] == [
        "1,5 cm", "Společná hodnota 3 cm"]
    # ukázka zprávy mluví o chybě měření toho, pro koho se odpovídá
    for sport, words in ((tenis, "1,5"), (None, "3")):
        page = admin.get(_url(metric, "zmena", **({"pro": sport.pk} if sport else {})))
        line = next(x for x in page.context["preview"]["lines"] if x["key"] == "zmena")
        assert words in " ".join(line["texts"]), words
    admin.post(url, {"akce": "pouzit", "zmena": "spolecna"})
    assert now() == (3.0, [])
    # hodnota z článku jen pro tenis
    _article()
    found = next(o for o in admin.get(url).context["change"]["options"] if o.found)
    admin.post(url, {"akce": "pouzit", "zmena": found.value})
    assert now() == (3.0, [2.6])


def test_spolecny_navrh_z_clanku_sport_neschvali_za_vsechny(lab):  # noqa: F811
    """Jan navrhl chybu měření pro všechny; Ota ji použije pro tenis a návrh Jana dál čeká."""
    from apps.evidence import findings

    metric, tenis = lab["height"], lab["tenis"]
    _article()
    found, = findings.for_metric(metric, lab["jan"], parts=(findings.RELIABILITY,))
    findings.use(found, lab["jan"])
    ota = _client(lab["ota"])
    url = _url(metric, "zmena", kind=None, pro=tenis.pk)
    option = next(o for o in ota.get(url).context["change"]["options"] if o.found)
    ota.post(url, {"akce": "pouzit", "zmena": option.value})
    status = ChangeThreshold.Status
    assert sorted(ChangeThreshold.objects.values_list("sport", "status"), key=str) == sorted(
        [(None, status.PROPOSED), (tenis.pk, status.ACTIVE)], key=str)


def test_upozorneni_sportu_nemeni_spolecne(lab):  # noqa: F811
    metric, tenis, admin = lab["height"], lab["tenis"], _client(lab["admin"])
    admin.post(_url(metric, "upozorneni"), {"akce": "pouzit", "operator": "<", "prah": "25",
                                            "doporuceni": "Odraz dvakrát týdně."})
    shared = Rule.objects.get(applies_to_sport=None, organization=lab["org"])
    url = _url(metric, "upozorneni", kind=None, pro=tenis.pk)
    page = admin.get(url)
    assert [r.editable for r in page.context["alert"]["rules"]] == [False]     # jen ke čtení
    for action in ("zrusit", "odmitnout"):
        admin.post(url, {"akce": action, "pravidlo": shared.pk})
    admin.post(url, {"akce": "pouzit", "pravidlo": shared.pk, "operator": "<", "prah": "20",
                     "doporuceni": "Jinak."})
    assert [r.pk for r in simple.about(metric, lab["org"], statuses=("platna",))] == [shared.pk]
    # vědomě bez upozornění platí pro všechny, ze sportu to nejde
    admin.post(url, {"akce": "pouzit", "operator": "<", "prah": "28",
                     "doporuceni": "Pro tenis odraz třikrát týdně."})
    own = Rule.objects.get(applies_to_sport=tenis)
    assert own.condition["value"] == 28 and own.is_active
    general = admin.get(_url(metric, "upozorneni")).context["alert"]["rules"]
    assert [r.pk for r in general] == [shared.pk]
    admin.post(url, {"akce": "zrusit", "pravidlo": own.pk})
    own.refresh_from_db()
    shared.refresh_from_db()
    assert not own.is_active and shared.is_active


def test_upozorneni_z_clanku_jen_pro_sport(lab):  # noqa: F811
    metric, tenis, admin = lab["height"], lab["tenis"], _client(lab["admin"])
    _article()
    metric.no_alert = True                     # ostatní sporty jsou vědomě bez upozornění
    metric.save()
    url = _url(metric, "upozorneni", kind=None, pro=tenis.pk)
    form = admin.get(url).context["alert"]["form"]
    assert form["value"] == "25" and form["limit"] is not None
    admin.post(url, {"akce": "pouzit", "operator": "<", "prah": "25", "nalez": form["limit"].key,
                     "doporuceni": "Odraz dvakrát týdně."})
    rule = Rule.objects.get(organization=lab["org"])
    metric.refresh_from_db()
    assert rule.applies_to_sport == tenis and rule.is_active and metric.no_alert
    assert [link.article.title for link in rule.rule_articles.all()] == [
        "Jump height reference values"]


def test_pro_koho_smi_jen_svuj_sport(lab):  # noqa: F811
    """Metodik tenisu odpoví za tenis, ne za všechny; cizí sport se v adrese ignoruje."""
    metric, ota = lab["height"], _client(lab["ota"])
    data = {"akce": "pouzit", "zmena": "rucne", "mdc": "1,5", "odkud": "tenis"}
    ota.post(_url(metric, "zmena"), data)
    page = ota.get(_url(metric, "zmena", pro=lab["hokej"].pk))
    assert page.context["sport"] is None and not page.context["can_edit"]
    ota.post(_url(metric, "zmena", pro=lab["hokej"].pk), data)
    assert not ChangeThreshold.objects.exists()
    ota.post(_url(metric, "zmena", pro=lab["tenis"].pk), data)
    assert ChangeThreshold.objects.get().sport == lab["tenis"]
    # vědomě bez upozornění platí pro všechny sporty, z tenisu ho nenastaví
    ota.post(_url(metric, "upozorneni", pro=lab["tenis"].pk), {"akce": "bez"})
    metric.refresh_from_db()
    assert not metric.no_alert
    # naopak metodik jiného produktu bez práva na sporty nezapíše ani pro tenis
    _client(lab["jan"]).post(_url(metric, "zmena", pro=lab["tenis"].pk), {**data, "mdc": "9"})
    _client(lab["laborant"]).post(_url(metric, "zmena", pro=lab["tenis"].pk), {**data, "mdc": "9"})
    assert ChangeThreshold.objects.get().value == 1.5


def test_po_odpovedi_pro_sport_se_jde_dal_ve_sportu(lab):  # noqa: F811
    """Ze stránky sportu: po uložení další otázka pro týž sport a nakonec zpátky na sport."""
    metric, tenis, ota = lab["height"], lab["tenis"], _client(lab["ota"])
    _battery(lab)
    start = ota.get(_page(tenis, 3)).context["vysledky"][0]["url"]
    assert start == answers.result_url(metric, "srovnani", sport=tenis)
    page = ota.get(start)
    assert page.context["back_url"] == _page(tenis, 3) and page.context["back_name"] == "Tenis"
    after = ota.post(start, {"akce": "pouzit", "srovnani": "vlastni", **OWN})
    assert after.url == answers.result_url(metric, "zmena", sport=tenis)
    after = ota.post(after.url, {"akce": "pouzit", "zmena": "rucne", "mdc": "2"})
    assert after.url == answers.result_url(lab["power"], "srovnani", sport=tenis)
    after = ota.post(after.url, {"akce": "pouzit", "srovnani": "vlastni", **OWN})
    after = ota.post(after.url, {"akce": "pouzit", "zmena": "rucne", "mdc": "1"})
    assert after.url == _page(tenis, 3) and sport_state.sport(lab["ota"], tenis).todo["3"] == ""


def test_hodnoty_z_clanku_se_nenabizeji_dvakrat(lab):  # noqa: F811
    """Norma převzatá z článku a nález z téhož článku jsou jedna nabídka."""
    metric, admin = lab["height"], _client(lab["admin"])
    _article()
    url = _url(metric, "srovnani")
    literature = admin.get(url).context["compare"].literature
    assert len(literature) == 2
    admin.post(url, {"akce": "pouzit", "srovnani": [c.value for c in literature]})
    literature = admin.get(url).context["compare"].literature
    assert [c.title for c in literature] == ["Ženy 18–30 let: 31,2 ± 4,4 cm",
                                             "Muži 18–30 let: 40,1 ± 5,2 cm"]
    assert all(c.checked for c in literature)


@pytest.mark.parametrize("name, step", [("norms_settings", 3), ("mdc_settings", 3),
                                        ("client_texts", 3), ("responsibilities", 3),
                                        ("sport_demands", 2)])
def test_drivejsi_adresy_vedou_na_sport(lab, name, step):  # noqa: F811
    ota = _client(lab["ota"])
    assert ota.get(reverse(name) + f"?pro={lab['tenis'].pk}").url == _page(lab["tenis"], step)
    # cizí sport ani nesmysl neotevřou nic cizího
    for wrong in (lab["hokej"].pk, "x", ""):
        target = ota.get(reverse(name) + f"?pro={wrong}").url
        assert not target.startswith(_page(lab["hokej"])), (name, wrong)


def test_schvaleny_narok_a_poznatek_vrati_na_sport(lab):  # noqa: F811
    tenis, ota = lab["tenis"], _client(lab["ota"])
    demand = _ability(lab)
    after = ota.post(reverse("sport_demands"), {"pro": tenis.pk, "narok": demand.pk,
                                                "akce": "schvalit", "importance": "3"})
    assert after.url.startswith(_page(tenis, 2))
    assert SportDemand.objects.get().status == SportDemand.Status.ACTIVE
    insight = _insight(lab, status=Insight.Status.PROPOSED)
    page = ota.get(_page(tenis, 4))
    assert [r["insight"] for r in page.context["navrhy"]] == [insight]
    after = ota.post(reverse("insight_list"), {
        "zpet": "sport", "sport": tenis.pk, "poznatek": insight.pk, "akce": "schvalit",
        "kind": insight.kind, "poznatek_sport": tenis.pk, "ability": insight.ability_id,
        "statement": insight.statement, "client_text": insight.client_text,
        "quote": insight.quote})
    insight.refresh_from_db()
    assert insight.status == Insight.Status.APPROVED and after.url.startswith(_page(tenis, 4))


def test_o_hodnotach_sportu_z_clanku_rozhoduje_metodik_sportu(lab):  # noqa: F811
    """Článek o tenistech: kdo nerozhoduje, jen navrhne a aplikace jmenuje toho pravého."""
    from apps.evidence import findings

    article = _article()
    for item in article.ai_podklady["referencni_hodnoty"]:
        item["sport"] = "tenis"
    article.save()
    found = findings.for_metric(lab["height"], lab["jan"], parts=(findings.GROUPS,))[0]
    assert found.sport == lab["tenis"]
    assert "Rozhodne Ota Tenisový" in findings.use(found, lab["jan"])
    assert Norm.objects.get().status == Norm.Status.PROPOSED and Norm.objects.get().sport == found.sport
    # mezi společnými hodnotami se nenabízí, u tenisu ano
    titles = {scope: [c.title for c in result_setup.compare_state(
        lab["height"], lab["admin"], scope).literature] for scope in (None, lab["tenis"])}
    assert titles[None] == [] and len(titles[lab["tenis"]]) == 2


def test_ukazka_mluvi_za_toho_pro_koho_se_odpovida(lab):  # noqa: F811
    """Ukázka u Všichni nesmí ukázat hodnotu ani upozornění, které má jen jeden sport."""
    metric, tenis, admin = lab["height"], lab["tenis"], _client(lab["admin"])
    admin.post(_url(metric, "upozorneni", kind=None, pro=tenis.pk), {
        "akce": "pouzit", "operator": "<", "prah": "60", "doporuceni": "Jen pro tenis."})

    def words(**params):
        preview = admin.get(_url(metric, "srovnani", kind=None, **params)).context["preview"]
        return preview["who"], " ".join(t for line in preview["lines"] for t in line["texts"])

    # nejdřív má hodnotu jen tenis, pak i všichni
    for sport, mean in ((tenis, 50.0), (None, 30.0)):
        norm = norms.propose(metric, user=lab["admin"], organization=lab["org"], sport=sport,
                             mean=mean, sd=4.0, source_citation=f"Studie {mean}, 2020, vzorek 80")
        norms.activate(norm, user=lab["admin"], reason="ok")
        who, text = words(pro="nic")
        assert "tenis" not in who and "Jen pro tenis." not in text and "47,3" not in text
        who, text = words(pro=tenis.pk)
        assert "tenis" in who and "Jen pro tenis." in text and "47,3" in text
