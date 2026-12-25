"""
Geny: čtyři otázky u genu s ukázkou zprávy (apps/genetics/answers.py, gene_setup.py,
gene_views.py) a znění textů pro čtenáře (wording.py). Garant rozhoduje sám a hned, ostatní jen
navrhují; zpráva řekne jen to, co garant potvrdil.
"""

import pytest
from cryptography.fernet import Fernet
from django.urls import reverse

from apps.core.models import AuditLog, Organization, Role
from apps.genetics import answers, gene_setup, services, wording
from apps.genetics.answers import ADVICE, DOES, LIMITS, MEANS
from apps.genetics.models import (
    CardEvidence,
    CardSource,
    ContextScenario,
    Domain,
    ForbiddenStatement,
    GeneCard,
    GeneVariant,
    Recommendation,
)
from apps.genetics.seed import seed_domains
from tests.test_genetika import _editor, _user, _variant


@pytest.fixture
def org(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    settings.GENETICS_ENCRYPTION_KEY = Fernet.generate_key().decode()
    seed_domains()
    return Organization.objects.create(name="FTVS", short_name="ftvs")


@pytest.fixture
def lab(org):
    """Gen s návrhem karty jako z podkladů: značky k ověření, štítky zdrojů, chybějící údaj."""
    garant, client = _user(org, Role.METHODOLOGIST, "garant")
    editor, e_client = _editor(org)
    Domain.objects.get(code="vykon").guarantors.add(garant)
    variant = _variant(org, subtitle="Síla a výbušnost")
    card = GeneCard.objects.create(
        variant=variant, version=2, status=GeneCard.Status.DRAFT,
        biology_client="Gen ACTN3 souvisí s rychlými vlákny [S1, OVĚŘIT]. Sílu z něj určit nejde.",
        limitations="Z genotypu nejde určit sílu ani vhodný sport [S3].")
    for order, (genotype, text) in enumerate((
            ("CC", "Byl zjištěn genotyp CC (RR) varianty ACTN3 rs1815739. Je častější u sprinterů "
                   "[S3, OVĚŘIT]. Vhodný sport neurčuje."),
            ("CT", "Byl zjištěn genotyp CT (RX) varianty ACTN3 rs1815739. Nesete obě kopie."),
            ("TT", "Bílkovina ve svalu chybí. Neznamená to onemocnění. [S1]"))):
        card.genotype_texts.create(genotype=genotype, client_text=text, order=order)
    Recommendation.objects.create(card=card, kind="training", basis="general", order=0,
                                  text="Trénink veďte podle měření.", merge_key="podle-mereni")
    Recommendation.objects.create(card=card, kind="nutrition", basis="general", order=1,
                                  text="Běžná dávka je [DOPLNIT rozmezí v g a zdroj]; víc nepomáhá.")
    CardSource.objects.create(card=card, label="S1", title="Vlákna", citation="North 1999.", order=0)
    CardSource.objects.create(card=card, label="S3", title="Sprinteři", order=1, citation=(
        "Ma, F., Yang, Y. (2013). The Association of Sport Performance with ACE and ACTN3. PLoS One."))
    CardEvidence.objects.create(card=card, code="E01", trait="Sprinteři", source_labels="S3",
                                basis_text="Ma 2013: malý rozdíl mezi skupinami [S3]. [OVĚŘIT OR]")
    return {"garant": garant, "client": client, "editor": editor, "e_client": e_client,
            "variant": variant, "card": card, "url": reverse("genetics_gene", args=[variant.pk])}


def _post(lab, key, client=None, **data):
    return (client or lab["client"]).post(f"{lab['url']}?otazka={key}", {"akce": "pouzit", **data})


def _live(lab) -> GeneCard:
    return answers.live(GeneVariant.objects.get(pk=lab["variant"].pk))


def _confirm_all(lab):
    _post(lab, DOES)
    _post(lab, MEANS, uprav_CT="1", text_CT="Nesete obě kopie.", uprav_TT="1",
          text_TT="Bílkovina ve svalu chybí. Neznamená to onemocnění.")
    _post(lab, LIMITS, uprav_odpoved="1", text_odpoved="Z genotypu nejde určit sílu ani vhodný sport.")
    _post(lab, ADVICE, doporuceni=["0"])


# --- znění pro čtenáře -----------------------------------------------------------------

def test_klient_nevidi_znacky_stitky_ani_uvodni_vetu():
    raw = ("Byl zjištěn genotyp CC (RR) varianty ACTN3 rs1815739. Je častější u sprinterů "
           "[S3, OVĚŘIT]. Vhodný sport neurčuje. [S1, S2]")
    assert wording.client(raw) == "Je častější u sprinterů. Vhodný sport neurčuje."
    # věta, která kromě genotypu říká něco dalšího, zůstane
    more = "Byl zjištěn genotyp TT varianty ACTN3 rs1815739, spojený s absencí bílkoviny. Nic víc."
    assert wording.client(more) == more
    # sama úvodní věta se nesmaže, jinak by nezbylo nic
    alone = "Byl zjištěn genotyp TT varianty ACTN3 rs1815739."
    assert wording.client(alone) == alone


def test_vety_se_znackami_a_co_v_nich_chybi():
    text = ("Dávka je [DOPLNIT rozmezí v mg/kg a zdroj]; víc nepomáhá. Spánek platí pro všechny "
            "[DOPLNIT zdroj]. Studie do 31. 10. 2012 našla rozdíl [S3, OVĚŘIT]. Hotovo.")
    dose, sleep, study, done = wording.paragraphs(text)[0]
    assert dose.missing == "rozmezí v mg/kg a zdroj" and not dose.check
    assert sleep.check and not sleep.missing            # chybí jen zdroj – potvrdit jde
    assert study.check and study.labels == ("S3",) and "31. 10. 2012" in study.text
    assert not done.flagged
    assert wording.confirmed(text) == ("Spánek platí pro všechny. Studie do 31. 10. 2012 našla "
                                       "rozdíl [S3]. Hotovo.")
    assert wording.confirmed(text, drop=True) == "Hotovo."
    assert wording.to_complete(text).startswith("Dávka je …; víc nepomáhá.")
    # lékař: jen ověřené, štítky jako čísla ze seznamu zprávy
    assert wording.doctor("Platí to [S1, S3]. Tohle ne [OVĚŘIT].", {"S1": 7, "S3": 12}) == (
        "Platí to [7, 12].")
    assert wording.doctor("Platí to [S9].", {"S1": 7}) == "Platí to."


# --- otázky a jejich odpovědi --------------------------------------------------------------

def test_garant_odpovi_na_ctyri_otazky_a_zprava_o_genu_mluvi(lab):
    client, variant = lab["client"], lab["variant"]
    page = client.get(reverse("genetics_genes")).content.decode()
    assert "Síla a výbušnost" in page and "odpovídá garant" in page and "Začít" in page

    response = _post(lab, DOES)
    assert response.url == f"{lab['url']}?otazka=vysledek"
    state = answers.state(lab["garant"], variant)
    assert state.answers == {DOES: True, MEANS: False, LIMITS: False, ADVICE: False}
    # bez významu výsledku zpráva o genu nemluví a karta je pořád návrh
    assert not state.in_report and _live(lab).status == GeneCard.Status.DRAFT

    response = _post(lab, MEANS, uprav_CT="1", text_CT="Nesete obě kopie.")
    assert response.url == f"{lab['url']}?otazka=mez"
    card = _live(lab)
    assert card.status == GeneCard.Status.APPROVED and card.approved_by == lab["garant"]
    assert card.version == 2 and variant.current_card() == card
    # značka k ověření zmizela, zdroj u věty zůstal (pro lékaře)
    assert "Je častější u sprinterů [S3]." in card.text_for("CC").client_text
    assert "OVĚŘIT" not in card.text_for("CC").client_text

    _post(lab, LIMITS)
    response = _post(lab, ADVICE, doporuceni=["0"])
    assert response.url == lab["url"]                  # po poslední otázce přehled genu
    state = answers.state(lab["garant"], GeneVariant.objects.get(pk=variant.pk))
    assert state.ready and state.in_report and state.next == ""
    page = client.get(lab["url"]).content.decode()
    assert "Hotovo, zpráva o tomhle genu řekne všechno" in page
    assert AuditLog.objects.filter(detail__otazka="vysledek").exists()
    # kdo a kdy odpověděl; historie změn textu
    assert card.answers[DOES]["kdo"] == "garant" and card.answers[DOES]["kdy"]
    change = card.revisions.get(part="Text pro genotyp CC")
    assert "OVĚŘIT" in change.original and "OVĚŘIT" not in change.proposal
    assert change.decision_note == "Potvrzeno garantem." and change.is_review_change


def test_oznacenou_vetu_jde_vynechat_nebo_prepsat(lab):
    page = lab["client"].get(f"{lab['url']}?otazka=vysledek").content.decode()
    assert "Je častější u sprinterů.<sup>S3</sup></mark>" in page
    # zdroj hned pod větou, s odkazem a s tím, co podle karty dokládá
    assert "Odkud to víme" in page and "pubmed.ncbi.nlm.nih.gov/?term=The+Association" in page
    assert "Ma 2013: malý rozdíl mezi skupinami." in page and "OVĚŘIT" not in page
    _post(lab, MEANS, bez_CC="1", uprav_CT="1", text_CT="Moje vlastní znění.")
    card = _live(lab)
    assert wording.client(card.text_for("CC").client_text) == "Vhodný sport neurčuje."
    assert card.text_for("CT").client_text == "Moje vlastní znění."


def test_prazdna_ani_zakazana_odpoved_se_neulozi(lab):
    ForbiddenStatement.objects.create(card=None, text="jste univerzální typ")
    response = _post(lab, DOES, uprav_odpoved="1", text_odpoved="  ")
    assert response.status_code == 200 and "nic nezbylo" in response.content.decode()
    typed = "Jste univerzální typ sportovce."
    page = _post(lab, DOES, uprav_odpoved="1", text_odpoved=typed).content.decode()
    assert "výrok, který zpráva nesmí říct" in page and typed in page      # napsané nezmizí
    page = _post(lab, DOES, uprav_odpoved="1", text_odpoved="Text [OVĚŘIT].").content.decode()
    assert "zůstala pracovní značka" in page
    assert _live(lab).answers is None


def test_doporuceni_se_vybira_vic_najednou_a_chybejici_udaj_nepusti(lab):
    page = lab["client"].get(f"{lab['url']}?otazka=dop").content.decode()
    assert "Běžná dávka je …; víc nepomáhá." in page and "Chybí údaj: rozmezí v g a zdroj" in page
    page = _post(lab, ADVICE, doporuceni=["0", "1"]).content.decode()
    assert "ve kterém chybí údaj" in page
    page = _post(lab, ADVICE, doporuceni=["1"], uprav_1="1",
                 text_1="Běžná dávka je …; víc nepomáhá.").content.decode()
    assert "místo tří teček" in page
    _post(lab, MEANS)
    _post(lab, ADVICE, doporuceni=["0", "1", "vlastni"], uprav_1="1",
          text_1="Běžná dávka je 3 až 5 g; víc nepomáhá.", vlastni="Zkuste to v lehkém týdnu.")
    texts = [r.text for r in _live(lab).recommendations.filter(is_active=True)]
    assert texts == ["Trénink veďte podle měření.", "Běžná dávka je 3 až 5 g; víc nepomáhá.",
                     "Zkuste to v lehkém týdnu."]
    # nezaškrtnuté zůstane v kartě, ale zpráva ho nepoužije
    _post(lab, ADVICE, doporuceni=["0"])
    card = _live(lab)
    assert card.recommendations.count() == 3
    assert card.recommendations.filter(is_active=True).count() == 1
    # bez doporučení je platná odpověď
    _post(lab, ADVICE)
    assert ADVICE in answers.valid(_live(lab))
    page = lab["client"].get(lab["url"]).content.decode()
    assert "Bez doporučení." in page


def test_zmena_platne_odpovedi_je_nova_verze(lab):
    _confirm_all(lab)
    first = _live(lab)
    # beze změny znění se nic neukládá
    _post(lab, LIMITS, uprav_odpoved="1", text_odpoved="Z genotypu nejde určit sílu ani vhodný sport.")
    assert _live(lab) == first
    page = lab["client"].post(f"{lab['url']}?otazka=mez", {
        "akce": "pouzit", "uprav_odpoved": "1", "text_odpoved": "Sílu ukáže jen měření."}, follow=True)
    assert "Uloženo, platí od teď" in page.content.decode()
    second = _live(lab)
    first.refresh_from_db()
    assert second.version == first.version + 1 and second.supersedes == first
    assert first.status == GeneCard.Status.SUPERSEDED and second.status == GeneCard.Status.APPROVED
    assert first.limitations.startswith("Z genotypu nejde určit") and (
        second.limitations == "Sílu ukáže jen měření.")
    # ostatní odpovědi zůstaly platné a s nimi i vypnuté doporučení
    assert answers.valid(second) == {DOES, MEANS, LIMITS, ADVICE}
    assert second.recommendations.filter(is_active=False).count() == 1


def test_kolega_jen_navrhuje_a_garant_potvrdi_jednim_tlacitkem(lab):
    _confirm_all(lab)
    first = _live(lab)
    page = lab["e_client"].get(f"{lab['url']}?otazka=mez").content.decode()
    assert "Navrhnout garantovi" in page and "Použít a dál" not in page
    response = _post(lab, LIMITS, lab["e_client"], uprav_odpoved="1", text_odpoved="Návrh kolegy.")
    assert response.status_code == 302
    card = _live(lab)
    assert card == first and card.limitations != "Návrh kolegy."       # zpráva se nemění
    assert LIMITS in answers.valid(card) and answers.proposal(card, LIMITS)["kdo"] == "metodicka"
    assert "návrh čeká na vás" in lab["client"].get(reverse("genetics_genes")).content.decode()
    assert "návrh čeká na garanta" in lab["e_client"].get(reverse("genetics_genes")).content.decode()

    page = lab["client"].get(f"{lab['url']}?otazka=mez").content.decode()
    assert "Znění níže navrhuje metodicka" in page and "Návrh kolegy." in page
    # nechat původní
    _post(lab, LIMITS, akce="nechat")
    assert answers.proposal(_live(lab), LIMITS) == {} and _live(lab) == first
    # potvrdit
    _post(lab, LIMITS, lab["e_client"], uprav_odpoved="1", text_odpoved="Druhý návrh.")
    _post(lab, LIMITS, uprav_odpoved="1", text_odpoved="Druhý návrh.")
    card = _live(lab)
    assert card.limitations == "Druhý návrh." and answers.proposal(card, LIMITS) == {}
    assert card.answers[LIMITS]["kdo"] == "garant"


def test_navrh_u_nehotoveho_genu_zpravu_nespusti(lab):
    _post(lab, MEANS, lab["e_client"])
    card = _live(lab)
    assert card.status == GeneCard.Status.DRAFT and answers.valid(card) == frozenset()
    state = answers.state(lab["garant"], lab["variant"])
    assert state.next == MEANS and state.waiting == 1       # garant začíná u návrhu
    assert answers.state(lab["editor"], lab["variant"]).next == DOES
    _post(lab, MEANS)
    assert _live(lab).status == GeneCard.Status.APPROVED


def test_jen_garant_a_urceny_kolega(org, lab):
    _, stranger = _user(org, Role.LAB, "laborant")
    page = stranger.get(f"{lab['url']}?otazka=mez").content.decode()
    assert "Odpovědi potvrzuje garant" in page and "<textarea" not in page
    _post(lab, LIMITS, stranger, uprav_odpoved="1", text_odpoved="Cizí text.")
    assert _live(lab).answers is None
    assert _post(lab, LIMITS, stranger, akce="nechat").url == lab["url"]
    # správce bez garance taky jen navrhuje
    _, admin = _user(org, Role.ADMIN, "spravce")
    _post(lab, LIMITS, admin, uprav_odpoved="1", text_odpoved="Návrh správce.")
    assert LIMITS not in answers.valid(_live(lab))
    assert answers.proposal(_live(lab), LIMITS)["obsah"] == {"text": "Návrh správce."}


def test_u_genu_kde_se_zamena_nepozna_rekne_podle_ceho_jsou_pismena(lab):
    """A/T a C/G: garant vidí, zda jsou písmena podle dbSNP, nebo jako v článcích podle genu."""
    def hint():
        return lab["client"].get(f"{lab['url']}?otazka={MEANS}").content.decode()

    assert "Pozor na písmena" not in hint()                     # C/T: opačný zápis se pozná
    GeneVariant.objects.filter(pk=lab["variant"].pk).update(genotypes=["AA", "AT", "TT"])
    assert "podle kladného vlákna DNA, stejně jako v databázi dbSNP" in hint()
    GeneVariant.objects.filter(pk=lab["variant"].pk).update(opposite_strand=True)
    assert "jako v článcích, podle genu. Databáze dbSNP je píše opačně" in hint()
    assert "Pozor na písmena" not in lab["client"].get(f"{lab['url']}?otazka={DOES}").content.decode()


def test_ukazka_se_meni_hned_a_nic_neulozi(lab):
    page = lab["client"].post(f"{lab['url']}?otazka=mez", {
        "nahled": "1", "uprav_odpoved": "1", "text_odpoved": "Rozepsaná věta."}).content.decode()
    assert "Rozepsaná věta." in page and 'data-veta="mez"' in page
    assert "Zatím neřekne, co gen dělá" in page
    card = _live(lab)
    assert card.answers is None and card.limitations.startswith("Z genotypu")
    assert not card.revisions.exists()
    # rozepsané znění, které uložit nejde, ukázku neshodí
    page = lab["client"].post(f"{lab['url']}?otazka=mez", {
        "nahled": "1", "uprav_odpoved": "1", "text_odpoved": ""}).content.decode()
    assert "Zatím neřekne, co se z něj poznat nedá" in page


def test_zmena_textu_jinde_odpoved_zneplatni(lab):
    """Text, který garant neviděl, se do zprávy nedostane – ani přenosem nebo průvodcem kartou."""
    _confirm_all(lab)
    card = _live(lab)
    GeneCard.objects.filter(pk=card.pk).update(limitations="Cizí znění.")
    assert answers.valid(_live(lab)) == {DOES, MEANS, ADVICE}
    text = card.text_for("CC")
    text.client_text += " [S1, OVĚŘIT]"
    text.save()
    assert answers.valid(_live(lab)) == {DOES, ADVICE}


def test_karta_schvalena_drivejsim_postupem_plati_cela(lab):
    card = lab["card"]
    card.recommendations.filter(order=1).delete()
    GeneCard.objects.filter(pk=card.pk).update(
        status=GeneCard.Status.APPROVED, biology_client="Souvisí s vlákny.", answers=None)
    card.genotype_texts.filter(genotype="CC").update(client_text="Častější u sprinterů.")
    assert answers.valid(_live(lab)) == {DOES, MEANS, LIMITS, ADVICE}
    # změna jedné odpovědi ostatní nezneplatní
    _post(lab, DOES, uprav_odpoved="1", text_odpoved="Nové znění.")
    assert answers.valid(_live(lab)) == {DOES, MEANS, LIMITS, ADVICE} and _live(lab).version == 3


def test_rozpracovana_odborna_verze_zmenu_garanta_nevrati(lab):
    _confirm_all(lab)
    draft = services.new_version(_live(lab), by=lab["editor"])
    draft.effect = "Nový odborný text."
    draft.biology_client = "Odborník mezitím přepsal, co gen dělá."
    draft.save()
    _post(lab, LIMITS, uprav_odpoved="1", text_odpoved="Garantova nová věta.")
    _post(lab, DOES, uprav_odpoved="1", text_odpoved="Garantova věta o genu.")
    draft.refresh_from_db()
    # nejvyšší číslo má pořád verze, na které se pracuje
    assert draft.version == max(c.version for c in lab["variant"].cards.all()) == 5
    assert draft.limitations == "Garantova nová věta."
    assert draft.biology_client == "Odborník mezitím přepsal, co gen dělá."
    services.approve(draft, by=lab["garant"])
    card = _live(lab)
    assert card == draft and card.effect == "Nový odborný text."
    assert GeneCard.objects.filter(variant=lab["variant"], status=GeneCard.Status.APPROVED).count() == 1


def test_nova_verze_nese_test_cile_a_otazku_scenare(org, lab):
    """Dřív se při nové verzi ztratil test, cíle klienta a napojení scénáře na dotazník."""
    from apps.catalog.models import Protocol
    from apps.genetics.seed import seed_questionnaire

    question = seed_questionnaire().questions.get(code="kofein_ucinek")
    protocol = Protocol.objects.create(organization=org, code="cmj", name="CMJ")
    card = lab["card"]
    Recommendation.objects.create(card=card, kind="training", basis="measurement", order=5,
                                  text="Doplňte výskok.", protocol=protocol, goals=["sila_rychlost"])
    ContextScenario.objects.create(card=card, kind="questionnaire", statement="Po kofeinu…",
                                   question=question, answer_match={"choices": ["pozitivni"]})
    fresh = services.copy_card(card)
    rec = fresh.recommendations.get(order=5)
    assert rec.protocol == protocol and rec.goals == ["sila_rychlost"]
    scenario = fresh.scenarios.get()
    assert scenario.question == question and scenario.answer_match == {"choices": ["pozitivni"]}


def test_schvaleni_cele_karty_odpovi_na_vsechno_ale_prazdne_doporuceni_nepusti(lab):
    card = lab["card"]
    with pytest.raises(ValueError, match="značku k ověření"):
        services.approve(card, by=lab["garant"])
    card.biology_client = wording.confirmed(card.biology_client)
    card.save()
    text = card.text_for("CC")
    text.client_text = wording.confirmed(text.client_text)
    text.save()
    # „Vyřadit věty se značkou“ nechalo doporučení bez textu a zpráva pak měla prázdný řádek
    card.recommendations.filter(order=1).update(text="")
    with pytest.raises(ValueError, match="nemá text"):
        services.approve(card, by=lab["garant"])
    card.recommendations.filter(order=1).update(is_active=False)
    services.approve(card, by=lab["garant"])
    assert answers.valid(_live(lab)) == {DOES, MEANS, LIMITS, ADVICE}


# --- vypnuté geny a nový gen -----------------------------------------------------------------

def test_vypnuty_gen_zapne_garant_nebo_spravce(org, lab):
    variant = lab["variant"]
    url = reverse("genetics_gene_switch", args=[variant.pk])
    _, stranger = _user(org, Role.LAB, "laborant")
    assert stranger.post(url, {"akce": "vypnout"}).status_code == 403
    assert lab["e_client"].post(url, {"akce": "vypnout"}).status_code == 403
    lab["client"].post(url, {"akce": "vypnout"})
    variant.refresh_from_db()
    assert not variant.is_active
    page = lab["client"].get(reverse("genetics_genes")).content.decode()
    assert "Nepoužívá se" in page and 'data-vypnuty="ACTN3"' in page
    assert lab["client"].post(url, {"akce": "zapnout"}).url == lab["url"]
    variant.refresh_from_db()
    assert variant.is_active


def test_novy_gen_vede_rovnou_na_otazky(org, lab):
    vykon = Domain.objects.get(code="vykon")
    response = lab["client"].post(reverse("genetics_card_new"), {
        "gene": "ppara", "rsid": "rs4253778", "domain": vykon.pk, "genotypes": "GG, GC, CC",
        "aliases": "", "subtitle": "Tuky při zátěži"})
    variant = GeneVariant.objects.get(rsid="rs4253778")
    assert response.url == answers.url(variant, DOES)
    page = lab["client"].get(response.url).content.decode()
    assert "Tuky při zátěži" in page and "Napište ho jednoduše" in page
    texts = {f"{prefix}_{g}": value for g in ("GG", "GC", "CC")
             for prefix, value in (("uprav", "1"), ("text", f"Výsledek {g}."))}
    lab["client"].post(answers.url(variant, MEANS), {"akce": "pouzit", **texts})
    assert variant.current_card().text_for("GC").client_text == "Výsledek GC."


# --- co ještě hlídá otisk ----------------------------------------------------------------------

def test_otisk_se_pocita_z_toho_co_vidi_klient(lab):
    card = lab["card"]
    before = answers.fingerprint(card, LIMITS)
    card.limitations = "Z genotypu nejde určit sílu ani vhodný sport [S1, S3]."      # jiný štítek
    assert answers.fingerprint(card, LIMITS) == before
    card.limitations = "Z genotypu jde určit síla."
    assert answers.fingerprint(card, LIMITS) != before
    assert gene_setup.base(card, LIMITS) == {"text": "Z genotypu jde určit síla."}


def test_otazky_jde_zodpovedet_i_zvenku(lab, settings):
    """Garant připravuje geny z domova: vnější vchod nesmí narazit na data klientů."""
    from tests.test_vchody import _client, outer

    with outer(settings):
        client = _client(lab["garant"])
        page = client.get(reverse("genetics_genes")).content.decode()
        assert "Síla a výbušnost" in page and 'data-zalozka="klienti"' not in page
        assert client.get(f"{lab['url']}?otazka=vysledek").status_code == 200
        assert client.post(f"{lab['url']}?otazka=vysledek", {"akce": "pouzit"}).status_code == 302
        assert client.get(reverse("genetics_home")).url == reverse("genetics_genes")
    assert MEANS in answers.valid(_live(lab))
