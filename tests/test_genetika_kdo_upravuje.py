"""
Kdo upravuje genové karty a co je jen pro správce (Kolegové → Přístup):

- genové karty (průvodce kartou, revize krok za krokem, odeslání garantovi, nová verze,
  kombinace variant) připravuje a upravuje jen správce, garant své oblasti a metodik,
  kterého správce pro oblast určil; laborant a výzkumník karty jen čtou;
- nový metodik, kterému správce ještě nepotvrdil přístup, karty neupravuje, ani když
  je pro oblast určený;
- panel laboratoře, karty z Wordu, měření ve zprávě, oblasti a garanti, Provoz a zálohy,
  kolegové a přenos jsou jen pro správce – ani pro garanta, ani pro metodika se všemi
  oprávněními;
- panel přístupů ukládá oblasti karet (jen metodikovi) a garanci (komukoli kromě
  výzkumníka), změnu zapíše do historie a tabulka Kolegové ji ukáže;
- migrace: stávající metodici dostanou všechny oblasti, aby rozdělaná práce běžela dál.
"""

import importlib
import re

from django.urls import reverse

from apps.core import access, colleagues
from apps.core.models import AuditLog, Role, User
from apps.genetics import services
from apps.genetics.models import Domain, GeneCard, GeneInteraction
from tests.test_genetika import _card, _editor, _user, _variant, org  # noqa: F401  (fixtura)


def test_kartu_upravuje_spravce_garant_sve_oblasti_a_urceny_metodik(org):  # noqa: F811
    vykon, kofein = Domain.objects.get(code="vykon"), Domain.objects.get(code="kofein")
    card = _card(_variant(org))                                    # ACTN3, oblast Výkon
    admin, a_client = _user(org, Role.ADMIN, "spravce")
    garant, g_client = _user(org, Role.LAB, "garant")              # garantem může být i laborant
    vykon.guarantors.add(garant)
    cizi_garant, cg_client = _user(org, Role.LAB, "garant_kofein")
    kofein.guarantors.add(cizi_garant)
    metodicka, m_client = _editor(org, "metodicka", domains=[vykon])
    jiny, j_client = _editor(org, "metodik_kofein", domains=[kofein])
    bez, b_client = _user(org, Role.METHODOLOGIST, "metodik_bez_oblasti")
    laborant, l_client = _user(org, Role.LAB, "laborant")
    _, r_client = _user(org, Role.RESEARCHER, "vyzkumnik")
    for user in (admin, garant, metodicka):
        assert services.may_edit_card(user, card), user.username
    for user in (cizi_garant, jiny, bez, laborant):
        assert not services.may_edit_card(user, card), user.username

    edit = reverse("genetics_card_edit", args=[card.pk])
    step = reverse("genetics_card_step", args=[card.pk, "vyroky"])
    task = reverse("genetics_review_task", args=[card.pk])
    action = reverse("genetics_card_action", args=[card.pk])
    detail = reverse("genetics_card", args=[card.pk])
    for name, client in (("spravce", a_client), ("garant", g_client), ("metodicka", m_client)):
        assert client.get(edit).status_code == 200, name
        assert client.get(task, follow=True).status_code == 200, name   # bez úkolů → souhrn
        page = client.get(detail).content.decode()
        # garant kartu rovnou potvrdí, ostatní mu ji předají
        button = "schvalit" if name == "garant" else "k_revizi"
        assert edit in page and f'value="{button}"' in page, name
        assert ('value="schvalit"' in page) == (name == "garant"), name
    for name, client in (("garant_kofein", cg_client), ("metodik_kofein", j_client),
                         ("metodik_bez_oblasti", b_client), ("laborant", l_client),
                         ("vyzkumnik", r_client)):
        assert client.get(edit).status_code == 403, name
        assert client.get(task).status_code == 403, name
        assert client.post(step, {"forbidden": "jste sprinter", "akce": "ulozit"}).status_code == 403
        assert client.post(action, {"akce": "k_revizi"}).status_code == 403, name
        page = client.get(detail)
        assert page.status_code == 200, name               # číst kartu smí každý v laboratoři
        text = page.content.decode()
        assert edit not in text and 'value="k_revizi"' not in text, name
        assert "Vy ne – upravuje správce, garant oblasti nebo metodik" in text, name
    card.refresh_from_db()
    assert card.status == GeneCard.Status.DRAFT and not card.forbidden_statements.exists()

    # Revize: metodik oblasti Kofein kartu Výkonu v přehledu nemá; laborant revizi nedělá.
    assert card in [r["card"] for r in m_client.get(reverse("genetics_review")).context["rows"]]
    assert card not in [r["card"] for r in j_client.get(reverse("genetics_review")).context["rows"]]
    assert l_client.get(reverse("genetics_review")).status_code == 403

    # Určená metodička kartu pošle garantovi, ale schválit ji nesmí – schvaluje garant.
    m_client.post(action, {"akce": "k_revizi"})
    card.refresh_from_db()
    assert card.status == GeneCard.Status.REVIEW
    response = m_client.post(action, {"akce": "schvalit"})
    assert response.status_code == 403 and "garant" in response.content.decode()

    # Kombinace variant: jen s variantou z oblasti, jejíž karty účet upravuje.
    ace = _variant(org, gene="ACE", rsid="rs1799752", genotypes=["II", "ID", "DD"],
                   genotype_aliases={})
    data = {"title": "ACE × ACTN3 – profil", "text": "Kombinace má slabý podklad.",
            "variants": [card.variant.rsid, ace.rsid], "status": "hypothesis"}
    new = reverse("genetics_interaction_new")
    assert l_client.get(new).status_code == 403
    text = j_client.post(new, data, follow=True).content.decode()
    assert "z oblasti, jejíž genové karty upravujete" in text and not GeneInteraction.objects.exists()
    assert m_client.post(new, data).status_code == 302
    inter = GeneInteraction.objects.get()
    assert j_client.get(reverse("genetics_interaction_edit", args=[inter.pk])).status_code == 403
    assert m_client.get(reverse("genetics_interaction_edit", args=[inter.pk])).status_code == 200


