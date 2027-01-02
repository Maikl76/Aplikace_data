"""
Stránka výsledku (docs/metodika.md): čtyři otázky, každá odpověď je ve zprávě jedna věta.

- co to číslo znamená: věta pro klienta, nabídne se návrh z katalogu nebo z článku;
- je to hodně, nebo málo: víc srovnání najednou (články, vlastní hodnoty laboratoře, naši
  klienti); co je zaškrtnuté, platí, odškrtnuté přejde do historie; pro stejnou skupinu jen
  jedny hodnoty z článků;
- je změna skutečná: chyba měření zapsaná, z článku, nebo spočítaná z našich měření;
- kdy upozornit a co doporučit: věta „Když je … menší než …“, víc upozornění, nebo vědomě bez;
- rozhoduje metodik odpovědný za produkt sám, ostatní jen čtou; u odpovědi je, kdo a kdy;
- ukázka vpravo se mění při psaní a nic neuloží;
- po odpovědi jde stránka na další nezodpovězenou otázku, pak na další výsledek produktu.
Smyšlená data.
"""

from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.catalog import answers, norms, thresholds
from apps.catalog.models import (
    ChangeThreshold,
    MetricDef,
    Norm,
    Protocol,
    ProtocolMetric,
    TestFamily,
    TestKind,
)
from apps.core import access
from apps.core.models import AuditLog, Organization, Role, User
from apps.evidence.models import Article
from apps.measurements.models import Measurement, ProtocolRun, TestSession, Trial
from apps.rules.models import Rule
from apps.subjects.models import Sport, Subject

VETA = "Jak vysoko vyskočíte z místa."


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _person(org, username, first, last, role=Role.METHODOLOGIST, sports=None, **rights):
    user = User.objects.create(username=username, first_name=first, last_name=last,
                               organization=org, role=role)
    if rights or sports is not None:
        profile = access.grant(user, configured=True, **rights)
        if sports is not None:
            profile.sports.set(sports)
        access.forget(user)
    return user


@pytest.fixture
def lab(db, settings):
    """Dva produkty; Eva odpovídá za Force plate, Jan za Dynamometrii, Ota za tenis."""
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    org = Organization.objects.create(name="FTVS", short_name="ftvs", reference_enabled=True)
    tenis = Sport.objects.create(organization=org, code="tenis", name="Tenis")
    hokej = Sport.objects.create(organization=org, code="hokej", name="Hokej")
    cmj = Protocol.objects.create(organization=org, code="cmj", name="Výskok (CMJ)",
                                  family=TestFamily.FORCE_PLATE)
    height = MetricDef.objects.create(organization=org, code="cmj_height", name="Výška výskoku",
                                      family=TestFamily.FORCE_PLATE, unit="cm", decimals=1,
                                      direction="higher")
    power = MetricDef.objects.create(organization=org, code="cmj_power", name="Výkon",
                                     family=TestFamily.FORCE_PLATE, unit="W/kg", decimals=1,
                                     direction="higher")
    extra = MetricDef.objects.create(organization=org, code="cmj_depth", name="Hloubka podřepu",
                                     family=TestFamily.FORCE_PLATE, unit="cm", decimals=1,
                                     direction="context")
    for order, (metric, key) in enumerate(((height, True), (power, True), (extra, False))):
        ProtocolMetric.objects.create(protocol=cmj, metric=metric, is_primary=key, order=order)
    grip = Protocol.objects.create(organization=org, code="grip", name="Stisk",
                                   family=TestFamily.DYNAMOMETRY)
    stisk = MetricDef.objects.create(organization=org, code="grip_max", name="Síla stisku",
                                     family=TestFamily.DYNAMOMETRY, unit="kg", decimals=1,
                                     direction="higher")
    ProtocolMetric.objects.create(protocol=grip, metric=stisk, is_primary=True)
    TestKind.objects.filter(code__in=("force_plate", "dynamometry")).update(
        description="Co klient absolvuje.", output="Co klient dostane.")
    admin = _person(org, "spravce", "Anna", "Správcová", Role.ADMIN)
    eva = _person(org, "eva", "Eva", "Metodička", all_families=False, families=["force_plate"],
                  settings_tests=True, settings_sports=False, articles=True)
    jan = _person(org, "jan", "Jan", "Novák", all_families=False, families=["dynamometry"],
                  settings_tests=True, settings_sports=False, articles=True)
    ota = _person(org, "ota", "Ota", "Tenisový", all_families=False, families=[],
                  settings_tests=False, settings_sports=True, articles=True, all_sports=False,
                  sports=[tenis])
    laborant = _person(org, "laborant", "Lea", "Laborantka", Role.LAB)
    return {"org": org, "tenis": tenis, "hokej": hokej, "cmj": cmj, "height": height,
            "power": power, "extra": extra, "grip": grip, "stisk": stisk, "admin": admin,
            "eva": eva, "jan": jan, "ota": ota, "laborant": laborant,
            "produkt": TestKind.objects.get(code="force_plate")}


