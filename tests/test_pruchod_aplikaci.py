"""
Co našel průchod celou aplikací (12/2026) a má zůstat opravené:

- první správce prázdné instalace má hned pracoviště a roli Správce;
- tlačítko, na které účet nemá právo, se neukazuje; kroky nevedou na místo, které na stránce není;
- prázdná nebo nesmyslná volba z formuláře není pád; chybové stránky jsou česky;
- hláška o uložení hodnot patří k mřížce, ne o stránku dál;
- věty s počtem jsou česky („1 klient“, „3 klienti“, „5 klientů“).
"""

import json
import re

import pytest
from django.contrib.auth.models import update_last_login
from django.test import Client

from apps.core import access
from apps.core.middleware import WRITE_ALLOWED_PREFIXES, section_rule, write_rules
from apps.core.models import Organization, Role, User
from apps.core.templatetags.ui import tvar
from apps.ingest import services as ingest
from apps.measurements.forms import parse_value
from apps.measurements.steps import session_steps
from tests.test_klienti_kontrola import DNES, _client, _den, _klient, lab  # noqa: F401

HX = {"HTTP_HX_REQUEST": "true"}


def _pravidla(html):
    found = re.search(r'<script id="pravidla-zapisu" type="application/json">(.*?)</script>', html)
    return json.loads(found.group(1)) if found else None


# --- první správce ---------------------------------------------------------------------------------

def test_prvni_spravce_prazdne_instalace_ma_pracoviste(db):
    admin = User.objects.create_superuser("spravce", "s@example.cz", "dlouhe-heslo-123")
    admin.refresh_from_db()
    assert admin.organization == Organization.objects.get() and admin.role == Role.ADMIN
    client = Client()
    client.force_login(admin)
    assert client.get("/nastaveni/pracoviste/").status_code == 200


def test_spravce_zalozeny_driv_dostane_pracoviste_pri_prihlaseni(db):
    admin = User.objects.create_superuser("spravce", "s@example.cz", "dlouhe-heslo-123")
    User.objects.filter(pk=admin.pk).update(organization=None, role=Role.LAB)
    Organization.objects.all().delete()
    update_last_login(None, User.objects.get(pk=admin.pk))
    admin = User.objects.get(pk=admin.pk)
    assert admin.organization is not None and admin.role == Role.ADMIN


def test_dalsi_spravce_v_zavedene_laboratori_pracoviste_nezaklada(lab):  # noqa: F811
    Organization.objects.create(name="Druhé", short_name="druhe")
    User.objects.create_superuser("spravce", "s@example.cz", "dlouhe-heslo-123")
    assert Organization.objects.count() == 2


# --- co účet nesmí, to se nenabízí -----------------------------------------------------------------

def _duvod(rules, path):
    return next((reason for pattern, reason in rules if re.match(pattern, path)), "")


@pytest.mark.parametrize("path", [
    "/sporty/", "/sporty/testy/1/", "/sporty/produkty/1/", "/klienti/1/upravit/", "/klienti/1/dnes/",
    "/mereni/1/prostredi/", "/mereni/1/doporuceni-minule/", "/testovani/", "/zpravy/1/vydat/",
    "/zpravy/1/", "/clanky/1/", "/clanky/poznatky/1/", "/nastaveni/dotazniky/1/", "/import/nahrat/",
    "/ucet/heslo/", "/objednavky/1/vyridit/", "/genetika/klienti/", "/nastaveni/mdc/"])
@pytest.mark.parametrize("role", [Role.LAB, Role.METHODOLOGIST])
def test_pravidla_pro_stranku_rikaji_totez_co_server(lab, role, path):  # noqa: F811
    user = _client(lab["org"], role, "kdo").user
    key = section_rule(path, "POST")
    smi = key is None or access.can(user, key)
    assert bool(_duvod(write_rules(user), path)) is not smi


def test_vyzkumnik_nesmi_nic_nez_dotaz_heslo_a_pripominku(lab):  # noqa: F811
    client = _client(lab["org"], Role.RESEARCHER, "vyzkum")
    rules = write_rules(client.user)
    assert _duvod(rules, "/mereni/1/prostredi/") and _duvod(rules, "/zpravy/1/")
    assert not any(_duvod(rules, prefix) for prefix in WRITE_ALLOWED_PREFIXES)
    assert _pravidla(client.get("/sporty/").content.decode()) == [list(r) for r in rules]


def test_spravce_zadna_omezeni_nedostane(lab):  # noqa: F811
    assert _pravidla(_client(lab["org"], Role.ADMIN, "s").get("/sporty/").content.decode()) is None
    assert _pravidla(lab["client"].get("/sporty/").content.decode())


