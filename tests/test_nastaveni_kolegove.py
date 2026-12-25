"""
Kolega na jedné stránce (apps/core/colleague_form.py, docs/nastaveni.md): tři otázky a vedle
nich hned věty, co kolega uvidí a smí.

- ukázka vedle otázek říká přesně to, co se uloží;
- uložit nejde bez odpovědi na „Které klienty uvidí?“;
- změna role bez JavaScriptu vezme oprávnění nové role, ne zbytek po té staré;
- výzkumníkovi nejde zaškrtnout nic, čím by něco měnil;
- jméno a e‑mail jde opravit, odkaz na heslo jde ukázat znovu, dokud ho kolega nemá.
"""

import re

import pytest
from django.urls import reverse

from apps.core import access, colleagues
from apps.core.colleague_form import CHOSEN, EVERYONE, NOBODY, Answers, Options
from apps.core.models import AuditLog, Organization, Role, User
from apps.genetics.models import Domain
from apps.subjects.models import Subject, Team
from tests.test_pristupy import _client, _user, lab  # noqa: F401  (fixtura)

LAB_FLAGS = [key for key, on in access.preset(Role.LAB).items() if on]


def _data(role=Role.LAB, clients=EVERYONE, flags=None, **extra) -> dict:
    """Co pošle stránka: role, klienti a zaškrtnutá oprávnění, která pro tu roli ukázala."""
    if flags is None:
        flags = [key for key, on in access.preset(role).items() if on]
    return {"first_name": "Eva", "last_name": "Malá", "email": "", "username": "", "role": role,
            "pro_roli": role, "klienti": clients, "produkty": EVERYONE,
            **dict.fromkeys(flags, "on"), **extra}


def _shown(html: str) -> tuple[str, list[str]]:
    """(koho uvidí, [věty]) z ukázky vedle otázek."""
    headline = re.search(r'class="ukazka-cislo"[^>]*>(.*?)</p>', html, re.S).group(1)
    return headline, re.findall(r'<div class="ukazka-veta (?:je|neni)">(.*?)</div>', html, re.S)


# --- ukázka = to, co se uloží ------------------------------------------------------------------

@pytest.mark.parametrize("case", [
    {"role": Role.LAB}, {"role": Role.LAB, "clients": CHOSEN, "sport": "florbal"},
    {"role": Role.LAB, "clients": NOBODY, "flags": ["bookings"]},
    {"role": Role.LAB, "flags": ["names", "reports_release", "genetics", "settings_tests"],
     "produkty": CHOSEN, "produkt": ["force_plate", "spiro"]},
    {"role": Role.METHODOLOGIST, "clients": CHOSEN, "sport": "hokej", "produkty": CHOSEN},
    {"role": Role.METHODOLOGIST}, {"role": Role.RESEARCHER, "flags": ["exams", "exports"]},
    {"role": Role.ADMIN}, {"role": Role.COACH},
])
def test_ukazka_rika_co_se_ulozi(lab, case):  # noqa: F811
    client, case = _client(lab["admin"]), dict(case)
    sport = case.pop("sport", None)
    data = _data(case.pop("role"), case.pop("clients", EVERYONE), case.pop("flags", None), **case)
    if sport:
        data["sporty"] = [lab[sport].pk]
    url = reverse("colleague_new")
    preview = client.post(url, {**data, "nahled": "1"})
    assert preview.status_code == 200 and not User.objects.filter(last_name="Malá").exists()
    client.post(url, data)
    person = User.objects.get(last_name="Malá")
    page = client.get(reverse("colleague", args=[person.pk])).content.decode()
    assert _shown(page) == _shown(preview.content.decode())
    # co ukázka slíbí, to účet opravdu smí a nic navíc
    _, sentences = _shown(page)
    for key, sentence in (("measure", "Zadává měření"), ("reports_release", "vydává zprávy"),
                          ("bookings", "objednávky."), ("genetics", "Vidí genetické výsledky"),
                          ("exports", "Stahuje data"), ("settings_sports", "Nastavuje sporty")):
        if person.role in access.SCOPED_ROLES:
            allowed = any(sentence in s for s in sentences if not s.startswith("Ne"))
            assert access.can(person, key) is allowed, (key, sentences)