def _url(metric, question="", kind="force_plate", **params):
    url = answers.result_url(metric, question, TestKind.objects.get(code=kind) if kind else None)
    return url + "".join(f"&{k}={v}" for k, v in params.items())


def _state(lab, metric=None):
    metric = MetricDef.objects.get(pk=(metric or lab["height"]).pk)
    return answers.result(lab["eva"], metric).answers


def _article(**extra):
    """Článek zpracovaný AI: hodnoty žen a mužů, chyba měření, hranice a doporučení."""
    data = {
        "referencni_hodnoty": [
            {"velicina": "Výška výskoku", "skupina": "ženy", "pohlavi": "F", "vek_od": 18,
             "vek_do": 30, "prumer": 31.2, "sd": 4.4, "n": 120, "jednotka": "cm",
             "citace": "Women jumped 31.2 ± 4.4 cm."},
            {"velicina": "Výška výskoku", "skupina": "muži", "pohlavi": "M", "vek_od": 18,
             "vek_do": 30, "prumer": 40.1, "sd": 5.2, "n": 140, "jednotka": "cm",
             "citace": "Men jumped 40.1 ± 5.2 cm."}],
        "spolehlivost": [{"velicina": "Výška výskoku", "statistika": "MDC", "hodnota": 2.6,
                          "jednotka": "cm", "citace": "The MDC95 was 2.6 cm."}],
        "prahy": [{"velicina": "Výška výskoku", "operator": "<", "prah": 25, "jednotka": "cm",
                   "vyznam": "častější zranění nohou", "citace": "Below 25 cm injuries rose."}],
        "poznatky": [{"zjisteni": "Plyometrie zvyšuje výskok.", "druh": "trenink",
                      "pro_klienta": "Výskok zlepší plyometrický trénink.",
                      "citace": "Plyometric training improved jump height."}]}
    values = {"title": "Jump height reference values", "authors": "Novák J", "year": 2021,
              "journal": "J Sports Sci", "status": Article.Status.APPROVED, "ai_podklady": data}
    return Article.objects.create(**{**values, **extra})


def _measure(lab, subject, day, value, metric=None):
    session = TestSession.objects.create(organization=lab["org"], subject=subject, date=day)
    run = ProtocolRun.objects.create(session=session, protocol=lab["cmj"])
    trial = Trial.objects.create(protocol_run=run, number=1)
    Measurement.objects.create(trial=trial, metric=metric or lab["height"], value=value)
    return session


OWN = {"pohlavi": "F", "vek_od": "18", "vek_do": "30", "prumer": "30,5", "sd": "4", "n": "42",
       "odkud": "naše měření 2019–2024"}


# --- cesta čtyřmi otázkami ---------------------------------------------------------------------

def test_ctyri_otazky_za_sebou_a_pak_dalsi_vysledek(lab):
    eva, metric = _client(lab["eva"]), lab["height"]
    page = eva.get(_url(metric, "popis")).content.decode()
    assert "Co to číslo znamená?" in page and "Otázka 1 ze 4" in page
    assert page.count('data-otazka="') == 4 and "Zatím neřekne, co výsledek znamená." in page

    # 1. věta pro klienta → rovnou druhá otázka
    response = eva.post(_url(metric, "popis"), {"akce": "pouzit", "popis": f"  {VETA} "})
    assert response.url == _url(metric, "srovnani")
    metric.refresh_from_db()
    assert metric.athlete_text == VETA
    # 2. srovnání se dvěma oporami najednou: vlastní hodnoty a naši klienti
    response = eva.post(_url(metric, "srovnani"), {
        "akce": "pouzit", "srovnani": ["vlastni", "nasi"], **OWN})
    assert response.url == _url(metric, "zmena")
    norm = Norm.objects.get()
    metric.refresh_from_db()
    assert norm.lab_value and norm.status == Norm.Status.ACTIVE and metric.own_data is True
    assert (norm.sex, norm.age_min, norm.age_max, norm.mean, norm.sd, norm.sample_size) == (
        "F", 18, 30, 30.5, 4.0, 42)
    assert "naše měření 2019–2024" in norm.source_citation
    assert norm.short_source == norm.source_citation         # bez „(2019)“ jako u článku
    assert norm.decided_by == lab["eva"] and norm.decided_by_name == "Eva Metodička"
    # 3. chyba měření
    response = eva.post(_url(metric, "zmena"), {"akce": "pouzit", "zmena": "rucne", "mdc": "2,6",
                                                "odkud": "údaj výrobce"})
    assert response.url == _url(metric, "upozorneni")
    metric.refresh_from_db()
    assert metric.mdc == 2.6 and "údaj výrobce" in metric.mdc_source
    # 4. upozornění → výsledek je hotový, pokračuje se dalším výsledkem produktu
    response = eva.post(_url(metric, "upozorneni"), {
        "akce": "pouzit", "operator": "<", "prah": "25",
        "doporuceni": "Zvážit plyometrický trénink."}, follow=True)
    assert response.redirect_chain[-1][0] == _url(lab["power"], "popis")
    assert "Výška výskoku: hotovo. Další výsledek je Výkon." in response.content.decode()
    rule = Rule.objects.get()
    assert rule.is_active and rule.condition == {"metric": "cmj_height", "op": "<", "value": 25}
    assert rule.recommendation_template == "Zvážit plyometrický trénink."
    assert rule.decided_by == lab["eva"]
    assert all(_state(lab).values())
    # každá odpověď je v záznamu změn
    assert AuditLog.objects.filter(detail__vysledek="cmj_height").count() == 4


