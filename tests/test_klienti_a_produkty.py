"""
Klient nemusí mít sport: přijít může na produkt (apps/subjects/products.py, docs/produkty.md).

- karta klienta nese produkty; vybere je, kdo klienta zakládá, a co se měří, doplní se samo;
- kolegovi jde vybrat klienty i podle produktu a výběry se sčítají (apps/core/access.py);
- kdo vidí jen některé klienty, si nového nebo upraveného klienta uložením sám neztratí;
- smazaný produkt nikomu neotevře ostatní klienty.
"""

import importlib
from datetime import date

import pytest
from django.urls import reverse

from apps.catalog.models import Protocol, TestBattery, TestKind
from apps.core import access, attention
from apps.core.models import AuditLog, Role, User
from apps.measurements import planning, selection
from apps.measurements.models import ProtocolRun, TestSession
from apps.reports import waiting
from apps.subjects import products, services
from apps.subjects.models import Sport, Subject, SubjectIdentity, Team
from tests.test_novy_sportovec import form as subject_form
from tests.test_pristupy import _client, _user, lab  # noqa: F401  (fixtura)
from tests.test_vchody import outer


def _kind(code: str) -> TestKind:
    return TestKind.objects.get(code=code)


def _on_card(subject) -> set[str]:
    return set(subject.products.values_list("code", flat=True))


def form(sport=None, **extra) -> dict:
    """Formulář klienta; bez sportu, když se žádný nedá."""
    data = subject_form(sport or Sport(), **extra)
    return data if sport is not None else {**data, "sport": ""}


def _sees(user) -> set:
    return set(Subject.objects.for_user(User.objects.get(pk=user.pk)))


@pytest.fixture
def studio(lab):  # noqa: F811
    """K Floře (florbal) a Haně (hokej) přišel Zdeněk jen na spiroergometrii, sport nemá."""
    spiro, force = _kind("spiro"), _kind("force_plate")
    zdenek = Subject.objects.create(organization=lab["org"], code="FTVS-0009", sex="M")
    identity = SubjectIdentity(subject=zdenek)
    identity.set_names("Zdeněk", "Beze Sportu")
    identity.save()
    zdenek.products.set([spiro])
    return {**lab, "spiro": spiro, "force": force, "zdenek": zdenek}


# --- kdo klienta vidí ------------------------------------------------------------------------------

def test_kolega_vidi_klienty_produktu_i_bez_sportu(studio):
    zdenek, flora, hana = studio["zdenek"], studio["FTVS-0001"], studio["FTVS-0002"]
    laborant = _user(studio["org"], Role.LAB, "laborant", all_sports=False, configured=True)
    laborant.access.sports.set([studio["florbal"]])
    assert _sees(laborant) == {flora}                       # podle sportu ho neuvidí nikdo
    laborant.access.client_products.set([studio["spiro"]])
    assert _sees(laborant) == {flora, zdenek}               # sport a produkt se sčítají
    # klient hokeje se stejným produktem taky, celý i s ostatními daty
    hana.products.add(studio["spiro"], studio["force"])
    laborant = User.objects.get(pk=laborant.pk)
    assert _sees(laborant) == {flora, zdenek, hana}
    assert set(TestSession.objects.for_user(laborant)) >= set(hana.sessions.all())
    assert access.sees_subject(laborant, hana) and access.sees_subject(laborant, zdenek)
    assert access.scope_text(laborant) == "Florbal, produkt Spiroergometrie"
    assert access.line(laborant) == "Laborant · florbal, produkt Spiroergometrie, se jmény"
    # klient se dvěma vybranými produkty není v seznamu dvakrát
    laborant.access.client_products.add(studio["force"])
    laborant = User.objects.get(pk=laborant.pk)
    assert Subject.objects.for_user(laborant).count() == 3
    page = _client(laborant).get(reverse("subject_list"))
    assert len(page.context["subjects"]) == 3
    # cizí klient zůstává zavřený
    hana.products.clear()
    assert _client(laborant).get(reverse("subject_detail", args=[hana.pk])).status_code == 404
    # sport klienta tím nedostává: normy a pravidla hokeje nenastavuje
    assert not access.sport_allowed(laborant, studio["hokej"].pk)


