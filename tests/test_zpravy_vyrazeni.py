"""
Vyřadit ze zprávy (docs/zpravy.md): křížek u části, výsledku, testu, grafu a řádku tabulky.

Jedno pravidlo: co člověk vyřadí, zmizí z celé zprávy, nic jiného se místo toho neukáže a nic
dalšího nezmizí. Text, do kterého nikdo nesáhl, se přizpůsobí; všechno jde vrátit.
"""

import re
from datetime import date

import pytest
from django.test import Client
from django.urls import reverse

from apps.analytics import readiness
from apps.catalog.models import (
    Ability,
    Direction,
    MetricDef,
    Protocol,
    ProtocolMetric,
    SportDemand,
    TestFamily,
)
from apps.core import access
from apps.core.models import AuditLog
from apps.evidence.models import Article
from apps.measurements.models import Measurement, Mode, ProtocolRun, Side, Trial
from apps.reports import (
    adjust,
    block_data,
    facts,
    markup,
    narrative,
    period,
    readers,
    results,
    services,
    team,
)
from apps.reports.models import Audience, Report, TeamReport
from apps.reports.removed import Removed, key_of, qualifiers_of, variant
from apps.rules.models import Rule, RuleArticle
from apps.subjects.models import Sport
from tests.test_obdobi_a_doporuceni import org  # noqa: F401
from tests.test_report_content import lab, mereni  # noqa: F401
from tests.test_zpravy_obdobi_bloky import _setup as obdobi
from tests.test_zpravy_obdobi_bloky import _short
from tests.test_zpravy_skladba import _draft
from tests.test_zpravy_tymove import _create
from tests.test_zpravy_tymove import _setup as tym
from tests.zpravy import Stranka, formular, podrobna, prvky

NALEZ = "Výška výskoku 30,5 cm je pod 35,0 cm."


def _client(user):
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def s(lab):  # noqa: F811
    return Stranka(_client(lab["user"]), _draft(lab))


@pytest.fixture
def iso(lab):  # noqa: F811
    """K výskoku ještě izokinetika: jeden ukazatel po stranách, režimech a rychlostech."""
    report = _draft(lab)
    session = report.session
    moment = MetricDef.objects.create(code="ir_torque", name="Rotace ramene", unit="Nm",
                                      family=TestFamily.DYNAMOMETRY, decimals=1)
    protocol = Protocol.objects.create(code="iso", name="Izokinetika", family=moment.family)
    ProtocolMetric.objects.create(protocol=protocol, metric=moment, is_primary=True)
    # výška výskoku se měří i v druhém testu
    ProtocolMetric.objects.create(protocol=protocol, metric=lab["skok"], order=2)
    trial = Trial.objects.create(
        protocol_run=ProtocolRun.objects.create(session=session, protocol=protocol), number=1)
    for value, side, mode in ((40, "L", "con"), (42, "R", "con"), (50, "L", "ecc"),
                              (52, "R", "ecc")):
        Measurement.objects.create(trial=trial, metric=moment, value=value, side=Side(side),
                                   mode=Mode(mode), speed=60)
    Measurement.objects.create(trial=trial, metric=lab["skok"], value=31.5)
    services.rebuild_summary(report, step=False)
    return Stranka(_client(lab["user"]), Report.objects.get(pk=report.pk))


def _cte(page, **kde) -> str:
    """Co čtenář vidí: text hotové zprávy bez značek."""
    html = re.sub(r"(?s)<(style|script|head|svg)\b.*?</\1>", " ", page.zprava(upravy=False, **kde))
    text = " ".join(markup.plain(re.sub(r"</(td|th|p|li|h\d|div)>", " ", html)).split())
    return re.sub(r"Zpracováno \S+ \S+", "", text)                   # čas vykreslení


# --- co má křížek ----------------------------------------------------------------------------------

def test_krizek_ma_vse_krome_hlavicky_a_dolozky(s):
    krizky = s.krizky()
    assert {n for (druh, _), n in krizky.items() if druh == "cast"} == {
        "To hlavní", "Co s tím", "Co jsme naměřili"}
    assert krizky[("ukazatel", "cmj_height")] == "Výška výskoku"
    assert "Všechny naměřené hodnoty" in krizky.values()
    lekar = s.krizky(pro="lekar")
    assert lekar[("test", "cmj")] == "Výskok z podřepu"
    assert {"Výška výskoku", "Síla stisku levá", "Protokoly"} <= set(lekar.values())
    assert any(n.startswith("graf ") for n in lekar.values())
    # jméno, sport ani datum měření křížek nemá a doložka taky ne
    assert not {"Klient", "Datum měření", "Pohlaví / věk"} & set(lekar.values())
    assert "vždy" in s.odmitne("vyradit", druh="cast", klic=s.report.composition[-1]["id"])
    # slovo „vyřadit“ je i v okénkách
    okenko = s.client.get(s.adresa, {"okno": "cast", "klic": s.cast("Co s tím")}).content.decode()
    assert "Vyřadit celou část" in okenko and "Jen ve zprávě pro klienta" in okenko
    page = s.client.get(reverse("report_detail", args=[s.report.pk])).content.decode()
    assert "Kliknutím změníte, křížkem × vyřadíte." in page