def test_nahled_nic_neuklada(lab):  # noqa: F811
    laborant = _user(lab["org"], Role.LAB, "laborant", configured=True)
    client, before = _client(lab["admin"]), AuditLog.objects.count()
    html = client.post(reverse("colleague", args=[laborant.pk]), {
        **_data(Role.RESEARCHER, NOBODY), "nahled": "1"}).content.decode()
    assert "Žádný klient" in html and "<html" not in html        # jen kousek vedle otázek
    laborant = User.objects.get(pk=laborant.pk)
    assert laborant.role == Role.LAB and laborant.access.all_sports and laborant.access.measure
    assert AuditLog.objects.filter(action=AuditLog.Action.UPDATE).count() == 0
    assert AuditLog.objects.count() == before


def test_kolik_klientu_uvidi(lab):  # noqa: F811
    client = _client(lab["admin"])

    def headline(**extra):
        return _shown(client.post(reverse("colleague_new"), {
            **_data(**extra), "nahled": "1"}).content.decode())[0]

    assert headline(clients=EVERYONE) == "Všichni klienti (2)"
    assert headline(clients=CHOSEN, sporty=[lab["hokej"].pk]) == "1 klient, hokej"
    tym = Team.objects.create(organization=lab["org"], name="Muži", sport=lab["hokej"])
    assert headline(clients=CHOSEN, tymy=[tym.pk]) == "0 klientů, tým Muži"
    Subject.objects.filter(pk=lab["FTVS-0002"].pk).update(team=tym)
    assert headline(clients=CHOSEN, tymy=[tym.pk], sporty=[lab["florbal"].pk]) == \
        "2 klienti, florbal, tým Muži"
    # vyřazený klient se nepočítá
    Subject.objects.filter(pk=lab["FTVS-0001"].pk).update(is_active=False)
    assert headline(clients=EVERYONE) == "Všichni klienti (1)"
    assert headline(clients="") == headline(clients=CHOSEN) == "Vyberte, které klienty uvidí"


# --- otázka na klienty --------------------------------------------------------------------------

def test_bez_odpovedi_na_klienty_se_ucet_nezalozi(lab):  # noqa: F811
    client = _client(lab["admin"])
    page = client.post(reverse("colleague_new"), _data(clients=""))
    html = page.content.decode()
    assert page.status_code == 200 and "Vyberte, které klienty uvidí." in html
    html = client.post(reverse("colleague_new"), _data(clients=CHOSEN)).content.decode()
    assert "Vyberte aspoň jeden sport, produkt nebo tým." in html
    # odpovědi zůstaly vyplněné, nic se nepíše znovu
    assert 'name="first_name" value="Eva"' in html and 'value="Malá"' in html
    assert not User.objects.filter(last_name="Malá").exists()
    # „Žádné“ je odpověď: účet jen třeba na objednávky
    client.post(reverse("colleague_new"), _data(clients=NOBODY))
    person = User.objects.get(last_name="Malá")
    assert person.access.configured and access.scope(person).empty
    assert not Subject.objects.for_user(person).exists()
    assert not access.waiting(person) and access.unconfigured(lab["org"]) == []
    assert access.line(person) == "Laborant · žádný klient"


def test_tym_vybraneho_sportu_se_neuklada_zvlast(lab):  # noqa: F811
    org = lab["org"]
    zeny = Team.objects.create(organization=org, name="Ženy", sport=lab["florbal"])
    muzi = Team.objects.create(organization=org, name="Muži", sport=lab["hokej"])
    client = _client(lab["admin"])
    client.post(reverse("colleague_new"), _data(
        clients=CHOSEN, sporty=[lab["florbal"].pk], tymy=[zeny.pk, muzi.pk]))
    person = User.objects.get(last_name="Malá")
    assert list(person.access.sports.all()) == [lab["florbal"]]
    assert list(person.access.teams.all()) == [muzi]            # Ženy jsou ve florbalu celé
    # přepnutí na všechny klienty výběr uklidí
    client.post(reverse("colleague", args=[person.pk]), _data())
    person = User.objects.get(pk=person.pk)
    assert person.access.all_sports
    assert not person.access.sports.exists() and not person.access.teams.exists()


