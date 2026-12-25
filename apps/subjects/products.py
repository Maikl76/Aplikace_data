"""
Produkty na kartě klienta (``Subject.products``): na co klient přichází. Vybere je, kdo klienta
zakládá; co se u něj pak měří, doplní si karta sama. Klient tak nemusí mít sport a přesto patří
do skupiny: podle karty se kolegům vybírají klienti, které uvidí (apps/core/access.py), skládá
se skupina v Týmovém testování a předvyplní první testovací den.
"""

from apps.core.sqlite import chunks

from .models import Subject


def remember(sessions) -> list[tuple[int, int]]:
    """
    Co se v daných dnech (pk) měří, patří na kartu: produkty dne; u dne bez produktu (sada testů,
    import, objednávka) produkt, do kterého test patří. Vrací, co na kartách přibylo:
    [(klient, produkt)].
    """
    from apps.catalog.membership import products_by_test
    from apps.measurements.models import ProtocolRun, TestSession
    from apps.measurements.planning import DERIVED_PROTOCOLS

    of_day, wanted, tests = TestSession.products.through, set(), set()
    for some in chunks(sessions):
        wanted |= set(of_day.objects.filter(testsession__in=some)
                      .values_list("testsession__subject_id", "testkind_id"))
        tests |= set(ProtocolRun.objects.filter(session__in=some, session__products__isnull=True)
                     .exclude(protocol__code__in=DERIVED_PROTOCOLS)      # dopočítané, neměří se
                     .values_list("session__subject_id", "protocol_id", "protocol__family"))
    by_test = products_by_test({test for _, test, _ in tests}) if tests else {}
    for subject, test, family in tests:
        kinds = by_test.get(test) or []
        # test ve víc produktech: ten, ve kterém vznikl
        kind = next((k for k in kinds if k.code == family), kinds[0] if kinds else None)
        if kind is not None:                    # modul se měří se svým produktem
            wanted |= {(subject, pk) for pk in (kind.pk, kind.parent_id) if pk is not None}
    on_card = Subject.products.through
    have = {pair for some in chunks({subject for subject, _ in wanted})
            for pair in on_card.objects.filter(subject__in=some)
            .values_list("subject_id", "testkind_id")}
    new = sorted(wanted - have)
    on_card.objects.bulk_create([on_card(subject_id=subject, testkind_id=kind)
                                 for subject, kind in new], batch_size=500, ignore_conflicts=True)
    return new


def forget(pairs) -> None:
    """Vrácený import: co na kartu přidal, zmizí – pokud se to u klienta neměří i jinde."""
    from apps.measurements.models import TestSession

    subjects = {subject for subject, _ in pairs}
    for subject, kind in pairs:
        Subject.products.through.objects.filter(subject=subject, testkind=kind).delete()
    for some in chunks(subjects):
        remember(TestSession.objects.filter(subject__in=some).values_list("pk", flat=True))