def test_citovane_zdroje_krizek_nemaji(s):
    article = Article.objects.create(title="Výskok a síla", authors="Novák J", year=2023,
                                     status=Article.Status.APPROVED)
    RuleArticle.objects.create(rule=Rule.objects.get(), article=article)
    lekar = Stranka(s.client, s.report, "lekar")
    zdroje = next(klic for klic, jmeno in lekar.casti() if "zdroje" in jmeno.lower())
    assert "Výskok a síla" in _cte(lekar) and ("cast", zdroje) not in lekar.krizky()
    assert "vždy" in lekar.odmitne("vyradit", druh="cast", klic=zdroje)


def test_hotova_zprava_krizky_ani_zbytky_znacek_nema(s, lab):  # noqa: F811
    lab["skok"].athlete_text = "Jak vysoko vyskočíte."
    lab["skok"].save()
    s.prepis("Jak vysoko vyskočíte.", "Výška skoku.")
    s.vyrad("prvek", next(k for d, k in s.krizky() if d == "prvek"))
    for pro in Audience.values:
        for report in (s.report, podrobna(s.report)):
            html = services.render_html(readers.variant(report, pro))
            assert "data-vyradit" not in html and "Vyřazeno" not in html and "u-x" not in html
            # po značkách nezůstal kus slova („<spanpraveno>“, „"ova-tabulka“)
            assert "praveno>" not in html and not re.search(r'="[^"<>]*"[a-z]', html)


# --- nic jiného se místo vyřazeného neukáže -----------------------------------------------------------

def test_misto_klicoveho_vysledku_se_neukazou_ostatni(s):
    assert "Síla stisku" not in _cte(s, tisk=True)           # krátká zpráva má jen klíčové
    for pro in ("sportovec", "trener"):
        page = Stranka(s.client, s.report, pro)
        assert "Výška výskoku" in _cte(page, tisk=True)
    s.vyrad("ukazatel", "cmj_height")
    for pro in ("sportovec", "trener"):
        page = Stranka(s.client, s.report, pro)
        text = _cte(page, tisk=True).replace(NALEZ, "")
        assert "Výška výskoku" not in text and "Síla stisku" not in text, pro
        assert "Vyřazeno: Výška výskoku" in page.zprava()
    # lékař vidí celé testy: ostatní výsledky zůstaly, graf vyřazeného ne
    lekar = _cte(s, pro="lekar").replace(NALEZ, "")
    assert "Síla stisku" in lekar and "Výška výskoku" not in lekar
    s.uprav("vratit", druh="ukazatel", klic="cmj_height")
    assert "30,5" in _cte(s, tisk=True) and "Vyřazeno" not in s.zprava()


def test_pocet_karet_se_vyrazenym_neuvolni(iso):
    """Zpráva ukazuje nejvýš N výsledků: vyřazený svoje místo nepustí dalšímu."""
    cast = next(e for e in iso.report.composition if e["blok"] == "vysledky_karty")
    cast["volby"]["nejvys"] = 2
    iso.report.save()
    karty = [k for d, k in iso.krizky() if d == "ukazatel"]
    pred = [n for n in prvky(iso.zprava()) if "zz-karta" in n.css]
    assert len(pred) == 2 and "ir_torque|/ecc/60/" not in karty     # druhý režim je v tabulce
    iso.vyrad("ukazatel", "ir_torque|/con/60/")
    zbyly = [n for n in prvky(iso.zprava()) if "zz-karta" in n.css]
    assert len(zbyly) == 1 and "ir_torque" not in str(zbyly[0].attrs)


def test_vyrazenou_cast_nenahradi_jina(s):
    s.vyrad("cast", s.cast("Co s tím"))
    assert [n for _, n in s.casti()] == ["To hlavní", "Co jsme naměřili"]
    assert "Zařadit plyometrický" not in _cte(s)
    s.uprav("vratit", druh="cast", klic=next(
        e["id"] for e in s.report.composition if e["blok"] == "co_s_tim"))
    s.vyrad("cast", s.cast("To hlavní"))
    assert [n for _, n in s.casti()] == ["Co s tím", "Co jsme naměřili"]
    assert "<h2>1. " not in s.zprava(upravy=False, tisk=True)     # kapitoly se nezačaly číslovat


def test_souhrn_za_obdobi_nic_nedoplni(org):  # noqa: F811
    d = obdobi(org)
    page = Stranka(d["client"], _short(d), "trener")
    pred = [n for _, n in page.casti()]
    assert "Hodnoty po měřeních" in pred
    page.vyrad("cast", page.cast("Hodnoty po měřeních"))
    # tabulka se nepřesunula pod karty výsledků
    assert "Hodnoty po měřeních" not in _cte(page)
    assert "Vyřazeno: část Hodnoty po měřeních" in page.zprava()
    klient = Stranka(d["client"], page.report, "sportovec")
    klient.vyrad("cast", klient.cast("To hlavní"))
    assert "Doporučení v období a jejich plnění" not in _cte(klient)


# --- výsledek zmizí všude, jen on ------------------------------------------------------------------------

