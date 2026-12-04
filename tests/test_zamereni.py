"""
Metodika testování a zaměření sportovce.

- zaměření je sport, nebo jiné zaměření bez sportu (rekreanti); na zaměření se
  váže baterie (podle kategorie), normy, pravidla i rozsah účtu – druh mění jen
  popisky („Sport“ / „Zaměření“);
- stránka Zaměření a baterie: zakládání s druhem, sporty a jiná zaměření zvlášť,
  změna druhu;
- sekce se jmenuje Metodika testování: položka menu je aktivní na všech jejích
  záložkách (i těch pod /nastaveni/), lišta záložek označí aktuální stránku;
- přenos katalogu nese druh zaměření.
"""

from datetime import date

from django.urls import reverse

from apps.catalog import transfer
from apps.catalog.models import BatteryItem, Protocol, TestBattery
from apps.measurements.models import TestSession
from apps.reports import services as report_services
from apps.reports.models import Audience
from apps.subjects.models import Sport, Subject
from tests.test_pristupy import _client, lab  # noqa: F401  (fixtura)
from tests.test_tym import zmer


def _kondice(org, *, codes=("bodycomp", "grip")):
    focus = Sport.objects.create(organization=org, code="kondice", name="Kondice a zdraví",
                                 kind=Sport.Kind.OTHER)
    battery = TestBattery.objects.create(organization=org, sport=focus)
    for order, code in enumerate(codes, start=1):
        BatteryItem.objects.create(battery=battery, protocol=Protocol.objects.get(code=code),
                                   order=order)
    return focus, battery


def test_druh_zamereni_a_vyber_baterie(lab):  # noqa: F811
    focus, general = _kondice(lab["org"])
    seniors = TestBattery.objects.create(organization=lab["org"], sport=focus, category="senioři")
    assert (focus.is_sport, focus.kind_label) == (False, "Zaměření")
    assert (lab["florbal"].is_sport, lab["florbal"].kind_label) == (True, "Sport")
    assert TestBattery.for_sport(focus) == general
    assert TestBattery.for_sport(focus, "Senioři") == seniors           # kategorie bez ohledu na velikost
    assert TestBattery.for_sport(focus.pk, "dorost") == general          # jiná kategorie → celé zaměření
    assert TestBattery.for_sport(None) is None
    client = Subject.objects.create(organization=lab["org"], code="FTVS-0100", sport=focus,
                                    category="senioři")
    assert TestBattery.for_subject(client) == seniors


def test_stranka_zamereni_a_baterii(lab):  # noqa: F811
    admin = _client(lab["admin"])
    admin.post(reverse("sport_list"), {"name": "Kondice a zdraví", "druh": "jine"})
    focus = Sport.objects.get(code="kondice-a-zdravi")
    assert focus.kind == Sport.Kind.OTHER and focus.batteries.count() == 1    # prázdná baterie
    page = admin.get(reverse("sport_list")).content.decode()
    assert "Zaměření a baterie testů" in page
    assert 'id="sporty"' in page and 'id="jina-zamereni"' in page
    jine = page.split('id="jina-zamereni"')[1]
    assert "Kondice a zdraví" in jine and "Florbal" not in jine and "jiné zaměření" in jine
    assert 'data-zamereni="florbal"' in page.split('id="jina-zamereni"')[0]

    # druh jde změnit (a nesmyslná hodnota ne)
    admin.post(reverse("sport_season", args=[focus.pk]), {"druh": "sport", "mesic": "9"})
    focus.refresh_from_db()
    assert (focus.kind, focus.season_start_month) == ("sport", 9)
    admin.post(reverse("sport_season", args=[focus.pk]), {"druh": "nesmysl", "mesic": ""})
    focus.refresh_from_db()
    assert (focus.kind, focus.season_start_month) == ("sport", 9)
    # starší formulář bez druhu druh nemění
    admin.post(reverse("sport_season", args=[lab["hokej"].pk]), {"mesic": "8"})
    lab["hokej"].refresh_from_db()
    assert (lab["hokej"].kind, lab["hokej"].season_start_month) == ("sport", 8)
    # bez druhu = sport (starší odkaz nebo skript)
    admin.post(reverse("sport_list"), {"name": "Plavání"})
    assert Sport.objects.get(code="plavani").kind == Sport.Kind.SPORT