def test_preskocit_jde_dal_a_nevraci_se(lab):
    eva, height, power = _client(lab["eva"]), lab["height"], lab["power"]
    skip = {"akce": "preskocit"}
    assert eva.post(_url(height, "popis"), skip).url == _url(height, "srovnani")
    assert eva.post(_url(height, "srovnani"), skip).url == _url(height, "zmena")
    assert eva.post(_url(height, "zmena"), skip).url == _url(height, "upozorneni")
    # přeskočené otázky zůstanou bez odpovědi a jde se dál, ne zpátky
    assert eva.post(_url(height, "upozorneni"), skip).url == _url(power, "popis")
    for question in ("popis", "srovnani", "zmena"):
        eva.post(_url(power, question), skip)
    done = eva.post(_url(power, "upozorneni"), skip, follow=True)
    assert done.redirect_chain[-1][0] == "/sporty/produkty/force_plate/?krok=3&hotovo=1"
    html = done.content.decode()
    assert "data-hotovo-zatim" in html and "Zpráva umí 0 z 8 vět" in html
    assert not any(_state(lab).values())


def test_hotovy_produkt_a_zodpovezene_otazky_se_preskoci(lab):
    eva = _client(lab["eva"])
    MetricDef.objects.filter(code__in=("cmj_height", "cmj_power")).update(
        athlete_text="Popis.", own_data=True, mdc=2.0, no_alert=True)
    MetricDef.objects.filter(code="cmj_height").update(athlete_text="")
    # chybí jen popis; po něm už není na co se ptát → produkt je hotový
    done = eva.post(_url(lab["height"], "popis"), {"akce": "pouzit", "popis": VETA}, follow=True)
    html = done.content.decode()
    assert done.redirect_chain[-1][0].endswith("?krok=3&hotovo=1")
    assert "Hotovo, zpráva je připravená" in html
    assert "připraveno" in eva.get(reverse("products")).content.decode()


def test_navrh_vety_z_katalogu(lab):
    """Známý ukazatel startovního katalogu dostane návrh; potvrdit ho musí člověk."""
    page = _client(lab["eva"]).get(_url(lab["height"], "popis"))
    assert page.context["text"] and "návrh z katalogu" in page.content.decode()
    assert not _state(lab)["popis"]
    # bez návrhu v katalogu nabídne větu z článku
    MetricDef.objects.filter(pk=lab["height"].pk).update(code="vlastni_vyskok")
    article = _article()
    article.ai_podklady["poznatky"].append({
        "zjisteni": "Výskok souvisí se sprintem.", "druh": "naroky",
        "pro_klienta": "Kdo víc vyskočí, bývá rychlejší.", "citace": "Jump relates to sprint."})
    article.save()
    page = _client(lab["eva"]).get(_url(lab["height"], "popis"))
    assert page.context["text"] == "Kdo víc vyskočí, bývá rychlejší."
    assert "z článku Novák J (2021)" in page.content.decode()


# --- je to hodně, nebo málo ------------------------------------------------------------------------

