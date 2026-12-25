"""
Provozní logika genetiky: souhlas, vzorky a genotypy, životní cyklus karty.

Zásady, které tu platí bez výjimky:

* bez platného souhlasu „Genetická data“ se genotyp neuloží ani nezobrazí
  a odvolání souhlasu genotypy smaže (vydané zprávy zůstávají jako dokument);
* genetika je jen pro dospělé – věk se ověřuje z data narození;
* do zprávy smí jen to, co potvrdil garant oblasti: buď odpovědi na čtyři otázky u genu
  (answers.py, gene_setup.py), nebo celá karta najednou (approve) – jen bez blokujících
  nedostatků.
"""

import re
from dataclasses import dataclass, field

from django.db import transaction
from django.utils import timezone

from apps.subjects.models import Consent

from . import crypto, wording
from .models import (
    CardEvidence,
    CardRevision,
    CardSource,
    ContextScenario,
    Domain,
    ForbiddenStatement,
    GeneCard,
    GeneticClient,
    GeneticSample,
    Genotype,
    GenotypeText,
    Recommendation,
    ScenarioText,
)
from .wording import MARKER

ADULT_AGE = 18
SCOPE = Consent.Scope.GENETICS


# --- souhlas ------------------------------------------------------------------

@dataclass
class ConsentState:
    consent: Consent | None
    age: int | None
    adult: bool | None          # None = věk není znám
    samples: int = 0

    @property
    def valid(self) -> bool:
        return self.consent is not None

    @property
    def blocked_reason(self) -> str:
        """Proč souhlas nejde udělit (prázdné = jde)."""
        if self.adult is None:
            return "Bez data narození nelze ověřit věk – genetika je jen pro dospělé."
        if not self.adult:
            return f"Genetické testování je v aplikaci jen pro dospělé (od {ADULT_AGE} let)."
        return ""


def consent_state(subject) -> ConsentState:
    valid = next((c for c in subject.consents.filter(scope=SCOPE).order_by("-granted_on", "-pk")
                  if c.is_valid), None)
    age = subject.age
    adult = None if age is None else age >= ADULT_AGE
    return ConsentState(consent=valid, age=age, adult=adult,
                        samples=subject.genetic_samples.count())


def grant_consent(subject, *, by=None, note="") -> Consent:
    state = consent_state(subject)
    if state.blocked_reason:
        raise ValueError(state.blocked_reason)
    if state.consent:
        return state.consent
    who = by.get_username() if by is not None else "aplikace"
    return Consent.objects.create(subject=subject, scope=SCOPE, granted_on=timezone.localdate(),
                                  note=(note or f"uděleno v aplikaci ({who})")[:255])


def revoke_consent(subject, *, by=None) -> int:
    """Odvolá platné souhlasy s genetikou; genotypy smaže signál po uložení."""
    today = timezone.localdate()
    count = 0
    for consent in subject.consents.filter(scope=SCOPE):
        if consent.is_valid:
            consent.revoked_on = today
            consent.save(update_fields=["revoked_on", "updated_at"])
            count += 1
    return count


def purge_genotypes(subject) -> int:
    """Smaže genotypy a cíl sportovce; vzorky zůstanou jako záznam bez dat."""
    deleted, _ = Genotype.objects.filter(sample__subject=subject).delete()
    GeneticClient.objects.filter(subject=subject).update(goal="", goal_at=None)
    GeneticSample.objects.filter(subject=subject).exclude(
        status=GeneticSample.Status.WITHDRAWN).update(
        status=GeneticSample.Status.WITHDRAWN, invalid_reason="souhlas odvolán")
    return deleted


def on_consent_saved(sender, instance, **kwargs):
    if instance.scope == SCOPE and not instance.is_valid and not consent_state(instance.subject).valid:
        purge_genotypes(instance.subject)


def on_consent_deleted(sender, instance, **kwargs):
    if instance.scope == SCOPE:
        try:
            subject = instance.subject
        except Exception:  # sportovec se maže celý – genotypy jdou s ním
            return
        if not consent_state(subject).valid:
            purge_genotypes(subject)


# --- vzorky a genotypy --------------------------------------------------------

def may_view_genotypes(user) -> bool:
    """Genotypy vidí jen účet s přístupem ke genetice (správce vždy); portál ne."""
    from apps.core import access

    return access.can(user, "genetics")


