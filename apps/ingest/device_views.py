"""
Přístroje: přidání exportu z dalšího přístroje bez programování.

Jedna stránka se třemi otázkami – z jakého je přístroje, který test měří, co je ve sloupcích –
slouží na všechno: soubor, který čeká v Importu (explain.py), nový přístroj podle ukázkového
souboru i úpravu přístroje, který už aplikace zná. Vedle je vidět, jak aplikace přečte první
řádek.

Ukázkové řádky (jsou v nich jména) se drží jen v relaci prohlížeče a po uložení se zahodí;
přístroj si pamatuje jen názvy sloupců. Kdo jména klientů vidět nesmí, uvidí místo nich tečky.
"""

import re
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.catalog.models import DeviceFormat, Direction, ImportProfile, Protocol
from apps.core.audit import record
from apps.core.models import AuditLog

from . import device_setup as setup
from . import explain
from .models import ImportBatch

# Co může být ve sloupci kromě naměřené hodnoty: (pole přístroje, popisek v nabídce)
ROLES = [
    ("name_column", "jméno a příjmení"),
    ("first_name_column", "křestní jméno"),
    ("last_name_column", "příjmení"),
    ("id_column", "číslo klienta v přístroji"),
    ("date_column", "den měření"),
    ("time_column", "čas měření"),
    ("birth_column", "datum narození"),
    ("sex_column", "pohlaví"),
]
ROLE_FIELDS = {code for code, _ in ROLES}
# popisky pro formulář testu (Načíst z exportu přístroje)
IDENTITY_LABELS = [(code, label[0].upper() + label[1:], "") for code, label in ROLES]
SEGMENTS = ["paze", "noha", "trup", "hlava"]
SESSION_SAMPLE = "pristroj_vzor"
HIDDEN = "•••"


NEW_TEST = "novy"            # ?test=novy: přístroj zakládá formulář nového testu


def _back(request, test: str | None = None) -> str:
    """
    Kam zpět a po uložení: k testu, ze kterého se přišlo (``?test=``), po založení testu na
    Testy, jinak na seznam přístrojů.
    """
    test = request.GET.get("test", "") if test is None else str(test)
    if test == NEW_TEST:
        return reverse("test_list")
    if test.isdigit() and _protocols(request.user).filter(pk=test).exists():
        return reverse("test_edit", args=[test])
    return reverse("device_list")


def _again(name: str, request, *args) -> str:
    """Další stránka přístroje, která si pamatuje, odkud se přišlo."""
    test = request.GET.get("test", "")
    return reverse(name, args=args) + (f"?{urlencode({'test': test})}" if test else "")


def can_edit(user) -> bool:
    """Přístroje nastavuje správce nebo metodik (přístup účtu: testy a přístroje, produkty)."""
    from apps.core import access

    return access.can(user, "settings_tests")


def _devices(user):
    return DeviceFormat.objects.filter(
        Q(organization=user.organization) | Q(organization__isnull=True))


def _protocols(user):
    """Testy, ke kterým smí účet přidat přístroj – jen testy v produktech, za které odpovídá."""
    from apps.core import access

    protocols = Protocol.objects.filter(is_active=True).order_by("name")
    allowed = access.allowed_tests(user)
    return protocols if allowed is None else protocols.filter(pk__in=allowed)


def _device(request, pk):
    """
    Přístroj k úpravě, nebo None. Uložení přístroje mění test (přidá k němu
    nové metriky) – smí ho jen ten, kdo za produkt odpovídá.
    """
    from apps.core import access

    device = get_object_or_404(_devices(request.user).select_related("protocol"), pk=pk)
    if not access.test_allowed(request.user, device.protocol):
        messages.error(request, f"Přístroj „{device.name}“ importuje do testu "
                                f"{device.protocol.name} – za žádný produkt, ve kterém test je, "
                                "neodpovídáte.")
        return None
    return device


