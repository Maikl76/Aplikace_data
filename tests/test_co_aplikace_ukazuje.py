"""
Co aplikace ukazuje (Nastavení → Pracoviště a týmy; apps/core/modules.py) a sbalené postupy:

- postup (kroky průvodce) je na stránce jeden řádek – název, kolik je hotovo, další krok;
  karty se ukážou po rozkliknutí;
- Sporty a balíčky, Nároky sportu, MDC a Hodnocení sportu se používají u všech, jen u vybraných
  sportů (MDC i produktů), nebo vůbec; nepoužívaná část zmizí ze záložek Metodiky, z postupů,
  z Kdo za co odpovídá, z asistentky a z nápovědy, její stránky se neotevřou a zprávy ji
  nepoužijí (bez MDC jen o kolik se hodnota změnila); u nevybraného sportu platí totéž;
- data zůstanou a po zapnutí je vše zpátky; výběr se přenáší s nastavením.
"""


import pytest
from django.urls import reverse

from apps.assistant import targets, tours
from apps.catalog import responsibility, thresholds, transfer
from apps.core import modules
from apps.core.models import AuditLog
from apps.reports import facts, narrative, results
from tests.test_odpovednosti import _client, lab  # noqa: F401  (fixtura)


@pytest.fixture(autouse=True)
def _fresh():
    modules.forget()
    yield
    modules.forget()


def _off(org, *keys):
    for key in keys:
        setattr(org, modules.BY_KEY[key].field, False)
    org.save()


# --- sbalený postup --------------------------------------------------------------------------

def test_postup_je_jeden_radek_a_karty_po_rozkliknuti(lab):  # noqa: F811
    html = _client(lab["admin"]).get(reverse("dashboard")).content.decode()
    assert '<details class="card px-4 py-3 mb-5 postup" id="pruvodce"' in html
    assert 'data-asist-postup="Dnes"' in html
    assert " hotovo" in html and "· další krok:" in html
    assert "<details open" not in html.split('id="pruvodce"')[0][-200:]
    # karty jsou v rozbalovací části (asistentka je umí ukázat – sbalené rozbalí)
    assert html.index('id="pruvodce"') < html.index("data-asist-krok")


# --- nastavení -------------------------------------------------------------------------------

def test_spravce_vypne_casti(lab):  # noqa: F811
    org, client = lab["org"], _client(lab["admin"])
    url = reverse("workplace_org")
    html = client.get(url).content.decode()
    assert 'id="moduly"' in html and html.count('name="hodnoceni"') == 3      # tři možnosti
    assert all(f'name="{m.key}" value="vse" checked' in html for m in modules.MODULES)

    # jedno tlačítko uloží celou stránku
    name = org.name
    response = client.post(url, {"nazev": name, "prepinace": "1", "auto_draft": "on", "mdc": "vse",
                                 "sporty": "vse", "naroky": "ne", "hodnoceni": "ne"}, follow=True)
    assert response.redirect_chain == [(url, 302)]
    org.refresh_from_db()
    assert org.name == name and org.auto_draft
    assert (org.show_sport_chain, org.show_mdc, org.show_demands, org.show_sports) == (
        False, True, False, True)
    log = AuditLog.objects.filter(action=AuditLog.Action.UPDATE).latest("pk")
    assert log.detail == {"nastaveni": "pracoviste", "Hodnocení_sportu": "nepoužívá se",
                          "Nároky_sportu": "nepoužívá se"}
    # starší otevřená stránka (bez přepínačů, nebo ještě se zaškrtávátky) nic nevypne
    client.post(url, {"nazev": name})
    client.post(url, {"nazev": name, "prepinace": "1", "auto_draft": "on", "sporty": "on"})
    # metodik pracoviště nenastavuje
    assert _client(lab["eva"]).post(url, {"prepinace": "1"}).status_code == 403
    org.refresh_from_db()
    assert org.show_mdc and org.auto_draft


