"""
Čtyři otázky u genu: Co gen dělá? Co znamená výsledek? Co se z něj poznat nedá? Co doporučit?

Zpráva řekne jen to, na co garant oblasti odpověděl. Odpověď je znění v kartě a k němu záznam
``GeneCard.answers``: kdo a kdy ji potvrdil a otisk znění. Když znění někdo změní jinde (průvodce
kartou, načtení balíčku), otisk nesedí a otázka je zase bez odpovědi – do zprávy se nedostane
nic, co garant neviděl. Schválená karta bez záznamu (``None``) je schválená celá.

Návrh kolegy, který garant není, leží vedle platné odpovědi (``navrh``) a zprávu nemění, dokud
ho garant nepotvrdí. Ukládá apps/genetics/gene_setup.py, stránku skládá gene_views.py.
"""

import hashlib
import json
from dataclasses import dataclass, field

from django.db.models import Prefetch, Q
from django.urls import reverse

from . import services, wording
from .models import GeneCard, GeneVariant, Recommendation, person_label

DOES, MEANS, LIMITS, ADVICE = "dela", "vysledek", "mez", "dop"


@dataclass(frozen=True)
class Question:
    key: str
    title: str
    missing: str          # do věty „Zatím neřekne, co gen dělá.“


QUESTIONS = (
    Question(DOES, "Co gen dělá?", "co gen dělá"),
    Question(MEANS, "Co znamená výsledek?", "co výsledek znamená"),
    Question(LIMITS, "Co se z něj poznat nedá?", "co se z něj poznat nedá"),
    Question(ADVICE, "Co doporučit?", "co doporučit"),
)
KEYS = tuple(q.key for q in QUESTIONS)


def question(key: str) -> Question:
    return next(q for q in QUESTIONS if q.key == key)


# --- obsah a platnost odpovědi -------------------------------------------------------------

def live(variant):
    """Karta, se kterou se pracuje: platná, jinak rozpracovaný návrh, jinak poslední verze."""
    cards = sorted(variant.cards.all(), key=lambda c: -c.version)
    return (next((c for c in cards if c.is_approved), None)
            or next((c for c in cards if c.is_editable), None)
            or (cards[0] if cards else None))


def raw_texts(card, key: str) -> list[str]:
    """Znění odpovědi tak, jak leží v kartě (i se značkami)."""
    if key == DOES:
        return [card.biology_client]
    if key == LIMITS:
        return [card.limitations]
    if key == MEANS:
        texts = {t.genotype: t.client_text for t in card.genotype_texts.all()}
        return [texts.get(g, "") for g in card.variant.genotypes]
    return [r.text for r in card.recommendations.all() if r.is_active]


def content(card, key: str):
    """Obsah odpovědi, jak ho dostane klient – z něj je otisk i porovnání, co se změnilo."""
    if key in (DOES, LIMITS):
        return wording.client(raw_texts(card, key)[0])
    if key == MEANS:
        return dict(zip(card.variant.genotypes, map(wording.client, raw_texts(card, key)),
                        strict=True))
    return [[wording.client(r.text), r.genotype, r.kind, r.basis, r.merge_key,
             r.protocol.code if r.protocol_id else "", sorted(r.goals or [])]
            for r in card.recommendations.all() if r.is_active]