def _session_key(device) -> str:
    return f"pristroj_vzorek_{device.pk}"


def _denied(request):
    messages.error(request, "Přístroje nastavuje správce nebo metodik s nastavením testů "
                            "(Nastavení → Kolegové).")
    return redirect("dashboard")


# --- stránka se třemi otázkami ---------------------------------------------------------------

def _metric_label(metric) -> str:
    return f"{metric.name} [{metric.unit}]" if metric.unit else metric.name


def _suggested(layout, protocol, metrics) -> dict[int, dict]:
    """Návrh pro každý sloupec: co v něm je, strana, část těla a převod jednotek."""
    roles = {} if layout.builtin else {
        column: code for code, column in setup.suggest_identity(layout.sample()).items() if column}
    found = setup.suggest_columns(layout.header, protocol, metrics, skip=set(roles),
                                  own_only=layout.builtin)
    out = {}
    for i, column in enumerate(layout.header):
        if column in roles:
            out[i] = {"what": roles[column]}
        elif s := found.get(column):
            out[i] = {"what": str(s.metric.pk) if s.metric else "", "side": s.side,
                      "segment": s.segment, "factor": _factor_text(s.factor)}
    return out


def _saved(device) -> dict[int, dict]:
    """Uložené přiřazení přístroje; u nedokončeného to, co přineslo založení testu z exportu."""
    roles = {getattr(device, code): code for code in ROLE_FIELDS if getattr(device, code)}
    profile = device.profile()
    columns = {c.column: c for c in profile.columns.all()} if profile else {}
    out = {}
    for i, column in enumerate(device.columns_seen):
        if column in roles:
            out[i] = {"what": roles[column]}
        elif c := columns.get(column):
            out[i] = {"what": str(c.metric_id), "side": c.side, "segment": c.segment,
                      "factor": _factor_text(c.factor)}
    return out


def _posted(post, header) -> dict[int, dict]:
    return {i: {"what": post.get(f"c{i}", ""), "side": post.get(f"c{i}_side", ""),
                "segment": post.get(f"c{i}_segment", ""), "factor": post.get(f"c{i}_factor", "1"),
                "new_name": post.get(f"c{i}_new_name", ""),
                "new_unit": post.get(f"c{i}_new_unit", ""),
                "new_dir": post.get(f"c{i}_new_dir", "")} for i in range(len(header))}


def _read(chosen: dict, header, metrics, *, builtin: bool) -> tuple[dict, list, dict]:
    """Odpovědi z formuláře: (kdo a kdy, sloupce s hodnotami, {pole: chyba})."""
    identity, mappings, errors = {}, [], {}
    labels = dict(ROLES)
    taken: dict[tuple, str] = {}
    for i, column in enumerate(header):
        entry = chosen.get(i) or {}
        what = entry.get("what", "")
        if not column or not what:
            continue
        if what in ROLE_FIELDS:
            if what in identity:
                errors[f"c{i}"] = f"„{labels[what]}“ už je ve sloupci {identity[what]}."
            identity.setdefault(what, column)
            continue
        item = setup.Mapping(
            column=column, side=entry["side"] if entry.get("side") in ("L", "R") else "",
            segment=(entry.get("segment") or "")[:32], factor=setup.parse_factor(entry.get("factor")))
        if what == "nova":
            item.new_name = (entry.get("new_name") or "").strip()[:200]
            item.new_unit = (entry.get("new_unit") or "").strip()[:30]
            if (direction := entry.get("new_dir")) in Direction.values:
                item.new_direction = direction
            if not item.new_name:
                errors[f"c{i}"] = "Napište název nového ukazatele."
                continue
        else:
            item.metric = metrics.get(int(what)) if what.isdigit() else None
            if item.metric is None:
                continue
        key = (item.metric.pk if item.metric else (item.new_name.lower(), item.new_unit.lower()),
               item.side, item.segment.strip())
        if key in taken:
            errors[f"c{i}"] = (f"Stejný ukazatel už je ve sloupci {taken[key]}. Nechte jen jeden, "
                               "nebo je rozlište stranou či částí těla.")
            continue
        taken[key] = column
        mappings.append(item)
    if not builtin:
        if bool(identity.get("first_name_column")) != bool(identity.get("last_name_column")):
            errors["sloupce"] = "Vyberte křestní jméno i příjmení."
        elif not (identity.get("name_column") or identity.get("last_name_column")
                  or identity.get("id_column")):
            errors["sloupce"] = "Vyberte, ve kterém sloupci je jméno. Podle něj se pozná klient."
    if not mappings and "sloupce" not in errors:
        errors["sloupce"] = "Vyberte aspoň jeden sloupec s naměřenou hodnotou."
    return identity, mappings, errors


