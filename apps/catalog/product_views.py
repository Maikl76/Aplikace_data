"""
Produkty – Metodika testování → Produkty (docs/produkty.md).

Produkt je diagnostika, kterou laboratoř klientovi nabízí: co klient absolvuje, co
dostane a které testy se měří. Testy jsou samostatné (Metodika testování → Testy);
produkt je jen jejich výběr (``TestKind.protocols``) a jeden test může být ve více
produktech. Přidání ani odebrání testu z produktu test nemění, nemaže ani nebere
naměřená data. Produkt je zároveň oblastí odpovědnosti: test (ukazatele, MDC, popisy)
nastavuje správce a metodik, který odpovídá za některý produkt, ve kterém test je
(``Access.families`` = kódy produktů, totéž co v Kolegové → Přístup).

Stránky:
- přehled ``/sporty/produkty/`` – tabulka: produkt, co klient dostane, testy, kdo
  odpovídá, tlačítka Otevřít a Smazat; nahoře Nový produkt, šipkami pořadí;
- stránka produktu ``/sporty/produkty/<kód>/`` – Pro klienta (název, co absolvuje, co
  dostane, volitelný modul), Testy v produktu (Odebrat, Přidat test, Nový test), Kdo za
  produkt odpovídá.

Kdo co smí:
- nový produkt založí účet s nastavením testů (metodik) a rovnou za něj odpovídá;
- upravit, seřadit, přidávat a odebírat testy, určit odpovědné a smazat smí správce
  a metodik, který za produkt odpovídá;
- smazat jde produkt vždy (s potvrzením): testy, ukazatele i naměřená data zůstanou,
  šablony zpráv produktu se smažou, jeho moduly se stanou samostatnými produkty,
  testovací dny si ho přestanou pamatovat a vydané zprávy se nemění;
- z vnějšího vchodu (internet) se přístupy kolegů nemění: odpovědné metodiky určit,
  produkt smazat a – metodikovi s výběrem produktů – nový produkt založit jde jen
  z laboratoře.

Ceny ani DPH tu nejsou: jde jen o diagnostiku a zprávu z ní.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Max
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.text import slugify

from apps.core import access, entrance
from apps.core.audit import record
from apps.core.models import Access, AuditLog, Role, User

from . import protocol_setup as setup
from .models import MetricDef, Protocol, TestKind


def may_manage(user, kind: TestKind) -> bool:
    """Správce, nebo metodik s nastavením testů, který za produkt odpovídá."""
    return access.manage(user) or (setup.can_edit(user)
                                   and access.family_allowed(user, kind.code))


def _new_code(name: str) -> str:
    base = slugify(name)[:20].strip("-") or "produkt"
    code, n = base, 2
    while TestKind.objects.filter(code=code).exists():
        suffix = f"-{n}"
        code, n = base[:20 - len(suffix)] + suffix, n + 1
    return code


def _methodologists(organization):
    return list(User.objects.filter(organization=organization, role=Role.METHODOLOGIST,
                                    is_active=True)
                .select_related("access").order_by("last_name", "first_name", "username"))


def _name(user) -> str:
    return user.get_full_name() or user.get_username()


def _restricted(user) -> bool:
    """Metodik s výběrem produktů (ne „všechny produkty“) a s nastavením testů."""
    profile = getattr(user, "access", None)
    return (profile is not None and not profile.all_families
            and access.can(user, "settings_tests"))


def _gets_kind(user) -> bool:
    """Dostane účet nový produkt do svého rozsahu? (Metodik s výběrem produktů ano.)"""
    profile = access.profile(user)
    return profile is not None and not profile.all_families


def _set_kind(request, target, kind: TestKind, *, add: bool, why: str) -> bool:
    """Přidá nebo odebere produkt v rozsahu kolegy; zapíše do historie jeho přístupu."""
    profile = access.profile(target)
    if profile is None or profile.all_families:
        return False
    codes = list(profile.families or [])
    if add == (kind.code in codes):
        return False
    codes = codes + [kind.code] if add else [c for c in codes if c != kind.code]
    profile.families = codes
    profile.updated_by = request.user
    profile.save(update_fields=["families", "updated_by", "updated_at"])
    access.forget(target)
    labels = TestKind.labels()
    record(request, AuditLog.Action.UPDATE, target, kolega=target.get_username(),
           nastaveni="pristup", produkty=[labels.get(c, c) for c in codes], zmena=why)
    return True


def _anchor(kind: TestKind):
    """Zpět na stránku produktu."""
    return redirect("product_detail", code=kind.code)


def _in_display_order(kinds: list) -> list:
    """Samostatné produkty v pořadí a hned pod každým jeho moduly (modul bez rodiče samostatně)."""
    ids = {k.pk for k in kinds}
    top = [k for k in kinds if k.parent_id is None or k.parent_id not in ids]
    shown = []
    for kind in top:
        shown.append(kind)
        shown.extend(k for k in kinds if k.parent_id == kind.pk)
    return shown


def _siblings(kinds: list, kind: TestKind) -> list:
    """Produkty, mezi kterými se šipkami posouvá: samostatné mezi sebou, moduly u rodiče."""
    ids = {k.pk for k in kinds}
    parent = kind.parent_id if kind.parent_id in ids else None
    return [k for k in kinds if (k.parent_id if k.parent_id in ids else None) == parent]


def _parent_choices(kinds: list, kind: TestKind | None) -> list:
    """Ke kterému produktu může být modul: samostatné produkty mimo sebe (jedna úroveň)."""
    if kind is not None and any(k.parent_id == kind.pk for k in kinds):
        return []                     # produkt s moduly sám modulem být nemůže
    return [k for k in kinds if k.parent_id is None and (kind is None or k.pk != kind.pk)]


SHOWN_METRICS = 4          # kolik ukazatelů testu stránka vypíše (klíčové vždy)


def _tests_of(kind: TestKind, user, can_edit: bool) -> list:
    """Testy v produktu s ukazateli (klíčové první) a zda je účet smí nastavovat."""
    mine = access.allowed_tests(user) if can_edit else set()
    rows = []
    for p in (kind.protocols.filter(is_active=True)
              .prefetch_related("protocol_metrics__metric").order_by("name", "-version")):
        metrics = sorted(p.protocol_metrics.all(), key=lambda pm: (not pm.is_primary, pm.order))
        # klíčové vždy, ostatní do čtyř – zbytek jen počtem (celý seznam je v úpravě testu)
        shown = [pm for pm in metrics if pm.is_primary]
        shown += [pm for pm in metrics if not pm.is_primary][:max(0, SHOWN_METRICS - len(shown))]
        rest = [pm.metric.name for pm in metrics if pm not in shown]
        rows.append({
            "protocol": p,
            "metrics": [{"name": pm.metric.name, "key": pm.is_primary} for pm in shown],
            "more": len(rest), "more_names": ", ".join(rest),
            "editable": can_edit and (mine is None or p.pk in mine),
        })
    return rows


def _usage(kinds) -> dict:
    """Co smazání produktu dotkne: {pk: {sablon, dnu}} – šablony zpráv a testovací dny."""
    from apps.measurements.models import TestSession
    from apps.reports.models import ReportTemplate

    templates = dict(ReportTemplate.objects.filter(product__in=kinds).values_list("product")
                     .annotate(n=Count("pk")))
    # testovací dny jsou data sportovců – z vnějšího vchodu se nepočítají (smazat jde stejně
    # jen z laboratoře)
    days = entrance.lab(lambda: dict(
        TestSession.products.through.objects.filter(testkind__in=kinds)
        .values_list("testkind").annotate(n=Count("pk"))), {})
    return {k.pk: {"sablon": templates.get(k.pk, 0), "dnu": days.get(k.pk, 0)} for k in kinds}


def _delete_warning(kind, usage: dict, modules: list) -> str:
    """Věta do potvrzení smazání: co zůstane a co zmizí."""
    text = (f"Smazat produkt {kind.name}? Testy, ukazatele i naměřená data zůstanou "
            "v Testech.")
    if usage["sablon"]:
        text += f" Smažou se šablony zpráv produktu ({usage['sablon']})."
    if usage["dnu"]:
        text += (f" Testovací dny, kde se produkt měřil ({usage['dnu']}), si ho přestanou "
                 "pamatovat; vydané zprávy se nemění.")
    if modules:
        text += " Jeho moduly (" + ", ".join(m.name for m in modules) + ") budou samostatné."
    return text


def _people(kind, methodologists):
    responsible = [u for u in methodologists if _restricted(u)
                   and kind.code in (u.access.families or [])]
    candidates = [u for u in methodologists if _restricted(u)
                  and kind.code not in (u.access.families or [])]
    return responsible, candidates


@login_required
def products(request):
    """Přehled produktů v tabulce; nový produkt."""
    if request.method == "POST":
        return _post(request)
    org = request.user.organization
    methodologists = _methodologists(org)
    # za všechny produkty: metodici s nastavením testů a „všemi produkty“ (jedna pravda)
    everywhere = access.Responsibility(org).all_families
    can_edit = setup.can_edit(request.user)
    kinds = _in_display_order(list(TestKind.objects.select_related("parent")
                                   .prefetch_related("protocols")))
    usage = _usage(kinds)
    outer = entrance.is_outer()
    for kind in kinds:
        siblings = _siblings(kinds, kind)
        kind.prvni, kind.posledni = siblings[0] == kind, siblings[-1] == kind
        kind.muze = may_manage(request.user, kind)
        kind.moduly = [k for k in kinds if k.parent_id == kind.pk]
        kind.testy = sorted((p for p in kind.protocols.all() if p.is_active),
                            key=lambda p: p.name.lower())
        kind.odpovidaji, _ = _people(kind, methodologists)
        kind.smazat_text = _delete_warning(kind, usage[kind.pk], kind.moduly)
    from .responsibility import test_lane

    return render(request, "catalog/products.html", {
        "kinds": kinds, "everywhere": everywhere, "is_admin": access.manage(request.user),
        "can_edit": can_edit, "steps": test_lane(request.user),
        "parents_new": _parent_choices(kinds, None),
        "may_create": can_edit and not (outer and _gets_kind(request.user)),
        "novy_jen_v_laboratori": can_edit and outer and _gets_kind(request.user),
        "pristupy_jen_v_laboratori": outer})


@login_required
def product_detail(request, code):
    """Stránka produktu: pro klienta, testy v produktu, kdo za produkt odpovídá."""
    kind = TestKind.objects.select_related("parent").filter(code=code).first()
    if kind is None:
        raise Http404("Produkt nebyl nalezen.")
    if request.method == "POST":
        return _post(request, kind)
    from apps.measurements import planning

    org = request.user.organization
    can_edit = setup.can_edit(request.user)
    kinds = list(TestKind.objects.all())
    tests = _tests_of(kind, request.user, can_edit)
    inside = {t["protocol"].pk for t in tests} | set(kind.protocols.values_list("pk", flat=True))
    methodologists = _methodologists(org)
    responsible, candidates = _people(kind, methodologists)
    modules = [k for k in kinds if k.parent_id == kind.pk]
    return render(request, "catalog/product.html", {
        "kind": kind, "tests": tests, "muze": may_manage(request.user, kind),
        "can_edit": can_edit,
        "to_add": [p for p in planning.protocol_choices(org) if p.pk not in inside],
        "modules": modules, "parents": _parent_choices(kinds, kind),
        "responsible": responsible, "candidates": candidates,
        "everywhere": access.Responsibility(org).all_families,
        "is_admin": access.manage(request.user),
        "smazat_text": _delete_warning(kind, _usage([kind])[kind.pk], modules),
        "pristupy_jen_v_laboratori": entrance.is_outer()})


def _texts(request) -> dict:
    post = request.POST
    return {"name": post.get("name", "").strip()[:80],
            "description": post.get("description", "").strip()[:2000],
            "output": post.get("output", "").strip()[:2000]}


def _parent(request, kind: TestKind | None):
    """(rodič nebo None, chyba) z formuláře – jen samostatný produkt, jedna úroveň."""
    code = request.POST.get("parent", "")
    if not code:
        return None, ""
    parent = TestKind.objects.filter(code=code).first()
    kinds = list(TestKind.objects.all())
    if parent is None or parent not in _parent_choices(kinds, kind):
        return None, ("Volitelný modul patří k samostatnému produktu; produkt, který sám "
                      "moduly má, modulem být nemůže.")
    return parent, ""


@transaction.atomic
def _post(request, kind: TestKind | None = None):
    back = redirect("products")
    action = request.POST.get("akce", "")
    if action == "novy":
        texts = _texts(request)
        name = texts["name"]
        if not setup.can_edit(request.user):
            messages.error(request, "Nový produkt zakládá metodik s nastavením testů nebo "
                                    "správce.")
            return back
        if not name:
            messages.error(request, "Napište název produktu.")
            return back
        if TestKind.objects.filter(name__iexact=name).exists():
            messages.info(request, f"Produkt „{name}“ už existuje.")
            return back
        if entrance.is_outer() and _gets_kind(request.user):
            messages.error(request, "Nový produkt založte z počítače v laboratoři: rovnou "
                                    "za něj odpovídáte a přístupy se z internetu nemění.")
            return back
        parent, error = _parent(request, None)
        if error:
            messages.error(request, error)
            return back
        order = (TestKind.objects.aggregate(m=Max("order"))["m"] or 0) + 1
        kind = TestKind.objects.create(code=_new_code(name), order=order, parent=parent,
                                       **texts)
        record(request, AuditLog.Action.CREATE, kind, produkt=name,
               modul_k=parent.name if parent else "")
        own = _set_kind(request, request.user, kind, add=True,
                        why=f"založil produkt {name} a odpovídá za něj")
        messages.success(request, f"Produkt „{name}“ založen – teď do něj přidejte testy."
                         + (" Odpovídáte za něj." if own else ""))
        return _anchor(kind)

    if kind is None:
        kind = TestKind.objects.filter(code=request.POST.get("produkt", "")).first()
    if kind is None:
        messages.error(request, "Produkt nebyl nalezen.")
        return back
    if not may_manage(request.user, kind):
        messages.error(request, f"Produkt „{kind.name}“ upravuje správce nebo metodik, "
                                "který za něj odpovídá.")
        return back
    # šipky pořadí jsou v přehledu – tam se i vrací
    anchor = back if request.POST.get("zpet") == "prehled" else _anchor(kind)

    if action == "upravit":
        texts = _texts(request)
        if not texts["name"]:
            messages.error(request, "Napište název produktu.")
            return anchor
        if TestKind.objects.filter(name__iexact=texts["name"]).exclude(pk=kind.pk).exists():
            messages.error(request, f"Produkt „{texts['name']}“ už existuje.")
            return anchor
        parent, error = _parent(request, kind)
        if error:
            messages.error(request, error)
            return anchor
        changed = {key: value for key, value in {**texts, "parent": parent}.items()
                   if getattr(kind, key) != value}
        if changed:
            old_name = kind.name
            for key, value in changed.items():
                setattr(kind, key, value)
            kind.save(update_fields=[*changed, "updated_at"])
            labels = {"name": "název", "description": "co klient absolvuje",
                      "output": "co klient dostane", "parent": "volitelný modul"}
            record(request, AuditLog.Action.UPDATE, kind, produkt=kind.name,
                   drive=old_name if "name" in changed else "",
                   zmeneno=[labels[key] for key in changed])
            messages.success(request, f"Produkt „{kind.name}“ uložen.")
        return anchor

    if action in ("nahoru", "dolu"):
        kinds = list(TestKind.objects.all())
        siblings = _siblings(kinds, kind)
        i = siblings.index(kind)
        j = i - 1 if action == "nahoru" else i + 1
        if 0 <= j < len(siblings):
            a, b = siblings[i], siblings[j]
            ia, ib = kinds.index(a), kinds.index(b)
            kinds[ia], kinds[ib] = b, a
            # pořadí znovu od jedničky, jak se produkty ukazují (moduly pod svým produktem)
            for order, item in enumerate(_in_display_order(kinds), start=1):
                if item.order != order:
                    item.order = order
                    item.save(update_fields=["order", "updated_at"])
        return anchor

    if action in ("pridat_test", "odebrat_test"):
        from apps.measurements import planning

        protocol = Protocol.objects.filter(pk=request.POST.get("test") or 0).first()
        if protocol is None:
            messages.error(request, "Vyberte test.")
            return anchor
        if action == "pridat_test":
            offered = {p.pk for p in planning.protocol_choices(request.user.organization)}
            if protocol.pk not in offered:
                messages.error(request, f"Test „{protocol.name}“ pracoviště neměří (je "
                                        "vypnutý nebo patří jinému pracovišti).")
                return anchor
            kind.protocols.add(protocol)
            messages.success(request, f"Test „{protocol.name}“ je v produktu {kind.name}.")
        else:
            kind.protocols.remove(protocol)
            messages.success(request, f"Test „{protocol.name}“ už v produktu {kind.name} "
                                      "není. Test sám i naměřená data zůstávají v Testech.")
        record(request, AuditLog.Action.UPDATE, kind, produkt=kind.name,
               **{"pridan_test" if action == "pridat_test" else "odebran_test": protocol.name})
        return anchor

    if action in ("pridat", "odebrat", "smazat") and entrance.is_outer():
        messages.error(request, ("Smazat produkt " if action == "smazat"
                                 else "Určit odpovědného metodika ") + entrance.LAB_ONLY_ACCESS)
        return anchor

    if action in ("pridat", "odebrat"):
        target = User.objects.filter(pk=request.POST.get("kolega") or 0,
                                     organization=request.user.organization,
                                     role=Role.METHODOLOGIST, is_active=True).first()
        if target is None or not _restricted(target):
            messages.error(request, "Vyberte metodika s nastavením testů a výběrem produktů.")
            return anchor
        add = action == "pridat"
        who = request.user.get_full_name() or request.user.get_username()
        changed = _set_kind(request, target, kind, add=add,
                            why=(f"produkt {kind.name} " + ("přidal " if add else "odebral ")
                                 + who))
        if changed:
            messages.success(request, (f"{_name(target)} teď odpovídá za {kind.name}." if add
                                       else f"{_name(target)} už za {kind.name} neodpovídá."))
        return anchor

    if action == "smazat":
        return _delete(request, kind)

    messages.error(request, "Neznámá akce.")
    return back


def _delete(request, kind: TestKind):
    """
    Smazání produktu: testy, ukazatele i naměřená data zůstanou; šablony zpráv produktu
    se smažou, moduly osamostatní, testovací dny ho přestanou pamatovat. Kdo za produkt
    odpovídal, ten kód ztratí z přístupu. Testy a ukazatele, které v produktu vznikly,
    dostanou za výchozí produkt jiný produkt, ve kterém jsou (metodika v Souvislostech).
    """
    from .membership import products_by_metric, products_by_test

    usage = _usage([kind])[kind.pk]
    tests = list(kind.protocols.all())
    for profile in Access.objects.all():
        if kind.code in (profile.families or []):
            profile.families = [c for c in profile.families if c != kind.code]
            profile.save(update_fields=["families", "updated_at"])
    name, code = kind.name, kind.code
    record(request, AuditLog.Action.DELETE, kind, produkt=name, testu=len(tests),
           sablon_zprav=usage["sablon"], testovacich_dnu=usage["dnu"])
    kind.delete()
    # výchozí produkt testů a ukazatelů ze smazaného produktu: jiný produkt, kde jsou
    others = products_by_test(Protocol.objects.filter(family=code).values_list("pk", flat=True))
    for protocol in Protocol.objects.filter(family=code):
        if others.get(protocol.pk):
            protocol.family = others[protocol.pk][0].code
            protocol.save(update_fields=["family", "updated_at"])
    metric_ids = MetricDef.objects.filter(family=code).values_list("pk", flat=True)
    by_metric = products_by_metric(metric_ids)
    for metric in MetricDef.objects.filter(family=code):
        if by_metric.get(metric.pk):
            metric.family = by_metric[metric.pk][0].code
            metric.save(update_fields=["family", "updated_at"])
    messages.success(request, f"Produkt „{name}“ smazán. Testy z něj ({len(tests)}) zůstávají "
                              "v Testech.")
    return redirect("products")
