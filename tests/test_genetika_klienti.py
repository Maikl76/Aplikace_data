"""
Klienti genetiky: seznam, kdo na co čeká, a tři kroky – souhlas, výsledek z laboratoře, zpráva
(apps/genetics/clients.py, client_views.py). Jedna otázka na klienta: hlavní cíl.
"""

from datetime import date

import pytest
from cryptography.fernet import Fernet
from django.urls import reverse

from apps.core.models import Organization, Role
from apps.genetics import clients, notation, services
from apps.genetics.models import (
    Domain,
    GeneCard,
    GenePanel,
    GeneticClient,
    GeneticSample,
    Genotype,
    GenotypeText,
    PanelItem,
    Recommendation,
)
from apps.genetics.seed import seed_domains, seed_questionnaire
from apps.measurements.models import QuestionnaireResponse
from apps.reports import waiting
from apps.reports.models import Report
from apps.subjects.models import Consent
from tests.test_genetika import _subject, _user, _variant


@pytest.fixture
def org(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    settings.GENETICS_ENCRYPTION_KEY = Fernet.generate_key().decode()
    seed_domains()
    seed_questionnaire()
    return Organization.objects.create(name="FTVS", short_name="ftvs")


def _approved(variant, by, **texts):
    card = GeneCard.objects.create(variant=variant, status=GeneCard.Status.DRAFT,
                                   biology_client=f"Co dělá {variant.gene}.",
                                   limitations=f"Co {variant.gene} neřekne.")
    for order, genotype in enumerate(variant.genotypes):
        card.genotype_texts.create(genotype=genotype, order=order,
                                   client_text=texts.get(genotype, f"{variant.gene} {genotype}."))
    services.approve(card, by=by)
    return card


@pytest.fixture
def lab(org):
    """Dva připravené geny (jeden se zápisem RR/RX/XX), laborant s genetikou a dospělý klient."""
    garant, _ = _user(org, Role.METHODOLOGIST, "garant")
    laborant, client = _user(org, Role.LAB, "laborant")
    for domain in Domain.objects.all():
        domain.guarantors.add(garant)
    actn3 = _variant(org, subtitle="Síla a výbušnost", order=1)
    cyp = _variant(org, gene="CYP1A2", rsid="rs762551", domain="kofein", order=2,
                   genotypes=["AA", "AC", "CC"], genotype_aliases={}, subtitle="Kofein")
    panel = GenePanel.objects.create(organization=org, code="p", name="Panel", provider="Lab XY")
    for order, variant in enumerate((actn3, cyp)):
        item = PanelItem.objects.create(panel=panel, variant=variant, order=order)
        form = notation.forms(variant)[1 if variant == actn3 else 0]
        notation.confirm(item, form, by=garant)
    cards = {v.gene: _approved(v, garant) for v in (actn3, cyp)}
    subject = _subject(org, "FTVS-0001", birth=date(1998, 5, 1))
    return {"org": org, "garant": garant, "laborant": laborant, "client": client, "panel": panel,
            "actn3": actn3, "cyp": cyp, "cards": cards, "subject": subject,
            "url": clients.url(subject)}


def _result(lab, **changes):
    data = {"akce": "vysledek", "patri": "1", f"g_{lab['actn3'].pk}": "RX",
            f"g_{lab['cyp'].pk}": "AC", **changes}
    return lab["client"].post(f"{lab['url']}?krok=vysledek", data)


def _ready(lab):
    """Klient se souhlasem a potvrzeným výsledkem – na řadě je zpráva."""
    lab["client"].post(lab["url"], {"akce": "souhlas"})
    _result(lab)
    return lab["subject"].genetic_samples.get(status=GeneticSample.Status.VERIFIED)


# --- celá cesta ------------------------------------------------------------------------------

def test_od_pridani_po_vydanou_zpravu(lab):
    client, subject = lab["client"], lab["subject"]
    page = client.get(reverse("genetics_clients")).content.decode()
    assert "Zatím nikdo" in page and "FTVS-0001" in page           # v nabídce k přidání
    response = client.post(reverse("genetics_clients"), {"klient": subject.pk})
    assert response.url == lab["url"]

    page = client.get(lab["url"]).content.decode()
    assert "Mám podepsaný souhlas" in page and 'data-krok-stranka="souhlas"' in page
    assert client.post(lab["url"], {"akce": "souhlas"}).url == f"{lab['url']}?krok=vysledek"

    # nabídka je ve tvaru, jaký píše laboratoř
    page = client.get(f"{lab['url']}?krok=vysledek").content.decode()
    for lab_text in ("RR", "RX", "XX", "AA", "AC"):
        assert f'value="{lab_text}"' in page
    assert _result(lab).url == f"{lab['url']}?krok=zprava"
    sample = subject.genetic_samples.get()
    assert sample.status == GeneticSample.Status.VERIFIED and sample.verified_by == lab["laborant"]
    assert sample.provider == "Lab XY"
    genotype = sample.genotypes.get(variant=lab["actn3"])
    assert genotype.raw == "RX" and genotype.value == "CT"

    page = client.get(f"{lab['url']}?krok=zprava").content.decode()
    assert "hlavní cíl?" in page and "ACTN3 CT." in page and "Vydat zprávu" in page
    response = client.post(f"{lab['url']}?krok=zprava", {"akce": "vydat", "cil": "vytrvalost"})
    assert response.url == f"{lab['url']}?krok=zprava"
    report = Report.objects.get()
    assert report.status == Report.Status.RELEASED and report.released_by == lab["laborant"]
    assert report.audience == "sportovec" and report.summary == ""
    assert report.snapshot["genetika"]["cil"]["kod"] == "vytrvalost"
    assert subject.genetic_client.goal == "vytrvalost"

    page = client.get(f"{lab['url']}?krok=zprava").content.decode()
    assert "Zpráva je vydaná" in page and report.report_number in page
    page = client.get(reverse("genetics_clients")).content.decode()
    assert "zpráva vydaná" in page and "Otevřít" in page


def test_seznam_radi_podle_toho_co_chybi(org, lab):
    """Nejdřív ten, komu chybí nejmíň; hotoví a s odvolaným souhlasem na konci."""
    from apps.genetics.clients import add

    people = {}
    for number, (key, birth) in enumerate((("bez_souhlasu", date(1990, 1, 1)),
                                           ("ceka", date(1991, 1, 1)), ("odvolal", date(1992, 1, 1)),
                                           ("dite", date(2015, 1, 1))), start=2):
        people[key] = _subject(org, f"FTVS-000{number}", birth=birth)
        add(lab["laborant"], people[key])
    services.grant_consent(people["ceka"], by=lab["laborant"])
    services.grant_consent(people["odvolal"], by=lab["laborant"])
    services.revoke_consent(people["odvolal"], by=lab["laborant"])
    _ready(lab)
    rows = clients.clients(lab["laborant"])
    assert [(c.subject.code, c.status, c.button) for c in rows] == [
        ("FTVS-0001", "zbývá vydat zprávu", "Vydat zprávu"),
        ("FTVS-0003", "čeká na výsledek z laboratoře", "Opsat výsledek"),
        ("FTVS-0002", "chybí souhlas", "Zapsat souhlas"),
        ("FTVS-0005", "genetika je jen pro dospělé", "Otevřít"),
        ("FTVS-0004", "souhlas odvolaný", "Otevřít")]
    assert [c.waiting for c in rows] == [True, True, True, False, False]
    page = lab["client"].get(reverse("genetics_clients")).content.decode()
    assert page.split("<main")[1].count("btn-primary") == 1        # modré je jen u prvního na řadě


def test_klient_se_souhlasem_z_portalu_je_v_seznamu_sam(org, lab):
    services.grant_consent(lab["subject"], by=None, note="uděleno v účtu klienta")
    assert [c.subject for c in clients.clients(lab["laborant"])] == [lab["subject"]]
    page = lab["client"].get(f"{lab['url']}?krok=souhlas").content.decode()
    assert "Souhlas dal klient sám v portálu" in page


# --- 1. souhlas ----------------------------------------------------------------------------------

def test_vyrazeny_sportovec_na_nic_neceka(org, lab):
    """Po výmazu osobních údajů zmizí ze seznamu i z nabídky; vydané dokumenty jdou otevřít dál."""
    from apps.subjects.services import anonymize

    services.grant_consent(lab["subject"], by=lab["laborant"])
    assert [c.subject for c in clients.clients(lab["laborant"])] == [lab["subject"]]
    anonymize(lab["subject"])
    assert clients.clients(lab["laborant"]) == [] == clients.candidates(lab["laborant"])
    assert lab["client"].get(lab["url"]).status_code == 200


def test_bez_souhlasu_se_dal_nejde(lab):
    page = lab["client"].get(f"{lab['url']}?krok=vysledek").content.decode()
    assert 'data-krok-stranka="souhlas"' in page
    response = _result(lab)
    assert response.url == f"{lab['url']}?krok=souhlas" and not GeneticSample.objects.exists()


def test_bez_data_narozeni_nabidne_doplneni(org, lab):
    from apps.subjects.models import Subject

    unknown = Subject.objects.create(organization=org, code="FTVS-0009")
    page = lab["client"].get(clients.url(unknown)).content.decode()
    assert "Doplnit datum narození" in page and "Mám podepsaný souhlas" not in page
    assert clients.add(lab["laborant"], unknown).button == "Doplnit datum"


def test_odvolany_souhlas_smaze_vysledky_i_cil(lab):
    _ready(lab)
    lab["client"].post(f"{lab['url']}?krok=zprava", {"akce": "vydat", "cil": "zdravi"})
    lab["client"].post(lab["url"], {"akce": "odvolat"})
    assert not Genotype.objects.exists()
    client = GeneticClient.objects.get(subject=lab["subject"])
    assert client.goal == "" and client.goal_at is None
    assert Report.objects.get().status == Report.Status.RELEASED       # dokument zůstává
    page = lab["client"].get(lab["url"]).content.decode()
    assert "Dřívější souhlas klient odvolal" in page and "ACTN3" not in page


def test_omylem_pridaneho_klienta_jde_odebrat_jen_bez_zaznamu(lab):
    lab["client"].post(reverse("genetics_clients"), {"klient": lab["subject"].pk})
    assert "odebrat ze seznamu" in lab["client"].get(lab["url"]).content.decode()
    lab["client"].post(lab["url"], {"akce": "souhlas"})
    assert "odebrat ze seznamu" not in lab["client"].get(f"{lab['url']}?krok=souhlas").content.decode()
    lab["client"].post(lab["url"], {"akce": "odebrat"})
    assert GeneticClient.objects.count() == 1
    Consent.objects.all().delete()
    assert lab["client"].post(lab["url"], {"akce": "odebrat"}).url == reverse("genetics_clients")
    assert GeneticClient.objects.count() == 0


# --- 2. výsledek ------------------------------------------------------------------------------------

def test_vysledek_chce_kazdy_gen_a_potvrzeni_ze_patri_klientovi(lab):
    lab["client"].post(lab["url"], {"akce": "souhlas"})
    page = _result(lab, **{f"g_{lab['cyp'].pk}": ""}).content.decode()
    assert "Vyberte výsledek ještě u: Kofein" in page
    assert 'value="RX" required checked' in page                 # co je vybrané, zůstane
    page = _result(lab, **{f"g_{lab['cyp'].pk}": "XY"}).content.decode()
    assert "Vyberte výsledek ještě u: Kofein" in page            # podvržený zápis se neuloží
    page = _result(lab, patri="").content.decode()
    assert "Potvrďte, že výsledek patří" in page
    page = _result(lab, **{f"g_{v.pk}": "-" for v in (lab["actn3"], lab["cyp"])}).content.decode()
    assert "aspoň jeden gen" in page
    assert not GeneticSample.objects.exists()
    _result(lab, **{f"g_{lab['cyp'].pk}": "-"})
    sample = GeneticSample.objects.get()
    assert sample.genotypes.get(variant=lab["cyp"]).quality == Genotype.Quality.MISSING


def test_bez_potvrzeneho_zapisu_se_gen_neopisuje(lab):
    lab["client"].post(lab["url"], {"akce": "souhlas"})
    PanelItem.objects.filter(variant=lab["cyp"]).update(confirmed_at=None)
    page = lab["client"].get(f"{lab['url']}?krok=vysledek").content.decode()
    assert f'name="g_{lab["cyp"].pk}"' not in page and "Zatím nejde opsat: Kofein" in page
    PanelItem.objects.update(confirmed_at=None)
    page = lab["client"].get(f"{lab['url']}?krok=vysledek").content.decode()
    assert "jednou potvrdit, jak laboratoř výsledky píše" in page and "data-ulozit" not in page
    _result(lab)
    assert not GeneticSample.objects.exists()


def _il6(org, lab, **panel_item):
    """Třetí gen, u kterého opačné vlákno DNA dá stejná písmena (C/G); text potvrzený."""
    gene = _variant(org, gene="IL6", rsid="rs1800795", domain="regenerace", order=3,
                    genotypes=["CC", "CG", "GG"], genotype_aliases={}, subtitle="Regenerace")
    lab["cards"]["IL6"] = _approved(gene, lab["garant"])
    return gene, PanelItem.objects.create(panel=lab["panel"], variant=gene, order=3, **panel_item)


def test_gen_bez_potvrzeneho_zapisu_ceka_a_netvrdi_se_ze_na_vysledku_chybi(org, lab):
    gene, item = _il6(org, lab)
    sample = _ready(lab)                                          # opsané jsou jen dva geny
    assert not sample.genotypes.filter(variant=gene).exists()
    page = lab["client"].get(f"{lab['url']}?krok=zprava").content.decode()
    assert "Do zprávy zatím nejde: Regenerace." in page
    assert "Výsledek těchto genů laboratoř teprve zpracovává: Regenerace." in page
    assert "Na výsledku z laboratoře chybí" not in page
    page = lab["client"].get(f"{lab['url']}?krok=vysledek").content.decode()
    assert "Zatím není potvrzené, jak laboratoř píše: Regenerace." in page
    # po potvrzení zápisu stránka sama nabídne doplnění
    notation.confirm(item, notation.forms(gene)[0], by=lab["garant"])
    page = lab["client"].get(f"{lab['url']}?krok=vysledek").content.decode()
    assert "Ještě není opsáno: Regenerace." in page and "Zatím není potvrzené" not in page
    _result(lab, **{f"g_{gene.pk}": "-"})                          # teprve teď „není na výsledku“
    page = lab["client"].get(f"{lab['url']}?krok=zprava").content.decode()
    assert "Na výsledku z laboratoře chybí: Regenerace." in page and "data-ceka" not in page


def test_drive_opsany_vysledek_s_nejistym_vlaknem_se_nevylozi(org, lab):
    """Výsledek z doby před potvrzováním: CC může být i GG – zpráva počká na odpověď laboratoře."""
    gene, item = _il6(org, lab)
    services.grant_consent(lab["subject"], by=lab["laborant"])
    services.record_sample(lab["subject"], lab["panel"], by=lab["laborant"], data={}, verified=True,
                           genotypes={lab["actn3"].pk: "RX", lab["cyp"].pk: "AC", gene.pk: "CC"})
    url = f"{lab['url']}?krok=zprava"
    page = lab["client"].get(url).content.decode()
    assert "IL6 CC." not in page and "Do zprávy zatím nejde: Regenerace." in page
    # dokud není potvrzené nic, stránka výsledku nevypisuje všechny geny
    PanelItem.objects.update(confirmed_at=None)
    page = lab["client"].get(f"{lab['url']}?krok=vysledek").content.decode()
    assert "Zatím není potvrzené, jak laboratoř výsledky píše." in page
    # laboratoř čte opačné vlákno a zápis byl nastavený špatně: dřívější výsledek se přečte znovu
    opposite = next(f for f in notation.forms(gene) if f.key == "opacne")
    assert notation.confirm(item, opposite, by=lab["garant"], reread=True) == 1
    page = lab["client"].get(url).content.decode()
    assert "IL6 GG." in page and "IL6 CC." not in page and "data-ceka" not in page


def test_oprava_nezahodi_vysledek_vypnuteho_genu(lab):
    _ready(lab)
    lab["cyp"].is_active = False
    lab["cyp"].save()
    assert _result(lab, **{f"g_{lab['actn3'].pk}": "XX"}).status_code == 302
    current = clients.for_subject(lab["laborant"], lab["subject"]).usable
    assert {g.variant.gene: g.value for g in current.genotypes.all()} == {
        "ACTN3": "TT", "CYP1A2": "AC"}
    lab["cyp"].is_active = True
    lab["cyp"].save()
    page = lab["client"].get(f"{lab['url']}?krok=vysledek").content.decode()
    assert "Ještě není opsáno" not in page


def test_vysledek_z_nepouzivaneho_panelu_jde_opsat_znovu(org, lab):
    """Po výměně panelu by odkaz na potvrzení zápisu nikam nevedl – nabídne se nový opis."""
    _ready(lab)
    PanelItem.objects.filter(variant=lab["cyp"]).update(confirmed_at=None)
    GenePanel.objects.update(is_active=False)
    new = GenePanel.objects.create(organization=org, code="p2", name="Nový panel")
    for order, gene in enumerate((lab["actn3"], lab["cyp"])):
        item = PanelItem.objects.create(panel=new, variant=gene, order=order)
        notation.confirm(item, notation.forms(gene)[1 if order == 0 else 0], by=lab["garant"])
    page = lab["client"].get(f"{lab['url']}?krok=vysledek").content.decode()
    assert "z panelu, který se už nepoužívá" in page and "Potvrdit zápis" not in page
    _result(lab)
    current = clients.for_subject(lab["laborant"], lab["subject"]).usable
    assert current.panel == new
    page = lab["client"].get(f"{lab['url']}?krok=vysledek").content.decode()
    assert "se už nepoužívá" not in page


def test_oprava_opisu_nahradi_puvodni_vysledek(lab):
    first = _ready(lab)
    page = lab["client"].get(f"{lab['url']}?krok=vysledek").content.decode()
    assert "Výsledek je zapsaný" in page and "RX" in page and "v kartě CT (RX)" in page
    page = lab["client"].get(f"{lab['url']}?krok=vysledek&oprava=1").content.decode()
    assert 'value="RX" required checked' in page
    _result(lab, **{f"g_{lab['actn3'].pk}": "XX"})
    first.refresh_from_db()
    assert first.status == GeneticSample.Status.INVALID and "nahrazeno" in first.invalid_reason
    current = clients.for_subject(lab["laborant"], lab["subject"]).usable
    assert current != first and current.genotypes.get(variant=lab["actn3"]).value == "TT"


def test_drive_zapsany_neovereny_vysledek_staci_potvrdit(lab):
    """Vzorek z doby, kdy bylo ověření zvláštní krok."""
    services.grant_consent(lab["subject"], by=lab["laborant"])
    sample = services.record_sample(lab["subject"], lab["panel"], by=lab["laborant"], data={},
                                    genotypes={lab["actn3"].pk: "RX", lab["cyp"].pk: "AC"})
    client = clients.for_subject(lab["laborant"], lab["subject"])
    assert client.status == "výsledek čeká na potvrzení" and client.button == "Potvrdit výsledek"
    page = lab["client"].get(lab["url"]).content.decode()
    assert "Patří tenhle výsledek tomuto klientovi?" in page
    lab["client"].post(lab["url"], {"akce": "potvrdit", "vzorek": sample.pk})
    sample.refresh_from_db()
    assert sample.is_usable and sample.verified_by == lab["laborant"]
    other = services.record_sample(lab["subject"], lab["panel"], by=lab["laborant"], data={},
                                   genotypes={lab["actn3"].pk: "RR"})
    lab["client"].post(lab["url"], {"akce": "nepatri", "vzorek": other.pk})
    other.refresh_from_db()
    assert other.status == GeneticSample.Status.INVALID


def test_pozdeji_zapnuty_gen_nabidne_doplneni_vysledku(org, lab):
    _ready(lab)
    fto = _variant(org, gene="FTO", rsid="rs9939609", domain="hmotnost", order=3,
                   genotypes=["TT", "AT", "AA"], genotype_aliases={}, subtitle="Chuť k jídlu")
    item = PanelItem.objects.create(panel=lab["panel"], variant=fto, order=5)
    notation.confirm(item, notation.forms(fto)[0], by=lab["garant"])
    page = lab["client"].get(f"{lab['url']}?krok=vysledek").content.decode()
    assert "Ještě není opsáno: Chuť k jídlu" in page


# --- 3. zpráva ----------------------------------------------------------------------------------------

def test_ukazka_podle_cile_nic_neulozi(org, lab):
    from apps.catalog.models import Protocol

    protocol = Protocol.objects.create(organization=org, code="spiro", name="Spiroergometrie")
    card = lab["cards"]["ACTN3"]
    Recommendation.objects.create(card=card, kind="training", basis="measurement", order=0,
                                  text="Doplňte spiroergometrii.", protocol=protocol,
                                  goals=["vytrvalost"])
    from apps.genetics import answers

    answers_now = answers.records(card)
    answers_now["dop"]["otisk"] = answers.fingerprint(card, "dop")
    card.answers = answers_now
    card.save()
    _ready(lab)
    url = f"{lab['url']}?krok=zprava"
    page = lab["client"].post(url, {"nahled": "1", "cil": "vytrvalost"}).content.decode()
    assert "Pro váš cíl dává smysl doplnit" in page and "Doplňte spiroergometrii." in page
    page = lab["client"].post(url, {"nahled": "1", "cil": "zdravi"}).content.decode()
    assert "Doplňte spiroergometrii." not in page and "ACTN3 CT." in page
    assert not GeneticClient.objects.filter(subject=lab["subject"]).exclude(goal="").exists()
    assert not Report.objects.exists()


def test_bez_cile_nebo_s_prazdnou_zpravou_se_nevyda(lab):
    _ready(lab)
    url = f"{lab['url']}?krok=zprava"
    page = lab["client"].post(url, {"akce": "vydat", "cil": ""}).content.decode()
    assert "Vyberte jeden z nabízených cílů" in page and not Report.objects.exists()
    GeneCard.objects.update(status=GeneCard.Status.DRAFT)
    page = lab["client"].get(url).content.decode()
    assert "Zprávu zatím nejde vydat" in page and "disabled" in page
    page = lab["client"].post(url, {"akce": "vydat", "cil": "zdravi"}).content.decode()
    assert "Zpráva by byla prázdná" in page
    assert not Report.objects.filter(status=Report.Status.RELEASED).exists()


def test_bez_prava_vydavat_vznikne_koncept_a_vyda_ho_kolega(org, lab):
    from apps.core import access

    _ready(lab)
    junior, j_client = _user(org, Role.LAB, "junior")
    access.grant(junior, genetics=True, reports_release=False)
    url = f"{lab['url']}?krok=zprava"
    assert "Připravit k vydání" in j_client.get(url).content.decode()
    j_client.post(url, {"akce": "vydat", "cil": "zdravi"})
    draft = Report.objects.get()
    assert draft.status == Report.Status.DRAFT
    assert clients.for_subject(junior, lab["subject"]).status == "zpráva čeká na vydání"
    lab["client"].post(url, {"akce": "vydat", "cil": "vytrvalost"})
    draft.refresh_from_db()
    assert Report.objects.count() == 1 and draft.status == Report.Status.RELEASED
    assert draft.snapshot["genetika"]["cil"]["kod"] == "vytrvalost"


def test_slovo_z_laboratore_a_nova_verze(lab):
    _ready(lab)
    url = f"{lab['url']}?krok=zprava"
    response = lab["client"].post(url, {"akce": "koncept", "cil": "zdravi"})
    draft = Report.objects.get()
    assert response.url == reverse("report_detail", args=[draft.pk])
    page = lab["client"].get(response.url).content.decode()
    assert "Slovo z laboratoře</label>" in page and 'name="summary"' not in page
    lab["client"].post(response.url, {"summary": "", "custom_note": "Uvidíme se v lednu."})
    lab["client"].post(url, {"akce": "vydat", "cil": "zdravi"})
    draft.refresh_from_db()
    assert "Uvidíme se v lednu." in draft.rendered_html and "Slovo z laboratoře" in draft.rendered_html

    _result(lab, **{f"g_{lab['actn3'].pk}": "XX"})
    page = lab["client"].get(url).content.decode()
    assert "Od vydání se změnil opsaný výsledek" in page
    assert "Tohle klient dostal" in page and "Uvidíme se v lednu." in page
    # nová verze vznikne jen na výslovné přání; opakované odeslání stránky ne
    lab["client"].post(url, {"akce": "vydat", "cil": "zdravi"})
    assert Report.objects.count() == 1
    page = lab["client"].get(f"{url}&znovu=1").content.decode()
    assert f'name="znovu" value="{draft.pk}"' in page
    for _ in range(2):                                # dvojí kliknutí
        lab["client"].post(f"{url}&znovu=1", {"akce": "vydat", "cil": "zdravi", "znovu": draft.pk})
    assert Report.objects.count() == 2
    new = Report.objects.get(version=2)
    draft.refresh_from_db()
    assert new.supersedes == draft and draft.status == Report.Status.SUPERSEDED
    assert "ACTN3 TT." in new.rendered_html and "ACTN3 CT." in draft.rendered_html
    # ukázka vedle vydané zprávy je to, co klient dostal – ne dnešní znění genů
    GenotypeText.objects.all().update(client_text="Dnešní znění.")
    page = lab["client"].get(url).content.decode()
    assert "Tohle klient dostal" in page and "ACTN3 TT." in page and "Dnešní znění." not in page


# --- kdo klienty vidí a hlavní cíl z portálu -------------------------------------------------------

def test_klienty_vidi_jen_ucet_s_genetikou(org, lab):
    from apps.core import access

    _ready(lab)
    plain, client = _user(org, Role.METHODOLOGIST, "bez-genetiky")
    access.grant(plain, genetics=False)
    for url in (reverse("genetics_clients"), lab["url"]):
        assert client.get(url).status_code == 403 and client.post(url, {}).status_code == 403
    assert client.get(reverse("genetics_home")).url == reverse("genetics_genes")
    # mezi zprávami k vydání je genetika taky jen pro něj
    assert [i.kind for i in waiting.items(lab["laborant"])] == [waiting.GENETICS]
    assert waiting.items(plain) == []
    assert "genetika" not in client.get(reverse("report_list")).content.decode().split(
        'id="k-vydani"')[1].split("</section>")[0]


def test_hlavni_cil_zapise_klient_v_portalu(org, lab):
    athlete, client = _user(org, Role.ATHLETE, "klient@example.cz")
    identity = lab["subject"].identity
    identity.user = athlete
    identity.save()
    url = f"/muj/{lab['subject'].pk}/souhlasy/"
    client.post(url, {"akce": "genetika_cil", "cil": "zdravi"})
    assert not GeneticClient.objects.exists()                    # bez souhlasu se neukládá nic
    client.post(url, {"akce": "genetika_udelit"})
    page = client.get(url).content.decode()
    assert "Co je teď váš hlavní cíl?" in page and "nepovinné" in page
    assert client.post(url, {"akce": "genetika_cil", "cil": "zdravi"}).url.endswith("#genetika")
    assert lab["subject"].genetic_client.goal == "zdravi"
    client.post(url, {"akce": "genetika_cil", "cil": "podvrzeny"})
    assert GeneticClient.objects.get().goal == "zdravi"
    # laboratoř ho má ve třetím kroku předvybraný
    _result(lab)
    page = lab["client"].get(f"{lab['url']}?krok=zprava").content.decode()
    assert 'value="zdravi" required checked' in page


def test_cely_dotaznik_je_nepovinny_a_cil_z_nej_plati(lab):
    _ready(lab)
    url = reverse("genetics_questionnaire", args=[lab["subject"].pk])
    page = lab["client"].get(url).content.decode()
    assert "Celý dotazník je nepovinný" in page
    lab["client"].post(url, {"q_cil": "sila_rychlost"})          # ostatních 34 otázek chybí
    response = QuestionnaireResponse.objects.get()
    assert response.answers_by_code()["cil"].choices == ["sila_rychlost"]
    assert GeneticClient.objects.get(subject=lab["subject"]).goal == "sila_rychlost"
    page = lab["client"].get(f"{lab['url']}?krok=zprava").content.decode()
    assert 'value="sila_rychlost" required checked' in page and "Celý dotazník (vyplněný" in page
    # pozdější odpověď platí, i když je jen jedna
    lab["client"].post(f"{lab['url']}?krok=zprava", {"akce": "vydat", "cil": "hmotnost"})
    assert Report.objects.get().snapshot["genetika"]["cil"]["cil"] == "Hmotnost a složení těla"
