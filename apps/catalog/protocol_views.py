"""Testy (protokoly) – přehled, založení a úprava přímo v aplikaci."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render

from apps.core import access
from apps.core.audit import record
from apps.core.models import AuditLog

from . import protocol_setup as setup
from .battery_views import _batteries
from .models import BodyRegion, Direction, MetricDef, Protocol, TestFamily, TestKind


@login_required
def test_list(request):
    from .steps import catalog_status, catalog_steps

    protocols = (Protocol.objects.annotate(pocet_metrik=Count("protocol_metrics", distinct=True))
                 .prefetch_related("battery_items__battery__sport", "protocol_metrics__metric")
                 .order_by("-is_active", "name"))
    can_edit = setup.can_edit(request.user)
    responsible = access.Responsibility(request.user.organization)
    status = catalog_status(request.user)
    # stejné testy, jaké počítá krok „Klíčové ukazatele“ (testy v bateriích)
    problems = {p.pk for p in status["no_key"] + status["no_metrics"]}
    labels = TestKind.labels()
    for p in protocols:
        p.druh = labels.get(p.family, p.family)
        p.baterie = sorted({item.battery.label for item in p.battery_items.all()})
        p.editable = can_edit and access.family_allowed(request.user, p.family)
        p.metodici = ", ".join(responsible.for_family(p.family))
        p.klicove = [pm.metric.name for pm in p.protocol_metrics.all() if pm.is_primary]
        p.bez_klicove = p.pk in problems

    return render(request, "catalog/tests.html", {
        "protocols": protocols, "can_edit": can_edit,
        "steps": catalog_steps(request.user, status)})


def _form(request, protocol, *, data, rows, battery_ids):
    organization = request.user.organization
    labels = TestKind.labels()
    metrics = [{"id": str(m.pk), "label": f"{m.name} [{m.unit}]" if m.unit else m.name,
                "family": labels.get(m.family, m.family), "region": m.body_region}
               for m in setup.available_metrics(organization)]
    batteries = list(_batteries(request.user).select_related("sport").order_by("sport__name",
                                                                               "category"))
    return render(request, "catalog/test_form.html", {
        "protocol": protocol, "data": data, "rows": rows, "metrics": metrics,
        "batteries": batteries, "battery_ids": {str(b) for b in battery_ids},
        "families": TestKind.choices(), "directions": Direction.choices,
        "rules": MetricDef.TrialRule.choices, "sides": setup.SIDES, "modes": setup.MODES,
        "segments": setup.SEGMENTS, "regions": BodyRegion.choices,
    })


def _posted_data(post) -> dict:
    def whole(name, default, low, high):
        try:
            return max(low, min(high, int(post.get(name) or default)))
        except ValueError:
            return default

    rest = post.get("rest", "").strip()
    return {"name": post.get("name", ""), "family": post.get("family") or "",
            "device": post.get("device", ""), "description": post.get("description", ""),
            "trials": whole("trials", 3, 1, 20),
            "rest": whole("rest", 0, 0, 3600) if rest else None,
            "rpe": bool(post.get("rpe")), "active": bool(post.get("active"))}


def _edit(request, protocol):
    if not setup.can_edit(request.user):
        messages.error(request, "Testy v katalogu nastavuje správce nebo metodik odpovědný "
                                "za druh testu.")
        return redirect("test_list")
    if protocol is not None and not access.family_allowed(request.user, protocol.family):
        messages.error(request, f"Test „{protocol.name}“ patří k druhu testu "
                                f"{protocol.family_label}, za který neodpovídáte.")
        return redirect("test_list")
    all_batteries = list(_batteries(request.user))
    if request.method == "POST":
        data = _posted_data(request.POST)
        if not TestKind.objects.filter(code=data["family"]).exists():
            data["family"] = TestKind.default_code(TestFamily.OTHER)
        if not access.family_allowed(request.user, data["family"]):
            messages.error(request, "Vyberte druh testu, za který odpovídáte.")
            return _form(request, protocol, data=data, rows=setup.posted_rows(request.POST),
                         battery_ids=set(request.POST.getlist("baterie")))
        chosen = set(request.POST.getlist("baterie"))
        try:
            rows = setup.read_rows(request.POST, request.user.organization)
            result = setup.save_test(
                protocol, data=data, rows=rows,
                batteries=[b for b in all_batteries if str(b.pk) in chosen],
                all_batteries=all_batteries, organization=request.user.organization)
        except setup.TestSetupError as exc:
            messages.error(request, str(exc))
            return _form(request, protocol, data=data, rows=setup.posted_rows(request.POST),
                         battery_ids=chosen)
        saved = result["protocol"]
        record(request, AuditLog.Action.CREATE if result["created"] else AuditLog.Action.UPDATE,
               saved, metrik=result["metrik"], novych_metrik=result["novych_metrik"])
        text = (f"Test „{saved.name}“ {'založen' if result['created'] else 'uložen'} "
                f"({result['metrik']} metrik")
        if result["novych_metrik"]:
            text += f", z toho {result['novych_metrik']} nových v katalogu"
        text += ")."
        if result["odebrano"]:
            text += " Odebrané metriky se už nebudou zadávat; naměřená data zůstala."
        messages.success(request, text)
        if not any(row.primary for row in rows):
            messages.warning(request, f"Test „{saved.name}“ nemá klíčový ukazatel – na kartě "
                                      "sportovce ani v týmovém přehledu se neukáže. Zaškrtněte "
                                      "„klíčová“ u metriky, která ho má zastupovat.")
        return redirect("test_list")

    if protocol is None:
        data = {"name": "", "family": TestKind.default_code(), "device": "", "description": "",
                "trials": 3, "rest": None, "rpe": False, "active": True}
        rows = [{**setup._row_dict("0"), "primary": True}]
        battery_ids = set()
        if battery := request.GET.get("baterie"):
            battery_ids = {battery}
    else:
        data = {"name": protocol.name, "family": protocol.family, "device": protocol.device,
                "description": protocol.description, "trials": protocol.default_trials,
                "rest": protocol.rest_seconds, "rpe": protocol.rpe_after,
                "active": protocol.is_active}
        rows = setup.rows_for(protocol)
        battery_ids = {b.battery_id for b in protocol.battery_items.all()}
    return _form(request, protocol, data=data, rows=rows, battery_ids=battery_ids)


@login_required
def test_new(request):
    return _edit(request, None)


@login_required
def test_edit(request, pk):
    return _edit(request, get_object_or_404(Protocol, pk=pk))