def test_vypnute_zalozky_a_stranky(lab):  # noqa: F811
    _off(lab["org"], "hodnoceni", "mdc", "naroky", "sporty")
    client = _client(lab["admin"])
    html = client.get(reverse("method_settings")).content.decode()
    for name in ("sport_chain", "mdc_settings", "sport_demands"):
        assert f'href="{reverse(name)}"' not in html, name
    assert f'href="{reverse("norms_settings")}"' in html          # ostatní stránky zůstaly
    assert "Sporty a jejich testy" not in html and f'href="{reverse("sport_list")}"' in html
    for name in ("sport_chain", "mdc_settings", "sport_demands"):
        response = client.get(reverse(name))
        assert response.status_code == 404 and b"data-vypnuta-cast" in response.content
    assert "MDC a SWC (vypnuto)" in client.get(reverse("mdc_settings")).content.decode()
    # seznam sportů zůstává (sport klienta určuje normy), baterie ne
    html = client.get(reverse("sport_list")).content.decode()
    assert "data-bez-bateri" in html and "zamereni-tenis" in html
    assert "Založit balíček" not in html and "balíček se nepoužívá" not in html
    battery = lab["tenis"].batteries.first()
    assert client.post(reverse("battery_interval", args=[battery.pk])).status_code == 404
    # po zapnutí je vše zpátky
    for key in ("hodnoceni", "mdc", "naroky", "sporty"):
        setattr(lab["org"], modules.BY_KEY[key].field, True)
    lab["org"].save()
    assert client.get(reverse("mdc_settings")).status_code == 200
    html = client.get(reverse("method_settings")).content.decode()
    assert all(f'href="{reverse(name)}"' in html for name in (
        "sport_chain", "mdc_settings", "sport_demands", "sport_list"))


def test_dalsi_krok_a_kdo_za_co_bez_vypnutych_casti(lab):  # noqa: F811
    from apps.catalog import answers

    eva = lab["eva"]
    assert [q.key for q in answers.questions(lab["org"])] == ["popis", "srovnani", "zmena",
                                                              "upozorneni"]
    force = next(r for r in responsibility.kind_rows(eva) if r.key == "force_plate")
    assert force.cells["total"] == 4
    # bez MDC se na skutečnou změnu neptá – zpráva má u výsledku tři věty
    _off(lab["org"], "mdc", "naroky")
    assert [q.key for q in answers.questions(lab["org"])] == ["popis", "srovnani", "upozorneni"]
    force = next(r for r in responsibility.kind_rows(eva) if r.key == "force_plate")
    assert force.cells["total"] == 3
    assert not any("rozhoduje" in g.text or "změna skutečná" in g.text
                   for r in responsibility.sport_rows(eva) for g in r.gaps)
    # bez Zaměření a baterie nejsou řádky sportů ani krok Sporty
    _off(lab["org"], "sporty")
    assert responsibility.sport_step(eva) is None and responsibility.sport_rows(eva) == []
    html = _client(lab["admin"]).get(reverse("responsibilities")).content.decode()
    assert 'data-odpovednost="sporty"' not in html


def test_asistentka_a_napoveda_bez_vypnutych_casti(lab):  # noqa: F811
    admin = lab["admin"]
    assert "mdc" in targets.for_user(admin) and "naroky" in targets.for_user(admin)
    # krok průvodce na stránku vypnuté části se vynechá
    tour = tours.Tour("zkouska", "Zkouška", lambda u: True, "", (
        tours.Step("Produkty", "", "products", "main"), tours.Step("MDC", "", "mdc_settings", "main")))
    assert [s.title for s in tours.steps_of(tour, admin)] == ["Produkty", "MDC"]
    _off(lab["org"], "mdc", "naroky", "hodnoceni", "sporty")
    allowed = targets.for_user(admin)
    assert not {"mdc", "naroky", "hodnoceni"} & set(allowed)
    assert [s.title for s in tours.steps_of(tour, admin)] == ["Produkty"]
    html = _client(admin).get(reverse("about")).content.decode()
    for anchor in ("naroky", "hodnoceni", "baterie"):
        assert f'id="{anchor}"' not in html and f'href="#{anchor}"' not in html
    assert "Jak nastavím MDC a SWC?" not in html and "Jak přidám normu?" in html


# --- jen u vybraných sportů ------------------------------------------------------------------

def _only(org, key, *codes):
    setattr(org, modules.BY_KEY[key].only, {"sporty": list(codes)})
    org.save()


