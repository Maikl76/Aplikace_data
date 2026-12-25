"""
Jedna práce pro všechny čtenáře (docs/zpravy.md): u konceptu komu půjde, vybraná doporučení
a podoba pro další čtenáře; pokyny pro model jedny společné.

Rozepsaným konceptům se smažou otisky textu: podle prázdného otisku je stránka zprávy při
prvním otevření převede na novou krátkou podobu (services.renew_old_draft). Vydaných zpráv
se migrace nedotkne.
"""

from django.db import migrations, models


def drafts(apps, schema_editor):
    apps.get_model("reports", "Report").objects.filter(status="draft").exclude(
        kind="genetika").update(summary_skladba="", summary_facts="")


class Migration(migrations.Migration):

    dependencies = [
        ("reports", "0023_klient_misto_sportovce"),
    ]

    operations = [
        migrations.AddField(
            model_name="report",
            name="advice",
            field=models.JSONField(
                blank=True,
                help_text="[{klic, text, zdroj}]; prázdné (null) = ještě se nevybíralo a platí výchozí výběr.",
                null=True,
                verbose_name="vybraná doporučení",
            ),
        ),
        migrations.AddField(
            model_name="report",
            name="advice_offer",
            field=models.JSONField(
                blank=True,
                default=dict,
                help_text="Doporučení, která navrhl jazykový model – jen nabídka k zaškrtnutí.",
                verbose_name="návrh doporučení od modelu",
            ),
        ),
        migrations.AddField(
            model_name="report",
            name="reader_compositions",
            field=models.JSONField(
                blank=True,
                default=dict,
                help_text="Skladba upravená u tohoto konceptu pro jiného čtenáře, než je hlavní: {čtenář: {skladba, podle}}. Jinak platí šablona nebo výchozí skladba.",
                verbose_name="vlastní skladba pro další čtenáře",
            ),
        ),
        migrations.AddField(
            model_name="report",
            name="readers",
            field=models.JSONField(
                blank=True,
                default=list,
                help_text="Čtenáři zaškrtnutí u konceptu. Prázdné = výchozí: klient, a když sdílí výsledky s trenérem, i trenér.",
                verbose_name="komu zpráva půjde",
            ),
        ),
        migrations.AlterField(
            model_name="reportstyle",
            name="audience",
            field=models.CharField(
                blank=True,
                choices=[
                    ("sportovec", "Klient"),
                    ("trener", "Trenér"),
                    ("lekar", "Lékař / fyzioterapeut"),
                ],
                default="",
                max_length=10,
                verbose_name="pro koho",
            ),
        ),
        migrations.AlterField(
            model_name="reportstyle",
            name="kind",
            field=models.CharField(
                choices=[("souhrn", "To hlavní"), ("doporuceni", "Návrh doporučení")],
                default="souhrn",
                max_length=12,
                verbose_name="k čemu",
            ),
        ),
        # popisky stavů a hodnocení
        migrations.AlterField(
            model_name="report",
            name="ai_rating",
            field=models.CharField(
                blank=True,
                choices=[
                    ("dobry", "Dobrý, stačily drobnosti"),
                    ("pouzitelny", "Použitelný, ale bylo co opravit"),
                    ("prepsano", "Nepoužitelný, bylo třeba ho přepsat"),
                ],
                max_length=10,
                verbose_name="hodnocení textu od AI",
            ),
        ),
        migrations.AlterField(
            model_name="report",
            name="status",
            field=models.CharField(
                choices=[
                    ("draft", "Rozepsaná"),
                    ("released", "Vydaná"),
                    ("superseded", "Nahrazená novější verzí"),
                    ("withdrawn", "Stažená z oběhu"),
                ],
                default="draft",
                max_length=12,
                verbose_name="stav",
            ),
        ),
        migrations.AlterField(
            model_name="teamreport",
            name="status",
            field=models.CharField(
                choices=[
                    ("draft", "Rozepsaná"),
                    ("released", "Vydaná"),
                    ("withdrawn", "Stažená z oběhu"),
                ],
                default="draft",
                max_length=10,
                verbose_name="stav",
            ),
        ),
        migrations.RunPython(drafts, migrations.RunPython.noop),
    ]
