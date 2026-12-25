"""
Individuální testování: nový testovací den jednoho klienta.

Než se začne měřit, má být vidět, kdo to je (sport, kategorie, tým), co platí
(omezení zátěže od lékaře, souhlas s testováním), kdy se měřil naposledy a co se
bude měřit (apps/measurements/selection.py): **produkt** (i víc najednou), nebo **sada
testů** – baterie jeho sportu nebo jiná baterie (se zapnutým Zaměřením a bateriemi),
stejné testy jako minule, nebo vlastní výběr. Testy produktů nebo sady jsou nahoře
v pořadí, v jakém se měří; ostatní testy katalogu pracoviště pod nimi po produktech.
"""

from django.urls import reverse

from . import planning, selection

MINULE = "minule"     # stejné testy jako při posledním testovacím dni
RUCNE = "rucne"       # bez předvyplnění, testy vybere operátor sám


def _plural(count: int, one: str, few: str, many: str) -> str:
    from apps.reports.narrative import plural

    return f"{count} {plural(count, one, few, many)}"


def _meta(protocol) -> str:
    """Drobný popisek testu: přístroj, počet pokusů, RPE."""
    parts = []
    if protocol.device:
        parts.append(protocol.device)
    if protocol.default_trials:
        parts.append(_plural(protocol.default_trials, "pokus", "pokusy", "pokusů"))
    if protocol.rpe_after:
        parts.append("RPE po testu")
    return " · ".join(parts)


def _battery_label(battery, *, with_sport: bool = False) -> str:
    label = battery.label
    if battery.name and battery.category and battery.category.lower() not in label.lower():
        label += f" ({battery.category})"
    if with_sport and battery.name and battery.sport.name.lower() not in label.lower():
        label = f"{battery.sport.name}: {label}"
    return label


def _measured_count(battery) -> int:
    return sum(1 for item in battery.items.all()
               if item.protocol.code not in planning.DERIVED_PROTOCOLS)


def _mode(co, sada, *, last, last_kinds, default_battery, offered) -> str:
    """
    Produkt, nebo sada testů: zvolené; jinak produkty z minula (u nového klienta ty z jeho
    karty), baterie, která klientovi patří, stejné testy jako minule (den bez produktů)
    a nakonec produkty (když nějaké jsou co měřit).
    """
    if co in (selection.PRODUCT, selection.SET):
        return co
    if sada:                                   # odkaz se sadou (starší adresy)
        return selection.SET
    if last_kinds and offered:
        return selection.PRODUCT
    if default_battery is not None or last is not None:
        return selection.SET
    return selection.PRODUCT if offered else selection.SET


