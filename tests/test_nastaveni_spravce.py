"""
Nastavení jen pro správce a „Čeká na správce“ (apps/core/attention.py, docs/nastaveni.md).

- heslo z návodu, které nikdo nezměnil, aplikace pozná a řekne u koho;
- na Přehledu je jen práce, kterou nikdo jiný neudělá, a zmizí, jakmile je hotová;
- odpověď na připomínku uvidí i její autor, a pozná to;
- přenos nastavení ukáže jmenovitě, co se změní.
"""

import json
import re
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from apps.catalog import transfer
from apps.core import access, attention, colleagues, maintenance
from apps.core.models import AuditLog, Organization, Remark, Role, User
from apps.core.workplace_views import operations_text, when
from apps.subjects.models import Sport, Team
from tests.test_pristupy import _client, _user, lab  # noqa: F401  (fixtura)
from tests.test_vchody import _client as _outer_client
from tests.test_vchody import outer


def _items(user) -> dict:
    """Co čeká na správce: {klíč: [položky]}."""
    out = {}
    for item in attention.items(User.objects.get(pk=user.pk)):
        out.setdefault(item.key, []).append(item)
    return out


# --- heslo z instalace ----------------------------------------------------------------------------

@pytest.fixture
def po_instalaci(lab):  # noqa: F811
    """Účty z instalace: admin a metodik s heslem z návodu, trenér už má svoje."""
    accounts = {}
    for name, role, password in (("admin", Role.ADMIN, colleagues.INSTALL_PASSWORD),
                                 ("metodik", Role.METHODOLOGIST, colleagues.INSTALL_PASSWORD),
                                 ("trener", Role.COACH, "Vlastni-heslo-trenera-1")):
        user = _user(lab["org"], role, name)
        user.set_password(password)
        user.save()
        accounts[name] = user
    access.grant(accounts["metodik"], configured=True)
    return {**lab, **accounts}


def test_heslo_z_instalace_se_pozna_a_po_zmene_zmizi(po_instalaci):
    org, admin = po_instalaci["org"], po_instalaci["admin"]
    assert "heslo" not in _items(admin)                       # pozná to až denní údržba
    maintenance.daily(org)
    found = {i.title: i for i in _items(admin)["heslo"]}
    assert set(found) == {"Účet admin má heslo z instalace", "Účet metodik má heslo z instalace"}
    # vlastní heslo se mění v Můj účet, cizí se vynutí odkazem na stránce kolegy
    assert found["Účet admin má heslo z instalace"].url == reverse("my_account")
    assert found["Účet metodik má heslo z instalace"].url == reverse(
        "colleague", args=[po_instalaci["metodik"].pk])
    assert colleagues.INSTALL_PASSWORD not in str(org.maintenance_log)
    html = _client(admin).get(reverse("dashboard")).content.decode()
    assert "Účet metodik má heslo z instalace" in html and colleagues.INSTALL_PASSWORD not in html
    # změna hesla položku uklidí hned, ne až po další údržbě
    metodik = po_instalaci["metodik"]
    metodik.set_password("Uplne-jine-heslo-77")
    metodik.save()
    assert [i.title for i in _items(admin)["heslo"]] == ["Účet admin má heslo z instalace"]
    User.objects.filter(pk=admin.pk).update(is_active=False)
    assert colleagues.with_install_password(org) == []


def test_heslo_se_overuje_jen_po_zmene(po_instalaci, monkeypatch):
    """Ověření hesla schválně trvá – údržba ho opakuje jen u hesla, které se změnilo."""
    checked = []
    real = colleagues.check_password
    monkeypatch.setattr(colleagues, "check_password",
                        lambda raw, encoded: checked.append(encoded) or real(raw, encoded))
    org = po_instalaci["org"]
    first = colleagues.install_passwords(org)
    assert len(checked) == 3 and [first[n][1] for n in ("admin", "metodik", "trener")] == [
        True, True, False]
    assert colleagues.install_passwords(org, first) == first and len(checked) == 3
    trener = po_instalaci["trener"]
    trener.set_password(colleagues.INSTALL_PASSWORD)          # někdo mu vrátil heslo z návodu
    trener.save()
    assert colleagues.install_passwords(org, first)["trener"][1] and len(checked) == 4


