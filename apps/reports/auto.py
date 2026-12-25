"""
Zpráva se připraví sama.

Jakmile jsou všechny testy dne vyplněné – hodnotu má každý ukazatel (odvozené
testy a vypočtené ukazatele se nepočítají) –, vznikne koncept, aby jazykový model stihl
napsat text dřív, než diagnostik zprávu otevře. Koncept je jeden pro všechny čtenáře
(apps.reports.readers) a nic se nevydává. Den bez konceptu v seznamu K vydání nechybí –
koncept mu vznikne po kliknutí. Vypíná se v Nastavení → Pracoviště a týmy.
"""

import logging

from apps.measurements.planning import DERIVED_PROTOCOLS

from . import services
from .models import Report

logger = logging.getLogger(__name__)


def session_complete(session) -> bool:
    """Každý test dne (mimo odvozených) je vyplněný – hodnotu má každý jeho ukazatel."""
    from apps.measurements import completeness

    runs = [r for r in session.protocol_runs.select_related("protocol")
            if r.protocol.code not in DERIVED_PROTOCOLS]
    return bool(runs) and all(r.stav == completeness.DONE for r in completeness.annotate(runs))


def ensure_draft(session, *, user):
    """
    Založí koncept, pokud je den kompletní, žádná zpráva k němu ještě není
    a pracoviště to má zapnuté. Vrací koncept, nebo None. Den, u kterého
    koncept někdo smazal ručně, se přeskočí – jinak by se koncept po dalším
    uložení hodnoty vracel; ručně ho založit jde dál.
    """
    organization = session.organization
    if organization is None or not organization.auto_draft:
        return None
    if session.draft_deleted or session.reports.exists() or not session_complete(session):
        return None
    try:
        report = services.build_draft(session, user=user)
    except services.ReportError as exc:
        logger.warning("Koncept zprávy pro %s nevznikl sám: %s", session.subject.code, exc)
        return None
    Report.objects.filter(pk=report.pk).update(auto_created=True)
    report.auto_created = True
    return report
