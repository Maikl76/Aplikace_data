"""
Testy v produktech (docs/produkty.md): testy jsou samostatné, produkt je jejich výběr
(``TestKind.protocols``) a jeden test může být ve více produktech. Přidání ani odebrání
testu z produktu test nemění, nemaže ani nebere naměřená data. Kdo test nastavuje,
říká ``apps.core.access.test_allowed`` (metodik některého produktu, kde test je).
"""

from .models import TestKind


def products_by_test(protocol_ids=None) -> dict[int, list]:
    """{pk testu: [produkty, ve kterých je]} v pořadí produktů."""
    through = TestKind.protocols.through
    rows = through.objects.select_related("testkind")
    if protocol_ids is not None:
        rows = rows.filter(protocol_id__in=list(protocol_ids))
    out: dict[int, list] = {}
    for row in rows.order_by("testkind__order", "testkind__name"):
        out.setdefault(row.protocol_id, []).append(row.testkind)
    return out


def products_by_metric(metric_ids=None) -> dict[int, list]:
    """{pk ukazatele: [produkty, ve kterých je test, který ho měří]} bez opakování."""
    from .models import ProtocolMetric

    pairs = ProtocolMetric.objects.values_list("metric_id", "protocol_id")
    if metric_ids is not None:
        pairs = pairs.filter(metric_id__in=list(metric_ids))
    pairs = list(pairs)
    by_test = products_by_test({protocol for _, protocol in pairs})
    out: dict[int, list] = {}
    for metric, protocol in pairs:
        for kind in by_test.get(protocol, []):
            if kind not in out.setdefault(metric, []):
                out[metric].append(kind)
    return out


def add_to_default(protocol) -> bool:
    """
    Nový test ze startovního katalogu (seed_catalog, starší soubor katalogu) do produktu
    podle výchozího produktu (``family``) – jen když takový produkt je.
    """
    kind = TestKind.objects.filter(code=protocol.family).first()
    if kind is None:
        return False
    kind.protocols.add(protocol)
    return True
