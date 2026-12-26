"""
Úprava přímo ve zprávě: klikne se na cokoliv, okénko se otevře na tom místě a změna platí na
obrazovce, v tisku, v PDF i v portálu – stejně u klienta, trenéra i lékaře.

- ve zprávě není text, na který by se kliknout nedalo;
- přepsat, nezobrazovat, vrátit původní; pro všechny čtenáře, nebo jen pro jednoho;
- část: přejmenovat, posunout, skrýt, nastavit, přidat vlastní text nebo graf;
- číslo se opraví u měření, zpráva se přepočte;
- krok zpět vrátí cokoliv; vydaná zpráva se nemění; kdo, kdy a co zapíše aplikace.
"""

from datetime import date

import pytest
from django.test import Client

from apps.core.models import AuditLog, Role, User
from apps.measurements.models import Measurement
from apps.reports import adjust, edits, markup, period, readers, services
from apps.reports.models import Audience, Report
from tests.test_report_content import lab, mereni  # noqa: F401
from tests.test_zpravy_skladba import _draft
from tests.zpravy import Stranka, neklikaci_texty, podrobna, prvky

NALEZ = "Výška výskoku 30,5 cm je pod 35,0 cm."
RADA = "Zařadit plyometrický trénink."


@pytest.fixture
def s(lab):  # noqa: F811
    return Stranka(_client(lab["user"]), _draft(lab))


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _user(lab, role, name):  # noqa: F811
    return User.objects.create(username=name, organization=lab["org"], role=role)


# --- jde kliknout na cokoliv ---------------------------------------------------------------------

@pytest.mark.parametrize("dlouha", [False, True])
@pytest.mark.parametrize("pro", ["sportovec", "trener", "lekar"])
def test_na_kazdy_text_zpravy_se_da_kliknout(lab, pro, dlouha):  # noqa: F811
    lab["skok"].athlete_text = lab["skok"].coach_text = "Jak vysoko vyskočíte."
    lab["skok"].save()
    report = podrobna(_draft(lab)) if dlouha else _draft(lab)
    page = Stranka(_client(lab["user"]), report, pro)
    assert neklikaci_texty(page.zprava()) == []
    assert neklikaci_texty(page.zprava(tisk=True)) == []


def test_na_kazdy_text_souhrnu_za_obdobi_se_da_kliknout(lab):  # noqa: F811
    mereni(lab, date(2026, 1, 10), [38.0, 39.0], stisk=(40.0, 44.0))
    mereni(lab, date(2026, 3, 1), [40.0, 41.0], stisk=(41.0, 45.0))
    report = period.build_draft(lab["subject"], date_from=date(2026, 1, 1),
                                date_to=date(2026, 6, 30), user=lab["user"])
    for pro in ("sportovec", "trener", "lekar"):
        page = Stranka(_client(lab["user"]), report, pro)
        assert neklikaci_texty(page.zprava()) == [] == neklikaci_texty(page.zprava(tisk=True)), pro


def test_hotova_zprava_nema_znacky_a_bez_uprav_je_stejna(s):
    for pro in Audience.values:
        report = readers.variant(s.report, pro)
        html = services.render_html(report)
        assert not markup.MARKS.search(html) and "<!--cast" not in html and "u-pridat" not in html
        # úpravy se počítají z vykreslené zprávy; bez nich se ani znak nezmění
        context = services.report_context(report)
        from django.template.loader import render_to_string

        raw = render_to_string("reports/report.html", context)
        assert markup.finish(raw).html == markup.COMMENTS.sub("", markup.MARKS.sub("", raw))


# --- text --------------------------------------------------------------------------------------------

