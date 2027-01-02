"""
Stránka MDC/SWC ukazatele (Metodika testování → MDC → ukazatel) a návrhy z literatury.

- odpovědný metodik (druh testu) nebo správce přidá hodnotu pro skupinu, která
  rovnou platí; nahrazení platné hodnoty chce odůvodnění;
- kolega bez odpovědnosti za druh testu jen navrhne; laborant nic;
- SWC z norem (0,2 × SD) se nabídne jako návrh; přijmout, nebo odmítnout;
- návrh AI z literatury: věta i číslo musí ve zdroji být, MDC ze SEM / ICC
  spočítá aplikace, přijatý článek přijde do knihovny jako navržený;
- modelu odchází jen popis ukazatele, testu a skupiny.
"""

import json
import math

import pytest
from django.urls import reverse

from apps.catalog import threshold_ai, thresholds
from apps.catalog.models import ChangeThreshold, Norm, ThresholdSearch
from apps.core import access
from apps.core.models import Role, User
from apps.evidence import lookup
from apps.evidence.models import Article
from tests.test_llm import model  # noqa: F401  (falešný model)
from tests.test_mdc_skupiny import lab  # noqa: F401  (fixtura)

Status = ChangeThreshold.Status


def _client(user):
    from django.test import Client

    client = Client()
    client.force_login(user)
    return client


def _url(metric):
    return reverse("mdc_metric", args=[metric.pk])


def _form(lab, **extra):  # noqa: F811
    return {"akce": "pridat", "kind": "mdc", "sport": lab["florbal"].pk, "value": "2,1",
            "source_kind": "studie", "citation": "reliabilita FTVS 10/2026", "sample_size": "24",
            "mdc_level": "95", **extra}


def test_spravce_prida_hodnotu_pro_skupinu_a_nahradi_ji_s_oduvodnenim(lab):  # noqa: F811
    metric, admin = lab["metric"], lab["admin"]
    client = _client(admin)
    page = client.get(_url(metric))
    row, = page.context["rows"]                    # zatím jen společná hodnota
    assert row["head"] == "Všichni" and row["may_decide"]
    assert [v["text"] for v in row["values"]] == ["3 cm", ""]
    assert "Najít v článcích" in page.content.decode() and 'id="navrhy"' not in page.content.decode()

    client.post(_url(metric), _form(lab, platna="1"))
    record = ChangeThreshold.objects.get(metric=metric, sport=lab["florbal"])
    assert (record.status, record.value, record.mdc_level, record.sample_size) == (
        Status.ACTIVE, 2.1, 95, 24)
    assert thresholds.ThresholdIndex().mdc_value(metric, lab["adult"]) == 2.1

    # druhá hodnota pro tutéž skupinu bez odůvodnění zůstane návrhem
    response = client.post(_url(metric), _form(lab, value="1,9", platna="1"), follow=True)
    assert "napište, proč" in response.content.decode()
    proposal = ChangeThreshold.objects.get(metric=metric, value=1.9)
    assert proposal.status == Status.PROPOSED
    client.post(_url(metric), {"akce": "prijmout", "zaznam": proposal.pk,
                               "reason": "větší vzorek"})
    proposal.refresh_from_db()
    record.refresh_from_db()
    assert proposal.status == Status.ACTIVE and record.status == Status.REPLACED
    page = client.get(_url(metric)).content.decode()
    assert "Historie (1)" in page and "větší vzorek" in page

    client.post(_url(metric), {"akce": "vyradit", "zaznam": proposal.pk, "reason": ""})
    proposal.refresh_from_db()
    assert proposal.status == Status.ACTIVE                         # bez důvodu nejde
    client.post(_url(metric), {"akce": "vyradit", "zaznam": proposal.pk,
                               "reason": "chyba v protokolu"})
    proposal.refresh_from_db()
    assert proposal.status == Status.RETIRED


def test_nahradit_predvyplni_skupinu(lab):  # noqa: F811
    metric = lab["metric"]
    record = thresholds.activate(thresholds.propose(
        metric, "mdc", value=2.0, sport=lab["florbal"], sex="F", age_min=15, age_max=19,
        source_kind="literatura", citation="studie"))
    page = _client(lab["admin"]).get(_url(metric) + f"?nahradit={record.pk}").content.decode()
    assert "Změnit hodnotu: Florbal · ženy · 15–19 let" in page and 'id="pridat" open' in page
    assert f'<option value="{lab["florbal"].pk}" selected>' in page
    assert 'name="age_min" inputmode="numeric" value="15"' in page