# --- co čeká na správce ----------------------------------------------------------------------------

def test_kdo_nema_urceny_pristup(lab):  # noqa: F811
    org, admin = lab["org"], lab["admin"]
    assert [i.title for i in _items(admin)["kolegove"]] == ["Zatím jste tu jen vy"]
    for n in range(5):
        colleagues.create_colleague(org, role=Role.LAB, first_name="Kolega", last_name=f"Č{n}")
    starsi = _user(org, Role.LAB, "starsi")                  # účet se šablonou role: běží dál
    items = _items(admin)
    assert "kolegove" not in items and len(items["pristup"]) == 4
    assert items["pristup"][-1].title == "Další účty bez určeného přístupu: 3"
    assert items["pristup"][-1].url == reverse("colleagues")
    texts = {i.title: i.text for i in items["pristup"][:3]}
    assert texts["starsi: určete, které klienty uvidí"] == "Zatím platí jen to, co patří k roli."
    assert texts["Kolega Č0: určete, které klienty uvidí"] == "Teď nevidí nikoho."
    # vypnutý účet ani trenér na správce nečekají
    User.objects.filter(organization=org, last_name__startswith="Č").update(is_active=False)
    User.objects.filter(pk=starsi.pk).update(role=Role.COACH)
    assert "pristup" not in _items(admin)


def test_na_co_ceka_metodik_spravce_nevidi(lab):  # noqa: F811
    """Produkty má na starosti metodik: správci se neukážou, dokud za něco odpovídá někdo jiný."""
    admin = lab["admin"]
    assert "produkty" in _items(admin) and "odpovida" not in _items(admin)
    metodik = _user(lab["org"], Role.METHODOLOGIST, "metodik", configured=True)
    assert not {"produkty", "odpovida"} & set(_items(admin))
    # odpovídá jen za Force plate: zbylé produkty a sporty nemá kdo připravit
    access.grant(metodik, all_families=False, families=["force_plate"], all_sports=False)
    metodik.access.sports.set([lab["florbal"]])
    item = _items(admin)["odpovida"][0]
    assert "Spiroergometrie" in item.text and "Force plate" not in item.text
    assert item.url == reverse("responsibilities") and "produkty" not in _items(admin)
    # odkaz vede na stránku, kde je určí; metodik sám tuhle položku nemá
    assert attention.items(metodik) == []


def test_chybejici_klic_vede_na_postup(lab, settings):  # noqa: F811
    client = _client(lab["admin"])
    settings.GENETICS_ENCRYPTION_KEY = settings.IDENTITY_ENCRYPTION_KEY
    assert "klice" not in _items(lab["admin"])
    settings.GENETICS_ENCRYPTION_KEY = ""
    assert _items(lab["admin"])["klice"][0].text.startswith("Genetické výsledky se neuloží")
    settings.IDENTITY_ENCRYPTION_KEY = ""
    item = _items(lab["admin"])["klice"][0]
    assert item.text.startswith("Jména klientů se neuloží")
    page = client.get(item.url.split("#")[0]).content.decode()
    assert 'id="klice"' in page and "Chybí klíč ke jménům" in page


def test_zvenku_na_spravce_nic_neceka(lab, settings):  # noqa: F811
    """Vnější vchod data klientů nečte – ani počty pro Přehled."""
    with outer(settings):
        assert attention.items(lab["admin"]) == []


def test_prehled_beze_zbytku_nic_neukaze(lab, monkeypatch):  # noqa: F811
    monkeypatch.setattr(attention, "items", lambda user: [])
    html = _client(lab["admin"]).get(reverse("dashboard")).content.decode()
    assert "Čeká na správce" not in html


# --- zálohy a provoz: věty ------------------------------------------------------------------------

