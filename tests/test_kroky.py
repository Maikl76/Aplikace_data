"""
Kroky postupu (součástka {% steps %}): šipky mezi kroky a tlačítka kroků.

- mezi kroky je šipka (třídy postup-kroky / postup-krok, za hotovým krokem
  postup-krok-hotovo);
  od které šířky jsou kroky vedle sebe, sedí s mřížkou podle počtu kroků;
- tlačítko kroku, které vede na právě otevřenou stránku, ji znovu nenačítá,
  ale skočí na obsah pod postupem;
- stránky metodiky (Sporty, Testy, Normy, MDC, Pravidla…) postup nemají: co je na řadě,
  říká produkt a jeho čtyři otázky (docs/metodika.md); baterie se skládají na kartě sportu.
"""

import re

from django.template import Context, Template
from django.test import RequestFactory
from django.urls import reverse

from apps.core.steps import arrow_class, grid_class, step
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


def test_postup_ma_sipky_a_neznovu_nenacita_otevrenou_stranku(lab):  # noqa: F811
    admin = _client(lab["admin"])
    response = admin.get(reverse("workplace"))
    page = response.content.decode()
    assert re.search(r'<ol class="postup-kroky grid [^"]*postup-od-[a-z0-9]+ gap-3">', page)
    assert page.count('<li class="postup-krok') == len(response.context["steps"]) > 5
    assert _button(page, "Kolegové") == reverse("colleagues")
    # krok, který vede na otevřenou stránku, skočí pod postup; kotva zůstává kotvou
    request = RequestFactory().get("/import/")
    request.user = lab["admin"]
    html = Template('{% load ui %}{% steps steps heading="Postup" %}').render(Context({
        "request": request, "user": lab["admin"], "steps": [
            step(1, "Tady", False, "", url="/import/", button="Nahrát"),
            step(2, "Kotva", False, "", url="/import/#dole", button="Dolů")]}))
    assert _button(html, "Nahrát") == "#za-postupem" and 'id="za-postupem"' in html
    assert _button(html, "Dolů") == "/import/#dole"


def test_stranky_metodiky_nemaji_vlastni_postup(lab):  # noqa: F811
    admin = _client(lab["admin"])
    for name in ("sport_list", "test_list", "mdc_settings", "norms_settings", "rules_settings",
                 "client_texts", "questionnaires_settings", "article_list", "products",
                 "method_settings", "responsibilities"):
        assert "data-asist-postup" not in admin.get(reverse(name)).content.decode(), name
    # baterie vzniká přidáním testů na kartě sportu
    page = admin.get(reverse("sport_list")).content.decode()
    assert 'id="zamereni-florbal"' in page and 'id="pridat-sport"' in page
