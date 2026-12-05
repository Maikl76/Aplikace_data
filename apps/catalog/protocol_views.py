"""
Testy (protokoly) – přehled, založení a úprava přímo v aplikaci.

Krok „Co se měří“ umí metriky načíst z ukázkového exportu přístroje
(``test_from_export``): aplikace navrhne metriky ze sloupců s čísly a po
uložení testu může rovnou založit přístroj s přiřazenými sloupci – v průvodci
přístrojem pak zbývá zkontrolovat sloupec se jménem a datem a uložit.
"""

import json
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.core import access
from apps.core.audit import record
from apps.core.models import AuditLog

from . import protocol_setup as setup
from .battery_views import _batteries
from .models import (
    BodyRegion,
    Direction,
    ImportProfile,
    MetricDef,
    Protocol,
    TestFamily,
    TestKind,
)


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
        "demo_exports": _demo_exports(), "imports": _imports(request.user, protocol),
    })


def _imports(user, protocol) -> list[dict]:
    """
    Odkud se do testu importuje: vestavěné přístroje (VALD) a přístroje
    z průvodce – s odkazem na sloupce, i pro metodika bez přístupu k Importu.
    """
    from apps.ingest.device_views import device_cards

    if protocol is None:
        return []
    builtin = set(protocol.import_profiles.filter(is_active=True).values_list("device", flat=True))
    out = [{"name": label, "url": reverse("import_profiles") + f"#{code}", "odkaz": "sloupce",
            "hotovy": True} for code, label in ImportProfile.Device.choices if code in builtin]
    out += [{"name": d.name, "url": reverse("device_edit", args=[d.pk]) if d.editable else "",
             "odkaz": "sloupce" if d.is_active else "dokončit", "hotovy": d.is_active}
            for d in device_cards(user) if d.protocol_id == protocol.pk]
    return out


def _demo_exports() -> list[tuple[str, str]]:
    from apps.ingest.device_setup import DEMO_EXPORTS

    return [(code, label) for code, (label, _) in DEMO_EXPORTS.items()]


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
        if device := _prepare_import(request, result):
            messages.info(request, f"Ještě import z přístroje „{device.name}“: sloupce s "
                                   "hodnotami jsou přiřazené a sloupec se jménem a datem měření "
                                   "aplikace navrhla – zkontrolujte je a uložte přístroj.")
            return redirect("device_edit", pk=device.pk)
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


# --- metriky z exportu přístroje ---------------------------------------------------------

SESSION_EXPORT = "test_vzor_exportu"
MAX_EXPORT_BYTES = 5 * 1024 * 1024


@login_required
@require_POST
def test_from_export(request):
    """
    Návrhy metrik z ukázkového exportu přístroje pro krok „Co se měří“ (JSON).
    Ze souboru se pamatují jen názvy sloupců a pár řádků ukázky – v relaci,
    pro případné nastavení importu po uložení testu.
    """
    from apps.ingest import device_setup
    from apps.ingest.device_views import IDENTITY_LABELS

    if not setup.can_edit(request.user):
        return JsonResponse({"chyba": "Testy nastavuje správce nebo metodik odpovědný za druh "
                                      "testu."}, status=403)
    demo = request.POST.get("ukazka", "")
    try:
        if demo:
            if demo not in device_setup.DEMO_EXPORTS:
                raise ValueError("neznámý ukázkový export")
            path = Path(settings.BASE_DIR) / device_setup.DEMO_EXPORTS[demo][1]
            with path.open("rb") as fileobj:
                sample = device_setup.read_sample(fileobj)
            filename = path.name
        else:
            upload = request.FILES.get("soubor")
            if upload is None:
                return JsonResponse({"chyba": "Vyberte soubor z přístroje (CSV nebo Excel)."},
                                    status=400)
            if upload.size > MAX_EXPORT_BYTES:
                return JsonResponse({"chyba": "Soubor je moc velký – stačí běžný export s pár "
                                              "řádky (do 5 MB)."}, status=400)
            sample = device_setup.read_sample(upload)
            filename = upload.name
    except Exception as exc:  # poškozený soubor, jiný formát…
        return JsonResponse({"chyba": f"Soubor se nepodařilo přečíst: {exc}"}, status=400)
    data = device_setup.propose_groups(sample, request.user.organization)
    if not data["groups"]:
        return JsonResponse({"chyba": "V souboru jsem nenašel sloupce s naměřenými čísly."},
                            status=400)
    request.session[SESSION_EXPORT] = {"header_row": sample.header_row, "header": sample.header,
                                       "rows": sample.rows, "soubor": filename}
    labels = {f: label for f, label, _ in IDENTITY_LABELS}
    identity = [f"{labels.get(f, f)}: {column}" for f, column in data["identity"].items()]
    return JsonResponse({"soubor": filename, "skupiny": data["groups"], "identita": identity,
                         "datum": bool(data["identity"].get("date_column"))})


def _prepare_import(request, result):
    """Po uložení testu z exportu založí přístroj s přiřazenými sloupci (nebo None)."""
    from apps.ingest import device_setup
    from apps.ingest.device_views import _session_key, can_edit

    stored = request.session.pop(SESSION_EXPORT, None)   # ukázka (i se jmény) v relaci nezůstane
    if not request.POST.get("nastavit_import") or not stored or not can_edit(request.user):
        return None
    columns = []
    for key, metric in result["metrics_by_key"].items():
        try:
            items = json.loads(request.POST.get(f"m{key}_sloupce") or "[]")
        except ValueError:
            continue
        for item in items[:200] if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            side = item.get("side") if item.get("side") in ("L", "R") else ""
            try:
                factor = float(item.get("factor") or 1) or 1.0
            except (TypeError, ValueError):
                factor = 1.0
            columns.append((str(item.get("column", "")), metric, side,
                            str(item.get("segment") or "")[:40], factor))
    if not columns:
        return None
    sample = device_setup.Sample(header_row=stored["header_row"], header=stored["header"],
                                 rows=stored["rows"])
    saved = result["protocol"]
    name = (request.POST.get("nazev_pristroje", "").strip()[:120] or saved.device
            or saved.name)
    device = device_setup.prepare_device(name=name, protocol=saved,
                                         organization=request.user.organization,
                                         sample=sample, columns=columns)
    request.session[_session_key(device)] = sample.rows
    record(request, AuditLog.Action.CREATE, device, z_testu=saved.name)
    return device
