"""
MDC a SWC jednoho ukazatele – obecná hodnota a hodnoty pro skupiny sportovců.

Metodika testování → MDC → ukazatel. Na jedné stránce:

- platné hodnoty (obecná a pro skupiny – sport či zaměření, pohlaví, věk,
  úroveň, strana, test) se zdrojem a s tím, kdo a kdy rozhodl;
- návrhy k rozhodnutí: od kolegů, od AI z literatury a automaticky SWC
  z norem (0,2 × SD);
- přidání hodnoty nebo návrhu;
- historie (nahrazené, vyřazené a odmítnuté hodnoty i s odůvodněním).

Rozhoduje metodik odpovědný za druh testu ukazatele (nebo správce);
navrhnout smí každý s nastavením testů. Pravidla jsou v apps.catalog.thresholds.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.core import access
from apps.core.audit import record as audit
from apps.core.models import AuditLog
from apps.measurements.models import Side
from apps.subjects.models import Sport, Subject

from . import thresholds
from .models import ChangeThreshold, MetricDef, Norm, Protocol, TestKind

Kind = ChangeThreshold.Kind
Status = ChangeThreshold.Status
Source = ChangeThreshold.SourceKind
SIDES = [(Side.LEFT, "levá"), (Side.RIGHT, "pravá"), (Side.BILATERAL, "oboustranně")]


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


def _url(metric, anchor="") -> str:
    return reverse("mdc_metric", args=[metric.pk]) + (f"#{anchor}" if anchor else "")


def _sports(user):
    return Sport.objects.filter(organization=user.organization).order_by("kind", "name")


def _protocols(metric):
    return Protocol.objects.filter(protocol_metrics__metric=metric).distinct().order_by("name")


def _articles(metric):
    from apps.evidence.models import Article

    return (Article.objects.filter(Q(metrics=metric) | Q(protocols__protocol_metrics__metric=metric))
            .exclude(status=Article.Status.REJECTED).distinct().order_by("-year", "title"))


# --- formulář hodnoty ------------------------------------------------------------------------

def read_scope(post, user, metric) -> dict:
    """Pro koho hodnota platí – z formuláře, jen povolené volby."""
    scope = {"sport": None, "sex": "", "age_min": None, "age_max": None, "level": "",
             "side": "", "protocol": None}
    if sport := post.get("sport"):
        scope["sport"] = _sports(user).filter(pk=sport).first() if sport.isdigit() else None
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
    except ValueError as exc:
        raise ValueError("Hodnota, typická chyba, věk a velikost vzorku musí být čísla.") from exc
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
    SWC = 0,2 × SD mezi sportovci z norem ukazatele (každá norma = populace se
    zdrojem). Nabízí se, dokud pro tutéž skupinu neplatí hodnota z téže normy.
    """
    active = list(ChangeThreshold.objects.filter(metric=metric, kind=Kind.SWC,
                                                 status=Status.ACTIVE))
    rejected = set(ChangeThreshold.objects.filter(metric=metric, kind=Kind.SWC,
                                                  status=Status.REJECTED)
                   .exclude(norm=None).values_list("norm_id", flat=True))
    out = []
    for norm in (Norm.objects.filter(metric=metric, sd__gt=0).select_related("sport")
                 .order_by("sport__name", "sex", "age_min")):
        if norm.pk in rejected or any(r.norm_id == norm.pk for r in active):
            continue
        value = round(0.2 * norm.sd, metric.decimals + 1)
        record = ChangeThreshold(metric=metric, kind=Kind.SWC, value=value, sport=norm.sport,
                                 sex=norm.sex, age_min=norm.age_min, age_max=norm.age_max,
                                 level=norm.level, side=norm.side if norm.side in dict(SIDES) else "",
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
    may_decide = thresholds.may_decide(request.user, metric)
    may_propose = thresholds.may_propose(request.user)
    if request.method == "POST":
        if not may_propose:
            return render(request, "core/odepreno.html",
                          {"duvod": access.reason("settings_tests")}, status=403)
        return _post(request, metric, may_decide)
    responsible = access.Responsibility(request.user.organization).for_family(metric.family)
    from . import threshold_ai

    mdc, swc = _rows(metric, Kind.MDC), _rows(metric, Kind.SWC)
    suggestions = norm_suggestions(metric)
    # „nahradit“ u platné hodnoty předvyplní formulář touž skupinou
    replace = ChangeThreshold.objects.filter(pk=request.GET.get("nahradit") or 0,
                                             metric=metric).first()
    kind = request.GET.get("druh") if request.GET.get("druh") in Kind.values else Kind.MDC
    initial = {"kind": replace.kind if replace else kind,
               "sport": replace.sport_id if replace else None,
               "sex": replace.sex if replace else "",
               "age_min": replace.age_min if replace else None,
               "age_max": replace.age_max if replace else None,
               "level": replace.level if replace else "", "side": replace.side if replace else "",
               "protocol": replace.protocol_id if replace else None}
    return render(request, "catalog/mdc_metric.html", {
        "metric": metric, "kind_label": TestKind.labels().get(metric.family, metric.family),
        "responsible": responsible, "may_decide": may_decide, "may_propose": may_propose,
        "blocks": [
            {"kind": Kind.MDC, "title": "MDC – nejmenší detekovatelná změna", "rows": mdc,
             "help": "Změna menší než MDC může být jen chyba měření – zpráva o ní neřekne "
                     "„zlepšení“. Vlastnost měření: přístroj, protokol, testující, populace."},
            {"kind": Kind.SWC, "title": "SWC – nejmenší prakticky významná změna", "rows": swc,
             "help": "Obvykle 0,2 × SD mezi sportovci dané skupiny – homogenní tým má menší SWC "
                     "než smíšená skupina. Vlastnost populace."},
        ],
        "proposals": mdc["proposals"] + swc["proposals"],
        "history": sorted(mdc["history"] + swc["history"],
                          key=lambda r: r.decided_at or r.updated_at, reverse=True),
        "replace": replace if replace and replace.status == Status.ACTIVE else None,
        "initial": initial, "norm_suggestions": suggestions,
        "proposal_count": len(mdc["proposals"]) + len(swc["proposals"]) + len(suggestions),
        "sports": _sports(request.user), "protocols": _protocols(metric),
        "articles": _articles(metric)[:100], "levels": Subject.Level.choices, "sides": SIDES,
        "source_kinds": [c for c in Source.choices if c[0] != Source.EARLIER],
        "swc_methods": ChangeThreshold.SwcMethod.choices,
        "tests": [p.name for p in _protocols(metric)],
        "ai": threshold_ai.state(metric),
    })


def _post(request, metric, may_decide):
    action = request.POST.get("akce", "")
    if action == "pridat":
        return _add(request, metric, may_decide)
    if action == "navrh_ai":
        from . import threshold_ai

        return threshold_ai.start_view(request, metric, may_decide)
    if not may_decide:
        messages.error(request, "Rozhoduje metodik odpovědný za druh testu ukazatele, nebo správce. "
                                "Vy můžete přidat návrh.")
        return redirect(_url(metric))
    reason = request.POST.get("reason", "").strip()[:2000]
    if action == "prijmout_normu":
        suggestion = next((s for s in norm_suggestions(metric)
                           if str(s["norm"].pk) == request.POST.get("norma")), None)
        if suggestion is None:
            messages.error(request, "Návrh z normy už neplatí – obnovte stránku.")
            return redirect(_url(metric))
        record = suggestion["record"]
        record.organization = metric.organization
        record.proposed_by_name = "z normy"
        return _activate(request, metric, record, reason)
    if action == "odmitnout_normu":
        suggestion = next((s for s in norm_suggestions(metric)
                           if str(s["norm"].pk) == request.POST.get("norma")), None)
        if suggestion is not None:
            record = suggestion["record"]
            record.organization = metric.organization
            record.status = Status.PROPOSED
            record.save()
            thresholds.reject(record, user=request.user, reason=reason)
            messages.info(request, "Návrh SWC z normy odmítnut – znovu se nenabídne.")
        return redirect(_url(metric, "navrhy"))
    record = get_object_or_404(ChangeThreshold, pk=request.POST.get("zaznam") or 0, metric=metric)
    try:
        if action == "prijmout":
            if record.status != Status.PROPOSED:
                raise thresholds.ThresholdError("Přijmout jde jen návrh.")
            return _activate(request, metric, record, reason)
        if action == "odmitnout":
            thresholds.reject(record, user=request.user, reason=reason)
            record_audit(request, metric, record, "odmítnut návrh")
            messages.info(request, f"Návrh {record.get_kind_display()} {_cz(record.value)} pro "
                                   f"„{record.scope_label}“ odmítnut.")
            return redirect(_url(metric, "navrhy"))
        if action == "vyradit":
            thresholds.retire(record, user=request.user, reason=reason)
            record_audit(request, metric, record, "vyřazena")
            messages.success(request, f"{record.get_kind_display()} pro „{record.scope_label}“ "
                                      "vyřazena – pro tuto skupinu teď platí obecnější hodnota.")
            return redirect(_url(metric))
    except thresholds.ThresholdError as exc:
        messages.error(request, str(exc))
        return redirect(_url(metric))
    messages.error(request, "Neznámá akce.")
    return redirect(_url(metric))


def _activate(request, metric, record, reason):
    from . import threshold_ai

    try:
        thresholds.activate(record, user=request.user, reason=reason)
        threshold_ai.on_accept(record)    # článek z PubMedu do knihovny jako navržený
    except thresholds.ThresholdError as exc:
        messages.error(request, str(exc))
        return redirect(_url(metric, "navrhy"))
    record_audit(request, metric, record, "platí")
    messages.success(request, f"{record.get_kind_display()} {_cz(record.value)} {metric.unit} teď "
                              f"platí pro „{record.scope_label}“.")
    return redirect(_url(metric))


def _add(request, metric, may_decide):
    try:
        kind, fields = _read_value(request.POST, request.user, metric)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect(_url(metric, "pridat"))
    record = thresholds.propose(metric, kind, user=request.user, **fields)
    if request.POST.get("platna") and may_decide:
        try:
            thresholds.activate(record, user=request.user,
                                reason=request.POST.get("reason", "").strip()[:2000])
        except thresholds.ThresholdError as exc:
            messages.warning(request, f"{exc} Hodnota zůstala jako návrh.")
            return redirect(_url(metric, "navrhy"))
        record_audit(request, metric, record, "platí")
        messages.success(request, f"{record.get_kind_display()} {_cz(record.value)} {metric.unit} "
                                  f"platí pro „{record.scope_label}“.")
        return redirect(_url(metric))
    record_audit(request, metric, record, "návrh")
    messages.success(request, f"Návrh {record.get_kind_display()} {_cz(record.value)} pro "
                              f"„{record.scope_label}“ uložen – rozhodne metodik odpovědný za "
                              "druh testu.")
    return redirect(_url(metric, "navrhy"))


def record_audit(request, metric, item, what: str) -> None:
    audit(request, AuditLog.Action.UPDATE, metric, nastaveni="mdc_skupiny", ukazatel=metric.code,
          co=item.kind, skupina=item.scope_label, hodnota=item.value, stav=what,
          zdroj=item.source_label[:200], oduvodneni=item.reason[:300])