def test_prepsana_veta_plati_na_obrazovce_v_tisku_i_ve_vydane_zprave(s, lab):  # noqa: F811
    stara = s.jednotka("Proti minulému měření skutečné zhoršení")["text"]
    s.prepis(stara, "Výskok je horší, probereme to <osobně>.")
    for tisk in (False, True):
        html = s.zprava(tisk=tisk, upravy=False)
        assert "Výskok je horší, probereme to &lt;osobně&gt;." in html and stara not in html
    released, *_ = readers.release(s.report, ["sportovec", "trener"], user=lab["user"])
    for report in Report.objects.filter(status=Report.Status.RELEASED):
        assert "probereme to &lt;osobně&gt;" in report.rendered_html
        assert "probereme to &lt;osobně&gt;" in report.rendered_web
        (uprava,) = report.snapshot["upravy"]
        assert uprava["puvodni"] == stara and uprava["uplatneno"]
    log = AuditLog.objects.filter(object_type="Report", detail__akce="přepsáno").get()
    assert log.detail["puvodni"] == stara and log.detail["nove"].startswith("Výskok je horší")


def test_vratit_puvodni_zneni_a_krok_zpet(s):
    stara = s.jednotka("Proti minulému měření skutečné zhoršení")["text"]
    s.prepis(stara, "Jinak řečeno.")
    u = s.jednotka("Jinak řečeno.")
    assert u["puvodni"] == stara and "data-upraveno" in u["znacky"]
    s.uprav("vratit", druh=u["druh"], klic=u["klic"])
    assert stara in s.zprava(upravy=False)
    stav = s.uprav("zpet")                      # vrátí vrácení
    assert "Jinak řečeno." in s.zprava(upravy=False) and stav["zpet"]
    stav = s.uprav("zpet")
    assert stara in s.zprava(upravy=False) and not stav["zpet"]
    assert s.uprav("zpet")["hlaska"] == "Tady už není co vracet."


def test_nezobrazeny_text_zmizi_a_ve_zprave_po_nem_nezbude_misto(s):
    s.skryj("Proti minulému měření skutečné zhoršení")
    for tisk in (False, True):
        html = s.zprava(upravy=False, tisk=tisk)
        assert "Proti minulému měření skutečné zhoršení" not in html
        prazdne = [n for n in prvky(html) if n.tag in ("p", "li") and not n.children
                   and not html[n.open_end:n.close].strip()]
        assert prazdne == [], tisk
    # na stránce zprávy zůstane řádek, ze kterého jde vrátit
    assert "Nezobrazí se: Proti minulému měření" in s.zprava()


def test_uprava_jen_pro_jednoho_ctenare(s):
    trener = Stranka(s.client, s.report, "trener")
    veta = s.jednotka("Proti minulému měření skutečné zhoršení")["text"]
    trener.prepis(veta, "Trenérovi po svém.", jen=True)
    assert "Trenérovi po svém." in trener.zprava(upravy=False)
    assert "Trenérovi po svém." in trener.zprava(upravy=False, tisk=True)
    assert "Trenérovi po svém." not in s.zprava(upravy=False)
    assert "Trenérovi po svém." not in s.zprava(pro="lekar", upravy=False)
    # společná úprava potom platí pro všechny, i pro trenéra
    trener.prepis("Trenérovi po svém.", "Pro všechny stejně.")
    for pro in ("sportovec", "trener"):
        assert "Pro všechny stejně." in s.zprava(pro=pro, upravy=False)


def test_to_hlavni_jen_pro_trenera_a_zpet_ke_spolecnemu(s):
    spolecny = s.report.summary
    trener = Stranka(s.client, s.report, "trener")
    trener.uprav("prepsat", druh="hlavni", klic="text", text="Jen pro trenéra.", jen="1")
    assert s.report.summary == spolecny
    assert "Jen pro trenéra." in trener.zprava(upravy=False)
    assert "Jen pro trenéra." not in s.zprava(upravy=False)
    stav = s.uprav("stav")
    assert "Zpráva pro trenéra má tenhle text napsaný jinak." in stav["upozorneni"]
    # jen pro hlavního čtenáře konceptu: ostatním zůstane, co měli
    s.uprav("prepsat", druh="hlavni", klic="text", text="Jen pro klienta.", jen="1")
    assert "Jen pro klienta." in s.zprava(upravy=False)
    assert "Jen pro trenéra." in trener.zprava(upravy=False)
    assert spolecny.splitlines()[0] in s.zprava(pro="lekar", upravy=False)
    s.uprav("vratit", druh="hlavni", klic="text@trener")
    assert "Jen pro klienta." in trener.zprava(upravy=False)


