"""
Skladba zprávy – zpráva jako stavebnice:

- krátká podoba podle čtenáře; podrobná = dosavadní zpráva (kapitoly 1–6, genetika jako 7.),
- metodik u konceptu bloky zapne/vypne, seřadí a nastaví; kapitoly se přečíslují,
- hlavička, doložka a citace jsou vždy; nálezy a doporučení z pravidel jdou
  skrýt jen s důvodem (zůstane ve skladbě, v auditu, v detailu a v příloze),
- vydaná zpráva skladbu nemění, nová verze ji převezme, náhled jde do rámu.
"""

import json
import re
from datetime import date

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog, Role, User
from apps.reports import blocks, readers, services
from apps.reports.models import Report
from apps.rules.models import Rule, Severity
from tests.test_report_content import lab, mereni  # noqa: F401
from tests.zpravy import podrobna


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


def _form(report, change=None, **extra):
    """Data formuláře skladatele ze skladby zprávy (pořadí = pořadí řádků)."""
    composition = blocks.composition_of(report)
    if change:
        composition = change(composition)
    data = {"akce": "ulozit", "radek": [e["id"] for e in composition]}
    for e in composition:
        data[f"{e['id']}-blok"] = e["blok"]
        if e["zap"]:
            data[f"{e['id']}-zap"] = "1"
        data[f"{e['id']}-duvod"] = e["duvod"]
        for key, value in e["volby"].items():
            if isinstance(value, bool):
                if value:
                    data[f"{e['id']}-{key}"] = "1"
            else:
                data[f"{e['id']}-{key}"] = str(value)
    data.update(extra)
    return data


def _entry(composition, key):
    return next(e for e in composition if e["blok"] == key)


def test_vypnuti_poradi_a_volby_bloku(lab):  # noqa: F811
    report = _full(lab)
    client = _client(lab["user"])
    url = reverse("report_compose", args=[report.pk])
    assert "Části zprávy" in client.get(url).content.decode()

    def change(composition):
        _entry(composition, "vyvoj")["zap"] = False
        _entry(composition, "vysledky")["volby"]["jen_klicove"] = True
        postava = _entry(composition, "postava")
        composition.remove(postava)
        composition.insert(1, postava)                  # hned za hlavičku
        return composition

    response = client.post(url, _form(report, change))
    assert response.status_code == 302
    report.refresh_from_db()
    html = services.render_html(report)
    assert _headings(html)[:5] == ["1. Postava a stranové rozdíly", "2. Souhrn",
                                   "3. Výsledky testů", "4. Nálezy", "5. Doporučení"]
    assert "Vývoj v čase" not in html
    # jen klíčové: síla stisku (není klíčová) z tabulky zmizí, výška výskoku zůstane
    results = html.split("Výsledky testů</h2>")[1].split("<h2>")[0]
    assert "Výška výskoku" in results and "Síla stisku" not in results
    log = AuditLog.objects.filter(object_type="Report", action=AuditLog.Action.UPDATE).latest("pk")
    # část o produktech je ve skladbě vždy (den bez produktů ji ve zprávě nemá)
    assert "Postava a stranové rozdíly, Co klient absolvoval a co dostává, Souhrn" in \
        log.detail["skladba"]


def test_hlavicka_dolozka_a_citace_vypnout_nejde(lab):  # noqa: F811
    report = _full(lab)
    client = _client(lab["user"])

    def change(composition):
        for e in composition:
            if e["blok"] in ("hlavicka", "dolozka", "citace"):
                e["zap"] = False
        # hlavička na konec – vrátí se na začátek
        head = _entry(composition, "hlavicka")
        composition.remove(head)
        composition.append(head)
        return composition

    client.post(reverse("report_compose", args=[report.pk]), _form(report, change))
    report.refresh_from_db()
    order = [e["blok"] for e in report.composition]
    assert order[0] == "hlavicka" and order[-1] == "dolozka"
    assert all(e["zap"] for e in report.composition
               if e["blok"] in ("hlavicka", "dolozka", "citace"))
    assert report.disclaimer in services.render_html(report)


def test_nalezy_skryt_jen_s_duvodem(lab):  # noqa: F811
    report = _full(lab)
    client = _client(lab["user"])
    url = reverse("report_compose", args=[report.pk])

    def off(composition):
        _entry(composition, "nalezy")["zap"] = False
        return composition

    # bez důvodu: neuloží se, stránka ukáže chybu a rozpracovanou skladbu
    page = client.post(url, _form(report, off)).content.decode()
    assert "tuhle část jde skrýt jen s důvodem" in page and "skladba-chyba" in page
    report.refresh_from_db()
    assert _entry(report.composition, "nalezy")["zap"]

    def off_with_reason(composition):
        entry = _entry(composition, "nalezy")
        entry["zap"], entry["duvod"] = False, "Nález probereme osobně na konzultaci."
        return composition

    page = client.post(url, _form(report, off_with_reason), follow=True).content.decode()
    report.refresh_from_db()
    html = services.render_html(report)
    assert not any("Nálezy" in h for h in _headings(html)) and 'class="nalez' not in html
    assert "5. Doporučení" in html
    # text napsaný před skrytím nález dál zmiňuje – stránka na to upozorní
    assert "Text zprávy dál zmiňuje skryté nálezy" in page
    log = AuditLog.objects.filter(object_type="Report", action=AuditLog.Action.UPDATE).latest("pk")
    assert log.detail["skryto"] == ["Nálezy: Nález probereme osobně na konzultaci."]
    released = services.release(report, user=lab["user"])
    detail = client.get(reverse("report_detail", args=[report.pk])).content.decode()
    assert "Skrytá část Nálezy. Důvod: Nález probereme osobně na konzultaci." in detail
    data = json.loads(released.data_json.read())
    hidden = [b for b in data["skladba"] if not b["zapnuto"]]
    assert hidden == [{"blok": "nalezy", "zapnuto": False, "volby": {},
                       "duvod_skryti": "Nález probereme osobně na konzultaci."}]