def _klient(org, code, sport):
    from apps.subjects.models import Subject

    return Subject.objects.create(organization=org, code=code, sport=sport)


def test_vyber_sportu_v_nastaveni(lab):  # noqa: F811
    """U všech, jen u vybraných, nebo nikde; prázdný výběr nic nezmění, vypnutí ho nezahodí."""
    org, client, url = lab["org"], _client(lab["admin"]), reverse("workplace_org")

    def save(**values):
        page = client.post(url, {"nazev": org.name, "prepinace": "1", "auto_draft": "on", **values},
                           follow=True).content.decode()
        org.refresh_from_db()
        return page

    chosen = {"sporty": ["hokej", "tenis"]}
    html = save(naroky="vybrane", naroky_sporty=["tenis", "neznamy", "hokej"])
    assert org.show_demands and org.demands_only == chosen
    assert AuditLog.objects.latest("pk").detail["Nároky_sportu"] == "jen Hokej, Tenis"
    assert 'name="naroky" value="vybrane" checked' in html
    assert 'name="naroky_sporty" value="tenis" checked' in html
    assert 'name="naroky_sporty" value="golf">' in html
    assert org.sports_only == org.sport_chain_only == org.mdc_only == {}      # ostatní beze změny
    # produkty jdou vybrat jen u MDC a SWC (patří k výsledku), ostatní části patří ke sportu
    assert 'name="mdc_produkty"' in html and "_produkty" not in html.replace("mdc_produkty", "")

    count = AuditLog.objects.count()
    assert "Nároky sportu: nevybrali jste žádný sport" in save(naroky="vybrane")
    assert org.show_demands and org.demands_only == chosen and AuditLog.objects.count() == count
    save(naroky="ne")
    assert not org.show_demands and org.demands_only == chosen                # počká na zapnutí
    assert not modules.used("naroky", lab["tenis"], org)
    save(naroky="vse")
    assert org.show_demands and org.demands_only == {}


def test_naroky_jen_u_vybraneho_sportu(lab):  # noqa: F811
    from datetime import date

    from apps.catalog import chain
    from apps.catalog.models import Ability, DemandIndicator, SportDemand
    from apps.measurements.models import TestSession
    from apps.reports import prompts, sport_profile

    org, admin, client = lab["org"], lab["admin"], _client(lab["admin"])
    ability = Ability.objects.create(code="stisk", name="Síla stisku")
    days = {}
    for code in ("tenis", "hokej"):
        demand = SportDemand.objects.create(sport=lab[code], ability=ability, importance=3,
                                            status=SportDemand.Status.ACTIVE)
        DemandIndicator.objects.create(demand=demand, metric=lab["grip_m"])
        days[code] = TestSession.objects.create(
            organization=org, date=date(2026, 12, 1),
            subject=_klient(org, f"FTVS-{code}", lab[code]))
    assert all(sport_profile.build(d) and prompts.has_profile(d) for d in days.values())
    _only(org, "naroky", "tenis")
    assert sport_profile.build(days["tenis"]) and prompts.has_profile(days["tenis"])
    assert sport_profile.build(days["hokej"]) is None and not prompts.has_profile(days["hokej"])

    # stránka nabízí jen vybrané sporty, pro jiný nic neukáže ani neuloží
    url = reverse("sport_demands")
    html = client.get(f"{url}?pro={lab['hokej'].pk}").content.decode()
    assert "data-nepouziva-se" in html and "Tenis</a>" in html and "Hokej" not in html
    client.post(url, {"pro": lab["hokej"].pk, "akce": "pridat", "ability": ability.pk})
    client.post(url, {"pro": lab["hokej"].pk, "akce": "vyradit",
                      "narok": lab["hokej"].demands.get().pk})
    assert lab["hokej"].demands.get().status == SportDemand.Status.ACTIVE
    # Hodnocení se u hokeje na nároky neptá a Kdo za co odpovídá je nevyčítá
    SportDemand.objects.all().delete()
    data = chain.build(lab["hokej"], admin)
    assert data["next"]["step"] != "naroky" and not data["summary"]["demands_used"]
    assert chain.build(lab["tenis"], admin)["next"]["step"] == "naroky"
    keys = [q["key"] for q in client.get(
        reverse("sport_chain") + f"?pro={lab['hokej'].pk}").context["questions"]]
    assert keys == ["postaveni", "zmena", "pravidla"]
    asked = {r.title for r in responsibility.sport_rows(admin)
             if any("co ve sportu rozhoduje" in g.text for g in r.gaps)}
    assert asked == {"Tenis"}