def test_kdy_a_kolik_mista_jednou_vetou():
    now = timezone.localtime()
    assert when(now.replace(hour=9, minute=5)) == "dnes v 9:05"
    assert when(now.replace(hour=22, minute=30)) == "dnes ve 22:30"
    assert when((now - timedelta(days=1)).replace(hour=2, minute=0)) == "včera ve 2:00"
    old = now - timedelta(days=30)
    assert when(old) == f"{old.day}. {old.month}. {old.year}"
    info = {"sqlite": True, "backup": {"server": None, "at": None}, "disk": {"free_gb": 61.6}}
    assert operations_text(info) == "Záloha zatím neproběhla, na disku je volných 62 GB."
    info = {"sqlite": False, "backup": {"server": None, "at": None}, "disk": {"free_gb": None}}
    assert operations_text(info) == "Zálohu dělá server."


# --- připomínky -----------------------------------------------------------------------------------

def test_odpoved_na_pripominku_uvidi_autor(lab):  # noqa: F811
    org = lab["org"]
    eva, jan = _user(org, Role.LAB, "eva"), _user(org, Role.RESEARCHER, "jan")
    e_client, admin = _client(eva), _client(lab["admin"])
    e_client.post(reverse("remark_new"), {"stranka": "/klienti/", "text": "Chybí mi tisk."})
    # výzkumník jinak jen čte, připomínku ale poslat smí
    assert _client(jan).post(reverse("remark_new"), {"text": "Popisky grafu."}).status_code == 302
    remark = Remark.objects.get(user=eva)

    def badge(client):
        html = client.get(reverse("about")).content.decode()
        line = html.split('class="sidebar-dole', 1)[1].split("</a>", 1)[0]
        return "nav-pocet" in line

    assert not badge(e_client)
    html = e_client.get(reverse("remark_new")).content.decode()
    assert "Chybí mi tisk." in html and "Popisky grafu." not in html and "data-odpoved" not in html
    page = admin.post(reverse("remarks"), {"pripominka": remark.pk, "akce": "vyridit",
                                           "odpoved": "Tisk je v Dalších možnostech."}, follow=True)
    assert "Autor uvidí odpověď v Připomínce." in page.content.decode()
    assert badge(e_client) and not badge(_client(jan))
    html = e_client.get(reverse("remark_new")).content.decode()
    assert "Tisk je v Dalších možnostech." in html and "nová odpověď" in html
    assert not badge(e_client)                                      # přečteno
    assert "nová odpověď" not in e_client.get(reverse("remark_new")).content.decode()
    # upravená odpověď je zase nová, uložená beze změny ne
    data = {"pripominka": remark.pk, "akce": "vyridit", "stav": "done"}
    response = admin.post(reverse("remarks"), {**data, "odpoved": "Tisk je v Dalších možnostech."})
    assert response.url == reverse("remarks") + "?stav=done" and not badge(e_client)
    admin.post(reverse("remarks"), {**data, "odpoved": "Tisk je nahoře vpravo."})
    assert badge(e_client)
    # vyřízeno bez odpovědi: není co číst
    other = Remark.objects.get(user=jan)
    admin.post(reverse("remarks"), {"pripominka": other.pk, "akce": "vyridit", "odpoved": " "})
    assert not badge(_client(jan))


def test_pripominky_jineho_pracoviste_spravce_nevidi(lab):  # noqa: F811
    jinde = Organization.objects.create(name="Jinde", short_name="jinde")
    remark = Remark.objects.create(organization=jinde, user=_user(jinde, Role.LAB, "cizi"),
                                   text="Tajné přání")
    client = _client(lab["admin"])
    assert "Tajné přání" not in client.get(reverse("remarks")).content.decode()
    assert client.post(reverse("remarks"), {"pripominka": remark.pk, "akce": "vyridit"}
                       ).status_code == 404
    assert "pripominky" not in _items(lab["admin"])