def test_prazdne_nalezy_jde_vypnout_bez_duvodu(lab):  # noqa: F811
    report = _full(lab, finding=False)
    client = _client(lab["user"])

    def off(composition):
        _entry(composition, "nalezy")["zap"] = False
        return composition

    client.post(reverse("report_compose", args=[report.pk]), _form(report, off))
    report.refresh_from_db()
    assert not _entry(report.composition, "nalezy")["zap"]
    assert "Žádný výsledek nepřekročil" not in services.render_html(report)


def test_pridat_a_odebrat_blok(lab):  # noqa: F811
    report = _full(lab)
    client = _client(lab["user"])
    url = reverse("report_compose", args=[report.pk])
    genetika = _entry(report.composition, "genetika")
    client.post(url, _form(report, akce=f"odebrat:{genetika['id']}"))
    report.refresh_from_db()
    assert "genetika" not in [e["blok"] for e in report.composition]
    page = client.get(url).content.decode()
    assert '<option value="genetika">' in page
    client.post(url, _form(report, akce="pridat", novy="genetika"))
    report.refresh_from_db()
    order = [e["blok"] for e in report.composition]
    assert order.index("genetika") == order.index("citace") - 1
    # povinný blok odebrat nejde
    nalezy = _entry(report.composition, "nalezy")
    client.post(url, _form(report, akce=f"odebrat:{nalezy['id']}"))
    report.refresh_from_db()
    assert "nalezy" in [e["blok"] for e in report.composition]
    # Vrátit původní: podoba, jakou má mít zpráva pro klienta
    client.post(url, {"akce": "vychozi"})
    report.refresh_from_db()
    assert report.composition == blocks.default_composition(audience="sportovec")


def test_nova_cast_se_zaradi_tam_kam_ve_zprave_patri(lab):  # noqa: F811
    """3 hlavní zprávy za hlavičku a produkty, kvalita za výsledky, akční plán za doporučení."""
    report = _full(lab)
    client = _client(lab["user"])
    url = reverse("report_compose", args=[report.pk])
    for key in ("hlavni_zpravy", "kvalita", "akcni_plan", "vlastni_graf"):
        client.post(url, _form(report, akce="pridat", novy=key))
        report.refresh_from_db()
    order = [e["blok"] for e in report.composition]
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
    client = _client(lab["user"])
    url = reverse("report_compose", args=[report.pk])

    def change(composition):
        _entry(composition, "vyvoj")["zap"] = False
        return composition

    client.post(url, _form(report, change))
    report.refresh_from_db()
    services.release(report, user=lab["user"])
    before = report.composition
    response = client.post(url, _form(report), follow=True)
    assert "Vydaná zpráva se nemění" in response.content.decode()
    report.refresh_from_db()
    assert report.composition == before
    assert "části jsou takové, jaké byly při vydání" in client.get(url).content.decode()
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
    response = _client(researcher).post(reverse("report_compose", args=[report.pk]),
                                        _form(report))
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
    """Jeden koncept, tři podoby: úprava pro trenéra klientovu zprávu nezmění."""
    report = _draft(lab)
    client = _client(lab["user"])
    url = reverse("report_compose", args=[report.pk])
    page = client.get(url).content.decode()
    assert page.count("zp-ctenar") == 3 and 'href="?pro=trener"' in page
    coach = readers.variant(report, "trener")

    def off(composition):
        _entry(composition, "klicove_tabulka")["zap"] = False
        return composition

    response = client.post(url + "?pro=trener", _form(coach, off))
    assert response["Location"] == url + "?pro=trener"
    before = list(report.composition)
    report.refresh_from_db()
    assert report.composition == before
    assert set(report.reader_compositions) == {"trener"}
    assert report.reader_compositions["trener"]["podle"].endswith("(upraveno u zprávy)")
    assert "Hodnoty v tabulce" not in services.render_html(readers.variant(report, "trener"))
    # vydaný trenér má upravenou podobu, vrácení původní ji zase zruší
    client.post(url + "?pro=trener", {"akce": "vychozi"})
    report.refresh_from_db()
    assert "Hodnoty v tabulce" in services.render_html(readers.variant(report, "trener"))


def test_na_casti_zpravy_vede_jeden_odkaz_a_vyzkumnik_jen_cte(lab):  # noqa: F811
    report = _draft(lab)
    url = reverse("report_detail", args=[report.pk])
    page = _client(lab["user"]).get(url).content.decode()
    assert page.count(reverse("report_compose", args=[report.pk])) == 1
    assert "Upravit části zprávy" in page
    # výzkumník (bez práva na koncepty) zprávu jen čte: žádné tlačítko, které by odmítlo
    viewer = User.objects.create(username="vyzkumnik", organization=report.organization,
                                 role=Role.RESEARCHER)
    client = _client(viewer)
    page = client.get(url).content.decode()
    form = page.split('id="zprava"')[1].split("</form>")[0]
    assert "data-jen-cteni" in form and "<button" not in form and "Zprávu tu jen čtete." in form
    assert client.post(url, {"formular": "1", "summary": "x"}).status_code == 403
