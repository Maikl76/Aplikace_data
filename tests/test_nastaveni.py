"""
Nastavení: tři místa jen pro správce (Kolegové, Pracoviště, Další nastavení),
MDC u ukazatelů se zdrojem, sloupce exportů VALD (profily importu)
a pracoviště a týmy – všechno v aplikaci, administrace jen pro pokročilé.
"""

import re

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.catalog.models import (
    ImportColumn,
    ImportProfile,
    MetricDef,
    Protocol,
    ProtocolMetric,
    TestBattery,
    TestFamily,
    TestKind,
)
from apps.core.models import Organization, Role, User
from apps.subjects.models import Sport, Subject, Team
from tests.test_novy_sportovec import form as subject_form


@pytest.fixture
def org(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    return Organization.objects.create(name="FTVS", short_name="ftvs")


def _user(org, role, username, **extra):
    user = User.objects.create(username=username, organization=org, role=role,
                               **{"is_staff": role == Role.ADMIN, **extra})
    client = Client()
    client.force_login(user)
    return user, client


def _battery(org):
    sport = Sport.objects.create(organization=org, name="Florbal", code="florbal")
    protocol = Protocol.objects.create(organization=org, code="cmj", name="CMJ",
                                       family=TestFamily.FORCE_PLATE)
    key = MetricDef.objects.create(organization=org, code="cmj_vyska", name="Výška",
                                   family=TestFamily.FORCE_PLATE, unit="cm")
    other = MetricDef.objects.create(organization=org, code="cmj_sila", name="Síla",
                                     family=TestFamily.FORCE_PLATE, unit="N")
    ProtocolMetric.objects.create(protocol=protocol, metric=key, is_primary=True)
    ProtocolMetric.objects.create(protocol=protocol, metric=other)
    TestBattery.objects.create(organization=org, sport=sport).items.create(protocol=protocol)
    return protocol, key, other


# --- stránka Nastavení -----------------------------------------------------------------------

def test_nastaveni_ma_tri_mista_a_jen_pro_spravce(org):
    """Kolegové, Pracoviště, Další nastavení; ostatní role položku v menu ani stránky nemají."""
    _, client = _user(org, Role.ADMIN, "spravce")
    # odkaz na Nastavení i starší adresa vedou na první z nich
    assert client.get("/stav/").url == "/nastaveni/"
    assert client.get("/nastaveni/").url == reverse("colleagues")
    for name in ("colleagues", "workplace_org", "settings_more"):
        text = client.get(reverse(name)).content.decode()
        tabs = text.split('aria-label="Nastavení"', 1)[1].split("</nav>", 1)[0]
        assert re.findall(r'data-zalozka="(\w+)"', tabs) == ["kolegove", "pracoviste", "dalsi"]
        assert tabs.count('aria-current="page"') == 1, name
        menu = text.split("<nav", 1)[1].split("</nav>", 1)[0]
        assert ">Nastavení<" in menu and "Kolegové" not in menu and "Připomínky" not in menu
    # v Dalším nastavení je jen to, co nemá místo jinde: žádné dlaždice s položkami menu
    for name in ("operations", "transfer_settings", "history", "remarks", "assistant_questions"):
        assert f'href="{reverse(name)}"' in text, name
    more = text.split('class="dalsi-mrizka"', 1)[1].split("</main>", 1)[0]
    for name in ("products", "article_list", "import_profiles", "genetics_home", "booking_list"):
        assert f'href="{reverse(name)}"' not in more, name
    assert "/admin/" not in more                            # technické rozhraní se nenabízí

    pages = ("colleagues", "colleague_new", "workplace_org", "settings_more", "operations",
             "backup_copy", "transfer_settings", "history", "remarks", "assistant_questions")
    for role in (Role.LAB, Role.METHODOLOGIST, Role.RESEARCHER):
        _, other = _user(org, role, role)
        for name in pages:
            assert other.get(reverse(name)).status_code == 403, (role, name)
        assert other.get("/nastaveni/").url == reverse("products")
        menu = other.get("/", follow=True).content.decode().split("<nav", 1)[1].split("</nav>", 1)[0]
        assert ">Nastavení<" not in menu and "/kolegove/" not in menu, role


def test_spravce_bez_pracoviste_dostane_vysvetleni(org):
    """Správce serveru se dvěma pracovišti a účtem bez pracoviště: stránky řeknou, co chybí."""
    Organization.objects.create(name="Druhá laboratoř", short_name="druha")
    _, client = _user(None, Role.ADMIN, "root", is_superuser=True)
    for name in ("workplace_org", "settings_more", "operations", "backup_copy"):
        response = client.get(reverse(name), follow=True)
        assert response.status_code == 200, name
        assert "Účet nemá pracoviště" in response.content.decode(), name
    html = client.get(reverse("dashboard")).content.decode()
    assert "Váš účet nemá pracoviště" in html


# --- MDC u ukazatelů ---------------------------------------------------------------------------

def test_mdc_se_zapisuje_se_zdrojem(org):
    _, client = _user(org, Role.ADMIN, "spravce")
    _, lab = _user(org, Role.LAB, "laborant")
    protocol, key, other = _battery(org)
    jiny = MetricDef.objects.create(organization=org, code="jiny", name="Jiný ukazatel",
                                    family=TestFamily.FIELD, unit="s")
    url = reverse("mdc_settings")
    page = client.get(url)
    assert page.status_code == 200
    text = page.content.decode()
    assert [r["metric"].pk for r in page.context["rows"]] == [key.pk, other.pk]  # hlavní první
    assert page.context["rows"][0]["key"] and "hlavní výsledek" in text and "CMJ" in text
    assert [r["metric"].name for r in page.context["others"]] == ["Jiný ukazatel"]
    assert "1 hlavních výsledků, 1 bez MDC" in text
    # Přehled vede správce přímo k otázce, na kterou výsledek ještě nemá odpověď
    def step():
        page = client.get(reverse("dashboard"))
        return {i.key: i for i in page.context["ceka_na_spravce"]}["produkty"]

    TestKind.objects.update(description="Co klient absolvuje.", output="Co klient dostane.")
    MetricDef.objects.filter(pk=key.pk).update(athlete_text="Jak vysoko vyskočíte.",
                                               own_data=True)
    assert "Je změna skutečná?" in step().text
    assert step().url.startswith(reverse("result_setup", args=[key.pk]) + "?otazka=zmena")

    # hodnota bez zdroje se neuloží, s čárkou ano; ostatní řádky se uloží
    text = client.post(url, {f"mdc_{key.pk}": "1,5", f"zdroj_{key.pk}": "",
                             f"mdc_{other.pk}": "12", f"swc_{other.pk}": "20",
                             f"zdroj_{other.pk}": "reliabilita FTVS 2025, n = 30"},
                       follow=True).content.decode()
    assert "doplňte zdroj" in text and "změněné ukazatele: 1" in text
    key.refresh_from_db()
    other.refresh_from_db()
    assert key.mdc is None
    assert (other.mdc, other.swc, other.mdc_source) == (12.0, 20.0, "reliabilita FTVS 2025, n = 30")

    client.post(url, {f"mdc_{key.pk}": "1,5", f"zdroj_{key.pk}": "Smith 2020",
                      f"mdc_{other.pk}": "12", f"swc_{other.pk}": "20",
                      f"zdroj_{other.pk}": "reliabilita FTVS 2025, n = 30"})
    key.refresh_from_db()
    assert key.mdc == 1.5 and key.mdc_source == "Smith 2020"
    assert "Kdy má zpráva upozornit" in step().text
    assert "0 bez MDC" in client.get(url).content.decode()

    # nesmysl se nahlásí; platná hodnota se tady nepřepíše (mění se u ukazatele s odůvodněním)
    text = client.post(url, {f"mdc_{jiny.pk}": "hodně", f"zdroj_{jiny.pk}": "x",
                             f"mdc_{key.pk}": "9", f"zdroj_{key.pk}": "jiná studie"},
                       follow=True).content.decode()
    assert "musí být číslo" in text
    key.refresh_from_db()
    assert key.mdc == 1.5 and key.mdc_source == "Smith 2020"
    page = client.get(url).content.decode()
    assert f'name="mdc_{key.pk}"' not in page and f'name="mdc_{jiny.pk}"' in page
    assert reverse("mdc_metric", args=[key.pk]) in page               # skupiny a návrhy
    # laborant jen čte – žádná pole k vyplnění
    lab_page = lab.get(url)
    assert lab_page.status_code == 200 and f'name="mdc_{jiny.pk}"' not in lab_page.content.decode()
    assert lab.post(url, {f"mdc_{key.pk}": "9", f"zdroj_{key.pk}": "x"}).status_code == 403


# --- sloupce exportů (profily importu) ------------------------------------------------------------

def test_profily_importu_v_aplikaci(org):
    call_command("seed_catalog", verbosity=0)
    _, client = _user(org, Role.ADMIN, "spravce")
    _, lab = _user(org, Role.LAB, "laborant")
    url = reverse("import_profiles")
    page = client.get(url)
    assert page.status_code == 200
    text = page.content.decode()
    assert "VALD ForceDecks" in text and "Countermovement Jump" in text and 'id="vald_forcedecks"' in text
    assert "Ukazatele testu Countermovement jump" in text
    cmj = ImportProfile.objects.get(device="vald_forcedecks", test_type="Countermovement Jump")
    column = cmj.columns.get(column="Body Weight [kg]")
    height = MetricDef.objects.get(code="cmj_height", organization__isnull=True)
    doba = MetricDef.objects.create(code="doba_letu", name="Doba letu", family="force_plate",
                                    unit="ms", decimals=0)
    sj = Protocol.objects.get(code="sj", organization__isnull=True)

    data = {}
    for p in ImportProfile.objects.exclude(device__startswith="vlastni:"):
        data[f"p{p.pk}_protocol"] = str(p.protocol_id)
        data[f"p{p.pk}_active"] = "on"
        for c in p.columns.all():
            data.update({f"c{c.pk}_column": c.column, f"c{c.pk}_metric": str(c.metric_id),
                         f"c{c.pk}_factor": str(c.factor)})
            if c.with_sides:
                data[f"c{c.pk}_sides"] = "on"
    # přejmenovat sloupec, vypnout strany, přidat nový sloupec, založit nový typ testu
    data.pop(f"c{column.pk}_sides", None)
    data.update({f"c{column.pk}_column": "Body Weight (kg)", f"c{column.pk}_factor": "1",
                 f"n{cmj.pk}_0_column": "Jump Height (Flight Time) [cm]",
                 f"n{cmj.pk}_0_metric": str(height.pk), f"n{cmj.pk}_0_factor": "1",
                 f"n{cmj.pk}_1_column": "Body Weight (kg)", f"n{cmj.pk}_1_metric": str(height.pk),
                 "np_device": "vald_forcedecks", "np_test_type": "Drop Jump", "np_protocol": str(sj.pk)})
    text = client.post(url, data, follow=True).content.decode()
    assert "Uloženo." in text and "podruhé se neuložil" in text       # duplicitní nový řádek
    # dva sloupce do jednoho ukazatele nejdou, druhý by první tiše přepsal
    assert "už se načítá ze sloupce „Jump Height (Imp-Mom) [cm]“" in text
    assert not cmj.columns.filter(column="Jump Height (Flight Time) [cm]").exists()
    client.post(url, {**{k: v for k, v in data.items() if not k.startswith("np_")},
                      f"n{cmj.pk}_0_column": "Flight Time [ms]",
                      f"n{cmj.pk}_0_metric": str(doba.pk)})
    column.refresh_from_db()
    assert column.column == "Body Weight (kg)" and not column.with_sides
    new = cmj.columns.get(column="Flight Time [ms]")
    assert new.metric == doba and new.with_sides is False and new.factor == 1.0
    assert ImportProfile.objects.get(device="vald_forcedecks", test_type="Drop Jump").protocol == sj
    assert "Drop Jump" in client.get(url).content.decode()

    # smazání sloupce a vypnutí profilu; laborant jen čte
    data = {k: v for k, v in data.items() if not k.startswith("np_") and not k.startswith(f"n{cmj.pk}_")}
    data.update({f"c{new.pk}_delete": "on", f"c{new.pk}_column": new.column,
                 f"c{new.pk}_metric": str(height.pk)})
    data.pop(f"p{cmj.pk}_active")
    client.post(url, data)
    cmj.refresh_from_db()
    assert not cmj.is_active and not ImportColumn.objects.filter(pk=new.pk).exists()
    assert lab.get(url).status_code == 200 and lab.post(url, data).status_code == 403


# --- pracoviště a týmy ---------------------------------------------------------------------------

def test_pracoviste_a_tymy(org):
    _, client = _user(org, Role.ADMIN, "spravce")
    _, lab = _user(org, Role.LAB, "laborant")
    sport = Sport.objects.create(organization=org, name="Florbal", code="florbal")
    url = reverse("workplace_org")
    assert lab.get(url).status_code == 403
    page = client.get(url)
    assert page.status_code == 200 and "Týmy" in page.content.decode()

    # jedno tlačítko uloží název i nový tým
    client.post(url, {"nazev": "FTVS UK – laboratoř", "nt_name": "U19", "nt_sport": str(sport.pk)})
    org.refresh_from_db()
    team = Team.objects.get(organization=org)
    assert org.name == "FTVS UK – laboratoř" and (team.name, team.sport) == ("U19", sport)

    text = client.post(url, {"nazev": org.name, f"t{team.pk}_name": "U19 muži",
                             f"t{team.pk}_sport": str(sport.pk), "nt_name": "bez sportu"},
                       follow=True).content.decode()
    team.refresh_from_db()
    assert team.name == "U19 muži" and "Nový tým „bez sportu“ se neuložil: vyberte sport" in text
    assert Team.objects.count() == 1
    # dva týmy téhož jména v jednom sportu nejdou a stránka to řekne (dřív chyba serveru)
    text = client.post(url, {"nazev": org.name, "nt_name": "u19 MUŽI", "nt_sport": str(sport.pk)},
                       follow=True).content.decode()
    assert "Florbal už tým „u19 MUŽI“ má" in text and Team.objects.count() == 1
    druhy = Team.objects.create(organization=org, name="U17", sport=sport)
    text = client.post(url, {"nazev": org.name, f"t{druhy.pk}_name": "U19 muži",
                             f"t{druhy.pk}_sport": str(sport.pk)}, follow=True).content.decode()
    druhy.refresh_from_db()
    assert "Tým U17 zůstal, jak byl" in text and druhy.name == "U17"
    druhy.delete()

    # tým se vybírá na kartě klienta; tým jiného sportu neprojde
    hokej = Sport.objects.create(organization=org, name="Hokej", code="hokej")
    page = client.post(reverse("subject_new"), subject_form(sport, team=team.pk))
    subject = Subject.objects.get()
    assert page.status_code == 302 and subject.team == team
    text = client.post(reverse("subject_edit", args=[subject.pk]),
                       subject_form(hokej, team=team.pk)).content.decode()
    assert "patří ke sportu Florbal" in text
    subject.refresh_from_db()
    assert subject.team == team and subject.sport == sport
    page = client.get(url)
    assert page.context["teams"][0].klientu == 1
    # sport týmu s klienty se nemění – klientům by zůstal původní a platily by jiné normy
    assert f'name="t{team.pk}_sport"' not in page.content.decode()
    client.post(url, {"nazev": org.name, f"t{team.pk}_name": "U19", f"t{team.pk}_sport": hokej.pk})
    team.refresh_from_db()
    assert (team.name, team.sport) == ("U19", sport)

    client.post(url, {"nazev": org.name, "smazat_tym": team.pk})
    subject.refresh_from_db()
    assert not Team.objects.exists() and subject.team is None  # klient zůstal, jen bez týmu