def test_vic_srovnani_najednou_a_odskrtnuti(lab):
    eva, metric, article = _client(lab["eva"]), lab["height"], _article()
    page = eva.get(_url(metric, "srovnani"))
    compare = page.context["compare"]
    assert [c.title for c in compare.literature] == ["Ženy 18–30 let: 31,2 ± 4,4 cm",
                                                     "Muži 18–30 let: 40,1 ± 5,2 cm"]
    women, men = (c.value for c in compare.literature)
    assert compare.own["checked"] and "zatím 0 z" in page.content.decode()

    eva.post(_url(metric, "srovnani"), {"akce": "pouzit",
                                        "srovnani": [women, men, "nasi", "vlastni"], **OWN})
    active = Norm.objects.filter(status=Norm.Status.ACTIVE)
    assert active.count() == 3 and active.filter(lab_value=True).count() == 1
    assert set(active.filter(lab_value=False).values_list("article", flat=True)) == {article.pk}
    metric.refresh_from_db()
    assert metric.own_data is True
    # články, ze kterých jsou hodnoty, patří k výsledku
    assert metric in article.metrics.all()

    # podruhé: ženy zůstanou, muži a naši klienti se odškrtnou, vlastní hodnoty zůstanou
    page = eva.get(_url(metric, "srovnani")).context["compare"]
    values = {c.title: c.value for c in page.literature + page.lab}
    assert all(c.checked for c in page.literature + page.lab)
    keep = [values["Ženy 18–30 let: 31,2 ± 4,4 cm"], values["Ženy 18–30 let: 30,5 ± 4 cm"]]
    eva.post(_url(metric, "srovnani"), {"akce": "pouzit", "srovnani": keep})
    metric.refresh_from_db()
    assert metric.own_data is False
    men_norm = Norm.objects.get(sex="M")
    assert men_norm.status == Norm.Status.RETIRED and men_norm.decided_by == lab["eva"]
    assert "Odškrtnuto" in men_norm.reason
    assert Norm.objects.filter(status=Norm.Status.ACTIVE).count() == 2
    # odškrtnutý nález z článku jde zase vybrat
    assert "Muži 18–30 let: 40,1 ± 5,2 cm" in [
        c.title for c in eva.get(_url(metric, "srovnani")).context["compare"].literature]


def test_pro_stejnou_skupinu_jen_jedny_hodnoty_z_clanku(lab):
    eva, metric = _client(lab["eva"]), lab["height"]
    _article()
    other = _article(title="Another study", authors="Smith A", year=2019)
    other.ai_podklady["referencni_hodnoty"][0].update(prumer=29.0, sd=3.9)
    other.save()
    compare = eva.get(_url(metric, "srovnani")).context["compare"]
    women = [c for c in compare.literature if c.title.startswith("Ženy")]
    assert len(women) == 2 and women[0].scope == women[1].scope
    response = eva.post(_url(metric, "srovnani"), {"akce": "pouzit",
                                                   "srovnani": [w.value for w in women]})
    html = response.content.decode()
    assert response.status_code == 200 and "Pro stejnou skupinu jde vybrat jen jedny" in html
    assert not Norm.objects.exists()                       # nic se neuložilo ani zčásti
    # výměna: nový výběr dosavadní hodnoty nahradí a historie zůstane
    eva.post(_url(metric, "srovnani"), {"akce": "pouzit", "srovnani": [women[0].value]})
    first = Norm.objects.get()
    eva.post(_url(metric, "srovnani"), {"akce": "pouzit", "srovnani": [women[1].value]})
    first.refresh_from_db()
    assert first.status == Norm.Status.RETIRED
    assert Norm.objects.get(status=Norm.Status.ACTIVE).mean != first.mean


def test_srovnani_bez_vyberu_a_spatne_hodnoty(lab):
    eva, metric = _client(lab["eva"]), lab["height"]
    page = eva.post(_url(metric, "srovnani"), {"akce": "pouzit"}).content.decode()
    assert "Vyberte aspoň jedno srovnání" in page
    for change, text in (({"sd": ""}, "Doplňte rozptyl (SD)"), ({"prumer": "abc"}, "musí být číslo"),
                         ({"vek_od": "40"}, "Věk od je větší"), ({"sd": "0"}, "větší než nula")):
        response = eva.post(_url(metric, "srovnani"), {
            "akce": "pouzit", "srovnani": "vlastni", **OWN, **change})
        html = response.content.decode()
        assert response.status_code == 200 and text in html, change
        assert 'value="naše měření 2019–2024"' in html      # rozepsané zůstane vyplněné
    assert not Norm.objects.exists() and not _state(lab)["srovnani"]


def test_nasi_sportovci_vypnute_pracoviste(lab):
    Organization.objects.update(reference_enabled=False)
    eva = _client(User.objects.get(pk=lab["eva"].pk))
    page = eva.get(_url(lab["height"], "srovnani"))
    assert not page.context["compare"].own["enabled"]
    assert "má pracoviště vypnuté" in page.content.decode()
    # zaškrtnuté „naši klienti“ z podvrženého formuláře odpovědí není
    html = eva.post(_url(lab["height"], "srovnani"), {"akce": "pouzit", "srovnani": "nasi"}
                    ).content.decode()
    assert "Vyberte aspoň jedno srovnání" in html


def test_kolik_nasich_sportovcu_uz_je(lab):
    today = timezone.localdate()
    for n in range(9):
        subject = Subject.objects.create(organization=lab["org"], code=f"FTVS-{n:04d}", sex="F",
                                         birth_year=today.year - 25)
        _measure(lab, subject, today, 28 + n)
    Organization.objects.update(reference_source="vsichni", reference_min_subjects=8)
    eva = _client(User.objects.get(pk=lab["eva"].pk))
    own = eva.get(_url(lab["height"], "srovnani")).context["compare"].own
    assert (own["n"], own["min"], own["enough"]) == (9, 8, True)     # klienti bez sportu se počítají
    # ukázka zprávy srovnání rovnou ukáže
    eva.post(_url(lab["height"], "srovnani"), {"akce": "pouzit", "srovnani": "nasi"})
    page = eva.get(_url(lab["height"])).content.decode()
    assert "Mezi našimi klienty" in page