def _sport_methodologist(lab, username, sport):  # noqa: F811
    user = User.objects.create(username=username, first_name="Eva", last_name="Metodická",
                               organization=lab["org"], role=Role.METHODOLOGIST)
    # čistě metodička sportu: bez nastavení testů – o obecných hodnotách rozhoduje metodik produktu
    access.grant(user, configured=True, all_sports=False, settings_tests=False)
    user.access.sports.set([sport])
    access.forget(user)
    return user


def test_metodik_sportu_pracuje_pro_svuj_sport(lab):  # noqa: F811
    """Eva odpovídá jen za florbal: v MDC pracuje pro florbal a obecnou hodnotu nemění."""
    metric, florbal = lab["metric"], lab["florbal"]
    eva = _sport_methodologist(lab, "eva", florbal)
    client = _client(eva)
    page = client.get(_url(metric)).content.decode()
    assert "všichni (jen jako návrh)" in page and "Hokej" not in page
    assert f'<option value="{florbal.pk}" selected>' in page
    shared = page.split('data-skupina="vsichni"')[1].split("</details>")[0]
    assert "Jen ke čtení, hodnoty mění" in shared and "nahradit=" not in shared

    client.post(_url(metric), _form(lab, platna="1"))             # sport = florbal
    record = ChangeThreshold.objects.get(metric=metric, sport=florbal)
    assert record.status == Status.ACTIVE and record.decided_by == eva
    page = client.get(_url(metric)).content.decode()
    own = page.split(f'data-skupina="{record.pk}"')[1]
    assert f"?nahradit={record.pk}&amp;pro={florbal.pk}#pridat" in own

    # jiný sport nezadá; obecnou hodnotu jen navrhne (rozhodne správce nebo metodik produktu)
    response = client.post(_url(metric), _form(lab, platna="1", value="1,5",
                                               sport=lab["hokej"].pk), follow=True)
    assert "Vyberte sport ze svého rozsahu" in response.content.decode()
    assert not ChangeThreshold.objects.filter(metric=metric, value=1.5).exists()
    response = client.post(_url(metric), _form(lab, platna="1", value="1,6", sport=""),
                           follow=True)
    assert "rozhodne správce nebo metodik odpovědný za produkt" in response.content.decode()
    proposal = ChangeThreshold.objects.get(metric=metric, value=1.6)
    assert proposal.status == Status.PROPOSED and proposal.sport is None
    general = thresholds.propose(metric, "mdc", value=2.9, source_kind="literatura",
                                 citation="obecný návrh")
    response = client.post(_url(metric), {"akce": "prijmout", "zaznam": general.pk},
                           follow=True)
    assert "Tady jen navrhujete" in response.content.decode()
    general.refresh_from_db()
    assert general.status == Status.PROPOSED


def test_obecnou_hodnotu_navrhne_kdo_neodpovida_za_druh_testu(lab):  # noqa: F811
    org, metric = lab["org"], lab["metric"]                       # cmj_height = force plate
    spiro = User.objects.create(username="spiro", organization=org, role=Role.METHODOLOGIST)
    access.grant(spiro, configured=True, all_families=False, families=["spiro"])
    client = _client(spiro)
    client.post(_url(metric), _form(lab, platna="1", sport=""))
    proposal = ChangeThreshold.objects.get(metric=metric, sport=None, value=2.1)
    assert proposal.status == Status.PROPOSED and proposal.proposed_by == spiro
    response = client.post(_url(metric), {"akce": "prijmout", "zaznam": proposal.pk}, follow=True)
    assert "Tady jen navrhujete" in response.content.decode()
    proposal.refresh_from_db()
    assert proposal.status == Status.PROPOSED
    # pro sport (má všechny sporty) rozhoduje jako metodik sportu
    client.post(_url(metric), _form(lab, platna="1"))
    assert ChangeThreshold.objects.get(metric=metric, sport=lab["florbal"]).status == Status.ACTIVE

    laborant = User.objects.create(username="lab", organization=org, role=Role.LAB)
    assert _client(laborant).get(_url(metric)).status_code == 200      # číst může
    assert _client(laborant).post(_url(metric), _form(lab)).status_code == 403


