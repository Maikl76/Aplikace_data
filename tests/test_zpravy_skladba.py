"""
Skladba zprávy – zpráva jako stavebnice:

- krátká podoba podle čtenáře; podrobná = dosavadní zpráva (kapitoly 1–6, genetika jako 7.),
- část se u konceptu skryje, posune a nastaví kliknutím na její nadpis; kapitoly se přečíslují,
- hlavička, doložka a citace jsou vždy; že někdo skryl nálezy nebo doporučení z pravidel,
  zapíše aplikace (ve skladbě, v auditu, v detailu a v příloze),
- vydaná zpráva skladbu nemění, nová verze ji převezme, náhled jde do rámu.
"""

import json
import re
from datetime import date

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog, Role, User
from apps.reports import blocks, edits, readers, services
from apps.reports.models import Report
from apps.rules.models import Rule, Severity
from tests.test_report_content import lab, mereni  # noqa: F401
from tests.zpravy import Stranka, podrobna


def _rule():
    Rule.objects.create(code="nizky_skok", name="Nízký výskok", severity=Severity.MEDIUM,
                        condition={"metric": "cmj_height", "op": "<", "value": 35},
                        finding_template="Výška výskoku {value_txt} cm je pod {threshold_txt} cm.",
                        recommendation_template="Zařadit plyometrický trénink.")


def _draft(data, *, finding=True, audience=None):
    mereni(data, date(2026, 1, 10), [38.0, 39.0], stisk=(40.0, 44.0))
    session = mereni(data, date(2026, 3, 1), [30.0, 31.0] if finding else [40.0, 41.0],
                     stisk=(41.0, 48.0))
    if finding:
        _rule()
    return services.build_draft(session, user=data["user"], audience=audience)


def _full(data, *, finding=True):
    """Koncept s podrobnou podobou (Víc možností → Podrobná zpráva i pro klienta a trenéra)."""
    return podrobna(_draft(data, finding=finding))


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _headings(html):
    return re.findall(r"<h2>([^<]+)</h2>", html)


def _entry(composition, key):
    return next(e for e in composition if e["blok"] == key)


def test_vypnuti_poradi_a_volby_bloku(lab):  # noqa: F811
    report = _full(lab)
    page = Stranka(_client(lab["user"]), report)
    page.uprav("cast-skryt", klic=page.cast("Vývoj v čase"))
    page.uprav("cast", klic=page.cast("Výsledky testů"), volby="1",
               **{"v-jen_klicove-je": "1", "v-jen_klicove": "1"})
    postava = page.cast("Postava a stranové rozdíly")
    page.uprav("posunout", klic=postava, smer="-1")
    page.uprav("posunout", klic=postava, smer="-1")             # hned za hlavičku
    html = services.render_html(report)
    assert _headings(html)[:5] == ["1. Postava a stranové rozdíly", "2. Souhrn",
                                   "3. Výsledky testů", "4. Nálezy", "5. Doporučení"]
    assert "Vývoj v čase" not in html
    # jen klíčové: síla stisku (není klíčová) z tabulky zmizí, výška výskoku zůstane
    results = html.split("Výsledky testů</h2>")[1].split("<h2>")[0]
    assert "Výška výskoku" in results and "Síla stisku" not in results
    logs = AuditLog.objects.filter(object_type="Report", action=AuditLog.Action.UPDATE)
    assert logs.filter(detail__cast="Vývoj v čase", detail__zobrazena=False).exists()
    assert logs.filter(detail__cast="Postava a stranové rozdíly", detail__posunuta=-1).count() == 2


def test_hlavicka_dolozka_a_citace_vypnout_nejde(lab):  # noqa: F811
    report = _full(lab)
    composition = blocks.composition_of(report)
    for e in composition:
        if e["blok"] in ("hlavicka", "dolozka", "citace"):
            e["zap"] = False
    # hlavička na konec – vrátí se na začátek
    head = _entry(composition, "hlavicka")
    composition.remove(head)
    composition.append(head)
    report.composition = blocks.normalize(composition, blocks.TESTING)
    report.save()
    order = [e["blok"] for e in report.composition]
    assert order[0] == "hlavicka" and order[-1] == "dolozka"
    assert all(e["zap"] for e in report.composition
               if e["blok"] in ("hlavicka", "dolozka", "citace"))
    assert report.disclaimer in services.render_html(report)