# --- je změna skutečná -------------------------------------------------------------------------------

def test_chyba_mereni_z_clanku_a_zmena_hodnoty(lab):
    eva, metric, article = _client(lab["eva"]), lab["height"], _article()
    state = eva.get(_url(metric, "zmena")).context["change"]
    assert [o.title for o in state["options"]] == ["2,6 cm"]
    choice = state["options"][0].value
    eva.post(_url(metric, "zmena"), {"akce": "pouzit", "zmena": choice})
    metric.refresh_from_db()
    first = ChangeThreshold.objects.get()
    assert metric.mdc == 2.6 and first.article == article and first.decided_by == lab["eva"]
    # „nechat, jak je“ nic nezmění; vlastní hodnota nahradí dosavadní a historie zůstane
    eva.post(_url(metric, "zmena"), {"akce": "pouzit", "zmena": "soucasna"})
    assert ChangeThreshold.objects.count() == 1
    for mdc, text in (("", "Doplňte chybu měření"), ("0", "větší než nula"),
                      ("xx", "musí být číslo")):
        html = eva.post(_url(metric, "zmena"), {"akce": "pouzit", "zmena": "rucne", "mdc": mdc}
                        ).content.decode()
        assert text in html, mdc
    eva.post(_url(metric, "zmena"), {"akce": "pouzit", "zmena": "rucne", "mdc": "3"})
    first.refresh_from_db()
    metric.refresh_from_db()
    assert metric.mdc == 3 and first.status == ChangeThreshold.Status.REPLACED


def test_chyba_mereni_z_nasich_mereni(lab):
    eva, metric, today = _client(lab["eva"]), lab["height"], timezone.localdate()
    estimate = eva.get(_url(metric, "zmena")).context["change"]["estimate"]
    assert not estimate["ok"] and estimate["people"] == 0
    for n in range(12):
        subject = Subject.objects.create(organization=lab["org"], code=f"FTVS-{n:04d}", sex="M")
        _measure(lab, subject, today - timedelta(days=30), 30 + n)
        _measure(lab, subject, today - timedelta(days=25), 30 + n + (1 if n % 2 else -1))
    page = eva.get(_url(metric, "zmena"))
    estimate = page.context["change"]["estimate"]
    assert estimate["ok"] and estimate["people"] == 12
    assert "z opakovaných měření 12 lidí" in page.content.decode()
    eva.post(_url(metric, "zmena"), {"akce": "pouzit", "zmena": "data"})
    metric.refresh_from_db()
    assert metric.mdc == pytest.approx(estimate["value"])
    assert ChangeThreshold.objects.get().source_kind == ChangeThreshold.SourceKind.OWN_DATA


def test_bez_mdc_se_na_zmenu_nepta(lab):
    Organization.objects.update(show_mdc=False)
    user = User.objects.get(pk=lab["eva"].pk)
    client = _client(user)
    page = client.get(_url(lab["height"], "zmena"))            # vypnutá otázka = přehled výsledku
    html = page.content.decode()
    assert "Je změna skutečná?" not in html and "data-prehled-vysledku" in html
    assert page.context["state"].total == 3
    response = client.post(_url(lab["height"], "srovnani"), {"akce": "preskocit"})
    assert response.url == _url(lab["height"], "upozorneni")


# --- kdy upozornit a co doporučit ----------------------------------------------------------------------

def test_vedome_bez_upozorneni_a_zpet(lab):
    eva, metric = _client(lab["eva"]), lab["height"]
    eva.post(_url(metric, "upozorneni"), {"akce": "bez"})
    metric.refresh_from_db()
    assert metric.no_alert and _state(lab)["upozorneni"] and not Rule.objects.exists()
    assert "Bez upozornění." in eva.get(_url(metric)).content.decode()
    # nové upozornění „bez upozornění“ zruší
    eva.post(_url(metric, "upozorneni"), {"akce": "pouzit", "operator": "<", "prah": "25",
                                          "doporuceni": "Odraz."})
    metric.refresh_from_db()
    assert not metric.no_alert and Rule.objects.get().is_active
    # a naopak: s platným upozorněním ho nejde přejít mlčením
    html = eva.post(_url(metric, "upozorneni"), {"akce": "bez"}).content.decode()
    assert "Výsledek upozornění má" in html