def test_vydani_bez_klienta_vezme_text_noveho_hlavniho_ctenare(s, lab):  # noqa: F811
    trener = Stranka(s.client, s.report, "trener")
    trener.uprav("prepsat", druh="hlavni", klic="text", text="Jen pro trenéra.", jen="1")
    released = readers.release(s.report, ["trener"], user=lab["user"])
    assert [r.audience for r in released] == ["trener"]
    assert released[0].summary == "Jen pro trenéra." and "Jen pro trenéra." in \
        released[0].rendered_html


def test_doporuceni_upravene_ve_zprave_je_stejne_i_v_nabidce(s):
    s.prepis(RADA, "Dvakrát týdně plyometrie.")
    assert s.jednotka("Dvakrát týdně plyometrie.")["druh"] == "doporuceni"
    stav = s.uprav("stav")
    assert "Dvakrát týdně plyometrie." in stav["nabidka"] and RADA not in stav["nabidka"]
    # vlastní doporučení: řádek pole vlevo a věta ve zprávě jsou totéž
    s.uprav("formular", pole="custom_note", custom_note="Protáhnout lýtka.\nSpát osm hodin.")
    stav = s.prepis("Protáhnout lýtka.", "Protáhnout lýtka každý den.")
    assert stav["custom_note"] == "Protáhnout lýtka každý den.\nSpát osm hodin."
    stav = s.skryj("Spát osm hodin.")
    assert stav["custom_note"] == "Protáhnout lýtka každý den."
    # nezobrazované doporučení z pravidla = odškrtnuté v nabídce
    stav = s.skryj("Dvakrát týdně plyometrie.")
    assert "checked" not in stav["nabidka"]


def test_nalez_prepsany_pro_lekare_zustane_u_ostatnich(s):
    lekar = Stranka(s.client, s.report, "lekar")
    lekar.prepis(NALEZ, "Nízký výskok, bez obtíží.", druh="nalez", jen=True)
    assert "Nízký výskok, bez obtíží." in lekar.zprava(upravy=False)
    assert NALEZ in s.zprava(upravy=False)


def test_uprava_neplati_kdyz_se_zmenil_puvodni_text(s, lab):  # noqa: F811
    s.prepis("Proti minulému měření skutečné zhoršení", "Zhoršení o 8 cm, řekneme osobně.")
    Measurement.objects.filter(trial__protocol_run__session=s.report.session,
                               metric=lab["skok"]).update(value=20.0)
    services.data_changed(s.report.session)
    html = s.zprava(upravy=False)
    assert "řekneme osobně" not in html and "Proti minulému měření skutečné zhoršení" in html
    released = services.release(s.report, user=lab["user"])
    (uprava,) = released.snapshot["upravy"]
    assert not uprava["uplatneno"] and "mezitím změnil" in uprava["proc"]


def test_prohlizec_nemuze_podstrcit_jiny_puvodni_text(s):
    u = s.jednotka("Proti minulému měření skutečné zhoršení")
    chyba = s.odmitne("prepsat", druh=u["druh"], klic=u["klic"], text="x", puvodni="něco jiného")
    assert "Text se mezitím změnil" in chyba
    assert s.report.adjustments == {}
    assert "přepsat nejde" in s.odmitne("prepsat", druh="veta", text="x", puvodni="y",
                                        klic=f"dolozka||{markup.digest('y')}")
    s.uprav("neznama", stav=400)


def test_pevne_texty_rikaji_proc_a_kde_se_meni(s):
    html = s.zprava()
    assert s.jednotka("FTVS-0001")["druh"] == "karta"
    assert s.jednotka("nenahrazuje")["druh"] == "pevne" if "nenahrazuje" in html else True
    # název zprávy přepsat jde, i když je v hlavičce
    s.prepis("Výsledky z testování", "Výsledky z jarního testování")
    assert "Výsledky z jarního testování" in s.zprava(upravy=False)
    assert "Výsledky z jarního testování" in s.zprava(upravy=False, tisk=True)


