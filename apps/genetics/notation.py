"""
Jak laboratoř píše výsledky – potvrzené jednou podle vzorového výsledku.

Stejný genotyp jde zapsat písmeny karty (CT), názvem alel (RX) nebo písmeny z opačného vlákna
DNA (AG místo CT). U genů s písmeny A/T nebo C/G vypadá opačný zápis stejně jako správný:
aplikace by ho z písmen nepoznala a klient by dostal opačný text. Proto se zápis u každého genu
jednou potvrdí a teprve pak jde výsledek opsat – kliknutím na to, co je na papíře. Laboratoř
odpoví, zda píše kladné vlákno (dbSNP); podle kterého vlákna jsou písmena na kartě, ví gen sám
(``GeneVariant.opposite_strand`` – články někdy píšou podle genu na záporném vlákně).

Zápis leží v položce panelu (``PanelItem.genotype_map``: zápis laboratoře → genotyp karty;
prázdné = laboratoř píše stejně jako karta) a s ním, kdo a kdy ho potvrdil.
"""

from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from .models import GeneticSample, Genotype, PanelItem, person_label

COMPLEMENT = {"A": "T", "T": "A", "C": "G", "G": "C"}
CARD, ALIAS, OPPOSITE, OTHER = "karta", "jiny", "opacne", "vlastni"
# Otázka pro laboratoř; odpověď rozhodne geny, u kterých to z písmen nejde poznat.
LAB_QUESTION = ("Píšete genotypy podle kladného (forward) vlákna DNA, jak je uvádí databáze "
                "dbSNP?")


@dataclass(frozen=True)
class Form:
    """Jeden možný zápis: co laboratoř napíše pro každý genotyp karty."""

    key: str
    writes: tuple          # ((zápis laboratoře, genotyp karty), …) v pořadí genotypů karty
    note: str = ""

    @property
    def map(self) -> dict:
        return {} if self.key == CARD else dict(self.writes)

    @property
    def text(self) -> str:
        return " / ".join(lab for lab, _ in self.writes)


def _letters(variant) -> set:
    return set("".join(str(g) for g in variant.genotypes))


def is_dna(variant) -> bool:
    """Genotypy psané dvěma písmeny DNA (ne inzerce a delece ani názvy alel)."""
    return (bool(variant.genotypes) and _letters(variant) <= set(COMPLEMENT)
            and all(len(str(g)) == 2 for g in variant.genotypes))


def is_ambiguous(variant) -> bool:
    """Opačné vlákno dá stejná písmena (A/T, C/G) – zápis se z výsledku samotného nepozná."""
    return is_dna(variant) and {COMPLEMENT[x] for x in _letters(variant)} == _letters(variant)


def _flip(genotype: str) -> str:
    return "".join(sorted(COMPLEMENT[x] for x in genotype))


def forms(variant) -> list[Form]:
    """Možné zápisy laboratoře: jako karta, názvy alel, opačné vlákno."""
    out = [Form(CARD, tuple((g, g) for g in variant.genotypes))]
    aliases = [(variant.alias(g), g) for g in variant.genotypes]
    if all(lab for lab, _ in aliases):
        out.append(Form(ALIAS, tuple(aliases)))
    if is_dna(variant):
        out.append(Form(OPPOSITE, tuple((_flip(g), g) for g in variant.genotypes),
                        note="opačné vlákno DNA"))
    return out


def reads_forward(variant, form: Form) -> bool:
    """Je tenhle zápis (jako karta / opačný) podle kladného vlákna DNA, jak ho uvádí dbSNP?"""
    return (form.key == CARD) != variant.opposite_strand


def options(variant) -> list[tuple[str, str]]:
    """
    Nabídka zápisů pro stránku: (klíč, co se nabídne). U genu, kde opačné vlákno dá stejná
    písmena, by samotná písmena nic neřekla – nabídne se odpověď laboratoře na otázku o vlákně.
    """
    found = forms(variant)
    if not is_ambiguous(variant):
        return [(f.key, f.text) for f in found]
    out = [(f.key, f.text) for f in found if f.key == ALIAS]
    strands = sorted((f for f in found if f.key != ALIAS),
                     key=lambda f: not reads_forward(variant, f))
    return [(f.key, "Ano, kladné vlákno" if reads_forward(variant, f)
             else "Ne, čte opačné vlákno") for f in strands] + out


