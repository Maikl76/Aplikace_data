"""
Zprávy podle produktů (docs/produkty.md – Zprávy podle produktů).

- zpráva z testovacího dne s produkty začíná tím, co klient absolvoval a co dostává
  (texty produktu; pro klienta „Dostáváte“, pro trenéra a lékaře „Výstup“);
- den bez produktů zprávu nemění (ve skladbě je část s vysvětlením, proč chybí);
- víc produktů v jednom dni = jedna společná zpráva: výsledky po kapitolách za produkt
  v pořadí produktů, ostatní testy pod „Další testy“; s jedním produktem bez kapitol;
- volitelný modul je ve zprávě označený („volitelný modul k produktu …“);
- šablona produktu má přednost před šablonou sportu a obecnou; u víc produktů platí
  první v pořadí, který šablonu má;
- šablonu produktu upraví správce a metodik produktu – ne metodik jiného produktu,
  metodik sportu bez nastavení testů ani laborant;
- šablony produktů se přenášejí s nastavením (produkt, který v databázi není, se přeskočí);
- vydaná zpráva si texty produktů pamatuje (pozdější úprava produktu ji nemění);
- fakta a pokyny pro model mají produkty jen u dne s produkty.
"""

import re
from datetime import date

import pytest
from django.test import Client
from django.urls import reverse

from apps.catalog import transfer
from apps.catalog.models import Direction, MetricDef, Protocol, ProtocolMetric, TestKind
from apps.core import access
from apps.core.models import Organization, Role, User
from apps.measurements.models import Measurement, ProtocolRun, TestSession, Trial
from apps.reports import blocks, facts, prompts, services, web
from apps.reports.models import Audience, ReportTemplate
from apps.subjects.models import Sex, Sport, Subject
from tests.test_zpravy_sablony import _post
from tests.zpravy import podrobna

CHAPTERS = re.compile(r"data-kapitola-produktu>([^<]+)<")


@pytest.fixture
def lab(db):
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    florbal = Sport.objects.create(organization=org, name="Florbal", code="florbal")
    subject = Subject.objects.create(organization=org, code="FTVS-0001", sport=florbal,
                                     sex=Sex.FEMALE, birth_year=2000)
    zatez = TestKind.objects.create(
        code="zatez", name="Zátěžový test", order=10,
        description="Stupňovaný test na běhátku do vyčerpání.",
        output="Tréninkové zóny podle prahů.")
    sila = TestKind.objects.create(
        code="sila", name="Diagnostika síly", order=11,
        description="Skoky na silové plošině.", output="Profil síly a rozdíly stran.")
    laktat = TestKind.objects.create(
        code="laktat", name="Laktátové prahy", order=12, parent=zatez,
        description="Odběry krve z prstu během zátěžového testu.", output="Laktátová křivka.")
    protocols = {}
    for code, name, family, metric_code, metric_name, unit in (
            ("beh", "Spiroergometrie na běhátku", "zatez", "vo2max", "VO2max", "ml/kg/min"),
            ("cmj", "Výskok s protipohybem", "sila", "cmj_height", "Výška výskoku", "cm"),
            ("krivka", "Laktátová křivka", "laktat", "la_max", "Laktát max", "mmol/l"),
            ("stisk", "Stisk ruky", "other", "grip", "Síla stisku", "kg")):
        metric = MetricDef.objects.create(code=metric_code, name=metric_name, unit=unit,
                                          family=family, decimals=1,
                                          direction=Direction.HIGHER)
        protocol = Protocol.objects.create(code=code, name=name, family=family)
        ProtocolMetric.objects.create(protocol=protocol, metric=metric, is_primary=True)
        protocols[code] = (protocol, metric)
    admin = User.objects.create(username="spravce", organization=org, role=Role.ADMIN,
                                is_staff=True)
    return {"org": org, "florbal": florbal, "subject": subject, "zatez": zatez, "sila": sila,
            "laktat": laktat, "protocols": protocols, "admin": admin}


