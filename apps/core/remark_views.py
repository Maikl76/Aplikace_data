"""
Připomínky k aplikaci: kolega ji napíše tam, kde ho napadne (Připomínka vlevo dole), správce ji
vyřídí s odpovědí (Nastavení → Další nastavení → Připomínky kolegů) a autor si odpověď přečte
na stejném místě, kde psal.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

from . import access, entrance
from .audit import record
from .models import AuditLog, Remark, default_organization

MINE_SHOWN = 10


def unread_answers(user):
    """Odpovědi správce, které autor ještě neviděl."""
    return (Remark.objects.filter(user=user, status=Remark.Status.DONE, seen_at__isnull=True)
            .exclude(answer=""))


@login_required
def remark_new(request):
    """Nová připomínka a pod ní moje dřívější i s odpověďmi správce."""
    source = request.POST if request.method == "POST" else request.GET
    page = (source.get("stranka") or "").strip()[:300]
    if not url_has_allowed_host_and_scheme(page, allowed_hosts={request.get_host()}) \
            or not page.startswith("/"):
        page = ""
    context_text = (source.get("oddil") or "").strip()
    if krok := (source.get("krok") or "").strip():
        context_text = f"{context_text} · {krok}" if context_text else krok
    context_text = context_text[:200]
    if request.method == "POST":
        text = (request.POST.get("text") or "").strip()
        if not text:
            messages.error(request, "Napište, co vám nesedí – prázdná připomínka se neuloží.")
        else:
            Remark.objects.create(organization=request.user.organization, user=request.user,
                                  page=page, context=context_text, text=text[:4000])
            messages.success(request, "Díky, připomínka je uložená. Odpověď správce najdete tady, "
                                      "v Připomínce vlevo dole.")
            return redirect(page or "dashboard")
    # zvenku připomínky jen přibývají, čtou se v laboratoři
    mine = entrance.lab(lambda: list(Remark.objects.filter(user=request.user)
                                     .order_by("-created_at")[:MINE_SHOWN]), [])
    response = render(request, "core/remark_form.html", {
        "page": page, "context_text": context_text, "mine": mine})
    if any(r.answer and r.seen_at is None for r in mine):
        unread_answers(request.user).update(seen_at=timezone.now())
    return response


@login_required
@access.require("manage")
def remarks(request):
    """Připomínky kolegů pro správce: vyřídit s odpovědí, nebo znovu otevřít."""
    org = request.user.organization or default_organization()
    rows = Remark.objects.filter(organization=org).select_related("user", "resolved_by")
    if request.method == "POST":
        remark = get_object_or_404(rows, pk=request.POST.get("pripominka"))
        action = request.POST.get("akce")
        answer = (request.POST.get("odpoved") or "").strip()[:4000]
        if answer != remark.answer:
            remark.answer, remark.seen_at = answer, None         # autor uvidí, že je nová
        if action == "vyridit":
            remark.status = Remark.Status.DONE
            remark.resolved_by, remark.resolved_at = request.user, timezone.now()
            messages.success(request, "Připomínka je vyřízená." + (
                " Autor uvidí odpověď v Připomínce." if remark.answer else ""))
        elif action == "otevrit":
            remark.status = Remark.Status.OPEN
            remark.resolved_by = remark.resolved_at = None
        remark.save()
        record(request, AuditLog.Action.UPDATE, remark, pripominka=remark.pk, akce=action)
        done = request.POST.get("stav") == "done"
        return redirect(reverse("remarks") + ("?stav=done" if done else ""))
    done = request.GET.get("stav") == "done"
    return render(request, "core/remarks.html", {
        "rows": rows.filter(status=Remark.Status.DONE if done else Remark.Status.OPEN)
        .order_by("-created_at"), "done": done,
        "open_count": rows.filter(status=Remark.Status.OPEN).count(),
    })
