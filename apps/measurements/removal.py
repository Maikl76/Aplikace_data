"""
Odstranění testovacího dne nebo testu založeného omylem.

Naměřená data se nemažou – neplatný pokus se jen označí a zůstává dohledatelný. Odstranit
proto jde jen to, co je prázdné: testovací den bez jediné hodnoty, dotazníku, zprávy,
posouzeného doporučení a nahraného souboru; test dne bez hodnot a bez RPE. Den, ve kterém
už něco je (zapsaný k jinému klientovi), smaže jen správce a musí opsat kód klienta. Den
s vydanou zprávou nesmaže nikdo, zpráva zůstává v archivu.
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


def released_reports(session) -> list[str]:
    """Čísla zpráv, kvůli kterým den smazat nejde (vydané, nahrazené i stažené z oběhu)."""
    return list(session.reports.exclude(status="draft").order_by("pk")
                .values_list("report_number", flat=True))


def contents(session) -> dict:
    """Co smazáním dne i s hodnotami natrvalo zmizí (pro potvrzení a do historie)."""
    counts = {
        "hodnot": Measurement.objects.filter(trial__protocol_run__session=session).count(),
        "dotazníků a RPE": session.responses.count(),
        "rozepsaných zpráv": session.reports.count(),
        "posouzených doporučení": session.recommendation_reviews.count()}
    return {name: n for name, n in counts.items() if n}


@transaction.atomic
def erase_session(session, *, user) -> dict:
    """Smaže testovací den i s tím, co v něm je. Vrací, co zmizelo (do auditu)."""
    from apps.reports import services

    if numbers := released_reports(session):
        raise ValueError(f"K testovacímu dni je vydaná zpráva {', '.join(numbers)}, "
                         "proto smazat nejde.")
    info = {"datum": session.date.isoformat(),
            "testy": [run.protocol.name for run in
                      session.protocol_runs.select_related("protocol").order_by("pk")],
            "smazano": ", ".join(f"{name}: {n}" for name, n in contents(session).items())}
    for report in session.reports.all():
        services.delete_draft(report, user=user)
    # soubor z přístroje se nemaže, zůstává u importu
    RawFile.objects.filter(protocol_run__session=session).update(protocol_run=None)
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
