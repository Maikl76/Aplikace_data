"""
Vrácení rozhodnutí v revizi krok za krokem jedním klikem: hned po akci (pruh
„Vrátit“) i později v souhrnu karty, dokud karta není schválená a text se
mezitím nezměnil. Text se vrátí přesně (i se značkou [OVĚŘIT]), úkol zpět do
fronty a v historii zůstane rozhodnutí i jeho vrácení.
"""

import copy
import json

from django.urls import reverse

from apps.catalog import transfer
from apps.core.models import Role
from apps.evidence.models import Article
from apps.genetics import review
from apps.genetics import transfer as genetics_transfer
from apps.genetics.models import (
    REVIEW_REASON,
    CardRevision,
    CardSource,
    GeneCard,
    ReviewProposal,
)
from tests.test_genetika import _user
from tests.test_genetika_revize import karta, org  # noqa: F401  (fixtury)
from tests.test_genetika_revize_ai import CANDIDATE
from tests.test_llm import model  # noqa: F401  (falešný model)

BAR = 'data-testid="vratit-pruh"'
BAR_UNDO = 'name="zpet" value="ukol"'


def _text(card, genotype):
    return card.genotype_texts.get(genotype=genotype)


def _urls(card):
    return (reverse("genetics_review_task", args=[card.pk]),
            reverse("genetics_review_summary", args=[card.pk]),
            reverse("genetics_review_undo", args=[card.pk]))


def test_prijaty_navrh_ai_jde_hned_vratit(karta, org, model):  # noqa: F811
    card = karta["card"]
    lab, client = _user(org, Role.LAB, "laborant")
    url, summary_url, undo_url = _urls(card)
    cc = review.find(review.tasks_for(card),
                     f"text:genotyp:{_text(card, 'CC').pk}:client_text")
    before = cc.current
    ReviewProposal.objects.create(card=card, task_key=cc.key, base=cc.base, status="ready",
                                  decision="overeno", model="testovaci-model",
                                  justification="S1 velikost efektu uvádí.")
    progress = review.progress(card)

    # Přijetí: na další stránce pruh se zprávou a „Vrátit“ (jen hned po akci).
    page = client.post(url, {"ukol": cc.key, "base": cc.base, "akce": "navrh"},
                       follow=True).content.decode()
    rec = card.revisions.get(task_key=cc.key)
    assert _text(card, "CC").client_text == review.strip_markers(before)
    assert BAR in page and "Návrh AI přijat" in page and BAR_UNDO in page
    assert f'name="zaznam" value="{rec.pk}"' in page
    assert BAR not in client.get(url).content.decode()
    assert review.progress(card)["done"] == progress["done"] + 1

    # Vrátit: text přesně jako předtím (i se značkou), úkol zpět ve frontě s návrhem AI.
    response = client.post(undo_url, {"zaznam": rec.pk, "zpet": "ukol"})
    assert response.url == f"{url}?ukol={cc.key}"
    assert _text(card, "CC").client_text == before and "[S1, OVĚŘIT" in before
    rec.refresh_from_db()
    assert rec.reverted and rec.decision == "accepted"           # rozhodnutí v historii zůstane
    back = card.revisions.get(part="Vráceno: Text pro genotyp CC (RR)")
    assert back.is_undo_record and back.decided_by == lab
    assert back.original == review.strip_markers(before) and back.proposal == before
    assert back.decision_note.startswith("Vráceno rozhodnutí „upravit podle návrhu“: Návrh AI")
    proposal = ReviewProposal.objects.get(task_key=cc.key)
    assert proposal.status == "ready" and proposal.accepted_by is None
    assert review.find(review.tasks_for(card), cc.key) is not None
    assert review.progress(card) == progress                    # vrácené se nepočítá jako hotové
    page = client.get(response.url).content.decode()
    assert "vráceno – úkol je zase k vyřešení" in page and "Přijmout návrh" in page

    # Podruhé to nejde; souhrn ukáže obojí a „Vrátit“ už u nich není.
    text = client.post(undo_url, {"zaznam": rec.pk, "zpet": "souhrn"}, follow=True)
    assert "už je vrácené" in text.content.decode()
    assert "už je vrácené" in review.undo_problem(card, back)
    summary = client.get(summary_url).content.decode()
    assert ">vráceno<" in summary and ">vrácení rozhodnutí<" in summary
    assert f'name="zaznam" value="{rec.pk}"' not in summary
    assert f'name="zaznam" value="{back.pk}"' not in summary
    assert ">vráceno<" in client.get(reverse("genetics_card", args=[card.pk])).content.decode()