def normalize(item, raw: str) -> tuple[str | None, str]:
    """Kanonický genotyp a kvalita pro zápis z laboratoře (podle položky panelu)."""
    text = (raw or "").strip()
    if not text:
        return None, Genotype.Quality.MISSING
    if text.lower() in {"selhalo", "failed", "fail", "n/a", "na", "-", "—"}:
        return None, Genotype.Quality.FAILED
    value = item.normalize(text)
    return (value, Genotype.Quality.OK) if value else (None, Genotype.Quality.UNCLEAR)


@transaction.atomic
def record_sample(subject, panel, *, by, data: dict, genotypes: dict,
                  verified: bool = False, replaces=None) -> GeneticSample:
    """
    Založí vzorek a genotypy (``genotypes`` = {variant_id: zápis laboratoře}; prázdný zápis =
    na výsledku gen není, gen, který ve slovníku chybí, se teprve opíše).
    Vyžaduje platný souhlas, dospělost a nastavený klíč. ``verified`` = ten, kdo opisoval,
    potvrdil, že výsledek patří klientovi; ``replaces`` = opravovaný vzorek (přestane platit;
    co oprava neobsahuje – vypnuté geny a geny bez potvrzeného zápisu –, se z něj převezme).
    """
    state = consent_state(subject)
    if state.blocked_reason:
        raise ValueError(state.blocked_reason)
    if not state.valid:
        raise ValueError("Sportovec nemá platný souhlas s genetickými daty.")
    if not crypto.configured():
        raise ValueError(crypto.CHYBI)
    sample = GeneticSample.objects.create(
        subject=subject, panel=panel, consent=state.consent, entered_by=by,
        provider=data.get("provider") or panel.provider,
        sampled_on=data.get("sampled_on"), reported_on=data.get("reported_on"),
        external_reference=data.get("external_reference", ""), note=data.get("note", ""))
    written = set()
    given = {str(pk): raw for pk, raw in genotypes.items()}
    for item in panel.active_items():
        if str(item.variant_id) not in given:
            continue
        raw = str(given[str(item.variant_id)] or "")
        value, quality = normalize(item, raw)
        _save_genotype(sample, item.variant, quality, raw, value)
        written.add(item.variant_id)
    if replaces is not None:
        for old in replaces.genotypes.select_related("variant").exclude(variant_id__in=written):
            _save_genotype(sample, old.variant, old.quality, old.raw, old.value)
        invalidate_sample(replaces, reason="nahrazeno opraveným opisem výsledku")
    return verify_sample(sample, by=by) if verified else sample


def _save_genotype(sample, variant, quality, raw, value) -> None:
    genotype = Genotype(sample=sample, variant=variant, quality=quality)
    genotype.set_values(raw, value)
    genotype.save()


def verify_sample(sample, *, by) -> GeneticSample:
    sample.status = GeneticSample.Status.VERIFIED
    sample.verified_by = by
    sample.verified_at = timezone.now()
    sample.invalid_reason = ""
    sample.save(update_fields=["status", "verified_by", "verified_at", "invalid_reason",
                               "updated_at"])
    return sample


def invalidate_sample(sample, *, reason: str) -> GeneticSample:
    sample.status = GeneticSample.Status.INVALID
    sample.invalid_reason = reason[:255]
    sample.save(update_fields=["status", "invalid_reason", "updated_at"])
    return sample


def summary_for(subject, user) -> dict:
    """
    Pro kartu sportovce: stav souhlasu a vzorků, bez samotných genotypů. Účet
    bez přístupu ke genetice se nedozví ani to, že sportovec genetický souhlas
    nebo vzorek má – i to je údaj o genetickém vyšetření.
    """
    if not may_view_genotypes(user):
        return {"may_view": False}
    state = consent_state(subject)
    samples = list(subject.genetic_samples.select_related("panel").order_by("-created_at")[:5])
    return {"state": state, "samples": samples,
            "may_view": may_view_genotypes(user), "key_missing": not crypto.configured()}


# --- životní cyklus karty -----------------------------------------------------

@dataclass
class Issue:
    text: str
    blocking: bool = True


