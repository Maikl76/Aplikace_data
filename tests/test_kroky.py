"""
Kroky postupu (součástka {% steps %}): šipky mezi kroky a tlačítka kroků.

- mezi kroky je šipka (třídy postup-kroky / postup-krok, za hotovým krokem
  postup-krok-hotovo);
  od které šířky jsou kroky vedle sebe, sedí s mřížkou podle počtu kroků;
- tlačítko kroku, které vede na právě otevřenou stránku, ji znovu nenačítá,
  ale skočí na obsah pod postupem;
- v Metodice testování vede „Sestavit baterie“ na stránku Testy.
"""

import re

from django.urls import reverse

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


def test_postup_ma_sipky_a_sestavit_baterie_vede_na_testy(lab):  # noqa: F811
    admin = _client(lab["admin"])
    page = admin.get(reverse("sport_list")).content.decode()
    assert re.search(r'<ol class="postup-kroky grid [^"]*postup-od-sm gap-3">', page)
    assert page.count('<li class="postup-krok') == 6
    assert 'class="postup-krok postup-krok-hotovo' in page
    assert _button(page, "Sestavit baterie") == reverse("test_list")
    assert _button(page, "Testy") == reverse("test_list")

    # na stránce Testy by oba kroky jen znovu načetly stránku – skočí pod postup
    page = admin.get(reverse("test_list")).content.decode()
    assert _button(page, "Sestavit baterie") == "#za-postupem"
    assert _button(page, "Testy") == "#za-postupem"
    assert 'id="za-postupem"' in page
    assert "Do kterých baterií" in page                      # kde se test do baterie zařadí
    # krok s kotvou na stejné stránce zůstává kotvou
    page = admin.get(reverse("sport_list")).content.decode()
    assert _button(page, "Přidat") == reverse("sport_list") + "#pridat-sport"
