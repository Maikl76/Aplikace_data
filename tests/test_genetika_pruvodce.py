"""
Genetika – místa a příprava: tři záložky (Klienti, Geny, Další nastavení), kdo za geny odpovídá,
geny z Wordu a stránka „Jak to funguje“. Čtyři otázky u genu testuje test_genetika_geny.py, zápis
laboratoře test_genetika_laborator.py, tři kroky klienta test_genetika_klienti.py a odborného
průvodce kartou test_genetika_karta.py.
"""

import pytest
from cryptography.fernet import Fernet
from django.urls import reverse

from apps.core.models import Organization, Role
from apps.genetics.models import Domain, GenePanel, GeneVariant
from apps.genetics.seed import seed_domains
from tests.test_genetika import KARTY, _docx, _editor, _user, _variant


@pytest.fixture
def org(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    settings.GENETICS_ENCRYPTION_KEY = Fernet.generate_key().decode()
    seed_domains()
    return Organization.objects.create(name="FTVS", short_name="ftvs")


# --- tři místa a příprava -----------------------------------------------------------

def test_genetika_ma_tri_mista_podle_pristupu(org):
    _, client = _user(org, Role.ADMIN, "spravce")
    assert client.get(reverse("genetics_home")).url == reverse("genetics_clients")
    page = client.get(reverse("genetics_clients")).content.decode()
    assert [page.count(f'data-zalozka="{tab}"') for tab in ("klienti", "geny", "dalsi")] == [1, 1, 1]

    # bez přístupu ke genetice se záložka Klienti neukáže a menu vede do Genů
    _, r_client = _user(org, Role.RESEARCHER, "vyzkumnik")
    assert r_client.get(reverse("genetics_home")).url == reverse("genetics_genes")
    page = r_client.get(reverse("genetics_genes")).content.decode()
    assert 'data-zalozka="klienti"' not in page and 'data-zalozka="geny"' in page

    # podstránky patří pod Další nastavení a vedou tam zpět
    for name in ("genetics_testing", "genetics_forbidden", "genetics_interactions", "genetics_guide"):
        page = client.get(reverse(name)).content.decode()
        assert "data-zpet-dalsi" in page and 'data-zalozka="dalsi"' in page, name


def test_priprava_ma_tri_kroky_a_vi_co_chybi(org):
    from apps.genetics.setup_views import setup_steps

    admin, client = _user(org, Role.ADMIN, "spravce")
    variant = _variant(org)
    assert [(s["title"], s["done"]) for s in setup_steps(admin)] == [
        ("Kdo za geny odpovídá", False), ("Jak laboratoř píše výsledky", False),
        ("Co zpráva o genech řekne", False)]
    page = client.get(reverse("genetics_genes")).content.decode()
    # bez garanta je jediné modré tlačítko na stránce Určit garanta
    assert "Za geny zatím nikdo neodpovídá" in page and page.count("btn-primary") == 1 + _header(page)
    client.post(reverse("genetics_setup_guarantors"), {"akce": "vsem", "osoba": admin.pk})
    assert setup_steps(admin)[0]["done"]
    page = client.get(reverse("genetics_genes")).content.decode()
    assert "Za geny zatím nikdo neodpovídá" not in page
    assert f"Začít: {variant.topic}" in page


def _header(page: str) -> int:
    """Modré tlačítko v horní liště (Individuální testování) k obsahu stránky nepatří."""
    return page.split("<main")[0].count("btn-primary")


def test_dalsi_nastaveni_nabizi_jen_co_ucet_smi(org):
    _, client = _user(org, Role.ADMIN, "spravce")
    page = client.get(reverse("genetics_more")).content.decode()
    for key in ("odpovednost", "laborator", "dotaznik", "testy", "kombinace", "vety", "vyzkum",
                "novy", "word", "prenos", "poznamky", "navod"):
        assert f'data-dalsi="{key}"' in page, key
    assert reverse("genetics_setup_guarantors") in page and "/admin/genetics/" not in page

    _, lab_client = _user(org, Role.LAB, "laborant")
    page = lab_client.get(reverse("genetics_more")).content.decode()
    for key in ("novy", "word", "prenos", "poznamky"):
        assert f'data-dalsi="{key}"' not in page, key
    # kdo za co odpovídá, vidí každý; mění to správce
    assert reverse("genetics_setup_guarantors") not in page and reverse("responsibilities") in page

    # metodička určená pro oblasti založí gen; Word je jen pro správce
    _, m_client = _editor(org)
    page = m_client.get(reverse("genetics_more")).content.decode()
    assert 'data-dalsi="novy"' in page and 'data-dalsi="poznamky"' in page
    assert 'data-dalsi="word"' not in page


def test_jeden_garant_pro_vsechny_geny(org):
    admin, client = _user(org, Role.ADMIN, "spravce")
    metodik, _ = _user(org, Role.LAB, "metodik")
    url = reverse("genetics_setup_guarantors")
    assert "vyberte kolegu" in client.get(url).content.decode()
    assert client.post(url, {"akce": "vsem", "osoba": metodik.pk}).url == reverse("genetics_genes")
    active = Domain.objects.filter(is_active=True)
    assert active.count() == metodik.guaranteed_domains.count() > 1
    # znovu otevřená stránka ví, že je to jeden člověk; vybraný je on
    assert client.get(url).context["single"] == metodik.pk
    # rozdělení po oblastech
    vykon = active.get(code="vykon")
    client.post(url, {f"garant_{d.pk}": [str(admin.pk if d == vykon else metodik.pk)] for d in active})
    assert set(vykon.guarantors.all()) == {admin} and client.get(url).context["single"] is None
    text = client.post(url, {"akce": "vsem", "osoba": "999"}, follow=True).content.decode()
    assert "Vyberte, kdo bude za geny odpovídat" in text and set(vykon.guarantors.all()) == {admin}


def test_garanty_nastavuje_spravce_formularem(org):
    admin, client = _user(org, Role.ADMIN, "spravce")
    metodik, lab_client = _user(org, Role.LAB, "metodik")
    _user(org, Role.COACH, "trener")
    url = reverse("genetics_setup_guarantors")
    assert lab_client.get(url).status_code == 403
    page = client.get(url)
    assert page.status_code == 200
    assert "trener" not in page.content.decode()  # garantem jen správce nebo diagnostik
    vykon = Domain.objects.get(code="vykon")
    assert client.post(url, {f"garant_{vykon.pk}": [str(metodik.pk), str(admin.pk)]}).status_code == 302
    assert set(vykon.guarantors.all()) == {metodik, admin}
    client.post(url, {})
    assert vykon.guarantors.count() == 0


# --- karty z Wordu --------------------------------------------------------------------

def test_karty_se_nahraji_z_wordu_v_aplikaci(org, tmp_path):
    _, client = _user(org, Role.ADMIN, "spravce")
    url = reverse("genetics_setup_cards")
    assert client.get(url).status_code == 200
    path = _docx(tmp_path / "karty.docx", KARTY)
    with path.open("rb") as handle:
        text = client.post(url, {"soubor": handle}, follow=True).content.decode()
    assert "Načteno" in text and "ACE / rs1799752" in text and "až je garant potvrdí" in text
    ace = GeneVariant.objects.get(rsid="rs1799752")
    assert ace.organization is None and ace.cards.count() == 2
    # gen je v seznamu, zpráva o něm zatím mlčí
    page = client.get(reverse("genetics_genes")).content.decode()
    assert 'data-gen="ACE"' in page and "zatím nic" in page
    # podruhé se nic nepřepíše
    with path.open("rb") as handle:
        text = client.post(url, {"soubor": handle}, follow=True).content.decode()
    assert "nepřepsáno" in text and GeneVariant.objects.filter(rsid="rs1799752").count() == 1
    # jiný soubor
    other = tmp_path / "poznamky.txt"
    other.write_text("x")
    with other.open("rb") as handle:
        text = client.post(url, {"soubor": handle}, follow=True).content.decode()
    assert "Vyberte soubor Word" in text
    # poškozený .docx
    broken = tmp_path / "rozbity.docx"
    broken.write_bytes(b"to neni zip")
    with broken.open("rb") as handle:
        text = client.post(url, {"soubor": handle}, follow=True).content.decode()
    assert "Soubor nejde načíst" in text


def test_zkusebni_provoz_nahrava_karty_stejne_jako_laborator(org, tmp_path, settings):
    settings.DEMO_MODE = True
    _, client = _user(org, Role.ADMIN, "spravce")
    url = reverse("genetics_setup_cards")
    assert 'name="soubor"' in client.get(url).content.decode()
    path = _docx(tmp_path / "karty.docx", KARTY)
    with path.open("rb") as handle:
        text = client.post(url, {"soubor": handle}, follow=True).content.decode()
    assert "Načteno" in text and GeneVariant.objects.filter(rsid="rs1799752").exists()


def test_nastaveni_pracoviste_jen_spravce(org):
    clients = [_user(org, Role.RESEARCHER, "vyzkumnik")[1], _user(org, Role.LAB, "laborant")[1],
               _editor(org)[1]]
    garant, g_client = _user(org, Role.LAB, "garant")
    Domain.objects.get(code="vykon").guarantors.add(garant)
    for client in clients + [g_client]:
        for name in ("genetics_setup_cards", "genetics_measurement_mode",
                     "genetics_setup_guarantors"):
            assert client.get(reverse(name)).status_code == 403, name
            assert client.post(reverse(name), {}).status_code == 403, name
        assert client.post(reverse("genetics_forbidden"), {"vety": "x"}).status_code == 403
    assert not GenePanel.objects.exists()


def test_zakazane_vety_na_jednom_miste(org):
    from apps.genetics.models import ForbiddenStatement

    _, client = _user(org, Role.ADMIN, "spravce")
    ForbiddenStatement.objects.create(card=None, text="jste univerzální typ", note="nedoloženo")
    client.post(reverse("genetics_forbidden"),
                {"vety": "jste univerzální typ\nmáte rychlá vlákna\n\n"})
    rows = list(ForbiddenStatement.objects.filter(card__isnull=True).order_by("pk"))
    assert [r.text for r in rows] == ["jste univerzální typ", "máte rychlá vlákna"]
    assert rows[0].note == "nedoloženo"           # poznámka se uložením neztratí


# --- návod ----------------------------------------------------------------------------------

def test_navod_je_v_aplikaci_a_v_o_aplikaci(org):
    _, client = _user(org, Role.LAB, "laborant")
    page = client.get(reverse("genetics_guide"))
    assert page.status_code == 200
    text = page.content.decode()
    assert "Jak genetika v aplikaci funguje" in text and "Kdo co dělá" in text
    assert "Příprava, jednou na začátku" in text and "Kdo za geny odpovídá" in text
    about = client.get(reverse("about")).content.decode()
    assert reverse("genetics_guide") in about and 'id="genetika"' in about