def test_jedna_strana_nebo_rezim_a_ostatni_zustanou(iso):
    lekar = Stranka(iso.client, iso.report, "lekar")
    assert "excentricky" in _cte(lekar)
    for strana in "LR":
        lekar.vyrad("ukazatel", f"ir_torque|{strana}/ecc/60/")
    assert "koncentricky · 60°/s" in _cte(iso, tisk=True)
    assert "excentricky" not in _cte(lekar)
    assert "Vyřazeno: Rotace ramene (levá · excentricky · 60°/s)" in lekar.zprava()
    lekar.vyrad("ukazatel", "ir_torque|L/con/60/")                  # řádek = jedna strana
    text = _cte(lekar)
    assert "levá · koncentricky" not in text and "pravá · koncentricky" in text
    shown = facts.build(iso.report.session, [], [], adjustments=iso.report.common_edits)
    assert [i["upresneni"] for i in shown["klicove_metriky"]
            if i["metrika"] == "Rotace ramene"] == ["pravá, koncentricky, 60 °/s"]
    assert not [a for a in shown["asymetrie"] if a["metrika"] == "Rotace ramene"]
    assert "Tahle část ve zprávě už není" in iso.odmitne(
        "vyradit", druh="ukazatel", klic="ir_torque|nesmysl")


def test_cely_test_a_ukazatel_ktery_se_meri_i_jinde(iso):
    lekar = Stranka(iso.client, iso.report, "lekar")
    lekar.vyrad("test", "iso")
    text = _cte(lekar)
    assert "Izokinetika" not in text and "Rotace ramene" not in text
    assert "Výška výskoku" in text and "31,5" not in text       # z druhého testu zůstala
    assert "Vyřazeno: test Izokinetika" in lekar.zprava()
    assert "Rotace ramene" not in _cte(iso, tisk=True)
    session = iso.report.session
    assert adjust.hidden_metrics(iso.report.common_edits, session) == {"ir_torque"}
    shown = facts.build(session, [], [], adjustments=iso.report.common_edits)
    assert shown["protokoly"] == ["Výskok z podřepu"]
    assert {i["metrika"] for i in shown["klicove_metriky"]} == {"Výška výskoku"}
    lekar.uprav("vratit", druh="test", klic="iso")
    assert "Rotace ramene" in _cte(lekar)


def test_radek_sloupec_a_graf_jen_odsud(s):
    lekar = Stranka(s.client, s.report, "lekar")
    html = lekar.zprava()
    sloupec = next(n.attrs["data-sloupec"] for n in prvky(html) if "data-sloupec" in n.attrs
                   and "Posouzení" in markup.plain(html[n.open_end:n.close]))
    pred = _cte(lekar)
    lekar.vyrad("prvek", sloupec, puvodni="sloupec Posouzení změny")
    html, text = lekar.zprava(upravy=False), _cte(lekar)
    assert "Posouzení změny" not in text and "Výška výskoku" in text and pred != text
    radky = [r for n in prvky(html) if n.tag == "table" for r in markup._rows(n)]
    sirky = {len(markup._cells(r)) for r in radky if len(markup._cells(r)) > 2}
    assert sirky and max(sirky) <= 5                               # ubyla celá, ne jen záhlaví
    # řádek z hlavičky a graf
    protokoly = next(k for (d, k), n in lekar.krizky().items() if n == "Protokoly")
    lekar.vyrad("prvek", protokoly, puvodni="Protokoly")
    assert "Protokoly" not in _cte(lekar) and "Datum měření" in _cte(lekar)
    graf = next((d, k) for (d, k), n in lekar.krizky().items() if n.startswith("graf "))
    grafu = lekar.zprava(upravy=False).count("<figure")
    lekar.vyrad(*graf, puvodni="graf")
    assert lekar.zprava(upravy=False).count("<figure") == grafu - 1
    assert lekar.zprava().count("Vyřazeno:") >= 3
    for _ in range(3):
        lekar.uprav("zpet")
    assert _cte(lekar) == pred


def test_tabulka_bez_radku_nezustane_prazdna(org):  # noqa: F811
    d = obdobi(org)
    page = Stranka(d["client"], podrobna(_short(d)), "lekar")
    cile = page.cast("Cíle")
    radky = [k for d_, k in page.krizky() if d_ == "prvek" and k.startswith("obdobi_cile|radek")]
    assert cile and len(radky) == 1
    page.vyrad("prvek", radky[0], puvodni="Výška výskoku")
    html = page.zprava(upravy=False)
    assert "Cíle" in html and "Aktuálně" not in html                  # záhlaví samo nezůstalo


def test_klic_jednoho_mereni():
    q = {"side": "L", "mode": "con", "speed": 60.0, "segment": ""}
    metric = MetricDef(code="torque")
    assert key_of(metric, q) == "torque|L/con/60/" and qualifiers_of("L/con/60/") == q
    assert key_of(metric, {"side": "B"}) == "torque" and variant(None) == ""
    both = Removed(variants={"torque|/con/60/"})
    assert both and both.covers(metric, q) and both.covers(metric, {**q, "side": "R"})
    assert not both.covers(metric, {**q, "speed": 180.0}) and not both.covers(metric, {})
    one = Removed(variants={"torque|R/con/60/"})
    assert not one.covers(metric, q) and one.covers_sides(metric, {**q, "side": ""})
    assert not Removed() and Removed({"torque"}).covers(metric, q)


