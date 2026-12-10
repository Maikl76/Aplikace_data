from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("rules", "0005_navrhy_ai"),
    ]

    operations = [
        migrations.AddField(
            model_name="rule",
            name="window_days",
            field=models.PositiveSmallIntegerField(
                default=0, verbose_name="časové okno (dny)",
                help_text="0 = jen hodnoty testovacího dne. Číslo = poslední hodnota každého "
                          "ukazatele za tolik dní do testovacího dne – spiroergometrie v pondělí "
                          "a síla ve středu se potkají v jednom pravidle; ve zprávě je u hodnoty "
                          "test a datum."),
        ),
        migrations.AddField(
            model_name="rule",
            name="genetics_approvals",
            field=models.JSONField(
                blank=True, default=list, verbose_name="schválení garanty genetiky",
                help_text="U pravidla s genotypem: kteří garanti dotčených genetických oblastí "
                          "tuto verzi schválili [{oblast, nazev_oblasti, kdo, jmeno, kdy}]. Bez "
                          "schválení všech dotčených oblastí pravidlo nálezy nedává."),
        ),
    ]
