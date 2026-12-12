"""
Odstranění testovacího dne nebo testu založeného omylem.

Naměřená data se nemažou – neplatný pokus se jen označí a zůstává dohledatelný. Odstranit
proto jde jen to, co je prázdné: testovací den bez jediné hodnoty, dotazníku, zprávy,
posouzeného doporučení a nahraného souboru; test dne bez hodnot a bez RPE. Den, ve kterém
už něco je, smí odstranit jen správce v administraci.
"""

from django.db import transaction

from .models import Measurement, RawFile


def session_blockers(session) -> list[str]:
    """Co brání smazání testovacího dne; prázdný seznam = den je prázdný a jde smazat."""
    out = []
    if Measurement.objects.filter(trial__protocol_run__session=session).exists():
        out.append("má zapsané hodnoty")
    if session.responses.exists():
        out.append("má vyplněný dotazník nebo RPE")
    if session.reports.exists():
        out.append("má zprávu")
    if session.recommendation_reviews.exists():
        out.append("má posouzená doporučení z minulé zprávy")
    if RawFile.objects.filter(protocol_run__session=session).exists():
        out.append("má nahraný soubor z přístroje")
    return out


def run_blockers(run) -> list[str]:
    """Co brání odebrání testu z testovacího dne; prázdný seznam = test je prázdný."""
    out = []
    if Measurement.objects.filter(trial__protocol_run=run).exists():
        out.append("má zapsané hodnoty")
    if run.responses.exists():
        out.append("má zapsané RPE")
    if run.raw_files.exists():
        out.append("má nahraný soubor z přístroje")
    return out


@transaction.atomic
def delete_session(session) -> dict:
    """Smaže prázdný testovací den i se založenými testy. Vrací, co zmizelo (do auditu)."""
    if blockers := session_blockers(session):
        raise ValueError("Testovací den " + ", ".join(blockers) + ".")
    info = {"datum": session.date.isoformat(),
            "testy": [run.protocol.name for run in
                      session.protocol_runs.select_related("protocol").order_by("pk")]}
    session.delete()
    return info


@transaction.atomic
def delete_run(run) -> dict:
    """Odebere prázdný test z testovacího dne. Vrací, co zmizelo (do auditu)."""
    if blockers := run_blockers(run):
        raise ValueError("Test " + ", ".join(blockers) + ".")
    info = {"datum": run.session.date.isoformat(), "test": run.protocol.name}
    run.delete()
    return info