def test_cizi_sport_tym_ani_ucet_vybrat_nejde(lab):  # noqa: F811
    from apps.subjects.models import Sport

    jinde = Organization.objects.create(name="Jiná laboratoř", short_name="jina")
    cizi_sport = Sport.objects.create(organization=jinde, name="Šerm", code="serm")
    cizi_tym = Team.objects.create(organization=jinde, name="Kord", sport=cizi_sport)
    cizi = _user(jinde, Role.LAB, "cizi")
    client = _client(lab["admin"])
    html = client.post(reverse("colleague_new"), _data(
        clients=CHOSEN, sporty=[cizi_sport.pk], tymy=[cizi_tym.pk])).content.decode()
    assert "Vyberte aspoň jeden sport, produkt nebo tým." in html and "Šerm" not in html
    assert client.get(reverse("colleague", args=[cizi.pk])).status_code == 404
    assert client.post(reverse("colleague", args=[cizi.pk]), _data()).status_code == 404
    for action in ("odkaz", "vypnout", "smazat"):
        assert client.post(reverse("colleagues"), {"akce": action, "ucet": cizi.pk}
                           ).status_code == 404
    cizi.refresh_from_db()
    assert cizi.is_active and cizi.last_name == ""
    # účet klienta sem nepatří
    klient = _user(lab["org"], Role.ATHLETE, "klient")
    assert client.get(reverse("colleague", args=[klient.pk])).status_code == 404


# --- role a oprávnění ----------------------------------------------------------------------------

def test_zmena_role_bez_javascriptu_vezme_sablonu_nove_role(lab):  # noqa: F811
    """Stránka ukázala zaškrtnutí pro laboranta; kdo je bez skriptu přepne na výzkumníka, nesmí
    dostat právo měřit – a z laboranta metodik má mít právo nastavovat."""
    client = _client(lab["admin"])
    laborant = _user(lab["org"], Role.LAB, "laborant", configured=True)
    url = reverse("colleague", args=[laborant.pk])
    for role in (Role.METHODOLOGIST, Role.RESEARCHER, Role.LAB):
        shown_for = User.objects.get(pk=laborant.pk).role
        flags = [k for k, on in access.preset(shown_for).items() if on]
        client.post(url, {**_data(role, flags=flags), "pro_roli": shown_for})
        person = User.objects.get(pk=laborant.pk)
        assert person.role == role
        assert {k: getattr(person.access, k) for k in access.FLAGS} == access.preset(role), role


def test_vyzkumnikovi_nejde_dat_pravo_neco_menit(lab):  # noqa: F811
    client = _client(lab["admin"])
    client.post(reverse("colleague_new"), _data(Role.RESEARCHER, flags=access.FLAGS))
    person = User.objects.get(last_name="Malá")
    given = {k for k in access.FLAGS if getattr(person.access, k)}
    assert given == set(access.READER_FLAGS)
    assert "nic nemění" in " ".join(_shown(client.get(
        reverse("colleague", args=[person.pk])).content.decode())[1])


def test_neznama_role_ani_klient_se_nezalozi(lab):  # noqa: F811
    client = _client(lab["admin"])
    client.post(reverse("colleague_new"), _data(role="superuser", flags=LAB_FLAGS))
    assert User.objects.get(last_name="Malá").role == Role.LAB
    client.post(reverse("colleague_new"), {**_data(role=Role.ATHLETE, flags=[]),
                                           "last_name": "Klientová"})
    assert User.objects.get(last_name="Klientová").role == Role.LAB


def test_metodik_odpovida_za_vybrane_produkty(lab):  # noqa: F811
    client = _client(lab["admin"])
    client.post(reverse("colleague_new"), _data(
        Role.METHODOLOGIST, produkty=CHOSEN, produkt=["force_plate", "vymysleny"]))
    person = User.objects.get(last_name="Malá")
    assert person.access.families == ["force_plate"] and not person.access.all_families
    page = client.get(reverse("colleague", args=[person.pk])).content.decode()
    assert "Nastavuje produkty a jejich testy: Force plate." in page
    assert 'name="produkt" value="force_plate" checked' in page
    assert access.line(person).endswith("odpovídá za Force plate")
    client.post(reverse("colleague", args=[person.pk]), _data(Role.METHODOLOGIST, produkty=CHOSEN))
    page = client.get(reverse("colleague", args=[person.pk])).content.decode()
    assert "Zatím neodpovídá za žádný produkt." in page


