from django.db import migrations


def forwards(apps, schema_editor):
    """
    Na kartu klienta patří, co se u něj už měřilo: produkty testovacích dnů a u dnů bez
    produktu (sada testů, import) produkt, do kterého test patří. Dál si karta produkty
    doplňuje sama (apps/subjects/products.py).
    """
    on_card = apps.get_model("subjects", "Subject").products.through
    of_day = apps.get_model("measurements", "TestSession").products.through
    of_test = apps.get_model("catalog", "TestKind").protocols.through
    ProtocolRun = apps.get_model("measurements", "ProtocolRun")

    pairs = set(of_day.objects.values_list("testsession__subject_id", "testkind_id"))
    kinds = {}                                 # {test: [(kód, produkt, produkt, jehož je modulem)]}
    for row in of_test.objects.select_related("testkind").order_by("testkind__order",
                                                                    "testkind__name"):
        kinds.setdefault(row.protocol_id, []).append(
            (row.testkind.code, row.testkind_id, row.testkind.parent_id))
    measured = (ProtocolRun.objects.filter(session__products__isnull=True)
                .exclude(protocol__code__in=("dsi", "eur"))       # dopočítané, neměří se
                .values_list("session__subject_id", "protocol_id", "protocol__family").distinct())
    for subject, test, family in measured:
        found = kinds.get(test) or []
        own = next((k for k in found if k[0] == family), found[0] if found else None)
        if own is not None:
            pairs |= {(subject, pk) for pk in own[1:] if pk is not None}
    on_card.objects.bulk_create([on_card(subject_id=subject, testkind_id=kind)
                                 for subject, kind in sorted(pairs)],
                                batch_size=500, ignore_conflicts=True)


class Migration(migrations.Migration):

    dependencies = [
        ("subjects", "0013_klient_a_produkty"),
        ("measurements", "0011_neobvykle_hodnoty"),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
