"""
Zápis laboratoře (apps/genetics/notation.py, lab_views.py): potvrzuje se jednou podle vzorového
výsledku. U genů s písmeny A/T a C/G vypadá opačný zápis stejně jako správný – bez potvrzení by
klient dostal opačný text, proto se výsledek takového genu do té doby opsat nedá.
"""

from datetime import date

import pytest
from cryptography.fernet import Fernet
from django.urls import reverse

from apps.core.models import Organization, Role
from apps.genetics import notation, services
from apps.genetics.models import Domain, GenePanel, Genotype, PanelItem
from apps.genetics.seed import seed_domains
from tests.test_genetika import _subject, _user, _variant
from tests.test_vchody import _client, outer


@pytest.fixture
def org(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    settings.GENETICS_ENCRYPTION_KEY = Fernet.generate_key().decode()
    seed_domains()
    return Organization.objects.create(name="FTVS", short_name="ftvs")


@pytest.fixture
def lab(org):
    """Správce, garant a panel se třemi geny: jednoznačný, s názvy alel a nejednoznačný."""
    admin, client = _user(org, Role.ADMIN, "spravce")
    panel = GenePanel.objects.create(organization=org, code="p", name="Panel")
    actn3 = _variant(org)
    ace = _variant(org, gene="ACE", rsid="rs1799752", genotypes=["II", "ID", "DD"],
                   genotype_aliases={}, subtitle="Vytrvalost")
    il6 = _variant(org, gene="IL6", rsid="rs1800795", genotypes=["CC", "CG", "GG"],
                   genotype_aliases={}, subtitle="Regenerace")
    items = {v.gene: PanelItem.objects.create(panel=panel, variant=v, order=n, genotype_map=m)
             for n, (v, m) in enumerate(((actn3, {"RR": "CC", "RX": "CT", "XX": "TT"}), (ace, {}),
                                         (il6, {})))}
    return {"admin": admin, "client": client, "panel": panel, "items": items,
            "url": reverse("genetics_lab")}


def _post(lab, **changes):
    data = {"laborator": "Genetická laboratoř XY", "porovnano": "1"}
    for gene, item in lab["items"].items():
        data[f"zapis_{item.pk}"] = changes.pop(gene, "karta")
    data.update(changes)
    return lab["client"].post(lab["url"], data, follow=True)


def _reload(lab, gene):
    lab["items"][gene].refresh_from_db()
    return lab["items"][gene]


def test_mozne_zapisy_genu(lab):
    forms = {f.key: f.text for f in notation.forms(lab["items"]["ACTN3"].variant)}
    assert forms == {"karta": "CC / CT / TT", "jiny": "RR / RX / XX", "opacne": "GG / AG / AA"}
    # inzerce a delece opačné vlákno nemá
    assert [f.key for f in notation.forms(lab["items"]["ACE"].variant)] == ["karta"]
    ambiguous = {gene: notation.is_ambiguous(item.variant) for gene, item in lab["items"].items()}
    assert ambiguous == {"ACTN3": False, "ACE": False, "IL6": True}
    # opačné vlákno u C/G: stejná písmena, opačný význam
    flipped = next(f for f in notation.forms(lab["items"]["IL6"].variant) if f.key == "opacne")
    assert flipped.map == {"GG": "CC", "CG": "CG", "CC": "GG"}


def test_nejednoznacny_gen_nema_predvybrany_zapis(lab):
    rows = {r["variant"].gene: r["chosen"] for r in lab["client"].get(lab["url"]).context["rows"]}
    assert rows == {"ACTN3": "jiny", "ACE": "karta", "IL6": ""}
    page = lab["client"].get(lab["url"]).content.decode()
    assert "Píšete genotypy podle kladného (forward) vlákna" in page


def test_gen_psany_podle_clanku_nese_opacna_pismena_nez_databaze(org, lab):
    """
    SLC16A1 leží na záporném vlákně a články píšou A1470T podle genu. Laboratoř, která píše
    kladné vlákno, napíše u téhož člověka TT místo AA – „Ano“ proto znamená opačný zápis.
    """
    gene = _variant(org, gene="SLC16A1", rsid="rs1049434", genotypes=["AA", "AT", "TT"],
                    genotype_aliases={}, subtitle="Přenos laktátu", opposite_strand=True)
    il6 = lab["items"]["IL6"].variant
    assert notation.options(gene) == [("opacne", "Ano, kladné vlákno"),
                                      ("karta", "Ne, čte opačné vlákno")]
    assert notation.options(il6) == [("karta", "Ano, kladné vlákno"),
                                     ("opacne", "Ne, čte opačné vlákno")]
    lab["items"]["SLC16A1"] = PanelItem.objects.create(panel=lab["panel"], variant=gene, order=9)
    page = lab["client"].get(lab["url"]).content.decode()
    row = page.split('data-zapis="SLC16A1"')[1].split("</fieldset>")[0]
    assert row.index("Ano, kladné vlákno") < row.index("Ne, čte opačné vlákno")
    assert 'value="opacne" x-model="z" ><span>Ano, kladné vlákno' in row
    _post(lab, SLC16A1="opacne")
    item = _reload(lab, "SLC16A1")
    assert notation.writes(item) == [("TT", "AA"), ("AT", "AT"), ("AA", "TT")]
    assert [item.normalize(x) for x in ("TT", "TA", "AA")] == ["AA", "AT", "TT"]


def test_zmena_pismen_na_karte_vrati_zapis_k_potvrzeni(org, lab):
    """Kdo na kartě změní, podle čeho jsou písmena, změní i význam potvrzeného zápisu."""
    from tests.test_genetika import _card

    item = lab["items"]["IL6"]
    card = _card(item.variant)
    _post(lab)
    assert _reload(lab, "IL6").confirmed_at
    url = reverse("genetics_card_step", args=[card.pk, "varianta"])
    page = lab["client"].get(url).content.decode()
    assert "Podle čeho jsou písmena genotypů?" in page
    data = {"gene": "IL6", "rsid": "rs1800795", "domain": str(item.variant.domain_id),
            "genotypes": "CC, CG, GG", "subtitle": "Regenerace", "opposite_strand": ""}
    lab["client"].post(url, data)
    assert _reload(lab, "IL6").confirmed_at                       # beze změny platí dál
    lab["client"].post(url, {**data, "opposite_strand": "1"})
    item = _reload(lab, "IL6")
    assert item.variant.opposite_strand and item.confirmed_at is None
    assert notation.unconfirmed(lab["panel"]) == [item]


def test_potvrzeni_ulozi_zapis_kdo_a_kdy(lab):
    page = _post(lab, ACTN3="opacne", IL6="opacne").content.decode()
    assert "Zápis laboratoře je potvrzený" in page
    lab["panel"].refresh_from_db()
    assert lab["panel"].provider == "Genetická laboratoř XY"
    actn3, il6 = _reload(lab, "ACTN3"), _reload(lab, "IL6")
    assert actn3.confirmed_by == lab["admin"] and actn3.confirmed_at and actn3.confirmed_by_name
    # AG i GA (obě pořadí) je na opačném vlákně CT karty
    assert [actn3.normalize(x) for x in ("GG", "AG", "GA", "g/a", "AA", "CC")] == [
        "CC", "CT", "CT", "CT", "TT", "CC"]
    assert [il6.normalize(x) for x in ("CC", "CG", "GC", "GG")] == ["GG", "CG", "CG", "CC"]
    assert notation.writes(il6) == [("GG", "CC"), ("CG", "CG"), ("CC", "GG")]
    assert notation.unconfirmed(lab["panel"]) == []


def test_bez_porovnani_ani_s_chybou_se_nic_nepotvrdi(lab):
    page = _post(lab, porovnano="").content.decode()
    assert "porovnali se vzorovým výsledkem" in page
    assert all(_reload(lab, g).confirmed_at is None for g in lab["items"])
    # vlastní zápis: chybějící a dvakrát stejné označení
    item = lab["items"]["ACE"]
    page = _post(lab, ACE="vlastni", **{f"vlastni_{item.pk}_II": "1/1", f"vlastni_{item.pk}_ID": "1/2"})
    assert "doplňte, co laboratoř píše" in page.content.decode()
    assert 'value="1/1"' in page.content.decode()          # vyplněné zůstalo
    names = {f"vlastni_{item.pk}_{g}": "1/1" for g in ("II", "ID", "DD")}
    assert "stejný zápis" in _post(lab, ACE="vlastni", **names).content.decode()
    assert _reload(lab, "ACE").confirmed_at is None

    names = {f"vlastni_{item.pk}_II": "1/1", f"vlastni_{item.pk}_ID": "1/2",
             f"vlastni_{item.pk}_DD": "2/2"}
    _post(lab, ACE="vlastni", **names)
    assert _reload(lab, "ACE").normalize("1/2") == "ID" and item.normalize("2/2") == "DD"


def test_co_se_nevi_zustane_nepotvrzene_a_ostatni_jde_opisovat(lab):
    page = _post(lab, IL6="").content.decode()
    assert "Zápis zbývá potvrdit u: Regenerace" in page
    assert [i.variant.gene for i in notation.unconfirmed(lab["panel"])] == ["IL6"]
    genes = lab["client"].get(reverse("genetics_genes")).content.decode()
    assert "zbývá 1" in genes


def test_zapis_potvrdi_garant_jini_ne(org, lab):
    garant, g_client = _user(org, Role.METHODOLOGIST, "garant")
    _, lab_client = _user(org, Role.LAB, "laborant")
    data = {"porovnano": "1", **{f"zapis_{i.pk}": "karta" for i in lab["items"].values()}}
    for client in (g_client, lab_client):
        assert client.post(lab["url"], data).status_code == 403
    page = lab_client.get(lab["url"]).content.decode()
    assert "Zápis potvrzuje správce nebo garant" in page and "Potvrdit zápis</button>" not in page
    Domain.objects.get(code="vykon").guarantors.add(garant)
    assert g_client.post(lab["url"], data).status_code == 302
    assert _reload(lab, "ACTN3").confirmed_by == garant


def test_zmena_zapisu_se_zapsanymi_vysledky_se_zepta(org, lab):
    """Oprava špatného nastavení přečte dřívější výsledky znovu; změna v laboratoři je nechá být."""
    _post(lab)
    subject = _subject(org, "FTVS-0001", birth=date(1990, 5, 1))
    services.grant_consent(subject, by=lab["admin"])
    il6 = lab["items"]["IL6"].variant
    sample = services.record_sample(subject, lab["panel"], by=lab["admin"], data={},
                                    genotypes={il6.pk: "CC"}, verified=True)

    def value():
        return Genotype.objects.get(sample=sample, variant=il6).value

    assert value() == "CC"
    page = _post(lab, IL6="opacne").content.decode()
    assert "Zápis se mění u genů, které už mají opsané výsledky" in page and "Regenerace (1×)" in page
    assert notation.current(_reload(lab, "IL6")).key == "karta" and value() == "CC"

    _post(lab, IL6="opacne", drive="nechat")
    assert notation.current(_reload(lab, "IL6")).key == "opacne" and value() == "CC"

    _post(lab, IL6="karta", drive="nechat")
    page = _post(lab, IL6="opacne", drive="precist").content.decode()
    assert value() == "GG" and "Znovu přečtené výsledky" in page
    # beze změny zápisu se na nic neptá
    assert "potvrzený" in _post(lab, IL6="opacne").content.decode()


def test_novy_gen_ceka_na_potvrzeni_zapisu(org, lab):
    _post(lab)
    assert notation.unconfirmed(lab["panel"]) == []
    _variant(org, gene="FTO", rsid="rs9939609", genotypes=["TT", "AT", "AA"], genotype_aliases={})
    lab["client"].get(lab["url"])                       # stránka gen do panelu doplní
    assert [i.variant.gene for i in notation.unconfirmed(lab["panel"])] == ["FTO"]


def test_v_seznamu_genu_nabidne_potvrzeni_jen_tomu_kdo_smi(org, lab, settings):
    _, reader = _user(org, Role.LAB, "ctenar")

    def button(client):
        page = client.get(reverse("genetics_genes")).content.decode()
        row = page.split('id="zapis-laboratore"')[1].split("</section>")[0]
        return "Potvrdit" if ">Potvrdit</a>" in row else "Zobrazit"

    assert button(lab["client"]) == "Potvrdit" and button(reader) == "Zobrazit"
    with outer(settings):
        assert button(_client(lab["admin"])) == "Zobrazit"        # vzorový výsledek je v laboratoři


def test_zvenku_se_zapis_jen_cte(lab, settings):
    with outer(settings):                        # strážce dotazů: žádná data klientů
        client = _client(lab["admin"])
        page = client.get(lab["url"]).content.decode()
        assert "Potvrzuje se z počítače v laboratoři" in page
        assert "Potvrdit zápis</button>" not in page
        data = {"porovnano": "1", **{f"zapis_{i.pk}": "karta" for i in lab["items"].values()}}
        assert client.post(lab["url"], data).status_code == 403
    assert _reload(lab, "ACTN3").confirmed_at is None
