"""
Druhy testů – správa v Metodice testování (Testy → Druhy testů).

Druh testu třídí testy a je oblastí odpovědnosti: metodik nastavuje testy,
ukazatele, MDC a popisy jen u druhů, za které odpovídá (``Access.families``
jsou kódy druhů – totéž, co správce vidí v Kolegové → Přístup).

- Nový druh založí kterýkoli účet s nastavením testů (metodik) a rovnou za
  něj odpovídá – jinak by do něj nemohl přidat test.
- Přejmenovat, seřadit a přidat nebo odebrat odpovědného metodika smí
  správce a metodik, který za druh odpovídá. Změna odpovědnosti se zapíše
  do historie přístupu kolegy.
- Smazat jde jen druh, který žádný test ani ukazatel nepoužívá. Kód druhu
  se po založení nemění, takže přejmenování nerozbije přístupy ani katalog.
- Z vnějšího vchodu (internet) se přístupy kolegů nemění: odpovědné metodiky
  určit, druh smazat a – metodikovi s výběrem druhů – nový druh založit jde
  jen z laboratoře. Přejmenovat a seřadit jde i zvenku.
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
    """Správce, nebo metodik s nastavením testů, který za druh odpovídá."""
    return access.manage(user) or (setup.can_edit(user)
                                   and access.family_allowed(user, kind.code))


def _new_code(name: str) -> str:
    base = slugify(name)[:20].strip("-") or "druh"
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
    """Metodik s výběrem druhů (ne „všechny druhy testů“) a s nastavením testů."""
    profile = getattr(user, "access", None)
    return (profile is not None and not profile.all_families
            and access.can(user, "settings_tests"))


def _gets_kind(user) -> bool:
    """Dostane účet nový druh do svého rozsahu? (Metodik s výběrem druhů ano.)"""
    profile = access.profile(user)
    return profile is not None and not profile.all_families


def _set_kind(request, target, kind: TestKind, *, add: bool, why: str) -> bool:
    """Přidá nebo odebere druh v rozsahu kolegy; zapíše do historie jeho přístupu."""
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
           nastaveni="pristup", druhy_testu=[labels.get(c, c) for c in codes], zmena=why)
    return True


@login_required
def test_kinds(request):
    if request.method == "POST":
        return _post(request)
    org = request.user.organization
    counts = dict(Protocol.objects.values_list("family").annotate(n=Count("pk")))
    metric_counts = dict(MetricDef.objects.values_list("family").annotate(n=Count("pk")))
    methodologists = _methodologists(org)
    # za všechny druhy: metodici s nastavením testů a „všemi druhy“ (jedna pravda: Responsibility)
    everywhere = access.Responsibility(org).all_families
    kinds = list(TestKind.objects.all())
    for kind in kinds:
        kind.testu = counts.get(kind.code, 0)
        kind.ukazatelu = metric_counts.get(kind.code, 0)
        kind.muze = may_manage(request.user, kind)
        kind.odpovidaji = [u for u in methodologists if _restricted(u)
                           and kind.code in (u.access.families or [])]
        kind.kandidati = [u for u in methodologists if _restricted(u)
                          and kind.code not in (u.access.families or [])]
    outer = entrance.is_outer()
    may_create = setup.can_edit(request.user)
    from .responsibility import test_lane

    return render(request, "catalog/test_kinds.html", {
        "kinds": kinds, "everywhere": everywhere, "is_admin": access.manage(request.user),
        "steps": test_lane(request.user),
        "may_create": may_create and not (outer and _gets_kind(request.user)),
        "novy_jen_v_laboratori": may_create and outer and _gets_kind(request.user),
        "pristupy_jen_v_laboratori": outer})


@transaction.atomic
def _post(request):
    back = redirect("test_kinds")
    action = request.POST.get("akce", "")
    if action == "novy":
        name = request.POST.get("name", "").strip()[:80]
        if not setup.can_edit(request.user):
            messages.error(request, "Nový druh testu zakládá metodik s nastavením testů nebo "
                                    "správce.")
            return back
        if not name:
            messages.error(request, "Napište název druhu testu.")
            return back
        if TestKind.objects.filter(name__iexact=name).exists():
            messages.info(request, f"Druh testu „{name}“ už existuje.")
            return back
        if entrance.is_outer() and _gets_kind(request.user):
            messages.error(request, "Nový druh testu založte z počítače v laboratoři: rovnou "
                                    "za něj odpovídáte a přístupy se z internetu nemění.")
            return back
        order = (TestKind.objects.aggregate(m=Max("order"))["m"] or 0) + 1
        kind = TestKind.objects.create(code=_new_code(name), name=name, order=order)
        record(request, AuditLog.Action.CREATE, kind, druh=name)
        own = _set_kind(request, request.user, kind, add=True,
                        why=f"založil druh testu {name} a odpovídá za něj")
        messages.success(request, f"Druh testu „{name}“ založen."
                         + (" Odpovídáte za něj – můžete do něj přidávat testy." if own else ""))
        return redirect(reverse("test_kinds") + f"#druh-{kind.code}")

    kind = TestKind.objects.filter(code=request.POST.get("druh", "")).first()
    if kind is None:
        messages.error(request, "Druh testu nebyl nalezen.")
        return back
    if not may_manage(request.user, kind):
        messages.error(request, f"Druh testu „{kind.name}“ upravuje správce nebo metodik, "
                                "který za něj odpovídá.")
        return back
    anchor = redirect(reverse("test_kinds") + f"#druh-{kind.code}")

    if action == "prejmenovat":
        name = request.POST.get("name", "").strip()[:80]
        if not name:
            messages.error(request, "Napište nový název.")
        elif TestKind.objects.filter(name__iexact=name).exclude(pk=kind.pk).exists():
            messages.error(request, f"Druh testu „{name}“ už existuje.")
        elif name != kind.name:
            old, kind.name = kind.name, name
            kind.save(update_fields=["name", "updated_at"])
            record(request, AuditLog.Action.UPDATE, kind, druh=name, drive=old)
            messages.success(request, f"Přejmenováno: {old} → {name}.")
        return anchor

    if action in ("nahoru", "dolu"):
        kinds = list(TestKind.objects.all())
        i = kinds.index(kind)
        j = i - 1 if action == "nahoru" else i + 1
        if 0 <= j < len(kinds):
            kinds[i], kinds[j] = kinds[j], kinds[i]
            for order, item in enumerate(kinds, start=1):
                if item.order != order:
                    item.order = order
                    item.save(update_fields=["order", "updated_at"])
        return anchor

    if action in ("pridat", "odebrat", "smazat") and entrance.is_outer():
        messages.error(request, ("Smazat druh testu " if action == "smazat"
                                 else "Určit odpovědného metodika ") + entrance.LAB_ONLY_ACCESS)
        return anchor

    if action in ("pridat", "odebrat"):
        target = User.objects.filter(pk=request.POST.get("kolega") or 0,
                                     organization=request.user.organization,
                                     role=Role.METHODOLOGIST, is_active=True).first()
        if target is None or not _restricted(target):
            messages.error(request, "Vyberte metodika s nastavením testů a výběrem druhů.")
            return anchor
        add = action == "pridat"
        who = request.user.get_full_name() or request.user.get_username()
        changed = _set_kind(request, target, kind, add=add,
                            why=(f"druh testu {kind.name} " + ("přidal " if add else "odebral ")
                                 + who))
        if changed:
            messages.success(request, (f"{_name(target)} teď odpovídá za {kind.name}." if add
                                       else f"{_name(target)} už za {kind.name} neodpovídá."))
        return anchor

    if action == "smazat":
        used = (Protocol.objects.filter(family=kind.code).count()
                + MetricDef.objects.filter(family=kind.code).count())
        if used:
            messages.error(request, f"Druh testu „{kind.name}“ používají testy nebo ukazatele "
                                    f"({used}) – nejdřív je přesuňte k jinému druhu.")
            return anchor
        if TestKind.objects.count() <= 1:
            messages.error(request, "Poslední druh testu smazat nejde.")
            return anchor
        for profile in Access.objects.all():
            if kind.code in (profile.families or []):
                profile.families = [c for c in profile.families if c != kind.code]
                profile.save(update_fields=["families", "updated_at"])
        record(request, AuditLog.Action.DELETE, kind, druh=kind.name)
        name = kind.name
        kind.delete()
        messages.success(request, f"Druh testu „{name}“ smazán.")
        return back

    messages.error(request, "Neznámá akce.")
    return back
