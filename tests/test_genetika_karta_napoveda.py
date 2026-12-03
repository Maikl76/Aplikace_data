"""
Nápověda k sekcím stránky genové karty (najetí myší na nadpis, ⓘ): co sekce
znamená, jestli a kde se dá upravit (podle stavu karty a role) a s čím souvisí.
"""

import re

from django.urls import reverse

from apps.core.models import Role
from apps.genetics import card_help
from apps.genetics.models import ContextScenario, ForbiddenStatement, GeneCard
from tests.test_genetika import _user
from tests.test_genetika_revize import karta, org  # noqa: F401  (fixtury)


def _bubble(page: str, key: str) -> str:
    match = re.search(rf'data-napoveda="{key}">(.*?)</div>', page, re.S)
    assert match, f"chybí nápověda {key}"
    return re.sub(r"\s+", " ", match.group(1))


def test_kazda_sekce_karty_ma_napovedu_s_cestou_k_uprave(karta, org):  # noqa: F811
    card = karta["card"]
    card.review_priorities = "Ověřit velikost efektu."
    card.change_summary = "Texty v0.2 zmírněny."
    card.import_note = "Poznámka z hlavičky."
    card.save()
    ForbiddenStatement.objects.create(card=card, text="jste rozený sprinter")
    ContextScenario.objects.create(card=card, kind="questionnaire", statement="Lépe zvládám "
                                   "delší zátěž.")
    _, client = _user(org, Role.LAB, "laborant")
    page = client.get(reverse("genetics_card", args=[card.pk])).content.decode()

    keys = re.findall(r'data-napoveda="([a-z]+)"', page)
    assert sorted(keys) == sorted(card_help.SECTIONS)            # žádná sekce bez nápovědy
    for key in keys:
        bubble = _bubble(page, key)
        assert "Co to je:" in bubble and "Upravit:" in bubble and "Souvislosti:" in bubble
        assert f'aria-controls="napoveda-{key}"' in page and f'id="napoveda-{key}"' in page

    dukazy = _bubble(page, "dukazy")
    step = reverse("genetics_card_step", args=[card.pk, "zdroje"])
    assert f'Ano – <a class="link" href="{step}">krok 7 Zdroje a důkazy</a>.' in dukazy
    assert "ve zprávě pro lékaře je jako tabulka" in dukazy
    biologie = _bubble(page, "biologie")
    assert reverse("genetics_card_step", args=[card.pk, "gen"]) in biologie
    assert "krok 2 Co gen dělá" in biologie
    revize = _bubble(page, "revize")
    assert reverse("genetics_review_task", args=[card.pk]) in revize
    assert "vrátit v Souhrnu karty" in revize
    assert reverse("genetics_interactions") in _bubble(page, "interakce")
    for key in ("priority", "zmeny", "poznamka"):
        assert "V aplikaci ne" in _bubble(page, key)
    assert 'aria-label="Co znamená sekce Důkazy a přípustné závěry"' in page


def test_schvalena_a_puvodni_verze_rekne_kde_se_upravuje(karta, org):  # noqa: F811
    v1, v2 = karta["v1"], karta["card"]
    _, client = _user(org, Role.LAB, "laborant")

    # Původní znění: upravuje se rozpracovaná verze v2 – odkaz na ni.
    page = client.get(reverse("genetics_card", args=[v1.pk])).content.decode()
    biologie = _bubble(page, "biologie")
    assert "Tato verze ne – je to původní znění z podkladů, jen ke čtení." in biologie
    assert f'href="{reverse("genetics_card", args=[v2.pk])}">v2</a>' in biologie
    assert "krok 2" not in biologie

    # Schválená verze bez rozpracované: změna jen v nové verzi.
    GeneCard.objects.filter(pk=v2.pk).update(status=GeneCard.Status.APPROVED)
    page = client.get(reverse("genetics_card", args=[v2.pk])).content.decode()
    zdroje = _bubble(page, "zdroje")
    assert "schválená verze je neměnná" in zdroje and "Nová verze k revizi" in zdroje
    assert "Ano, i u schválené karty" in _bubble(page, "interakce")   # kombinace nejsou ve verzi
    assert 'data-napoveda="kontrola"' not in page                    # kontrola jen u návrhu


def test_kdo_kartu_neupravuje_dostane_kdo_ji_upravuje(karta):  # noqa: F811
    help_ = card_help.for_card(karta["card"], may_edit=False)
    assert help_["dukazy"]["upravit"] == "Upravuje správce, laborant nebo metodik."
    assert "odkaz" not in help_["dukazy"]
    assert help_["priority"]["upravit"].startswith("V aplikaci ne")
