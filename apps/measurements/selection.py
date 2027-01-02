"""
Co budete měřit? – jedna nabídka pro Individuální i Týmové testování (docs/produkty.md).

Zaškrtnout jde cokoliv dohromady: **produkty**, **balíčky pro sport** (dřív baterie) a
**jednotlivé testy**. Rozhodují zaškrtnuté testy – produkt a balíček je jen vybere najednou
a testovací den si je zapamatuje (``TestSession.products``, ``TestSession.battery``): podle
produktů vzniká zpráva, balíček určuje pořadí a kdy přijít příště. Volitelný modul (laktát
k zátěžovému testu) se měří jen se svým produktem – vybraný modul přidá i produkt, ke
kterému patří. Klikání řeší static/js/co_merit.js, tady je totéž pro server.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import planning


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


def products(user) -> list[dict]:
    """Produkty, které mají co měřit (samostatný produkt a pod ním jeho moduly)."""
    return [{"kind": kind, "code": kind.code, "name": kind.name,
             "module": kind.parent_id is not None,
             "parent": kind.parent.name if kind.parent_id else ""}
            for kind, _ in Offer(user).kinds]


# --- nabídka a výběr ------------------------------------------------------------------------

@dataclass
class Choice:
    """Co se bude měřit: vybrané produkty a balíčky a testy v pořadí, v jakém se měří."""

    products: list = field(default_factory=list)
    packages: list = field(default_factory=list)
    tests: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    why: str = ""                 # proč je to předvybrané (věta pod otázkou)

    @property
    def package(self):
        """Balíček, který si den zapamatuje (první vybraný; balíček sportu klienta je první)."""
        return self.packages[0] if self.packages else None

    def query(self) -> list[tuple[str, object]]:
        """Výběr do adresy nebo do skrytých polí formuláře."""
        return ([("vybrano", "1")] + [("produkty", k.code) for k in self.products]
                + [("balicky", b.pk) for b in self.packages]
                + [("testy", p.pk) for p in self.tests])


class Offer:
    """
    Co jde vybrat: produkty, balíčky pro sport a testy pracoviště. ``sport`` a ``category``
    (klienta nebo skupiny) dají jejich balíček na první místo.
    """

    def __init__(self, user, *, sport=None, category: str = ""):
        self.user, self.sport, self.category = user, sport, category
        self.allowed = {p.pk: p for p in planning.protocol_choices(user.organization)}
        self.kinds = [(kind, tests) for kind in _active_kinds()
                      if (tests := product_tests(kind, self.allowed))]
        self._packages = None

    # balíčky se čtou, až když jsou potřeba (seznam produktů je nepotřebuje)
    @property
    def packages(self) -> list[tuple]:
        """[(balíček, jeho testy k měření)] – balíček sportu první, pak ostatní podle sportu."""
        if self._packages is None:
            self.default, found = planning.battery_options(self.user, self.sport, self.category)
            self._packages = [(b, tests) for b in found if (tests := self._tests_of(b))]
        return self._packages

    def _tests_of(self, battery) -> list:
        return [self.allowed[item.protocol_id] for item in battery.items.all()
                if item.protocol_id in self.allowed]

    def choose(self, *, products=(), packages=(), tests=None, extra=(), why="") -> Choice:
        """
        Výběr z toho, co se nabízí. ``tests`` = přesně tyhle testy (zaškrtnuté na stránce);
        bez nich se měří všechny testy produktů a balíčků a k nim ``extra`` (odkaz odjinud).
        """
        offered = {kind.code: kind for kind, _ in self.kinds}
        wanted, notes = {code for code in products if code in offered}, []
        for code in sorted(wanted):
            kind = offered[code]
            parent = kind.parent.code if kind.parent_id else ""
            if parent in offered and parent not in wanted:
                wanted.add(parent)
                notes.append(_module_note(kind))
        kinds = [(k, found) for k, found in self.kinds if k.code in wanted]
        picked = {str(pk) for pk in packages}
        chosen = [(b, found) for b, found in self.packages if str(b.pk) in picked] if picked else []
        planned = {p.pk: p for _, found in chosen + kinds for p in found}
        if tests is None:
            keep = set(planned) | self._pks(extra)
        else:
            keep = self._pks(tests)
        ordered = [p for pk, p in planned.items() if pk in keep]
        ordered += planning.in_order([p for pk, p in self.allowed.items()
                                      if pk in keep and pk not in planned], [])
        return Choice(products=[k for k, _ in kinds], packages=[b for b, _ in chosen],
                      tests=ordered, notes=notes, why=why)

    def _pks(self, values) -> set[int]:
        found = {int(v) for v in values if str(v).isdigit()}
        return {pk for pk in found if pk in self.allowed}

    # --- předvybrané ---

    def for_subject(self, subject, *, before=None, last=None) -> Choice:
        """
        Klient: co se měřilo minule podle produktů, u nového klienta produkty z karty; jinak
        balíček jeho sportu; jinak stejné testy jako minule.
        """
        if subject is None:
            return Choice()
        last = last or planning.last_session(subject, before=before)
        codes = [k.code for k in (last or subject).products.all()]
        packages = [last.battery_id] if last is not None and last.battery_id else []
        if codes and (choice := self.choose(products=codes, packages=packages)).products:
            choice.why = ("Předvybrané je to, co se měřilo minule." if last is not None
                          else "Předvybrané je to, na co klient přišel (podle jeho karty).")
            return choice
        if own := self.own_package():
            return self.choose(packages=[own.pk], why=f"Předvybraný je balíček "
                                                      f"{package_label(own)}, sport klienta.")
        if last is not None:
            return self.choose(tests=[p.pk for p in planning.session_protocols(last)],
                               why="Předvybrané jsou stejné testy jako minule.")
        return Choice()

    def for_group(self, product=None) -> Choice:
        """Skupina: klienti produktu mají předvybraný svůj produkt, sport a tým balíček sportu."""
        if product is not None:
            return self.choose(products=[product.code],
                               why=f"Předvybraný je produkt {product.name}.")
        same = [b for b, _ in self.packages
                if self.sport is not None and b.sport_id == self.sport.pk]
        own = self.own_package() or (same[0] if len(same) == 1 and not self.category else None)
        if own is not None:
            return self.choose(packages=[own.pk],
                               why=f"Předvybraný je balíček {package_label(own)}.")
        return Choice()

    def own_package(self):
        """Balíček, který ke sportu a kategorii patří (a má co měřit)."""
        packages = [b for b, _ in self.packages]         # naplní i self.default
        return self.default if self.default in packages else None

    # --- pro stránku ---

    def rows(self, choice: Choice) -> dict:
        """Nabídka se zaškrtnutím pro šablonu measurements/_co_merit.html."""
        from apps.core import modules

        names: dict[str, int] = {}
        for p in self.allowed.values():
            names[p.name.lower()] = names.get(p.name.lower(), 0) + 1
        measured = {p.pk for p in choice.tests}
        own, chosen = self.own_package(), {b.pk for b in choice.packages}
        kinds = {k.pk for k in choice.products}
        packages = [{"pk": b.pk, "label": package_label(b), "tests": [p.pk for p in found],
                     "count": len(found), "own": own is not None and b.pk == own.pk,
                     "same_sport": self.sport is not None and b.sport_id == self.sport.pk,
                     "note": _package_note(b, self.allowed), "checked": b.pk in chosen}
                    for b, found in self.packages]
        products = [{"code": k.code, "name": k.name, "tests": [p.pk for p in found],
                     "count": len(found), "parent": k.parent.code if k.parent_id else "",
                     "parent_name": k.parent.name if k.parent_id else "",
                     "note": _module_note(k) if k.parent_id else "", "output": k.output,
                     "checked": k.pk in kinds} for k, found in self.kinds]
        covered = {pk for row in packages + products if row["checked"] for pk in row["tests"]}
        tests = [{"pk": p.pk, "label": planning.protocol_label(p, names), "meta": test_meta(p),
                  "checked": p.pk in measured, "alone": p.pk in measured and p.pk not in covered}
                 for p in sorted(self.allowed.values(), key=lambda p: (p.name.lower(), -p.version))]
        by_pk = {row["pk"]: row for row in tests}
        result = [{**by_pk[p.pk], "origin": ", ".join(
            [f"balíček {r['label']}" for r in packages if r["checked"] and p.pk in r["tests"]]
            + [f"produkt {r['name']}" for r in products if r["checked"] and p.pk in r["tests"]])
            or "přidáno zvlášť"} for p in choice.tests]
        near = [r for r in packages if r["same_sport"] or r["checked"]]
        # balíčky jiných sportů se u klienta se sportem sbalí, ať nabídka není dlouhá
        rest = [r for r in packages if r not in near] if near and len(packages) > FEW else []
        return {"products": products, "packages": [r for r in packages if r not in rest],
                "other_packages": rest, "tests": tests, "result": result, "why": choice.why,
                "notes": [r["note"] for r in packages + products if r["checked"] and r["note"]],
                "packages_off": modules.off_for(self.user, "sporty") or (
                    self.sport is not None
                    and not modules.used("sporty", self.sport, self.user.organization)),
                "sport_without": (self.sport.name if self.sport is not None
                                  and not any(r["same_sport"] for r in packages) else "")}


FEW = 8                           # tolik balíčků se ukáže najednou


def _module_note(kind) -> str:
    return (f"{kind.name} je volitelný modul, měří se spolu s produktem {kind.parent.name}. "
            "Proto je vybraný i ten.")


def _package_note(battery, allowed) -> str:
    """Co z balíčku se neměří: vypnutý test nejde vybrat, odvozený se dopočítá sám."""
    items = [item.protocol for item in battery.items.all()]
    off = [p.name for p in items if not p.is_active]
    derived = [p.name for p in items if p.is_active and p.code in planning.DERIVED_PROTOCOLS]
    out = []
    if off:
        out.append(f"V balíčku {package_label(battery)} je vypnutý test {', '.join(off)}, proto "
                   "se nenabízí. Zapíná se v Metodice testování → Další nastavení → Testy.")
    if derived:
        out.append(f"Dopočítá se samo, neměří se: {', '.join(derived)}.")
    return " ".join(out)


def package_label(battery) -> str:
    """Název balíčku i se sportem, když ho sám neříká („Lední hokej: Silový blok“)."""
    label = battery.label
    if battery.name and battery.category and battery.category.lower() not in label.lower():
        label += f" ({battery.category})"
    if battery.name and battery.sport.name.lower() not in label.lower():
        label = f"{battery.sport.name}: {label}"
    return label


def test_meta(protocol) -> str:
    """Drobný popisek testu: přístroj, počet pokusů, RPE."""
    from apps.reports.narrative import plural

    parts = [protocol.device] if protocol.device else []
    if n := protocol.default_trials:
        parts.append(f"{n} {plural(n, 'pokus', 'pokusy', 'pokusů')}")
    if protocol.rpe_after:
        parts.append("RPE po testu")
    return " · ".join(parts)


def from_params(offer: Offer, params, *, tests: str = "testy") -> Choice | None:
    """
    Výběr z adresy nebo z formuláře; None = nic o výběru neříká (předvybere se výchozí).
    ``vybrano`` = testy jsou zaškrtnuté na stránce; bez něj jde o odkaz: všechny testy
    produktů a balíčků. Starší odkazy: ?baterie=, ?sada= a ?co=. ``tests`` = jméno pole s testy.
    """
    products, packages = params.getlist("produkty"), params.getlist("balicky")
    picked = params.getlist(tests)
    if params.get("vybrano"):
        return offer.choose(products=products, packages=packages, tests=picked)
    if (old := params.get("sada") or params.get("baterie") or "").isdigit():
        packages = [*packages, old]
    if products or packages or picked:
        return offer.choose(products=products, packages=packages, extra=picked)
    return None


def session_order(session) -> dict:
    """Pořadí testů dne: jeho balíček, pak jeho produkty ({pk testu: pořadí}); jinak prázdné."""
    allowed = {p.pk: p for p in planning.protocol_choices(session.organization)}
    pks = [item.protocol_id for item in session.battery.items.all()] if session.battery_id else []
    for kind in session_products(session):
        pks += [p.pk for p in product_tests(kind, allowed)]
    return {pk: i for i, pk in enumerate(dict.fromkeys(pks))}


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
    """Skupina, kterou určuje balíček (sport a kategorie) – starší odkazy s ?baterie=."""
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