def test_stranka_kolegy_vybira_podle_produktu(studio):
    client = _client(studio["admin"])
    data = {"first_name": "Petr", "last_name": "Spirový", "role": Role.LAB, "pro_roli": Role.LAB,
            "klienti": "vybrane", "klienti_produktu": [studio["spiro"].pk], "names": "on",
            "measure": "on"}
    html = client.get(reverse("colleague_new")).content.decode()
    assert "Podle produktu, i když sport nemají" in html and "Podle sportu" in html
    html = client.post(reverse("colleague_new"), {**data, "nahled": "1"}).content.decode()
    assert "1 klient, produkt Spiroergometrie" in html
    client.post(reverse("colleague_new"), data)
    petr = User.objects.get(last_name="Spirový")
    assert _sees(petr) == {studio["zdenek"]} and not petr.access.all_sports
    assert petr.access.families == []                       # za produkt neodpovídá, jen ho vidí
    html = client.get(reverse("colleague", args=[petr.pk])).content.decode()
    assert f'name="klienti_produktu" value="{studio["spiro"].pk}" checked' in html
    log = AuditLog.objects.filter(detail__nastaveni="pristup").latest("pk")
    assert log.detail["klienti_produktu"] == ["Spiroergometrie"]
    client.post(reverse("colleague", args=[petr.pk]), {**data, "klienti": "vse"})
    petr = User.objects.get(pk=petr.pk)
    assert petr.access.all_sports and not petr.access.client_products.exists()
    history = " ".join(h["co"] for h in access.history(petr))
    assert "Klienti produktů: —" in history


def test_pracoviste_bez_sportu_jde_vybirat_podle_produktu(studio):
    Subject.objects.update(sport=None)
    Sport.objects.all().delete()
    html = _client(studio["admin"]).get(reverse("colleague_new")).content.decode()
    assert "Jen vybrané" in html and "Podle sportu" not in html and "Podle produktu" in html


def test_modul_se_vybira_se_svym_produktem(studio):
    """Laktát k zátěžovému testu: v nabídce klientů je jen produkt, na kartě se doplní sám."""
    laktat = TestKind.objects.create(code="laktat", name="Laktát", parent=studio["spiro"])
    laktat.protocols.add(Protocol.objects.get(code="spiro_ramp"))
    client = _client(studio["admin"])
    page = client.get(reverse("colleague_new")).content.decode()
    offered = page.split('aria-labelledby="podle-produktu"')[1].split("</div>")[0]
    assert "Spiroergometrie" in offered and "Laktát" not in offered
    client.post(reverse("subject_new"), form(studio["florbal"], products=[laktat.pk]))
    assert _on_card(Subject.objects.latest("pk")) == {"laktat", "spiro"}


# --- nový a upravený klient -------------------------------------------------------------------------

def test_novy_klient_na_produkt_a_prvni_den(studio):
    client = _client(studio["admin"])
    html = client.get(reverse("subject_new")).content.decode()
    assert "Na co klient přichází." in html and "Spiroergometrie" in html
    assert "Jiné</label>" not in html                       # produkt bez testů není na co přijít
    response = client.post(reverse("subject_new"), form(
        last_name="Nováčková", products=[studio["spiro"].pk]))
    subject = Subject.objects.latest("pk")
    assert response.url == reverse("subject_detail", args=[subject.pk])
    assert subject.sport is None and _on_card(subject) == {"spiro"}
    assert "Spiroergometrie" in client.get(response.url).content.decode()
    # první testovací den ho má předvybraný, i z QR kódu
    page = client.get(reverse("session_create") + f"?klient={subject.pk}")
    setup = page.context["setup"]
    assert setup["co"] == selection.PRODUCT and [k.code for k in setup["kinds"]] == ["spiro"]
    client.post(reverse("subject_today", args=[subject.pk]))
    day = subject.sessions.get()
    assert set(day.products.all()) == {studio["spiro"]} and day.protocol_runs.exists()
    # úprava údajů produkt nesmaže a jde ho odebrat
    html = client.get(reverse("subject_edit", args=[subject.pk])).content.decode()
    assert f'value="{studio["spiro"].pk}"' in html and "checked" in html
    client.post(reverse("subject_edit", args=[subject.pk]), form(products=[]))
    assert _on_card(subject) == set()


