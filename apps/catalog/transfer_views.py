"""
Nastavení → Další nastavení → Přenos nastavení: balíček se vším, co se v aplikaci nastavuje
(nebo jen s genetikou a články), ke stažení a k nahrání z jiné instance –
s náhledem, co se změní, než se něco zapíše. Jen správce.
"""

import json
import tempfile

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.text import slugify

from apps.core import kopie
from apps.core.audit import record
from apps.core.models import AuditLog

from . import transfer
from .models import SettingsTransfer

MAX_SIZE = 25 * 1024 * 1024   # balíček je JSON bez souborů; větší je omyl
STALE_DAYS = 7                 # nenačtený náhled se po týdnu zahodí
NAMES_SHOWN = 12               # kolik změněných položek části se v náhledu vypíše


def _forget_stale(organization):
    limit = timezone.now() - timezone.timedelta(days=STALE_DAYS)
    for item in SettingsTransfer.objects.filter(organization=organization, applied_at__isnull=True,
                                                direction=SettingsTransfer.Direction.IN,
                                                created_at__lt=limit):
        item.file.delete(save=False)
        item.delete()


@login_required
def transfer_settings(request):
    org = request.user.organization
    if org is None:
        messages.error(request, "Účet nemá pracoviště – přiřadí ho superuživatel v administraci.")
        return redirect("workplace")
    _forget_stale(org)
    if request.method == "POST":
        if request.POST.get("akce") == "stahnout":
            return _download(request, org)
        if request.POST.get("akce") == "kopie":
            return _download_copy(request, org)
        if uploaded := request.FILES.get("balicek"):
            return _upload(request, org, uploaded)
        return redirect("transfer_settings")

    history = list(SettingsTransfer.objects.filter(organization=org).select_related("user")[:12])
    return render(request, "catalog/transfer.html", {
        "instance": transfer.instance_label(),
        "inventory": transfer.inventory(),
        "kopie_dostupna": kopie.available(),
        "history": history,
        "pending": [h for h in history if h.pending],
    })