# --- pro koho ---------------------------------------------------------------------------------------------

def test_krizek_plati_pro_vsechny_a_jde_zmenit_na_jednoho(s):
    stav = s.vyrad("ukazatel", "cmj_height")
    assert stav["vyrazeno"] == {"druh": "ukazatel", "klic": "cmj_height",
                                "nazev": "Výška výskoku", "jen": "klientovi"}
    assert "30,5" not in _cte(s, pro="lekar").replace(NALEZ, "")
    stav = s.uprav("vyradit-jen", druh="ukazatel", klic="cmj_height")
    assert stav["hlaska"] == "Vyřazeno jen klientovi, ostatním to zůstalo."
    assert "30,5" not in _cte(s, tisk=True).replace(NALEZ, "")
    assert "30,5 cm" in _cte(s, pro="lekar").replace(NALEZ, "")
    assert list(s.report.adjustments["ukazatel"]) == ["cmj_height@sportovec"]
    s.uprav("zpet")
    assert list(s.report.adjustments["ukazatel"]) == ["cmj_height"]
    # poslední karta je pryč, ostatní hodnoty si klient rozklikne dál
    assert "Síla stisku" in _cte(s) and "Všechny naměřené hodnoty" in s.krizky().values()
    # totéž u části; čtenář, kterému se vrátí, ji má na svém místě
    s.uprav("zpet")
    cast = s.cast("Co jsme naměřili")
    assert s.vyrad("cast", cast)["vyrazeno"]["jen"] == "klientovi"
    trener = Stranka(s.client, s.report, "trener")
    assert "Co jsme naměřili" not in [n for _, n in trener.casti()]
    s.uprav("vyradit-jen", druh="cast", klic=cast)
    assert "Co jsme naměřili" in [n for _, n in trener.casti()]
    assert "Co jsme naměřili" not in [n for _, n in s.casti()]


def test_jen_pro_klienta_plati_i_u_vysledku(s):
    """Zaškrtnuté „Jen ve zprávě pro klienta“ se u výsledku dřív ztratilo a zmizel i lékaři."""
    stav = s.vyrad("ukazatel", "cmj_height", jen=True)
    assert stav["vyrazeno"]["jen"] == ""
    assert "30,5 cm" in _cte(s, pro="lekar").replace(NALEZ, "")
    assert "30,5" not in _cte(s, tisk=True).replace(NALEZ, "")
    log = AuditLog.objects.filter(object_type="Report", detail__akce="vyřazeno").latest("pk")
    assert log.detail["polozka"] == "Výška výskoku" and log.detail["jen"] == "sportovec"


# --- text a doporučení --------------------------------------------------------------------------------------

def test_text_od_aplikace_jde_s_vysledky_text_cloveka_zustane(iso):
    assert "výška výskoku" in iso.report.summary
    stav = iso.vyrad("ukazatel", "cmj_height")
    assert "výška výskoku" not in stav["summary"] and "Od napsání textu" not in stav["upozorneni"]
    assert services.summary_state(iso.report) == ""
    stav = iso.uprav("zpet")
    assert "výška výskoku" in stav["summary"]
    # do textu někdo sáhl: zůstane a stránka u něj řekne, že je starší
    iso.uprav("formular", pole="summary", summary="Výška výskoku klesla, příště to ověříme.")
    stav = iso.vyrad("ukazatel", "cmj_height")
    assert stav["summary"] == "Výška výskoku klesla, příště to ověříme."
    assert "Od napsání textu se změnily výsledky" in stav["upozorneni"]


def test_vyrazena_doporuceni_stranka_pripomene(s, lab):  # noqa: F811
    s.uprav("formular", pole="komu", komu=["sportovec", "trener"])
    assert "vyřazená" not in s.uprav("stav")["nabidka"]
    stav = s.vyrad("cast", s.cast("Co s tím"))
    assert "ze zprávy pro klienta a trenéra vyřazená" in stav["nabidka"]
    access.grant(lab["user"], reports_release=True)
    page = s.client.post(reverse("report_release", args=[s.report.pk]),
                         formular(s.report)).content.decode()
    assert "Neříká tedy, co má klient dělat." in page.split("data-dotaz")[1].split("</div>")[0]
    s.report.refresh_from_db()
    assert s.report.is_editable
    stav = s.uprav("vratit", druh="rady", klic="rady")
    assert "vyřazená" not in stav["nabidka"] and "Co s tím" in [n for _, n in s.casti()]
    trener = Stranka(s.client, s.report, "trener")
    assert "Co s tím" in [n for _, n in trener.casti()]


def test_smazany_text_to_hlavni_je_vyrazena_cast(s):
    u = s.jednotka(NALEZ, druh="hlavni")
    stav = s.vyrad("hlavni", u["klic"])
    assert stav["vyrazeno"]["druh"] == "cast" and stav["vyrazeno"]["nazev"] == "To hlavní"
    assert "To hlavní" not in [n for _, n in s.casti()] and s.report.summary
    s.uprav("zpet")
    assert "To hlavní" in [n for _, n in s.casti()]


