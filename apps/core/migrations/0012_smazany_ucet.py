from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0011_druhy_testu"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="deleted_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="účet smazán"),
        ),
    ]