def test_kroky_dne_nevedou_na_misto_ktere_na_strance_neni(lab):  # noqa: F811
    day = _den(lab, _klient(lab), DNES, value=31)
    runs = list(day.protocol_runs.all())
    for run in runs:
        run.hodnot = 1
    urls = [s["url"] for s in session_steps(day, runs, [], [], may_draft=False)]
    assert "#nova-zprava" not in urls and "#doporuceni-minule" not in urls
    assert "#nova-zprava" in [s["url"] for s in session_steps(day, runs, [], [])]


# --- prázdná nebo nesmyslná volba ------------------------------------------------------------------

def test_nesmyslne_cislo_zaznamu_neni_pad(lab):  # noqa: F811
    spravce = _client(lab["org"], Role.ADMIN, "spravce")
    jana = _klient(lab)
    day = _den(lab, jana, DNES, value=31)
    for url, data in (
            (f"/klienti/{jana.pk}/sdileni/", {"trener": "x"}),
            (f"/mereni/{day.pk}/dotaznik/", {"beh": "x"}),
            ("/kolegove/", {"ucet": "x", "akce": "zapnout"}),
            ("/genetika/klienti/", {"klient": "x"})):
        page = spravce.post(url, data)
        assert page.status_code in (302, 404), url
        if page.status_code == 404:
            assert "Tahle stránka tu není" in page.content.decode(), url


def test_sdileni_bez_vybraneho_trenera_rekne_co_chybi(lab):  # noqa: F811
    page = lab["client"].post(f"/klienti/{_klient(lab).pk}/sdileni/", {"trener": ""}, follow=True)
    assert "Vyberte trenéra ze seznamu." in page.content.decode()


def test_vychozi_mereni_se_vraci_jen_na_adresu_aplikace(lab):  # noqa: F811
    jana = _klient(lab)
    for back in ("nesmysl", "https://jinde.example/", "//jinde.example/"):
        page = lab["client"].post(f"/klienti/{jana.pk}/vychozi/", {"akce": "zrusit", "zpet": back})
        assert page.status_code == 302 and page.url == f"/klienti/{jana.pk}/#vychozi"


def test_nekonecno_neni_hodnota():
    assert parse_value("1e400") is None and parse_value("nan") is None and parse_value("inf") is None
    assert parse_value("1:23,5") == 83.5 and parse_value("12,5") == 12.5


def test_smazany_pristroj_pri_nahrani_neni_pad(lab):  # noqa: F811
    from django.core.files.uploadedfile import SimpleUploadedFile

    with pytest.raises(ingest.ImportError_, match="Vybraný přístroj v aplikaci není"):
        ingest.stage_file(uploaded_file=SimpleUploadedFile("a.csv", b"a;b\n1;2\n"),
                          user=lab["client"].user, organization=lab["org"],
                          adapter_code="pristroj:zmizel")


@pytest.mark.parametrize("prihlaseny", [True, False])
def test_chybove_stranky_jsou_cesky(lab, prihlaseny):  # noqa: F811
    client = lab["client"] if prihlaseny else Client()
    page = client.get("/objednavka/neplatny-odkaz/neni/")
    assert page.status_code == 404 and "Tahle stránka tu není" in page.content.decode()
    strict = Client(enforce_csrf_checks=True)
    if prihlaseny:
        strict.force_login(client.user)
    page = strict.post("/ucet/prihlaseni/", {"username": "a", "password": "b"})
    assert page.status_code == 403 and "Odešlete to prosím znovu" in page.content.decode()


def test_stranka_po_padu_je_cesky_a_nepotrebuje_databazi(rf):
    from django.views.defaults import server_error

    page = server_error(rf.get("/"))
    assert page.status_code == 500 and "Něco se nepovedlo" in page.content.decode()


# --- hláška po uložení a čeština -------------------------------------------------------------------

def test_hlaska_o_ulozeni_je_v_mrizce_a_na_dalsi_strance_uz_ne(lab):  # noqa: F811
    from apps.catalog.models import ProtocolMetric
    from apps.measurements.forms import build_grid

    day = _den(lab, _klient(lab), DNES, value=31)
    run = day.protocol_runs.get()
    ProtocolMetric.objects.create(protocol=run.protocol,
                                  metric=run.trials.get().measurements.get().metric)
    name = build_grid(run)[0]["cells"][0]["name"]
    page = lab["client"].post(f"/mereni/provedeni/{run.pk}/", {name: "33", "pokusu": "1"}, **HX)
    assert page.status_code == 200 and "Uloženo 1 hodnota." in page.content.decode()
    assert "Uloženo" not in lab["client"].get(f"/klienti/{day.subject_id}/").content.decode()


def test_pocet_a_tvar_slova():
    forms = "klient,klienti,klientů"
    assert [tvar(n, forms) for n in (0, 1, 3, 5)] == ["klientů", "klient", "klienti", "klientů"]
