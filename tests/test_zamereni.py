"""
Metodika testování a zaměření klienta.

- zaměření je sport, nebo jiné zaměření bez sportu (rekreanti); na zaměření se
  váže baterie (podle kategorie), normy, pravidla i rozsah účtu – druh mění jen
  popisky („Sport“ / „Zaměření“);
- stránka Zaměření a baterie: zakládání s druhem, sporty a jiná zaměření zvlášť,
  změna druhu;
- jiné zaměření nemá sezónu: srovnání od začátku sezóny se u něj nepočítá ani
  neukazuje (karta, portál, zpráva, graf) a začátek sezóny se u něj nenastavuje;
- sekce se jmenuje Metodika testování: položka menu je aktivní na všech jejích
  záložkách (i těch pod /nastaveni/), lišta záložek označí aktuální stránku;
- přenos katalogu nese druh zaměření.
"""

from datetime import date

from django.urls import reverse

from apps.analytics import compare
from apps.catalog import transfer
from apps.catalog.models import BatteryItem, MetricDef, Protocol, TestBattery
from apps.core.models import Role, User
from apps.measurements.models import TestSession
from apps.reports import services as report_services
from apps.reports.models import Audience
from apps.subjects import accounts
from apps.subjects.models import Sport, Subject
from tests.test_pristupy import _client, lab  # noqa: F401  (fixtura)
from tests.test_tym import zmer
from tests.zpravy import podrobna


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


def test_stranka_dvou_sekci_vraci_tam_odkud_se_prislo(lab):  # noqa: F811
    """Přístroje a Jak zpráva vypadá: lišta, menu i zpět jsou ze sekce, ze které se přišlo."""
    admin = _client(lab["admin"])

    def where(name) -> tuple[str, str]:
        page = admin.get(reverse(name)).content.decode()
        assert page.count('class="nav-link active"') == 1, name
        menu = page.split('class="nav-link active">')[1].split("</a>")[0]
        back = page.split("← Další nastavení</a>")[0].rsplit('href="', 1)[1].split('"')[0]
        return menu.split("<span>")[1].split("</span>")[0], back

    method, shared = reverse("method_settings"), ("device_list", "report_templates")
    homes = {"device_list": ("Import", "import_more"), "report_templates": ("Zprávy", "report_more")}
    for name in shared:                       # bez cesty z Metodiky patří ke své sekci
        assert where(name) == (homes[name][0], reverse(homes[name][1]))
    admin.get(method)
    for name in shared:
        assert where(name) == ("Metodika testování", method), name
    # z Metodiky i dál: nový přístroj a podoba jedné zprávy mají její lištu
    for url in (reverse("device_new"),
                reverse("report_template_edit", args=["testovani", "sportovec", "vse"])):
        page = admin.get(url)
        assert page.status_code == 200 and 'aria-label="Metodika testování"' in page.content.decode()
    admin.get(reverse("report_more"))
    assert where("report_templates") == ("Zprávy", reverse("report_more"))


def test_stranka_zamereni_a_baterii(lab):  # noqa: F811
    admin = _client(lab["admin"])
    admin.post(reverse("sport_list"), {"name": "Kondice a zdraví", "druh": "jine"})
    focus = Sport.objects.get(code="kondice-a-zdravi")
    assert focus.kind == Sport.Kind.OTHER and focus.batteries.count() == 1    # prázdná baterie
    page = admin.get(reverse("sport_list")).content.decode()
    assert "Sporty</h1>" in page
    assert 'id="sporty"' in page and 'id="jina-zamereni"' in page
    jine = page.split('id="jina-zamereni"')[1]
    assert "Kondice a zdraví" in jine and "Florbal" not in jine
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
    for url, tab in ((reverse("products"), "produkty"), (reverse("article_list"), "clanky"),
                     (reverse("method_settings"), "dalsi"), (reverse("sport_list"), "sporty"),
                     (reverse("sport_detail", args=[lab["florbal"].pk]), "sporty"),
                     (reverse("insight_list"), "clanky"), (reverse("test_list"), "dalsi"),
                     (reverse("reference_settings"), "dalsi"), (reverse("rules_settings"), "dalsi")):
        page = admin.get(url).content.decode()
        active = page.split('class="nav-link active">')[1].split("</a>")[0]
        assert ("Články" if tab == "clanky" else "Metodika testování") in active, url
        # čtyři místa: Produkty, Sporty, Články, Další nastavení; co je pod ním, má cestu zpět
        assert 'aria-label="Metodika testování"' in page
        assert page.count('data-zalozka="') == 4
        assert f'aria-current="page" data-zalozka="{tab}"' in page
        assert page.count('aria-current="page"') == 1
        under = tab == "dalsi" and url != reverse("method_settings")
        assert ("data-zpet-dalsi" in page) is under, url
    # Nastavení je zvlášť: kolegové, pracoviště, zálohy
    for name in ("colleagues", "workplace_org", "settings_more", "operations", "remarks"):
        page = admin.get(reverse(name)).content.decode()
        active = page.split('class="nav-link active">')
        assert len(active) == 2 and "Nastavení" in active[1].split("</a>")[0], name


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
    html = report_services.render_html(podrobna(
        report_services.build_draft(session, user=lab["admin"], audience=Audience.COACH)))
    assert "<th>Sport</th><td>Florbal</td>" in html
    flora.sport = focus
    flora.save(update_fields=["sport"])
    session.reports.all().delete()
    session = TestSession.objects.get(pk=session.pk)          # bez klienta v paměti
    html = report_services.render_html(podrobna(
        report_services.build_draft(session, user=lab["admin"], audience=Audience.COACH)))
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