def test_spatne_vyplneny_formular(lab):  # noqa: F811
    client = _client(lab["admin"])
    metric = lab["metric"]
    for extra, text in [({"value": ""}, "kladné číslo"), ({"value": "abc"}, "musí být čísla"),
                        ({"source_kind": ""}, "druh zdroje"),
                        ({"citation": ""}, "napište zdroj")]:
        response = client.post(_url(metric), _form(lab, detail="dlouhý popis", **extra))
        html = response.content.decode()
        assert text in html and 'id="pridat" open' in html
        # co bylo vyplněné, ve formuláři zůstane
        assert "dlouhý popis</textarea>" in html
        assert f'<option value="{lab["florbal"].pk}" selected>' in html
    assert not ChangeThreshold.objects.filter(metric=metric, sport=lab["florbal"]).exists()


def test_swc_z_normy(lab):  # noqa: F811
    metric = lab["metric"]
    norm = Norm.objects.create(organization=lab["org"], metric=metric, sport=lab["florbal"],
                               sex="F", mean=32.0, sd=4.5, sample_size=60,
                               source_citation="Normy florbalistek, Studie 2025")
    client = _client(lab["admin"])
    page = client.get(_url(metric)).content.decode()
    assert f'data-navrh-norma="{norm.pk}"' in page and "0,2 × SD normy (4,5 cm)" in page
    client.post(_url(metric), {"akce": "prijmout_normu", "norma": norm.pk})
    swc = ChangeThreshold.objects.get(metric=metric, kind="swc")
    assert (swc.value, swc.status, swc.source_kind, swc.norm) == (0.9, Status.ACTIVE, "norma", norm)
    assert swc.scope_label == "Florbal · ženy" and swc.sample_size == 60
    assert f'data-navrh-norma="{norm.pk}"' not in client.get(_url(metric)).content.decode()

    other = Norm.objects.create(organization=lab["org"], metric=metric, sport=lab["hokej"],
                                mean=40.0, sd=5.0, source_citation="Normy hokej 2024")
    client.post(_url(metric), {"akce": "odmitnout_normu", "norma": other.pk, "reason": "stará"})
    assert f'data-navrh-norma="{other.pk}"' not in client.get(_url(metric)).content.decode()
    assert ChangeThreshold.objects.get(norm=other).status == Status.REJECTED


def test_hodnoty_a_navrhy_sportu_jsou_videt_u_vysledku_i_u_sportu(lab):  # noqa: F811
    from apps.catalog import answers

    metric, client = lab["metric"], _client(lab["admin"])
    thresholds.activate(thresholds.propose(metric, "mdc", value=2.0, sport=lab["florbal"],
                                           source_kind="literatura", citation="x"))
    thresholds.propose(metric, "mdc", value=1.5, sport=lab["hokej"], source_kind="literatura",
                       citation="y")
    page = client.get(answers.result_url(metric, answers.CHANGE)).content.decode()
    assert f"Vlastní hodnotu už mají: {lab['florbal'].name} (2 cm)" in page
    rows = {code: client.get(reverse("sport_detail", args=[lab[code].pk]) + "?krok=3")
            .content.decode() for code in ("florbal", "hokej")}
    assert "chyba měření 2,0 cm" in rows["florbal"] and "čeká návrh" in rows["hokej"]


# --- návrhy z literatury ------------------------------------------------------------------

ABSTRACT = ("Twenty-four female floorball players (16-19 years) performed countermovement jumps "
            "on a force plate on two days one week apart. The intraclass correlation coefficient "
            "was 0.94 and the standard error of measurement was 0.8 cm. Between-subject SD was "
            "4.1 cm.")
CANDIDATE = {"pmid": "222", "title": "Reliability of CMJ in youth floorball players",
             "authors": "Novak A, Svoboda B", "journal": "J Sports Sci", "year": 2024,
             "doi": "10.1000/cmj", "abstract": ABSTRACT,
             "url": "https://pubmed.ncbi.nlm.nih.gov/222/"}


@pytest.fixture
def pubmed(monkeypatch):
    calls = []

    def search(term, retmax=8):
        calls.append(term)
        return ["222"]

    monkeypatch.setattr(lookup, "search_pubmed", search)
    monkeypatch.setattr(lookup, "fetch_pubmed_many", lambda ids: [CANDIDATE] if ids else [])
    return calls


def _finding(*stats, sport="podobny", n=24, sex="F", age="16-19 years"):
    return {"clanek": "A1", "populace": {"n": n, "vek": age, "pohlavi": sex,
                                        "sport": "floorball", "uroven": ""},
            "test": "CMJ na silové plošině", "odstup": "7 dní",
            "statistiky": [dict(zip(("druh", "hodnota", "jednotka", "veta"), s, strict=True))
                           for s in stats],
            "sport_shoda": sport, "shoda": "florbalistky podobného věku", "vyhrady": "malý vzorek"}


