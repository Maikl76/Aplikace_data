"""
Klient místo sportovce (12/2026): popisky polí a uložený údaj „skladba podle“ u zpráv.
Vydané dokumenty se nemění – mají obsah zmrazený.
"""

import django.db.models.deletion
from django.db import migrations, models


def _rename(apps, old, new):
    Report = apps.get_model("reports", "Report")
    for pk, source in Report.objects.filter(composition_source__contains=old).values_list(
            "pk", "composition_source"):
        Report.objects.filter(pk=pk).update(composition_source=source.replace(old, new))


def forwards(apps, schema_editor):
    _rename(apps, "pro sportovce", "pro klienta")


def backwards(apps, schema_editor):
    _rename(apps, "pro klienta", "pro sportovce")


class Migration(migrations.Migration):

    dependencies = [
        ("reports", "0022_sablona_produktu"),
        ("subjects", "0012_klient_misto_sportovce"),
    ]

    operations = [
        migrations.AlterField(
            model_name="modeltrial",
            name="audience",
            field=models.CharField(
                choices=[
                    ("sportovec", "Klient"),
                    ("trener", "Trenér"),
                    ("lekar", "Lékař / fyzioterapeut"),
                ],
                max_length=10,
                verbose_name="pro koho",
            ),
        ),
        migrations.AlterField(
            model_name="report",
            name="audience",
            field=models.CharField(
                choices=[
                    ("sportovec", "Klient"),
                    ("trener", "Trenér"),
                    ("lekar", "Lékař / fyzioterapeut"),
                ],
                default="trener",
                max_length=10,
                verbose_name="pro koho",
            ),
        ),
        migrations.AlterField(
            model_name="report",
            name="show_name",
            field=models.BooleanField(
                default=False,
                help_text="Zpráva uvede vedle kódu i jméno klienta. Otevřít ji pak v aplikaci smějí jen uživatelé, kteří jméno smějí vidět (správce, laborant).",
                verbose_name="jméno klienta ve zprávě",
            ),
        ),
        migrations.AlterField(
            model_name="report",
            name="subject",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="reports",
                to="subjects.subject",
                verbose_name="klient",
            ),
        ),
        migrations.AlterField(
            model_name="reportstyle",
            name="audience",
            field=models.CharField(
                choices=[
                    ("sportovec", "Klient"),
                    ("trener", "Trenér"),
                    ("lekar", "Lékař / fyzioterapeut"),
                ],
                max_length=10,
                verbose_name="pro koho",
            ),
        ),
        migrations.AlterField(
            model_name="reporttemplate",
            name="audience",
            field=models.CharField(
                choices=[
                    ("sportovec", "Klient"),
                    ("trener", "Trenér"),
                    ("lekar", "Lékař / fyzioterapeut"),
                ],
                max_length=10,
                verbose_name="pro koho",
            ),
        ),
        migrations.AlterField(
            model_name="teamreport",
            name="subjects",
            field=models.ManyToManyField(
                blank=True,
                related_name="team_reports",
                to="subjects.subject",
                verbose_name="klienti",
            ),
        ),
        migrations.RunPython(forwards, backwards),
    ]
