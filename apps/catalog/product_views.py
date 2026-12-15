"""
Produkty – Metodika testování → Produkty (dříve Druhy testů, docs/produkty.md).

Produkt je diagnostika, kterou laboratoř klientovi nabízí: co klient absolvuje,
co dostane a které testy (s ukazateli) se měří. Je zároveň oblastí odpovědnosti:
metodik nastavuje testy, ukazatele, MDC a popisy jen u produktů, za které odpovídá
(``Access.families`` jsou kódy produktů – totéž, co správce vidí v Kolegové → Přístup).

- Nový produkt založí kterýkoli účet s nastavením testů (metodik) a rovnou za něj
  odpovídá – jinak by do něj nemohl přidat test.
- Upravit (název, co klient absolvuje a dostane, volitelný modul), seřadit, přidat
  nebo odebrat test z jiného produktu a přidat nebo odebrat odpovědného metodika smí
  správce a metodik, který za produkt odpovídá. Změna odpovědnosti se zapíše do
  historie přístupu kolegy.
- Test patří do jednoho produktu – jeho metodik ho nastavuje. Do dalších produktů se
  test jen přidá (měří se i tam); přidání nedává právo test upravovat.
- Volitelný modul (laktát k zátěžovému testu) patří k jednomu samostatnému produktu;
  modul sám moduly nemá.
- Smazat jde jen produkt, do kterého žádný test ani ukazatel nepatří. Kód se po
  založení nemění, takže přejmenování nerozbije přístupy ani katalog.
- Z vnějšího vchodu (internet) se přístupy kolegů nemění: odpovědné metodiky určit,
  produkt smazat a – metodikovi s výběrem produktů – nový produkt založit jde jen
  z laboratoře. Upravit, seřadit a skládat testy jde i zvenku.

Ceny ani DPH tu nejsou: jde jen o diagnostiku a zprávu z ní.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Max
from django.shortcuts import redirect, render
from django.urls import reverse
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
    return redirect(reverse("products") + f"#produkt-{kind.code}")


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


def _tests_of(kind: TestKind, protocols: list, labels: dict, user, can_edit: bool) -> list:
    """Testy produktu (vlastní i přidané z jiných) s ukazateli; klíčové první."""
    shared = {p.pk for p in kind.shared_tests.all()}
    rows = []
    for p in protocols:
        own = p.family == kind.code
        if not own and p.pk not in shared:
            continue
        metrics = sorted(p.protocol_metrics.all(), key=lambda pm: (not pm.is_primary, pm.order))
        # klíčové vždy, ostatní do čtyř – zbytek jen počtem (celý seznam je v úpravě testu)
        shown = [pm for pm in metrics if pm.is_primary]
        shown += [pm for pm in metrics if not pm.is_primary][:max(0, SHOWN_METRICS - len(shown))]
        rest = [pm.metric.name for pm in metrics if pm not in shown]
        rows.append({
            "protocol": p, "own": own, "owner": labels.get(p.family, p.family),
            "metrics": [{"name": pm.metric.name, "key": pm.is_primary} for pm in shown],
            "more": len(rest), "more_names": ", ".join(rest),
            "editable": can_edit and access.family_allowed(user, p.family),
        })
    return rows


@login_required
def products(request):
    if request.method == "POST":
        return _post(request)
    org = request.user.organization
    labels = TestKind.labels()
    counts = dict(Protocol.objects.values_list("family").annotate(n=Count("pk")))
    metric_counts = dict(MetricDef.objects.values_list("family").annotate(n=Count("pk")))
    protocols = list(Protocol.objects.filter(is_active=True)
                     .prefetch_related("protocol_metrics__metric").order_by("name", "-version"))
    methodologists = _methodologists(org)
    # za všechny produkty: metodici s nastavením testů a „všemi produkty“ (jedna pravda)
    everywhere = access.Responsibility(org).all_families
    can_edit = setup.can_edit(request.user)
    kinds = _in_display_order(list(TestKind.objects.select_related("parent")
                                   .prefetch_related("shared_tests")))
    for kind in kinds:
        siblings = _siblings(kinds, kind)
        kind.prvni, kind.posledni = siblings[0] == kind, siblings[-1] == kind
        kind.testu = counts.get(kind.code, 0)
        kind.ukazatelu = metric_counts.get(kind.code, 0)
        kind.muze = may_manage(request.user, kind)
        kind.testy = _tests_of(kind, protocols, labels, request.user, can_edit)
        kind.moduly = [k for k in kinds if k.parent_id == kind.pk]
        kind.rodice = _parent_choices(kinds, kind)
        in_kind = {t["protocol"].pk for t in kind.testy}
        kind.k_pridani = [p for p in protocols if p.pk not in in_kind]
        kind.odpovidaji = [u for u in methodologists if _restricted(u)
                           and kind.code in (u.access.families or [])]
        kind.kandidati = [u for u in methodologists if _restricted(u)
                          and kind.code not in (u.access.families or [])]
    outer = entrance.is_outer()
    from .responsibility import test_lane

    return render(request, "catalog/products.html", {
        "kinds": kinds, "everywhere": everywhere, "is_admin": access.manage(request.user),
        "can_edit": can_edit, "steps": test_lane(request.user),
        "parents_new": _parent_choices(kinds, None),
        "may_create": can_edit and not (outer and _gets_kind(request.user)),
        "novy_jen_v_laboratori": can_edit and outer and _gets_kind(request.user),
        "pristupy_jen_v_laboratori": outer})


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
def _post(request):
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
        messages.success(request, f"Produkt „{name}“ založen."
                         + (" Odpovídáte za něj – můžete do něj přidávat testy." if own else ""))
        return _anchor(kind)

    kind = TestKind.objects.filter(code=request.POST.get("produkt", "")).first()
    if kind is None:
        messages.error(request, "Produkt nebyl nalezen.")
        return back
    if not may_manage(request.user, kind):
        messages.error(request, f"Produkt „{kind.name}“ upravuje správce nebo metodik, "
                                "který za něj odpovídá.")
        return back
    anchor = _anchor(kind)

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
        protocol = Protocol.objects.filter(pk=request.POST.get("test") or 0).first()
        if protocol is None:
            messages.error(request, "Vyberte test.")
            return anchor
        if protocol.family == kind.code:
            messages.info(request, f"Test „{protocol.name}“ do produktu {kind.name} patří – "
                                   "jinam ho přesunete v úpravě testu (Patří do produktu).")
            return anchor
        if action == "pridat_test":
            kind.shared_tests.add(protocol)
            messages.success(request, f"Test „{protocol.name}“ se měří i v produktu "
                                      f"{kind.name}. Nastavuje ho dál metodik produktu "
                                      f"{protocol.family_label}.")
        else:
            kind.shared_tests.remove(protocol)
            messages.success(request, f"Test „{protocol.name}“ už v produktu {kind.name} "
                                      "není.")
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
        used = (Protocol.objects.filter(family=kind.code).count()
                + MetricDef.objects.filter(family=kind.code).count())
        if used:
            messages.error(request, f"Do produktu „{kind.name}“ patří testy nebo ukazatele "
                                    f"({used}) – nejdřív je přesuňte k jinému produktu.")
            return anchor
        if TestKind.objects.count() <= 1:
            messages.error(request, "Poslední produkt smazat nejde.")
            return anchor
        for profile in Access.objects.all():
            if kind.code in (profile.families or []):
                profile.families = [c for c in profile.families if c != kind.code]
                profile.save(update_fields=["families", "updated_at"])
        record(request, AuditLog.Action.DELETE, kind, produkt=kind.name)
        name = kind.name
        kind.delete()
        messages.success(request, f"Produkt „{name}“ smazán.")
        return back

    messages.error(request, "Neznámá akce.")
    return back