SEM = ("SEM", 0.8, "cm", "The intraclass correlation coefficient was 0.94 and the standard "
                         "error of measurement was 0.8 cm.")


def test_bez_modelu_hledani_nejde(lab, settings):  # noqa: F811
    settings.LLM_ENABLED = False
    page = _client(lab["admin"]).get(_url(lab["metric"])).content.decode()
    assert "Jazykový model není zapnutý" in page
    with pytest.raises(threshold_ai.SearchError, match="není zapnutý"):
        threshold_ai.start(lab["metric"], kind="mdc", scope={})


def test_navrh_z_literatury_overi_cisla_a_spocita_mdc(lab, model, pubmed):  # noqa: F811
    metric, admin = lab["metric"], lab["admin"]
    model.replies = [json.dumps({"dotazy": ['"countermovement jump" AND reliability']}),
                     json.dumps({"nalezy": [_finding(SEM)]}, ensure_ascii=False)]
    client = _client(admin)
    response = client.post(_url(metric), {"akce": "navrh_ai", "kind": "mdc",
                                          "sport": lab["florbal"].pk, "sex": "F",
                                          "age_min": "15", "age_max": "19"}, follow=True)
    assert "1 návrh" in response.content.decode()
    assert pubmed == ['"countermovement jump" AND reliability']
    proposal = ChangeThreshold.objects.get(metric=metric, status=Status.PROPOSED)
    assert proposal.value == round(1.96 * math.sqrt(2) * 0.8, 2) == 2.22
    assert (proposal.typical_error, proposal.mdc_level, proposal.sample_size) == (0.8, 95, 24)
    assert proposal.scope_label == "Florbal · ženy · 15–19 let"
    assert proposal.doi == "10.1000/cmj" and proposal.citation.startswith("Novak A et al. (2024)")
    assert "MDC95 = 1,96 × √2 × SEM" in proposal.detail and "0.8 cm" in proposal.detail
    assert proposal.ai["shoda"] == ["podobný sport", "n = 24", "stejné pohlaví", "věk sedí"]
    search = ThresholdSearch.objects.get()
    assert (search.status, search.found, search.candidates) == ("hotovo", 1, 1)

    # modelu odešel jen popis ukazatele, testu a skupiny a abstrakty – nic o klientech
    sent = json.dumps([r["body"] for r in model.requests], ensure_ascii=False)
    assert "Florbal" in sent and "FTVS-0001" not in sent and lab["junior"].code not in sent

    # přijetí: platí pro skupinu a článek je v knihovně jako navržený, k ověření
    client.post(_url(metric), {"akce": "prijmout", "zaznam": proposal.pk})
    proposal.refresh_from_db()
    assert proposal.status == Status.ACTIVE
    article = Article.objects.get(pmid="222")
    assert article.status == Article.Status.SUGGESTED and proposal.article == article
    assert metric in article.metrics.all()
    assert thresholds.ThresholdIndex().mdc_value(metric, lab["junior"]) == 2.22


def test_vymyslena_veta_ani_cislo_neprojdou(lab, model, pubmed):  # noqa: F811
    model.replies = [json.dumps({"dotazy": ["cmj reliability"]}), json.dumps({"nalezy": [
        _finding(("SEM", 0.5, "cm", "The standard error of measurement was 0.5 cm.")),
        _finding(("SEM", 0.6, "cm", "The intraclass correlation coefficient was 0.94 and the "
                                    "standard error of measurement was 0.8 cm.")),
    ]})]
    search = threshold_ai.start(lab["metric"], kind="mdc", scope={"sport": lab["florbal"]})
    assert search.found == 0 and "nenašel číslo" in search.note
    assert not ChangeThreshold.objects.filter(status=Status.PROPOSED).exists()


