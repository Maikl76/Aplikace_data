"""
Přepočítá odvozené ukazatele (DSI) u všech testovacích dnů a laktátové prahy ze stupňů
testů se zónami (metodik mohl metodu prahů změnit i zvenku, kde se data sportovců nečtou).
"""

from django.core.management.base import BaseCommand

from apps.analytics import zone_data
from apps.analytics.derived import recompute
from apps.measurements.models import TestSession


class Command(BaseCommand):
    help = ("Dopočítá odvozené ukazatele (např. DSI z CMJ a IMTP) a laktátové prahy "
            "ze stupňů u všech testovacích dnů.")

    def handle(self, *args, **options):
        pocet = 0
        sessions = TestSession.objects.filter(
            protocol_runs__protocol__code__in=["cmj", "imtp", "dsi", "sj", "eur",
                                               "wingate"]).distinct()
        for session in sessions.iterator():
            pocet += recompute(session)
        self.stdout.write(f"Odvozené ukazatele: {pocet} hodnot.")
        prahy = zone_data.recompute_all()
        self.stdout.write(f"Laktátové prahy ze stupňů: přepočítáno u {prahy} testů.")