def test_nalezy_skryt_jen_s_duvodem(lab):  # noqa: F811
    """Povinná část jde skrýt; že, kdo a kdy ji skryl, zapíše aplikace a řekne to i u vydané."""
    report = _full(lab)
    client = _client(lab["user"])
    page = Stranka(client, report)
    stav = page.uprav("cast-skryt", klic=page.cast("Nálezy"))
    html = services.render_html(report)
    assert not any("Nálezy" in h for h in _headings(html)) and 'class="nalez' not in html
    assert "5. Doporučení" in html
    # text napsaný před skrytím nález dál zmiňuje – stránka na to upozorní
    assert "Text dál zmiňuje nálezy, které ve zprávě nejsou." in stav["upozorneni"]
    log = AuditLog.objects.filter(object_type="Report", detail__cast="Nálezy").latest("pk")
    assert log.detail["zobrazena"] is False and log.user == lab["user"]
    released = services.release(report, user=lab["user"])
    detail = client.get(reverse("report_detail", args=[report.pk])).content.decode()
    assert "<li>Skrytá část Nálezy</li>" in detail
    data = json.loads(released.data_json.read())
    hidden = [b for b in data["skladba"] if not b["zapnuto"]]
    assert hidden == [{"blok": "nalezy", "zapnuto": False, "volby": {},
                       "duvod_skryti": edits.REASON}]


def test_prazdne_nalezy_jde_vypnout_bez_duvodu(lab):  # noqa: F811
    report = _full(lab, finding=False)
    page = Stranka(_client(lab["user"]), report)
    assert "Žádný výsledek nepřekročil" in services.render_html(report)
    page.uprav("cast-skryt", klic=page.cast("Nálezy"))
    assert not _entry(report.composition, "nalezy")["zap"]
    assert "Žádný výsledek nepřekročil" not in services.render_html(report)


def test_pridat_a_odebrat_blok(lab):  # noqa: F811
    report = _full(lab)
    page = Stranka(_client(lab["user"]), report)
    okenko = page.client.get(page.adresa, {"okno": "pridat", "za": page.cast("Souhrn")})
    text = okenko.content.decode()
    assert 'value="kvalita"' in text and 'value="vysledky"' not in text   # ta už ve zprávě je
    page.uprav("pridat", blok="kvalita", za=page.cast("Souhrn"))
    assert [n for _, n in page.casti()][:3] == ["Souhrn", "Kvalita měření", "Výsledky testů"]
    # skrytá část se přidáním jen ukáže a přesune sem
    page.uprav("cast-skryt", klic=page.cast("Vývoj v čase"))
    page.uprav("pridat", blok="vyvoj", za=page.cast("Souhrn"))
    assert [n for _, n in page.casti()][:2] == ["Souhrn", "Vývoj v čase"]
    assert [e["blok"] for e in report.composition].count("vyvoj") == 1
    # povinná část ze skladby nezmizí, jen se nezobrazí
    page.uprav("cast-skryt", klic=page.cast("Nálezy"))
    assert "nalezy" in [e["blok"] for e in report.composition]
    # Vrátit původní části: podoba, jakou má mít zpráva pro klienta
    page.uprav("casti-puvodni")
    assert report.composition == blocks.default_composition(audience="sportovec")


def test_nova_cast_se_zaradi_tam_kam_ve_zprave_patri(lab):  # noqa: F811
    """Podoba zprávy pro všechny: 3 hlavní zprávy za hlavičku, kvalita za výsledky, akční plán…"""
    composition = blocks.default_composition(blocks.TESTING)
    for key in ("hlavni_zpravy", "kvalita", "akcni_plan", "vlastni_graf"):
        composition = blocks.add(composition, key, blocks.TESTING)
    order = [e["blok"] for e in composition]
    assert order[:4] == ["hlavicka", "produkty", "hlavni_zpravy", "souhrn"]
    assert order.index("kvalita") == order.index("vysledky") + 1
    assert order.index("akcni_plan") == order.index("doporuceni") + 1
    # vlastní graf (patří kamkoli) přijde před citované zdroje
    assert order.index("vlastni_graf") == order.index("citace") - 1
    # když metodik bloky přeházel, nová část se nezatoulá na konec: profil patří za souhrn,
    # ne za „3 hlavní zprávy“ posunuté až za doporučení
    messy = blocks.normalize([blocks.item(k) for k in (
        "hlavicka", "souhrn", "vysledky", "nalezy", "doporuceni", "hlavni_zpravy", "citace",
        "dolozka")], blocks.TESTING)
    order = [e["blok"] for e in blocks.add(messy, "profil", blocks.TESTING)]
    assert order.index("profil") == order.index("souhrn") + 1


def test_vydana_zprava_skladbu_nemeni_nova_verze_ji_prevezme(lab):  # noqa: F811
    report = _full(lab)
    page = Stranka(_client(lab["user"]), report)
    vyvoj = page.cast("Vývoj v čase")
    page.uprav("cast-skryt", klic=vyvoj)
    services.release(report, user=lab["user"])
    before = report.composition
    assert "Zpráva už je vydaná" in page.odmitne("vratit", druh="cast", klic=vyvoj)
    assert report.composition == before
    new = services.supersede(report, user=lab["user"])
    assert not _entry(new.composition, "vyvoj")["zap"]