def _session(lab, codes, products=(), day=date(2026, 3, 1)):
    session = TestSession.objects.create(organization=lab["org"], subject=lab["subject"],
                                         date=day)
    for code in codes:
        protocol, metric = lab["protocols"][code]
        run = ProtocolRun.objects.create(session=session, protocol=protocol)
        trial = Trial.objects.create(protocol_run=run, number=1)
        Measurement.objects.create(trial=trial, metric=metric, value=40.0)
    session.products.set([lab[code] for code in products])
    return session


def _draft(lab, session, audience=Audience.ATHLETE):
    return services.build_draft(session, user=lab["admin"], audience=audience)


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _user(lab, username, role, **grant):
    user = User.objects.create(username=username, organization=lab["org"], role=role)
    if grant:
        access.grant(user, configured=True, **grant)
    return user


def _after_products(key):
    """Výchozí skladba s blokem ``key`` hned za částí o produktech."""
    composition = blocks.default_composition()
    entry = next(e for e in composition if e["blok"] == key)
    composition.remove(entry)
    composition.insert(2, entry)
    return composition


def _products_part(html):
    return html.split("data-produkty-zpravy")[1].split("</section>")[0]


def test_zprava_zacina_tim_co_klient_absolvoval_a_co_dostava(lab):
    session = _session(lab, ["beh"], ["zatez"])
    html = services.render_html(_draft(lab, session))
    part = _products_part(html)
    assert "Co jste absolvovali a co dostáváte" in part
    assert "Zátěžový test" in part and "Stupňovaný test na běhátku do vyčerpání." in part
    assert "Dostáváte:" in part and "Tréninkové zóny podle prahů." in part
    # hned za hlavičkou, před souhrnem; s jedním produktem výsledky bez kapitol
    assert html.index("data-produkty-zpravy") < html.index("To hlavní</h2>")
    assert "data-kapitola-produktu" not in html
    # pro trenéra a lékaře ve třetí osobě a „Výstup“
    coach = _products_part(services.render_html(_draft(lab, session, Audience.COACH)))
    assert "Co klient absolvoval a co dostává" in coach and "Výstup:" in coach
    assert "Dostáváte" not in coach


def test_den_bez_produktu_zpravu_nemeni(lab):
    report = _draft(lab, _session(lab, ["beh", "cmj"]))
    html = services.render_html(report)
    assert "data-produkty-zpravy" not in html and "data-kapitola-produktu" not in html
    assert report.composition_source == "výchozí podoba"
    # v nabídce částí stránka řekne, proč ve zprávě chybí
    okenko = _client(lab["admin"]).get(reverse("report_edit", args=[report.pk]),
                                       {"okno": "pridat", "za": "b1"}).content.decode()
    assert "Co klient absolvoval a co dostává" in okenko and "Den nemá produkty" in okenko


def test_vic_produktu_jedna_zprava_s_kapitolou_za_produkt(lab):
    session = _session(lab, ["stisk", "cmj", "krivka", "beh"], ["sila", "zatez", "laktat"])
    report = _draft(lab, session)
    html = services.render_html(report)
    part = _products_part(html)
    # pořadí jako v nabídce produktů: produkt, pod ním jeho volitelný modul, další produkt
    assert (part.index("Zátěžový test") < part.index("Laktátové prahy")
            < part.index("Diagnostika síly"))
    assert "volitelný modul k produktu Zátěžový test" in part
    chapters = CHAPTERS.findall(html)
    assert chapters == ["Zátěžový test", "Laktátové prahy", "Diagnostika síly", "Další testy"]
    detailed = services.render_html(podrobna(report))
    assert CHAPTERS.findall(detailed) == chapters
    results = detailed.split("Výsledky testů</h2>")[1]
    assert (results.index("Spiroergometrie na běhátku") < results.index("Laktátová křivka")
            < results.index("Výskok s protipohybem") < results.index("Stisk ruky"))
    # živá verze v portálu (podrobná): stejné kapitoly u karet i v tabulce pod nimi, produkty
    live = web.render(report, services.report_context(report))
    assert CHAPTERS.findall(live) == chapters + chapters
    assert "Laktátové prahy" in _products_part(live)


