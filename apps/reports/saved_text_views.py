"""Uložené texty (Zprávy → Další nastavení): přehled, nový text, oprava a smazání."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from apps.core import access
from apps.core.audit import record
from apps.core.models import AuditLog

from . import saved_texts
from .models import SavedText


@login_required
def saved_text_list(request):
    if request.method == "POST":
        return _change(request) or redirect("saved_texts")
    return _page(request)


def _page(request, form: dict | None = None):
    """``form`` = co se neuložilo, ať se to nemusí psát znovu."""
    texts = list(saved_texts.visible(request.user))
    for text in texts:
        text.may_edit = saved_texts.may_edit(request.user, text)
        text.is_mine = text.author_id == request.user.pk
    groups = [(kind, label, sorted((t for t in texts if t.kind == kind),
                                   key=lambda t: (not t.is_mine, t.label.lower())))
              for kind, label in SavedText.Kind.choices]
    return render(request, "reports/saved_texts.html", {
        "groups": [g for g in groups if g[2]], "form": form or {"druh": SavedText.Kind.TEXT},
        "kinds": SavedText.Kind.choices, "max_text": SavedText.MAX_TEXT,
        "may_add": access.can(request.user, "reports_draft")})


def _change(request):
    post, action = request.POST, request.POST.get("akce", "")
    try:
        if action == "novy":
            saved, note = saved_texts.save(request.user, post.get("druh", ""),
                                           post.get("text", ""), post.get("nadpis", ""))
            if saved is not None:
                record(request, AuditLog.Action.CREATE, saved, nadpis=saved.label)
            messages.success(request, note)
            return None
        saved = get_object_or_404(saved_texts.visible(request.user), pk=post.get("text_pk") or 0)
        if not saved_texts.may_edit(request.user, saved):
            messages.error(request, "Text mění ten, kdo ho uložil, nebo správce.")
        elif action == "smazat":
            record(request, AuditLog.Action.DELETE, saved, nadpis=saved.label)
            saved.delete()
            messages.success(request, "Text je smazaný. Zprávy, ve kterých už je, se nemění.")
        else:
            before = {"nadpis": saved.title, "text": saved.text}
            saved_texts.change(saved, post.get("text", ""), post.get("nadpis", ""))
            record(request, AuditLog.Action.UPDATE, saved, puvodni=before)
            messages.success(request, "Uloženo. Zprávy, ve kterých už text je, se nemění.")
    except saved_texts.SavedTextError as exc:
        messages.error(request, str(exc))
        if action == "novy":
            return _page(request, {**post.dict(), "otevrit": True})
    return None