def test_metodika_testovani_menu_a_lista(lab):  # noqa: F811
    admin = _client(lab["admin"])
    for url, tab in ((reverse("sport_list"), "sporty"), (reverse("mdc_settings"), "mdc"),
                     (reverse("norms_settings"), "normy"), (reverse("client_texts"), "popisy")):
        page = admin.get(url).content.decode()
        assert 'class="nav-link active"><svg' in page
        active = page.split('class="nav-link active">')[1].split("</a>")[0]
        assert "Metodika testování" in active, url
        assert 'aria-label="Metodika testování"' in page
        assert f'aria-current="page" data-zalozka="{tab}"' in page
        assert page.count('aria-current="page"') == 1
    # Nastavení pracoviště zůstává pod Nastavením
    page = admin.get(reverse("workplace")).content.decode()
    assert "Nastavení" in page.split('class="nav-link active">')[1].split("</a>")[0]


def test_formular_sportovce_nabidne_sporty_a_jina_zamereni(lab):  # noqa: F811
    admin = _client(lab["admin"])
    url = reverse("subject_edit", args=[lab["FTVS-0001"].pk])
    page = admin.get(url).content.decode()
    assert "Sport nebo zaměření" in page and "<optgroup" not in page     # jen sporty → bez skupin
    _kondice(lab["org"])
    page = admin.get(url).content.decode()
    assert '<optgroup label="Sporty">' in page and '<optgroup label="Jiná zaměření">' in page
    assert page.index("Florbal") < page.index('<optgroup label="Jiná zaměření">') < page.index(
        "Kondice a zdraví")


def test_zprava_pise_sport_nebo_zamereni(lab):  # noqa: F811
    focus, _ = _kondice(lab["org"])
    flora = lab["FTVS-0001"]
    zmer(flora, date(2026, 9, 1), "cmj_height", [33.0, 34.0])
    session = TestSession.objects.get(subject=flora, date=date(2026, 9, 1))
    html = report_services.render_html(
        report_services.build_draft(session, user=lab["admin"], audience=Audience.COACH))
    assert "<th>Sport</th><td>Florbal</td>" in html
    flora.sport = focus
    flora.save(update_fields=["sport"])
    session.reports.all().delete()
    session = TestSession.objects.get(pk=session.pk)          # bez sportovce v paměti
    html = report_services.render_html(
        report_services.build_draft(session, user=lab["admin"], audience=Audience.COACH))
    assert "<th>Zaměření</th><td>Kondice a zdraví</td>" in html


def test_prenos_katalogu_nese_druh_zamereni(lab):  # noqa: F811
    focus, _ = _kondice(lab["org"])
    data = transfer.export_catalog()
    battery = next(b for b in data["baterie"] if b["sport"]["code"] == "kondice")
    assert battery["sport"]["druh"] == "jine"
    sporty = {item["code"]: item for item in data["sporty"]}
    assert (sporty["florbal"]["kind"], sporty["kondice"]["kind"]) == ("sport", "jine")
    # baterie u sportu druh nepíše – starší soubory zůstávají stejné
    assert all("druh" not in b["sport"] for b in data["baterie"] if b["sport"]["code"] != "kondice")

    Sport.objects.filter(pk=focus.pk).update(kind=Sport.Kind.SPORT)
    transfer.import_catalog(data)
    focus.refresh_from_db()
    assert focus.kind == Sport.Kind.OTHER
    # zaměření, které v cílové databázi chybí, vznikne z baterie se správným druhem
    data["sporty"] = []
    TestBattery.objects.filter(sport=focus).delete()
    Sport.objects.filter(pk=focus.pk).delete()
    transfer.import_catalog(data)
    assert Sport.objects.get(code="kondice").kind == Sport.Kind.OTHER
