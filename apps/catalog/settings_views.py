"""
Nastavení testování mimo testy samotné: MDC u ukazatelů (se zdrojem hodnoty)
a profily importu vestavěných přístrojů (které sloupce exportu jsou které
ukazatele). Obojí bývalo jen v administraci; tady má jeden formulář
a nápovědu, co a proč.
"""


from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.core import access
from apps.core.audit import record
from apps.core.models import AuditLog

from . import thresholds
from .models import (
    ChangeThreshold,
    DeviceFormat,
    ImportColumn,
    ImportProfile,
    MetricDef,
    Protocol,
)

BLANK_ROWS = 2


def _number(text):
    """„1,5“ i „1.5“ → 1.5; prázdné → None; nesmysl → ValueError."""
    text = (text or "").strip().replace(",", ".").replace(" ", "")
    return float(text) if text else None


def _denied(request, reason):
    return render(request, "core/odepreno.html", {"duvod": reason}, status=403)


def _shared(user):
    return Q(organization__isnull=True) | Q(organization=user.organization)


# --- MDC z vlastních dat ---------------------------------------------------------------

def _estimate_params(request, user):
    """Skupina (tým, sport, všichni v rozsahu účtu), období a největší odstup měření."""
    from datetime import date, timedelta

    from django.utils import timezone

    from apps.subjects.models import Sport, Subject, Team

    params = request.POST if request.method == "POST" else request.GET
    teams = list(Team.objects.for_user(user).select_related("sport").order_by("name"))
    sports = list(Sport.objects.for_user(user).order_by("name"))
    group = params.get("skupina", "")
    subjects = Subject.objects.for_user(user)
    label = "všichni klienti"
    if group.startswith("tym-"):
        team = next((t for t in teams if f"tym-{t.pk}" == group), None)
        if team is not None:
            subjects, label = subjects.filter(team=team), f"tým {team.name}"
    elif group.startswith("sport-"):
        sport = next((sp for sp in sports if f"sport-{sp.pk}" == group), None)
        if sport is not None:
            subjects, label = subjects.filter(sport=sport), f"sport {sport.name}"
    today = timezone.localdate()
    try:
        date_to = date.fromisoformat(params.get("do", "")) if params.get("do") else today
        date_from = (date.fromisoformat(params.get("od", "")) if params.get("od")
                     else date_to - timedelta(days=365))
    except ValueError:
        date_from, date_to = today - timedelta(days=365), today
    if date_from > date_to:
        date_from, date_to = date_to, date_from
    try:
        max_gap = min(max(int(params.get("odstup", "") or 14), 1), 365)
    except ValueError:
        max_gap = 14
    return {"team_choices": [(f"tym-{t.pk}", t.name + (f" ({t.sport.name})" if t.sport else ""))
                             for t in teams],
            "sport_choices": [(f"sport-{sp.pk}", sp.name) for sp in sports],
            "group": group, "group_label": label,
            "subjects": subjects, "date_from": date_from, "date_to": date_to,
            "max_gap": max_gap}


