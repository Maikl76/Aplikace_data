"""
Co budete měřit? – výběr pro Individuální i Týmové testování (docs/produkty.md).

Měří se buď **produkt** (i víc najednou), nebo **sada testů** – baterie zaměření (jen se
zapnutým Zaměřením a bateriemi), stejné testy jako minule, nebo vlastní výběr. Testy
vybraných produktů se předvyplní v pořadí produktů; co se neměří, operátor odškrtne.
Volitelný modul (laktát k zátěžovému testu) se měří jen se svým produktem – vybraný modul
přidá i produkt, ke kterému patří. Testovací den si pamatuje, které produkty se měřily
(``TestSession.products``) – podle nich vzniká zpráva.
"""

from . import planning

PRODUCT, SET = "produkt", "sada"


def _active_kinds():
    from apps.catalog.models import TestKind

    kinds = list(TestKind.objects.select_related("parent").prefetch_related("protocols"))
    ids = {k.pk for k in kinds}
    top = [k for k in kinds if k.parent_id is None or k.parent_id not in ids]
    ordered = []
    for kind in top:                         # samostatný produkt a hned pod ním jeho moduly
        ordered.append(kind)
        ordered.extend(k for k in kinds if k.parent_id == kind.pk)
    return ordered


def product_tests(kind, allowed: dict) -> list:
    """Testy produktu, které jde měřit (``allowed`` = nabídka pracoviště podle pk), podle názvu."""
    inside = {p.pk for p in kind.protocols.all()}
    return sorted((p for p in allowed.values() if p.pk in inside),
                  key=lambda p: (p.name.lower(), -p.version))


def products(user, chosen=()) -> list[dict]:
    """Produkty k výběru (jen ty, které mají co měřit) a zda jsou zaškrtnuté."""
    allowed = {p.pk: p for p in planning.protocol_choices(user.organization)}
    chosen = set(chosen)
    rows = []
    for kind in _active_kinds():
        tests = product_tests(kind, allowed)
        if not tests:
            continue
        rows.append({"kind": kind, "code": kind.code, "name": kind.name,
                     "module": kind.parent_id is not None,
                     "parent": kind.parent.name if kind.parent_id else "",
                     "output": kind.output, "count": len(tests),
                     "checked": kind.code in chosen})
    return rows


def chosen_products(user, codes) -> tuple[list, list[str]]:
    """
    Vybrané produkty v pořadí, v jakém se ukazují (produkt, pod ním jeho moduly), a poznámky.
    Modul bez svého produktu přidá i produkt – měří se jen spolu s ním.
    """
    offered = {row["code"]: row["kind"] for row in products(user)}
    wanted = {code for code in codes if code in offered}
    notes = []
    for code in list(wanted):
        kind = offered[code]
        if kind.parent_id and kind.parent.code not in wanted and kind.parent.code in offered:
            wanted.add(kind.parent.code)
            notes.append(f"{kind.name} je volitelný modul – měří se spolu s produktem "
                         f"{kind.parent.name}, proto je vybraný i ten.")
    return [kind for code, kind in offered.items() if code in wanted], notes


def product_protocols(kinds, organization) -> list:
    """Testy vybraných produktů v pořadí produktů, každý jednou (odvozené a vypnuté ne)."""
    allowed = {p.pk: p for p in planning.protocol_choices(organization)}
    seen, out = set(), []
    for kind in kinds:
        for protocol in product_tests(kind, allowed):
            if protocol.pk not in seen:
                seen.add(protocol.pk)
                out.append(protocol)
    return out


def last_products(subject, *, before=None, last=None) -> list:
    """Produkty k předvyplnění: jako minule, u nového klienta ty, na které přišel (karta)."""
    if subject is None:
        return []
    last = last or planning.last_session(subject, before=before)
    return list((last or subject).products.all())


def session_order(session) -> dict:
    """Pořadí testů dne podle jeho produktů ({pk testu: pořadí}); bez produktů prázdné."""
    kinds = [k for k in _active_kinds() if k in set(session.products.all())]
    return {p.pk: i for i, p in enumerate(product_protocols(kinds, session.organization))}


# --- Týmové testování: skupina klientů --------------------------------------------------
#
# Skupina je sport nebo zaměření (všichni aktivní klienti), jeho kategorie, tým, nebo klienti
# produktu (i bez sportu) – v rozsahu účtu. Hodnota ve formuláři: „sport-<id>“,
# „kat-<id>-<kategorie>“, „tym-<id>“, „produkt-<id>“.