def test_vyrazeny_vysledek_neni_nezmereny(lab):  # noqa: F811
    """Profil vůči nárokům sportu o schopnosti bez vyřazeného výsledku mlčí, neřekne „neměřeno“."""
    sport = Sport.objects.create(organization=lab["org"], name="Tenis", code="tenis")
    lab["subject"].sport = sport
    lab["subject"].save()
    for name, metric in (("Výbušnost", lab["skok"]), ("Síla", lab["stisk"])):
        ability = Ability.objects.create(name=name, code=f"schopnost-{metric.code}")
        demand = SportDemand.objects.create(sport=sport, ability=ability, importance=3,
                                            status=SportDemand.Status.ACTIVE)
        demand.indicators.create(metric=metric)
    page = Stranka(_client(lab["user"]), _draft(lab, finding=False), "lekar")
    assert "Výbušnost" in _cte(page) and "Síla" in _cte(page)
    page.vyrad("ukazatel", "cmj_height")
    text = _cte(page)
    assert "Výbušnost" not in text and "bez měření" not in text and "Síla" in text


# --- obecná věta jen tehdy, když platí i s tím, co někdo vyřadil ---------------------------------------------

def test_nic_nevyslo_zprava_po_vyrazeni_netvrdi(s):
    lekar = Stranka(s.client, s.report, "lekar")
    nalez = next(n.attrs["data-klic"] for n in prvky(lekar.zprava())
                 if n.attrs.get("data-u") == "nalez")
    pred = _cte(lekar)
    lekar.vyrad("nalez", nalez)
    text = _cte(lekar)
    assert NALEZ not in text
    assert "Žádný výsledek nepřekročil" not in text and "nevyplývá žádné doporučení" not in text
    assert not {"Nálezy", "Doporučení"} & {n for _, n in lekar.casti()}
    html = lekar.zprava()                                 # vrátit to jde na místě, kde část stála
    assert html.index("Vývoj v čase") < html.index(f"Vyřazeno: {NALEZ}") < html.index("Zpracováno")
    lekar.uprav("vratit", druh="nalez", klic=nalez)
    assert _cte(lekar) == pred
    # vyřazený jediný test: zpráva netvrdí, že se nic neměřilo ani že chybí starší měření
    lekar.vyrad("test", "cmj")
    text = _cte(lekar)
    assert "nejsou zapsané žádné výsledky" not in text and "zatím není starší" not in text
    assert "Výsledky testů" not in text and "Vývoj v čase" not in text
    # přidat takovou část nemá smysl, nabídka řekne proč
    nabidka = lekar.client.get(lekar.adresa, {"okno": "pridat", "pro": "lekar", "za": ""})
    assert "Všechno, co v ní bylo, někdo vyřadil." in nabidka.content.decode()
    assert lekar.report.summary == NALEZ                             # nález zůstal, dokud ho někdo nevyřadí
    lekar.vyrad("nalez", nalez)
    assert lekar.report.summary == "Testování proběhlo 01. 03. 2026."


def test_pravdiva_obecna_veta_zustane(lab):  # noqa: F811
    page = Stranka(_client(lab["user"]), _draft(lab, finding=False), "lekar")
    veta = "Žádný výsledek nepřekročil hranice stanovené pravidly laboratoře."
    assert veta in _cte(page)
    page.vyrad("ukazatel", "grip")
    assert veta in _cte(page)


def test_doporuceni_bez_nalezu_s_komentarem(s):
    """Doporučení někdo vyřadil, komentář zůstal: část je ve zprávě, jen netvrdí, že nic nevyplývá."""
    lekar = Stranka(s.client, s.report, "lekar")
    nalez = next(n.attrs["data-klic"] for n in prvky(lekar.zprava())
                 if n.attrs.get("data-u") == "nalez")
    lekar.vyrad("nalez", nalez)
    s.report.custom_note = "Příští týden volněji."
    s.report.save()
    text = _cte(lekar)
    assert "Příští týden volněji." in text and "nevyplývá žádné doporučení" not in text