def _explain_page(request, layout, *, title, back, name="", protocol=None, chosen=None,
                  device=None, batch=None, errors=None, status=200):
    """Vykreslí stránku. ``chosen`` = odpovědi po sloupcích; bez nich návrhy."""
    from apps.core import access

    protocols = list(_protocols(request.user))
    organization = request.user.organization
    metrics = setup.all_metrics(organization)
    if (pk := request.GET.get("navrhy")) is not None and request.method == "GET":
        # po výběru testu: návrhy podle jeho ukazatelů (static/js/import.js)
        picked = next((p for p in protocols if str(p.pk) == pk), None)
        return JsonResponse({"sloupce": _suggested(layout, picked, metrics)})
    if chosen is None:
        chosen = _suggested(layout, protocol, metrics)
        if protocol is None:
            found = {int(entry["what"]) for entry in chosen.values() if entry["what"].isdigit()}
            protocol = explain.guess_protocol(found, protocols, layout.test_type)
            if protocol is not None:
                chosen = _suggested(layout, protocol, metrics)
    see_names = access.can(request.user, "names")
    columns = []
    for i, column in enumerate(layout.header):
        if not column:
            continue
        samples = [row[i] for row in layout.rows if i < len(row) and row[i]]
        numeric = any(setup.is_number(v) for v in samples)
        dated = any(re.match(r"\d{1,4}[./-]\s?\d{1,2}[./-]", v) for v in samples)
        if not (see_names or numeric or dated):
            samples = [HIDDEN] * len(samples)
        entry = chosen.get(i) or {}
        columns.append({
            "i": i, "name": column, "unit": setup.column_unit(column).lower(), "samples": samples,
            "what": entry.get("what", ""),
            "side": entry.get("side", ""), "segment": entry.get("segment", ""),
            "factor": entry.get("factor") or "1", "new_name": entry.get("new_name")
            or setup.proposed_name(column), "new_unit": entry.get("new_unit")
            or setup.column_unit(column), "new_dir": entry.get("new_dir") or Direction.NEUTRAL,
            "main": bool(numeric or dated or entry.get("what") or not layout.rows),
            "error": (errors or {}).get(f"c{i}", "")})
    own = {}
    for pk, metric in Protocol.objects.filter(pk__in=[p.pk for p in protocols]).exclude(
            protocol_metrics=None).values_list("pk", "protocol_metrics__metric"):
        own.setdefault(pk, []).append(metric)
    return render(request, "ingest/explain.html", {
        "layout": layout, "title": title, "back": back, "name": name, "protocol": protocol,
        "protocols": protocols, "columns": columns, "errors": errors or {},
        "roles": [] if layout.builtin else ROLES,
        "explain_data": {
            "test": str(protocol.pk) if protocol else "", "sloupce": columns, "vlastni": own,
            "prevody": {f"{a}>{b}": _factor_text(f) for (a, b), f in setup.FACTORS.items()},
            "ukazatele": [{"id": m.pk, "name": _metric_label(m), "short": m.name,
                           "unit": "" if m.unit == "-" else m.unit} for m in metrics]},
        "directions": Direction.choices, "segments": SEGMENTS, "device": device, "batch": batch,
        "z_testu": request.GET.get("test", ""),
    }, status=status)