def test_balicky_jen_u_vybraneho_sportu(lab):  # noqa: F811
    from datetime import date

    from apps.catalog.models import TestBattery
    from apps.measurements import selection
    from apps.measurements.models import TestSession
    from apps.measurements.steps import session_steps
    from apps.subjects import retest

    org, admin, client = lab["org"], lab["admin"], _client(lab["admin"])
    TestBattery.objects.update(retest_weeks=12)
    tenista, hokejista = (_klient(org, f"FTVS-{code}", lab[code]) for code in ("tenis", "hokej"))

    def offer(subject):
        found = selection.Offer(admin, sport=subject.sport)
        choice = found.for_subject(subject)
        return [b.sport.code for b in choice.packages], found.rows(choice)

    def first_step(subject):
        day = TestSession.objects.create(organization=org, subject=subject, date=date(2026, 12, 1))
        return session_steps(day, [], [], [])[0]["title"]

    assert offer(hokejista)[0] == ["hokej"] and retest.plan_for(hokejista).weeks == 12
    _only(org, "sporty", "tenis")
    # předvybere se jen tenistovi; balíček hokeje se nenabízí nikomu
    picked, rows = offer(tenista)
    assert picked == ["tenis"] and not rows["packages_off"]
    picked, rows = offer(hokejista)
    assert picked == [] and rows["packages_off"]
    assert [r["label"] for r in rows["packages"]] == ["Tenis"]
    html = client.get(f"/mereni/novy/?klient={hokejista.pk}").content.decode()
    assert "zatím balíček nemá" not in html
    assert (first_step(tenista), first_step(hokejista)) == ("Testy podle balíčku", "Testy")
    # z balíčku, který se nepoužívá, neběží ani termín dalšího měření
    assert retest.plan_for(tenista).weeks == 12 and retest.plan_for(hokejista).weeks is None
    assert "nastavte klientovi vlastní interval" in retest.plan_for(hokejista).text()
    assert "podle balíčku pro sport" not in client.get(
        reverse("subject_detail", args=[hokejista.pk])).content.decode()

    # seznam sportů: u hokeje je řečeno, že se balíček nepoužívá, a nejde upravovat
    html = client.get(reverse("sport_list")).content.decode()
    hokej = html.split('id="zamereni-hokej"')[1].split('id="zamereni-')[0]
    assert "data-balicek-se-nepouziva" in hokej and "Přidat test…" not in hokej
    assert "Přidat test…" in html.split('id="zamereni-tenis"')[1]
    # úprava testu balíček hokeje neukazuje a uložením z něj test nezmizí
    battery = lab["hokej"].batteries.get()
    url, tests = reverse("test_edit", args=[lab["grip"].pk]), [lab["grip"]]
    form = client.get(url)
    assert [b.sport for b in form.context["batteries"]] == [lab["tenis"]]
    client.post(url, {"name": "Stisk", "active": "on", "trials": "3", "radek": ["0"],
                      "m0_metric": str(lab["grip_m"].pk), "m0_primary": "on", "m0_sides": ["B"]})
    lab["grip"].refresh_from_db()
    assert lab["grip"].name == "Stisk" and battery.protocols() == tests
    assert lab["grip"] not in lab["tenis"].batteries.get().protocols()        # odškrtnutý ano
    html = client.get(reverse("test_list")).content.decode()
    assert "Hokej" not in html.split("<tbody>")[1]
    gaps = {r.title: " ".join(g.text for g in r.gaps) for r in responsibility.sport_rows(admin)}
    assert "balíčku" not in gaps["Golf"]
    _only(org, "sporty", "golf")
    gaps = {r.title: " ".join(g.text for g in r.gaps) for r in responsibility.sport_rows(admin)}
    assert "Bez balíčku pro sport" in gaps["Golf"]