def test_cislo_navic_se_ohlasi_ale_neblokuje(s):
    stav = s.prepis("Proti minulému měření skutečné zhoršení", "Výskok 27 cm je málo.")
    assert "Číslo 27 ve výsledcích není" in stav["hlaska"]
    assert "Číslo 27 ve výsledcích není" in stav["upozorneni"]
    stav = s.prepis("Výskok 27 cm je málo.", "Výskok 30,5 cm je málo.")
    assert "hlaska" not in stav and "ve výsledcích není" not in stav["upozorneni"]
    # dávka v doporučení ve výsledcích být nemusí
    assert "hlaska" not in s.prepis(RADA, "Plyometrie 40 minut dvakrát týdně.")


# --- výsledek, graf ------------------------------------------------------------------------------------

def test_vysledek_se_nezobrazi_a_jde_vratit(s):
    assert s.jednotka("Výška výskoku", druh="veta")["znacky"]["data-vysledek"] == "cmj_height"
    s.uprav("skryt", druh="ukazatel", klic="cmj_height")
    karta = '<div class="zz-karta-nazev">Výška výskoku</div>'
    assert karta not in s.zprava(upravy=False)
    assert "Nezobrazí se: Výška výskoku" in s.zprava()
    s.uprav("vratit", druh="ukazatel", klic="cmj_height")
    assert karta in s.zprava(upravy=False)


def test_graf_se_nezobrazi_a_jde_vratit(lab):  # noqa: F811
    page = Stranka(_client(lab["user"]), podrobna(_draft(lab)), "lekar")
    graf = next(n for n in prvky(page.zprava()) if "data-klic-prvku" in n.attrs)
    klic = graf.attrs["data-klic-prvku"]
    pocet = page.zprava(upravy=False).count("<figure")
    page.uprav("skryt", druh="prvek", klic=klic, puvodni="graf Výška výskoku")
    assert page.zprava(upravy=False).count("<figure") == pocet - 1
    assert "Nezobrazí se: graf Výška výskoku" in page.zprava()
    page.uprav("vratit", druh="prvek", klic=klic)
    assert page.zprava(upravy=False).count("<figure") == pocet


# --- části zprávy ----------------------------------------------------------------------------------------

def test_cast_prejmenovat_posunout_skryt_a_vratit(s):
    puvodni = [n for _, n in s.casti()]
    assert puvodni == ["To hlavní", "Co s tím", "Co jsme naměřili"]
    rady = s.cast("Co s tím")
    s.uprav("cast", klic=rady, nadpis="Co má dělat", puvodni="Co s tím")
    s.uprav("posunout", klic=rady, smer="1")
    assert [n for _, n in s.casti()] == ["To hlavní", "Co jsme naměřili", "Co má dělat"]
    # nadpis platí pro všechny, kdo tu část mají; pořadí má každý svoje
    assert [n for _, n in s.casti(pro="trener")] == [
        "To hlavní", "Co má dělat", "Co jsme naměřili", "Hodnoty v tabulce"]
    s.uprav("cast-skryt", klic=rady)
    assert "Co má dělat" not in s.zprava(upravy=False)
    assert "Nezobrazí se: část Co má dělat" in s.zprava()
    assert "Co má dělat" not in s.zprava(pro="trener", upravy=False)
    s.uprav("vratit", druh="cast", klic=rady)
    assert "Co má dělat" in s.zprava(upravy=False)
    for _ in range(4):
        s.uprav("zpet")
    assert [n for _, n in s.casti()] == puvodni
    # prázdný nebo původní nadpis = žádný vlastní
    s.uprav("cast", klic=rady, nadpis="Co s tím", puvodni="Co s tím")
    assert all("nadpis" not in e for e in s.report.composition)


def test_cast_jen_pro_jednoho_ctenare(s):
    trener = Stranka(s.client, s.report, "trener")
    trener.uprav("cast-skryt", klic=trener.cast("Co s tím"), jen="1")
    assert "Co s tím" not in trener.zprava(upravy=False) and "Co s tím" in s.zprava(upravy=False)