def test_klient_jen_na_produkt_neni_neuplny(studio):
    """Karta, výběr klienta ani testovací den po něm sport nechtějí a poznají ho podle produktu."""
    client, zdenek = _client(studio["admin"]), studio["zdenek"]
    page = client.get(reverse("subject_detail", args=[zdenek.pk]))
    step = {s["title"]: s for s in page.context["steps"]}["Údaje a souhlasy"]
    assert "sport" not in step["text"] and "datum narození" in step["text"]
    html = page.content.decode()
    assert "bez sportu" not in html and ">Spiroergometrie</span>" in html
    page = client.get(reverse("session_create") + f"?klient={zdenek.pk}")
    html = page.content.decode()
    assert "Klient nemá zadaný sport" not in html and "bez sportu" not in html
    option = next(o for o in page.context["subject_options"] if o["id"] == zdenek.pk)
    assert option["kde"] == "Spiroergometrie"
    found = client.get(reverse("subject_search") + "?q=FTVS-0009").content.decode()
    assert "Spiroergometrie" in found
    # kdo nemá sport ani produkt, tomu to karta připomene
    zdenek.products.clear()
    page = client.get(reverse("subject_detail", args=[zdenek.pk]))
    step = {s["title"]: s for s in page.context["steps"]}["Údaje a souhlasy"]
    assert "sport nebo produkt" in step["text"] and "bez sportu" in page.content.decode()


def test_kdo_vidi_jen_nektere_klienty_noveho_neztrati(studio):
    """Dřív laborant jen s florbalem založil klienta bez sportu – a hned ho neviděl."""
    laborant = _user(studio["org"], Role.LAB, "laborant", all_sports=False, configured=True)
    laborant.access.sports.set([studio["florbal"], studio["hokej"]])
    client = _client(laborant)
    before = Subject.objects.count()
    html = client.post(reverse("subject_new"), form()).content.decode()
    assert "Takového klienta byste pak neviděli." in html and Subject.objects.count() == before
    response = client.post(reverse("subject_new"), form(studio["florbal"]))
    novy = Subject.objects.latest("pk")
    assert response.status_code == 302 and client.get(response.url).status_code == 200
    # ani úpravou: sport mu odebrat nejde
    html = client.post(reverse("subject_edit", args=[novy.pk]), form()).content.decode()
    novy.refresh_from_db()
    assert "Takového klienta byste pak neviděli." in html and novy.sport == studio["florbal"]
    # správce, který vidí všechny, bez sportu zakládat smí
    assert _client(studio["admin"]).post(reverse("subject_new"), form(
        last_name="Jiná")).status_code == 302


def test_kdo_vidi_podle_produktu_nesmaze_klientovi_sport(studio):
    """Klient produktu může mít sport, který účet nemá ve výběru – úprava ho musí nechat."""
    hana = studio["FTVS-0002"]
    hana.products.add(studio["spiro"])
    tym = Team.objects.create(organization=studio["org"], name="Junioři", sport=studio["hokej"])
    Subject.objects.filter(pk=hana.pk).update(team=tym)
    laborant = _user(studio["org"], Role.LAB, "laborant", all_sports=False, configured=True)
    laborant.access.client_products.set([studio["spiro"]])
    client = _client(laborant)
    # nový klient má jediný možný produkt předvybraný
    html = client.get(reverse("subject_new")).content.decode()
    offered = html.split("data-produkty-klienta")[1].split("</fieldset>")[0]
    assert offered.count("checked") == 1 and "checked" in offered.split(
        f'value="{studio["spiro"].pk}"')[1].split(">")[0]
    page = client.get(reverse("subject_edit", args=[hana.pk]))
    assert page.status_code == 200
    initial = page.context["form"].initial
    client.post(reverse("subject_edit", args=[hana.pk]), form(
        studio["hokej"], first_name="Hana", last_name="Testová", team=tym.pk, category="juniorky",
        products=initial["products"]))
    hana.refresh_from_db()
    assert (hana.sport, hana.team, hana.category) == (studio["hokej"], tym, "juniorky")
    # tým bez sportu: sport se doplní podle týmu
    client.post(reverse("subject_edit", args=[hana.pk]), form(
        first_name="Hana", last_name="Testová", team=tym.pk, products=initial["products"]))
    hana.refresh_from_db()
    assert hana.team == tym and hana.sport == studio["hokej"]


# --- co se měří, patří na kartu ------------------------------------------------------------------

