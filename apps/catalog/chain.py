"""
Hodnocení sportu – jak spolu souvisí nastavení metodiky pro jeden sport
(Metodika testování → Další nastavení → Hodnocení sportu, docs/hodnoceni-sportu.md).

Zpráva o naměřené hodnotě odpovídá na pět otázek; na každou jedna část metodiky:

1. **Nároky sportu** – záleží na tom v tomto sportu? (schopnost, důležitost, ukazatele)
2. **Postavení** – je to hodně, nebo málo? V pořadí rozhodování (docs/postaveni.md):
   vlastní data (klienti pracoviště ve stejné skupině), pak norma, která na klienta
   sedí, a nakonec cílové pásmo z nároků (hranice metodika).
3. **Změna** – je skutečná? MDC; prakticky významná: SWC.
4. **Pravidla** – má zpráva na něco upozornit? Nález a doporučení u hranice.
5. **Poznatky** – proč a co s tím? Věta pro klienta a trenéra.

Části na sobě závisejí: pravidlo na změnu bez MDC nesedne, pravidlo na z-skóre bez
normy s průměrem a SD také ne, ukazatel bez vlastních dat, normy i pásma skončí
„nelze posoudit“.

**Genetika** je kontext: nemění normy, MDC ani postavení. Se schopností ji spojují
společné ukazatele genetické oblasti (genetics.Domain.metrics) – nic se nevyplňuje
navíc. Souvislost je pravidlo s genotypem, které schválili garanti dotčených oblastí.
Sloupec vidí jen účet s přístupem ke genetice.

Výpočet čte jen katalog (a na vnitřním vchodu souhrn interních referencí) – nic
o jednotlivých klientech.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from urllib.parse import urlencode

from django.db.models import Q
from django.urls import reverse

from apps.core import modules

from . import thresholds
from .models import (
    ChangeThreshold,
    MetricDef,
    Norm,
    ProtocolMetric,
    ReviewStatus,
    SportDemand,
    TestBattery,
)

OK, PROPOSED, PARTIAL, MISSING, OPTIONAL, NONE = (
    "ok", "navrh", "castecne", "chybi", "volitelne", "")

STATE_LABELS = {OK: "platí", PROPOSED: "návrh čeká", PARTIAL: "jen zčásti", MISSING: "chybí",
                OPTIONAL: "žádné", NONE: "–"}

# Pevné pořadí vyplňování – každý krok stojí na předchozím.
ORDER = (
    ("naroky", "Nároky sportu", "co ve sportu rozhoduje"),
    ("postaveni", "Postavení", "je hodnota hodně, nebo málo"),
    ("zmena", "Změna", "je změna skutečná"),
    ("pravidla", "Pravidla", "na co má zpráva upozornit"),
    ("poznatky", "Poznatky", "proč a co s tím"),
)

IMPACT = {
    "postaveni": "Zpráva neřekne, jestli je hodnota hodně, nebo málo – schopnost bude "
                 "„nelze posoudit“.",
    "postaveni_cast": "U ostatních klientů sportu zpráva postavení neposoudí.",
    "zmena": "Zpráva neřekne, jestli je změna skutečná, nebo jen chyba měření.",
    "swc": "Zpráva nepozná, jestli je změna prakticky významná.",
    "pravidla": "U ukazatele zpráva neupozorní na žádnou hranici – nevadí, když ji "
                "literatura neuvádí.",
    "poznatky": "U rezervy zpráva nenabídne směr tréninku z literatury.",
    "bez_naroku": "Ukazatel se neobjeví v části Co to znamená pro váš sport – přiřaďte ho "
                  "ke schopnosti v Nárocích sportu.",
}


@dataclass
class Cell:
    state: str
    text: str
    detail: str = ""
    impact: str = ""              # co to udělá se zprávou (u chybějící nebo částečné buňky)
    url: str = ""
    warnings: list = field(default_factory=list)
    fill: str = ""                # co může doplnit AI z literatury: nor | mdc | pravidla | poznatky

    @property
    def label(self) -> str:
        return STATE_LABELS.get(self.state, self.state)


def _groups(count: int) -> str:
    from apps.reports.narrative import plural

    return f"{count} {plural(count, 'skupina', 'skupiny', 'skupin')}"


def link(name: str, *args, sport=None, anchor: str = "", **params) -> str:
    """Adresa stránky metodiky pro sport, s cestou zpět na Hodnocení sportu."""
    query = {"pro": sport.pk} if sport is not None else {}
    query.update({k: v for k, v in params.items() if v not in (None, "")})
    query["zpet"] = "hodnoceni"
    return reverse(name, args=args) + "?" + urlencode(query) + (f"#{anchor}" if anchor else "")


# --- pokrytí skupiny (normy, MDC a SWC) ---------------------------------------------------------

def _limited(record) -> bool:
    """Platí jen pro část klientů (pohlaví, věk, úroveň)? Strana, režim a test ne."""
    return bool(record.sex or record.age_min or record.age_max or record.level)


def coverage(records, sport) -> tuple[str, object | None]:
    """
    Jak platné záznamy pokrývají klienty sportu: ("sport" | "obecna" | "cast" | "",
    záznam). Záznam pro sport má přednost před obecným; omezený na pohlaví, věk nebo
    úroveň pokrývá jen část.
    """
    mine = [r for r in records if r.sport_id in (None, sport.pk)]
    for wanted, kind in ((sport.pk, "sport"), (None, "obecna")):
        whole = [r for r in mine if r.sport_id == wanted and not _limited(r)]
        if whole:
            return kind, whole[0]
    partial = [r for r in mine if _limited(r)]
    return ("cast", partial[0]) if partial else ("", None)


def _by_metric(queryset) -> dict:
    out = defaultdict(list)
    for record in queryset:
        out[record.metric_id].append(record)
    return out


# --- výpočet -------------------------------------------------------------------------------------

def sport_metrics(sport) -> list[MetricDef]:
    """Klíčové ukazatele testů z balíčků pro sport (ty jdou do zprávy), v pořadí balíčku."""
    batteries = TestBattery.objects.filter(sport=sport).prefetch_related("items__protocol")
    protocol_ids = []
    for battery in batteries:
        for item in battery.items.all():
            if item.protocol_id not in protocol_ids:
                protocol_ids.append(item.protocol_id)
    rows = (ProtocolMetric.objects.filter(protocol_id__in=protocol_ids, is_primary=True)
            .select_related("metric"))
    order = {pk: i for i, pk in enumerate(protocol_ids)}
    seen, out = set(), []
    for pm in sorted(rows, key=lambda r: (order.get(r.protocol_id, 999), r.pk)):
        if pm.metric_id not in seen and pm.metric.is_active:
            seen.add(pm.metric_id)
            out.append(pm.metric)
    return out


def build(sport, user, *, outer: bool = False) -> dict:
    """Řetěz hodnocení pro sport: schopnosti s ukazateli, souhrn, další krok."""
    demands = list(SportDemand.objects.filter(sport=sport)
                   .exclude(status=SportDemand.Status.RETIRED)
                   .select_related("ability")
                   .prefetch_related("indicators__metric")
                   .order_by("-importance", "ability__order", "ability__name"))
    battery = sport_metrics(sport)
    indicator_metrics = {i.metric_id: i.metric for d in demands for i in d.indicators.all()}
    metrics = {m.pk: m for m in battery} | indicator_metrics
    ids = list(metrics)

    context = _Context(sport, user, ids, outer=outer)
    abilities = []
    for demand in demands:
        rows = [context.row(i.metric, i) for i in demand.indicators.all()]
        abilities.append({
            "demand": demand, "rows": rows,
            "insights": context.insights(demand),
            "genetics": context.genetics(demand, rows) if context.genetics_visible else None,
        })
    covered = set(indicator_metrics)
    others = [context.row(m, None) for m in battery if m.pk not in covered]

    rows = [r for a in abilities for r in a["rows"]] + others
    summary = _summary(sport, demands, abilities, rows, context)
    return {
        "sport": sport, "abilities": abilities, "others": others, "rows": rows,
        "summary": summary, "next": _next_step(sport, demands, abilities, others, context),
        "pending": context.pending(), "genetics_visible": context.genetics_visible,
        "order": ORDER, "has_battery": bool(battery),
        "demands_url": link("sport_demands", sport=sport),
    }


class _Context:
    """Data katalogu pro ukazatele sportu – načtená najednou, ne po řádcích."""

    def __init__(self, sport, user, metric_ids, *, outer=False):
        from apps.core import access
        from apps.rules.models import Rule

        self.sport, self.user = sport, user
        live = [ReviewStatus.ACTIVE, ReviewStatus.PROPOSED]
        mine = Q(sport__isnull=True) | Q(sport=sport)
        self.norms = _by_metric(Norm.objects.filter(metric_id__in=metric_ids, status__in=live)
                                .filter(mine).select_related("sport"))
        self.thresholds = _by_metric(ChangeThreshold.objects.filter(
            metric_id__in=metric_ids, status__in=live).filter(mine).select_related("sport"))
        codes = dict(MetricDef.objects.filter(pk__in=metric_ids).values_list("code", "pk"))
        self.rules_by_metric = defaultdict(list)
        self.genetic_rules = []
        org = user.organization
        rules = (Rule.objects.filter(Q(organization__isnull=True) | Q(organization=org))
                 .filter(Q(applies_to_sport__isnull=True) | Q(applies_to_sport=sport))
                 .filter(status__in=live).select_related("applies_to_sport"))
        from apps.rules import souvislosti

        for rule in rules:
            leaves = souvislosti.parts(rule.condition)
            touched = set()
            for leaf in leaves:
                for kind in ("metric", "asymmetry", "change", "z"):
                    code = leaf.get(kind)
                    if code in codes:
                        touched.add((codes[code], kind))
                    elif kind == "asymmetry" and code == "*":
                        touched.update((pk, kind) for pk in metric_ids)
            if souvislosti.uses_genetics(rule.condition):
                self.genetic_rules.append((rule, {pk for pk, _ in touched}))
                continue
            for pk, kind in touched:
                self.rules_by_metric[pk].append((rule, kind))
        self.reference = self._reference(metric_ids) if not outer else {}
        self.genetics_visible = access.can(user, "genetics")

    def _reference(self, metric_ids) -> dict:
        """Kolik použitelných skupin interní reference má ukazatel ve sportu (vnitřní vchod)."""
        from apps.analytics.reference import ReferenceIndex

        try:
            rows = ReferenceIndex(self.user.organization).overview(sport_ids=[self.sport.pk])
        except Exception:        # interní reference je jen doplněk – přehled bez ní funguje
            return {}
        out = defaultdict(int)
        for row in rows:
            if row["ok"] and row["metric"].pk in metric_ids:
                out[row["metric"].pk] += 1
        return out

    # --- buňky ukazatele ---

    def row(self, metric, indicator) -> dict:
        position = self.position(metric, indicator)
        change = self.change(metric)
        return {"metric": metric, "indicator": indicator, "position": position,
                "change": change, "rules": self.rules(metric, change, position)}

    def position(self, metric, indicator) -> Cell:
        """
        Postavení v pořadí rozhodování: vlastní data → norma → cílové pásmo. Hlavní text je
        první opora, která platí; „jinak …“ říká, na co se padá u klienta, na kterého
        první opora nesedí (skupina pracoviště nebo norma jen pro část klientů).
        """
        sport = self.sport
        url = link("norm_metric", metric.pk, sport=sport)
        records = self.norms.get(metric.pk, [])
        active = [n for n in records if n.status == ReviewStatus.ACTIVE]
        proposed = [n for n in records if n.status == ReviewStatus.PROPOSED]
        kind, norm = coverage(active, sport)
        groups = self.reference.get(metric.pk, 0)
        target = indicator is not None and indicator.has_target
        bases = []          # (text, detail, url, platí pro všechny klienty sportu?)
        if groups:
            bases.append((f"vlastní data ({_groups(groups)} klientů pracoviště)",
                          "srovnání s klienty pracoviště ve stejné skupině",
                          link("reference_settings", sport=sport), False))
        if kind in ("sport", "obecna"):
            bases.append((f"norma pro {sport.name}" if kind == "sport" else "obecná norma",
                          norm.short_source, url, True))
        elif kind == "cast":
            bases.append((f"norma jen pro: {norm.scope_label}", "", url, False))
        if target:
            bases.append((f"cílové pásmo {indicator.target_label}", indicator.target_source,
                          link("sport_demands", sport=sport,
                               anchor=f"narok-{indicator.demand_id}"), True))
        if not bases:
            if proposed:
                return Cell(PROPOSED, f"návrhy normy ke schválení: {len(proposed)}", url=url,
                            impact=IMPACT["postaveni"])
            return Cell(MISSING, "vlastní data, norma ani cílové pásmo",
                        impact=IMPACT["postaveni"], url=url, fill="nor")
        text, detail, first_url, _ = bases[0]
        later = [b[0] for b in bases[1:]]
        if later:
            detail = "jinak " + ", pak ".join(later) + (f" · {detail}" if detail else "")
        if any(b[3] for b in bases):
            return Cell(OK, text, detail=detail, url=first_url)
        waiting = f"návrhy normy ke schválení: {len(proposed)}" if proposed else ""
        return Cell(PARTIAL, text, detail=" · ".join(x for x in (detail, waiting) if x),
                    impact=IMPACT["postaveni_cast"], url=url, fill="" if proposed else "nor")

    def change(self, metric) -> Cell:
        sport = self.sport
        if not modules.mdc_applies(metric, sport.pk):
            return Cell(NONE, "zpráva napíše jen, o kolik")
        url = link("mdc_metric", metric.pk, sport=sport)
        records = self.thresholds.get(metric.pk, [])
        unit = "" if metric.unit in ("", "-") else f" {metric.unit}"

        def pick(kind):
            # Obecnou hodnotu čte zpráva z ukazatele (thresholds.general): při schválení se
            # tam zrcadlí a starší hodnoty (administrace, katalog) jsou jen tam.
            active = [r for r in records if r.kind == kind and r.status == ReviewStatus.ACTIVE
                      and not r.is_general]
            found, record = coverage(active, sport)
            if found == "sport":
                return found, record
            general = thresholds.general(metric, kind)
            if general is not None:
                return "obecna", general
            return found, record

        mdc_kind, mdc = pick(ChangeThreshold.Kind.MDC)
        swc_kind, swc = pick(ChangeThreshold.Kind.SWC)
        proposed = [r for r in records if r.status == ReviewStatus.PROPOSED]
        if mdc_kind in ("sport", "obecna"):
            text = f"MDC {_cz(mdc.value, metric)}{unit}"
            if swc_kind in ("sport", "obecna"):
                return Cell(OK, f"{text} · SWC {_cz(swc.value, metric, extra=1)}{unit}",
                            detail="pro " + sport.name if mdc_kind == "sport" else "obecná",
                            url=url)
            return Cell(OK, text, detail="SWC chybí – " + IMPACT["swc"][0].lower()
                        + IMPACT["swc"][1:], url=url)
        if mdc_kind == "cast":
            return Cell(PARTIAL, f"MDC jen pro: {mdc.scope_label}", impact=IMPACT["zmena"],
                        url=url, fill="" if proposed else "mdc")
        if proposed:
            return Cell(PROPOSED, f"návrhy MDC/SWC ke schválení: {len(proposed)}",
                        impact=IMPACT["zmena"], url=url)
        return Cell(MISSING, "MDC", impact=IMPACT["zmena"], url=url, fill="mdc")

    def rules(self, metric, change: Cell, position: Cell) -> Cell:
        found = self.rules_by_metric.get(metric.pk, [])
        active = {r.pk: (r, k) for r, k in found if r.status == ReviewStatus.ACTIVE}
        proposed = {r.pk for r, _ in found if r.status == ReviewStatus.PROPOSED}
        url = link("rules_settings", sport=self.sport)
        warnings = []
        norm_sd = any(n.has_sd for n in self.norms.get(metric.pk, [])
                      if n.status == ReviewStatus.ACTIVE)
        for rule, kind in active.values():
            if kind == "change" and change.state not in (OK, NONE):
                warnings.append(f"Pravidlo „{rule.name}“ na změnu nesedne – chybí MDC.")
            if kind == "z" and not norm_sd:
                warnings.append(f"Pravidlo „{rule.name}“ na z-skóre nesedne – chybí norma "
                                "s průměrem a SD.")
        if active:
            text = f"platná: {len(active)}" + (f", návrhy: {len(proposed)}" if proposed else "")
            names = ", ".join(sorted(r.name for r, _ in active.values()))
            return Cell(OK, text, detail=names, url=url, warnings=warnings)
        if proposed:
            return Cell(PROPOSED, f"návrhy ke schválení: {len(proposed)}", url=url)
        return Cell(OPTIONAL, "žádné", impact=IMPACT["pravidla"], url=url, fill="pravidla")

    # --- buňky schopnosti ---

    def insights(self, demand) -> Cell:
        from apps.evidence.models import Insight

        rows = Insight.objects.filter(ability=demand.ability).filter(
            Q(sport__isnull=True) | Q(sport=self.sport))
        approved = rows.filter(status=Insight.Status.APPROVED).count()
        proposed = rows.filter(status=Insight.Status.PROPOSED).count()
        url = reverse("insight_list") + "?" + urlencode({"sport": self.sport.pk, "stav": "vse",
                                                         "zpet": "hodnoceni"})
        if approved:
            return Cell(OK, f"{approved} schválené" + (f", {proposed} návrh" if proposed else ""),
                        url=url)
        if proposed:
            return Cell(PROPOSED, f"{proposed} návrh čeká na schválení", url=url,
                        impact=IMPACT["poznatky"])
        return Cell(MISSING, "žádný poznatek", impact=IMPACT["poznatky"], url=url,
                    fill="poznatky")

    def genetics(self, demand, rows) -> Cell:
        """Genetické oblasti se společnými ukazateli, geny, o kterých zpráva mluví, a souvislosti."""
        from apps.genetics import answers as gene_answers
        from apps.genetics.models import Domain, GeneVariant
        from apps.rules import souvislosti

        metric_ids = {r["metric"].pk for r in rows}
        org = self.user.organization
        domains = list(Domain.objects.filter(is_active=True, metrics__in=metric_ids)
                       .filter(Q(organization__isnull=True) | Q(organization=org)).distinct())
        if not domains:
            return Cell(NONE, "bez genetické oblasti")
        names = ", ".join(d.name for d in domains)
        cards = []
        for variant in GeneVariant.objects.filter(domain__in=domains, is_active=True):
            card = variant.current_card()
            if gene_answers.MEANS in gene_answers.valid(card):
                cards.append((variant, card))
        links = [(r, ids) for r, ids in self.genetic_rules if ids & metric_ids]
        approved_links = [r for r, _ in links if r.status == ReviewStatus.ACTIVE
                          and not souvislosti.missing_approvals(r)]
        waiting = [r for r, _ in links if r not in approved_links]
        url = reverse("rules_settings") + "?druh=genetika"
        warnings = []
        domain_metrics = {m.pk for d in domains for m in d.metrics.all()}
        for row in rows:
            if row["metric"].pk not in domain_metrics:
                continue
            if row["position"].state not in (OK,):
                warnings.append(f"Genetická zpráva u oblasti neřekne, kde klient stojí "
                                f"v ukazateli {row['metric'].name} – chybí norma.")
            if row["change"].state not in (OK, NONE):
                warnings.append(f"Genetická zpráva u oblasti neřekne, zda je změna "
                                f"{row['metric'].name} skutečná – chybí MDC.")
        genes = ", ".join(sorted({v.topic for v, _ in cards}))
        if approved_links:
            return Cell(OK, f"{names}: souvislost platí ({len(approved_links)})",
                        detail=f"zpráva mluví o genech: {genes}" if genes else "", url=url,
                        warnings=warnings)
        if waiting:
            return Cell(PROPOSED, f"{names}: souvislost čeká na schválení", url=url,
                        detail=f"zpráva mluví o genech: {genes}" if genes else "",
                        warnings=warnings)
        if cards:
            return Cell(PARTIAL, f"{names}: zpráva mluví o genech {genes}",
                        detail="souvislost (pravidlo s genotypem) zatím není – zapíše ji "
                               "metodik a schválí garant oblasti",
                        url=reverse("genetics_gene", args=[cards[0][0].pk]), warnings=warnings)
        return Cell(MISSING, f"{names}: garant zatím nepotvrdil texty žádného genu",
                    url=reverse("genetics_genes"), warnings=warnings)

    def pending(self) -> dict:
        """Návrhy, které čekají na schválení – kolik a kde."""
        norms = sum(1 for rs in self.norms.values() for r in rs
                    if r.status == ReviewStatus.PROPOSED)
        thresholds = sum(1 for rs in self.thresholds.values() for r in rs
                         if r.status == ReviewStatus.PROPOSED)
        rules = len({r.pk for rs in self.rules_by_metric.values() for r, _ in rs
                     if r.status == ReviewStatus.PROPOSED})
        return {"normy": norms, "mdc": thresholds, "pravidla": rules}


def _cz(value, metric, extra: int = 0) -> str:
    return f"{value:.{metric.decimals + extra}f}".replace(".", ",")


# --- souhrn a další krok -------------------------------------------------------------------------

def _summary(sport, demands, abilities, rows, context) -> dict:
    total = len(rows)
    active_demands = [d for d in demands if d.status == SportDemand.Status.ACTIVE]
    with_insights = sum(1 for a in abilities if a["insights"].state == OK)
    rules = {r.pk for rs in context.rules_by_metric.values() for r, _ in rs
             if r.status == ReviewStatus.ACTIVE}
    return {
        "metrics": total,
        "position": sum(1 for r in rows if r["position"].state == OK),
        "change": sum(1 for r in rows if r["change"].state == OK),
        "change_asked": sum(1 for r in rows if r["change"].state != NONE),
        "rules": len(rules),
        "demands": len(active_demands), "demands_proposed": len(demands) - len(active_demands),
        "abilities_with_insights": with_insights, "abilities": len(abilities),
        "warnings": sum(len(r["rules"].warnings) for r in rows),
    }


def _next_step(sport, demands, abilities, others, context) -> dict:
    """První, co chybí – v pevném pořadí nároky → postavení → změna → pravidla → poznatky."""
    if not any(d.status == SportDemand.Status.ACTIVE for d in demands):
        text = (f"Schvalte nároky sportu – návrhy čekají ({len(demands)})." if demands else
                f"Začněte nároky sportu: které schopnosti jsou pro {sport.phrase} důležité "
                "a čím se měří.")
        return {"step": "naroky", "text": text, "url": link("sport_demands", sport=sport)}
    ordered = [(a["demand"], r) for a in abilities for r in a["rows"]] + \
              [(None, r) for r in others]
    for step, key, verb in (("postaveni", "position",
                             "postavení (vlastní data, normu nebo cílové pásmo)"),
                            ("zmena", "change", "MDC")):
        for demand, row in ordered:
            cell = row[key]
            if cell.state in (MISSING, PARTIAL, PROPOSED):
                where = f" ({demand.ability.name}, {demand.get_importance_display()})" \
                    if demand else ""
                action = "Schvalte návrh" if cell.state == PROPOSED else "Doplňte"
                what = "" if cell.state == PROPOSED else f" {verb}"
                return {"step": step, "url": cell.url,
                        "text": f"{action}{what} u ukazatele {row['metric'].name}{where}."}
    for _demand, row in ordered:
        if row["rules"].warnings:
            return {"step": "pravidla", "text": row["rules"].warnings[0],
                    "url": row["rules"].url}
    key_rows = [r for a in abilities if a["demand"].importance == SportDemand.Importance.KEY
                for r in a["rows"]]
    if key_rows and all(r["rules"].state == OPTIONAL for r in key_rows):
        return {"step": "pravidla", "url": link("rules_settings", sport=sport),
                "text": "U rozhodujících schopností zatím není žádné pravidlo – zkuste "
                        "Doplnit návrhy z knihovny (pravidla z článků s hranicemi)."}
    for ability in abilities:
        if ability["demand"].importance >= SportDemand.Importance.IMPORTANT and \
                ability["insights"].state != OK:
            return {"step": "poznatky", "url": ability["insights"].url,
                    "text": f"Poznatky pro schopnost {ability['demand'].ability.name}: proč na "
                            "ní záleží a co pomáhá v tréninku."}
    return {"step": "", "url": "", "text": f"Hodnocení pro {sport.phrase} je úplné – zpráva "
                                           "má, o co se opřít."}