def test_co_v_casti_ukazat(s):
    lekar = Stranka(s.client, s.report, "lekar")
    vysledky = lekar.cast("Výsledky testů")
    okenko = s.client.get(s.adresa, {"okno": "cast", "klic": vysledky, "pro": "lekar"})
    text = okenko.content.decode()
    assert "Jen klíčové ukazatele" in text and "Nezobrazovat celou část" in text
    assert "Změnit jen ve zprávě pro lékaře" in text
    assert "Síla stisku" in lekar.zprava(upravy=False).split("Výsledky testů")[1].split("<h2>")[0]
    lekar.uprav("cast", klic=vysledky, volby="1", **{"v-jen_klicove-je": "1",
                                                     "v-jen_klicove": "1"})
    cast = lekar.zprava(upravy=False).split("Výsledky testů")[1].split("<h2>")[0]
    assert "Síla stisku" not in cast and "Výška výskoku" in cast
    entry = next(e for e in readers.composition(s.report, "lekar")[0] if e["blok"] == "vysledky")
    assert entry["volby"]["vysvetlivky"]        # co v okénku nebylo, zůstane


def test_pridat_vlastni_text_a_graf(s, lab):  # noqa: F811
    okenko = s.client.get(s.adresa, {"okno": "pridat", "za": s.cast("Co s tím")}).content.decode()
    assert "Vlastní text" in okenko and "Graf" in okenko and "Kvalita měření" in okenko
    assert "Souhrn" not in okenko              # totéž jako To hlavní
    assert "Napište text" in s.odmitne("pridat", blok="text", za=s.cast("Co s tím"))
    stav = s.uprav("pridat", blok="text", za=s.cast("Co s tím"),
                   **{"v-nadpis": "Slovo laboranta", "v-text": "Přijďte <b>odpočatí</b>."})
    assert [n for _, n in s.casti()] == ["To hlavní", "Co s tím", "Slovo laboranta",
                                         "Co jsme naměřili"]
    assert stav["ukaz"] == s.cast("Slovo laboranta")
    html = s.zprava(upravy=False)
    assert "Přijďte &lt;b&gt;odpočatí&lt;/b&gt;." in html
    assert "Slovo laboranta" not in s.zprava(pro="trener", upravy=False)
    s.uprav("pridat", blok="vlastni_graf", za=s.cast("Slovo laboranta"),
            **{"v-nadpis": "Vývoj výskoku", "v-typ": "vyvoj", "v-ukazatele-je": "1",
               "v-ukazatele": [str(lab["skok"].pk)], "v-popis": "Výskok od ledna."})
    html = s.zprava(upravy=False)
    assert "Vývoj výskoku" in html and "Výskok od ledna." in html
    s.prepis("Výskok od ledna.", "Výskok letos.")
    assert "Výskok letos." in s.zprava(upravy=False, tisk=True)
    s.uprav("cast-skryt", klic=s.cast("Vývoj výskoku"))
    assert "Vývoj výskoku" not in s.zprava()    # vlastní část se odstraní, vrátí ji krok zpět
    s.uprav("zpet")
    assert "Vývoj výskoku" in s.zprava()
    # co do zprávy nepatří, nejde podstrčit
    assert "přidat nejde" in s.odmitne("pridat", blok="tym_tabulka", za="")
    assert "přidat nejde" in s.odmitne("pridat", blok="dolozka", za="")


def test_hlavicku_a_dolozku_skryt_nejde(s):
    for blok in ("hlavicka", "dolozka"):
        part = next(e["id"] for e in s.report.composition if e["blok"] == blok)
        assert "vždy" in s.odmitne("cast-skryt", klic=part)
        assert "pevné místo" in s.odmitne("posunout", klic=part, smer="1")


