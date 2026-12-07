from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("reports", "0017_ziva_verze"),
    ]

    operations = [
        migrations.AddField(
            model_name="report",
            name="composition_proposal",
            field=models.JSONField(
                blank=True, null=True,
                help_text="Poslední návrh skladby od jazykového modelu: bloky, důvody, věty pod "
                          "grafy a jak o něm metodik rozhodl.",
                verbose_name="návrh skladby od modelu",
            ),
        ),
        migrations.AddField(
            model_name="report",
            name="summary_skladba",
            field=models.CharField(
                blank=True, max_length=32,
                help_text="Otisk částí skladby, které určují fakta pro souhrn "
                          "(blocks.facts_signature). Když se liší od dnešní skladby, souhrn "
                          "vznikl z jiných faktů.",
                verbose_name="skladba při psaní souhrnu",
            ),
        ),
    ]
