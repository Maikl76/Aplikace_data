"""
Články → článek → Zdůvodnění metodiky (apps/evidence/justifications.py, docs/clanky.md):
uložení zdůvodnění z věty, kterou AI v článku našla, nebo ručně, a rozhodnutí o návrhu
(i ze stránky testu v Metodice testování).
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.core.audit import record
from apps.core.models import AuditLog

from . import justifications
from .models import Article, Justification

DENIED = "Zdůvodnění metodiky zapisuje, kdo upravuje knihovnu článků."


def _details(article, anchor: str = "zduvodneni") -> str:
    return reverse("article_edit", args=[article.pk]) + f"#{anchor}"


def _findings(article, anchor: str = "") -> str:
    return reverse("article_findings", args=[article.pk]) + "#metodika"


def context(request, article) -> dict:
    """Část „Zdůvodnění metodiky“ na stránce článku."""
    user = request.user
    if not justifications.may_propose(user):
        return {"may_justify": False}
    options = justifications.subjects()
    rows = list(article.justifications.select_related("protocol", "metric")
                .order_by("status", "kind", "-created_at"))
    for row in rows:
        row.may_decide = justifications.may_decide(user, row.protocol)
    basis = article.ai_podklady or {}
    return {"may_justify": True, "justification_subjects": options,
            "justification_kinds": Justification.Kind.choices,
            # starší zpracování článku zdůvodnění nehledalo (jen přesnost ze spolehlivosti)
            "justification_old_basis": bool(basis) and "zduvodneni" not in basis,
            "justification_candidates": [c for c in justifications.candidates(article, options)
                                         if c["saved"] is None],
            "article_justifications": rows}


@login_required
@require_POST
def article_justification(request, pk):
    """Uložit zdůvodnění: z věty, kterou AI v článku našla („polozka“), nebo ručně."""
    article = get_object_or_404(Article, pk=pk)
    if request.POST.get("kam") == "nalezy":       # ze stránky nálezů se vrací tam
        _back = _findings
    else:
        _back = _details
    if not justifications.may_propose(request.user):
        messages.error(request, DENIED)
        return redirect(_back(article))
    raw = request.POST.get("polozka", "")
    candidate = None
    if raw:
        candidate = next((c for c in justifications.candidates(article) if c["id"] == raw), None)
        if candidate is None:
            messages.error(request, "Tuto větu z článku už nejde najít – zpracujte článek znovu.")
            return redirect(_back(article))
        if candidate["saved"] is not None:
            messages.info(request, "Zdůvodnění z této věty už je uložené.")
            return redirect(_back(article))
    protocol, metric = justifications.parse_subject(request.POST.get("predmet", ""))
    source = Justification.Source.AI if candidate else Justification.Source.MANUAL
    justification, errors = justifications.save(
        article, request.user, protocol=protocol, metric=metric,
        kind=request.POST.get("druh", ""), statement=request.POST.get("tvrzeni", ""),
        quote=candidate["quote"] if candidate else request.POST.get("citace", ""),
        source=source, ai_model=(article.ai_podklady or {}).get("model", "") if candidate else "",
        verified=True if candidate else None)
    anchor = f"zduvodneni-{raw}" if raw else "zduvodneni"
    if errors:
        for error in errors:
            messages.error(request, error)
        return redirect(_back(article, anchor))
    record(request, AuditLog.Action.CREATE, justification, test=justification.protocol.name,
           otazka=justification.get_kind_display(), stav=justification.get_status_display(),
           clanek=article.pk)
    if justification.is_approved:
        messages.success(request, f"Zdůvodnění platí – je u testu „{protocol.name}“ v Metodice "
                                  "testování.")
    else:
        messages.success(request, "Zdůvodnění je uložené jako návrh – schválí ho "
                                  f"{justifications.who_decides(protocol, request.user.organization)}"
                                  " (metodik produktu, ve kterém test je).")
    return redirect(_back(article))


@login_required
@require_POST
def justification_decide(request, pk):
    """Schválit nebo zamítnout návrh, vyřadit platné zdůvodnění, vrátit vyřazené."""
    justification = get_object_or_404(Justification.objects.select_related("protocol", "article"),
                                      pk=pk)
    back = request.POST.get("zpet", "")
    if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()},
                                           require_https=request.is_secure()):
        # stránku testu vidí každý, kdo o zdůvodnění rozhoduje (článek nemusí)
        back = reverse("test_edit", args=[justification.protocol_id]) + "#zduvodneni"
    if not justifications.may_decide(request.user, justification.protocol):
        messages.error(request, f"O zdůvodnění testu „{justification.protocol.name}“ rozhoduje "
                                "správce nebo metodik odpovědný za jeho produkt.")
        return redirect(back)
    action = request.POST.get("akce", "")
    if action not in justifications.ACTIONS:
        return redirect(back)
    text = justifications.decide(justification, request.user, action,
                                 request.POST.get("poznamka", ""))
    record(request, AuditLog.Action.UPDATE, justification, test=justification.protocol.name,
           stav=justification.get_status_display(), akce=action)
    messages.success(request, text)
    return redirect(back)
