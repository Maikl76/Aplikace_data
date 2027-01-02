"""
Testy (protokoly) – přehled, založení a úprava přímo v aplikaci.

Krok „Co se měří“ umí ukazatele načíst z ukázkového exportu přístroje
(``test_from_export``): aplikace je navrhne ze sloupců s čísly a po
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

from apps.core import access, modules
from apps.core.audit import record
from apps.core.models import AuditLog
from apps.reports.narrative import plural

from . import answers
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
    from .steps import catalog_status

    protocols = (Protocol.objects.annotate(pocet_metrik=Count("protocol_metrics", distinct=True))
                 .prefetch_related("battery_items__battery__sport", "protocol_metrics__metric")
                 .order_by("-is_active", "name"))
    can_edit = setup.can_edit(request.user)
    responsible = access.Responsibility(request.user.organization)
    status = catalog_status(request.user)
    # testy, které se měří (v produktech a v balíčcích) a nemají hlavní výsledek
    problems = {p.pk for p in status["no_key"] + status["no_metrics"]}
    from .membership import products_by_test

    in_products = products_by_test()           # testy jsou samostatné, produkty je vybírají
    mine = access.allowed_tests(request.user) if can_edit else set()
    for p in protocols:
        kinds = in_products.get(p.pk, [])
        p.produkty = kinds
        p.baterie = sorted({item.battery.label for item in p.battery_items.all()
                            if modules.used("sporty", item.battery.sport,
                                            request.user.organization)})
        p.editable = can_edit and (mine is None or p.pk in mine)
        p.metodici = ", ".join(responsible.for_products([k.code for k in kinds]))
        p.klicove = [pm.metric.name for pm in p.protocol_metrics.all() if pm.is_primary]
        p.bez_klicove = p.pk in problems

    return render(request, "catalog/tests.html", {
        "protocols": protocols, "can_edit": can_edit,
        })


# --- ukazatel z článku (Články → Doplnit do katalogu) ------------------------------------

ARTICLE_ROW = "clanek"     # klíč řádku nového ukazatele předvyplněného z článku


def _article_proposal(params):
    """
    (článek, index, návrh) z parametrů ``clanek`` a ``navrh`` – návrh nového
    ukazatele, který AI našla v článku a který v katalogu chybí. Návrh nemusí už
    existovat (článek mezitím uložili) – pak je návrh None a článek se jen naváže.
    """
    from apps.evidence.models import Article

    try:
        pk, index = int(params.get("clanek") or 0), int(params.get("navrh") or -1)
    except ValueError:
        return None
    article = Article.objects.filter(pk=pk).first() if pk else None
    if article is None:
        return None
    items = (((article.ai_draft or {}).get("temata") or {}).get("nove")) or []
    item = items[index] if 0 <= index < len(items) else None
    return article, index, item


def _article_row(item: dict, *, primary: bool) -> dict:
    """Řádek nové metriky formuláře testu předvyplněný z návrhu v článku."""
    direction = {"vyssi": Direction.HIGHER, "nizsi": Direction.LOWER}.get(item.get("lepsi"),
                                                                        Direction.NEUTRAL)
    return {**setup._row_dict(ARTICLE_ROW), "metric": "nova", "primary": primary,
            "new_name": (item.get("nazev") or "")[:120], "new_unit": (item.get("jednotka") or "")[:30],
            "new_dir": direction}


def _link_article(request, link, result) -> bool:
    """Po uložení testu: článek se naváže na nový ukazatel z jeho návrhu a návrh se označí."""
    from apps.evidence.views import can_edit as can_edit_articles

    article, index, item = link
    metric = result["metrics_by_key"].get(ARTICLE_ROW)
    if metric is None or not can_edit_articles(request.user):
        return False
    article.metrics.add(metric)
    article.protocols.add(result["protocol"])
    draft = article.ai_draft or {}
    items = (draft.get("temata") or {}).get("nove") or []
    if item is not None and 0 <= index < len(items):
        items[index] = {**items[index], "zalozeno": metric.pk, "zalozeno_nazev": metric.name}
        type(article).objects.filter(pk=article.pk).update(ai_draft=draft)
    record(request, AuditLog.Action.UPDATE, article, ukazatel_z_clanku=metric.name,
           test=result["protocol"].name)
    messages.success(request, f"Ukazatel „{metric.name}“ je v katalogu a článek je na něj "
                              "navázaný.")
    return True


def _product_choices(user, chosen) -> list[dict]:
    """Produkty k zaškrtnutí ve formuláři testu (produkt, pod ním jeho moduly)."""
    from .product_views import _in_display_order, may_manage

    return [{"code": k.code, "name": k.name, "modul": k.parent_id is not None,
             "checked": k.code in chosen, "muze": may_manage(user, k)}
            for k in _in_display_order(list(TestKind.objects.select_related("parent")))]


def _packages(user) -> list:
    """
    Balíčky, do kterých jde test zařadit. Balíček sportu, u kterého se balíčky nepoužívají (Co
    aplikace ukazuje), formulář neukazuje a uložení testu na něj nesahá.
    """
    return [b for b in _batteries(user).select_related("sport").order_by("sport__name", "category")
            if modules.used("sporty", b.sport, user.organization)]


def _form(request, protocol, *, data, rows, battery_ids, from_article=None):
    organization = request.user.organization
    labels = TestKind.labels()
    metrics = [{"id": str(m.pk), "label": f"{m.name} [{m.unit}]" if m.unit else m.name,
                "family": labels.get(m.family, m.family), "region": m.body_region,
                "unit": "" if m.unit == "-" else m.unit,
                "od": setup.span_field(m.plausible_min), "do": setup.span_field(m.plausible_max)}
               for m in setup.available_metrics(organization)]
    return render(request, "catalog/test_form.html", {
        "protocol": protocol, "data": data, "rows": rows, "metrics": metrics,
        "batteries": _packages(request.user), "battery_ids": {str(b) for b in battery_ids},
        "directions": Direction.choices,
        # ve kterých produktech test je – zaškrtnutím přidat, odškrtnutím odebrat
        "product_choices": _product_choices(request.user, data.get("produkty") or set()),
        "zpet_produkt": data.get("zpet_produkt", ""),
        "rules": MetricDef.TrialRule.choices, "sides": setup.SIDES, "modes": setup.MODES,
        "segments": setup.SEGMENTS, "regions": BodyRegion.choices,
        "demo_exports": _demo_exports(), "imports": _imports(request.user, protocol),
        # nový ukazatel z článku: (článek, index návrhu, návrh) – banner a skrytá pole
        "z_clanku": from_article,
        # co o výsledcích zpráva řekne (hlavní první) – vedlejší výsledky jsou jen tady
        "vysledky": [(pm.metric, pm.is_primary, answers.result_url(pm.metric, test=protocol))
                     for pm in protocol.protocol_metrics.select_related("metric").order_by(
                         "-is_primary", "order")] if protocol and protocol.pk else [],
        # zdůvodnění metodiky z článků: proč tento test, jak se měří, jak přesně měří
        "justification": _justification(protocol),
        # tréninkové zóny: odkaz jen u zátěžového testu (nebo u testu, který je už počítá)
        "zony": _zones_offer(protocol),
    })


# ukazatele, podle kterých se test pozná jako zátěžový (nabídne se nastavení zón)
ZONE_HINTS = {"vo2max", "vt1_power", "vt1_speed", "vt2_power", "vt2_speed", "hr_max",
              "lactate_max", "max_power", "max_speed"}


def _zones_offer(protocol) -> dict:
    if protocol is None or protocol.pk is None:
        return {"nabidnout": False, "zapnuto": False}
    on = bool(protocol.zones)
    offer = on or protocol.family == TestFamily.SPIROERGOMETRY or protocol.protocol_metrics.filter(
        metric__code__in=ZONE_HINTS).exists()
    return {"nabidnout": offer, "zapnuto": on}


def _justification(protocol):
    from apps.evidence.justifications import for_protocol

    return for_protocol(protocol) if protocol is not None and protocol.pk else None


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
    out += [{"name": d.name, "url": (reverse("device_edit", args=[d.pk]) + f"?test={protocol.pk}"
                                     if d.editable else ""),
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
            # V produktech (zaškrtávací políčka); starší formulář posílá jen family
            "produkty": set(post.getlist("produkty")),
            "produkty_vybrano": bool(post.get("produkty_vybrano")),
            "zpet_produkt": post.get("zpet_produkt", ""),
            "device": post.get("device", ""), "description": post.get("description", ""),
            "trials": whole("trials", 3, 1, 20),
            "rest": whole("rest", 0, 0, 3600) if rest else None,
            "rpe": bool(post.get("rpe")), "active": bool(post.get("active"))}


def _edit(request, protocol):
    if not setup.can_edit(request.user):
        messages.error(request, "Testy v katalogu nastavuje správce nebo metodik odpovědný "
                                "za produkt.")
        return redirect("test_list")
    if protocol is not None and not access.test_allowed(request.user, protocol):
        messages.error(request, f"Test „{protocol.name}“ není v žádném produktu, za který "
                                "odpovídáte – nastavuje ho metodik jeho produktu nebo správce.")
        return redirect("test_list")
    all_batteries = _packages(request.user)
    link = _article_proposal(request.POST if request.method == "POST" else request.GET)
    if request.method == "POST":
        data = _posted_data(request.POST)
        membership = _membership(request.user, protocol, data)
        data["produkty"] = membership["final"]
        if membership["error"]:
            messages.error(request, membership["error"])
            return _form(request, protocol, data=data, rows=setup.posted_rows(request.POST),
                         battery_ids=set(request.POST.getlist("baterie")), from_article=link)
        data["family"] = membership["family"]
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
                         battery_ids=chosen, from_article=link)
        saved = result["protocol"]
        for kind in membership["kinds"]:            # jen produkty, které účet smí skládat
            if kind.code in membership["final"]:
                kind.protocols.add(saved)
            else:
                kind.protocols.remove(saved)
        record(request, AuditLog.Action.CREATE if result["created"] else AuditLog.Action.UPDATE,
               saved, metrik=result["metrik"], novych_metrik=result["novych_metrik"],
               produkty=sorted(membership["final"]),
               **({"obvykle_rozmezi": result["rozmezi"]} if result["rozmezi"] else {}))
        count, new = result["metrik"], result["novych_metrik"]
        text = (f"Test „{saved.name}“ {'založen' if result['created'] else 'uložen'} "
                f"({count} {plural(count, 'ukazatel', 'ukazatele', 'ukazatelů')}")
        if new:
            text += f", z toho {new} {plural(new, 'nový', 'nové', 'nových')} v katalogu"
        text += ")."
        if result["odebrano"]:
            text += " Odebrané ukazatele se už nebudou zadávat; naměřená data zůstala."
        messages.success(request, text)
        if result["rozmezi"]:
            _check_stored(request, result["rozmezi"])
        if not any(row.primary for row in rows):
            messages.warning(request, f"Test „{saved.name}“ nemá hlavní výsledek – zpráva u něj "
                                      "nemá co vysvětlit. Zaškrtněte „hlavní výsledek“ "
                                      "u ukazatele, který ho má zastupovat.")
        linked = link is not None and _link_article(request, link, result)
        if device := _prepare_import(request, result):
            messages.info(request, f"Zbývá přístroj {device.name}: zkontrolujte, co je ve "
                                   "sloupcích, a uložte. Příště aplikace jeho soubory pozná sama.")
            return redirect(reverse("device_edit", args=[device.pk]) + "?test=novy")
        if link is not None:
            if not linked:
                messages.info(request, "Ukazatel z článku nepřibyl – článek zůstal beze změny.")
            return redirect("article_findings", pk=link[0].pk)
        if TestKind.objects.filter(code=data["zpet_produkt"]).exists():   # Nový test v produktu
            return redirect(reverse("product_detail", args=[data["zpet_produkt"]]) + "?krok=2")
        return redirect("test_list")

    if protocol is None:
        chosen_kind = request.GET.get("produkt", "")      # Nový test v produktu (Produkty)
        exists = TestKind.objects.filter(code=chosen_kind).exists()
        data = {"name": "", "family": chosen_kind if exists else TestKind.default_code(),
                "produkty": {chosen_kind} if exists else _only_product(request.user),
                "zpet_produkt": chosen_kind if exists else "",
                "device": "", "description": "",
                "trials": 3, "rest": None, "rpe": False, "active": True}
        rows = [{**setup._row_dict("0"), "primary": True}]
        battery_ids = set()
        if battery := request.GET.get("baterie"):
            battery_ids = {battery}
    else:
        data = {"name": protocol.name, "family": protocol.family, "device": protocol.device,
                "produkty": set(protocol.products.values_list("code", flat=True)),
                "zpet_produkt": request.GET.get("produkt", ""),
                "description": protocol.description, "trials": protocol.default_trials,
                "rest": protocol.rest_seconds, "rpe": protocol.rpe_after,
                "active": protocol.is_active}
        rows = setup.rows_for(protocol)
        battery_ids = {b.battery_id for b in protocol.battery_items.all()}
    if link is not None:
        article, index, item = link
        if item is None or item.get("zalozeno"):
            messages.info(request, "Návrh ukazatele z článku už není k dispozici (článek mezitím "
                                   "uložili, nebo ukazatel už založili).")
            link = None
        elif protocol is None:
            name = (item.get("mereni") or item.get("nazev") or "")[:200]
            data["name"] = name[:1].upper() + name[1:]
            if TestKind.objects.filter(code=item.get("druh")).exists():
                data["family"] = item["druh"]
                data["produkty"] = data["produkty"] | {item["druh"]}
            rows = [_article_row(item, primary=True)]
        else:
            rows = rows + [_article_row(item, primary=False)]
    return _form(request, protocol, data=data, rows=rows, battery_ids=battery_ids,
                 from_article=link)


def _check_stored(request, names: list[str]) -> None:
    """Změna obvyklého rozmezí platí i pro čísla, která už v aplikaci jsou."""
    from apps.measurements import unusual

    changed = unusual.refresh()
    text = f"Obvyklé rozmezí se změnilo ({', '.join(names)})."
    if changed:
        text += (f" Podle něj se {plural(changed, 'změnilo', 'změnila', 'změnilo')} {changed} "
                 f"{plural(changed, 'uložené číslo', 'uložená čísla', 'uložených čísel')}: co do "
                 "rozmezí patří, se počítá, ostatní čeká na potvrzení.")
    messages.info(request, text)


def _only_product(user) -> set:
    """Nový test: metodik, který odpovídá za jediný produkt, ho má rovnou zaškrtnutý."""
    mine = access.families(user)
    if mine is None or len(mine) != 1:
        return set()
    return set(mine) & set(TestKind.objects.values_list("code", flat=True))


def _membership(user, protocol, data) -> dict:
    """
    Ve kterých produktech test bude: zaškrtnuté produkty, které účet smí skládat; ostatní
    zůstanou, jak jsou. Metodik musí nechat aspoň jeden svůj produkt – jinak by test dál
    nastavovat nemohl. Vrací {final, kinds (smí skládat), family (výchozí produkt), error}.
    """
    from .product_views import _in_display_order, may_manage

    kinds = _in_display_order(list(TestKind.objects.all()))
    codes = {k.code for k in kinds}
    manageable = [k for k in kinds if may_manage(user, k)]
    allowed = {k.code for k in manageable}
    current = set(protocol.products.values_list("code", flat=True)) if protocol else set()
    if data["produkty_vybrano"]:
        wanted = data["produkty"] & codes
    else:                       # starší formulář: jeden produkt („Patří do produktu“)
        wanted = current | ({data["family"]} & codes)
    final = (current - allowed) | (wanted & allowed)
    mine = access.families(user)
    error = ""
    if mine is not None and not final & mine:
        error = ("Zaškrtněte aspoň jeden produkt, za který odpovídáte – jinak byste test "
                 "nemohli dál nastavovat.")
    if protocol is not None:
        family = protocol.family                     # výchozí produkt se nemění
    else:
        family = next((k.code for k in kinds if k.code in final), None) or (
            data["family"] if data["family"] in codes else TestKind.default_code(TestFamily.OTHER))
    return {"final": final, "kinds": manageable, "family": family, "error": error}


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
        return JsonResponse({"chyba": "Testy nastavuje správce nebo metodik odpovědný za "
                                      "produkt."}, status=403)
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
    return JsonResponse({"soubor": filename, "skupiny": data["groups"], "identita": identity})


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
