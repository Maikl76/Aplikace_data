"""
Kdo za co odpovídá a co je na řadě (docs/odpovednosti.md).

- **Metodik produktu** odpovídá za to, co zpráva o výsledcích produktu řekne: co klient
  absolvuje a dostane, které testy se měří a čtyři otázky u každého hlavního výsledku. Rozhoduje
  o tom sám.
- **Metodik sportu** odpovídá za to, co se pro jeho sport liší: které testy se ve sportu měří,
  co ve sportu rozhoduje, případně jiná hodnota pro sport. Je to upřesnění – bez něj zpráva
  platí tak, jak ji nastavil metodik produktu.

Správce smí všechno a na začátku určí, kdo za co odpovídá (Nastavení → Kolegové, u produktu
Další možnosti). Za co nikdo neodpovídá, nastavuje jen správce – je to jeho úkol.

Kdo odpovídá, je vidět v seznamu produktů a sportů. Co chybí, počítají čtyři otázky u produktu
(answers.py) a čtyři kroky u sportu (sport_state.py); tady je z nich jeden další krok pro Přehled
správce a Asistentku („Co teď“). Čte se jen katalog a nastavení, nic o klientech.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.db.models import Q
from django.urls import reverse

from apps.core import access, modules
from apps.core.cestina import ze
from apps.core.steps import step


@dataclass
class Gap:
    """Co chybí: jedna věta, kam to vede, a zda je to nutné pro zprávu."""

    text: str
    url: str = ""
    optional: bool = False


@dataclass
class Row:
    """Produkt nebo sport, kdo za něj odpovídá a co u něj chybí."""

    area: str                     # produkt | sport
    key: str
    title: str
    people: list = field(default_factory=list)
    mine: bool = False            # odpovídá přihlášený (správci: řádek bez odpovědného)
    gaps: list = field(default_factory=list)
    cells: dict = field(default_factory=dict)
    url: str = ""
    next: Gap | None = None       # další krok řádku (první nutná mezera)
    obj: object = None            # TestKind / Sport

    @property
    def nobody(self) -> bool:
        return not self.people

    @property
    def done(self) -> bool:
        return not any(not g.optional for g in self.gaps)


def _names(items, limit: int = 3) -> str:
    from apps.reports.narrative import plural

    items = list(items)
    rest = len(items) - limit
    return (", ".join(str(i) for i in items[:limit])
            + (f" a {plural(rest, 'další', 'další', 'dalších')} {rest}" if rest > 0 else ""))


def _finish(row: Row) -> Row:
    from apps.core import entrance

    for gap in row.gaps:               # zvenku jen odkazy, které tam vedou
        if gap.url and not entrance.url_visible(gap.url):
            gap.url = ""
    row.next = next((g for g in row.gaps if not g.optional), None) or \
        next(iter(row.gaps), None)
    return row


# --- produkty (metodik testu) --------------------------------------------------------------

def _shared(user) -> Q:
    scope = Q(organization__isnull=True)
    if user.organization_id:
        scope |= Q(organization_id=user.organization_id)
    return scope


def kind_rows(user, resp=None) -> list[Row]:
    """
    Produkty: kdo odpovídá, kolik vět zpráva umí a co je na řadě. Produkt bez testů, který ještě
    nikdo nezačal, na nikoho nečeká.
    """
    from apps.evidence.models import Justification

    from . import answers

    resp = resp or access.Responsibility(user.organization)
    # návrhy zdůvodnění metodiky z článků čekají na metodika produktu, ve kterém test je
    proposals = set(Justification.objects.filter(status=Justification.Status.PROPOSED)
                    .values_list("protocol_id", flat=True))
    rows = []
    for state in answers.products(user):
        kind, page = state.kind, reverse("product_detail", args=[state.kind.code])
        used = bool(state.tests)
        row = Row("produkt", kind.code, kind.name, people=state.people,
                  mine=state.mine and (used or state.started or not access.manage(user)),
                  url=page, obj=kind)
        if not state.people and used and resp.active:
            row.gaps.append(Gap("Nikdo za produkt neodpovídá – nastavuje ho jen správce. "
                                "Odpovědného metodika určíte u produktu v Dalších možnostech.",
                                page + "#dalsi-moznosti"))
        if (used or state.started) and not state.ready:
            row.gaps.append(Gap(state.todo, state.next_url))
        if justify := [t for t in state.tests if t.pk in proposals]:
            row.gaps.append(Gap("Zdůvodnění z článků ke schválení u testu "
                                f"{_names(f'„{t.name}“' for t in justify)}.",
                                _test_url(justify) + ("#zduvodneni" if len(justify) == 1
                                                      else ""), optional=True))
        row.cells = {"tests": len(state.tests), "in_use": len(state.tests),
                     "results": len(state.results), "done": state.done, "total": state.total,
                     "status": state.status, "ready": state.ready}
        rows.append(_finish(row))
    return rows


def _test_url(protocols) -> str:
    return (reverse("test_edit", args=[protocols[0].pk]) if len(protocols) == 1
            else reverse("test_list"))


# --- sporty a zaměření (metodik sportu) ----------------------------------------------------

def sport_rows(user, resp=None) -> list[Row]:
    """Sporty v rozsahu účtu: kdo odpovídá a co z jejich kroků zbývá (sport_state.py)."""
    from . import sport_state

    if not modules.enabled("sporty", user.organization):
        return []
    resp = resp or access.Responsibility(user.organization)
    rows = []
    for state in sport_state.sports(user):
        sport = state.sport
        row = Row("sport", str(sport.pk), sport.name, people=state.people, mine=state.mine,
                  url=sport_state.sport_url(sport), obj=sport, cells={"total": len(state.todo)})
        if not state.people and resp.active:
            row.gaps.append(Gap("Nikdo za sport neodpovídá – nastavuje ho jen správce. "
                                "Odpovědného metodika určí správce v Nastavení → Kolegové.",
                                reverse("colleagues") if access.manage(user) else ""))
        row.gaps += [Gap(text, sport_state.sport_url(sport, step), optional=True)
                     for step, text in state.todo.items() if text]
        rows.append(_finish(row))
    return rows


# --- bez odpovědného --------------------------------------------------------------------------

def without_owner(user) -> list[str] | None:
    """
    Produkty, jejichž testy se měří, a sporty, za které neodpovídá žádný metodik – jen názvy,
    bez počítání, co u nich chybí. None = pracoviště metodiky nemá, všechno nastavuje správce.
    """
    from apps.subjects.models import Sport

    from .models import TestKind
    from .steps import tests_in_use

    resp = access.Responsibility(user.organization)
    if not resp.active:
        return None
    usable = set(tests_in_use(user))
    names = [kind.name for kind in TestKind.objects.prefetch_related("protocols")
             if not resp.for_family(kind.code)
             and any(p.pk in usable for p in kind.protocols.all())]
    if modules.enabled("sporty", user.organization):
        names += [sport.name for sport in Sport.objects.for_user(user).order_by("kind", "name")
                  if not resp.for_sport(sport.pk)]
    return names


# --- jeden další krok -----------------------------------------------------------------------

def _owners(rows) -> tuple[str, bool]:
    """
    Kdo má mezery doplnit (jména; za řádky bez odpovědného správce) – a zda je to
    i přihlášený.
    """
    names = list(dict.fromkeys(name for r in rows for name in r.people))
    if not names or any(r.nobody for r in rows):
        names.append("správce")
    return ", ".join(names), any(r.mine for r in rows)


def _step(title: str, rows: list[Row], *, done_text: str, empty_text: str, url: str,
          optional: bool = False, only_mine: bool = False) -> dict:
    """
    Jeden krok za seznam: co je na řadě a kdo za to odpovídá. Přednost má vlastní řádek;
    s ``only_mine`` jen svoje – kdo za nic neodpovídá, má hotovo, dokud vůbec něco založené je.
    """
    def used(some) -> list[Row]:
        return [r for r in some if r.cells.get("total") or r.gaps]

    counted = used([r for r in rows if r.mine] if only_mine else rows)
    todo = [r for r in counted if any(optional or not g.optional for g in r.gaps)]
    todo.sort(key=lambda r: not r.mine)
    if not todo:
        done = bool(counted) or (only_mine and bool(used(rows)))
        return {**step(0, title, done, done_text if done else empty_text, url=url,
                       button="Otevřít", optional=optional), "owner": "", "mine": True}
    row = todo[0]
    gap = next(g for g in row.gaps if optional or not g.optional)
    ready = len(counted) - len(todo)
    text = f"{row.title}: {gap.text}"
    if len(counted) > 1:
        text += f" Hotovo {ready} {ze(len(counted))}."
    owner, mine = _owners([row])
    return {**step(0, title, False, text, url=gap.url or row.url, button="Pokračovat",
                   optional=optional, count=len(todo) if len(todo) > 1 else None),
            "owner": owner, "mine": mine}


def product_step(user, rows: list[Row] | None = None, *, only_mine: bool = False) -> dict:
    """Produkty: první věc, která u nich chybí (co klient dostane, testy, otázka u výsledku)."""
    return _step("Produkty", rows if rows is not None else kind_rows(user),
                 done_text="Zprávy ze všech produktů řeknou u hlavních výsledků všechno.",
                 empty_text="Založte první produkt: co klient absolvuje a dostane a které testy "
                            "se měří.",
                 url=reverse("products"), only_mine=only_mine)


def sport_step(user, rows: list[Row] | None = None, *, only_mine: bool = False) -> dict | None:
    """Sporty: co by šlo pro sport upřesnit. Nepovinné; vypnuté Sporty a balíčky = žádný."""
    if not modules.enabled("sporty", user.organization):
        return None
    return _step("Sporty", rows if rows is not None else sport_rows(user),
                 done_text="U sportů je všechno upřesněné.",
                 empty_text="Zatím žádný sport. Založíte ho, když se v něm mají měřit vlastní "
                            "testy nebo platit jiné hodnoty.",
                 url=reverse("sport_list"), optional=True, only_mine=only_mine)


def method_steps(user) -> list[dict]:
    """
    Metodika testování jako kroky pro asistentku: produkty (první věc, která chybí), články,
    které čekají, a nepovinně sporty. Každý vidí jen to, za co odpovídá – správce to, za co
    neodpovídá nikdo.
    """
    from apps.evidence.steps import waiting_step

    out = []
    if access.can(user, "settings_tests"):
        out.append(product_step(user, only_mine=True))
    if access.can(user, "articles"):
        out.append(waiting_step())
    if access.can(user, "settings_sports"):
        out.append(sport_step(user, only_mine=True))
    return [s for s in out if s is not None]
