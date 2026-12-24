"""
Poznatky z článků – rozhodování, kontroly a výběr pro stránky.

Článek sám do zprávy nejde. Do zprávy jde **poznatek**, který z něj někdo vytáhl a který
schválil metodik sportu:

- **co ve sportu rozhoduje** – proč na schopnosti ve sportu záleží (věta u silných stránek
  a rezerv, podklad pro nároky sportu);
- **co funguje v tréninku** – směr tréninku pro schopnost, která je u sportovce rezervou.

Znění pro klienta je **bez čísel a bez dávkování**: zpráva říká směr, plán sestaví trenér.
Čísla ze studie patří do pole „co studie zjistila“ (pro laboratoř).

O poznatku pro sport rozhoduje metodik toho sportu (nebo správce), o obecném poznatku
(pro všechny sporty) metodik produktů, metodik se všemi sporty nebo správce.
"""

from __future__ import annotations

import re

from django.db.models import Q
from django.utils import timezone

from .models import Article, Insight

Status = Insight.Status
MAX_STATEMENT, MAX_CLIENT, MAX_QUOTE = 600, 300, 1200

# číslice a slova, která dělají ze směru předpis (kolikrát, kolik sérií)
_DOSAGE = re.compile(r"\d|\b(?:týdně|denně|sérií|série|sériích|opakování)\b", re.IGNORECASE)


def may_decide(user, sport) -> bool:
    """Kdo poznatek schválí, upraví nebo zamítne."""
    from apps.catalog import demands, protocol_setup
    from apps.core import access

    if access.manage(user):
        return True
    if sport is not None:
        return demands.may_edit(user, sport)
    # obecný poznatek: metodik produktu (nastavení testů), nebo metodik se všemi sporty
    return protocol_setup.can_edit(user) or (protocol_setup.can_edit_sports(user)
                                             and access.sport_allowed(user, None))


def client_problem(text: str) -> str:
    """Proč znění pro klienta nejde schválit – nebo ""."""
    text = (text or "").strip()
    if not text:
        return "Doplňte znění pro klienta – jen to jde do zprávy."
    if found := _DOSAGE.search(text):
        return (f"Znění pro klienta je bez čísel a bez dávkování („{found.group(0)}“) – zpráva "
                "říká směr, plán sestaví trenér. Čísla ze studie patří do pole „co studie "
                "zjistila“.")
    return ""


def verify_quote(insight) -> bool:
    """Je doslovná věta v textu článku (hlavní zjištění, abstrakt nebo text PDF)?"""
    from apps.rules import ai

    quote = insight.quote.strip()
    if not quote:
        return False
    try:
        text, _ = ai.article_text(insight.article, full=True)
    except ai.SuggestError:
        return False
    return ai._quote_in(quote, text)


def visible(user):
    """Poznatky, které účet vidí: obecné a pro sporty jeho pracoviště."""
    return (Insight.objects.filter(Q(sport__isnull=True)
                                   | Q(sport__organization=user.organization))
            .select_related("article", "sport", "ability"))


def clean(insight, *, kind, sport, ability, statement, client_text, quote=None) -> list[str]:
    """Nasadí hodnoty z formuláře na poznatek (neuloží) a vrátí chyby."""
    errors = []
    if kind not in Insight.Kind.values:
        errors.append("Vyberte druh poznatku.")
    if ability is None:
        errors.append("Vyberte schopnost, které se poznatek týká.")
    statement = " ".join((statement or "").split())[:MAX_STATEMENT]
    if not statement:
        errors.append("Doplňte, co studie zjistila.")
    insight.kind = kind if kind in Insight.Kind.values else insight.kind
    insight.sport, insight.ability = sport, ability
    insight.statement = statement
    insight.client_text = " ".join((client_text or "").split())[:MAX_CLIENT]
    if quote is not None:
        quote = " ".join(quote.split())[:MAX_QUOTE]
        if quote != insight.quote:
            insight.quote = quote
            insight.quote_verified = verify_quote(insight)
    return errors


def _decided(insight, user, status, reason="") -> None:
    insight.status = status
    insight.reason = reason.strip()[:500]
    insight.decided_by = user
    insight.decided_by_name = user.get_full_name() if user is not None else ""
    insight.decided_at = timezone.now()
    insight.save()


def approve(insight, *, user) -> str:
    """Schválí poznatek – od té chvíle ho zprávy používají. Vrací chybu, nebo ""."""
    if insight.article.status != Article.Status.APPROVED:
        return ("Článek není zařazený v knihovně – poznatek z něj do zpráv nejde. Nejdřív "
                "článek zařaďte.")
    if insight.ability_id is None:
        return "Vyberte schopnost, které se poznatek týká."
    if problem := client_problem(insight.client_text):
        return problem
    _decided(insight, user, Status.APPROVED)
    return ""


def reject(insight, *, user, reason="") -> None:
    _decided(insight, user, Status.REJECTED, reason)


def reopen(insight) -> None:
    """Zpět mezi návrhy (omyl při schválení nebo zamítnutí)."""
    insight.status = Status.PROPOSED
    insight.reason = ""
    insight.decided_by, insight.decided_by_name, insight.decided_at = None, "", None
    insight.save()


def for_sport(sport) -> dict:
    """
    Poznatky sportu pro stránku Nároky sportu: schválené po schopnostech (i obecné)
    a počet návrhů, které čekají na metodika.
    """
    rows = (Insight.objects.filter(Q(sport=sport) | Q(sport__isnull=True))
            .exclude(article__status=Article.Status.REJECTED)
            .select_related("article", "ability"))
    approved: dict[int, list] = {}
    pending = 0
    for insight in rows:
        if (insight.status == Status.APPROVED and insight.ability_id
                and insight.article.status == Article.Status.APPROVED):
            approved.setdefault(insight.ability_id, []).append(insight)
        elif insight.status == Status.PROPOSED and insight.sport_id == sport.pk:
            pending += 1
    return {"approved": approved, "pending": pending,
            "count": sum(len(items) for items in approved.values())}


def counts(user) -> dict:
    """Kolik poznatků je v kterém stavu (pro přehled a kroky)."""
    out = {status: 0 for status in Status.values}
    for status in visible(user).values_list("status", flat=True):
        out[status] += 1
    return out