def test_vratit_puvodni_casti(s):
    s.uprav("cast-skryt", klic=s.cast("Co s tím"))
    stav = s.uprav("stav")
    assert "Vrátit původní části" in stav["zmeny"]
    s.uprav("casti-puvodni")
    assert [n for _, n in s.casti()] == ["To hlavní", "Co s tím", "Co jsme naměřili"]
    assert "Vrátit původní části" not in s.uprav("stav")["zmeny"]


# --- číslo ------------------------------------------------------------------------------------------------

def _pole(lab, report, pokus):  # noqa: F811
    pm = lab["protocol"].protocol_metrics.get(metric=lab["skok"])
    return f"v|{pm.pk}|||||{pokus}"


def _okenko(s, **dotaz) -> str:
    return s.client.get(s.adresa, {"okno": "cislo", "pro": s.pro, **dotaz}).content.decode()


def test_cislo_opravene_ve_zprave_se_opravi_u_mereni_a_jde_vratit(s, lab):  # noqa: F811
    run = s.report.session.protocol_runs.get()
    u = s.jednotka("30,5")
    assert u["druh"] == "cislo" and u["klic"] == "cmj_height"
    okenko = _okenko(s, klic=u["klic"], beh=u["znacky"]["data-beh"])
    assert 'value="30,0"' in okenko and 'value="31,0"' in okenko and "Zpět beze změny" in okenko
    assert "průměr platných pokusů" in okenko
    Measurement.objects.filter(trial__protocol_run=run, metric=lab["skok"],
                               trial__number=2).update(value=31.04)
    zmena = {"metrika": "cmj_height", "beh": run.pk, "pokusy_stav": "1", "pokusu": "2",
             _pole(lab, s.report, 1): "40,0", _pole(lab, s.report, 2): "31,0"}
    assert "Napište krátce proč" in s.odmitne("cislo", **zmena)
    assert "není číslo" in s.odmitne("cislo", duvod_opravy="překlep", **{
        **zmena, _pole(lab, s.report, 1): "třicet"})
    stav = s.uprav("cislo", duvod_opravy="překlep při opisu", **zmena)
    assert "Opraveno u měření" in stav["hlaska"]
    assert "Od napsání textu se změnily výsledky" in stav["upozorneni"]
    values = Measurement.objects.filter(trial__protocol_run=run, metric=lab["skok"])
    assert sorted(values.values_list("value", flat=True)) == [31.04, 40.0]   # nezměněné zůstalo
    assert s.jednotka("35,5")["druh"] == "cislo"
    log = AuditLog.objects.filter(object_type="ProtocolRun").latest("pk")
    assert log.detail["duvod_opravy"] == "překlep při opisu"
    assert log.detail["oprava_ze_zpravy"] == s.report.report_number
    s.uprav("zpet")
    assert sorted(values.all().values_list("value", flat=True)) == [30.0, 31.04]
    assert NALEZ in s.zprava(upravy=False)
    assert AuditLog.objects.filter(object_type="ProtocolRun").latest("pk").detail[
        "duvod_opravy"] == "krok zpět na stránce zprávy"


def test_neplatny_pokus_ze_zpravy(s, lab):  # noqa: F811
    run = s.report.session.protocol_runs.get()
    s.uprav("cislo", metrika="cmj_height", beh=run.pk, pokusy_stav="1", pokusu="2",
            duvod_opravy="nedoskok", **{_pole(lab, s.report, 1): "30,0",
                                        _pole(lab, s.report, 2): "31,0", "neplatny|1": "1"})
    assert run.trials.get(number=1).is_valid is False
    assert s.jednotka("31,0")["druh"] == "cislo"
    s.uprav("zpet")
    assert run.trials.get(number=1).is_valid is True


def test_kdo_nesmi_merit_cislo_neopravi(s, lab):  # noqa: F811
    from apps.core import access

    metodik = _user(lab, Role.METHODOLOGIST, "metodik")
    assert access.can(metodik, "reports_draft") and not access.can(metodik, "measure")
    page = Stranka(_client(metodik), s.report)
    okenko = _okenko(page, klic="cmj_height")
    assert "Uložit opravu" not in okenko and "opravuje ten, kdo zadává měření" in okenko
    run = s.report.session.protocol_runs.get()
    zmena = {"metrika": "cmj_height", "beh": run.pk, _pole(lab, s.report, 1): "40,0",
             "duvod_opravy": "zkouška"}
    assert "smí opravit jen ten" in page.odmitne("cislo", **zmena)
    s.uprav("cislo", **zmena)
    assert "Vrátit ji smí jen" in page.odmitne("zpet")