def build(user, subject, *, day, sada: str | None = None, checked=None, co=None,
          produkty=None) -> dict:
    """
    Co ukázat při zakládání dne: údaje a upozornění ke klientovi, co se bude měřit
    (``co``: produkt – vybrané ``produkty``, jinak produkty z minula; sada – zvolená
    ``sada``, jinak baterie, která klientovi patří) a testy.
    ``checked`` – zaškrtnuté testy, když se formulář vrací s chybou nebo se jen
    změnilo datum (zaškrtnutí zůstane, jak ho operátor upravil).
    """
    from apps.subjects.models import Consent

    available = list(planning.protocol_choices(user.organization))
    by_pk = {p.pk: p for p in available}
    names: dict[str, int] = {}
    for p in available:
        names[p.name.lower()] = names.get(p.name.lower(), 0) + 1

    options = planning.battery_options(subject, user)
    batteries = {str(b.pk): b for b in options["own"] + options["other"]}
    default = options["default"]
    last = planning.last_session(subject, before=day) if subject is not None else None

    chosen = sada if sada in batteries or sada == RUCNE or (sada == MINULE and last) else None
    if chosen is None:
        chosen = (str(default.pk) if default is not None and str(default.pk) in batteries
                  else MINULE if last is not None else RUCNE)

    # Co budete měřit: produkt (i víc), nebo sada testů
    last_kinds = selection.last_products(subject, before=day, last=last)
    offered = selection.products(user)
    mode = _mode(co, sada, last=last, last_kinds=last_kinds, offered=offered,
                 default_battery=default if default is not None
                 and str(default.pk) in batteries else None)
    chosen_kinds, product_groups = [], []
    battery = batteries.get(chosen) if mode == selection.SET else None
    notes = []
    if mode == selection.PRODUCT:
        codes = produkty if produkty is not None else [k.code for k in last_kinds]
        chosen_kinds, product_notes = selection.chosen_products(user, codes)
        notes.extend(product_notes)
        allowed = {p.pk: p for p in available}
        seen: set = set()
        for kind in chosen_kinds:
            tests = [p for p in selection.product_tests(kind, allowed) if p.pk not in seen]
            seen.update(p.pk for p in tests)
            if tests:
                product_groups.append((kind, tests))
        set_protocols = [p for _, tests in product_groups for p in tests]
        set_title = ""
    elif battery is not None:
        planned = battery.protocols()
        set_protocols = [by_pk[p.pk] for p in planned if p.pk in by_pk]
        set_title = f"Testy baterie {_battery_label(battery)}"
        if off := [p.name for p in planned if not p.is_active]:
            notes.append(f"V baterii je vypnutý test {', '.join(off)} – nenabízí se "
                         "(zapíná se v Metodice testování → Další nastavení → Testy).")
        if derived := [p.name for p in planned
                       if p.is_active and p.code in planning.DERIVED_PROTOCOLS]:
            notes.append(f"Dopočítá se samo, neměří se: {', '.join(derived)}.")
    elif chosen == MINULE:
        set_protocols = [by_pk[p.pk] for p in planning.session_protocols(last) if p.pk in by_pk]
        set_title = f"Testy jako {last.date:%d.%m.%Y}"
    else:
        set_protocols, set_title = [], ""

    if checked is None:
        checked_pks = {p.pk for p in set_protocols}
    else:
        checked_pks = {int(x) for x in checked if str(x).isdigit()}

    def item(protocol, number=None):
        return {"protocol": protocol, "label": planning.protocol_label(protocol, names),
                "checked": protocol.pk in checked_pks, "meta": _meta(protocol),
                "number": number}

    groups = []
    if product_groups:
        number = 0
        for index, (kind, tests) in enumerate(product_groups):
            items = []
            for protocol in tests:
                number += 1
                items.append(item(protocol, number))
            groups.append({"title": kind.name + (" · volitelný modul" if kind.parent_id else ""),
                           "main": True, "hint": "v pořadí, v jakém se měří" if index == 0
                           else "", "items": items})
    elif set_protocols:
        groups.append({"title": set_title, "main": True, "hint": "v pořadí, v jakém se měří",
                       "items": [item(p, i) for i, p in enumerate(set_protocols, start=1)]})
    in_set = {p.pk for p in set_protocols}
    from apps.catalog.membership import products_by_test
    from apps.catalog.models import TestKind

    # ostatní testy katalogu po produktech (test ve více produktech u prvního z nich)
    by_test = products_by_test([p.pk for p in available if p.pk not in in_set])
    rest: dict[str, list] = {}
    for p in available:
        if p.pk not in in_set:
            products = by_test.get(p.pk) or []
            rest.setdefault(products[0].code if products else "", []).append(p)
    first = True
    kinds = TestKind.choices() + [("", "Testy mimo produkty")]
    for family, label in kinds:
        if family in rest:
            groups.append({"title": label, "main": False,
                           "section": ("Další testy z katalogu" if set_protocols else "Testy")
                           if first else "",
                           "items": [item(p) for p in sorted(rest[family],
                                                             key=lambda p: p.name.lower())]})
            first = False

    sady_own = [{"value": str(b.pk),
                 "label": _battery_label(b) + " · "
                 + _plural(_measured_count(b), "test", "testy", "testů")
                 + (" · patří klientovi" if default is not None and b.pk == default.pk else "")}
                for b in options["own"]]
    sady_other = [{"value": str(b.pk),
                   "label": _battery_label(b, with_sport=True) + " · "
                   + _plural(_measured_count(b), "test", "testy", "testů")}
                  for b in options["other"]]
    minule = None
    if last is not None:
        count = len(planning.session_protocols(last))
        minule = {"value": MINULE, "label": f"Stejné testy jako {last.date:%d.%m.%Y} · "
                                            + _plural(count, "test", "testy", "testů")}

    chosen_codes = {k.code for k in chosen_kinds}
    for row in offered:
        row["checked"] = row["code"] in chosen_codes
    return {
        "co": mode, "products": offered, "kinds": chosen_kinds,
        "subject": subject, "day": day, "sada": chosen, "battery": battery,
        "order": set_protocols, "groups": groups, "notes": notes,
        "sady_own": sady_own, "sady_other": sady_other, "minule": minule,
        "sport_name": subject.sport.name if subject is not None and subject.sport_id else "",
        "checked_protocols": [by_pk[pk] for pk in checked_pks if pk in by_pk],
        **(_about(user, subject, day=day, last=last, consent=Consent)
           if subject is not None else {"facts": "", "history": [], "warnings": []}),
    }