def test_hlavni_zpravy_netvrdi_ze_je_vse_stabilni(lab):  # noqa: F811
    hmotnost = MetricDef.objects.create(code="vaha", name="Tělesná hmotnost", unit="kg", decimals=1,
                                        family=TestFamily.FORCE_PLATE, mdc=1.0,
                                        direction=Direction.NEUTRAL)
    ProtocolMetric.objects.create(protocol=lab["protocol"], metric=hmotnost, is_primary=True, order=3)
    dny = [mereni(lab, date(2026, 1, 10), [38.0]), mereni(lab, date(2026, 3, 1), [43.0])]
    for den, kolik in zip(dny, (72.0, 72.4), strict=True):
        Measurement.objects.create(trial=Trial.objects.get(protocol_run__session=den), metric=hmotnost,
                                   value=kolik)
    report = services.build_draft(dny[1], user=lab["user"])
    page = Stranka(_client(lab["user"]), report, "lekar")
    page.uprav("pridat", blok="hlavni_zpravy", za=report.composition[0]["id"])
    assert "Zlepšení: Výška výskoku" in _cte(page)
    assert report.summary.endswith("Ostatní klíčové výsledky zůstaly na úrovni minulého měření.")
    page.vyrad("ukazatel", "cmj_height")
    text = _cte(page)
    assert "stabilní" not in text and "Hlavní zprávy" not in text
    assert report.summary == "Bez skutečné změny proti minulému měření: tělesná hmotnost."
    shown = facts.build(report.session, [], [], adjustments=report.common_edits)
    assert shown[narrative.NAMES_ONLY] == narrative.NAMES_ONLY_TEXT      # ví to i jazykový model
    page.uprav("zpet")
    # vyřazená hmotnost se nezměnila: věta o ostatních platí dál
    page.vyrad("ukazatel", "vaha")
    assert "Zlepšení: Výška výskoku" in _cte(page)
    page.uprav("zpet")
    Measurement.objects.filter(metric=lab["skok"], value=43.0).update(value=37.5)
    page.vyrad("ukazatel", "cmj_height")
    assert "Výsledky jsou stabilní" in _cte(page)
    assert "zůstaly na úrovni minulého měření" in Report.objects.get(pk=report.pk).summary
    # skutečně se změnila jen hmotnost: to stabilní výsledky nejsou
    Measurement.objects.filter(metric=hmotnost, value=72.4).update(value=75.0)
    text = _cte(page)
    assert "Skutečná změna: Tělesná hmotnost" in text and "stabilní" not in text


def test_obecna_veta_v_textu():
    same = {"metrika": "Výška", "upresneni": "", "jednotka": "cm", "zmena": 0.5,
            "zmena_posouzeni": "v pásmu chyby měření, bez prokazatelného posunu"}
    moved = {**same, "metrika": "Síla", "zmena_posouzeni": "zlepšení přesahující chybu měření"}
    unknown = {**same, "zmena_posouzeni": "nelze posoudit, metrika nemá stanovenou MDC"}
    new = {"metrika": "Stisk", "upresneni": "", "jednotka": "kg"}

    def holds(shown, removed):
        return narrative.holds_for_all(shown, removed, "zmena_posouzeni")

    assert holds([same], [same]) and holds([same], [new]) and holds([], [])
    assert not holds([same], [moved]) and not holds([same], [unknown])
    assert holds([new], [new]) and not holds([new], [same]) and not holds([], [same])
    assert narrative.changes([same]) == ["Klíčové výsledky zůstaly na úrovni minulého měření."]
    assert narrative.changes([same], names_only=True) == [
        "Bez skutečné změny proti minulému měření: výška."]
    assert narrative.changes([new]) == [narrative.FIRST]
    assert narrative.changes([new], names_only=True) == ["Poprvé měřeno: stisk."]


def test_shrnuti_vyskoku_netvrdi_nic_o_vyrazenem():
    def row(role, kind, name="Výška výskoku"):
        return {"metric": MetricDef(code=role, name=name, ods_role=role, unit="cm"),
                "qualifiers": {"side": "B"}, "verdict_kind": kind, "delta_txt": "+1,0",
                "verdict": "slovo" if kind else ""}

    def text(rows, removed=()):
        return results.ods_summary(rows, removed)["text"]

    outcome, driver = row("vysledek", "noise"), row("pricina", "better", "Síla")
    assert "prokazatelně nezměnil" in text([outcome], [row("vysledek", "noise")])
    for kind in ("better", "worse", "unknown"):
        assert text([outcome], [row("vysledek", kind)]) == ""
    assert text([outcome, driver], [row("vysledek", "worse")]) == (
        "Skutečně se změnil způsob provedení nebo hnací síla (síla).")
    changed, quiet = row("vysledek", "better"), row("pricina", "noise")
    assert "prokazatelná změna nenašla" in text([changed, quiet], [quiet])
    assert text([changed, quiet], [driver]) == "Skutečná změna výsledku (výška výskoku)."
    first = row("vysledek", "")
    assert text([first], [first]).startswith("První měření") and text([first], [outcome]) == ""


def test_model_nedostane_shrnuti_s_vyrazenym(s, lab):  # noqa: F811
    MetricDef.objects.filter(pk=lab["skok"].pk).update(ods_role="vysledek")
    MetricDef.objects.filter(pk=lab["stisk"].pk).update(ods_role="pricina")
    Measurement.objects.filter(metric=lab["stisk"], side=Side.LEFT).update(side=Side.BILATERAL)

    def shrnuti(**kde):
        return facts.build(s.report.session, [], [], **kde)["cmj_ods"]

    assert "výška výskoku" in shrnuti()["interpretace"]
    s.vyrad("ukazatel", "cmj_height")
    shown = shrnuti(adjustments=s.report.common_edits)
    assert "výskok" not in str(shown).lower() and shown["pricina"]