def test_mereni_doplni_produkty_na_kartu(studio):
    flora, client = studio["FTVS-0001"], _client(studio["admin"])
    assert _on_card(flora) == set()
    cmj, ramp = Protocol.objects.get(code="cmj"), Protocol.objects.get(code="spiro_ramp")
    client.post(reverse("session_create"), {
        "subject": flora.pk, "date": "2026-10-01", "co": "produkt", "produkty_vybrano": "1",
        "produkty": ["spiro"], "protocols": [ramp.pk]})
    assert _on_card(flora) == {"spiro"}
    # den bez produktu (sada testů): produkt, do kterého test patří
    client.post(reverse("session_create"), {
        "subject": flora.pk, "date": "2026-10-02", "co": "sada", "sada": "rucne",
        "protocols": [cmj.pk]})
    assert flora.sessions.get(date=date(2026, 10, 2)).products.count() == 0
    assert _on_card(flora) == {"spiro", "force_plate"}
    # test přidaný do dne ručně
    day = flora.sessions.get(date=date(2026, 10, 2))
    grip = Protocol.objects.filter(products__code="dynamometry").first()
    client.post(reverse("session_add_protocol", args=[day.pk]), {"protocol": grip.pk})
    assert "dynamometry" in _on_card(flora)
    # test mimo produkty ani dopočítaný test (index síly z jiných testů) nic nepřidají
    mimo = Protocol.objects.create(organization=studio["org"], code="mimo", name="Mimo produkty")
    other = Subject.objects.create(organization=studio["org"], code="FTVS-0010")
    session = TestSession.objects.create(organization=studio["org"], subject=other,
                                         date=date(2026, 10, 3))
    planning.ensure_runs(session, [mimo])
    dsi = Protocol.objects.get(code="dsi")
    studio["force"].protocols.add(dsi)
    ProtocolRun.objects.create(session=session, protocol=dsi)
    products.remember([session.pk])
    assert _on_card(other) == set()
    # test volitelného modulu přidá i produkt, ke kterému modul patří
    laktat = TestKind.objects.create(code="laktat", name="Laktát", parent=studio["spiro"])
    laktat.protocols.add(mimo)
    products.remember([session.pk])
    assert _on_card(other) == {"laktat", "spiro"}
    assert products.remember([]) == []


def test_test_ve_vic_produktech_patri_do_toho_kde_vznikl(studio):
    skoky = TestKind.objects.create(code="skoky", name="Skokanský profil", order=0)
    cmj = Protocol.objects.get(code="cmj")
    skoky.protocols.add(cmj)
    session = TestSession.objects.create(organization=studio["org"], subject=studio["zdenek"],
                                         date=date(2026, 10, 4))
    planning.ensure_runs(session, [cmj])
    assert _on_card(studio["zdenek"]) == {"spiro", "force_plate"}


def test_vraceni_nesmaze_co_se_u_klienta_meri_jinde(studio):
    """Co na kartu přidal import, jeho vrácením zmizí – jen když to klient nemá i z jiného dne."""
    hana, pair = studio["FTVS-0002"], (studio["FTVS-0002"].pk, studio["force"].pk)
    hana.products.add(studio["force"])
    products.forget([pair])
    assert _on_card(hana) == {"force_plate"}                # CMJ má i z dřívějšího dne
    TestSession.objects.filter(subject=hana).delete()
    products.forget([pair])
    assert _on_card(hana) == set()


def test_prevod_dosavadnich_mereni_na_karty(studio):
    """Migrace: co se u klientů už měřilo, mají na kartě hned po aktualizaci."""
    from django.apps import apps

    flora, hana = studio["FTVS-0001"], studio["FTVS-0002"]
    flora.sessions.get().products.set([studio["spiro"]])    # den s produktem platí, jak je
    Subject.products.through.objects.all().delete()
    migration = importlib.import_module("apps.subjects.migrations.0014_produkty_z_testovacich_dnu")
    migration.forwards(apps, None)
    assert _on_card(flora) == {"spiro"} and _on_card(hana) == {"force_plate"}
    migration.forwards(apps, None)                          # podruhé nic nezdvojí
    assert Subject.products.through.objects.count() == 2


# --- skupina klientů produktu ------------------------------------------------------------------------

def test_tymove_testovani_klientu_produktu(studio):
    admin, client = studio["admin"], _client(studio["admin"])
    value = f"produkt-{studio['spiro'].pk}"
    group = next(g for g in selection.groups(admin) if g["title"] == "Produkty")
    assert [(o["value"], o["count"]) for o in group["options"]] == [(value, 1)]
    page = client.get(reverse("today") + f"?skupina={value}")
    # měří se rovnou ten produkt; odškrtnout ho jde
    assert [k.code for k in page.context["kinds"]] == ["spiro"]
    assert [r["subject"] for r in page.context["rows"]] == [studio["zdenek"]]
    page = client.get(reverse("today") + f"?skupina={value}&pro_skupinu={value}")
    assert page.context["kinds"] == []
    client.post(reverse("today"), {"skupina": value, "pro_skupinu": value, "co": "produkt",
                                   "produkty": ["spiro"], "datum": "2026-10-05",
                                   "sportovec": [studio["zdenek"].pk]})
    day = studio["zdenek"].sessions.get()
    assert set(day.products.all()) == {studio["spiro"]}
    # tatáž skupina filtruje i zprávy k vydání a účet bez přístupu ji nemá
    assert set(waiting.sessions(admin, group=value)) <= {day}
    laborant = _user(studio["org"], Role.LAB, "laborant", all_sports=False, configured=True)
    laborant.access.sports.set([studio["florbal"]])
    assert selection.group_subjects(laborant, value) == ([], "", None)


