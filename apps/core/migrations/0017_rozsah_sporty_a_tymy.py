from django.db import migrations


def forwards(apps, schema_editor):
    """
    Vybrané týmy dřív zužovaly vybrané sporty, teď se sporty a týmy sčítají (smazaný tým tak
    nikomu neotevře ostatní klienty). Každý účet vidí dál přesně ty klienty, co dosud: kdo měl
    vybrané týmy, zůstanou mu jen ty z nich, které patří k jeho sportům.
    """
    Access = apps.get_model("core", "Access")
    for access in Access.objects.filter(teams__isnull=False).distinct():
        if not access.all_sports:
            sports = set(access.sports.values_list("pk", flat=True))
            access.teams.remove(*access.teams.exclude(sport_id__in=sports))
            access.sports.clear()
        access.all_sports = False
        access.save(update_fields=["all_sports"])


def backwards(apps, schema_editor):
    """Zpět: tým zase zužuje sport. Kdo měl celý sport a k němu tým jiného, uvidí jen tým."""
    Access = apps.get_model("core", "Access")
    for access in Access.objects.filter(teams__isnull=False).distinct():
        access.sports.add(*access.teams.values_list("sport_id", flat=True))


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0016_klient_misto_sportovce"),
        ("subjects", "0012_klient_misto_sportovce"),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
