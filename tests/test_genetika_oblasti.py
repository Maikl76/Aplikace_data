"""
Oblasti genetiky v aplikaci (Genetika → Oblasti a garanti): správce přidá,
upraví, vypne a zapne oblast a smaže vlastní prázdnou. Výchozí oblast jde
jen vypnout (aplikace ji při startu doplní), oblast s kartami nejde vypnout
ani smazat – karty by zůstaly bez garanta.
"""

import pytest
from cryptography.fernet import Fernet
from django.urls import reverse

from apps.catalog.models import MetricDef, TestFamily
from apps.core.models import Organization, Role
from apps.genetics.models import Domain, GeneVariant
from apps.genetics.seed import seed_domains
from tests.test_genetika import _card, _user, _variant


@pytest.fixture
def org(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    settings.GENETICS_ENCRYPTION_KEY = Fernet.generate_key().decode()
    seed_domains()
    return Organization.objects.create(name="FTVS", short_name="ftvs")


def test_spravce_prida_a_upravi_oblast(org):
    _, client = _user(org, Role.ADMIN, "spravce")
    vyska = MetricDef.objects.create(code="vyska_v", name="Výška výskoku",
                                     family=TestFamily.FORCE_PLATE, unit="cm")
    page = client.get(reverse("genetics_setup_guarantors")).content.decode()
    assert "Krok 1 · Oblasti a garanti" in page and reverse("genetics_domain_new") in page
    assert page.count("Upravit oblast") >= Domain.objects.filter(is_active=True).count()

    # stejný režim měření ve zprávě jako ostatní oblasti
    Domain.objects.update(show_measurements=False)
    response = client.post(reverse("genetics_domain_new"), {
        "nazev": "Výživa a hydratace", "popis": "Příjem tekutin a energie.", "poradi": "7",
        "ukazatele": [str(vyska.pk)], "unava": "on"})
    assert response.url == reverse("genetics_setup_guarantors")
    domain = Domain.objects.get(name="Výživa a hydratace")
    assert (domain.code, domain.organization, domain.order) == ("vyziva_a_hydratace", org, 7)
    assert list(domain.metrics.all()) == [vyska] and domain.uses_fatigue
    assert not domain.show_measurements and domain.is_active
    page = client.get(reverse("genetics_setup_guarantors")).content.decode()
    assert "Výživa a hydratace" in page and f"garant_{domain.pk}" in page
    assert "Výživa a hydratace" in client.get(reverse("genetics_card_new")).content.decode()

    client.post(reverse("genetics_domain_edit", args=[domain.pk]), {
        "nazev": "Výživa", "popis": "", "poradi": "2"})
    domain.refresh_from_db()
    assert (domain.name, domain.order, domain.uses_fatigue, domain.metrics.count()) == (
        "Výživa", 2, False, 0)
    # stejný název podruhé nejde
    client.post(reverse("genetics_domain_new"), {"nazev": "výživa"})
    assert Domain.objects.filter(name__iexact="výživa").count() == 1


def test_oblast_s_kartami_nejde_vypnout_ani_smazat(org):
    _, client = _user(org, Role.ADMIN, "spravce")
    client.post(reverse("genetics_domain_new"), {"nazev": "Výživa", "poradi": "7"})
    vlastni = Domain.objects.get(name="Výživa")
    variant = _variant(org, gene="MCM6", rsid="rs4988235", domain=vlastni.code)
    _card(variant)
    url = reverse("genetics_domain_edit", args=[vlastni.pk])
    page = client.get(url).content.decode()
    assert "Karty v oblasti (1)" in page and "MCM6" in page and "přesunout (krok Varianta)" in page
    for action in ("vypnout", "smazat"):
        client.post(url, {"akce": action})
        vlastni.refresh_from_db()
        assert vlastni.is_active
    # po přesunu karty jinam jde vypnout, zapnout i smazat
    GeneVariant.objects.filter(pk=variant.pk).update(domain=Domain.objects.get(code="laktoza"))
    client.post(url, {"akce": "vypnout"})
    vlastni.refresh_from_db()
    assert not vlastni.is_active
    page = client.get(reverse("genetics_setup_guarantors")).content.decode()
    assert "Vypnuté oblasti" in page and f"garant_{vlastni.pk}" not in page
    assert "Výživa" not in client.get(reverse("genetics_card_new")).content.decode()
    client.post(url, {"akce": "zapnout"})
    vlastni.refresh_from_db()
    assert vlastni.is_active
    client.post(url, {"akce": "smazat"})
    assert not Domain.objects.filter(pk=vlastni.pk).exists()


def test_vychozi_oblast_jde_jen_vypnout_a_upravuje_jen_spravce(org):
    admin, client = _user(org, Role.ADMIN, "spravce")
    kofein = Domain.objects.get(code="kofein")
    url = reverse("genetics_domain_edit", args=[kofein.pk])
    page = client.get(url).content.decode()
    assert "výchozí" in page and "Smazat oblast" not in page
    client.post(url, {"akce": "smazat"})
    assert Domain.objects.filter(pk=kofein.pk).exists()
    client.post(url, {"akce": "vypnout"})
    kofein.refresh_from_db()
    assert not kofein.is_active
    seed_domains()                      # start aplikace oblast nezapne ani nezaloží podruhé
    kofein.refresh_from_db()
    assert not kofein.is_active and Domain.objects.filter(code="kofein").count() == 1

    _, lab_client = _user(org, Role.LAB, "laborant")
    assert lab_client.get(url).status_code == 403
    assert lab_client.post(reverse("genetics_domain_new"), {"nazev": "X"}).status_code == 403
    assert not Domain.objects.filter(name="X").exists()