def test_vratit_jde_jen_dokud_se_text_nezmenil_a_karta_neni_schvalena(karta, org):  # noqa: F811
    card = karta["card"]
    lab, client = _user(org, Role.LAB, "laborant")
    _, summary_url, undo_url = _urls(card)
    lim = review.find(review.tasks_for(card), "text:karta:limitations")
    review.act(card, lim, "overeno", user=lab)
    rec = card.revisions.get(task_key=lim.key)
    assert rec.is_review_change and rec.reason.startswith(REVIEW_REASON)
    assert f'name="zaznam" value="{rec.pk}"' in client.get(summary_url).content.decode()

    # Text mezitím někdo upravil: vrácení by jeho práci přepsalo – nejde.
    card.refresh_from_db()
    card.limitations = "Z genotypu nelze určit výkon – upraveno ručně [S1]."
    card.save()
    assert "Text se od rozhodnutí změnil" in review.undo_problem(card, rec)
    assert f'name="zaznam" value="{rec.pk}"' not in client.get(summary_url).content.decode()
    page = client.post(undo_url, {"zaznam": rec.pk, "zpet": "souhrn"}, follow=True)
    assert "Text se od rozhodnutí změnil" in page.content.decode()
    card.refresh_from_db()
    assert "upraveno ručně" in card.limitations

    # Schválená karta je neměnná – vrátit nejde, ani když text zase sedí.
    GeneCard.objects.filter(pk=card.pk).update(limitations=rec.proposal,
                                               status=GeneCard.Status.APPROVED)
    card.refresh_from_db()
    assert "není návrh ani v revizi" in review.undo_problem(card, rec)
    assert f'name="zaznam" value="{rec.pk}"' not in client.get(summary_url).content.decode()

    # Kdo revizi nedělá, nevrací (trenéra aplikace pošle do jeho části, výzkumníkovi odmítne).
    GeneCard.objects.filter(pk=card.pk).update(limitations=rec.proposal, status=GeneCard.Status.DRAFT)
    for role, name in ((Role.COACH, "trener"), (Role.RESEARCHER, "vyzkumnik")):
        _, other = _user(org, role, name)
        assert other.post(undo_url, {"zaznam": rec.pk}).status_code in (302, 403)
    rec.refresh_from_db()
    assert not rec.reverted and not card.revisions.filter(part__startswith="Vráceno: ").exists()


def test_rozhodnuti_revizniho_zaznamu_jde_vratit_i_s_textem(karta, org):  # noqa: F811
    card, ab = karta["card"], karta["ab"]
    lab, client = _user(org, Role.LAB, "laborant")
    url, _, undo_url = _urls(card)
    task = review.find(review.tasks_for(card), f"revize:{ab.pk}")
    page = client.post(url, {"ukol": task.key, "base": task.base, "akce": "accepted",
                             "duvod": "Návrh odpovídá zdrojům karty."}, follow=True)
    ab.refresh_from_db()
    assert _text(card, "CT").client_text == "Byl zjištěn genotyp CT (RX)."
    assert ab.text_before == "Zjištěn genotyp CT." and not ab.is_review_change
    assert f'name="zaznam" value="{ab.pk}"' in page.content.decode()

    client.post(undo_url, {"zaznam": ab.pk, "zpet": "ukol"})
    ab.refresh_from_db()
    assert _text(card, "CT").client_text == "Zjištěn genotyp CT."
    assert (ab.decision, ab.decision_note, ab.decided_by, ab.text_before) == ("open", "", None, None)
    assert review.find(review.tasks_for(card), f"revize:{ab.pk}") is not None
    back = card.revisions.get(part="Vráceno: Interpretace genotypu CT")
    assert back.original == "Byl zjištěn genotyp CT (RX)." and back.proposal == "Zjištěn genotyp CT."
    assert "Návrh odpovídá zdrojům karty." in back.decision_note

    # Jen doplněné odůvodnění k dřívějšímu rozhodnutí se z pruhu nevrací (rozhodl někdo dřív).
    CardRevision.objects.filter(pk=ab.pk).update(decision="rejected")
    task = review.find(review.tasks_for(card), f"revize:{ab.pk}")
    assert task.problems == ["rozhodnuto bez odůvodnění"]
    page = client.post(url, {"ukol": task.key, "base": task.base, "akce": "oduvodnit",
                             "duvod": "Původní znění je přesnější."}, follow=True).content.decode()
    assert BAR in page and "odůvodnění doplněno" in page and BAR_UNDO not in page


