"""
Kdy je změna skutečná: chyba měření (MDC) a důležitá změna (SWC) jednoho ukazatele, pro
všechny a pro skupiny klientů.

U výsledku otázka Je změna skutečná? → Podrobnosti a historie. Na jedné stránce:

- co platí: řádek pro každou skupinu (sport či zaměření, pohlaví, věk, úroveň, strana, test)
  s pruhem, odkud je změna skutečná; po rozkliknutí zdroj, kdo rozhodl, změna a zrušení;
- návrhy kolegů a AI z literatury, jen když nějaké čekají;
- přidání: zapsat, najít v článcích, spočítat z našich měření, převzít SWC ze srovnávacích
  hodnot (0,2 × SD) – sbalené;
- historie (nahrazené, vyřazené a odmítnuté hodnoty i s odůvodněním).

``?pro=<sport>`` = odkud se přišlo: jeho řádky jsou první a formulář ho má předvybraný. Metodik
s výběrem sportů pracuje vždy pro svůj sport.

Rozhoduje vždy ten, kdo za oblast odpovídá: o hodnotě pro sport metodik toho
sportu (jako u norem), o obecné hodnotě správce nebo metodik odpovědný za produkt. Navrhnout smí každý s nastavením testů nebo sportů.
Pravidla jsou v apps.catalog.thresholds.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.core import access, modules
from apps.core.audit import record as audit
from apps.core.models import AuditLog
from apps.measurements.models import Measurement, Mode, Side
from apps.subjects.models import Subject

from . import thresholds
from .models import ChangeThreshold, MetricDef, Norm, Protocol
from .result_setup import _unit

Kind = ChangeThreshold.Kind
Status = ChangeThreshold.Status
Source = ChangeThreshold.SourceKind
SIDES = [(Side.LEFT, "levá"), (Side.RIGHT, "pravá"), (Side.BILATERAL, "oboustranně")]
MODES = [(value, label.lower()) for value, label in Mode.choices if value]


def qualifier_options(metric) -> dict:
    """
    Režim a rychlost ve formuláři skupiny – jen u ukazatelů, které se v nich měří
    (izokinetika); nabídnou se naměřené rychlosti.
    """
    from apps.core import entrance

    if entrance.is_outer():
        # Vnější vchod naměřené hodnoty nevidí – nabídne režimy a rychlosti z definic testů.
        from .models import ProtocolMetric

        declared = list(ProtocolMetric.objects.filter(metric=metric).values_list("modes", "speeds"))
        speeds = sorted({float(s) for _, values in declared for s in (values or [])
                         if isinstance(s, (int, float))})
        has_mode = any(modes for modes, _ in declared)
        return {"modes": MODES, "speeds": speeds, "show_mode_speed": bool(speeds or has_mode)}
    measured = Measurement.objects.filter(metric=metric)
    speeds = sorted({s for s in measured.exclude(speed=None)
                     .values_list("speed", flat=True).distinct()[:30]})
    has_mode = measured.exclude(mode="").exists()
    return {"modes": MODES, "speeds": speeds, "show_mode_speed": bool(speeds or has_mode)}


def _number(text):
    text = (text or "").strip().replace(",", ".").replace(" ", "")
    return float(text) if text else None


def _whole(text, low=0, high=120):
    value = _number(text)
    if value is None:
        return None
    value = int(round(value))
    if not low <= value <= high:
        raise ValueError
    return value


def _metric(request, pk):
    return get_object_or_404(
        MetricDef.objects.filter(Q(organization__isnull=True)
                                 | Q(organization=request.user.organization)), pk=pk)


def _url(metric, anchor="", sport=None) -> str:
    query = f"?pro={sport.pk}" if sport is not None else ""
    return reverse("mdc_metric", args=[metric.pk]) + query + (f"#{anchor}" if anchor else "")


def _sports(user):
    """Sporty, pro které účet pracuje a které smí ve formulářích vybrat."""
    return thresholds.user_sports(user)


def context_for(request, *, general: bool = False, part: str = "") -> dict:
    """
    Pro koho se v MDC pracuje: sport (metodik s výběrem sportů vždy svůj sport),
    nebo obecné hodnoty (None) – správce a metodik produktu, dokud sport nevybere.
    ``general`` = stránka s obecnými hodnotami (MDC, normy); jinde se vybírá jen ze sportů.
    ``part`` = část aplikace (apps/core/modules.py): jen sporty, u kterých se používá.
    """
    sports = list(_sports(request.user))
    everyone = len(sports)
    if part:
        sports = [s for s in sports if modules.used(part, s, request.user.organization)]
    restricted = (thresholds.only_sports(request.user) if general
                  else thresholds.restricted_to_sports(request.user))
    wanted = (request.POST.get("pro") if request.method == "POST" else None) \
        or request.GET.get("pro") or ""
    sport = next((s for s in sports if str(s.pk) == wanted), None)
    if sport is None and restricted and sports:
        sport = sports[0]
    return {"sport": sport, "sports": sports, "restricted": restricted,
            "unused": len(sports) < everyone}


def sport_value(metric, kind, sport):
    """Hodnota přímo pro sport (bez dalšího upřesnění), nebo None."""
    if sport is None:
        return None
    for record in ChangeThreshold.objects.filter(metric=metric, kind=kind, sport=sport,
                                                 status=Status.ACTIVE):
        if record.specificity == 1:
            return record
    return None


def deciders(user, metric, sport) -> list[str]:
    """Kdo o hodnotě rozhoduje – jména pro stránku."""
    responsibility = access.Responsibility(user.organization)
    if sport is not None:
        return responsibility.for_sport(sport.pk)
    return responsibility.for_products(product_codes(metric))


def product_codes(metric) -> list[str]:
    """Kódy produktů, ve kterých je test, který ukazatel měří."""
    from .membership import products_by_metric

    return [k.code for k in products_by_metric([metric.pk]).get(metric.pk, [])]


def products_label(metric) -> str:
    """„Zátěžový test, Diagnostika síly“ – produkty s testem, který ukazatel měří."""
    from .membership import products_by_metric

    names = [k.name for k in products_by_metric([metric.pk]).get(metric.pk, [])]
    return ", ".join(names) if names else "žádný (test mimo produkty)"


def _protocols(metric):
    return Protocol.objects.filter(protocol_metrics__metric=metric).distinct().order_by("name")


def _articles(metric):
    from apps.evidence.models import Article

    return (Article.objects.filter(Q(metrics=metric) | Q(protocols__protocol_metrics__metric=metric))
            .exclude(status=Article.Status.REJECTED).distinct().order_by("-year", "title"))


# --- formulář hodnoty ------------------------------------------------------------------------

class ScopeError(ValueError):
    """Skupina, kterou účet nesmí zvolit – zpráva pro uživatele."""


def read_scope(post, user, metric) -> dict:
    """Pro koho hodnota platí – z formuláře, jen povolené volby."""
    scope = {"sport": None, "sex": "", "age_min": None, "age_max": None, "level": "",
             "side": "", "mode": "", "speed": None, "protocol": None}
    if sport := post.get("sport"):
        scope["sport"] = _sports(user).filter(pk=sport).first() if sport.isdigit() else None
        if scope["sport"] is None:
            raise ScopeError("Vyberte sport ze svého rozsahu.")
    # bez sportu = obecná hodnota; metodik s výběrem sportů ji jen navrhne (may_decide)
    if post.get("sex") in ("F", "M"):
        scope["sex"] = post["sex"]
    scope["age_min"] = _whole(post.get("age_min"))
    scope["age_max"] = _whole(post.get("age_max"))
    if scope["age_min"] and scope["age_max"] and scope["age_min"] > scope["age_max"]:
        scope["age_min"], scope["age_max"] = scope["age_max"], scope["age_min"]
    if post.get("level") in Subject.Level.values:
        scope["level"] = post["level"]
    if post.get("side") in dict(SIDES):
        scope["side"] = post["side"]
    if post.get("mode") in dict(MODES):
        scope["mode"] = post["mode"]
    speed = _number(post.get("speed"))
    if speed is not None and speed > 0:
        scope["speed"] = speed
    if protocol := post.get("protocol"):
        scope["protocol"] = (_protocols(metric).filter(pk=protocol).first()
                             if protocol.isdigit() else None)
    return scope


def _read_value(post, user, metric) -> tuple[str, dict]:
    """(druh, pole záznamu) z formuláře „Přidat hodnotu“; ValueError s textem pro uživatele."""
    kind = post.get("kind") if post.get("kind") in Kind.values else Kind.MDC
    try:
        value = _number(post.get("value"))
        typical_error = _number(post.get("typical_error")) if kind == Kind.MDC else None
        sample = _whole(post.get("sample_size"), 1, 100000)
        scope = read_scope(post, user, metric)
    except ScopeError:
        raise
    except ValueError as exc:
        raise ValueError("Hodnota, typická chyba, věk, rychlost a velikost vzorku musí být čísla.") from exc
    if value is None or value <= 0:
        raise ValueError(f"Napište {Kind(kind).label} jako kladné číslo v jednotkách ukazatele.")
    source_kind = post.get("source_kind") if post.get("source_kind") in Source.values else ""
    if not source_kind or source_kind == Source.EARLIER:
        raise ValueError("Vyberte, odkud hodnota je (druh zdroje).")
    article = None
    if article_id := post.get("article"):
        article = _articles(metric).filter(pk=article_id).first() if article_id.isdigit() else None
    citation = post.get("citation", "").strip()[:500]
    if not citation and article is not None:
        citation = str(article)[:500]
    if source_kind in (Source.LITERATURE, Source.OWN_STUDY) and not citation:
        raise ValueError("U literatury a vlastní studie napište zdroj (citace, nebo kdy a kolik osob).")
    level = int(post.get("mdc_level")) if post.get("mdc_level") in ("90", "95") else None
    fields = {**scope, "value": value, "typical_error": typical_error,
              "mdc_level": level if kind == Kind.MDC else None,
              "swc_method": (post.get("swc_method") if kind == Kind.SWC and post.get("swc_method")
                             in ChangeThreshold.SwcMethod.values else ""),
              "source_kind": source_kind, "article": article, "citation": citation,
              "doi": post.get("doi", "").strip()[:120] or (article.doi if article else ""),
              "sample_size": sample, "detail": post.get("detail", "").strip()[:2000]}
    return kind, fields


# --- návrhy SWC z norem ------------------------------------------------------------------

def norm_suggestions(metric) -> list[dict]:
    """
    SWC = 0,2 × SD mezi klienty z norem ukazatele (každá norma = populace se
    zdrojem). Nabízí se, dokud pro tutéž skupinu neplatí hodnota z téže normy.
    """
    active = list(ChangeThreshold.objects.filter(metric=metric, kind=Kind.SWC,
                                                 status=Status.ACTIVE))
    rejected = set(ChangeThreshold.objects.filter(metric=metric, kind=Kind.SWC,
                                                  status=Status.REJECTED)
                   .exclude(norm=None).values_list("norm_id", flat=True))
    out = []
    for norm in (Norm.objects.filter(metric=metric, sd__gt=0, status=Norm.Status.ACTIVE)
                 .select_related("sport", "protocol").order_by("sport__name", "sex", "age_min")):
        if norm.pk in rejected or any(r.norm_id == norm.pk for r in active):
            continue
        value = round(0.2 * norm.sd, metric.decimals + 1)
        record = ChangeThreshold(metric=metric, kind=Kind.SWC, value=value, sport=norm.sport,
                                 sex=norm.sex, age_min=norm.age_min, age_max=norm.age_max,
                                 level=norm.level, side=norm.side if norm.side in dict(SIDES) else "",
                                 mode=norm.mode, speed=norm.speed, protocol=norm.protocol,
                                 source_kind=Source.NORM, norm=norm,
                                 swc_method=ChangeThreshold.SwcMethod.SD,
                                 citation=norm.source_citation[:500], doi=norm.source_doi,
                                 sample_size=norm.sample_size,
                                 detail=f"0,2 × SD normy ({_cz(norm.sd)} {metric.unit})".strip())
        current = thresholds.active_for_scope(metric, Kind.SWC, record.scope_key)
        out.append({"norm": norm, "record": record, "current": current})
    return out


def _cz(value) -> str:
    return f"{value:g}".replace(".", ",")


# --- stránka -----------------------------------------------------------------------------

TITLES = {Kind.MDC: "Skutečná změna", Kind.SWC: "Důležitá změna"}


def _words(metric, value) -> str:
    return _cz(value) + _unit(metric)


def heading(record) -> tuple[str, str]:
    """Skupina do seznamu (MDC i normy): („Tenis“, „dívky · 12–13 let“); celý sport bez druhé části."""
    label = record.scope_label
    if label == record.GENERAL_LABEL:
        return "Všichni", ""
    if not record.sport_id:
        return "Všechny sporty", label
    head, _, more = label.partition(" · ")
    return head, more


def _value_rows(metric, user, active, sport) -> list[dict]:
    """
    Co platí: řádek pro všechny a pro každou skupinu s vlastní hodnotou (vybraný sport první).
    Co skupina vlastní nemá, bere jako ve zprávě z nejkonkrétnější hodnoty, která na ni platí.
    """
    people, codes = access.Responsibility(user.organization), product_codes(metric)
    general = {kind: thresholds.general(metric, kind) for kind in TITLES}

    def value(kind, group) -> dict:
        records = [r for r in active if r.kind == kind]
        record = max((r for r in records if group is not None and not r.is_general
                      and r.covers(group)), key=lambda r: (r.specificity, r.pk), default=None)
        found = general[kind] if record is None else record
        if record is None and found is not None:
            # obecná hodnota změněná mimo tuto stránku (administrace) záznam nemá
            record = next((r for r in records if r.is_general and r.value == found.value), None)
        number = getattr(found, "value", None)
        return {
            "kind": kind, "title": TITLES[kind], "value": number, "record": record,
            "text": "" if number is None else _words(metric, number),
            "source": getattr(found, "source", ""),
            "own": group is None or getattr(record, "scope_key", None) == group.scope_key}

    groups = {r.scope_key: r for r in active if not r.is_general}
    rows = []
    for group in [None, *sorted(groups.values(), key=lambda r: (
            sport is None or r.sport_id != sport.pk, r.sport.name if r.sport_id else "",
            r.specificity, r.age_min or 0, r.pk))]:
        sport_id = getattr(group, "sport_id", None)
        head, more = heading(group) if group else ("Všichni", "")
        rows.append({
            "group": group, "head": head, "more": more,
            "note": "kdo nemá hodnotu své skupiny" if group is None and groups else "",
            "values": [value(kind, group) for kind in TITLES],
            "may_decide": thresholds.may_decide(user, metric, sport_id),
            "who": ", ".join(people.for_sport(sport_id) if sport_id
                             else people.for_products(codes)) or "správce"})
    top = 1.4 * max((v["value"] for r in rows for v in r["values"] if v["value"]), default=1)
    for row in rows:                           # pruhy jsou na společné ose, aby šly porovnat
        mdc, swc = (v["value"] or 0 for v in row["values"])
        if mdc:
            row["sum"] = f"{100 * mdc / top:.1f}"
            row["mala"] = f"{100 * (swc - mdc) / top:.1f}" if swc > mdc else ""
    return rows


def _proposals(metric, user, records) -> list:
    """Čekající návrhy a co by každý nahradil."""
    out = [r for r in records if r.status == Status.PROPOSED]
    for proposal in out:
        same = next((r for r in records if r.status == Status.ACTIVE and r.kind == proposal.kind
                     and r.scope_key == proposal.scope_key), None)
        now = same or (thresholds.general(metric, proposal.kind) if proposal.is_general else None)
        proposal.text = f"{TITLES[proposal.kind]} od {_words(metric, proposal.value)}"
        proposal.ted = _words(metric, now.value) if now is not None else ""
        proposal.may_decide = thresholds.may_decide(user, metric, proposal.sport_id)
    return out


def _history(metric, records) -> list:
    """Co přestalo platit nebo se odmítlo, od nejnovějšího."""
    out = sorted((r for r in records if r.status in (Status.REPLACED, Status.RETIRED,
                                                     Status.REJECTED)),
                 key=lambda r: r.decided_at or r.updated_at, reverse=True)
    for record in out:
        record.co = f"{TITLES[record.kind].lower()} od {_words(metric, record.value)}"
        record.novy = _words(metric, record.replaced_by.value) if record.replaced_by else ""
    return out


def _initial(metric, sport, replace, get, typed) -> dict:
    """Čím je formulář předvyplněný: po chybě tím, co v něm bylo, jinak skupinou."""
    if typed is not None:
        number = typed.get("sport") or ""
        return {**typed.dict(), "sport": int(number) if number.isdigit() else None}
    if replace is not None:
        return {**{name: getattr(replace, name) for name in (
            "kind", "sex", "age_min", "age_max", "level", "side", "mode", "speed")},
            "sport": replace.sport_id, "protocol": replace.protocol_id}
    return {"kind": get.get("druh") if get.get("druh") in Kind.values else Kind.MDC,
            "sport": sport.pk if sport else None}


@login_required
def mdc_metric(request, pk):
    metric = _metric(request, pk)
    context = context_for(request, general=True)
    if request.method == "POST":
        if not thresholds.may_propose(request.user):
            return render(request, "core/odepreno.html",
                          {"duvod": "MDC a SWC navrhuje metodik (nastavení testů nebo sportů) "
                                    "nebo správce." + access.HINT}, status=403)
        return _post(request, metric, context)
    return _page(request, metric, context)


def _page(request, metric, context, typed=None):
    """Stránka; ``typed`` = formulář, který nešel uložit (vyplněné hodnoty v něm zůstanou)."""
    from . import threshold_ai

    user, sport = request.user, context["sport"]
    records = list(ChangeThreshold.objects.filter(metric=metric)
                   .select_related("sport", "protocol", "article", "replaced_by"))
    suggestions = norm_suggestions(metric)
    for item in suggestions:
        item["may_decide"] = thresholds.may_decide(user, metric, item["norm"].sport_id)
    # „Změnit“ u platné hodnoty předvyplní formulář touž skupinou
    wanted = (typed or request.GET).get("nahradit") or ""
    replace = next((r for r in records if str(r.pk) == wanted and r.status == Status.ACTIVE), None)
    rows = _value_rows(metric, user, [r for r in records if r.status == Status.ACTIVE], sport)
    return render(request, "catalog/mdc_metric.html", {
        "metric": metric, "unit": _unit(metric).strip(), **context,
        "may_propose": thresholds.may_propose(user),
        "may_decide_any": any(thresholds.may_decide(user, metric, s)
                              for s in [None, *context["sports"]]),
        "rows": rows, "s_pruhem": any(r.get("sum") for r in rows),
        "s_malou": any(r.get("mala") for r in rows),
        "proposals": _proposals(metric, user, records), "norm_suggestions": suggestions,
        "history": _history(metric, records),
        "replace": replace, "typed": typed is not None,
        "initial": _initial(metric, sport, replace, request.GET, typed),
        "initial_context": {"sport": sport.pk if sport else None},
        "writing": bool(typed or replace or request.GET.get("druh")),
        "allow_general": not context["restricted"], "protocols": _protocols(metric),
        "articles": _articles(metric)[:100], "levels": Subject.Level.choices, "sides": SIDES,
        "qualifiers": qualifier_options(metric),
        "source_kinds": [c for c in Source.choices if c[0] != Source.EARLIER],
        "swc_methods": ChangeThreshold.SwcMethod.choices,
        "ai": threshold_ai.state(metric),
    })


def _not_yours(request, metric, sport, record_sport=None):
    who = (f"o hodnotě pro {record_sport.phrase} rozhoduje jeho metodik" if record_sport is not None
           else "o obecné hodnotě rozhoduje správce nebo metodik odpovědný za "
                "produkt")
    messages.error(request, f"Tady jen navrhujete – {who}.")
    return redirect(_url(metric, "navrhy", sport))


def _post(request, metric, context):
    user, sport = request.user, context["sport"]
    action = request.POST.get("akce", "")
    if action == "pridat":
        return _add(request, metric, context)
    if action == "navrh_ai":
        from . import threshold_ai

        return threshold_ai.start_view(request, metric, sport)
    reason = request.POST.get("reason", "").strip()[:2000]
    if action in ("prijmout_normu", "odmitnout_normu"):
        suggestion = next((s for s in norm_suggestions(metric)
                           if str(s["norm"].pk) == request.POST.get("norma")), None)
        if suggestion is None:
            messages.error(request, "Návrh z normy už neplatí – obnovte stránku.")
            return redirect(_url(metric, "navrhy", sport))
        record = suggestion["record"]
        if not thresholds.may_decide(user, metric, record.sport_id):
            return _not_yours(request, metric, sport, record.sport)
        record.organization = metric.organization
        if action == "prijmout_normu":
            record.proposed_by_name = "z normy"
            return _activate(request, metric, record, reason, sport)
        record.status = Status.PROPOSED
        record.save()
        thresholds.reject(record, user=user, reason=reason)
        messages.info(request, "Návrh SWC z normy odmítnut – znovu se nenabídne.")
        return redirect(_url(metric, "navrhy", sport))
    record = get_object_or_404(ChangeThreshold.objects.select_related("sport"),
                               pk=request.POST.get("zaznam") or 0, metric=metric)
    if not thresholds.may_decide(user, metric, record.sport_id):
        return _not_yours(request, metric, sport, record.sport)
    try:
        if action == "prijmout":
            if record.status != Status.PROPOSED:
                raise thresholds.ThresholdError("Přijmout jde jen návrh.")
            return _activate(request, metric, record, reason, sport)
        if action == "odmitnout":
            thresholds.reject(record, user=user, reason=reason)
            record_audit(request, metric, record, "odmítnut návrh")
            messages.info(request, f"Návrh {record.get_kind_display()} {_cz(record.value)} pro "
                                   f"„{record.scope_label}“ odmítnut.")
            return redirect(_url(metric, "navrhy", sport))
        if action == "vyradit":
            thresholds.retire(record, user=user, reason=reason)
            record_audit(request, metric, record, "vyřazena")
            messages.success(request, f"{record.get_kind_display()} pro „{record.scope_label}“ "
                                      "vyřazena – pro tuto skupinu teď platí obecnější hodnota.")
            return redirect(_url(metric, "plati", sport))
    except thresholds.ThresholdError as exc:
        messages.error(request, str(exc))
        return redirect(_url(metric, "plati", sport))
    messages.error(request, "Neznámá akce.")
    return redirect(_url(metric, "plati", sport))


def _activate(request, metric, record, reason, sport=None):
    from . import threshold_ai

    try:
        thresholds.activate(record, user=request.user, reason=reason)
        threshold_ai.on_accept(record)    # článek z PubMedu do knihovny jako navržený
    except thresholds.ThresholdError as exc:
        messages.error(request, str(exc))
        return redirect(_url(metric, "navrhy", sport))
    record_audit(request, metric, record, "platí")
    messages.success(request, f"{record.get_kind_display()} {_cz(record.value)} {metric.unit} teď "
                              f"platí pro „{record.scope_label}“.")
    return redirect(_url(metric, "plati", sport))


def _add(request, metric, context):
    user, sport = request.user, context["sport"]
    try:
        kind, fields = _read_value(request.POST, user, metric)
    except ValueError as exc:
        messages.error(request, str(exc))
        return _page(request, metric, context, typed=request.POST)
    record = thresholds.propose(metric, kind, user=user, **fields)
    decides = thresholds.may_decide(user, metric, record.sport_id)
    if request.POST.get("platna") and decides:
        try:
            thresholds.activate(record, user=user,
                                reason=request.POST.get("reason", "").strip()[:2000])
        except thresholds.ThresholdError as exc:
            messages.warning(request, f"{exc} Hodnota zůstala jako návrh.")
            return redirect(_url(metric, "navrhy", sport))
        record_audit(request, metric, record, "platí")
        messages.success(request, f"{record.get_kind_display()} {_cz(record.value)} {metric.unit} "
                                  f"platí pro „{record.scope_label}“.")
        return redirect(_url(metric, "plati", sport))
    record_audit(request, metric, record, "návrh")
    who = ("metodik tohoto sportu" if record.sport_id
           else "správce nebo metodik odpovědný za produkt")
    messages.success(request, f"Návrh {record.get_kind_display()} {_cz(record.value)} pro "
                              f"„{record.scope_label}“ uložen – rozhodne {who}.")
    return redirect(_url(metric, "navrhy", sport))


def record_audit(request, metric, item, what: str) -> None:
    audit(request, AuditLog.Action.UPDATE, metric, nastaveni="mdc_skupiny", ukazatel=metric.code,
          co=item.kind, skupina=item.scope_label, hodnota=item.value, stav=what,
          zdroj=item.source_label[:200], oduvodneni=item.reason[:300])