def test_nahled_jde_do_ramu_jen_na_stejne_adrese(lab):  # noqa: F811
    report = _draft(lab)
    response = _client(lab["user"]).get(reverse("report_preview", args=[report.pk]))
    assert response["X-Frame-Options"] == "SAMEORIGIN"


def test_vyzkumnik_skladbu_neupravi(lab):  # noqa: F811
    report = _draft(lab)
    researcher = User.objects.create(username="vyzkumnik", organization=lab["org"],
                                     role=Role.RESEARCHER)
    response = _client(researcher).post(reverse("report_edit", args=[report.pk]),
                                        {"akce": "cast-skryt", "klic": "b4"})
    assert response.status_code == 403


def test_podrobna_podoba_je_dosavadni_zprava(lab, monkeypatch):  # noqa: F811
    report = _full(lab)
    assert [e["blok"] for e in report.composition] == list(blocks.DEFAULTS[blocks.TESTING])
    # doložka zprávy nese čas vytvoření – obě vykreslení ho musí mít stejný i přes hranici minuty
    moment = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: moment)
    html = services.render_html(report)
    assert _headings(html) == ["1. Souhrn", "2. Výsledky testů", "3. Vývoj v čase",
                               "4. Postava a stranové rozdíly", "5. Nálezy", "6. Doporučení"]
    # vydaná zpráva z doby bez skladby zůstává podrobná, krátká podoba se jí netýká
    Report.objects.filter(pk=report.pk).update(composition=None, status=Report.Status.RELEASED)
    report.refresh_from_db()
    assert _headings(services.render_html(report)) == _headings(html)


def test_kratka_podoba_podle_ctenare(lab):  # noqa: F811
    """Klient to hlavní, co s tím a výsledky; trenér navíc tabulku; lékař podrobnou zprávu."""
    report = _draft(lab)
    assert [e["blok"] for e in report.composition] == [
        k if isinstance(k, str) else k[0] for k in blocks.SHORT[blocks.TESTING, "sportovec"]]
    headings = {a: _headings(services.render_html(readers.variant(report, a)))
                for a in ("sportovec", "trener", "lekar")}
    assert headings["sportovec"] == ["To hlavní", "Co s tím", "Co jsme naměřili"]
    assert headings["trener"] == ["To hlavní", "Co s tím", "Co jsme naměřili",
                                  "Hodnoty v tabulce"]
    assert headings["lekar"][0] == "1. Souhrn" and "2. Výsledky testů" in headings["lekar"]
    # přepnutí na podrobnou podobu text nezestárne – fakta jsou pro všechny podoby stejná
    assert services.summary_state(report) == "" == services.summary_state(podrobna(report))


def test_casti_zpravy_pro_kazdeho_ctenare_zvlast(lab):  # noqa: F811
    """Jeden koncept, tři podoby: úprava jen pro trenéra klientovu zprávu nezmění."""
    report = _draft(lab)
    page = Stranka(_client(lab["user"]), report, "trener")
    before = list(report.composition)
    page.uprav("cast-skryt", klic=page.cast("Hodnoty v tabulce"), jen="1")
    assert report.composition == before
    assert set(report.reader_compositions) == {"trener"}
    assert report.reader_compositions["trener"]["podle"].endswith("(upraveno u zprávy)")
    assert "Hodnoty v tabulce" not in services.render_html(readers.variant(report, "trener"))
    # vrácení původních částí ji zase zruší
    page.uprav("casti-puvodni")
    assert "Hodnoty v tabulce" in services.render_html(readers.variant(report, "trener"))


def test_na_casti_zpravy_vede_jeden_odkaz_a_vyzkumnik_jen_cte(lab):  # noqa: F811
    report = _draft(lab)
    url = reverse("report_detail", args=[report.pk])
    client = _client(lab["user"])
    page = client.get(url).content.decode()
    assert "Klikněte na cokoliv, co chcete změnit." in page and "Zpět o krok" in page
    assert "Upravit části zprávy" not in page
    # záložky na dřívější stránky úprav vedou na zprávu
    for old in ("skladba/", "upravit-cast/?druh=nalez&klic=x"):
        assert client.get(url + old).url == url
    # výzkumník (bez práva na koncepty) zprávu jen čte: žádné tlačítko, které by odmítlo
    viewer = User.objects.create(username="vyzkumnik", organization=report.organization,
                                 role=Role.RESEARCHER)
    client = _client(viewer)
    page = client.get(url).content.decode()
    form = page.split('id="zprava"')[1].split("</form>")[0]
    assert "data-jen-cteni" in form and "<button" not in form and "Zprávu tu jen čtete." in form
    assert "Klikněte na cokoliv" not in page and "data-uprava" not in page
    assert client.post(url, {"formular": "1", "summary": "x"}).status_code == 403