@dataclass
class Checklist:
    issues: list[Issue] = field(default_factory=list)

    @property
    def blocking(self) -> list[Issue]:
        return [i for i in self.issues if i.blocking]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if not i.blocking]

    @property
    def ok(self) -> bool:
        return not self.blocking


def _normalized(text: str) -> str:
    return " ".join((text or "").replace("„", "").replace("“", "").replace('"', "")
                    .lower().split())


def forbidden_in(card, text: str) -> list[str]:
    """Nepřípustné výroky (karty i globální), které se v textu vyskytují."""
    haystack = _normalized(text)
    if not haystack:
        return []
    statements = ForbiddenStatement.objects.filter(card=card) | ForbiddenStatement.objects.filter(
        card__isnull=True)
    return [s.text for s in statements if _normalized(s.text) and _normalized(s.text) in haystack]


# Značky v návrhu textu – [OVĚŘIT …], [S3, OVĚŘIT], [DOPLNIT …] (wording.MARKER): co garant ještě
# neověřil nebo nedoplnil. Do zprávy nesmí – schválení s nimi neprojde, v řádcích důkazů jen
# upozorní.


def marker_in(text: str) -> str:
    """„[OVĚŘIT]“ nebo „[DOPLNIT]“, když text značku obsahuje; jinak prázdné."""
    match = MARKER.search(text or "")
    return f"[{match.group(1)}]" if match else ""


def checklist(card) -> Checklist:
    """Co kartě chybí ke schválení. Blokující nedostatky schválení zastaví."""
    out = Checklist()
    variant = card.variant
    if not variant.genotypes:
        out.issues.append(Issue("Varianta nemá definované genotypy."))
    if not card.biology_client.strip():
        out.issues.append(Issue("Chybí vysvětlení biologické funkce pro klienta."))
    for label, text in (("Vysvětlení pro klienta", card.biology_client),
                        ("Omezení interpretace", card.limitations)):
        if marker := marker_in(text):
            out.issues.append(Issue(f"{label} obsahuje značku k ověření {marker} – nahraďte ji "
                                    "ověřeným údajem."))
    texts = {t.genotype: t for t in card.genotype_texts.all()}
    for genotype in variant.genotypes:
        text = texts.get(genotype)
        if text is None or not text.client_text.strip():
            out.issues.append(Issue(f"Genotyp {genotype} nemá interpretaci pro klienta."))
        elif hits := forbidden_in(card, text.client_text):
            out.issues.append(Issue(f"Interpretace genotypu {genotype} obsahuje nepřípustný "
                                    f"výrok: „{hits[0]}“."))
        elif marker := marker_in(text.client_text):
            out.issues.append(Issue(f"Interpretace genotypu {genotype} obsahuje značku k ověření "
                                    f"{marker}."))
    for number, rec in enumerate(card.recommendations.all(), start=1):
        if not rec.is_active:
            continue            # nechané v kartě, ale do zprávy nejde
        if not wording.client(rec.text):
            out.issues.append(Issue(f"Doporučení č. {number} nemá text – doplňte ho, nebo ho "
                                    "vypněte či smažte."))
        elif not rec.basis:
            out.issues.append(Issue(f"Doporučení „{rec.text[:50]}…“ nemá uvedený důvod."))
        elif hits := forbidden_in(card, rec.text):
            out.issues.append(Issue(f"Doporučení obsahuje nepřípustný výrok: „{hits[0]}“."))
        elif marker := marker_in(rec.text):
            out.issues.append(Issue(f"Doporučení „{rec.text[:50]}…“ obsahuje značku k ověření "
                                    f"{marker}."))
    for scenario in card.scenarios.filter(is_active=True).prefetch_related("texts"):
        for text in scenario.texts.all():
            if marker := marker_in(text.text):
                out.issues.append(Issue(f"Text scénáře „{scenario.statement[:40]}…“ pro "
                                        f"{text.genotype} obsahuje značku k ověření {marker}."))
    for row in card.evidence.all():
        if marker := marker_in(row.basis_text + row.usage):
            out.issues.append(Issue(f"Řádek důkazů {row.code or row.trait} má značku k ověření "
                                    f"{marker}.", blocking=False))
    if not card.evidence.exists():
        out.issues.append(Issue("Karta nemá žádný řádek důkazů (E01…).", blocking=False))
    if not card.sources.exists():
        out.issues.append(Issue("Karta nemá žádný zdroj.", blocking=False))
    for source in card.sources.all():
        if len(source.citation.strip()) < 30:
            out.issues.append(Issue(f"Neúplná citace: „{source.citation.strip()}“.",
                                    blocking=False))
    if any(t.frequency.strip() for t in texts.values()):
        source = variant.frequency_source.strip()
        if not source:
            out.issues.append(Issue("Frekvence genotypů jsou uvedené bez zdroje – zpráva pro "
                                    "lékaře je neukáže, dokud v kroku Varianta nedoplníte "
                                    "konkrétní soubor a dohledatelný zdroj.", blocking=False))
        elif not re.search(r"https?://|doi", source, re.I):
            out.issues.append(Issue("Zdroj frekvencí nemá odkaz (URL nebo DOI) – ověřte, že je "
                                    "dohledatelný a že uvádí konkrétní soubor.", blocking=False))
    revisions = list(card.revisions.all())
    undecided = [r for r in revisions if r.decision == CardRevision.Decision.OPEN]
    if undecided:
        out.issues.append(Issue(f"Nerozhodnuté revizní záznamy ({len(undecided)}) – poznámky "
                                "z podkladů; zprávu neovlivní, rozhodnout je můžete kdykoli.",
                                blocking=False))
    unexplained = [r for r in revisions
                   if r.decision != CardRevision.Decision.OPEN and not r.decision_note.strip()]
    if unexplained:
        out.issues.append(Issue(f"Rozhodnuté revizní záznamy bez odůvodnění "
                                f"({len(unexplained)}): " + ", ".join(r.part for r in unexplained[:3])
                                + ("…" if len(unexplained) > 3 else "") + ".", blocking=False))
    return out