def test_kontrola_neprepise_zapisy_z_revize_a_k_rozhodnuti_vrati_text(karta, org):  # noqa: F811
    card, ab = karta["card"], karta["ab"]
    lab, client = _user(org, Role.LAB, "laborant")
    lim = review.find(review.tasks_for(card), "text:karta:limitations")
    review.act(card, lim, "overeno", user=lab)
    rec = card.revisions.get(task_key=lim.key)
    url = reverse("genetics_card_step", args=[card.pk, "kontrola"])
    page = client.get(url).content.decode()
    assert f'name="rev_decision_{rec.pk}"' not in page and "Vrátit jde v souhrnu karty" in page
    assert f'name="rev_decision_{ab.pk}"' in page

    # Zápis z revize krok za krokem se tu nezmění ani podvrženým formulářem.
    client.post(url, {"akce": "ulozit", f"rev_decision_{rec.pk}": "open", f"rev_note_{rec.pk}": ""})
    rec.refresh_from_db()
    assert rec.decision == "accepted" and rec.decision_note == "Ověřeno ve zdroji karty."

    # Revizní záznam: rozhodnutí text propíše, „K rozhodnutí“ ho vrátí – text odpovídá rozhodnutí.
    note = {f"rev_note_{ab.pk}": "Odpovídá S1."}
    client.post(url, {"akce": "ulozit", f"rev_decision_{ab.pk}": "accepted", **note})
    assert _text(card, "CT").client_text == "Byl zjištěn genotyp CT (RX)."
    client.post(url, {"akce": "ulozit", f"rev_decision_{ab.pk}": "open", **note})
    ab.refresh_from_db()
    assert ab.decision == "open" and ab.text_before is None
    assert _text(card, "CT").client_text == "Zjištěn genotyp CT."


def test_vraceni_odebere_zdroj_ktery_pridal_navrh_ai(karta, org):  # noqa: F811
    card = karta["card"]
    lab, client = _user(org, Role.LAB, "laborant")
    url, _, _ = _urls(card)
    key = f"text:dukaz:{card.evidence.get().pk}:basis_text"
    task = review.find(review.tasks_for(card), key)
    ReviewProposal.objects.create(card=card, task_key=key, base=task.base, status="ready",
                                  decision="upravit", model="testovaci-model",
                                  text="Metaanalýza malých rozdílů [NOVÝ ZDROJ].",
                                  justification="Kandidát to dokládá.", new_source=CANDIDATE)

    def accept():
        task = review.find(review.tasks_for(card), key)
        client.post(url, {"ukol": key, "base": task.base, "akce": "navrh"})
        return card.revisions.filter(task_key=key).order_by("-pk").first()

    # Na nový zdroj S2 odkazuje jen vrácený text – zmizí; článek v knihovně zůstane.
    rec = accept()
    assert card.evidence.get().basis_text == "Metaanalýza malých rozdílů [S2]."
    message, back_key = review.undo(card, rec, user=lab)
    assert back_key == key and "Zdroj S2" in message
    assert not card.sources.filter(label="S2").exists() and Article.objects.filter(pmid="111").exists()
    assert card.evidence.get().basis_text == "Metaanalýza [OVĚŘIT OR]"
    assert "Zdroj S2 přidaný návrhem AI odebrán." in card.revisions.get(
        part__startswith="Vráceno: ").decision_note

    # Znovu přijato a S2 mezitím použil i jiný text karty – zdroj zůstane.
    rec = accept()
    assert CardSource.objects.filter(card=card, label="S2").exists()
    text = _text(card, "CT")
    text.client_text = "Zjištěn genotyp CT [S2]."
    text.save()
    message, _ = review.undo(card, rec, user=lab)
    assert "Zdroj" not in message and card.sources.filter(label="S2").exists()


def test_prenos_nenese_klic_ukolu_a_vraceni_najde_zmenu_podle_obsahu(karta, org):  # noqa: F811
    card = karta["card"]
    lab, _ = _user(org, Role.LAB, "laborant")
    lim = review.find(review.tasks_for(card), "text:karta:limitations")
    review.act(card, lim, "overeno", user=lab)

    data = json.loads(json.dumps(transfer.export_catalog(), default=str))
    item = next(c for c in data["genetika"]["karty"] if c["version"] == 2)
    assert all("task_key" not in row for row in item["revize"])     # čísla řádků jen tady
    row = next(r for r in item["revize"] if r["part"] == lim.title)
    assert row["reverted"] is False and row["reason"].startswith(REVIEW_REASON)
    people = genetics_transfer._People()
    assert not genetics_transfer._sync_children(card, copy.deepcopy(item), people)
    for row in item["revize"]:          # starší balíček nová pole nemá – karta se nezmění
        row.pop("text_before")
        row.pop("reverted")
    assert not genetics_transfer._sync_children(card, item, people)

    # Po přenosu záznam klíč úkolu nemá (a ze starší verze aplikace má v důvodu jen problém
    # úkolu) – pozná se i tak a změněný text se najde podle obsahu.
    rec = card.revisions.get(task_key=lim.key)
    CardRevision.objects.filter(pk=rec.pk).update(
        task_key="", reason="značka k ověření [S1, OVĚŘIT formulaci]")
    rec.refresh_from_db()
    assert rec.is_review_change and review.undo_problem(card, rec) == ""
    _, key = review.undo(card, rec, user=lab)
    card.refresh_from_db()
    assert key == "" and card.limitations == "Z genotypu nelze určit výkon [S1, OVĚŘIT formulaci]."