def test_hodnoceni_jen_u_vybraneho_sportu(lab):  # noqa: F811
    org, client, url = lab["org"], _client(lab["admin"]), reverse("sport_chain")
    _only(org, "hodnoceni", "tenis")
    page = client.get(f"{url}?pro={lab['hokej'].pk}")
    assert page.context["sport"] == lab["tenis"] and page.context["sports"] == [lab["tenis"]]
    assert "data-nepouziva-se" in page.content.decode()
    assert client.post(reverse("sport_chain_fill"), {"pro": lab["hokej"].pk}).url == url
    # Kdo za co odpovídá vede u hokeje na normy
    links = {r.title: r.url.partition("?")[0] for r in responsibility.sport_rows(lab["admin"])}
    assert links["Tenis"] == url and links["Hokej"] == reverse("norms_settings")


def test_smazany_sport_zmizi_z_vyberu(lab):  # noqa: F811
    org, golf = lab["org"], lab["golf"]
    org.demands_only = org.mdc_only = {"sporty": ["golf", "tenis"], "produkty": ["field"]}
    org.sports_only = {"sporty": ["golf"]}
    org.save()
    _client(lab["admin"]).post(reverse("sport_delete", args=[golf.pk]))
    org.refresh_from_db()
    assert not type(golf).objects.filter(pk=golf.pk).exists()
    assert org.demands_only == org.mdc_only == {"sporty": ["tenis"], "produkty": ["field"]}
    # balíčky byly jen u něj: vypnou se, ostatním sportům se samy nezapnou
    assert org.sports_only == {} and not modules.used("sporty", lab["hokej"], org)


# --- zprávy a výpočty ------------------------------------------------------------------------

def test_bez_mdc_jen_o_kolik(lab):  # noqa: F811
    metric = lab["grip_m"]                     # MDC 2,0
    assert results.change_verdict(metric, 3.0) == ("zlepšení", "better")
    assert results.change_verdict(metric, 1.0)[1] == "noise"
    _off(lab["org"], "mdc")
    assert results.change_verdict(metric, 3.0) == ("vyšší", "plain")
    assert results.change_verdict(metric, -1.0) == ("nižší", "plain")
    assert results.change_verdict(metric, 0.0) == ("beze změny", "noise")
    assert thresholds.resolve(metric) is None and thresholds.metric_mdc(metric) is None
    assert thresholds.ThresholdIndex().mdc(metric) is thresholds.OFF
    text = facts._assessment(metric, 3.0)
    assert text == facts.PLAIN_CHANGE and "chyb" not in text.replace("chybu měření nepoužívá", "")
    lines = narrative.changes([{"metrika": "Stisk", "upresneni": "", "jednotka": "kg",
                                "hodnota": 40, "predchozi_hodnota": 37, "zmena": 3,
                                "zmena_posouzeni": text}])
    assert lines == ["Změna proti minulému měření: stisk +3 kg."]
    # data zůstala
    metric.refresh_from_db()
    assert metric.mdc == 2.0