def fingerprint(card, key: str) -> str:
    raw = json.dumps(content(card, key), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def filled(card, key: str) -> bool:
    """Má otázka co říct? Bez doporučení jde gen nechat schválně, ostatní texty chybět nesmí."""
    if key == ADVICE:
        return all(wording.client(t) for t in raw_texts(card, key))
    return bool(card.variant.genotypes) and all(wording.client(t) for t in raw_texts(card, key))


def record_of(card, key: str) -> dict:
    """Záznam odpovědi (kdo, kdy, otisk, návrh); u karty schválené starším postupem dopočtený."""
    if card is None:
        return {}
    if card.answers is None:
        if not card.is_approved:
            return {}
        return {"kdo": card.approver_label, "otisk": fingerprint(card, key),
                "kdy": card.approved_at.isoformat() if card.approved_at else ""}
    return dict(card.answers.get(key) or {})


def records(card) -> dict:
    """Záznamy všech otázek k uložení do ``GeneCard.answers``."""
    return {key: found for key in KEYS if (found := record_of(card, key))}


def valid(card) -> frozenset:
    """Otázky, jejichž odpověď platí: garant ji potvrdil a od té doby se znění nezměnilo."""
    if card is None:
        return frozenset()
    out = set()
    for key in KEYS:
        if (record_of(card, key).get("otisk") == fingerprint(card, key) and filled(card, key)
                and not any(services.marker_in(t) for t in raw_texts(card, key))):
            out.add(key)
    return frozenset(out)


def proposal(card, key: str) -> dict:
    """Návrh kolegy k otázce ({} = žádný)."""
    return record_of(card, key).get("navrh") or {}


# --- stav genu pro seznam a stránku -----------------------------------------------------------

@dataclass
class Gene:
    variant: GeneVariant
    card: GeneCard | None
    answers: dict = field(default_factory=dict)        # klíč → platí
    proposals: dict = field(default_factory=dict)      # klíč → návrh
    guarantors: list = field(default_factory=list)
    mine: bool = False                                 # rozhoduje tenhle účet
    may_edit: bool = False                             # smí aspoň navrhnout
    review: GeneCard | None = None                     # upravená karta čeká na garanta

    @property
    def done(self) -> int:
        return sum(self.answers.values())

    @property
    def total(self) -> int:
        return len(self.answers)

    @property
    def ready(self) -> bool:
        return self.done == self.total

    @property
    def waiting(self) -> int:
        return len(self.proposals) + (1 if self.review else 0)

    @property
    def in_report(self) -> bool:
        """Zpráva o genu něco řekne: bez významu výsledku nemá co."""
        return bool(self.card and self.card.is_approved and self.answers.get(MEANS))

    @property
    def next(self) -> str:
        """Kde pokračovat: garant nejdřív návrhy, jinak první otázka bez odpovědi."""
        if self.mine:
            for key in KEYS:
                if key in self.proposals:
                    return key
        for key in KEYS:
            if not self.answers[key] and (self.mine or key not in self.proposals):
                return key
        return ""

    @property
    def open_url(self) -> str:
        return url(self.variant, self.next if self.may_edit else "")


def url(variant, key: str = "") -> str:
    return reverse("genetics_gene", args=[variant.pk]) + (f"?otazka={key}" if key else "")


def state(user, variant, *, editable=None) -> Gene:
    """Stav jednoho genu; ``editable`` = pk oblastí, které účet upravuje (aby se nečetly znovu)."""
    card = live(variant)
    answered = valid(card)
    domain = variant.domain
    guarantors = [p for p in domain.guarantors.all() if p.is_active]
    if editable is None:
        editable = set(services.card_domains(user).values_list("pk", flat=True))
    review = next((c for c in variant.cards.all() if c.status == GeneCard.Status.REVIEW
                   and card is not None and card.is_approved), None)
    return Gene(
        variant=variant, card=card, answers={key: key in answered for key in KEYS},
        proposals={key: found for key in KEYS if (found := proposal(card, key))},
        guarantors=[person_label(p) for p in guarantors],
        mine=bool(getattr(user, "is_superuser", False)) or any(p.pk == user.pk for p in guarantors),
        may_edit=domain.pk in editable, review=review)


def variants(user):
    """Geny pracoviště i s kartami, texty a garanty – jedním načtením."""
    return (GeneVariant.objects.filter(Q(organization__isnull=True)
                                       | Q(organization=user.organization))
            .select_related("domain").order_by("order", "gene").prefetch_related(
                "domain__guarantors", "cards__approved_by", "cards__genotype_texts",
                Prefetch("cards__recommendations",
                         queryset=Recommendation.objects.select_related("protocol"))))


def genes(user) -> list[Gene]:
    """Všechny geny (i vypnuté) se stavem odpovědí."""
    editable = set(services.card_domains(user).values_list("pk", flat=True))
    out = []
    for variant in variants(user):
        for card in variant.cards.all():
            card.variant = variant          # ať se genotypy nečtou znovu pro každou kartu
        out.append(state(user, variant, editable=editable))
    return out