def test_hranice_a_doporuceni_z_clanku_je_predvyplnena(lab):
    eva, metric, article = _client(lab["eva"]), lab["height"], _article()
    page = eva.get(_url(metric, "upozorneni"))
    form = page.context["alert"]["form"]
    assert (form["op"], form["value"], form["text"]) == (
        "<", "25", "Výskok zlepší plyometrický trénink.")
    assert "Hranice je z článku Novák J (2021)" in page.content.decode()
    eva.post(_url(metric, "upozorneni"), {
        "akce": "pouzit", "operator": "<", "prah": "25", "doporuceni": form["text"],
        "nalez": form["limit"].key})
    rule = Rule.objects.get()
    assert rule.rule_articles.get().article == article and rule.is_active
    assert "Častější zranění nohou." in rule.finding_template
    # změněná hranice už není z článku, zdrojem je laboratoř
    Rule.objects.all().delete()
    Article.objects.update(nalezy=None)
    eva.post(_url(metric, "upozorneni"), {
        "akce": "pouzit", "operator": "<", "prah": "24", "doporuceni": form["text"],
        "nalez": form["limit"].key})
    rule = Rule.objects.get()
    assert not rule.rule_articles.exists() and rule.experience == "Zkušenost laboratoře"


def test_vic_upozorneni_uprava_a_zruseni(lab):
    eva, metric = _client(lab["eva"]), lab["height"]
    alert = {"akce": "pouzit", "operator": "<", "prah": "25", "doporuceni": "Odraz."}
    eva.post(_url(metric, "upozorneni"), alert)
    first = Rule.objects.get()
    # stejné podruhé nevznikne, jiné ano
    html = eva.post(_url(metric, "upozorneni"), alert).content.decode()
    assert "Stejné upozornění už výsledek má" in html
    eva.post(_url(metric, "upozorneni", pravidlo="nove"), {**alert, "operator": ">", "prah": "60",
                                                           "doporuceni": "Ověřit měření."})
    assert Rule.objects.filter(status="platna").count() == 2
    page = eva.get(_url(metric, "upozorneni")).content.decode()
    assert "je menší než 25 cm" in page and "je větší než 60 cm" in page
    # úprava = nová verze pravidla, dosavadní v historii
    form = eva.get(_url(metric, "upozorneni", pravidlo=first.pk)).context["alert"]["form"]
    assert form["rule"].pk == first.pk and form["value"] == "25"
    eva.post(_url(metric, "upozorneni", pravidlo=first.pk), {
        **alert, "prah": "27", "pravidlo": first.pk})
    first.refresh_from_db()
    new = first.replaced_by
    assert first.status == "nahrazena" and new.version == 2 and new.condition["value"] == 27
    assert new.finding_template == first.finding_template
    # zrušit
    eva.post(_url(metric, "upozorneni"), {"akce": "zrusit", "pravidlo": new.pk})
    new.refresh_from_db()
    assert new.status == "vyrazena" and Rule.objects.filter(status="platna").count() == 1


def test_horsi_nez_bezne_rozmezi_jen_s_hodnotami(lab):
    eva, metric = _client(lab["eva"]), lab["height"]
    worse = {"akce": "pouzit", "operator": "horsi", "prah": "", "doporuceni": "Silový trénink."}
    page = eva.get(_url(metric, "upozorneni")).content.decode()
    assert "je horší než běžné rozmezí" not in page
    assert "potřebuje hodnoty" in eva.post(_url(metric, "upozorneni"), worse).content.decode()
    eva.post(_url(metric, "srovnani"), {"akce": "pouzit", "srovnani": "vlastni", **OWN})
    assert "je horší než běžné rozmezí" in eva.get(_url(metric, "upozorneni")).content.decode()
    eva.post(_url(metric, "upozorneni"), worse)
    rule = Rule.objects.get()
    assert rule.condition == {"z": "cmj_height", "op": "<", "value": -0.6745}
    # ukázka vybere hodnotu, u které je upozornění vidět
    html = eva.get(_url(metric)).content.decode()
    assert "Upozornění: Výška výskoku 26,5 cm je pod běžným rozmezím. Silový trénink." in html
    # když hodnoty přestanou platit, aplikace upozorní, že pravidlo nemá s čím srovnávat
    response = eva.post(_url(metric, "srovnani"), {"akce": "pouzit", "srovnani": "nasi"},
                        follow=True)
    assert "teď nemá s čím srovnávat" in response.content.decode()


def test_doporuceni_bez_zavorek_a_bez_hranice(lab):
    eva, metric = _client(lab["eva"]), lab["height"]
    for change, text in (({"doporuceni": "Hodnota {value}"}, "bez složených závorek"),
                         ({"prah": ""}, "Doplňte hranici"),
                         ({"operator": "=="}, "Vyberte, kdy má zpráva upozornit")):
        html = eva.post(_url(metric, "upozorneni"), {
            "akce": "pouzit", "operator": "<", "prah": "25", "doporuceni": "Odraz.", **change}
            ).content.decode()
        assert text in html, change
    assert not Rule.objects.exists()


