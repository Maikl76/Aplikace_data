"""
Kdo pravidlo zapíše, změní, zapne a vyřadí (docs/pravidla.md, docs/metodika.md).

- **Metodik produktu** (nastavení testů) rozhoduje o pravidlech na svých ukazatelích sám:
  o obecných i o pravidle pro sport, který má v rozsahu účtu.
- **Metodik sportu** (nastavení sportů) píše jakákoli pravidla pro své sporty; obecná jen
  s účtem bez omezení na sporty.
- Správce smí vše.

Pravidlo s dotazníkem, semaforem, genotypem nebo se „všemi ukazateli“ nestojí na ukazatelích
jednoho produktu, proto ho metodik produktu bez nastavení sportů nepíše.
"""

from apps.catalog import protocol_setup as setup
from apps.catalog.models import MetricDef
from apps.core import access

from . import souvislosti
from .engine import METRIC_KINDS


def may_write(user) -> bool:
    """Píše účet nějaká pravidla? (Která, říká may_edit.)"""
    return setup.can_edit_sports(user) or setup.can_edit(user)


def own_metrics(user, condition) -> bool:
    """Stojí celá podmínka na ukazatelích produktů, za které účet odpovídá?"""
    leaves = souvislosti.parts(condition)
    codes = [next((leaf[k] for k in METRIC_KINDS if k in leaf), "*") for leaf in leaves]
    if not codes or "*" in codes:
        return False
    allowed = access.allowed_metrics(user)
    return allowed is None or not (
        MetricDef.objects.filter(code__in=codes).exclude(pk__in=allowed).exists())


def may_edit(user, condition, sport_id) -> bool:
    """Smí účet pravidlo s touto podmínkou pro tento sport (None = všechny) zapsat a změnit?"""
    if access.manage(user):
        return True
    if sport_id is not None and not access.sport_allowed(user, sport_id):
        return False
    if setup.can_edit_sports(user) and access.sport_allowed(user, sport_id):
        return True
    return setup.can_edit(user) and own_metrics(user, condition)


def may_edit_rule(user, rule) -> bool:
    return may_edit(user, rule.condition, rule.applies_to_sport_id)