def may_approve(user, card) -> bool:
    return card.variant.domain.is_guarantor(user)


# --- kdo připravuje a upravuje genové karty ---------------------------------------------
# Genové karty (i revize, interakce a návrhy AI k revizi) připravuje a upravuje jen
# správce, garant oblasti (karty své oblasti) a metodik, kterého správce pro oblast
# určil (Kolegové → Přístup). Číst karty může každý v laboratoři; schvaluje jen garant.
EDITORS_TEXT = "Genové karty upravuje správce, garant oblasti nebo metodik určený pro oblast."


def card_domains(user):
    """Oblasti, jejichž genové karty smí účet připravovat a upravovat (queryset)."""
    from django.db.models import Q

    from apps.core import access
    from apps.core.models import Role

    if user is None or not getattr(user, "is_authenticated", False):
        return Domain.objects.none()
    if access.manage(user):
        return Domain.objects.filter(Q(organization__isnull=True)
                                     | Q(organization=user.organization_id))
    rule = Q(guarantors=user)
    if user.role == Role.METHODOLOGIST and not access.waiting(user):
        rule |= Q(card_editors=user)
    return Domain.objects.filter(rule).distinct()


def may_edit_domain(user, domain) -> bool:
    return domain is not None and card_domains(user).filter(pk=domain.pk).exists()


def may_edit_card(user, card) -> bool:
    """Smí účet kartu upravovat (průvodce, revize, odeslání garantovi, nová verze)?"""
    return may_edit_domain(user, card.variant.domain)


def may_manage_cards(user) -> bool:
    """Upravuje účet karty aspoň jedné oblasti? (Nová karta, Revize a schválení.)"""
    return card_domains(user).exists()


def submit_for_review(card) -> GeneCard:
    if card.status != GeneCard.Status.DRAFT:
        raise ValueError("K revizi jde poslat jen návrh.")
    card.status = GeneCard.Status.REVIEW
    card.save(update_fields=["status", "updated_at"])
    return card


def return_to_draft(card) -> GeneCard:
    if card.status != GeneCard.Status.REVIEW:
        raise ValueError("Vrátit k úpravě jde jen kartu v revizi.")
    card.status = GeneCard.Status.DRAFT
    card.save(update_fields=["status", "updated_at"])
    return card


