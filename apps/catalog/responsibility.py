"""
Kdo za co odpovídá (Metodika testování → Další nastavení → Kdo za co odpovídá,
docs/odpovednosti.md).

- **Metodik produktu** odpovídá za to, co zpráva o výsledcích produktu řekne: co klient
  absolvuje a dostane, které testy se měří a čtyři otázky u každého hlavního výsledku. Rozhoduje
  o tom sám.
- **Metodik sportu** odpovídá za to, co se pro jeho sport liší: které testy se ve sportu měří,
  co ve sportu rozhoduje, případně jiná hodnota pro sport. Je to upřesnění – bez něj zpráva
  platí tak, jak ji nastavil metodik produktu.

Správce smí všechno a na začátku určí, kdo za co odpovídá (Nastavení → Kolegové, u produktu
Další možnosti). Za co nikdo neodpovídá, nastavuje jen správce – je to jeho úkol.

Co u produktu chybí, počítají čtyři otázky (apps/catalog/answers.py). Z téhož seznamu je
stránka, Přehled správce i Asistentka („Co teď“) – všude jeden další krok. Čte se jen katalog
a nastavení (na vnějším vchodu bez interní reference), nic o klientech.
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
    """Jeden řádek seznamu: produkt, sport, genetická oblast nebo knihovna článků."""

    area: str                     # produkt | sport | oblast | knihovna
    key: str
    title: str
    people: list = field(default_factory=list)
    mine: bool = False            # odpovídá přihlášený (správci: řádek bez odpovědného)
    gaps: list = field(default_factory=list)
    cells: dict = field(default_factory=dict)
    url: str = ""
    next: Gap | None = None       # další krok řádku (první nutná mezera)
    obj: object = None            # TestKind / Sport / Domain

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

def sport_rows(user, resp=None, *, outer: bool = False) -> list[Row]:
    """Sporty v rozsahu účtu: kdo odpovídá a co chybí – z řetězu Hodnocení sportu."""
    from apps.subjects.models import Sport

    from . import chain

    if not modules.enabled("sporty", user.organization):
        return []
    resp = resp or access.Responsibility(user.organization)
    is_admin = access.manage(user)
    rows = []
    for sport in Sport.objects.for_user(user).order_by("kind", "name"):
        data = chain.build(sport, user, outer=outer)
        s = data["summary"]
        uses = {m.key: modules.used(m.key, sport, user.organization) for m in modules.MODULES}
        people = resp.for_sport(sport.pk)
        row = Row("sport", str(sport.pk), sport.name, people=people,
                  mine=resp.sport_is_mine(user, sport.pk) if not is_admin else not people,
                  url=reverse("sport_chain" if uses["hodnoceni"] else "norms_settings")
                  + f"?pro={sport.pk}", obj=sport)
        if not people and resp.active:
            row.gaps.append(Gap("Nikdo za sport neodpovídá – nastavuje ho jen správce. "
                                "Odpovědného metodika určí správce v Nastavení → Kolegové.",
                                reverse("colleagues") if is_admin else ""))
        if uses["sporty"] and not data["has_battery"]:
            row.gaps.append(Gap("Bez balíčku pro sport – testovací den se nepředvyplní.",
                                reverse("sport_list") + f"#zamereni-{sport.code}", optional=True))
        if not s["demands"] and uses["naroky"]:
            row.gaps.append(Gap(("Nároky sportu čekají na schválení." if s["demands_proposed"]
                                 else "Není určené, co ve sportu rozhoduje – zpráva neřekne, co "
                                      "je u klienta silná stránka."), data["demands_url"],
                                optional=True))
        n = s["metrics"]
        if n and s["position"] < n:
            row.gaps.append(Gap(f"Jestli je to hodně, nebo málo, řekne zpráva jen "
                                f"u {s['position']} {ze(n)} výsledků.", row.url, optional=True))
        if s["change"] < s["change_asked"]:
            row.gaps.append(Gap(f"Jestli je změna skutečná, řekne zpráva jen u {s['change']} "
                                f"{ze(s['change_asked'])} výsledků.", row.url, optional=True))
        if s["warnings"]:
            row.gaps.append(Gap("Upozornění, která kvůli chybějícím hodnotám nesednou: "
                                f"{s['warnings']}.", row.url, optional=True))
        pending = data["pending"]
        waiting = [f"{label} {pending[key]}" for key, label in
                   (("normy", "normy"), ("mdc", "MDC"), ("pravidla", "pravidla"))
                   if pending.get(key) and (key != "mdc" or s["change_asked"])]
        if waiting:
            row.gaps.append(Gap("Čeká na schválení: " + ", ".join(waiting) + ".", row.url,
                                optional=True))
        if s["abilities_with_insights"] < s["abilities"]:
            row.gaps.append(Gap(f"Poznatek z literatury má {s['abilities_with_insights']} "
                                f"z {s['abilities']} schopností.", row.url, optional=True))
        row.cells = {"battery": data["has_battery"], "demands": s["demands"],
                     "demands_proposed": s["demands_proposed"], "metrics": n,
                     "position": s["position"], "change": s["change"], "rules": s["rules"],
                     "insights": s["abilities_with_insights"], "abilities": s["abilities"],
                     "next": data["next"]}
        rows.append(_finish(row))
    return rows


# --- genetické oblasti a knihovna článků ------------------------------------------------

def domain_rows(user) -> list[Row]:
    """Geny po oblastech: garanti, kdo smí texty navrhovat a o čem zpráva zatím mlčí."""
    from apps.genetics import answers as gene_answers
    from apps.genetics.models import Domain, GeneCard

    is_admin = access.manage(user)
    rows = []
    genes: dict = {}
    for gene in gene_answers.genes(user):
        if gene.variant.is_active:
            genes.setdefault(gene.variant.domain_id, []).append(gene)
    domains = (Domain.objects.filter(is_active=True).filter(_shared(user))
               .prefetch_related("guarantors", "card_editors").order_by("order", "name"))
    for domain in domains:
        guarantors = [u.get_full_name() or u.get_username() for u in domain.guarantors.all()]
        editors = [u.get_full_name() or u.get_username() for u in domain.card_editors.all()]
        ids = {u.pk for u in domain.guarantors.all()} | {u.pk for u in domain.card_editors.all()}
        review = GeneCard.objects.filter(variant__domain=domain,
                                         status=GeneCard.Status.REVIEW).count()
        row = Row("oblast", domain.code, domain.name, people=guarantors,
                  mine=user.pk in ids if not is_admin else not guarantors,
                  url=reverse("genetics_setup_guarantors") if is_admin else "", obj=domain)
        inside = genes.get(domain.pk, [])
        silent = [g for g in inside if not g.in_report]
        waiting = review + sum(1 for g in inside if g.proposals)
        row.cells = {"editors": editors, "review": waiting,
                     "genes": [g.variant.topic for g in inside]}
        if not guarantors and inside:
            row.gaps.append(Gap("Za geny nikdo neodpovídá – zpráva o nich nic neřekne.",
                                reverse("genetics_setup_guarantors") if is_admin else ""))
        if waiting:
            row.gaps.append(Gap(f"Návrhy čekající na garanta: {waiting}.",
                                reverse("genetics_genes")))
        if silent and guarantors:
            row.gaps.append(Gap("Zpráva zatím mlčí o: "
                                + ", ".join(g.variant.topic for g in silent) + ".",
                                silent[0].open_url))
        rows.append(_finish(row))
    return rows


def library_row(user) -> Row:
    """Knihovna článků: kdo ji upravuje a u kolika přečtených nikdo neřekl, co použít."""
    from apps.core.models import Role, User
    from apps.evidence.models import Article
    from apps.evidence.steps import waiting_articles

    preset = access.PRESETS[Role.METHODOLOGIST]["articles"]
    editors = [u for u in User.objects.filter(organization=user.organization, is_active=True,
                                              role=Role.METHODOLOGIST)
               .select_related("access").order_by("last_name", "username")
               # bez záznamu přístupu platí šablona role (záznam se tu nezakládá)
               if (getattr(u, "access", None).articles if getattr(u, "access", None)
                   is not None else preset)]
    names = [u.get_full_name() or u.get_username() for u in editors]
    waiting = waiting_articles()
    row = Row("knihovna", "clanky", "Knihovna článků", people=names,
              mine=(access.can(user, "articles") if not access.manage(user) else True),
              url=reverse("article_list"))
    row.cells = {"total": Article.objects.exclude(status=Article.Status.REJECTED).count(),
                 "waiting": len(waiting)}
    if waiting:
        row.gaps.append(Gap(f"Přečtené články, u kterých zbývá říct, co použít: {len(waiting)}.",
                            reverse("article_findings", args=[waiting[0].pk])))
    return _finish(row)


# --- celý přehled -------------------------------------------------------------------------

def overview(user, *, outer: bool = False) -> dict:
    """Souhrnný seznam pro stránku: produkty, sporty, (genetické oblasti, knihovna)."""
    resp = access.Responsibility(user.organization)
    kinds = kind_rows(user, resp)
    sports = sport_rows(user, resp, outer=outer)
    show_genetics = access.manage(user) or access.can(user, "genetics") or \
        user.guaranteed_domains.exists()
    domains = domain_rows(user) if show_genetics else []
    library = library_row(user) if access.manage(user) or access.can(user, "articles") else None
    every = kinds + sports + domains + ([library] if library else [])
    mine_rows = [r for r in every if r.mine]
    return {
        "kinds": kinds, "sports": sports, "domains": domains, "library": library,
        "nobody": [r for r in every if r.nobody and r.area in ("produkt", "sport")
                   and (r.area == "sport" or r.cells.get("in_use"))] if resp.active else [],
        "has_methodologists": resp.active,
        "todo": [r for r in mine_rows if not r.done],
        "my_kinds": [r.title for r in kinds if r.mine and not access.manage(user)],
        "my_sports": [r.title for r in sports if r.mine and not access.manage(user)],
        "is_admin": access.manage(user),
    }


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


def only_mine(data: dict) -> dict:
    """
    Jen řádky přihlášeného – metodik vidí svůj seznam úkolů, správce řádky, za které
    nikdo neodpovídá (nastavuje je jen on).
    """
    library = data["library"]
    return {**data,
            "kinds": [r for r in data["kinds"] if r.mine],
            "sports": [r for r in data["sports"] if r.mine],
            "domains": [r for r in data["domains"] if r.mine],
            "library": library if library is not None and library.mine and library.gaps
            else None}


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


def sport_step(user, rows: list[Row] | None = None, *, outer: bool = False,
               only_mine: bool = False) -> dict | None:
    """Sporty: co by šlo pro sport upřesnit. Nepovinné; vypnuté Sporty a balíčky = žádný."""
    if not modules.enabled("sporty", user.organization):
        return None
    return _step("Sporty", rows if rows is not None else sport_rows(user, outer=outer),
                 done_text="U sportů je všechno upřesněné.",
                 empty_text="Zatím žádný sport. Založíte ho, když se v něm mají měřit vlastní "
                            "testy nebo platit jiné hodnoty.",
                 url=reverse("sport_list"), optional=True, only_mine=only_mine)


def method_steps(user, *, outer: bool = False) -> list[dict]:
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
        out.append(sport_step(user, outer=outer, only_mine=True))
    return [s for s in out if s is not None]