@login_required
def mdc_estimate(request, pk):
    """
    MDC z vlastních opakovaných měření: TE ze sousedních měřených dnů skupiny
    v období, MDC90 / MDC95 a SWC; uloží se k ukazateli i se zdrojem.
    """
    from apps.analytics import reliability

    metric = get_object_or_404(MetricDef.objects.filter(_shared(request.user)), pk=pk)
    params = _estimate_params(request, request.user)
    # odhad pro sport ukládá metodik sportu, ze všech klientů (obecný) metodik produktu
    editable = thresholds.may_decide(request.user, metric, _estimate_scope(params)["sport"])
    results = reliability.estimate(metric, params["subjects"], params["date_from"],
                                   params["date_to"], max_gap=params["max_gap"])
    if request.method == "POST":
        if not editable:
            return _denied(request, "Odhad pro sport ukládá metodik sportu, obecný (ze všech "
                                    "klientů) správce nebo metodik odpovědný "
                                    "za produkt." + access.HINT)
        chosen = next((r for r in results if r["ok"] and r["label"] == request.POST.get("kombinace", "")
                       ), None)
        level = 95 if request.POST.get("uroven") == "95" else 90
        if chosen is None:
            messages.error(request, "Z vybraných dat se MDC spočítat nedá – zkontrolujte "
                                    "skupinu, období a odstup měření.")
            return redirect(request.get_full_path())
        d = metric.decimals + 1
        source = reliability.source_text(
            chosen, level=level, group=params["group_label"], date_from=params["date_from"],
            date_to=params["date_to"], metric=metric)
        side = chosen["combo"][0] if chosen["combo"][0] in ("L", "R") else ""
        common = {"source_kind": ChangeThreshold.SourceKind.OWN_DATA, "citation": source,
                  "sample_size": chosen["n_subjects"], "side": side, **_estimate_scope(params),
                  "detail": (f"Kombinace: {chosen['label']}. " if chosen["label"] else "")
                  + f"Odstup měření nejvýš {params['max_gap']} dní."}
        reason = (f"odhad z vlastních dat ({params['group_label']}, "
                  f"{params['date_from']:%d. %m. %Y}–{params['date_to']:%d. %m. %Y})")
        saved = thresholds.set_value(metric, "mdc", round(chosen["mdc95" if level == 95
                                                                else "mdc90"], d),
                                     user=request.user, reason=reason, mdc_level=level,
                                     typical_error=round(chosen["te"], d), **common)
        if request.POST.get("swc") and chosen["swc"] is not None:
            thresholds.set_value(metric, "swc", round(chosen["swc"], d), user=request.user,
                                 reason=reason, swc_method=ChangeThreshold.SwcMethod.SD,
                                 **common)
        record(request, AuditLog.Action.UPDATE, metric, nastaveni="mdc_z_dat",
               ukazatel=metric.code, skupina=saved.scope_label,
               nove={"te": saved.typical_error, "mdc": saved.value}, zdroj=source)
        messages.success(request, f"{metric.name}: uložena MDC{level} "
                                  f"{str(saved.value).replace('.', ',')} {metric.unit} "
                                  f"z vlastních dat pro „{saved.scope_label}“. Další srovnání "
                                  "ji použijí hned.")
        return redirect(reverse("mdc_metric", args=[metric.pk]))
    scope = _estimate_scope(params)
    return render(request, "catalog/mdc_estimate.html", {
        "metric": metric, "results": results, "editable": editable, **params,
        "query": request.GET.urlencode(),
        "save_for": ChangeThreshold(metric=metric, kind="mdc", value=0, **scope).scope_label,
    })


def _estimate_scope(params) -> dict:
    """Pro koho se odhad uloží: sport skupiny (u týmu jeho sport), u všech obecně."""
    from apps.subjects.models import Sport, Team

    group = params["group"]
    sport = None
    if group.startswith("sport-") and group[6:].isdigit():
        sport = Sport.objects.filter(pk=group[6:]).first()
    elif group.startswith("tym-") and group[4:].isdigit():
        team = Team.objects.filter(pk=group[4:]).select_related("sport").first()
        sport = team.sport if team is not None else None
    return {"sport": sport}


# --- profily importu vestavěných přístrojů ---------------------------------------------

def _builtin_profiles(user):
    return (ImportProfile.objects.filter(_shared(user))
            .exclude(device__startswith=DeviceFormat.PREFIX)
            .select_related("protocol").prefetch_related("columns__metric", "protocol__protocol_metrics")
            .order_by("device", "test_type"))


def _factor(text) -> float:
    value = _number(text)
    if value is None:
        return 1.0
    if value == 0:
        raise ValueError("násobek nesmí být nula")
    return value


def _same_metric(profile, metric, first: str, second: str) -> str:
    return (f"{profile}: „{metric.name}“ už se načítá ze sloupce „{first}“. Sloupec „{second}“ "
            "se neuložil, jeden ukazatel může mít jen jeden sloupec.")