def test_mdc_jen_pro_vybrane_sporty_a_produkty(lab):  # noqa: F811
    """Vybraný sport (všechny výsledky jeho klientů) a produkt (u všech); jinde jako vypnuté."""
    from datetime import date

    from apps.catalog import answers, chain, result_preview
    from apps.catalog.models import MetricDef
    from apps.reports import svg
    from apps.subjects.goals import Progress
    from apps.subjects.models import Goal, Subject

    org, grip, client = lab["org"], lab["grip_m"], _client(lab["admin"])
    sprint = MetricDef.objects.get(protocol_metrics__protocol__products__code="field", mdc=0.05)
    tenista, hokejista = (
        Subject.objects.create(organization=org, code=code, sport=sport)
        for code, sport in (("FTVS-0101", lab["tenis"]), ("FTVS-0102", lab["hokej"])))
    url, post = reverse("workplace_org"), {"nazev": org.name, "prepinace": "1", "auto_draft": "on",
                                           "mdc": "vybrane"}

    def judged(metric, subject):
        return results.change_verdict(metric, 5.0, thresholds.ThresholdIndex().mdc(metric, subject))

    # nic nevybráno = všude; jen tenis = u hokejisty jen „vyšší“
    assert judged(grip, hokejista)[1] == "better"
    client.post(url, {**post, "mdc_sporty": ["tenis", "neznamy"]})
    org.refresh_from_db()
    assert org.mdc_only == {"sporty": ["tenis"], "produkty": []}
    assert AuditLog.objects.latest("pk").detail["MDC_a_SWC"] == "jen Tenis"
    assert judged(grip, tenista)[1] == "better" and judged(grip, hokejista) == ("vyšší", "plain")
    assert "používají jen pro: <strong>Tenis</strong>" in client.get(
        reverse("mdc_settings")).content.decode()
    # ukázka zprávy u výsledku je klient vybraného sportu, jinak by na změnu neodpověděla
    change = next(x for x in result_preview.build(grip, lab["admin"])["lines"] if x["key"] == "zmena")
    assert "skutečné" in change["texts"][0]
    off = thresholds.ThresholdIndex().mdc(grip, hokejista)
    assert facts._assessment(grip, 5.0, off) == facts.PLAIN_CHANGE
    points = [(date(2026, 1, 1), 40.0), (date(2026, 6, 1), 45.0)]
    assert svg.trend_caption(grip, points, off).startswith("změna +5")
    assert svg.trend_caption(grip, points).startswith("zlepšení o 5")
    goal = Goal(subject=hokejista, metric=grip, target_value=46.0)
    assert Progress(goal, points).verdict() == "zbývá"
    goal.subject = tenista
    assert "chyba měření" in Progress(goal, points).verdict()
    # Hodnocení sportu hokeji chybějící MDC nevyčítá, u tenisu se na změnu ptá dál
    assert chain.build(lab["hokej"], lab["admin"])["summary"]["change_asked"] == 0
    assert chain.build(lab["tenis"], lab["admin"])["summary"]["change_asked"] > 0

    # produkt k tomu: jeho výsledky u všech klientů
    client.post(url, {**post, "mdc_sporty": "tenis", "mdc_produkty": "field"})
    assert judged(sprint, hokejista)[1] == "better" and judged(grip, hokejista)[1] == "plain"
    # jen produkt: u výsledku mimo něj se metodika na změnu neptá
    client.post(url, {**post, "mdc_produkty": "field"})
    assert "zmena" in [q.key for q in answers.questions(org, sprint)]
    assert "zmena" not in [q.key for q in answers.questions(org, grip)]
    assert judged(grip, tenista)[1] == "plain"

    # smazaný sport ani cizí tvar ze souboru nesmí MDC potichu vypnout všude
    for only in ({"sporty": ["uz-neni"], "produkty": []}, {"sporty": "tenis"}, ["tenis"]):
        org.mdc_only = only
        org.save()
        assert judged(grip, hokejista)[1] == "better", only


def test_bez_naroku_zprava_bez_casti_pro_sport(lab):  # noqa: F811
    from datetime import date

    from apps.measurements.models import TestSession
    from apps.reports import sport_profile
    from apps.subjects.models import Subject

    subject = Subject.objects.create(organization=lab["org"], code="FTVS-0009",
                                     sport=lab["tenis"])
    session = TestSession.objects.create(organization=lab["org"], subject=subject,
                                         date=date(2026, 12, 1))
    _off(lab["org"], "naroky")
    assert sport_profile.build(session) is None


def test_instalace_bez_uctu_a_prenos(lab):  # noqa: F811
    assert modules.enabled("mdc")
    _off(lab["org"], "mdc")
    assert not modules.enabled("mdc")              # výpočty bez účtu (jediné pracoviště)
    data = transfer.export_catalog()
    item = next(i for i in data["pracoviste"] if i["organizace"] == "ftvs")
    assert item["show_mdc"] is False and item["show_sports"] is True and item["mdc_only"] == {}
    item["mdc_only"] = {"sporty": ["tenis"], "produkty": []}
    item["demands_only"] = {"sporty": ["tenis"]}
    lab["org"].show_mdc = True
    lab["org"].save()
    transfer.import_catalog(data, default_org=lab["org"])
    lab["org"].refresh_from_db()
    assert lab["org"].show_mdc is False and lab["org"].mdc_only["sporty"] == ["tenis"]
    assert lab["org"].demands_only == {"sporty": ["tenis"]} and lab["org"].sports_only == {}