def test_trener_a_spravce_se_na_klienty_neptaji(lab):  # noqa: F811
    client = _client(lab["admin"])
    page = client.post(reverse("colleague_new"), _data(Role.COACH, clients=""), follow=True)
    trener = User.objects.get(last_name="Malá")
    assert trener.role == Role.COACH and not hasattr(trener, "access")
    assert "až mu to sami dovolí" in page.content.decode()
    client.post(reverse("colleague_new"), {**_data(Role.ADMIN, clients=""),
                                           "last_name": "Druhá"})
    spravce = User.objects.get(last_name="Druhá")
    assert spravce.is_staff and access.can(spravce, "manage") and spravce.access.configured
    assert access.scope(spravce) is None


def test_ze_spravce_laborant(lab):  # noqa: F811
    """Odebraná správa: účet nezůstane v administraci Djanga ani se všemi oprávněními."""
    druhy = _user(lab["org"], Role.LAB, "druhy", configured=True)
    client = _client(lab["admin"])
    client.post(reverse("colleague", args=[druhy.pk]), _data(Role.ADMIN, clients=""))
    druhy = User.objects.get(pk=druhy.pk)
    assert druhy.role == Role.ADMIN and druhy.is_staff and access.can(druhy, "manage")
    client.post(reverse("colleague", args=[druhy.pk]), _data(
        Role.LAB, CHOSEN, sporty=[lab["florbal"].pk]))
    druhy = User.objects.get(pk=druhy.pk)
    assert druhy.role == Role.LAB and not druhy.is_staff
    assert not access.can(druhy, "manage") and not access.can(druhy, "reports_release")
    assert set(Subject.objects.for_user(druhy)) == {lab["FTVS-0001"]}
    assert _client(druhy).get(reverse("colleagues")).status_code == 403


# --- účet: jméno, e‑mail, heslo -------------------------------------------------------------------

def test_jmeno_a_email_jde_opravit(lab):  # noqa: F811
    client = _client(lab["admin"])
    laborant = _user(lab["org"], Role.LAB, "laborant", configured=True)
    url = reverse("colleague", args=[laborant.pk])
    page = client.post(url, _data(email="Eva.Mala@Example.cz"), follow=True)
    assert page.redirect_chain == [(reverse("colleagues"), 302)]
    assert "Uloženo: Eva Malá." in page.content.decode()
    laborant.refresh_from_db()
    assert (laborant.get_full_name(), laborant.email) == ("Eva Malá", "eva.mala@example.cz")
    assert laborant.username == "laborant"                       # přihlašovací jméno se nemění
    log = AuditLog.objects.filter(action=AuditLog.Action.UPDATE).latest("pk")
    assert log.detail["udaje"] == "změněné jméno a e‑mail"
    assert "Malá" not in str(log.detail) and "example" not in str(log.detail)
    # beze změny se do historie nic nepíše
    count = AuditLog.objects.filter(action=AuditLog.Action.UPDATE).count()
    client.post(url, _data(email="eva.mala@example.cz"))
    assert AuditLog.objects.filter(action=AuditLog.Action.UPDATE).count() == count
    html = client.post(url, _data(email="nesmysl")).content.decode()
    assert "E‑mail nevypadá správně." in html
    html = client.post(url, {**_data(), "last_name": " "}).content.decode()
    assert "Vyplňte jméno a příjmení." in html