def test_jine_zamereni_nema_sezonu(lab):  # noqa: F811
    focus, _ = _kondice(lab["org"])
    florbal = lab["florbal"]
    assert compare.has_season(florbal) and compare.has_season(None)        # bez zaměření = rok
    assert not compare.has_season(focus)
    assert compare.season_line(date(2026, 9, 1), focus) is None
    assert compare.season_line(date(2026, 9, 1), florbal) == date(2026, 1, 1)
    metric = MetricDef.objects.get(code="cmj_height")
    points = [(date(2026, 3, 1), 30.0), (date(2026, 9, 1), 33.0)]
    assert compare.compare(metric, points, sport=florbal)["season"]["delta"] == 3.0
    cmp = compare.compare(metric, points, sport=focus)
    assert cmp["season"] is None and not cmp["season_first"] and cmp["period"]
    assert not compare.compare(metric, points[:1] + points[:1], sport=focus)["season_first"]

    # zpráva: sloupec a vysvětlivka jen u sportu
    flora, hana = lab["FTVS-0001"], lab["FTVS-0002"]
    hana.sport = focus
    hana.save(update_fields=["sport"])
    for subject in (flora, hana):
        zmer(subject, date(2026, 9, 1), "cmj_height", [33.0, 34.0])
    html = {}
    for subject in (flora, hana):
        session = TestSession.objects.get(subject=subject, date=date(2026, 9, 1))
        html[subject.code] = report_services.render_html(podrobna(
            report_services.build_draft(session, user=lab["admin"], audience=Audience.COACH)))
    assert "<th>Od začátku sezóny</th>" in html["FTVS-0001"]
    assert "Od začátku sezóny" not in html["FTVS-0002"]
    assert "první měření v sezóně" not in html["FTVS-0002"]
    assert "začátek sezóny" not in html["FTVS-0002"]                    # čára v grafu

    # karta a portál trenéra
    admin = _client(lab["admin"])
    assert "od začátku sezóny <span" in admin.get(
        reverse("subject_detail", args=[flora.pk])).content.decode()
    assert "od začátku sezóny <span" not in admin.get(
        reverse("subject_detail", args=[hana.pk])).content.decode()
    coach = User.objects.create(username="trener", organization=lab["org"], role=Role.COACH)
    for subject in (flora, hana):
        accounts.start_sharing(subject, coach, by=lab["admin"])
    trener = _client(coach)
    assert "Od začátku sezóny" in trener.get(
        reverse("coach_subject", args=[flora.pk])).content.decode()
    assert "Od začátku sezóny" not in trener.get(
        reverse("coach_subject", args=[hana.pk])).content.decode()


def test_zacatek_sezony_jen_u_sportu(lab):  # noqa: F811
    focus, _ = _kondice(lab["org"])
    admin = _client(lab["admin"])
    page = admin.get(reverse("sport_detail", args=[focus.pk])).content.decode()
    assert "data-bez-sezony" in page and 'name="mesic"' not in page
    page = admin.get(reverse("sport_detail", args=[lab["florbal"].pk])).content.decode()
    assert 'name="mesic"' in page and "data-bez-sezony" not in page

    # přepnutí na jiné zaměření měsíc nesmaže – vrátí se, když z něj bude zase sport
    florbal = lab["florbal"]
    admin.post(reverse("sport_season", args=[florbal.pk]), {"druh": "sport", "mesic": "9"})
    admin.post(reverse("sport_season", args=[florbal.pk]), {"druh": "jine"})
    florbal.refresh_from_db()
    assert (florbal.kind, florbal.season_start_month) == ("jine", 9)
    response = admin.post(reverse("sport_season", args=[florbal.pk]), {"druh": "sport"},
                          follow=True)
    florbal.refresh_from_db()
    assert (florbal.kind, florbal.season_start_month) == ("sport", 9)
    assert "Florbal je teď sport; sezóna začíná v září." in response.content.decode()
