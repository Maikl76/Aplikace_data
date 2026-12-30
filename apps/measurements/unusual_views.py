"""Sedí hodnoty? Čísla mimo obvyklé rozmezí: potvrdit, nebo nepočítat (unusual.py)."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from apps.core import access
from apps.core.audit import record
from apps.core.models import AuditLog

from . import unusual


@login_required
def unusual_values(request):
    """Všechna čísla, která čekají na rozhodnutí, po ukazatelích. Rozhodnout jde i najednou."""
    back = request.POST.get("zpet") or request.GET.get("zpet") or ""
    if not (back.startswith("/") and url_has_allowed_host_and_scheme(back, allowed_hosts=None)):
        back = ""
    if request.method == "POST":
        ids = [int(pk) for pk in request.POST.get("hodnoty", "").split("-") if pk.isdigit()]
        correct = request.POST.get("rozhodnuti") == "spravne"
        count, sessions = unusual.decide(ids, correct=correct, user=request.user)
        for session in sessions:
            record(request, AuditLog.Action.UPDATE, session, subject_code=session.subject.code,
                   neobvykla_cisla="potvrzeno, počítají se" if correct else "nepočítají se")
        if not count:
            messages.info(request, "O těchhle číslech už někdo rozhodl.")
        elif correct:
            messages.success(request, "Potvrzeno, počítá se s tím." if count == 1 else
                             f"Potvrzená čísla: {count}. Počítá se s nimi.")
        else:
            messages.success(request, "Do výsledků ani do zprávy se to nedostane. V datech testu "
                                      "číslo zůstává.")
        return redirect(back or reverse("unusual_values"))
    unusual.refresh()
    groups = unusual.pending(request.user)
    for group in groups:
        test = group.rows[0].run.protocol
        if access.can(request.user, "settings_tests") and access.test_allowed(request.user, test):
            group.edit_url = reverse("test_edit", args=[test.pk])
    return render(request, "measurements/unusual.html", {
        "groups": groups, "zpet": back,
        "may_decide": access.can(request.user, "measure"),
    })