def test_semafor_vyrazeny_ukazatel_pocita_ale_nejmenuje(s, monkeypatch):
    signals = [{"kind": "dotaznik", "label": "Únava"},
               {"kind": "vykon", "label": "Výška výskoku", "metric": MetricDef(code="cmj_height")}]
    assert readiness.signals_text(signals) == "únava, Výška výskoku"
    assert readiness.signals_text(signals, Removed({"cmj_height"})) == "únava a další"
    assert readiness.signals_text(signals[1:], Removed({"cmj_height"})) == ""
    # stejně v části zprávy i v podkladech pro text
    light = {"color": "oranžová", "label": "pozor", "count": 2, "evaluated": 5, "signals": signals,
             "signals_txt": "únava, Výška výskoku"}
    monkeypatch.setattr(readiness, "for_session", lambda session: light)
    context = {"session": s.report.session, "hidden_metrics": Removed({"cmj_height"})}
    shown = block_data.readiness(None, context, {"dotazniky": False})["semafor"]
    assert shown["signals_txt"] == "únava a další" and shown["count"] == 2
    s.uprav("pridat", blok="pripravenost", za="")
    s.vyrad("ukazatel", "cmj_height")
    podklady = facts.build(s.report.session, [], [], composition=s.report.composition,
                           adjustments=s.report.common_edits)
    assert podklady["pripravenost"]["signaly"] == "únava a další"


def test_naroky_sportu_netvrdi_ze_je_vse_na_urovni(lab):  # noqa: F811
    sport = Sport.objects.create(organization=lab["org"], name="Tenis", code="tenis")
    lab["subject"].sport = sport
    lab["subject"].save()
    for name, metric, low, high in (("Výbušnost", lab["skok"], 60, 70), ("Síla", lab["stisk"], 10, 90)):
        ability = Ability.objects.create(name=name, code=f"schopnost-{metric.code}")
        demand = SportDemand.objects.create(sport=sport, ability=ability, importance=3,
                                            status=SportDemand.Status.ACTIVE)
        demand.indicators.create(metric=metric, target_low=low, target_high=high)
    page = Stranka(_client(lab["user"]), _draft(lab, finding=False), "lekar")
    Measurement.objects.filter(value=48.0).update(value=42.0)        # strany stejné, stisk v pásmu
    assert "Rezervy" in _cte(page)
    veta = "Hodnocené schopnosti jsou na úrovni"
    page.vyrad("ukazatel", "cmj_height")                     # vyřazená rezerva
    text = _cte(page)
    assert "Síla" in text and "Výbušnost" not in text and veta not in text
    page.uprav("zpet")
    SportDemand.objects.get(ability__name="Výbušnost").indicators.update(target_low=20)
    page.vyrad("ukazatel", "cmj_height")                     # vyřazená schopnost na úrovni
    assert veta in _cte(page)


def test_obdobi_netvrdi_ze_se_merilo_jen_jednou(org):  # noqa: F811
    d = obdobi(org)
    page = Stranka(d["client"], podrobna(_short(d)), "lekar")
    assert {"Klíčové ukazatele za období", "Hodnoty po měřeních", "Vývoj v období"} <= {
        n for _, n in page.casti()}
    for druh, klic in list(page.krizky()):
        if druh == "ukazatel":
            page.vyrad(druh, klic)
    text = _cte(page)
    for veta in ("víc než jedno měření", "nejsou hodnoty klíčových", "Bez hodnot"):
        assert veta not in text
    assert not {"Klíčové ukazatele za období", "Hodnoty po měřeních", "Vývoj v období"} & {
        n for _, n in page.casti()}


# --- týmová zpráva -------------------------------------------------------------------------------------------

def test_tym_po_vyrazeni_netvrdi_co_neplati(org):  # noqa: F811
    d = tym(org)
    _create(d)
    page = Stranka(d["client"], TeamReport.objects.get())
    text, vyskok = _cte(page), d["metric"].code
    assert "měření v období má 3 z nich" in text and "Bára Pomalá" in text
    # vyřazená klientka, která se zhoršila: o ostatních platí všechno dál, jen ne „nikdo z týmu“
    page.vyrad("klient", "FTVS-0102")
    text = _cte(page)
    assert "Nikdo z týmu" not in text and "V období neměřeno: Dana Chybí" in text
    assert "Zlepšení: Výška výskoku" in text
    # vyřazený jediný ukazatel: nikdo se tím nestane „v období neměřený“ ani tým stabilním
    page.uprav("zpet")
    stav = page.vyrad("ukazatel", vyskok)
    text = _cte(page)
    assert "měření v období má 3 z nich" in stav["summary"]
    assert "V období neměřeno: Dana Chybí." in text
    for veta in ("stabilní", "v pásmu chyby", "Nikdo z týmu", "nemá klíčové ukazatele"):
        assert veta not in text and veta not in stav["summary"]
    assert "Přehled týmu" not in text
    # vydaná zpráva to ví ze snímku, bez jména i kódu toho, co v ní není
    page.uprav("zpet")
    page.vyrad("klient", "FTVS-0102")
    team.release(page.report, user=d["lab"])
    page.report.refresh_from_db()
    assert page.report.snapshot["vse"] == {"sloupce": True, "zhorseni": True, "zmeny": True}
    assert "FTVS-0102" not in str(page.report.snapshot)
    portal = _client(d["coach"]).get(f"/trener/tymove-zpravy/{page.report.pk}/").content.decode()
    assert "Nikdo z týmu" not in portal and "Bára" not in portal