def test_novy_metodik_karty_neupravuje_dokud_spravce_nepotvrdi(org):  # noqa: F811
    card = _card(_variant(org))
    nova = colleagues.create_colleague(org, role=Role.METHODOLOGIST, first_name="Nová",
                                       last_name="Metodička")
    Domain.objects.get(code="vykon").card_editors.add(nova)
    assert access.waiting(nova) and not services.may_edit_card(nova, card)
    assert not services.may_manage_cards(nova)
    access.grant(nova, configured=True, reports_draft=True)
    assert services.may_edit_card(nova, card)


def test_spravu_pracoviste_ma_jen_spravce(org):  # noqa: F811
    garant, g_client = _user(org, Role.LAB, "garant")
    Domain.objects.get(code="vykon").guarantors.add(garant)
    metodicka, m_client = _editor(org)
    access.grant(metodicka, configured=True, **dict.fromkeys(access.FLAGS, True))  # vše, co jde
    urls = [reverse(name) for name in (
        "operations", "genetics_setup_cards", "genetics_setup_guarantors",
        "genetics_measurement_mode", "colleagues", "transfer_settings", "workplace_org")]
    for client in (g_client, m_client):
        for url in urls:
            assert client.get(url).status_code == 403, url
            assert client.post(url, {}).status_code == 403, url
    page = m_client.get(reverse("workplace")).content.decode()
    assert reverse("operations") not in page and "nastavuje správce" in page
    _, a_client = _user(org, Role.ADMIN, "spravce")
    assert a_client.get(reverse("operations")).status_code == 200
    assert reverse("operations") in a_client.get(reverse("workplace")).content.decode()


def test_panel_pristupu_urci_oblasti_karet_a_garanci(org):  # noqa: F811
    _, a_client = _user(org, Role.ADMIN, "spravce")
    vykon, kofein = Domain.objects.get(code="vykon"), Domain.objects.get(code="kofein")
    card = _card(_variant(org))
    kolega = colleagues.create_colleague(org, role=Role.METHODOLOGIST, first_name="Mirka",
                                         last_name="Metodická")
    url = reverse("colleague_access", args=[kolega.pk])
    page = a_client.get(url).content.decode()
    assert 'name="karty"' in page and 'name="garant"' in page and 'id="jen-spravce"' in page
    assert "Provoz a zálohy" in page and "Přístup zatím nikdo neměnil." in page
    a_client.post(url, {"role": Role.METHODOLOGIST, "rozsah": "vse", "metodiky": "vse",
                        "reports_draft": "on", "karty": [vykon.pk], "garant": [kofein.pk],
                        "akce": "ulozit"})
    assert list(kolega.card_domains.all()) == [vykon]
    assert list(kolega.guaranteed_domains.all()) == [kofein]
    assert services.may_edit_card(User.objects.get(pk=kolega.pk), card)
    log = AuditLog.objects.filter(detail__nastaveni="pristup",
                                  detail__kolega=kolega.get_username()).latest("timestamp")
    assert log.detail["karty"] == ["Výkon a trénink"] and log.detail["garant"] == ["Kofein"]
    page = a_client.get(url).content.decode()
    assert f'name="karty" value="{vykon.pk}" checked' in page           # i bez JavaScriptu
    assert f'name="garant" value="{kofein.pk}" checked' in page
    assert "Geny – smí navrhovat texty: Výkon a trénink" in page         # historie změn
    page = a_client.get(reverse("colleagues")).content.decode()
    row = re.search(rf'data-ucet="{kolega.get_username()}">(.*?)</tr>', page, re.S).group(1)
    assert "navrhuje: Výkon a trénink" in row and "garant: Kofein" in row

    # Laborant oblasti karet nedostane (jen garanci); výzkumník ani garanci.
    a_client.post(url, {"role": Role.LAB, "rozsah": "vse", "metodiky": "vse",
                        "karty": [vykon.pk, kofein.pk], "garant": [kofein.pk], "akce": "ulozit"})
    kolega = User.objects.get(pk=kolega.pk)
    assert kolega.role == Role.LAB and not kolega.card_domains.exists()
    assert list(kolega.guaranteed_domains.all()) == [kofein]
    assert not services.may_edit_card(kolega, card)                    # Výkon už neupravuje
    a_client.post(url, {"role": Role.RESEARCHER, "rozsah": "vse", "metodiky": "vse",
                        "garant": [kofein.pk], "akce": "ulozit"})
    assert not User.objects.get(pk=kolega.pk).guaranteed_domains.exists()


def test_migrace_urci_stavajici_metodiky_pro_vsechny_oblasti(org):  # noqa: F811
    from django.apps import apps

    metodik = User.objects.create(username="stary_metodik", organization=org,
                                  role=Role.METHODOLOGIST)
    laborant = User.objects.create(username="stary_laborant", organization=org, role=Role.LAB)
    vypnuty = User.objects.create(username="vypnuty", organization=org, role=Role.METHODOLOGIST,
                                  is_active=False)
    migration = importlib.import_module("apps.genetics.migrations.0009_urceni_metodici")
    migration.stavajici_metodici(apps, None)
    assert metodik.card_domains.count() == Domain.objects.count() > 0
    assert not laborant.card_domains.exists() and not vypnuty.card_domains.exists()