def _download(request, org):
    genetics_only = request.POST.get("obsah") == transfer.GENETICS_ONLY
    data = transfer.export_genetics_package() if genetics_only else transfer.export_catalog()
    content = json.dumps(data, ensure_ascii=False, indent=1, default=str)
    prefix = "genetika" if genetics_only else "nastaveni"
    name = f"{prefix}-{slugify(org.short_name) or 'ftvs'}-{timezone.localdate():%Y-%m-%d}.json"
    SettingsTransfer.objects.create(
        organization=org, direction=SettingsTransfer.Direction.OUT, user=request.user,
        original_name=name, source=transfer.instance_label(),
        counts={"polozky": transfer.describe(data)["polozky"]})
    record(request, AuditLog.Action.EXPORT, org, prenos=prefix, soubor=name)
    response = HttpResponse(content, content_type="application/json; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response


def _download_copy(request, org):
    """Kopie celé aplikace pro lokální verzi – jen ve zkušebním provozu (apps/core/kopie.py)."""
    if not kopie.available():
        raise Http404("Kopie celé aplikace je jen ve zkušebním provozu.")
    handle = tempfile.TemporaryFile()
    try:
        info = kopie.build_copy(handle)
    except kopie.CopyError as exc:
        handle.close()
        messages.error(request, str(exc))
        return redirect("transfer_settings")
    handle.seek(0)
    name = f"{kopie.PREFIX}{timezone.localtime():%Y-%m-%d-%H%M}.zip"
    SettingsTransfer.objects.create(
        organization=org, direction=SettingsTransfer.Direction.OUT, user=request.user,
        original_name=name, source=transfer.instance_label(), counts={"polozky": info["pocty"]})
    record(request, AuditLog.Action.EXPORT, org, prenos="kopie", soubor=name)
    return FileResponse(handle, as_attachment=True, filename=name, content_type="application/zip")


def _upload(request, org, uploaded):
    if uploaded.size > MAX_SIZE:
        messages.error(request, "Soubor je příliš velký na balíček nastavení.")
        return redirect("transfer_settings")
    raw = uploaded.read()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        messages.error(request, f"„{uploaded.name}“ není balíček nastavení. Nahrajte soubor, "
                                "který jste stáhli tlačítkem Stáhnout balíček v jiné instalaci.")
        return redirect("transfer_settings")
    if not isinstance(data, dict) or data.get("format") != transfer.FORMAT_VERSION:
        messages.error(request, f"„{uploaded.name}“ není balíček nastavení této aplikace "
                                f"(formát {data.get('format') if isinstance(data, dict) else '?'}).")
        return redirect("transfer_settings")

    info = transfer.describe(data)
    item = SettingsTransfer(organization=org, direction=SettingsTransfer.Direction.IN,
                            user=request.user, original_name=uploaded.name[:255],
                            source=info["instance"][:200], source_created=info["vytvoreno"][:40])
    item.file.save(f"{timezone.now():%Y%m%d-%H%M%S}.json", ContentFile(raw), save=False)
    changes: dict = {}
    try:
        item.counts = {"polozky": info["polozky"], "obsah": info["obsah"],
                       "nahled": transfer.preview_catalog(data, default_org=org, changes=changes),
                       "co": changes}
    except transfer.ImportError_ as exc:
        item.counts = {"polozky": info["polozky"], "obsah": info["obsah"]}
        item.error = str(exc)
    item.save()
    return redirect("transfer_preview", pk=item.pk)


@login_required
def transfer_preview(request, pk):
    org = request.user.organization
    item = get_object_or_404(SettingsTransfer, organization=org, pk=pk,
                             direction=SettingsTransfer.Direction.IN)
    if request.method == "POST":
        action = request.POST.get("akce", "")
        if action == "zrusit":
            item.file.delete(save=False)
            item.delete()
            messages.info(request, "Balíček zahozen, nic se nezměnilo.")
            return redirect("transfer_settings")
        if action == "nacist" and item.pending:
            return _apply(request, org, item)
        return redirect("transfer_preview", pk=pk)

    counts = item.counts.get("vysledek") or item.counts.get("nahled") or {}
    changes = item.counts.get("co") or {}
    changed = [{"label": label, "entry": entry, "what": _what(changes.get(label) or [])}
               for label, entry in sorted(counts.items())
               if entry.get("nove") or entry.get("zmenene") or entry.get("smazane")]
    return render(request, "catalog/transfer_preview.html", {
        "item": item, "changed": changed, "totals": transfer.totals(counts),
        "jen_genetika": item.counts.get("obsah") == transfer.GENETICS_ONLY,
        "nasucho": item.applied_at is None,
    })


def _what(changes: list) -> list[dict]:
    """Co přesně se v části změní: [{nadpis, položky, kolik dalších}] – nové, změněné, smazané."""
    out = []
    for kind, title in (("zmenene", "Změní se"), ("nove", "Přibude"), ("smazane", "Smaže se")):
        names = [name + (f" ({', '.join(fields)})" if fields and len(fields) < 5 else "")
                 for found, name, fields in changes if found == kind]
        if names:
            out.append({"title": title, "names": names[:NAMES_SHOWN],
                        "rest": len(names) - NAMES_SHOWN if len(names) > NAMES_SHOWN else 0})
    return out


def _apply(request, org, item):
    with item.file.open("rb") as f:
        data = json.loads(f.read().decode("utf-8"))
    try:
        counts = transfer.import_catalog(data, default_org=org)
    except transfer.ImportError_ as exc:
        item.error = str(exc)
        item.save(update_fields=["error", "updated_at"])
        messages.error(request, f"Balíček se nenačetl: {exc}")
        return redirect("transfer_preview", pk=item.pk)
    item.counts = {**item.counts, "vysledek": counts}
    item.applied_at = timezone.now()
    item.file.delete(save=False)
    item.file = ""
    item.save()
    total = transfer.totals(counts)
    record(request, AuditLog.Action.UPDATE, item, prenos="nastaveni", zdroj=item.source, **total)
    deleted = f", {total['smazane']} smazaných v genetice" if total["smazane"] else ""
    messages.success(request, f"Nastavení načteno z balíčku „{item.original_name}“: "
                              f"{total['nove']} nových a {total['zmenene']} změněných položek"
                              f"{deleted}, {total['beze_zmeny']} beze změny.")
    return redirect("transfer_settings")