def _save_profiles(post, profiles, protocols, metrics, user) -> list[str]:
    problems = []
    protocol_by_pk = {str(p.pk): p for p in protocols}
    metric_by_pk = {str(m.pk): m for m in metrics}
    with transaction.atomic():
        for profile in profiles:
            if not getattr(profile, "editable", True):
                continue
            protocol = protocol_by_pk.get(post.get(f"p{profile.pk}_protocol", ""))
            if protocol is not None and not access.test_allowed(user, protocol):
                problems.append(f"{profile}: test {protocol.name} není v žádném vašem produktu "
                                "– neuloženo.")
                continue
            if protocol is not None:
                profile.protocol = protocol
            profile.is_active = f"p{profile.pk}_active" in post
            profile.save()
            seen, taken = set(), {}         # taken: ukazatel → sloupec, který ho už plní
            for column in list(profile.columns.all()):
                name = post.get(f"c{column.pk}_column", column.column).strip()[:200]
                if f"c{column.pk}_delete" in post or not name:
                    column.delete()
                    continue
                metric = metric_by_pk.get(post.get(f"c{column.pk}_metric", ""))
                if metric is None:
                    problems.append(f"{profile}: sloupec „{name}“ nemá ukazatel – neuloženo.")
                    continue
                if name in seen:
                    problems.append(f"{profile}: sloupec „{name}“ je uvedený dvakrát – neuloženo.")
                    continue
                try:
                    factor = _factor(post.get(f"c{column.pk}_factor"))
                except ValueError:
                    problems.append(f"{profile}: sloupec „{name}“ má špatný násobek – neuloženo.")
                    continue
                if metric.pk in taken:
                    problems.append(_same_metric(profile, metric, taken[metric.pk], name))
                    continue
                seen.add(name)
                taken[metric.pk] = name
                column.column, column.metric, column.factor = name, metric, factor
                column.with_sides = f"c{column.pk}_sides" in post
                column.save()
            for i in range(BLANK_ROWS):
                name = post.get(f"n{profile.pk}_{i}_column", "").strip()[:200]
                if not name:
                    continue
                metric = metric_by_pk.get(post.get(f"n{profile.pk}_{i}_metric", ""))
                if metric is None:
                    problems.append(f"{profile}: nový sloupec „{name}“ nemá ukazatel – neuloženo.")
                    continue
                if name in seen or profile.columns.filter(column=name).exists():
                    problems.append(f"{profile}: sloupec „{name}“ už tu je, podruhé se neuložil.")
                    continue
                try:
                    factor = _factor(post.get(f"n{profile.pk}_{i}_factor"))
                except ValueError:
                    problems.append(f"{profile}: nový sloupec „{name}“ má špatný násobek – neuloženo.")
                    continue
                if metric.pk in taken:
                    problems.append(_same_metric(profile, metric, taken[metric.pk], name))
                    continue
                seen.add(name)
                taken[metric.pk] = name
                ImportColumn.objects.create(profile=profile, column=name, metric=metric,
                                            factor=factor,
                                            with_sides=f"n{profile.pk}_{i}_sides" in post)
        device = post.get("np_device", "")
        test_type = post.get("np_test_type", "").strip()[:120]
        protocol = protocol_by_pk.get(post.get("np_protocol", ""))
        if test_type or protocol is not None:
            if device not in ImportProfile.Device.values:
                problems.append("Další test z VALD: vyberte přístroj.")
            elif not test_type:
                problems.append("Další test z VALD: napište název testu přesně tak, jak je v souboru.")
            elif protocol is None:
                problems.append("Další test z VALD: vyberte test v aplikaci.")
            elif not access.test_allowed(user, protocol):
                problems.append(f"Další test z VALD: {protocol.name} není v žádném vašem "
                                "produktu.")
            elif ImportProfile.objects.filter(device=device, test_type=test_type).exists():
                problems.append(f"Další test z VALD: „{test_type}“ už aplikace zná.")
            else:
                ImportProfile.objects.create(organization=user.organization, device=device,
                                             test_type=test_type, protocol=protocol)
    return problems


@login_required
def import_profiles(request):
    """Které sloupce exportu VALD jsou které ukazatele – a který typ testu je který test."""
    from apps.ingest.device_views import can_edit, load_waiting

    allowed = can_edit(request.user)
    profiles = list(_builtin_profiles(request.user))
    mine = access.allowed_tests(request.user)
    for profile in profiles:
        profile.editable = allowed and (mine is None or profile.protocol_id in mine)
    protocols = list(Protocol.objects.filter(_shared(request.user), is_active=True).order_by("name"))
    metrics = list(MetricDef.objects.filter(_shared(request.user), is_active=True)
                   .order_by("family", "name"))
    if request.method == "POST":
        if not allowed:
            return _denied(request, "Co se načítá z přístrojů, nastavuje metodik nebo správce.")
        problems = _save_profiles(request.POST, profiles, protocols, metrics, request.user)
        record(request, AuditLog.Action.UPDATE, request.user.organization or request.user,
               nastaveni="profily_importu")
        for problem in problems:
            messages.warning(request, problem)
        messages.success(request, "Uloženo.")
        load_waiting(request)
        return redirect("import_profiles")
    labels = dict(ImportProfile.Device.choices)
    groups = []
    for profile in profiles:
        own = {pm.metric_id for pm in profile.protocol.protocol_metrics.all()}
        profile.rows = list(profile.columns.all())
        profile.blank = range(BLANK_ROWS)
        profile.metric_groups = [
            (f"Ukazatele testu {profile.protocol.name}", [m for m in metrics if m.pk in own]),
            ("Další ukazatele z katalogu", [m for m in metrics if m.pk not in own]),
        ]
        if not groups or groups[-1]["code"] != profile.device:
            groups.append({"code": profile.device, "label": labels.get(profile.device, profile.device),
                           "profiles": []})
        groups[-1]["profiles"].append(profile)
    return render(request, "catalog/import_profiles.html", {
        "groups": groups, "protocols": protocols, "metrics": metrics, "can_edit": allowed,
        "devices": ImportProfile.Device.choices,
    })