def test_cislo_v_souhrnu_za_obdobi_se_zepta_ktere_mereni(lab):  # noqa: F811
    mereni(lab, date(2026, 1, 10), [38.0, 39.0])
    druhe = mereni(lab, date(2026, 3, 1), [40.0, 41.0])
    report = period.build_draft(lab["subject"], date_from=date(2026, 1, 1),
                                date_to=date(2026, 6, 30), user=lab["user"])
    page = Stranka(_client(lab["user"]), report)
    okenko = _okenko(page, klic="cmj_height")
    assert "Které měření opravit?" in okenko and "1. 3. 2026" in okenko and "10. 1. 2026" in okenko
    run = druhe.protocol_runs.get()
    assert 'value="40,0"' in _okenko(page, klic="cmj_height", beh=run.pk)
    page.uprav("cislo", metrika="cmj_height", beh=run.pk, duvod_opravy="překlep",
               **{_pole(lab, report, 1): "44,0", _pole(lab, report, 2): "45,0"})
    assert page.jednotka("44,5")["druh"] == "cislo"


def test_dopocitane_cislo_nabidne_opravit_to_ze_ktereho_je(s, lab):  # noqa: F811
    from apps.catalog.models import MetricDef

    for code, name in (("wingate_pmax", "Maximální výkon"), ("body_mass", "Tělesná hmotnost"),
                       ("wingate_pmax_th", "Maximální výkon na kilogram")):
        MetricDef.objects.create(code=code, name=name, unit="W", decimals=1,
                                 family=lab["skok"].family)
    okenko = _okenko(s, klic="wingate_pmax_th")
    assert "počítá z jiných" in okenko and "Uložit opravu" not in okenko
    assert 'data-klic="wingate_pmax"' in okenko and 'data-klic="body_mass"' in okenko
    # číslo, které ve zprávě z měření není, řekne proč opravit nejde
    assert "opravit ji tu nejde" in _okenko(s, klic="body_mass")
    assert "aplikace dopočítává" in _okenko(s, klic="neznamy")


def test_cizi_mereni_ze_zpravy_opravit_nejde(s, lab):  # noqa: F811
    jine = mereni(lab, date(2026, 5, 1), [40.0]).protocol_runs.get()
    assert "do zprávy nepatří" in s.odmitne("cislo", metrika="cmj_height", beh=jine.pk,
                                            duvod_opravy="x", **{_pole(lab, s.report, 1): "9"})


# --- ukládá se samo --------------------------------------------------------------------------------------

def test_ulozi_se_jen_pole_ktere_se_zmenilo(s):
    # kolega mezitím napsal text; zaškrtnutí doporučení na staré stránce ho nesmí přepsat
    Report.objects.filter(pk=s.report.pk).update(summary="Text kolegy.")
    stav = s.uprav("formular", pole="rada", summary="starý text ze stránky")
    assert s.report.summary == "Text kolegy." == stav["summary"]
    assert "checked" not in stav["nabidka"] and RADA not in s.zprava(upravy=False)
    s.uprav("formular", pole="komu", komu=["sportovec", "trener"])
    assert s.report.readers == ["sportovec", "trener"]
    # kolega mezitím zaškrtl lékaře; klik na trenéra na staré stránce ho neodškrtne
    Report.objects.filter(pk=s.report.pk).update(readers=["sportovec", "trener", "lekar"])
    s.uprav("formular", pole="komu", komu=["sportovec"], **{"zmena-komu": "trener"})
    assert s.report.readers == ["sportovec", "lekar"]
    assert s.uprav("formular", pole="podrobna", podrobna="1")["podrobna"]
    assert "Vývoj v čase" in s.zprava(upravy=False)