def groups(user) -> list[dict]:
    """
    Skupiny k výběru (s počtem klientů): po sportech celý sport, jeho kategorie a týmy, nakonec
    klienti jednotlivých produktů.
    """
    from collections import Counter

    from apps.subjects.models import Subject

    everyone = Subject.objects.for_user(user).filter(is_active=True)
    subjects = list(everyone.exclude(sport=None).select_related("sport", "team"))
    by_sport = Counter(s.sport_id for s in subjects)
    by_category = Counter((s.sport_id, s.category) for s in subjects if s.category)
    by_team = Counter(s.team_id for s in subjects if s.team_id)
    sports = {s.sport_id: s.sport for s in subjects}
    teams = {s.team_id: s.team for s in subjects if s.team_id}
    out = []
    for sport in sorted(sports.values(), key=lambda s: s.name.lower()):
        options = [{"value": f"sport-{sport.pk}", "label": f"{sport.name} – všichni",
                    "count": by_sport[sport.pk]}]
        options += [{"value": f"kat-{sport.pk}-{category}", "label": f"{sport.name} – {category}",
                     "count": n}
                    for (sport_id, category), n in sorted(by_category.items(),
                                                          key=lambda x: x[0][1].lower())
                    if sport_id == sport.pk]
        options += [{"value": f"tym-{team.pk}", "label": f"{sport.name} – tým {team.name}",
                     "count": by_team[team.pk]}
                    for team in sorted(teams.values(), key=lambda t: t.name.lower())
                    if team.sport_id == sport.pk]
        out.append({"sport": sport, "title": sport.name, "options": options})
    through = Subject.products.through.objects.filter(subject__in=everyone)
    by_product = Counter(through.values_list("testkind_id", flat=True))
    if options := [{"value": f"produkt-{kind.pk}", "label": f"{kind.name} – klienti produktu",
                    "count": by_product[kind.pk], "kind": kind}
                   for kind in _active_kinds() if by_product[kind.pk]]:
        out.append({"sport": None, "title": "Produkty", "options": options})
    return out


def group_value(battery) -> str:
    """Skupina, kterou určuje baterie (sport a kategorie) – starší odkazy s ?baterie=."""
    if battery is None:
        return ""
    return (f"kat-{battery.sport_id}-{battery.category}" if battery.category
            else f"sport-{battery.sport_id}")


def group_product(user, value: str):
    """Produkt skupiny „klienti produktu“ (předvybere se k měření); jinak None."""
    return next((option["kind"] for group in groups(user) for option in group["options"]
                 if option["value"] == value and "kind" in option), None)


def group_subjects(user, value: str) -> tuple[list, str, object]:
    """
    (klienti skupiny podle kódu, popisek, sport skupiny – u produktu None); neznámá = nikdo.
    """
    from apps.subjects.models import Subject

    kind, _, rest = (value or "").partition("-")
    subjects = Subject.objects.for_user(user).filter(is_active=True).select_related("sport")
    for group in groups(user):
        for option in group["options"]:
            if option["value"] != value:
                continue
            if kind == "sport":
                found = subjects.filter(sport=group["sport"])
            elif kind == "kat":
                found = subjects.filter(sport=group["sport"],
                                        category__iexact=rest.partition("-")[2])
            elif kind == "produkt":
                found = subjects.filter(products=int(rest))
            else:
                found = subjects.filter(team_id=int(rest))
            return list(found.order_by("code")), option["label"], group["sport"]
    return [], "", None


def session_products(session) -> list:
    """Produkty dne v pořadí, v jakém se ukazují (produkt, pod ním jeho moduly)."""
    chosen = set(session.products.all())
    return [k for k in _active_kinds() if k in chosen]


def report_products(session) -> list[dict]:
    """
    Produkty dne pro zprávu: název, co klient absolvoval, co dostává, modul k produktu
    a kódy testů (podle nich se výsledky dělí na kapitoly). Jde i do snímku vydané zprávy.
    """
    kinds = session_products(session)
    allowed = {p.pk: p for p in planning.protocol_choices(session.organization)}
    measured = set(session.protocol_runs.values_list("protocol__code", flat=True))
    return [{"nazev": k.name, "absolvuje": k.description, "dostane": k.output,
             "modul_k": k.parent.name if k.parent_id else "",
             "testy": [p.code for p in product_tests(k, allowed) if p.code in measured]}
            for k in kinds]
