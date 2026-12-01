"""
Přenos genetiky mezi instancemi (Nastavení → Přenos nastavení): genetika se
připravuje na jednom místě (např. ve zkušebním provozu) a přenese se celá –
zdroje a důkazy karet napojené na články, ukazatele oblastí, kdo kartu
schválil a kdo rozhodl revizní záznam. Přejmenované a smazané se zrcadlí bez
kopií, opakované načtení nic nemění, balíček jde i „jen genetika a články“.
Výchozí ukazatele oblasti se doplní jen jednou – správce je smí odškrtnout.
"""

import copy
import importlib
import io
import json

import pytest
from cryptography.fernet import Fernet
from django.apps import apps as django_apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from apps.catalog import transfer
from apps.catalog.models import MetricDef, Questionnaire, SettingsTransfer, TestFamily
from apps.core.models import Organization, Role, User
from apps.evidence.models import Article
from apps.genetics import services
from apps.genetics.models import (
    CardEvidence,
    CardRevision,
    CardSource,
    Domain,
    ForbiddenStatement,
    GeneCard,
    GeneInteraction,
    GenePanel,
    GeneVariant,
    PanelItem,
    ReviewProposal,
)
from apps.genetics.seed import DOMAIN_METRICS, seed_domains, seed_genetics
from tests.test_genetika import _card, _user, _variant

GENETICS_LABELS = {"oblasti", "genové varianty", "panely variant", "varianty v panelu",
                   "genové karty", "interakce variant", "nepřípustné výroky", "články",
                   "dotazníky", "otázky dotazníků"}


@pytest.fixture
def org(db, settings):
    settings.IDENTITY_ENCRYPTION_KEY = Fernet.generate_key().decode()
    settings.GENETICS_ENCRYPTION_KEY = Fernet.generate_key().decode()
    seed_domains()
    return Organization.objects.create(name="FTVS", short_name="ftvs")


def _package(data=None):
    return json.loads(json.dumps(data or transfer.export_catalog(), default=str))


def _druha_instance():
    """Druhá instance: genetika a knihovna článků zatím prázdné (účty se řeší zvlášť)."""
    GeneInteraction.objects.all().delete()
    GeneCard.objects.all().delete()
    PanelItem.objects.all().delete()
    GenePanel.objects.all().delete()
    GeneVariant.objects.all().delete()
    ForbiddenStatement.objects.all().delete()
    Domain.objects.all().delete()
    Article.objects.all().delete()


def _person(username, first, last, org, role):
    return User.objects.create(username=username, first_name=first, last_name=last,
                               organization=org, role=role)


