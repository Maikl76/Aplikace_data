"""
Geny pojmenované tak, aby jim klient rozuměl, a tři geny bez původních podkladů vypnuté.

Název tématu se mění jen tam, kde ho nikdo neupravil (znění ze souborů katalog/karty).
Vypnou se jen geny, které ještě nemají schválenou kartu – uložené genotypy zůstávají a garant
gen zapne jedním tlačítkem (Genetika → Geny). Doplní se, podle kterého vlákna DNA jsou písmena
na kartě (rozhoduje u genů A/T a C/G). V neschválených návrzích se sjednotí oslovení
uvnitř vět („vašemu cíli“ jako v ostatních zprávách aplikace) a z omezení pro klienta zmizí
věta o převodu zápisu laboratoře – ten se teď potvrzuje na vlastní stránce. Schválené karty se
nemění.
"""

import re

from django.db import migrations

from apps.genetics.topics import OPPOSITE_STRAND, STRAND_NOTES, TOPICS, WITHOUT_BACKGROUND

FOR_THE_LAB = (
    " Zápis varianty se uvádí jako A/G i C/T podle vlákna; převod zápisu laboratoře je třeba "
    "ověřit.",
    " Varianta A/T je strandově nejednoznačná – zápis laboratoře je třeba orientovat podle "
    "metody, ne podle písmen.",
)

POLITE = re.compile(r"(?<=[^.!?\s\"„\[] )V(ás|ám|ámi|áš|aše|aši|ašeho|ašemu|aším|ašich|ašim|ašimi"
                    r"|aší)\b")


def _lower(card, obj, name):
    old = getattr(obj, name) or ""
    new = POLITE.sub(lambda m: "v" + m.group(1), old)
    if new != old:
        setattr(obj, name, new)
        obj.save(update_fields=[name])
        card.revisions.filter(proposal=old).update(proposal=new)


def _drafts(apps):
    GeneCard = apps.get_model("genetics", "GeneCard")
    for card in GeneCard.objects.filter(status__in=("draft", "review")):
        for name in ("biology_client", "limitations"):
            _lower(card, card, name)
        for sentence in FOR_THE_LAB:
            if sentence in card.limitations:
                card.limitations = card.limitations.replace(sentence, "")
                card.save(update_fields=["limitations"])
        for text in card.genotype_texts.all():
            _lower(card, text, "client_text")
        for rec in card.recommendations.all():
            _lower(card, rec, "text")


def forwards(apps, schema_editor):
    _drafts(apps)
    GeneVariant = apps.get_model("genetics", "GeneVariant")
    for rsid, (old, new) in TOPICS.items():
        GeneVariant.objects.filter(rsid=rsid, subtitle=old).update(subtitle=new)
    GeneVariant.objects.filter(rsid__in=OPPOSITE_STRAND).update(opposite_strand=True)
    for rsid, (old, new) in STRAND_NOTES.items():
        GeneVariant.objects.filter(rsid=rsid, strand_note=old).update(strand_note=new)
    for variant in GeneVariant.objects.filter(rsid__in=WITHOUT_BACKGROUND, is_active=True):
        if not variant.cards.filter(status="approved").exists():
            variant.is_active = False
            variant.save(update_fields=["is_active"])


class Migration(migrations.Migration):
    dependencies = [("genetics", "0010_jednoducha_genetika")]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