def test_sablona_produktu_ma_prednost_pred_sportem(lab):
    org = lab["org"]
    ReportTemplate.objects.create(organization=org, kind=blocks.TESTING,
                                  audience=Audience.ATHLETE, sport=lab["florbal"],
                                  composition=_after_products("postava"))
    ReportTemplate.objects.create(organization=org, kind=blocks.TESTING,
                                  audience=Audience.ATHLETE, product=lab["sila"],
                                  composition=_after_products("vyvoj"))
    # den s produktem, který má šablonu → šablona produktu
    report = _draft(lab, _session(lab, ["cmj"], ["sila"]))
    assert report.composition_source == "podoba produkt Diagnostika síly – pro klienta"
    assert [e["blok"] for e in report.composition][:3] == ["hlavicka", "produkty", "vyvoj"]
    # víc produktů: první v pořadí, který šablonu má (zátěžový test ji nemá)
    both = _draft(lab, _session(lab, ["beh", "cmj"], ["zatez", "sila"], day=date(2026, 3, 2)))
    assert both.composition_source == "podoba produkt Diagnostika síly – pro klienta"
    # produkt bez šablony → šablona sportu; jiný čtenář → výchozí skladba
    plain = _draft(lab, _session(lab, ["beh"], ["zatez"], day=date(2026, 3, 3)))
    assert plain.composition_source == "podoba Florbal – pro klienta"
    assert _draft(lab, plain.session, Audience.COACH).composition_source == "výchozí podoba"
    # „Vrátit původní“ u zprávy počítá s produkty dne
    client = _client(lab["admin"])
    compose = reverse("report_compose", args=[report.pk])
    changed = [dict(e) for e in report.composition]
    next(e for e in changed if e["blok"] == "postava")["zap"] = False
    client.post(compose, _post(changed))
    client.post(compose, {"akce": "vychozi"})
    report.refresh_from_db()
    assert report.composition_source == "podoba produkt Diagnostika síly – pro klienta"
    assert next(e for e in report.composition if e["blok"] == "postava")["zap"]


def test_sablonu_produktu_upravi_jeho_metodik_nebo_spravce(lab):
    url = reverse("report_template_edit", args=[blocks.TESTING, Audience.ATHLETE, "p-sila"])
    composition = _after_products("postava")
    admin = _client(lab["admin"])
    # vlastní podoba jde založit pro každý produkt s testy; výběr otevře její úpravu
    page = admin.get(reverse("report_templates")).content.decode()
    assert 'value="p-sila"' in page and 'value="p-zatez"' in page
    chosen = admin.get(reverse("report_template_new"), {
        "co": "p-sila", "pro": Audience.ATHLETE, "druh": blocks.TESTING})
    assert chosen.url == url
    assert "Produkt Diagnostika síly – pro klienta" in admin.get(url).content.decode()
    # metodik jiného produktu, metodik sportu bez nastavení testů ani laborant neuloží
    other = _user(lab, "metodik_zatez", Role.METHODOLOGIST, all_families=False,
                  families=["zatez"])
    sport_only = _user(lab, "metodik_sportu", Role.METHODOLOGIST, settings_tests=False)
    for user in (other, sport_only, _user(lab, "laborant", Role.LAB)):
        assert _client(user).post(url, _post(composition)).status_code == 403
    assert "Vy tu jen čtete" in _client(other).get(url).content.decode()
    assert not ReportTemplate.objects.exists()
    # metodik produktu ano – šablona patří produktu, ne sportu
    owner = _user(lab, "metodik_sila", Role.METHODOLOGIST, all_families=False,
                  families=["sila"])
    assert _client(owner).post(url, _post(composition)).status_code == 302
    template = ReportTemplate.objects.get()
    assert template.product == lab["sila"] and template.sport is None
    assert [e["blok"] for e in template.composition][:3] == ["hlavicka", "produkty", "postava"]
    own = admin.get(reverse("report_templates")).content.decode().split('id="zvlast"')[1]
    assert "Produkt Diagnostika síly" in own and url in own
    # podoba pro všechny je vedle podoby produktu zvlášť
    general = reverse("report_template_edit", args=[blocks.TESTING, Audience.ATHLETE, "vse"])
    admin.post(general, _post(blocks.default_composition()))
    assert ReportTemplate.objects.filter(product__isnull=True, sport__isnull=True).count() == 1
    assert ReportTemplate.objects.count() == 2
    # šablonu produktu má jen zpráva z testovacího dne; neznámý produkt neexistuje
    assert admin.get(reverse("report_template_edit", args=[
        blocks.PERIOD, Audience.ATHLETE, "p-sila"])).status_code == 404
    assert admin.get(reverse("report_template_edit", args=[
        blocks.TESTING, Audience.ATHLETE, "p-neni"])).status_code == 404