@pytest.mark.parametrize("stats, kind, expected", [
    ([("SEM", 8, "mm", "The standard error of measurement was 0.8 cm.")], "mdc", None),
    ([("ICC", 0.94, "", "The intraclass correlation coefficient was 0.94 and the standard error "
                        "of measurement was 0.8 cm."),
      ("SD", 4.1, "cm", "Between-subject SD was 4.1 cm.")], "mdc",
     round(1.96 * math.sqrt(2) * 4.1 * math.sqrt(1 - 0.94), 2)),
    ([("SD", 4.1, "cm", "Between-subject SD was 4.1 cm.")], "swc", 0.82),
])
def test_vypocet_z_icc_a_sd_a_kontrola_jednotek(lab, stats, kind, expected):  # noqa: F811
    computed, issues = threshold_ai.verify(_finding(*stats), {"A1": CANDIDATE}, lab["metric"],
                                           kind)
    if expected is None:          # 8 mm ve větě není (stojí tam 0.8 cm) – vynecháno
        assert computed is None and any("číslo ve větě" in i for i in issues)
    else:
        assert computed["value"] == expected


def test_prevod_jednotek(lab):  # noqa: F811
    candidate = {**CANDIDATE, "abstract": "The SEM was 8 mm."}
    computed, _ = threshold_ai.verify(_finding(("SEM", 8, "mm", "The SEM was 8 mm.")),
                                      {"A1": candidate}, lab["metric"], "mdc")
    assert computed["typical_error"] == 0.8 and computed["value"] == 2.22
    computed, issues = threshold_ai.verify(_finding(("SEM", 8, "N", "The SEM was 8 mm.")),
                                           {"A1": candidate}, lab["metric"], "mdc")
    assert computed is None and any("převod nejde" in i for i in issues)


def test_navrh_ukaze_co_by_nahradil(lab):  # noqa: F811
    metric = lab["metric"]
    thresholds.activate(thresholds.propose(metric, "mdc", value=2.5, sport=lab["florbal"],
                                           source_kind="literatura", citation="a"))
    proposal = thresholds.propose(metric, "mdc", value=2.0, sport=lab["florbal"],
                                  source_kind="literatura", citation="b")
    general = thresholds.propose(metric, "mdc", value=2.8, source_kind="literatura", citation="c")
    page = _client(lab["admin"]).get(_url(metric)).content.decode()
    for record, now in ((proposal, "2,5 cm"), (general, "3 cm")):
        card = page.split(f'data-navrh="{record.pk}"')[1].split("</form>")[0]
        assert f"Teď platí {now}." in card and 'name="reason"' in card and "required" in card


def test_skupina_bez_vlastni_hodnoty_ma_tu_co_na_ni_plati(lab):  # noqa: F811
    """Řádek skupiny ukazuje totéž, co použije zpráva: co nemá vlastní, z nejkonkrétnější širší."""
    metric, florbal = lab["metric"], lab["florbal"]

    def value(kind, number, **scope):
        return thresholds.activate(thresholds.propose(
            metric, kind, value=number, source_kind="literatura", citation="x", **scope))

    value("mdc", 2.0, sport=florbal)
    value("mdc", 9.0, sport=lab["hokej"])
    value("mdc", 1.5, sport=florbal, sex="F", age_min=15, age_max=19)
    value("swc", 0.5, sport=florbal, sex="F", age_min=16, age_max=17)
    value("swc", 4.0, sport=florbal, sex="M")
    value("swc", 0.7, sport=florbal, sex="F")
    page = _client(lab["admin"]).get(_url(metric) + f"?pro={florbal.pk}")
    rows = {" · ".join(filter(None, [r["head"], r["more"]])): r for r in page.context["rows"]}
    assert list(rows)[:2] == ["Všichni", "Florbal"] and list(rows)[-1].endswith("Hokej")
    shown = {name: [(v["value"], v["own"]) for v in r["values"]] for name, r in rows.items()}
    assert shown["Florbal · dívky · 16–17 let"] == [(1.5, False), (0.5, True)]
    assert shown["Florbal · muži"] == [(2.0, False), (4.0, True)]
    assert shown["Florbal · ženy"] == [(2.0, False), (0.7, True)]     # ne hodnota jen pro 15–19 let
    assert shown["Florbal"] == [(2.0, True), (None, False)]
    # pruh: odkud je změna skutečná a dokud je jen malá, všechny na jedné ose
    men, girls = rows["Florbal · muži"], rows["Florbal · dívky · 16–17 let"]
    assert float(men["mala"]) == pytest.approx(float(men["sum"]), abs=.2) and girls["mala"] == ""
    assert float(girls["sum"]) / float(men["sum"]) == pytest.approx(.75, abs=.01)
    # kdo přijde od hokeje, má první hokej
    page = _client(lab["admin"]).get(_url(metric) + f"?pro={lab['hokej'].pk}")
    assert [r["head"] for r in page.context["rows"]][:2] == ["Všichni", "Hokej"]