def _answers(request, layout):
    """Společné čtení formuláře: (název, test, přiřazení, kdo a kdy, sloupce, chyby)."""
    protocols = _protocols(request.user)
    name = request.POST.get("name", "").strip()[:120]
    chosen = _posted(request.POST, layout.header)
    metrics = {m.pk: m for m in setup.all_metrics(request.user.organization)}
    identity, mappings, errors = _read(chosen, layout.header, metrics, builtin=layout.builtin)
    pk = request.POST.get("protocol", "")
    protocol = protocols.filter(pk=pk).first() if pk.isdigit() else None
    if protocol is None:
        errors["protocol"] = "Vyberte, který test to je."
    if not layout.builtin and not name:
        errors["name"] = "Napište, jak přístroji říkáte."
    return name, protocol, chosen, identity, mappings, errors


def _explained_batch(user, pk):
    """Soubor k vysvětlení: vlastní, nebo předaný metodikovi (toho samého pracoviště)."""
    batches = ImportBatch.objects.for_user(user) | explain.handed_over(user)
    return get_object_or_404(batches.select_related("raw_file", "uploaded_by"), pk=pk)


@login_required
def import_explain(request, pk):
    """Čekající soubor: tři otázky a rovnou se načte. Příště ho aplikace pozná sama."""
    from apps.core import access

    if not can_edit(request.user):
        return _denied(request)
    batch = _explained_batch(request.user, pk)
    back = reverse("import_list") if access.can(request.user, "measure") else reverse("device_list")
    try:
        if explain.already_known(batch):               # mezitím to vysvětlil někdo jiný
            if batch.status in ImportBatch.WAITING:
                return _load_and_go(request, batch, back)
            messages.info(request, "Tenhle soubor už aplikace zná.")
            return redirect(back)
        layout = explain.layout_of(batch, request.GET.get("typ", ""))
    except OSError:
        messages.error(request, f"Soubor {batch.raw_file.original_name} na disku chybí. Nahrajte "
                                "ho znovu.")
        return redirect(back)
    title = batch.raw_file.original_name
    if request.method != "POST":
        return _explain_page(request, layout, title=title, back=back, batch=batch)
    name, protocol, chosen, identity, mappings, errors = _answers(request, layout)
    if errors:
        return _explain_page(request, layout, title=title, back=back, batch=batch, name=name,
                             protocol=protocol, chosen=chosen, errors=errors, status=422)
    organization = request.user.organization
    if layout.builtin:
        saved = explain.save_builtin(layout, protocol=protocol, mappings=mappings,
                                     organization=organization)
        record(request, AuditLog.Action.CREATE, protocol, pristroj=layout.device_name,
               typ_testu=layout.test_type, **saved)
    else:
        device = setup.create_device(name=name, protocol=protocol, organization=organization,
                                     sample=layout.sample())
        saved = setup.save_device(device, identity=identity, mappings=mappings,
                                  organization=organization)
        record(request, AuditLog.Action.CREATE, device, **saved)
    return _load_and_go(request, batch, back)


def load_waiting(request, *, skip=None) -> None:
    """Po přidání přístroje nebo testu: načte i ostatní soubory, které na něj čekaly."""
    loaded = explain.load_waiting(request.user.organization, skip=skip)
    for batch, result in loaded:
        if result is not None:
            record(request, AuditLog.Action.CREATE, batch, **result)
    if loaded:
        names = ", ".join(batch.raw_file.original_name for batch, _ in loaded[:3])
        messages.info(request, f"Aplikace načetla i {'soubor' if len(loaded) == 1 else 'soubory'}, "
                               f"{'který' if len(loaded) == 1 else 'které'} na to "
                               f"{'čekal' if len(loaded) == 1 else 'čekaly'}: {names}"
                               f"{' a další' if len(loaded) > 3 else ''}.")


