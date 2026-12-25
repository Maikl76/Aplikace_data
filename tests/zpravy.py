"""Společné pro testy zpráv: podrobná podoba a formulář stránky zprávy."""

from apps.reports import advice, readers, services


def podrobna(report):
    """Jako zaškrtnuté „Podrobná zpráva i pro klienta a trenéra“: všechny tabulky a kapitoly."""
    readers.set_detailed(report, True)
    return report


def formular(report, **pole) -> dict:
    """
    Formulář stránky zprávy, jak ho odešle prohlížeč: texty, zaškrtnutá doporučení a čtenáři.
    Co je v ``pole``, to test změnil.
    """
    report.refresh_from_db()
    data = {"formular": "1", "summary": report.summary, "custom_note": report.custom_note}
    if not report.is_genetic:
        context = services.report_context(report)
        data["rada"] = [o["klic"] for o in advice.offers(report, context) if o["on"]]
        data["komu"] = [o["value"] for o in readers.options(report) if o["on"]]
        if readers.is_detailed(report):
            data["podrobna"] = "1"
    return {**data, **pole}