@transaction.atomic
def approve(card, *, by) -> GeneCard:
    """Schválení celé karty: jen garant a jen bez blokujících nedostatků."""
    from . import answers

    if not card.is_editable:
        raise ValueError("Schválit jde jen návrh karty.")
    if not may_approve(by, card):
        raise PermissionError("Kartu smí schválit jen garant oblasti "
                              f"„{card.variant.domain.name}“.")
    check = checklist(card)
    if not check.ok:
        raise ValueError("Kartu nejde schválit: " + " ".join(i.text for i in check.blocking))
    previous = card.variant.cards.filter(status=GeneCard.Status.APPROVED).exclude(pk=card.pk)
    for old in previous:
        old.status = GeneCard.Status.SUPERSEDED
        old.save(update_fields=["status", "updated_at"])
        if card.supersedes_id is None:
            card.supersedes = old
    card.status = GeneCard.Status.APPROVED
    card.approved_by = by
    card.approved_by_name = ""
    card.approved_at = timezone.now()
    # schválením celé karty garant odpověděl na všechny čtyři otázky (a návrhy k nim vyřídil)
    card.answers = {key: {"kdo": card.approver_label, "kdy": card.approved_at.isoformat(),
                          "otisk": answers.fingerprint(card, key)} for key in answers.KEYS}
    card.save()
    return card


def retire(card) -> GeneCard:
    card.status = GeneCard.Status.RETIRED
    card.save(update_fields=["status", "updated_at"])
    return card


@transaction.atomic
def new_version(card, *, by=None) -> GeneCard:
    """Kopie karty jako nový návrh (původní zůstává beze změny)."""
    if card.variant.cards.filter(status__in=GeneCard.EDITABLE).exists():
        raise ValueError("Varianta už má rozpracovanou verzi – dokončete ji.")
    return copy_card(card, by=by)


def copy_card(card, *, by=None, version: int | None = None) -> GeneCard:
    """Nová verze se stejným obsahem jako návrh; co garant potvrdil, zůstává potvrzené."""
    from . import answers

    version = version or (card.variant.cards.order_by("-version").first().version or 0) + 1
    records = {key: {k: v for k, v in entry.items() if k != "navrh"}
               for key, entry in answers.records(card).items()}
    copy = GeneCard.objects.create(
        organization=card.organization, variant=card.variant, version=version,
        status=GeneCard.Status.DRAFT, supersedes=card,
        review_priorities=card.review_priorities, biology_expert=card.biology_expert,
        biology_client=card.biology_client, effect=card.effect, limitations=card.limitations,
        frequency_note=card.frequency_note, related_areas=list(card.related_areas),
        interactions_loaded=card.interactions_loaded,
        answers={key: entry for key, entry in records.items() if entry} or None,
        created_by=by)
    copy_children(card, copy)
    return copy


def copy_children(source: GeneCard, target: GeneCard) -> None:
    for t in source.genotype_texts.all():
        GenotypeText.objects.create(card=target, genotype=t.genotype, client_text=t.client_text,
                                    expert_text=t.expert_text, frequency=t.frequency,
                                    order=t.order)
    for r in source.recommendations.all():
        Recommendation.objects.create(card=target, genotype=r.genotype, kind=r.kind,
                                      text=r.text, basis=r.basis, merge_key=r.merge_key,
                                      protocol=r.protocol, goals=list(r.goals or []),
                                      is_active=r.is_active, order=r.order)
    for e in source.evidence.all():
        CardEvidence.objects.create(card=target, code=e.code, trait=e.trait,
                                    basis_text=e.basis_text, usage=e.usage,
                                    source_labels=e.source_labels, article=e.article,
                                    order=e.order)
    for s in source.sources.all():
        CardSource.objects.create(card=target, label=s.label, title=s.title,
                                  citation=s.citation, url=s.url, article=s.article,
                                  order=s.order)
    for f in source.forbidden_statements.all():
        ForbiddenStatement.objects.create(card=target, text=f.text, note=f.note)
    for sc in source.scenarios.all():
        new = ContextScenario.objects.create(card=target, kind=sc.kind, title=sc.title,
                                             statement=sc.statement, question=sc.question,
                                             answer_match=dict(sc.answer_match or {}),
                                             condition=sc.condition, is_active=sc.is_active,
                                             order=sc.order)
        for st in sc.texts.all():
            ScenarioText.objects.create(scenario=new, genotype=st.genotype, text=st.text)