def _about(user, subject, *, day, last, consent) -> dict:
    """Klient v jedné větě, poslední měření a plán, upozornění před měřením."""
    from apps.core import access
    from apps.external.models import ExternalExam
    from apps.subjects.retest import plan_for

    from .models import Measurement, TestSession

    facts = [subject.comes_for]
    if subject.category:
        facts.append(f"kategorie {subject.category}")
    if subject.team_id:
        facts.append(f"tým {subject.team.name}")

    history = []
    if last is not None:
        tests = ", ".join(p.name for p in planning.session_protocols(last))
        measured = Measurement.objects.filter(trial__protocol_run__session=last).exists()
        history.append(f"Poslední testovací den {last.date:%d.%m.%Y}"
                       + (f": {tests}" if tests else "")
                       + ("" if measured else " (bez hodnot)") + ".")
    elif TestSession.objects.filter(subject=subject, date__gte=day).exists():
        history.append(f"Před {day:%d.%m.%Y} žádný testovací den.")
    else:
        history.append("Zatím žádný testovací den – tohle bude první měření.")
    plan = plan_for(subject)
    if plan.status not in ("none",):
        history.append(plan.text())

    may_edit = access.can(user, "subjects_edit")
    edit_url = reverse("subject_edit", args=[subject.pk]) if may_edit else ""
    warnings = []
    restriction = ExternalExam.active_restriction_for(subject)
    if restriction is not None:
        full = restriction.load_restriction == ExternalExam.Restriction.FULL
        warnings.append({
            "tone": "bad" if full else "warn",
            "text": (f"Platné omezení zátěže ({restriction.get_load_restriction_display().lower()})"
                     f" z {restriction.date:%d.%m.%Y}, {restriction.provider}"
                     + (f", platí do {restriction.restriction_valid_until:%d.%m.%Y}"
                        if restriction.restriction_valid_until else "") + "."
                     + (f" {restriction.note.rstrip('.')}." if restriction.note else "")
                     + " Před zátěžovými testy (výskoky, sprint, IMTP, Wingate, "
                       "spiroergometrie) ověřte, co lékař dovolil."),
            "url": reverse("subject_detail", args=[subject.pk]) + "#vysetreni",
            "link": "Vyšetření na kartě klienta"})
    if not consent.has(subject, consent.Scope.TESTING):
        warnings.append({
            "tone": "warn",
            "text": "Klient nemá platný souhlas s funkčním testováním – zapište ho "
                    "v údajích klienta.",
            "url": edit_url, "link": "Upravit údaje" if edit_url else ""})
    from apps.core import modules

    if (not subject.sport_id and not subject.products.all()
            and modules.enabled("sporty", user.organization)):
        warnings.append({
            "tone": "accent",
            "text": "Klient nemá zadaný sport, proto se nenabízí baterie jeho sportu.",
            "url": edit_url, "link": "Doplnit sport" if edit_url else ""})
    existing = TestSession.objects.filter(subject=subject, date=day).first()
    if existing is not None:
        count = existing.protocol_runs.count()
        warnings.append({
            "tone": "accent",
            "text": (f"Na {day:%d.%m.%Y} už testovací den existuje "
                     f"({_plural(count, 'test', 'testy', 'testů')}). Nový se nezaloží – "
                     "zaškrtnuté testy, které v něm ještě nejsou, se do něj přidají."),
            "url": reverse("session_detail", args=[existing.pk]), "link": "Otevřít ho"})
    return {"facts": " · ".join(facts), "history": history, "warnings": warnings}
