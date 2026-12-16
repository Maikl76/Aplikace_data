"""
Kdo za co odpovídá (Metodika testování → Kdo za co odpovídá, docs/odpovednosti.md).

Metodiku testování nastavují dvě odpovědnosti, každá v pevném pořadí – další krok stojí
na předchozím:

- **metodik testu** odpovídá za produkty: produkt (co klient absolvuje a dostane)
  → testy → ukazatele (klíčový) → MDC → popisy pro klienta;
- **metodik sportu** odpovídá za sporty a zaměření: zaměření → baterie (vybírá hotové
  testy) → nároky sportu → postavení (normy, cílová pásma) → MDC pro sport → pravidla
  a poznatky (podrobně Hodnocení sportu, apps/catalog/chain.py).

Správce smí všechno a na začátku určí, kdo za který produkt a sport odpovídá
(Kolegové → Přístup, Produkty). Za co nikdo neodpovídá, nastavuje jen správce – je
to jeho úkol.

Tady se počítá souhrnný seznam i oba postupy; stejná čísla pak ukazuje stránka, postup
na stránkách metodiky, Stav pracoviště i Asistentka („Co teď“). Čte se jen katalog
a nastavení (na vnějším vchodu bez interní reference) – nic o sportovcích.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.db.models import Q
from django.urls import reverse

from apps.core import access, modules
from apps.core.steps import step

from .steps import sports_count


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


UNDESCRIBED = ("Chybí, co klient absolvuje a co dostane – zpráva z produktu tím začíná. "
               "Doplníte na stránce produktu (Pro klienta).")


def kind_rows(user, resp=None) -> list[Row]:
    """
    Produkty: kdo odpovídá a co chybí – popis pro klienta a testy v bateriích pracoviště
    (ty jdou do zpráv).
    Test mimo baterie se jen počítá – do zprávy nejde, nic u něj nechybí.
    """
    from apps.evidence.models import Justification

    from .models import ChangeThreshold, Protocol, TestBattery, TestKind

    resp = resp or access.Responsibility(user.organization)
    is_admin = access.manage(user)
    # návrhy zdůvodnění metodiky z článků čekají na metodika produktu, ve kterém test je
    proposals = set(Justification.objects.filter(status=Justification.Status.PROPOSED)
                    .values_list("protocol_id", flat=True))
    protocols = list(Protocol.objects.filter(_shared(user)).filter(is_active=True)
                     .prefetch_related("protocol_metrics__metric").order_by("name"))
    used = set(TestBattery.objects.filter(organization=user.organization)
               .values_list("items__protocol_id", flat=True))
    group_mdc = set(ChangeThreshold.objects.filter(
        kind=ChangeThreshold.Kind.MDC, status=ChangeThreshold.Status.ACTIVE)
        .values_list("metric_id", flat=True))
    mdc_on = modules.enabled("mdc", user.organization)   # Co aplikace ukazuje
    # testy jsou samostatné, produkt je jejich výběr (test ve více produktech u každého)
    inside: dict = {}
    for kind_id, protocol_id in TestKind.protocols.through.objects.values_list(
            "testkind_id", "protocol_id"):
        inside.setdefault(kind_id, set()).add(protocol_id)
    rows = []
    for kind in TestKind.objects.all():
        tests = [p for p in protocols if p.pk in inside.get(kind.pk, ())]
        in_use = [p for p in tests if p.pk in used]
        no_metrics = [p for p in in_use if not p.protocol_metrics.all()]
        no_key = [p for p in in_use if p.protocol_metrics.all()
                  and not any(pm.is_primary for pm in p.protocol_metrics.all())]
        key_metrics = list({pm.metric.pk: pm.metric for p in in_use
                            for pm in p.protocol_metrics.all() if pm.is_primary}.values())
        no_mdc = [m for m in key_metrics if m.mdc is None and m.pk not in group_mdc] \
            if mdc_on else []
        no_text = [m for m in key_metrics if not m.athlete_text]
        people = resp.for_family(kind.code)
        # správci patří produkt bez odpovědného, jehož testy jdou do zpráv (jsou v bateriích)
        row = Row("produkt", kind.code, kind.name, people=people,
                  mine=(resp.family_is_mine(user, kind.code) if not is_admin
                        else not people and bool(in_use)),
                  url=reverse("product_detail", args=[kind.code]), obj=kind)
        if not people and in_use and resp.active:
            row.gaps.append(Gap("Nikdo za produkt neodpovídá – jeho testy a MDC nastavuje jen "
                                "správce. Odpovědného metodika určí správce.", row.url))
        if tests and not (kind.description and kind.output):
            row.gaps.append(Gap(UNDESCRIBED, row.url))
        if no_metrics:
            row.gaps.append(Gap("Testy bez ukazatelů: "
                                f"{_names(f'„{p.name}“' for p in no_metrics)}.",
                                _test_url(no_metrics)))
        if no_key:
            row.gaps.append(Gap("Testy bez klíčového ukazatele: "
                                f"{_names(f'„{p.name}“' for p in no_key)}.", _test_url(no_key)))
        if no_mdc:
            row.gaps.append(Gap("Klíčové ukazatele bez MDC: "
                                f"{_names(m.name for m in no_mdc)} – zpráva neřekne, "
                                "zda je změna skutečná.", _mdc_url(no_mdc)))
        if no_text:
            row.gaps.append(Gap("Klíčové ukazatele bez popisu pro klienta: "
                                f"{_names(m.name for m in no_text)}.",
                                reverse("client_texts"), optional=True))
        if justify := [p for p in tests if p.pk in proposals]:
            row.gaps.append(Gap("Zdůvodnění z článků ke schválení u testu "
                                f"{_names(f'„{p.name}“' for p in justify)}.",
                                _test_url(justify) + ("#zduvodneni" if len(justify) == 1
                                                      else ""), optional=True))
        row.cells = {"tests": len(tests), "in_use": len(in_use),
                     "no_key": len(no_metrics) + len(no_key), "key": len(key_metrics),
                     "no_mdc": len(no_mdc), "no_text": len(no_text)}
        rows.append(_finish(row))
    return rows


def _test_url(protocols) -> str:
    return (reverse("test_edit", args=[protocols[0].pk]) if len(protocols) == 1
            else reverse("test_list"))


def _mdc_url(metrics) -> str:
    return (reverse("mdc_metric", args=[metrics[0].pk]) if len(metrics) == 1
            else reverse("mdc_settings"))


# --- sporty a zaměření (metodik sportu) ----------------------------------------------------

def sport_rows(user, resp=None, *, outer: bool = False) -> list[Row]:
    """Sporty v rozsahu účtu: kdo odpovídá a co chybí – z řetězu Hodnocení sportu."""
    from apps.subjects.models import Sport

    from . import chain

    on = modules.flags(user)
    if not on["sporty"]:
        return []
    resp = resp or access.Responsibility(user.organization)
    is_admin = access.manage(user)
    rows = []
    for sport in Sport.objects.for_user(user).order_by("kind", "name"):
        data = chain.build(sport, user, outer=outer)
        s = data["summary"]
        people = resp.for_sport(sport.pk)
        row = Row("sport", str(sport.pk), sport.name, people=people,
                  mine=resp.sport_is_mine(user, sport.pk) if not is_admin else not people,
                  url=(reverse("sport_chain") if on["hodnoceni"] else reverse("norms_settings"))
                  + f"?pro={sport.pk}", obj=sport)
        if not people and resp.active:
            row.gaps.append(Gap("Nikdo za sport neodpovídá – nastavuje ho jen správce. "
                                "Odpovědného metodika určí správce v Kolegové → Přístup.",
                                reverse("colleagues") if is_admin else ""))
        if not data["has_battery"]:
            row.gaps.append(Gap("Bez baterie testů – testovací den se nepředvyplní.",
                                reverse("sport_list") + f"#zamereni-{sport.code}"))
        if not s["demands"] and on["naroky"]:
            row.gaps.append(Gap(("Nároky sportu čekají na schválení." if s["demands_proposed"]
                                 else "Bez nároků sportu – zpráva neřekne, co ve sportu "
                                      "rozhoduje."), data["demands_url"]))
        n = s["metrics"]
        if n and s["position"] < n:
            row.gaps.append(Gap(f"Postavení zpráva posoudí jen u {s['position']} z {n} "
                                "ukazatelů – chybí norma nebo cílové pásmo.", row.url))
        if n and s["change"] < n and on["mdc"]:
            row.gaps.append(Gap(f"Skutečnou změnu pozná zpráva jen u {s['change']} z {n} "
                                "ukazatelů – obecnou MDC doplní metodik testu, pro sport ji "
                                "zapíše metodik sportu.", row.url, optional=True))
        if s["warnings"]:
            row.gaps.append(Gap(f"Pravidla, která nesednou kvůli chybějící MDC nebo normě: "
                                f"{s['warnings']}.", row.url))
        pending = data["pending"]
        waiting = [f"{label} {pending[key]}" for key, label in
                   (("normy", "normy"), ("mdc", "MDC"), ("pravidla", "pravidla"))
                   if pending.get(key) and (key != "mdc" or on["mdc"])]
        if waiting:
            row.gaps.append(Gap("Čeká na schválení: " + ", ".join(waiting) + ".", row.url))
        if s["abilities"] and s["abilities_with_insights"] < s["abilities"] and on["naroky"]:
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
    """Genetické oblasti: garanti, kdo upravuje karty, co čeká na schválení."""
    from apps.genetics.models import Domain, GeneCard

    is_admin = access.manage(user)
    rows = []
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
                  url=reverse("genetics_setup_guarantors"), obj=domain)
        row.cells = {"editors": editors, "review": review}
        if not guarantors:
            row.gaps.append(Gap("Oblast nemá garanta – karty v ní nejde schválit.",
                                reverse("genetics_setup_guarantors") if is_admin else ""))
        if review:
            row.gaps.append(Gap(f"Karty čekající na schválení garantem: {review}.",
                                reverse("genetics_home")))
        rows.append(_finish(row))
    return rows


def library_row(user) -> Row:
    """Knihovna článků: kdo ji upravuje a kolik článků čeká na zařazení."""
    from apps.core.models import Role, User
    from apps.evidence.models import Article

    preset = access.PRESETS[Role.METHODOLOGIST]["articles"]
    editors = [u for u in User.objects.filter(organization=user.organization, is_active=True,
                                              role=Role.METHODOLOGIST)
               .select_related("access").order_by("last_name", "username")
               # bez záznamu přístupu platí šablona role (záznam se tu nezakládá)
               if (getattr(u, "access", None).articles if getattr(u, "access", None)
                   is not None else preset)]
    names = [u.get_full_name() or u.get_username() for u in editors]
    waiting = Article.objects.filter(status=Article.Status.SUGGESTED).count()
    row = Row("knihovna", "clanky", "Knihovna článků", people=names,
              mine=(access.can(user, "articles") if not access.manage(user) else True),
              url=reverse("article_list") + "?stav=suggested")
    row.cells = {"waiting": waiting}
    if waiting:
        row.gaps.append(Gap(f"Články čekající na zařazení: {waiting} – do zpráv, pravidel "
                            "a poznatků jdou jen zařazené.", row.url))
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


# --- dva postupy ---------------------------------------------------------------------------

def _owners(rows) -> tuple[str, bool]:
    """
    Kdo má mezery doplnit (jména; za řádky bez odpovědného správce) – a zda je to
    i přihlášený.
    """
    names = list(dict.fromkeys(name for r in rows for name in r.people))
    if not names or any(r.nobody for r in rows):
        names.append("správce")
    return ", ".join(names), any(r.mine for r in rows)


def _gap_url(rows, marker: str, default: str) -> str:
    """Odkaz první mezery daného druhu (podle začátku věty) – jinak ``default``."""
    return next((g.url for r in rows for g in r.gaps if g.text.startswith(marker) and g.url),
                default)


def _lane_step(n, title, done, text, *, rows, url, button, user, optional=False,
               count=None) -> dict:
    owner, mine = _owners(rows)
    return {**step(n, title, done, text, url=url, button=button, optional=optional,
                   count=count),
            "owner": owner if rows else "", "mine": True if done or not rows
            else (mine or access.manage(user))}


def _first_owner(nobody: list, undescribed: list, user) -> dict:
    """Kdo doplní první krok: produkt bez metodika správce, popis produktu jeho metodik."""
    if nobody:
        return {"owner": "správce", "mine": access.manage(user)}
    if undescribed:
        owner, mine = _owners(undescribed)
        return {"owner": owner, "mine": mine or access.manage(user)}
    return {"owner": "", "mine": True}


def test_lane(user, rows: list[Row] | None = None) -> list[dict]:
    """
    Postup metodika testu: produkt → testy → ukazatele → MDC → popisy pro klienta.
    U kroku je, kdo za chybějící část odpovídá; když to není přihlášený, „čeká na“.
    """
    from .models import Protocol

    rows = rows if rows is not None else kind_rows(user)
    used_kinds = [r for r in rows if r.cells.get("in_use")]
    # bez metodiků na pracovišti nastavuje všechno správce – „nikdo“ tu není úkol
    nobody = [r for r in used_kinds if r.nobody
              and any(g.text.startswith("Nikdo") for g in r.gaps)]
    undescribed = [r for r in rows if any(g.text == UNDESCRIBED for g in r.gaps)]
    tests = Protocol.objects.filter(_shared(user)).filter(is_active=True).count()
    in_use = sum(r.cells.get("in_use", 0) for r in rows)
    no_key = [r for r in rows if r.cells.get("no_key")]
    no_mdc = [r for r in rows if r.cells.get("no_mdc")]
    no_text = [r for r in rows if r.cells.get("no_text")]
    key = sum(r.cells.get("key", 0) for r in rows)

    def gap_text(found, marker):
        return " ".join(g.text for r in found for g in r.gaps if g.text.startswith(marker))

    lane = [
        _lane_step(1, "Produkt", bool(rows) and not nobody and not undescribed,
                   (f"Bez odpovědného metodika: {_names(r.title for r in nobody)} – jejich "
                    "testy a MDC nastavuje jen správce, odpovědného určí v Produktech."
                    if nobody else
                    f"U produktu {_names(r.title for r in undescribed)} chybí, co klient "
                    "absolvuje a co dostane – zpráva z produktu tím začíná."
                    if undescribed else
                    f"{_count(len(rows), 'produkt', 'produkty', 'produktů')} – každý má "
                    "popis pro klienta a odpovědného metodika, pokud se jeho testy měří."
                    if rows else "Založte první produkt (třeba Zátěžový test) – napíšete, co "
                                 "klient absolvuje a co dostane, a přidáte testy."),
                   url=(_gap_url(undescribed, UNDESCRIBED[:20], reverse("products"))
                        if len(undescribed) == 1 and not nobody else reverse("products")),
                   button="Produkty", user=user,
                   rows=[]) | _first_owner(nobody, undescribed, user),
        _lane_step(2, "Testy", tests > 0,
                   (f"{_count(tests, 'test', 'testy', 'testů')} v katalogu, v bateriích "
                    f"{in_use}. Do produktů je přidáte na stránce produktu, nebo zaškrtnutím "
                    "v úpravě testu." if tests else
                    "Založte první test – zaškrtnete, ve kterých produktech je, přístroj "
                    "a počet pokusů."),
                   url=reverse("test_list"), button="Testy", user=user, rows=[]),
        _lane_step(3, "Ukazatele", in_use > 0 and not no_key,
                   (" ".join([gap_text(no_key, "Testy bez ukazatelů"),
                              gap_text(no_key, "Testy bez klíčového")]).strip()
                    + " U testu zaškrtněte „klíčová“ u hlavního čísla do zprávy."
                    if no_key else
                    f"Každý test v bateriích má klíčový ukazatel ({key})." if in_use else
                    "Ukazatele přibudou s testy v bateriích."),
                   rows=no_key, url=_gap_url(no_key, "Testy bez", reverse("test_list")),
                   button="Doplnit ukazatele" if no_key else "Testy", user=user,
                   count=sum(r.cells["no_key"] for r in no_key) or None),
        _lane_step(4, "MDC", key > 0 and not no_mdc,
                   (f"{sum(r.cells['no_mdc'] for r in no_mdc)} z {key} klíčových ukazatelů "
                    "nemá MDC – bez ní zpráva neřekne „zlepšení“, jen že změnu nelze odlišit "
                    "od chyby měření." if no_mdc else
                    f"Všech {key} klíčových ukazatelů má MDC." if key else
                    "Nejdřív klíčové ukazatele."),
                   rows=no_mdc, url=(_gap_url(no_mdc, "Klíčové ukazatele bez MDC",
                                              reverse("mdc_settings"))
                                     if len(no_mdc) == 1 else reverse("mdc_settings")),
                   button="Doplnit MDC", user=user,
                   count=sum(r.cells["no_mdc"] for r in no_mdc) or None),
        _lane_step(5, "Popisy pro klienta", key > 0 and not no_text,
                   (f"{sum(r.cells['no_text'] for r in no_text)} z {key} klíčových ukazatelů "
                    "nemá popis pro sportovce – portál ukáže jen číslo." if no_text else
                    f"Všech {key} klíčových ukazatelů má popis pro sportovce." if key else
                    "Nejdřív klíčové ukazatele."),
                   rows=no_text, url=reverse("client_texts"), button="Doplnit popisy",
                   user=user, optional=True,
                   count=sum(r.cells["no_text"] for r in no_text) or None),
    ]
    return _numbered([s for s in lane if s["title"] != "MDC"
                      or modules.enabled("mdc", user.organization)])


def sport_lane(user, rows: list[Row] | None = None, *, outer: bool = False) -> list[dict]:
    """
    Postup metodika sportu: zaměření → baterie → nároky → postavení → MDC pro sport →
    pravidla a poznatky. Odkazy vedou do Hodnocení sportu prvního sportu, kde to chybí.
    """
    on = modules.flags(user)
    if not on["sporty"]:
        return []                   # Zaměření a baterie vypnuté – postup metodika sportu není
    rows = rows if rows is not None else sport_rows(user, outer=outer)
    may_add = access.may_add_sport(user)
    no_battery = [r for r in rows if not r.cells["battery"]]
    # postavení, MDC a pravidla stojí na ukazatelích testů v baterii – bez nich nejsou hotové
    measured = [r for r in rows if r.cells["metrics"]]
    first = "Nejdřív baterie – posuzují se ukazatele testů v baterii." if rows else \
        "Nejdřív zaměření."
    no_demands = [r for r in rows if not r.cells["demands"]]
    no_position = [r for r in rows if r.cells["metrics"] and r.cells["position"] < r.cells["metrics"]]
    no_change = [r for r in rows if r.cells["metrics"] and r.cells["change"] < r.cells["metrics"]]
    rules_insights = [r for r in rows if any(
        g.text.startswith(("Pravidla, která nesednou", "Čeká na schválení", "Poznatek"))
        for g in r.gaps)]

    def where(found, cell=None):
        if cell is None:
            return _names(r.title for r in found)
        return _names(f"{r.title} ({r.cells['metrics'] - r.cells[cell]})" for r in found)

    def chain_url(found, default=""):
        """Hodnocení sportu prvního sportu, kde to chybí – bez něj stránka dané části."""
        if on["hodnoceni"]:
            return found[0].url if found else reverse("sport_chain")
        return default or reverse("norms_settings")

    chain_button = "Hodnocení sportu" if on["hodnoceni"] else ""

    from apps.core.models import Role

    lane = [
        _lane_step(1, "Zaměření", bool(rows),
                   (sports_count([r.obj for r in rows]) + "." if rows else
                    "Založte sport nebo jiné zaměření (např. kondice a zdraví), které "
                    "v laboratoři testujete."),
                   url=reverse("sport_list") + ("#pridat-sport" if may_add else ""),
                   button="Přidat" if may_add else "Zaměření", user=user, rows=[])
        | {"owner": "" if rows else "správce nebo metodik se všemi sporty",
           "mine": bool(rows) or may_add or user.role == Role.ADMIN},
        _lane_step(2, "Baterie", bool(rows) and not no_battery,
                   (f"Bez testů: {where(no_battery)}. Baterie vybírá hotové testy z katalogu "
                    "(Přidat test… na kartě sportu)." if no_battery else
                    "Každý sport i zaměření má v baterii testy." if rows else
                    "Ke každému sportu přidáte testy – tím vznikne jeho baterie."),
                   rows=no_battery, url=(reverse("sport_list") + f"#zamereni-{_code(no_battery)}"
                                         if no_battery else reverse("sport_list") + "#sporty"),
                   button="Přidat testy" if no_battery else "Upravit baterie", user=user,
                   count=len(no_battery) or None),
        _lane_step(3, "Nároky sportu", bool(rows) and not no_demands,
                   (f"Bez schválených nároků: {where(no_demands)} – zpráva neřekne, co je "
                    "silná stránka a kde rezerva." if no_demands else
                    "Každý sport má schválené nároky." if rows else "Nejdřív zaměření."),
                   rows=no_demands, url=_gap_url(no_demands, ("Nároky", "Bez nároků"),
                                                 reverse("sport_demands")),
                   button="Nároky sportu", user=user, count=len(no_demands) or None),
        _lane_step(4, "Postavení", bool(measured) and not no_position,
                   (f"Chybí norma nebo cílové pásmo: {where(no_position, 'position')} – "
                    "zpráva neřekne, jestli je hodnota hodně, nebo málo." if no_position else
                    "U všech ukazatelů sportů zpráva posoudí postavení." if measured else
                    first),
                   rows=no_position, url=chain_url(no_position),
                   button=chain_button or "Normy", user=user, count=len(no_position) or None),
        _lane_step(5, "MDC pro sport", bool(measured) and not no_change,
                   (f"Bez MDC: {where(no_change, 'change')}. Obecnou MDC doplní metodik "
                    "testu; když se pro sport liší, zapíšete ji pro sport." if no_change else
                    "U všech ukazatelů sportů zpráva pozná skutečnou změnu." if measured else
                    first),
                   rows=no_change, url=chain_url(no_change, reverse("mdc_settings")),
                   button=chain_button or "MDC", user=user, optional=True,
                   count=len(no_change) or None),
        _lane_step(6, "Pravidla a poznatky", bool(measured) and not rules_insights,
                   (f"Co dořešit: {where(rules_insights)} – pravidla, která nesednou, návrhy "
                    "ke schválení nebo poznatky pro schopnosti." if rules_insights else
                    "Pravidla sedí a poznatky mají všechny schopnosti." if measured else
                    first),
                   rows=rules_insights, url=chain_url(rules_insights,
                                                      reverse("rules_settings")),
                   button=chain_button or "Pravidla", user=user, optional=True,
                   count=len(rules_insights) or None),
    ]
    hidden = {"Nároky sportu": not on["naroky"], "MDC pro sport": not on["mdc"]}
    return _numbered([s for s in lane if not hidden.get(s["title"])])


def _numbered(steps: list[dict]) -> list[dict]:
    """Kroky po vypnutí části (Co aplikace ukazuje) číslované znovu od 1."""
    for number, item in enumerate(steps, start=1):
        item["n"] = number
    return steps


def _count(n: int, one: str, few: str, many: str) -> str:
    from apps.reports.narrative import plural

    return f"{n} {plural(n, one, few, many)}"


def _code(rows) -> str:
    from apps.subjects.models import Sport

    sport = Sport.objects.filter(pk=rows[0].key).first() if rows else None
    return sport.code if sport is not None else ""
