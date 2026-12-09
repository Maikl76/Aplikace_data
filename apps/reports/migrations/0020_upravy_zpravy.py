from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("reports", "0019_tymova_zprava"),
    ]

    operations = [
        migrations.AddField(
            model_name="report",
            name="summary_facts",
            field=models.CharField(
                blank=True, max_length=32, verbose_name="fakta při psaní souhrnu",
                help_text="Otisk faktů, ze kterých souhrn vznikl (adjust.facts_fingerprint). "
                          "Když se liší od dnešních – opravená hodnota, přepočtené nálezy, "
                          "úprava zprávy –, souhrn je ze starších dat."),
        ),
        migrations.AddField(
            model_name="report",
            name="adjustments",
            field=models.JSONField(
                blank=True, default=dict, verbose_name="úpravy ve zprávě",
                help_text="Úpravy částí zprávy diagnostikem s důvodem, kdo a kdy; původní "
                          "znění zůstává u úpravy. Nová verze zprávy je převezme, kde to jde."),
        ),
    ]