def _load_and_go(request, batch, back):
    """Vysvětlený soubor načte a otevře, co je na řadě: výsledek, zbylé otázky, nebo seznam."""
    from apps.core import access

    from . import services
    from .views import waiting_url, warn_names

    try:
        batch, result = explain.load_explained(batch)
    except services.ImportError_ as exc:
        messages.error(request, str(exc))
        return redirect(back)
    if result is not None:
        record(request, AuditLog.Action.CREATE, batch, **result)
    load_waiting(request, skip=batch.pk)
    if not access.can(request.user, "measure"):
        messages.success(request, "Hotovo, aplikace teď soubory z tohoto přístroje pozná sama. "
                         + ("Tenhle je uložený." if result is not None else
                            "Na zbytek odpoví ten, kdo soubor nahrál."))
        return redirect(back)
    if result is None and batch.status == ImportBatch.Status.PARSED:
        messages.success(request, "Hotovo, příště ho aplikace pozná sama. Zbývá zkontrolovat, "
                                  "co v souboru je.")
        return redirect("import_detail", pk=batch.pk)
    if result is None:
        return redirect(waiting_url(batch, request.user)
                        if batch.status in ImportBatch.WAITING else back)
    warn_names(request, result)
    return redirect(f"{reverse('import_list')}?hotovo={batch.pk}")


# --- přístroje -----------------------------------------------------------------------------------

@login_required
def device_list(request):
    """Přístroje a soubory předané k vysvětlení – i pro metodika, který data neimportuje."""
    if not can_edit(request.user):
        return _denied(request)
    from apps.core import access

    measure = access.can(request.user, "measure")
    waiting = [] if measure else explain.waiting(request.user, only_explain=True)
    return render(request, "ingest/devices.html", {
        "devices": device_cards(request.user), "waiting": waiting, "measure": measure})


@login_required
def device_new(request):
    """Nový přístroj podle ukázkového souboru: nahraje se jeden běžný export, pak tři otázky."""
    if not can_edit(request.user):
        return _denied(request)
    if request.method == "POST":
        upload = request.FILES.get("file")
        try:
            if upload is None:
                raise ValueError("Vyberte ukázkový soubor z přístroje.")
            sample = setup.read_sample(upload)
        except Exception as exc:  # poškozený soubor, jiný formát…
            messages.error(request, f"Soubor se nepodařilo přečíst: {exc}"
                           if upload is not None else str(exc))
            return redirect(_again("device_new", request))
        if (known := explain.device_of(request.user, sample)) is not None:
            messages.info(request, f"Soubory z tohoto přístroje aplikace už zná: {known.name}.")
            if _device(request, known.pk) is None:
                return redirect(_back(request))
            request.session[_session_key(known)] = sample.rows
            return redirect(_again("device_edit", request, known.pk))
        request.session[SESSION_SAMPLE] = {
            "header": sample.header, "rows": sample.rows, "header_row": sample.header_row,
            "soubor": upload.name}
        return redirect(_again("device_columns", request))
    return render(request, "ingest/device_new.html", {"back": _back(request)})


@login_required
def device_columns(request):
    """Tři otázky k ukázkovému souboru nového přístroje."""
    if not can_edit(request.user):
        return _denied(request)
    stored = request.session.get(SESSION_SAMPLE)
    if not stored:
        return redirect(_again("device_new", request))
    layout = explain.Layout(header=stored["header"], rows=stored["rows"],
                            header_row=stored["header_row"])
    page = {"title": stored["soubor"], "back": _again("device_new", request)}
    if request.method != "POST":
        test = request.GET.get("test", "")
        protocol = _protocols(request.user).filter(pk=test).first() if test.isdigit() else None
        return _explain_page(request, layout, protocol=protocol, **page)
    name, protocol, chosen, identity, mappings, errors = _answers(request, layout)
    if errors:
        return _explain_page(request, layout, name=name, protocol=protocol, chosen=chosen,
                             errors=errors, status=422, **page)
    device = setup.create_device(name=name, protocol=protocol, sample=layout.sample(),
                                 organization=request.user.organization)
    result = setup.save_device(device, identity=identity, mappings=mappings,
                               organization=request.user.organization)
    request.session.pop(SESSION_SAMPLE, None)
    record(request, AuditLog.Action.CREATE, device, **result)
    messages.success(request, f"Hotovo. Soubory z přístroje {device.name} teď aplikace pozná sama.")
    load_waiting(request)
    return redirect(_back(request))


