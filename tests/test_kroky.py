"""
Kroky postupu (součástka {% steps %}): šipky mezi kroky a tlačítka kroků.

- mezi kroky je šipka (třídy postup-kroky / postup-krok, za hotovým krokem
  postup-krok-hotovo);
  od které šířky jsou kroky vedle sebe, sedí s mřížkou podle počtu kroků;
- tlačítko kroku, které vede na právě otevřenou stránku, ji znovu nenačítá,
  ale skočí na obsah pod postupem;
- v postupu metodika sportu krok Baterie (Přidat testy) skočí na kartu prvního
  sportu nebo zaměření bez testů – baterie vzniká na stejné stránce přidáním
  testů; když testy mají všechny, Upravit baterie vede na sporty. Stránka Testy
  má postup metodika testu (bez baterie).
"""

import re

from django.urls import reverse

from apps.catalog.models import BatteryItem, Protocol, TestBattery
from apps.core.steps import arrow_class, grid_class
from tests.test_pristupy import _client, lab  # noqa: F401  (fixtura)


def _button(page: str, label: str) -> str:
    found = re.search(r'<a href="([^"]+)" class="btn btn-sm self-start[^"]*">' + label + "</a>",
                      page)
    assert found, label
    return found.group(1)


def test_sipky_sedi_s_mrizkou():
    assert arrow_class(1) == ""
    for count in range(2, 10):
        width = arrow_class(count).removeprefix("postup-od-")
        # od této šířky má mřížka víc sloupců (jinak by šipka doprava mířila do prázdna)
        assert f"{width}:grid-cols-" in grid_class(count).split()[0], count


def test_postup_ma_sipky_a_baterie_se_skladaji_u_zamereni(lab):  # noqa: F811
    admin = _client(lab["admin"])
    page = admin.get(reverse("sport_list")).content.decode()
    assert re.search(r'<ol class="postup-kroky grid [^"]*postup-od-sm gap-3">', page)
    assert page.count('<li class="postup-krok') == 6
    assert 'class="postup-krok postup-krok-hotovo' in page
    # baterie vzniká přidáním testů na kartě – krok skočí na první kartu bez testů
    sports_url = reverse("sport_list")
    assert _button(page, "Přidat testy") == sports_url + "#zamereni-florbal"
    assert 'id="zamereni-florbal"' in page
    assert "Bez testů: Florbal, Hokej." in page
    assert _button(page, "Přidat") == sports_url + "#pridat-sport"     # kotva zůstává kotvou

    # na stránce Testy postup metodika testu: krok Testy by stránku jen znovu načetl –
    # skočí pod postup; baterie tu krokem není (vybírá je metodik sportu)
    page = admin.get(reverse("test_list")).content.decode()
    assert _button(page, "Druhy testů") == reverse("test_kinds")
    assert _button(page, "Testy") == "#za-postupem" and 'id="za-postupem"' in page
    assert ">Přidat testy</a>" not in page
    assert "Do kterých baterií" in page

    # když mají testy všechny, krok je hotový a vede na sporty
    protocol = Protocol.objects.get(code="cmj")
    for sport in (lab["florbal"], lab["hokej"]):
        battery = TestBattery.objects.create(organization=lab["org"], sport=sport)
        BatteryItem.objects.create(battery=battery, protocol=protocol, order=1)
    page = admin.get(sports_url).content.decode()
    assert _button(page, "Upravit baterie") == sports_url + "#sporty"
    assert "Každý sport i zaměření má v baterii testy." in page
