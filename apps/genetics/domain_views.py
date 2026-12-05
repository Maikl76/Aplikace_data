"""
Oblasti genetiky v aplikaci: přidat, upravit, vypnout a zapnout, smazat.

Oblast určuje garanta karty a co zpráva v oblasti ukáže z měření. Výchozí
oblasti (seed.DOMAINS) aplikace při startu doplní, když chybí – smazat je
proto nejde, jen vypnout. Oblast, ve které jsou karty, nejde vypnout ani
smazat: karty by zůstaly bez garanta. Nejdřív se přesunou jinam (průvodce
kartou → krok Varianta → Oblast).
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Max, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify

from apps.catalog.models import MetricDef
from apps.core.audit import record
from apps.core.models import AuditLog

from . import seed
from .models import Domain, GeneVariant
from .views import _catalog, _denied, _is_admin

DEFAULT_CODES = {code for code, _, _ in seed.DOMAINS}
DENIED = "Oblasti genetiky nastavuje správce."


def is_default(domain) -> bool:
    return domain.organization_id is None and domain.code in DEFAULT_CODES


def _metrics(user):
    return (MetricDef.objects.filter(is_active=True)
            .filter(Q(organization__isnull=True) | Q(organization=user.organization))
            .order_by("family", "name"))


def _metric_groups(metrics, chosen: set) -> list[dict]:
    from apps.catalog.models import TestKind

    labels = TestKind.labels()
    groups: dict = {}
    for m in metrics:
        groups.setdefault(labels.get(m.family, m.family), []).append(
            {"metric": m, "checked": m.pk in chosen})
    return [{"name": name, "items": items} for name, items in groups.items()]


def _unique_code(name: str, organization) -> str:
    base = (slugify(name) or "oblast").replace("-", "_")[:56]
    code, n = base, 2
    while Domain.objects.filter(code=code, organization=organization).exists():
        code, n = f"{base}_{n}", n + 1
    return code


def _variants(domain) -> list:
    """Varianty oblasti s poslední kartou – jde-li upravit, přesun vede přímo do kroku Varianta."""
    variants = list(GeneVariant.objects.filter(domain=domain).order_by("order", "gene"))
    for variant in variants:
        variant.karta = variant.latest_card()
        variant.upravit = bool(variant.karta and variant.karta.is_editable)
    return variants


def _read(post, user, domain) -> tuple[dict, list[str]]:
    errors = []
    name = post.get("nazev", "").strip()[:120]
    if not name:
        errors.append("Napište název oblasti.")
    elif _catalog(Domain, user).filter(name__iexact=name).exclude(pk=getattr(domain, "pk", None)).exists():
        errors.append(f"Oblast „{name}“ už je – vyberte jiný název.")
    try:
        order = max(0, min(999, int(post.get("poradi") or 0)))
    except ValueError:
        order = 0
        errors.append("Pořadí je celé číslo.")
    allowed = {str(m.pk): m for m in _metrics(user)}
    data = {"name": name, "description": post.get("popis", "").strip(), "order": order,
            "uses_fatigue": bool(post.get("unava")),
            "metrics": [allowed[k] for k in post.getlist("ukazatele") if k in allowed]}
    return data, errors


@login_required
def domain_edit(request, pk=None):
    """Nová oblast (pk None), nebo úprava, vypnutí, zapnutí a smazání existující."""
    if not _is_admin(request.user):
        return _denied(request, DENIED)
    user = request.user
    domain = get_object_or_404(_catalog(Domain, user), pk=pk) if pk else None
    variants = _variants(domain) if domain else []

    if request.method == "POST":
        action = request.POST.get("akce", "ulozit")
        if domain is not None and action in ("vypnout", "smazat"):
            if variants:
                names = ", ".join(v.gene for v in variants[:6]) + (" …" if len(variants) > 6 else "")
                messages.error(request, f"V oblasti „{domain.name}“ jsou karty ({names}) – nejdřív "
                                        "je přesuňte do jiné oblasti (průvodce kartou → krok Varianta).")
                return redirect("genetics_domain_edit", pk=domain.pk)
            if action == "smazat":
                if is_default(domain):
                    messages.error(request, "Výchozí oblast smazat nejde – aplikace by ji při startu "
                                            "založila znovu. Vypněte ji.")
                    return redirect("genetics_domain_edit", pk=domain.pk)
                record(request, AuditLog.Action.DELETE, domain, genetika="oblast", oblast=domain.name)
                messages.success(request, f"Oblast „{domain.name}“ je smazaná.")
                domain.delete()
                return redirect("genetics_setup_guarantors")
            domain.is_active = False
            domain.save(update_fields=["is_active", "updated_at"])
            record(request, AuditLog.Action.UPDATE, domain, genetika="oblast", vypnuto=True)
            messages.success(request, f"Oblast „{domain.name}“ je vypnutá – nenabízí se u karet "
                                      "ani mezi garanty. Zapnout ji jde zase tady.")
            return redirect("genetics_setup_guarantors")
        if domain is not None and action == "zapnout":
            domain.is_active = True
            domain.save(update_fields=["is_active", "updated_at"])
            record(request, AuditLog.Action.UPDATE, domain, genetika="oblast", zapnuto=True)
            messages.success(request, f"Oblast „{domain.name}“ je zase zapnutá.")
            return redirect("genetics_setup_guarantors")

        data, errors = _read(request.POST, user, domain)
        if errors:
            for error in errors:
                messages.error(request, error)
            chosen = {m.pk for m in data["metrics"]}
            return _form(request, domain, data, chosen, variants)
        created = domain is None
        if created:
            reference = _catalog(Domain, user).filter(is_active=True).order_by("order", "pk").first()
            domain = Domain(organization=user.organization,
                            code=_unique_code(data["name"], user.organization),
                            # stejný režim měření ve zprávě jako ostatní oblasti (přepínač na stránce Genetika)
                            show_measurements=reference.show_measurements if reference else True)
        for field in ("name", "description", "order", "uses_fatigue"):
            setattr(domain, field, data[field])
        domain.metrics_seeded = True      # ukazatele volí správce – výchozí se už nevrátí
        domain.save()
        domain.metrics.set(data["metrics"])
        record(request, AuditLog.Action.CREATE if created else AuditLog.Action.UPDATE, domain,
               genetika="oblast", ukazatelu=len(data["metrics"]))
        messages.success(request, f"Oblast „{domain.name}“ je {'založená' if created else 'uložená'}."
                         + (" Vyberte jí garanta." if created else ""))
        return redirect("genetics_setup_guarantors")

    if domain is None:
        last = _catalog(Domain, user).aggregate(m=Max("order"))["m"] or 0
        data = {"name": "", "description": "", "order": last + 1, "uses_fatigue": False}
        chosen = set()
    else:
        data = {"name": domain.name, "description": domain.description, "order": domain.order,
                "uses_fatigue": domain.uses_fatigue}
        chosen = set(domain.metrics.values_list("pk", flat=True))
    return _form(request, domain, data, chosen, variants)


def _form(request, domain, data, chosen, variants):
    return render(request, "genetics/setup_domain.html", {
        "domain": domain, "data": data, "variants": variants,
        "groups": _metric_groups(_metrics(request.user), chosen), "vybrano": len(chosen),
        "default": bool(domain and is_default(domain)),
    })