def test_genetika_projde_cela_i_s_clanky_ukazateli_a_jmeny(org):
    vyska = MetricDef.objects.create(code="vyska_v", name="Výška výskoku",
                                     family=TestFamily.FORCE_PLATE, unit="cm")
    sila = MetricDef.objects.create(code="sila_v", name="Síla", family=TestFamily.FORCE_PLATE,
                                    unit="N")
    vykon = Domain.objects.get(code="vykon")
    vykon.metrics.set([vyska])
    vlastni = Domain.objects.create(organization=org, code="vyziva", name="Výživa", order=7)
    vlastni.metrics.set([sila])
    garant = _person("garant", "Karel", "Vzorový", org, Role.METHODOLOGIST)
    laborant = _person("laborant", "Jana", "Příkladová", org, Role.LAB)
    vykon.guarantors.add(garant)

    s_doi = Article.objects.create(title="Článek s DOI", doi="10.9999/doi.1", year=2020,
                                   status=Article.Status.APPROVED, key_finding="Zjištění.")
    s_pmid = Article.objects.create(title="Článek s PMID", pmid="12345678", year=2021,
                                    status=Article.Status.APPROVED)
    jen_nazev = Article.objects.create(title="Článek jen s názvem", year=2019,
                                       status=Article.Status.APPROVED)
    v1 = _card(_variant(org), status=GeneCard.Status.REVIEW)
    CardSource.objects.create(card=v1, label="S1", citation="Autor 2020.", article=s_doi, order=1)
    CardSource.objects.create(card=v1, label="S2", citation="Autor 2019.", article=jen_nazev,
                              order=2)
    CardEvidence.objects.create(card=v1, code="E01", trait="Znak", basis_text="Podklad [S1]",
                                source_labels="S1", article=s_pmid)
    CardRevision.objects.create(card=v1, part="Interpretace CC", original="Staré.",
                                proposal="Nové.", decision=CardRevision.Decision.ACCEPTED,
                                decision_note="Odpovídá S1.", decided_by=laborant,
                                decided_at=timezone.now())
    services.approve(v1, by=garant)
    v2 = services.new_version(v1)
    ReviewProposal.objects.create(card=v2, task_key="text:karta:biology_client", text="Návrh AI.")
    GeneInteraction.objects.create(organization=org, title="ACE × ACTN3", assumption="DD + CC",
                                   text="Hypotéza.", variants=["rs1799752", "rs1815739"],
                                   source_card=v1)
    ForbiddenStatement.objects.create(card=None, text="nevyužíváte potenciál")

    data = _package()
    gen = data["genetika"]
    oblasti = {d["code"]: d for d in gen["oblasti"]}
    assert oblasti["vykon"]["ukazatele"] == ["vyska_v"] and oblasti["vyziva"]["ukazatele"] == ["sila_v"]
    karta = next(c for c in gen["karty"] if c["version"] == 1)
    assert karta["schvalil"] == {"ucet": "garant", "jmeno": "Karel Vzorový"}
    assert {s["label"]: s["clanek"] for s in karta["zdroje"]} == {
        "S1": {"doi": "10.9999/doi.1"}, "S2": {"title": "Článek jen s názvem", "year": 2019}}
    assert karta["dukazy"][0]["clanek"] == {"pmid": "12345678"}
    assert karta["revize"][0]["rozhodl"] == {"ucet": "laborant", "jmeno": "Jana Příkladová"}

    # Druhá instance: účty jsou jiné. Garant tam má účet se stejným přihlášením i jménem,
    # „laborant“ je tam jiný člověk – rozhodnutí se mu nesmí připsat.
    _druha_instance()
    garant.delete()
    laborant.delete()
    garant = _person("garant", "Karel", "Vzorový", org, Role.METHODOLOGIST)
    _person("laborant", "Jiná", "Osoba", org, Role.LAB)

    transfer.import_catalog(data, default_org=org)
    vykon = Domain.objects.get(code="vykon")
    assert list(vykon.metrics.values_list("code", flat=True)) == ["vyska_v"] and vykon.metrics_seeded
    vlastni = Domain.objects.get(code="vyziva")
    assert vlastni.organization == org and list(vlastni.metrics.values_list("code", flat=True)) == [
        "sila_v"]
    assert vykon.guarantors.count() == 0      # garanty přiřadí správce znovu

    v1 = GeneCard.objects.get(variant__rsid="rs1815739", version=1)
    assert v1.status == GeneCard.Status.APPROVED and v1.approved_at is not None
    assert v1.approved_by == garant and v1.approved_by_name == ""
    assert v1.approver_label == "Karel Vzorový"
    revize = v1.revisions.get()
    assert revize.decided_by is None and revize.decided_by_name == "Jana Příkladová"
    assert revize.decider_label == "Jana Příkladová" and revize.decided_at is not None
    zdroje = {s.label: s.article for s in v1.sources.all()}
    assert zdroje["S1"].doi == "10.9999/doi.1" and zdroje["S2"].title == "Článek jen s názvem"
    assert v1.evidence.get().article.pmid == "12345678"
    assert Article.objects.get(doi="10.9999/doi.1").card_genes == ["ACTN3"]
    v2 = GeneCard.objects.get(variant__rsid="rs1815739", version=2)
    assert v2.sources.filter(article__isnull=False).count() == 2
    assert not ReviewProposal.objects.exists()       # návrhy AI se nepřenáší
    assert GeneInteraction.objects.get().source_card == v1
    assert ForbiddenStatement.objects.get(card__isnull=True).text == "nevyužíváte potenciál"

    _, client = _user(org, Role.ADMIN, "spravce")
    html = client.get(reverse("genetics_card", args=[v1.pk])).content.decode()
    assert "schválil Karel Vzorový" in html and "Jana Příkladová" in html
    html = client.get(reverse("genetics_review_summary", args=[v1.pk])).content.decode()
    assert "Karel Vzorový" in html

    # Opakované načtení stejného balíčku nic nemění a řádky karet zůstanou stejné.
    rows = sorted(CardSource.objects.values_list("pk", flat=True))
    again = transfer.import_catalog(data, default_org=org)
    for label in GENETICS_LABELS & set(again):
        assert (again[label]["nove"], again[label]["zmenene"], again[label]["smazane"]) == (
            0, 0, 0), label
    assert sorted(CardSource.objects.values_list("pk", flat=True)) == rows

    # Změna v části karty je v náhledu změna karty (ne „beze změny“).
    zmena = copy.deepcopy(data)
    karta = next(c for c in zmena["genetika"]["karty"] if c["version"] == 1)
    karta["zdroje"][0]["citation"] = "Opravená citace."
    assert transfer.preview_catalog(zmena, default_org=org)["genové karty"]["zmenene"] == 1

    # Nové rozhodnutí v této instanci přenesené jméno nahradí účtem.
    v2.approved_by_name = "Někdo odjinud"
    v2.save(update_fields=["approved_by_name"])
    vykon.guarantors.add(garant)
    services.submit_for_review(v2)
    services.approve(v2, by=garant)
    v2.refresh_from_db()
    assert v2.approved_by == garant and v2.approved_by_name == ""


