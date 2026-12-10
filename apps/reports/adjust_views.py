"""
Úprava části zprávy: nález nebo doporučení z pravidla, popis ukazatele či testu,
ukazatel ve zprávě. Sem vedou odkazy „upravit“ z náhledu ve skladateli; úprava
platí jen pro tuto zprávu, má důvod a jde do přehledu úprav i do auditu.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.core.audit import record
from apps.core.models import AuditLog

from . import adjust, narrative
from .models import Report


@login_required
def report_adjust(request, pk):
    report = get_object_or_404(Report.objects.for_user(request.user), pk=pk)
    kind = request.POST.get("druh") or request.GET.get("druh", "")
    key = request.POST.get("klic") or request.GET.get("klic", "")
    # zpět tam, odkud diagnostik přišel: skladatel (náhled s odkazy), nebo stránka zprávy
    return_to = "detail" if (request.POST.get("zpet") or request.GET.get("zpet")) == "detail" else ""
    back = (reverse("report_detail", args=[pk]) + "#upravy-zpravy" if return_to
            else reverse("report_compose", args=[pk]))
    if report.is_genetic or kind not in adjust.KINDS or not key:
        messages.error(request, "Tuhle část zprávy takto upravit nejde.")
        return redirect(back if not report.is_genetic else reverse("report_detail", args=[pk]))
    if not report.is_editable:
        messages.error(request, "Vydanou zprávu nelze upravit – vytvořte novou verzi.")
        return redirect("report_detail", pk=pk)
    if report.is_writing:
        messages.error(request, "Model právě píše souhrn – zprávu upravte, až dopíše.")
        return redirect(back)
    item = adjust.resolve(report, kind, key)
    current = adjust.entry(report, kind, key)
    if item is None and current is None:
        messages.error(request, "Tahle část ve zprávě už není (třeba se po opravě hodnot "
                                "nález nevydal).")
        return redirect(back)

    form = {"co": (current or {}).get("akce") or adjust.ACTIONS[kind][-1],
            "text": (current or {}).get("text") or (item or {}).get("puvodni", ""),
            "duvod": (current or {}).get("duvod", "")}
    if request.method == "POST":
        action = request.POST.get("akce", "")
        if action == "vratit":
            try:
                removed = adjust.revert(report, kind=kind, key=key)
            except adjust.AdjustError as exc:
                messages.error(request, str(exc))
                return redirect(back)
            if removed:
                record(request, AuditLog.Action.UPDATE, report, subject_code=report.subject.code,
                       uprava_vracena=adjust.KINDS[kind], polozka=removed.get("nazev") or key,
                       klic=key, byla=adjust.ACTION_LABELS.get(removed["akce"], ""))
                messages.success(request, f"{adjust.KINDS[kind]} „{removed.get('nazev') or key}“: "
                                          "ve zprávě je zase znění z pravidla nebo z katalogu.")
            return redirect(back)
        what = request.POST.get("co", "")
        form = {"co": what, "text": request.POST.get("text", ""),
                "duvod": request.POST.get("duvod", "")}
        if item is None:
            messages.error(request, "Položka ve zprávě už není – úpravu jde jen vrátit.")
        else:
            allowed = (adjust.allowed_numbers(report, kind, key)
                       if what == adjust.PREPSAT and kind in (adjust.NALEZ, adjust.DOPORUCENI)
                       else None)
            try:
                saved = adjust.save(report, kind=kind, key=key, action=what, text=form["text"],
                                    original=item["puvodni"], reason=form["duvod"],
                                    label=item["nazev"], user=request.user,
                                    genetic=bool(item.get("genetika")))
            except adjust.AdjustError as exc:
                messages.error(request, str(exc))
            else:
                record(request, AuditLog.Action.UPDATE, report, subject_code=report.subject.code,
                       uprava=adjust.KINDS[kind], polozka=item["nazev"], klic=key,
                       akce=adjust.ACTION_LABELS[what], puvodni=item["puvodni"],
                       nove=saved["text"], duvod=saved["duvod"])
                if allowed is not None and (numbers := narrative.unsupported_in(saved["text"],
                                                                                allowed)):
                    messages.warning(request, f"Nové znění obsahuje čísla, která nejsou ve "
                                              f"výsledcích ani v pravidlech: {', '.join(numbers)}"
                                              f" – zkontrolujte je. Za text odpovídáte vy.")
                done = ("skryto" if what == adjust.SKRYT else "nové znění platí")
                messages.success(request, f"{adjust.KINDS[kind]} „{item['nazev']}“: {done} jen "
                                          f"v této zprávě. Souhrn zkontrolujte – mohl vycházet "
                                          f"z původního znění.")
                return redirect(back)

    metric_code = ""
    if kind == adjust.NALEZ and item and item.get("finding") is not None:
        metric_code = (item["finding"].values or {}).get("metric_code", "")
    elif kind == adjust.UKAZATEL:
        metric_code = key
    return render(request, "reports/adjust.html", {
        "report": report, "kind": kind, "key": key, "kind_label": adjust.KINDS[kind],
        "item": item, "current": current, "form": form,
        "actions": [(a, {"skryt": "Skrýt v této zprávě",
                         "prepsat": "Přeformulovat jen v této zprávě"}[a])
                    for a in adjust.ACTIONS[kind]],
        "reason_required": kind in adjust.REASON_REQUIRED,
        "correction_url": adjust.correction_url(report, metric_code),
        "catalog": kind in (adjust.TEXT, adjust.POPIS),
        "back": back, "return_to": return_to,
    })