def test_tym_pravdive_vety_zustanou(org):  # noqa: F811
    d = tym(org)
    Measurement.objects.filter(value__in=(33.0, 28.0)).update(value=30.2)
    _create(d)
    page = Stranka(d["client"], TeamReport.objects.get())
    vety = ("Výsledky týmu jsou stabilní", "Nikdo z týmu se v období nezhoršil")
    assert all(veta in _cte(page) for veta in vety)
    page.vyrad("klient", "FTVS-0102")
    assert all(veta in _cte(page) for veta in vety)
    # skutečný posun bez „lépe – hůře“ (hmotnost) není stabilní výsledek
    MetricDef.objects.filter(pk=d["metric"].pk).update(direction=Direction.NEUTRAL)
    Measurement.objects.filter(value=30.5).update(value=39.0)
    stav = page.uprav("zpet")
    text = _cte(page)
    assert "stabilní" not in text and "Skutečná změna: Výška výskoku" in text
    assert "změna 1 z 3" in stav["summary"]


def test_tym_klient_a_ukazatel(org):  # noqa: F811
    d = tym(org)
    _create(d)
    page = Stranka(d["client"], TeamReport.objects.get())
    krizky = page.krizky()
    assert krizky[("klient", "FTVS-0101")] == "Anna Rychlá"
    vyskok = d["metric"].code
    assert krizky[("ukazatel", vyskok)].startswith("Výška výskoku")
    stav = page.vyrad("klient", "FTVS-0101", puvodni="Anna Rychlá")
    assert stav["vyrazeno"]["nazev"] == "Anna Rychlá" and stav["vyrazeno"]["jen"] == ""
    assert "Anna" not in str(page.report.adjustments) and "Anna" not in str(
        AuditLog.objects.filter(object_type="TeamReport").latest("pk").detail)
    assert "Anna Rychlá" not in _cte(page) and "Bára Pomalá" in _cte(page)
    assert "Vyřazeno: Anna Rychlá" in page.zprava()
    # text, do kterého nikdo nesáhl, počítá jen s těmi, kdo ve zprávě jsou
    assert "sdílí 3 klienti" in stav["summary"]
    page.vyrad("ukazatel", vyskok, puvodni="Výška výskoku")
    assert "Výška výskoku" not in _cte(page)
    page.uprav("zpet")
    team.release(page.report, user=d["lab"])
    page.report.refresh_from_db()
    assert sorted(page.report.subjects.values_list("code", flat=True)) == [
        "FTVS-0102", "FTVS-0103", "FTVS-0104"]
    assert "Anna" not in _client(d["coach"]).get(
        f"/trener/tymove-zpravy/{page.report.pk}/").content.decode()


def test_tym_posledniho_klienta_vyradit_nejde(org):  # noqa: F811
    d = tym(org)
    _create(d)
    page = Stranka(d["client"], TeamReport.objects.get())
    for code in ("FTVS-0101", "FTVS-0102", "FTVS-0103"):
        page.vyrad("klient", code)
    assert "poslední klient" in page.odmitne("vyradit", druh="klient", klic="FTVS-0104")
    assert "už není" in page.odmitne("vyradit", druh="klient", klic="FTVS-0101")
    page.uprav("vratit", druh="klient", klic="FTVS-0101")
    assert "Anna Rychlá" in _cte(page)


def test_vydana_zprava_a_cizi_klic(s, lab):  # noqa: F811
    assert "už není" in s.odmitne("vyradit", druh="ukazatel", klic="neni_takovy")
    assert "už není" in s.odmitne("vyradit", druh="test", klic="neni_takovy")
    services.release(s.report, user=lab["user"])
    assert "nemění" in s.odmitne("vyradit", druh="ukazatel", klic="cmj_height")


def test_vyrazeni_prezije_novou_verzi_a_prepocet(s, lab):  # noqa: F811
    s.vyrad("ukazatel", "cmj_height")
    released = services.release(s.report, user=lab["user"])
    assert "30,5" not in released.rendered_html.replace(NALEZ, "")
    new = services.supersede(released, user=lab["user"])
    assert "cmj_height" in new.adjustments["ukazatel"]
    page = Stranka(s.client, new)
    assert "Síla stisku" not in _cte(page, tisk=True)
    assert [b["removed"] for b in results.protocol_results(
        new.session, hidden=Removed(tests={"cmj"}))] == [True]


def test_graf_vyrazeneho_vysledku_zmizi_i_na_obrazovce(s):
    """V podrobné zprávě pro klienta dřív interaktivní graf vyřazeného výsledku zůstal."""
    podrobna(s.report)
    assert "Vývoj v čase" in _cte(s)
    s.vyrad("ukazatel", "cmj_height")
    html = s.zprava(upravy=False)
    assert "Výška výskoku" not in _cte(s).replace(NALEZ, "")
    assert 'data-graf' not in html or "Výška výskoku" not in html.replace(NALEZ, "")


def test_souhrn_vyrazeny_vysledek_zmizi_i_z_textu(org):  # noqa: F811
    d = obdobi(org)
    page = Stranka(d["client"], _short(d), "sportovec")
    assert "výška výskoku" in page.report.summary.lower()
    stav = page.vyrad("ukazatel", d["metric"].code)
    assert "výška výskoku" not in stav["summary"].lower()
    assert "Výška výskoku" not in _cte(page)
    podklady = period.facts(page.report)
    assert not podklady["klicove_ukazatele"] and podklady[narrative.NAMES_ONLY]
