"""
MDC a SWC jednoho ukazatele – obecná hodnota a hodnoty pro skupiny klientů.

U výsledku otázka Je změna skutečná? → Podrobnosti a historie. Na jedné stránce:

- platné hodnoty (obecná a pro skupiny – sport či zaměření, pohlaví, věk,
  úroveň, strana, test) se zdrojem a s tím, kdo a kdy rozhodl;
- návrhy k rozhodnutí: od kolegů, od AI z literatury a automaticky SWC
  z norem (0,2 × SD);
- přidání hodnoty nebo návrhu;
- historie (nahrazené, vyřazené a odmítnuté hodnoty i s odůvodněním).

Stránka ukazuje, pro koho se pracuje („Pro koho“): metodik s výběrem sportů
pracuje pro své sporty (co doplní, platí pro jeho sport), správce a účet se
všemi sporty pro obecnou hodnotu nebo pro vybraný sport.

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

def _rows(metric, kind):
    records = list(ChangeThreshold.objects.filter(metric=metric, kind=kind)
                   .select_related("sport", "protocol", "article", "replaced_by"))
    general = thresholds.general(metric, kind)
    active = [r for r in records if r.status == Status.ACTIVE]
    general_record = next((r for r in active if r.is_general), None)
    if general_record is not None and (general is None or general_record.value != general.value):
        general_record = None          # obecná hodnota změněná mimo tuto stránku (administrace)
    groups = sorted((r for r in active if not r.is_general),
                    key=lambda r: (r.sport.name if r.sport_id else "", r.specificity, r.pk))
    proposals = [r for r in records if r.status == Status.PROPOSED]
    for proposal in proposals:      # co by návrh nahradil
        same = next((a for a in active if a.scope_key == proposal.scope_key), None)
        proposal.current_value = (same.value if same else
                                  general.value if proposal.is_general and general else None)
    return {"general": general, "general_record": general_record, "groups": groups,
            "proposals": proposals,
            "history": sorted((r for r in records if r.status in (Status.REPLACED, Status.RETIRED,
                                                                  Status.REJECTED)),
                              key=lambda r: r.decided_at or r.updated_at, reverse=True)}


@login_required
def mdc_metric(request, pk):
    metric = _metric(request, pk)
    user = request.user
    context = context_for(request, general=True)
    sport = context["sport"]
    may_propose = thresholds.may_propose(user)
    if request.method == "POST":
        if not may_propose:
            return render(request, "core/odepreno.html",
                          {"duvod": "MDC a SWC navrhuje metodik (nastavení testů nebo sportů) "
                                    "nebo správce." + access.HINT}, status=403)
        return _post(request, metric, sport)
    from . import threshold_ai

    mdc, swc = _rows(metric, Kind.MDC), _rows(metric, Kind.SWC)
    suggestions = norm_suggestions(metric)
    for block in (mdc, swc):        # kdo smí u které hodnoty rozhodovat
        if block["general_record"] is not None:
            block["general_record"].may_decide = thresholds.may_decide(user, metric, None)
        for record in block["groups"] + block["proposals"]:
            record.may_decide = thresholds.may_decide(user, metric, record.sport_id)
        block["general_may_decide"] = thresholds.may_decide(user, metric, None)
    for item in suggestions:
        item["may_decide"] = thresholds.may_decide(user, metric, item["norm"].sport_id)
    # „nahradit“ u platné hodnoty předvyplní formulář touž skupinou
    replace = ChangeThreshold.objects.filter(pk=request.GET.get("nahradit") or 0,
                                             metric=metric).first()
    kind = request.GET.get("druh") if request.GET.get("druh") in Kind.values else Kind.MDC
    initial = {"kind": replace.kind if replace else kind,
               "sport": replace.sport_id if replace else (sport.pk if sport else None),
               "sex": replace.sex if replace else "",
               "age_min": replace.age_min if replace else None,
               "age_max": replace.age_max if replace else None,
               "level": replace.level if replace else "", "side": replace.side if replace else "",
               "mode": replace.mode if replace else "",
               "speed": replace.speed if replace else None,
               "protocol": replace.protocol_id if replace else None}
    return render(request, "catalog/mdc_metric.html", {
        "metric": metric, "kind_label": products_label(metric),
        **context, "may_propose": may_propose,
        "may_decide": thresholds.may_decide(user, metric, sport),
        "may_decide_any": (thresholds.may_decide(user, metric, None)
                           or any(thresholds.may_decide(user, metric, s.pk)
                                  for s in context["sports"])),
        "initial_context": {"sport": sport.pk if sport else None},
        "deciders": deciders(user, metric, sport),
        "general_deciders": deciders(user, metric, None),
        "now": [{"kind": k, "record": sport_value(metric, k, sport),
                 "general": thresholds.general(metric, k)} for k in (Kind.MDC, Kind.SWC)],
        "blocks": [
            {"kind": Kind.MDC, "title": "MDC – nejmenší detekovatelná změna", "rows": mdc,
             "help": "Změna menší než MDC může být jen chyba měření – zpráva o ní neřekne "
                     "„zlepšení“. Vlastnost měření: přístroj, protokol, testující, populace."},
            {"kind": Kind.SWC, "title": "SWC – nejmenší prakticky významná změna", "rows": swc,
             "help": "Obvykle 0,2 × SD mezi klienty dané skupiny – homogenní tým má menší SWC "
                     "než smíšená skupina. Vlastnost populace."},
        ],
        "proposals": mdc["proposals"] + swc["proposals"],
        "history": sorted(mdc["history"] + swc["history"],
                          key=lambda r: r.decided_at or r.updated_at, reverse=True),
        "replace": replace if replace and replace.status == Status.ACTIVE else None,
        "initial": initial, "norm_suggestions": suggestions,
        "proposal_count": len(mdc["proposals"]) + len(swc["proposals"]) + len(suggestions),
        "form_sports": context["sports"], "allow_general": not context["restricted"],
        "protocols": _protocols(metric),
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


def _post(request, metric, sport):
    user = request.user
    action = request.POST.get("akce", "")
    if action == "pridat":
        return _add(request, metric, sport)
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
            return redirect(_url(metric, sport=sport))
    except thresholds.ThresholdError as exc:
        messages.error(request, str(exc))
        return redirect(_url(metric, sport=sport))
    messages.error(request, "Neznámá akce.")
    return redirect(_url(metric, sport=sport))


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
    return redirect(_url(metric, sport=sport))


def _add(request, metric, sport):
    user = request.user
    try:
        kind, fields = _read_value(request.POST, user, metric)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect(_url(metric, "pridat", sport))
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
        return redirect(_url(metric, sport=sport))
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
