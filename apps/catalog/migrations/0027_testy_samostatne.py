"""
Testy jsou samostatné: produkt je výběr testů (TestKind.protocols, dříve shared_tests).
Každý test se zařadí do produktu, kam dosud patřil (Protocol.family) – vedle testů
přidaných z jiných produktů. Nic se neztratí: testy zůstanou tam, kde byly.
"""

from django.db import migrations, models


def fill(apps, schema_editor):
    TestKind = apps.get_model("catalog", "TestKind")
    Protocol = apps.get_model("catalog", "Protocol")
    through = TestKind._meta.get_field("protocols").remote_field.through
    kinds = dict(TestKind.objects.values_list("code", "pk"))
    have = set(through.objects.values_list("testkind_id", "protocol_id"))
    new = []
    for pk, family in Protocol.objects.values_list("pk", "family"):
        kind = kinds.get(family)
        if kind is not None and (kind, pk) not in have:
            new.append(through(testkind_id=kind, protocol_id=pk))
            have.add((kind, pk))
    through.objects.bulk_create(new)


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0026_produkty"),
    ]

    operations = [
        migrations.RenameField(model_name="testkind", old_name="shared_tests",
                               new_name="protocols"),
        migrations.AlterField(
            model_name="testkind",
            name="protocols",
            field=models.ManyToManyField(
                blank=True,
                help_text="Testy, které se v produktu měří. Testy jsou samostatné – jeden test "
                          "může být ve více produktech; odebráním z produktu se test nemění.",
                related_name="products",
                to="catalog.protocol",
                verbose_name="testy",
            ),
        ),
        migrations.AlterField(
            model_name="protocol",
            name="family",
            field=models.CharField(
                help_text="Kód produktu (TestKind), kde test vznikl – metodika v Souvislostech "
                          "mezi metodikami. Ve kterých produktech test je, určují produkty "
                          "(TestKind.protocols).",
                max_length=20,
                verbose_name="výchozí produkt",
            ),
        ),
        migrations.AlterField(
            model_name="metricdef",
            name="family",
            field=models.CharField(
                help_text="Kód produktu (TestKind), kde ukazatel vznikl – metodika "
                          "v Souvislostech mezi metodikami. Ukazatel nastavuje metodik produktu, "
                          "ve kterém je test, který ho měří.",
                max_length=20,
                verbose_name="výchozí produkt",
            ),
        ),
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