def test_soubor_v_repozitari_nese_jen_jmena(org, tmp_path):
    garant = _person("garant", "Karel", "Vzorový", org, Role.METHODOLOGIST)
    laborant = _person("laborant", "Jana", "Příkladová", org, Role.LAB)
    Domain.objects.get(code="vykon").guarantors.add(garant)
    card = _card(_variant(org), status=GeneCard.Status.REVIEW)
    CardRevision.objects.create(card=card, part="Interpretace CC", decision="accepted",
                                decision_note="Podle S1.", decided_by=laborant,
                                decided_at=timezone.now())
    services.approve(card, by=garant)

    soubor = tmp_path / "katalog.json"
    call_command("export_katalog", soubor=str(soubor), stdout=io.StringIO())
    text = soubor.read_text(encoding="utf-8")
    assert "Karel Vzorový" in text and "Jana Příkladová" in text
    assert '"ucet"' not in text and '"garant"' not in text     # přihlašovací jména ne

    # Načtení do téže instance nic nezmění a účty nechá (týž člověk podle jména).
    out = io.StringIO()
    call_command("import_katalog", soubor=str(soubor), stdout=out)
    card.refresh_from_db()
    assert card.approved_by == garant and card.revisions.get().decided_by == laborant
    assert "genové karty: nových 0, změněných 0, beze změny 1" in out.getvalue()


def test_prejmenovane_a_smazane_v_genetice_bez_kopii(org):
    card = _card(_variant(org))
    ace = _card(_variant(org, gene="ACE", rsid="rs1799752"))
    GeneInteraction.objects.create(organization=None, title="ACE × ACTN3", assumption="DD + CC",
                                   text="Hypotéza.", source_card=card)
    GeneInteraction.objects.create(organization=org, title="Smazaná ve zdroji", text="x")
    GeneInteraction.objects.create(organization=None, title="Varianta mimo balíček", text="x",
                                   source_card=ace)
    jine = Organization.objects.create(name="Jiné pracoviště", short_name="jine")
    GeneInteraction.objects.create(organization=jine, title="Cizí pracoviště", text="x")
    ForbiddenStatement.objects.create(card=None, text="jste univerzální typ")
    Domain.objects.create(organization=org, code="prazdna", name="Prázdná", order=8)
    Domain.objects.create(organization=org, code="s_kartou", name="S kartou", order=9)
    _variant(org, gene="MCM6", rsid="rs4988235", domain="s_kartou")

    # Ve zdrojové instanci: interakci přejmenovali, jinou smazali, výrok upravili, prázdnou
    # oblast smazali. Variantu ACE a cizí pracoviště balíček nezná.
    data = _package()
    gen = data["genetika"]
    for item in gen["interakce"]:
        if item["title"] == "ACE × ACTN3":
            item["title"] = "ACE a ACTN3"
    gen["interakce"] = [i for i in gen["interakce"] if i["title"] == "ACE a ACTN3"]
    gen["varianty"] = [v for v in gen["varianty"] if v["rsid"] != "rs1799752"]
    gen["karty"] = [c for c in gen["karty"] if c["varianta"] != "rs1799752"]
    gen["nepripustne_vyroky"][0]["text"] = "jste rozený sprinter"
    gen["oblasti"] = [d for d in gen["oblasti"] if d["code"] not in ("prazdna", "s_kartou", "kofein")]

    _, client = _user(org, Role.ADMIN, "spravce")
    upload = SimpleUploadedFile("genetika-web.json", json.dumps(data).encode("utf-8"),
                                content_type="application/json")
    client.post("/nastaveni/prenos/", {"balicek": upload})
    item = SettingsTransfer.objects.get(direction=SettingsTransfer.Direction.IN)
    nahled = item.counts["nahled"]
    assert nahled["interakce variant"] == {"nove": 1, "zmenene": 0, "beze_zmeny": 0, "smazane": 2}
    assert nahled["nepřípustné výroky"] == {"nove": 1, "zmenene": 0, "beze_zmeny": 0, "smazane": 1}
    assert nahled["oblasti"]["smazane"] == 1
    html = client.get(f"/nastaveni/prenos/{item.pk}/").content.decode()
    assert "Smazané" in html and "smazaných v genetice" in html and "v genetice smaže" in html
    assert GeneInteraction.objects.count() == 4              # náhled nic nezměnil

    response = client.post(f"/nastaveni/prenos/{item.pk}/", {"akce": "nacist"}, follow=True)
    assert "4 smazaných v genetice" in response.content.decode()
    assert set(GeneInteraction.objects.values_list("title", flat=True)) == {
        "ACE a ACTN3", "Varianta mimo balíček", "Cizí pracoviště"}
    assert list(ForbiddenStatement.objects.filter(card__isnull=True)
                .values_list("text", flat=True)) == ["jste rozený sprinter"]
    assert not Domain.objects.filter(code="prazdna").exists()
    assert Domain.objects.filter(code="s_kartou").exists()       # má kartu – zůstane
    assert Domain.objects.filter(code="kofein").exists()         # výchozí oblast zůstane vždy

    again = transfer.import_catalog(data, default_org=org)
    assert again["interakce variant"] == {"nove": 0, "zmenene": 0, "beze_zmeny": 1, "smazane": 0}
    assert again["oblasti"]["smazane"] == 0