def forget(variant) -> None:
    """Písmena na kartě se změnila: potvrzený zápis laboratoře už neplatí, potvrdí se znovu."""
    PanelItem.objects.filter(variant=variant).update(
        genotype_map={a: g for g, a in (variant.genotype_aliases or {}).items() if a},
        confirmed_at=None, confirmed_by=None, confirmed_by_name="")


def _clean(text: str) -> str:
    return "".join((text or "").upper().replace("/", "").replace("-", "").split())


def current(item) -> Form:
    """Zápis, který položka panelu používá teď."""
    mapping = {_clean(k): v for k, v in (item.genotype_map or {}).items()}
    known = forms(item.variant)
    if not mapping:
        return known[0]
    for form in known:
        if {_clean(lab): g for lab, g in form.writes} == mapping:
            return form
    by_genotype: dict = {}
    for lab, genotype in (item.genotype_map or {}).items():
        by_genotype.setdefault(genotype, lab)
    return Form(OTHER, tuple((by_genotype.get(g, g), g) for g in item.variant.genotypes))


def writes(item) -> list[tuple[str, str]]:
    """Co laboratoř píše pro jednotlivé genotypy karty – nabídka při opisování výsledku."""
    return list(current(item).writes)


def own_form(variant, typed: dict) -> Form:
    """Vlastní zápis: ke každému genotypu karty jedno označení laboratoře, každé jiné."""
    rows = [(" ".join((typed.get(g) or "").split())[:16], g) for g in variant.genotypes]
    if not all(lab for lab, _ in rows):
        raise ValueError(f"{variant.topic}: doplňte, co laboratoř píše u každého výsledku.")
    if len({_clean(lab) for lab, _ in rows}) != len(rows):
        raise ValueError(f"{variant.topic}: dva výsledky mají stejný zápis.")
    return Form(OTHER, tuple(rows))


def same(item, form: Form) -> bool:
    return ({_clean(k): v for k, v in current(item).writes}
            == {_clean(k): v for k, v in form.writes})


def samples_of(item):
    """Zapsané výsledky genu (u platných a čekajících vzorků) – jen z laboratoře."""
    return Genotype.objects.filter(
        sample__panel=item.panel, variant=item.variant,
        sample__status__in=(GeneticSample.Status.RECEIVED, GeneticSample.Status.VERIFIED))


@transaction.atomic
def confirm(item, form: Form, *, by, reread: bool = False) -> int:
    """
    Potvrdí zápis genu. ``reread`` = zápis byl nastavený špatně, dřív opsané výsledky se přečtou
    znovu podle nového; jinak zůstanou, jak byly (laboratoř zápis změnila až teď). Vrací, kolika
    výsledkům se genotyp změnil.
    """
    item.genotype_map = form.map
    item.confirmed_at, item.confirmed_by = timezone.now(), by
    item.confirmed_by_name = person_label(by)
    item.save(update_fields=["genotype_map", "confirmed_at", "confirmed_by",
                             "confirmed_by_name"])
    return _reread(item) if reread else 0


def _reread(item) -> int:
    from .services import normalize

    changed = 0
    for genotype in samples_of(item).select_related("sample", "variant"):
        raw = genotype.raw
        value, quality = normalize(item, raw)
        if (value or "") != genotype.value or quality != genotype.quality:
            genotype.set_values(raw, value)
            genotype.quality = quality
            genotype.save()
            changed += 1
    return changed


def panel_of(user):
    """Panel laboratoře, se kterým se pracuje (první aktivní), nebo None."""
    from .models import GenePanel
    from .views import _catalog

    return _catalog(GenePanel, user).filter(is_active=True).order_by("pk").first()


def items(panel) -> list[PanelItem]:
    return list(panel.active_items()) if panel is not None else []


def is_uncertain(item) -> bool:
    """
    Výsledek genu se zatím nedá spolehlivě přečíst: opačné vlákno dá stejná písmena a nikdo
    nepotvrdil, které laboratoř píše. Zpráva o něm do té doby nic neřekne – ani o výsledku
    opsaném dřív, než se zápis začal potvrzovat.
    """
    return item.confirmed_at is None and is_ambiguous(item.variant)


def unconfirmed(panel) -> list[PanelItem]:
    return [i for i in items(panel) if i.confirmed_at is None]