def test_odkaz_na_heslo_nezmizi_dokud_ho_kolega_nema(lab):  # noqa: F811
    """Dřív odkaz po uložení přístupu zmizel a nebylo zřejmé, kde vzít nový."""
    client = _client(lab["admin"])

    def odkaz(html):
        found = re.search(r'value="(http://testserver/ucet/nastavit-heslo/[^"]+)"', html)
        return found.group(1) if found else None

    page = client.post(reverse("colleague_new"), _data(), follow=True).content.decode()
    person = User.objects.get(last_name="Malá")
    assert odkaz(page) and "eva.mala" in page
    client.post(reverse("colleague", args=[person.pk]), _data(clients=NOBODY))
    page = client.get(reverse("colleagues")).content.decode()
    row = re.search(r'data-ucet="eva.mala">(.*?)</li>', page, re.S).group(1)
    assert "čeká na heslo" in row and 'value="odkaz"' in row
    page = client.post(reverse("colleagues"), {"akce": "odkaz", "ucet": person.pk},
                       follow=True).content.decode()
    link = odkaz(page)
    kolega = _client(person)
    kolega.logout()
    heslo = "Uplne-nove-heslo-2026"
    assert kolega.post(link.removeprefix("http://testserver"), {
        "password1": heslo, "password2": heslo}).status_code == 302
    page = client.get(reverse("colleagues")).content.decode()
    row = re.search(r'data-ucet="eva.mala">(.*?)</li>', page, re.S).group(1)
    assert "čeká na heslo" not in row and 'value="odkaz"' not in row
    # zapomenuté heslo: tlačítko zůstává na stránce kolegy
    page = client.get(reverse("colleague", args=[person.pk])).content.decode()
    assert 'value="odkaz"' in page and 'value="vypnout"' in page


def test_vlastni_ucet_ma_jmeno_ale_ne_roli_ani_vypnuti(lab):  # noqa: F811
    admin, client = lab["admin"], _client(lab["admin"])
    page = client.get(reverse("colleague", args=[admin.pk])).content.decode()
    assert "Vlastní roli si nezměníte" in page and 'type="radio" name="role"' not in page
    assert 'value="vypnout"' not in page and 'value="smazat"' not in page
    client.post(reverse("colleague", args=[admin.pk]), _data(Role.LAB, NOBODY))
    admin = User.objects.get(pk=admin.pk)
    assert admin.role == Role.ADMIN and admin.last_name == "Malá"
    assert access.scope(admin) is None and admin.access.reports_release
    for action in ("vypnout", "smazat"):
        client.post(reverse("colleagues"), {"akce": action, "ucet": admin.pk})
        admin.refresh_from_db()
        assert admin.is_active and not admin.is_deleted


def test_seznam_radi_cesky_a_rika_kdo_co_muze(lab):  # noqa: F811
    org = lab["org"]
    for first, last, role in (("Iva", "Chladná", Role.LAB), ("Jan", "Čermák", Role.RESEARCHER),
                              ("Petr", "Cibulka", Role.COACH), ("Dana", "Dvořáková", Role.LAB),
                              ("Ota", "Hrubý", Role.METHODOLOGIST)):
        person = colleagues.create_colleague(org, role=role, first_name=first, last_name=last)
        access.grant(person, configured=True, all_sports=True)
    User.objects.filter(last_name="Dvořáková").update(is_active=False)
    page = _client(lab["admin"]).get(reverse("colleagues"))
    names = [p.last_name for p in page.context["people"] if p.last_name]
    assert names == ["Cibulka", "Čermák", "Hrubý", "Chladná"]     # C, Č, H, Ch
    html = page.content.decode()
    active, off = html.split('id="vypnute"')
    assert "Dana Dvořáková" in off and "Dana Dvořáková" not in active
    assert "Výzkumník · všichni klienti bez jmen" in active


def test_co_smi_pojmenuje_i_geny(lab):  # noqa: F811
    domain = Domain.objects.create(code="sila", name="Síla")
    options = Options.of(lab["org"])
    answers = Answers(lab["org"], role=Role.METHODOLOGIST, clients=EVERYONE,
                      flags=access.preset(Role.METHODOLOGIST), guarantor=[domain], editor=[domain])
    texts = [text for _, text in answers.sentences(dict(options.products))]
    assert "Potvrzuje texty genů: Síla." in texts and "Navrhuje texty genů: Síla." in texts


def test_starsi_adresa_pristupu_vede_na_kolegu(lab):  # noqa: F811
    laborant = _user(lab["org"], Role.LAB, "laborant")
    client = _client(lab["admin"])
    response = client.get(f"/kolegove/{laborant.pk}/pristup/")
    assert response.status_code == 301 and response.url == f"/kolegove/{laborant.pk}/"
    assert _client(laborant).get(f"/kolegove/{laborant.pk}/pristup/").status_code == 403