@login_required
def device_edit(request, pk):
    if not can_edit(request.user):
        return _denied(request)
    if (device := _device(request, pk)) is None:
        return redirect(_back(request))
    layout = explain.Layout(header=list(device.columns_seen), header_row=device.header_row,
                            rows=request.session.get(_session_key(device)) or [])
    page = {"title": device.name, "back": _back(request), "device": device}
    if request.method != "POST":
        return _explain_page(request, layout, name=device.name, protocol=device.protocol,
                             chosen=_saved(device) or None, **page)
    name, protocol, chosen, identity, mappings, errors = _answers(request, layout)
    if errors:
        return _explain_page(request, layout, name=name, protocol=protocol, chosen=chosen,
                             errors=errors, status=422, **page)
    device.name, device.protocol = name, protocol
    result = setup.save_device(device, identity=identity, mappings=mappings,
                               organization=request.user.organization)
    request.session.pop(_session_key(device), None)
    record(request, AuditLog.Action.UPDATE, device, **result)
    messages.success(request, f"Uloženo. Soubory z přístroje {device.name} aplikace pozná sama.")
    load_waiting(request)
    return redirect(_back(request))


def _factor_text(value: float) -> str:
    return f"{value:g}".replace(".", ",")


@login_required
@require_POST
def device_sample(request, pk):
    """Nový ukázkový soubor – výrobce přidal nebo přejmenoval sloupce."""
    if not can_edit(request.user):
        return _denied(request)
    if (device := _device(request, pk)) is None:
        return redirect(_back(request))
    upload = request.FILES.get("file")
    if upload is None:
        messages.error(request, "Vyberte soubor.")
        return redirect(_again("device_edit", request, pk))
    try:
        sample = setup.read_sample(upload)
    except Exception as exc:
        messages.error(request, f"Soubor se nepodařilo přečíst: {exc}")
        return redirect(_again("device_edit", request, pk))
    gone = setup.update_sample(device, sample)
    request.session[_session_key(device)] = sample.rows
    if gone:
        messages.warning(request, "V novém souboru už nejsou sloupce: "
                         + ", ".join(f"„{c}“" for c in gone)
                         + ". Pokud je výrobce přejmenoval, přiřaďte nové názvy níže a uložte.")
    else:
        messages.info(request, "Ukázkový soubor načten. Zkontrolujte přiřazení a uložte.")
    return redirect(_again("device_edit", request, pk))


@login_required
@require_POST
def device_delete(request, pk):
    if not can_edit(request.user):
        return _denied(request)
    if (device := _device(request, pk)) is None:
        return redirect(_back(request))
    ImportProfile.objects.filter(device=device.adapter_code).delete()
    request.session.pop(_session_key(device), None)
    record(request, AuditLog.Action.DELETE, device)
    name = device.name
    device.delete()
    messages.info(request, f"Přístroj {name} je smazaný. Uložené výsledky z něj zůstaly.")
    return redirect(_back(request))


def device_cards(user) -> list:
    """Přístroje přidané průvodcem (stránka Import, formulář testu); ``editable`` = smí upravit."""
    from apps.core import access

    devices = list(_devices(user).select_related("protocol"))
    editable = can_edit(user)
    mine = access.allowed_tests(user) if editable else set()
    for device in devices:
        device.editable = editable and (mine is None or device.protocol_id in mine)
    return devices