def test_balicek_jen_genetika_a_clanky(org):
    seed_genetics()                                   # dotazník ke genetice
    Questionnaire.objects.create(code="jiny", name="Jiný dotazník")
    MetricDef.objects.create(code="vyska_v", name="Výška výskoku", family=TestFamily.FORCE_PLATE,
                             unit="cm")
    Domain.objects.get(code="vykon").metrics.set(MetricDef.objects.filter(code="vyska_v"))
    _card(_variant(org))
    Article.objects.create(title="Článek o genetice", doi="10.9999/gen", year=2022,
                           status=Article.Status.APPROVED)

    _, client = _user(org, Role.ADMIN, "spravce")
    response = client.post("/nastaveni/prenos/", {"akce": "stahnout", "obsah": "genetika"})
    assert response["Content-Disposition"].startswith('attachment; filename="genetika-ftvs-')
    data = json.loads(response.content.decode("utf-8"))
    assert set(data) == {"format", "meta", "clanky", "dotazniky", "genetika"}
    assert data["meta"]["obsah"] == "genetika"
    assert [q["code"] for q in data["dotazniky"]] == ["genetika"]
    assert SettingsTransfer.objects.get().original_name.startswith("genetika-ftvs-")

    _druha_instance()
    counts = transfer.import_catalog(data, default_org=org)
    assert set(counts) <= GENETICS_LABELS
    assert GeneCard.objects.filter(variant__rsid="rs1815739").exists()
    assert Article.objects.filter(doi="10.9999/gen").exists()
    assert list(Domain.objects.get(code="vykon").metrics.values_list("code", flat=True)) == [
        "vyska_v"]

    # Ukazatel, který tu chybí (balíček bez katalogu testů): srozumitelná chyba, nic se nezapíše.
    chybi = copy.deepcopy(data)
    next(d for d in chybi["genetika"]["oblasti"] if d["code"] == "vykon")["ukazatele"] = [
        "neznamy_ukazatel"]
    with pytest.raises(transfer.ImportError_, match="neznamy_ukazatel.*celý balíček"):
        transfer.preview_catalog(chybi, default_org=org)

    upload = SimpleUploadedFile("genetika.json", json.dumps(data).encode("utf-8"),
                                content_type="application/json")
    client.post("/nastaveni/prenos/", {"balicek": upload})
    item = SettingsTransfer.objects.get(direction=SettingsTransfer.Direction.IN)
    html = client.get(f"/nastaveni/prenos/{item.pk}/").content.decode()
    assert "jen genetiku a články" in html
    html = client.get("/nastaveni/prenos/").content.decode()
    assert "Jen genetika a články" in html


def test_vychozi_ukazatele_oblasti_se_doplni_jen_jednou(org):
    # Fixture založila oblasti dřív, než katalog ukazatele měl – výkon je zatím nemá.
    vykon = Domain.objects.get(code="vykon")
    assert not vykon.metrics.exists() and not vykon.metrics_seeded
    for code in DOMAIN_METRICS["vykon"]:
        MetricDef.objects.create(code=code, name=code, family=TestFamily.FORCE_PLATE, unit="x")
    seed_domains()
    vykon.refresh_from_db()
    assert vykon.metrics_seeded and vykon.metrics.count() == len(DOMAIN_METRICS["vykon"])

    # Správce odškrtne všechny ukazatele – další start aplikace je nevrátí.
    _, client = _user(org, Role.ADMIN, "spravce")
    client.post(reverse("genetics_domain_edit", args=[vykon.pk]),
                {"nazev": vykon.name, "poradi": str(vykon.order)})
    seed_domains()
    assert not vykon.metrics.exists()

    # Migrace: oblast, která ukazatele už má, se označí jako doplněná.
    hmotnost = Domain.objects.get(code="hmotnost")
    hmotnost.metrics.set(MetricDef.objects.filter(code="vo2max"))
    Domain.objects.filter(pk=hmotnost.pk).update(metrics_seeded=False)
    migration = importlib.import_module("apps.genetics.migrations.0007_prenos_jmen_a_ukazatelu")
    migration.mark_seeded(django_apps, None)
    hmotnost.refresh_from_db()
    assert hmotnost.metrics_seeded