def test_navrh_pravidla_od_kolegy_jde_prijmout_i_odmitnout(lab):
    from apps.rules import versions

    metric, eva = lab["height"], _client(lab["eva"])
    values = {"name": "Nízký výskok", "code": "nizky", "applies_to_sport": None,
              "condition": {"metric": "cmj_height", "op": "<", "value": 22},
              "finding_template": "{metric} nízká.", "recommendation_template": "Odraz.",
              "contraindication": {}, "experience": "zkušenost"}
    first = versions.create(lab["org"], values, user=lab["jan"], activate=False, reason="")
    second = versions.create(lab["org"], {**values, "code": "nizky2", "name": "Druhé"},
                             user=lab["jan"], activate=False, reason="")
    page = eva.get(_url(metric, "upozorneni")).content.decode()
    assert "návrh – Jan Novák" in page
    eva.post(_url(metric, "upozorneni"), {"akce": "prijmout", "pravidlo": first.pk})
    eva.post(_url(metric, "upozorneni"), {"akce": "odmitnout", "pravidlo": second.pk})
    first.refresh_from_db()
    second.refresh_from_db()
    assert first.is_active and first.decided_by == lab["eva"] and second.status == "odmitnuta"


def test_podminka_slovy():
    from apps.rules import simple

    metric = MetricDef(code="cmj_height", name="Výška výskoku", unit="cm", direction="higher")
    for sentence, text in (
            (simple.Sentence("<", 30), "je menší než 30 cm"),
            (simple.Sentence(simple.WORSE), "je horší než běžné rozmezí"),
            (simple.Sentence(">", 10, simple.ASYMMETRY), "má rozdíl stran, který je větší než 10 %"),
            (simple.Sentence("<", 0, simple.CHANGE), "klesne o víc než chyba měření"),
            (simple.Sentence(">", 0, simple.CHANGE), "stoupne o víc než chyba měření"),
            (simple.Sentence("<", -2.5, simple.CHANGE), "klesne o víc než 2,5 cm"),
            (simple.Sentence("<", 3, simple.CHANGE), "se změní a změna je menší než 3 cm")):
        assert simple.words(metric, sentence) == text


def test_kdo_smi_zapsat_pravidlo(lab):
    """Metodik produktu na svých výsledcích, metodik sportu jen pro svůj sport."""
    from apps.rules import rights

    own = {"metric": "cmj_height", "op": "<", "value": 25}
    other = {"metric": "grip_max", "op": "<", "value": 20}
    both = {"all": [own, other]}
    eva, jan, ota = lab["eva"], lab["jan"], lab["ota"]
    assert rights.may_edit(eva, own, None) and rights.may_edit(jan, other, None)
    assert not rights.may_edit(eva, other, None) and not rights.may_edit(jan, own, None)
    assert not rights.may_edit(eva, both, None)            # i cizí výsledek v podmínce
    assert rights.may_edit(ota, own, lab["tenis"].pk)
    assert not rights.may_edit(ota, own, None)
    assert not rights.may_edit(ota, own, lab["hokej"].pk)
    assert rights.may_edit(lab["admin"], both, None)
    assert not rights.may_edit(lab["laborant"], own, None)


# --- ukázka zprávy při psaní --------------------------------------------------------------------------

def test_ukazka_pri_psani_nic_neulozi(lab):
    eva, metric, article = _client(lab["eva"]), lab["height"], _article()
    preview = {"nahled": "1"}
    html = eva.post(_url(metric, "popis"), {**preview, "popis": VETA}).content.decode()
    assert VETA in html and "<html" not in html                # jen ukázka, ne celá stránka
    women = eva.get(_url(metric, "srovnani")).context["compare"].literature[0].value
    html = eva.post(_url(metric, "srovnani"), {
        **preview, "srovnani": [women, "vlastni"], **OWN}).content.decode()
    # obě srovnání vedle sebe, u klientky, na kterou platí
    assert "V běžném rozmezí pro ženy 18–30 let (28,2–34,2 cm)." in html
    assert "Podle hodnot naší laboratoře" in html and "smyšlená klientka" in html
    html = eva.post(_url(metric, "zmena"), {**preview, "zmena": "rucne", "mdc": "2,6"}
                    ).content.decode()
    assert "skutečné" in html and "víc než chyba měření 2,6 cm" in html
    html = eva.post(_url(metric, "upozorneni"), {
        **preview, "operator": "<", "prah": "25", "doporuceni": "Odraz."}).content.decode()
    assert "Upozornění: Výška výskoku" in html and "Odraz." in html
    # rozepsaná (neplatná) odpověď ukázku nerozbije
    html = eva.post(_url(metric, "zmena"), {**preview, "zmena": "rucne", "mdc": "2,"}
                    ).content.decode()
    assert "Výška výskoku" in html
    # databáze beze změny
    metric.refresh_from_db()
    article.refresh_from_db()
    assert metric.athlete_text == "" and metric.mdc is None and metric.own_data is None
    assert not Norm.objects.exists() and not Rule.objects.exists()
    assert not ChangeThreshold.objects.exists() and article.nalezy is None
    assert not AuditLog.objects.filter(detail__vysledek="cmj_height").exists()