def test_nahled_sablony_produktu_na_dni_s_produktem(lab):
    preview = reverse("report_template_preview", args=[blocks.TESTING, Audience.COACH,
                                                       "p-zatez"])
    admin = _client(lab["admin"])
    _session(lab, ["cmj"], ["sila"])
    assert admin.get(preview).status_code == 404          # zatím žádný den se zátěžovým testem
    _session(lab, ["beh"], ["zatez"], day=date(2026, 2, 1))
    html = admin.get(preview).content.decode()
    assert "UKÁZKA" in html and "Tréninkové zóny podle prahů." in html


def test_sablony_produktu_se_prenaseji_s_nastavenim(lab):
    ReportTemplate.objects.create(organization=lab["org"], kind=blocks.TESTING,
                                  audience=Audience.COACH, product=lab["sila"],
                                  composition=_after_products("postava"), note="Síla")
    data = transfer.export_catalog()
    item = next(t for t in data["sablony_zprav"] if t.get("produkt"))
    assert item["produkt"] == "sila" and not item["sport"]
    saved = ReportTemplate.objects.get().composition
    ReportTemplate.objects.all().delete()
    assert transfer.import_catalog(data)["podoby zpráv"]["nove"] == 1
    template = ReportTemplate.objects.get()
    assert (template.product, template.composition, template.note) == (lab["sila"], saved,
                                                                        "Síla")
    assert transfer.import_catalog(data)["podoby zpráv"]["beze_zmeny"] == 1
    # produkt, který v databázi není (ani v souboru), šablonu nepřenese
    ReportTemplate.objects.all().delete()
    item["produkt"] = "neexistuje"
    transfer.import_catalog(data)
    assert not ReportTemplate.objects.exists()


def test_vydana_zprava_si_texty_produktu_pamatuje(lab):
    report = _draft(lab, _session(lab, ["beh"], ["zatez"]))
    services.release(report, user=lab["admin"])
    report.refresh_from_db()
    assert report.snapshot["produkty"][0]["nazev"] == "Zátěžový test"
    assert "Tréninkové zóny podle prahů." in report.rendered_html
    assert "Tréninkové zóny podle prahů." in report.rendered_web
    TestKind.objects.filter(code="zatez").update(output="Nový text výstupu.")
    assert services.report_context(report)["produkty"][0]["dostane"] == (
        "Tréninkové zóny podle prahů.")


def test_fakta_a_pokyny_pro_model_maji_produkty_jen_u_dne_s_produkty(lab):
    session = _session(lab, ["beh", "krivka"], ["zatez", "laktat"])
    data = facts.build(session, [], [])
    assert [p["nazev"] for p in data["produkty"]] == ["Zátěžový test", "Laktátové prahy"]
    assert data["produkty"][0]["co_dostane"] == "Tréninkové zóny podle prahů."
    assert "Pole produkty" in prompts.system_prompt(session)
    plain = _session(lab, ["beh"], day=date(2026, 3, 2))
    assert "produkty" not in facts.build(plain, [], [])
    assert "Pole produkty" not in prompts.system_prompt(plain)
