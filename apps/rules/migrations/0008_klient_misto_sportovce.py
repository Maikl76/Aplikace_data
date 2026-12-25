"""
Klient místo sportovce (12/2026): tři věty výchozích pravidel DSI v textech pro zprávu.

Mění se jen přesné znění, které aplikace dodala; texty, které si pracoviště napsalo samo,
zůstanou. Vydané zprávy mají nálezy zmrazené, těch se to netýká.
"""

from django.db import migrations

PHRASES = (
    ("sportovec v dynamickém pohybu využije jen menší část",
     "klient v dynamickém pohybu využije jen menší část"),
    ("sportovec v dynamickém pohybu využívá velkou část",
     "klient v dynamickém pohybu využívá velkou část"),
    ("projevu je sportovec vůči své maximální síle",
     "projevu je klient vůči své maximální síle"),
)


def _replace(apps, pairs):
    Rule = apps.get_model("rules", "Rule")
    for rule in Rule.objects.all():
        changed = []
        for field in ("finding_template", "recommendation_template"):
            text = getattr(rule, field) or ""
            for old, new in pairs:
                text = text.replace(old, new)
            if text != (getattr(rule, field) or ""):
                setattr(rule, field, text)
                changed.append(field)
        if changed:
            rule.save(update_fields=changed)


def forwards(apps, schema_editor):
    _replace(apps, PHRASES)


def backwards(apps, schema_editor):
    _replace(apps, [(new, old) for old, new in PHRASES])


class Migration(migrations.Migration):

    dependencies = [("rules", "0007_vlastni_zkusenost")]

    operations = [migrations.RunPython(forwards, backwards)]