# --- kdo smí --------------------------------------------------------------------------------------------

def test_rozhoduje_jen_metodik_produktu_a_spravce(lab):
    metric = lab["height"]
    for name in ("jan", "ota", "laborant"):
        client = _client(lab[name])
        page = client.get(_url(metric, "popis"))
        assert page.status_code == 200, name
        html = page.content.decode()
        assert "data-jen-cteni" in html and "Eva Metodička" in html, name
        assert 'name="popis"' not in html, name
        client.post(_url(metric, "popis"), {"akce": "pouzit", "popis": "Podvržené."})
        client.post(_url(metric, "popis"), {"nahled": "1", "popis": "Podvržené."})
        client.post(_url(metric, "upozorneni"), {"akce": "bez"})
        metric.refresh_from_db()
        assert metric.athlete_text == "" and not metric.no_alert, name
    _client(lab["admin"]).post(_url(metric, "popis"), {"akce": "pouzit", "popis": VETA})
    metric.refresh_from_db()
    assert metric.athlete_text == VETA
    # cizí výsledek Eva nenastaví
    assert not thresholds.may_decide(lab["eva"], lab["stisk"])
    _client(lab["eva"]).post(_url(lab["stisk"], "popis", kind="dynamometry"),
                             {"akce": "pouzit", "popis": "Ne."})
    lab["stisk"].refresh_from_db()
    assert lab["stisk"].athlete_text == ""


def test_hodnota_pro_sport_zustava_metodikovi_sportu(lab):
    """Eva nemá v rozsahu omezení sportů; metodik tenisu upřesní hodnotu jen pro tenis."""
    metric = lab["height"]
    assert thresholds.may_decide(lab["ota"], metric, lab["tenis"])
    assert not thresholds.may_decide(lab["ota"], metric)
    assert not thresholds.may_decide(lab["ota"], metric, lab["hokej"])
    norm = norms.propose(metric, user=lab["ota"], organization=lab["org"], sport=lab["tenis"],
                         mean=33.0, sd=4.0, source_citation="Tenisová studie, 2020, vzorek 80")
    norms.activate(norm, user=lab["ota"], reason="tenis")
    # hodnota tenisu je vidět po volbě Pro koho: Tenis, mezi společnými není
    eva = _client(lab["eva"])
    page = eva.get(_url(metric, "srovnani"))
    assert page.context["compare"].literature == []
    assert [s.name for s, _ in page.context["pro_koho"]["sporty"]] == ["Tenis"]
    choice, = eva.get(_url(metric, "srovnani", pro=lab["tenis"].pk)).context["compare"].literature
    assert choice.title == "Tenis: 33 ± 4 cm" and choice.checked and not choice.locked


def test_vnejsi_vchod_nastavi_bez_dat_sportovcu(lab, settings):
    from tests.test_vchody import _client as outer_client
    from tests.test_vchody import outer

    metric = lab["height"]
    with outer(settings):
        client = outer_client(lab["eva"])
        for question in ("", "popis", "srovnani", "zmena", "upozorneni"):
            page = client.get(_url(metric, question))
            assert page.status_code == 200, question
        html = client.get(_url(metric, "srovnani")).content.decode()
        assert "kolik jich je, uvidíte v laboratoři" in html
        client.post(_url(metric, "popis"), {"akce": "pouzit", "popis": VETA})
        assert client.post(_url(metric, "srovnani"), {
            "nahled": "1", "srovnani": ["nasi", "vlastni"], **OWN}).status_code == 200
        # celá cesta až k hotovému výsledku a produktu
        for question, data in (
                ("srovnani", {"srovnani": ["nasi", "vlastni"], **OWN}),
                ("zmena", {"zmena": "rucne", "mdc": "2,6"}),
                ("upozorneni", {"operator": "<", "prah": "25", "doporuceni": "Odraz."})):
            page = client.post(_url(metric, question), {"akce": "pouzit", **data}, follow=True)
            assert page.status_code == 200, question
            assert "data-jen-v-laboratori" not in page.content.decode(), question
        product = reverse("product_detail", args=["force_plate"])
        for url in (reverse("products"), *(f"{product}?krok={n}" for n in (1, 2, 3))):
            assert client.get(url).status_code == 200, url
    assert set(_state(lab)) == {"popis", "srovnani", "zmena", "upozorneni"}
    assert all(_state(lab).values())
    metric.refresh_from_db()
    assert metric.athlete_text == VETA