def test_psani_je_jeden_krok_zpet_a_v_auditu_jednou(s):
    puvodni = s.report.summary
    for text in ("V", "Vý", "Výskok je horší."):
        s.uprav("formular", pole="summary", summary=text)
    assert AuditLog.objects.filter(object_type="Report", detail__psani="summary").count() == 1
    assert s.report.summary == "Výskok je horší."
    stav = s.uprav("zpet")
    assert stav["summary"] == puvodni and not stav["zpet"]


def test_obnoveni_nahledu_se_do_auditu_nezapisuje_znovu(s):
    views = AuditLog.objects.filter(object_type="Report", action=AuditLog.Action.VIEW)
    adresa = f"{s.nahled}?zive=1&upravy=1&obnova=1&pro=trener"
    s.client.get(adresa)                            # poprvé ano, i kdyby si to někdo přidal sám
    assert views.filter(object_id=str(s.report.pk)).count() == 1
    s.client.get(adresa)
    assert views.count() == 1
    s.client.get(adresa.replace("&obnova=1", ""))   # nové otevření je nový záznam
    assert views.count() == 2


def test_vydana_zprava_a_ctenar_bez_prava_nic_nezmeni(s, lab):  # noqa: F811
    u = s.jednotka("Proti minulému měření skutečné zhoršení")
    vyzkumnik = _client(_user(lab, Role.RESEARCHER, "vyzkumnik"))
    assert vyzkumnik.post(s.adresa, {"akce": "zpet"}).status_code == 403
    assert vyzkumnik.get(s.adresa, {"okno": "cislo", "klic": "cmj_height"}).status_code == 403
    assert "data-u=" not in vyzkumnik.get(f"{s.nahled}?zive=1&upravy=1").content.decode()
    readers.release(s.report, ["sportovec"], user=lab["user"])
    chyba = s.odmitne("prepsat", druh=u["druh"], klic=u["klic"], text="x", puvodni=u["puvodni"])
    assert "Zpráva už je vydaná" in chyba
    assert "Zpráva už je vydaná" in s.odmitne("zpet")
    pred = Report.objects.filter(pk=s.report.pk).values().get()
    for pole in ("komu", "podrobna", "show_name", "summary", "rada"):
        assert "Zpráva už je vydaná" in s.odmitne("formular", pole=pole, podrobna="1", summary="x")
    assert Report.objects.filter(pk=s.report.pk).values().get() == pred
    assert "data-u=" not in s.client.get(f"{s.nahled}?zive=1&upravy=1").content.decode()


def test_genetika_v_uprave_zastavi_vydani_trenerovi(s, lab):  # noqa: F811
    s.prepis("Proti minulému měření skutečné zhoršení", "Souvisí to s genetikou klienta.")
    with pytest.raises(services.ReportError, match="genetiku"):
        readers.release(s.report, ["sportovec", "trener"], user=lab["user"])
    # jen u klienta to nevadí: trenér takovou větu nemá
    s.uprav("zpet")
    s.prepis("Proti minulému měření skutečné zhoršení", "Souvisí to s genetikou klienta.",
             jen=True)
    assert readers.genetics_in_text(s.report) == []


def test_co_je_upravene_a_vratit_ze_seznamu(s):
    s.prepis("Proti minulému měření skutečné zhoršení", "Jinak řečeno.")
    stav = s.uprav("stav")
    assert "Co je ve zprávě upravené (1)" in stav["zmeny"] and "Jinak řečeno." in stav["zmeny"]
    klic = next(iter(s.report.adjustments[adjust.VETA]))
    s.uprav("vratit", druh="veta", klic=klic)
    assert s.uprav("stav")["zmeny"].strip().endswith("#}") or "Jinak řečeno." not in \
        s.uprav("stav")["zmeny"]


def test_kroku_zpet_je_dost_ale_ne_bez_konce(s):
    for n in range(edits.MAX_STEPS + 3):
        s.uprav("formular", pole="komu", komu=["sportovec"] if n % 2 else ["sportovec", "trener"])
    assert len(s.report.edit_steps) == edits.MAX_STEPS