def test_seznam_klientu_filtruje_podle_produktu(studio):
    client = _client(studio["admin"])
    page = client.get(reverse("subject_list"))
    assert list(page.context["products"]) == [studio["spiro"]]      # jen ty, na které někdo přišel
    page = client.get(reverse("subject_list") + f"?produkt={studio['spiro'].pk}")
    assert [s.code for s in page.context["subjects"]] == ["FTVS-0009"]
    assert client.get(reverse("subject_list") + "?produkt=x&sport=y").status_code == 200


# --- smazaný produkt ----------------------------------------------------------------------------------

def test_smazany_produkt_neotevre_ostatni_klienty(studio):
    org, admin = studio["org"], _client(studio["admin"])
    jen_spiro = _user(org, Role.LAB, "jen.spiro", all_sports=False, configured=True)
    jen_spiro.access.client_products.set([studio["spiro"]])
    oboje = _user(org, Role.LAB, "oboje", all_sports=False, configured=True)
    oboje.access.client_products.set([studio["spiro"]])
    oboje.access.sports.set([studio["florbal"]])
    page = admin.get(reverse("product_detail", args=["spiro"])).content.decode()
    assert "Zmizí i z karet klientů (1)." in page
    assert "Klienty podle něj vidí jen.spiro, oboje" in page
    page = admin.post(reverse("product_detail", args=["spiro"]), {"akce": "smazat"},
                      follow=True).content.decode()
    assert not TestKind.objects.filter(code="spiro").exists()
    assert "jen.spiro teď nevidí žádného klienta" in page and "oboje teď nevidí" not in page
    assert _sees(jen_spiro) == set() and _sees(oboje) == {studio["FTVS-0001"]}
    assert access.unconfigured(org) == [jen_spiro]
    assert "jen.spiro: určete, které klienty uvidí" in [
        i.title for i in attention.items(User.objects.get(pk=studio["admin"].pk))]
    assert Subject.objects.filter(pk=studio["zdenek"].pk).exists()   # klient zůstal


def test_smazany_sport_necha_klienty_vybraneho_produktu(studio):
    """Z výběru zbyl produkt: účet dál vidí jeho klienty a na správce nic nečeká."""
    org = studio["org"]
    tenis = Sport.objects.create(organization=org, code="tenis", name="Tenis")
    oba = _user(org, Role.LAB, "oba", all_sports=False, configured=True)
    oba.access.sports.set([tenis])
    oba.access.client_products.set([studio["spiro"]])
    _client(studio["admin"]).post(reverse("sport_delete", args=[tenis.pk]))
    assert not Sport.objects.filter(pk=tenis.pk).exists()
    assert _sees(oba) == {studio["zdenek"]} and access.unconfigured(org) == []
    # nepotvrzený účet, který má vybraný aspoň produkt, už není „nový bez přístupu“
    oba = User.objects.get(pk=oba.pk)
    access.grant(oba, configured=False, **dict.fromkeys(access.FLAGS, False))
    assert not access.waiting(User.objects.get(pk=oba.pk))


def test_zvenku_se_vyber_podle_produktu_precte_bez_dat_klientu(studio, settings):
    metodik = _user(studio["org"], Role.METHODOLOGIST, "metodik", all_sports=False,
                    configured=True)
    metodik.access.client_products.set([studio["spiro"]])
    metodik = User.objects.get(pk=metodik.pk)
    with outer(settings):
        sc = access.scope(metodik)
        assert sc.products == {studio["spiro"].pk} and not sc.empty
        assert not access.sport_allowed(metodik, studio["hokej"].pk)


def test_novy_sport_ani_baterie_vyber_podle_produktu_nemeni(studio):
    """Produkt říká, koho účet vidí; sporty mu tím nepřibývají a sport klienta je jen údaj."""
    laborant = _user(studio["org"], Role.LAB, "laborant", all_sports=False, configured=True)
    laborant.access.client_products.set([studio["spiro"]])
    laborant = User.objects.get(pk=laborant.pk)
    battery = TestBattery.objects.create(organization=studio["org"], sport=studio["hokej"])
    assert not Sport.objects.for_user(laborant).exists()
    assert battery not in TestBattery.objects.for_user(laborant)
    assert set(services.choices_for(laborant)["sports"]) == {studio["florbal"], studio["hokej"]}