def test_zvenku_se_odpovedi_neukazuji(lab, settings):  # noqa: F811
    metodik = _user(lab["org"], Role.METHODOLOGIST, "metodik", configured=True)
    Remark.objects.create(organization=lab["org"], user=metodik, text="Chybí norma.",
                          answer="Doplním.", status=Remark.Status.DONE)
    with outer(settings):
        page = _outer_client(metodik).get(reverse("remark_new"))
        assert page.status_code == 200 and "Doplním." not in page.content.decode()
    assert Remark.objects.get().seen_at is None


# --- pracoviště ------------------------------------------------------------------------------------

def test_smazani_tymu_ulozi_i_zbytek_stranky(lab):  # noqa: F811
    """Smazat je tlačítko téhož formuláře: rozepsaný název se tím neztratí."""
    org, admin = lab["org"], _client(lab["admin"])
    tym = Team.objects.create(organization=org, name="Junioři", sport=lab["florbal"])
    page = admin.post(reverse("workplace_org"), {
        "nazev": "Laboratoř FTVS", "prepinace": "1", "auto_draft": "on", "mdc": "on",
        "hodnoceni": "on", "naroky": "on", "sporty": "on", "smazat_tym": tym.pk,
        f"t{tym.pk}_name": "Junioři"}, follow=True)
    org.refresh_from_db()
    assert org.name == "Laboratoř FTVS" and not Team.objects.exists()
    assert "Pracoviště je uložené." in page.content.decode()
    log = AuditLog.objects.filter(action=AuditLog.Action.UPDATE).latest("pk")
    assert log.detail["smazaný_tým"] == "Junioři" and log.detail["nazev"] == "Laboratoř FTVS"
    page = admin.post(reverse("workplace_org"), {"nazev": "  "}, follow=True).content.decode()
    org.refresh_from_db()
    assert "Pracoviště musí mít název" in page and org.name == "Laboratoř FTVS"


# --- přenos nastavení -----------------------------------------------------------------------------

def test_prenos_rekne_jmenovite_co_se_zmeni(db):
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    admin = User.objects.create(username="spravce", organization=org, role=Role.ADMIN)
    sport = Sport.objects.create(organization=org, code="florbal", name="Florbal")
    Team.objects.create(organization=org, sport=sport, name="Ženy A")
    data = json.loads(json.dumps(transfer.export_catalog(), default=str))
    data["sporty"][0]["name"] = "Florbal ženy"
    data["tymy"].append({"organizace": "ftvs", "sport": "florbal", "name": "Juniorky"})
    client = _client(admin)

    def nahraj():
        response = client.post(reverse("transfer_settings"), {"balicek": SimpleUploadedFile(
            "nastaveni.json", json.dumps(data).encode(), content_type="application/json")})
        return client.get(response.url).content.decode(), response.url

    html, url = nahraj()
    parts = dict(re.findall(r'<li data-cast="([^"]+)">(.*?)</li>', html, re.S))
    assert set(parts) == {"sporty", "týmy"}                   # beze změny se nevypisuje
    assert "Změní se: Florbal" in parts["sporty"] and "změněné: 1" in parts["sporty"]
    assert "Přibude: Juniorky" in parts["týmy"] and "Ženy A" not in parts["týmy"]
    assert Sport.objects.get().name == "Florbal"
    client.post(url, {"akce": "nacist"})
    assert Sport.objects.get().name == "Florbal ženy"
    # týž balíček podruhé: nic se nezmění a stránka nenabízí načtení
    html, _ = nahraj()
    assert "Balíček nic nezmění" in html and 'value="nacist"' not in html


def test_nova_instalace_ma_heslo_z_navodu(db, monkeypatch):
    """Přihlašovací údaje, které seed vypíše, jsou ty, které aplikace umí poznat."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    for name in ("README.md", "spustit.bat"):
        text = (root / name).read_text(encoding="utf-8", errors="ignore")
        if "demo-heslo" in text:
            assert colleagues.INSTALL_PASSWORD in text, name
    seed = (root / "apps/core/management/commands/seed_demo.py").read_text(encoding="utf-8")
    assert "demo-heslo" not in seed and "INSTALL_PASSWORD" in seed
