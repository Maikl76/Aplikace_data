"""Kroky testovacího dne: testy (produkty, balíček), prostředí, hodnoty, RPE, kontrola, zpráva, doporučení z minula."""

from django.urls import reverse

from apps.core.steps import step
from apps.reports.narrative import plural

from . import completeness, planning
from .models import Measurement
from .questionnaires import RPE


def suspicious_text(count: int) -> str:
    """„2 čísla nesedí a nepočítají se, dokud je někdo nepotvrdí“ (apps/measurements/unusual.py)."""
    if count == 1:
        return "1 číslo nesedí a nepočítá se, dokud ho někdo nepotvrdí"
    return (f"{count} {plural(count, 'číslo', 'čísla', 'čísel')} nesedí a nepočítají se, dokud je "
            "někdo nepotvrdí")


def _values_text(empty, partial) -> str:
    """Kolik testů čeká na hodnoty a kolik je rozpracovaných (s tím, co zbývá)."""
    parts = []
    if empty:
        parts.append(f"{len(empty)} {plural(len(empty), 'test čeká', 'testy čekají', 'testů čeká')}"
                     " na hodnoty")
    if partial:
        detail = ", ".join(f"{r.protocol.name}: zbývá {r.zbyva} z {r.ukazatelu}"
                           for r in partial[:2]) + (" …" if len(partial) > 2 else "")
        parts.append(f"{len(partial)} "
                     f"{plural(len(partial), 'rozpracovaný', 'rozpracované', 'rozpracovaných')} "
                     f"({detail})")
    return "; ".join(parts) + " – u přístroje, nebo nahráním exportu."


def session_steps(session, runs, unstable, reports, followup=None, may_draft=True) -> list[dict]:
    """``runs`` jsou měřené testy dne s anotací ``hodnot`` (počet hodnot)."""
    from apps.core import modules
    from apps.reports.models import Report

    runs = [r for r in runs if r.protocol.code not in planning.DERIVED_PROTOCOLS]
    # den podle produktů: testy vybrané při zakládání (co se neměří, operátor odškrtl);
    # jinak balíček dne nebo sportu klienta (jen u sportu, u kterého se balíčky používají)
    kinds = list(session.products.all())
    battery = None
    if not kinds:
        battery = session.battery if session.battery_id else planning.battery_for(session.subject)
        if battery and not modules.used("sporty", battery.sport, session.organization):
            battery = None
    wanted = ([p for p in battery.protocols() if p.code not in planning.DERIVED_PROTOCOLS]
              if battery else [])
    have = {r.protocol_id for r in runs}
    missing = [p for p in wanted if p.pk not in have]
    if runs and not hasattr(runs[0], "stav"):
        completeness.annotate(runs)
    measured = [r for r in runs if r.hodnot]
    empty = [r for r in runs if r.stav == completeness.EMPTY]
    partial = [r for r in runs if r.stav == completeness.PARTIAL]
    todo = empty + partial
    rpe_done = set(session.responses.filter(questionnaire__code=RPE)
                   .values_list("protocol_run_id", flat=True))
    rpe_needed = [r for r in measured if r.protocol.rpe_after and r.pk not in rpe_done]
    rpe_any = any(r.protocol.rpe_after for r in runs)
    suspicious = Measurement.objects.unusual().filter(
        trial__protocol_run__session=session).count()
    released = [r for r in reports if r.status == Report.Status.RELEASED]
    drafts = [r for r in reports if r.status == Report.Status.DRAFT]
    withdrawn = [r for r in reports if r.status == Report.Status.WITHDRAWN]
    conditions = (session.temperature_c is not None or session.humidity_pct is not None
                  or bool(session.fatigue_rating))

    checks = []
    if unstable:
        checks.append(f"{len(unstable)}× pokusy se liší víc, než je obvyklé")
    if suspicious:
        checks.append(suspicious_text(suspicious))
    return [
        step(1, "Testy podle balíčku" if battery is not None else "Testy",
             bool(runs) and not missing,
             (f"{len(runs)} {plural(len(runs), 'test', 'testy', 'testů')}"
              + (f"; z balíčku chybí {', '.join(p.name for p in missing)}." if missing else
                 " – " + ", ".join(k.name for k in kinds) + "." if kinds else ".") if runs else
              ("Z balíčku chybí " + ", ".join(p.name for p in missing) + "." if missing else
               "Den zatím nemá testy – přidejte produkt nebo test.")),
             url="#nahrat", button="Přidat test"),
        step(2, "Prostředí a únava", conditions,
             ("Vyplněno." if conditions else "Teplota, vlhkost a subjektivní únava – objeví se "
                                             "ve zprávě."),
             url="#prostredi", button="Doplnit", optional=True),
        step(3, "Hodnoty", bool(runs) and not todo,
             (_values_text(empty, partial) if todo else
              ("Všechny testy mají všechny hodnoty." if runs else "Nejdřív testy.")),
             url=reverse("run_entry", args=[todo[0].pk]) if todo else "#nahrat",
             button="Zadat hodnoty" if empty else "Doplnit hodnoty", count=len(todo) or None),
        step(4, "RPE", not rpe_needed,
             (f"{len(rpe_needed)}× chybí RPE po zátěžovém testu: "
              + ", ".join(r.protocol.name for r in rpe_needed) + "." if rpe_needed else
              ("RPE zapsáno." if rpe_any else "Žádný dnešní test RPE nevyžaduje; zapsat jde "
                                              "i za celý den.")),
             url="#dotazniky", button="Zapsat RPE", optional=not rpe_any,
             count=len(rpe_needed) or None),
        step(5, "Kontrola", bool(measured) and not empty and not checks,
             ("; ".join(checks) + ". Pokud je klient ještě tady, test zopakujte."
              if checks else ("Nic k zopakování." if measured else "Po zadání hodnot.")),
             url="#pokusy" if unstable else "#nesedi" if suspicious else "#nahrat",
             button="Zkontrolovat",
             count=(len(unstable) + suspicious) or None),
        step(6, "Zpráva", bool(released),
             (f"Vydáno: {', '.join(r.report_number for r in released)}." if released else
              "Zpráva je připravená, zkontrolujte ji a vydejte." if drafts else
              f"Zpráva {', '.join(r.report_number for r in withdrawn)} je stažená z oběhu; "
              "novou připravíte tlačítkem nahoře." if withdrawn else
              "Zpráva se k tomuto dni nedělá, někdo ji odložil." if session.draft_deleted else
              "Řeknete, co je hlavní, co má klient dělat a komu zpráva půjde."),
             url=(reverse("report_detail", args=[drafts[0].pk]) if drafts
                  else "#nova-zprava" if may_draft else ""),
             button="Zkontrolovat a vydat" if drafts else "Připravit zprávu"),
        step(7, "Doporučení z minula", followup is None or followup["done"],
             (f"{followup['report'].report_number}: {followup['reviewed']} z {followup['total']} "
              "doporučení posouzeno – nová zpráva na ně naváže." if followup and followup["reviewed"]
              else f"{followup['total']} doporučení z {followup['report'].report_number} – "
                   "označte, zda se plnila; zpráva pak naváže." if followup
              else "Před tímto dnem není vydaná zpráva s doporučením."),
             url="#doporuceni-minule" if followup else "",
             button="Posoudit" if followup and not followup["done"] else "",
             optional=True, count=(followup["total"] - followup["reviewed"]) if followup else None),
    ]
