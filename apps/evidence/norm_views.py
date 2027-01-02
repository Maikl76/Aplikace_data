"""
Články → článek → Normy z článku (apps/catalog/article_norms.py, docs/normy.md):

- návrh normy z hodnoty, kterou AI vypsala z textu nebo z tabulky článku (předvyplněné
  podmínky platnosti, hodnoty a věta z článku – člověk zkontroluje a uloží);
- odečet hodnot z grafu (obrázek grafu, měřítko osy, kliky na průměr a konec SD); odečtené
  hodnoty čekají na stránce Co jsme v článku našli (Použít, Nepoužít).

Návrh čeká na schválení – nic tu hned neplatí. Navrhovat smí, kdo smí navrhovat
normy (správce, metodik s nastavením testů nebo sportů).
"""

import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.catalog import article_norms, norms
from apps.catalog import protocol_setup as setup
from apps.catalog.norm_views import SEX, _parse, _who_decides
from apps.catalog.threshold_views import context_for
from apps.core.audit import record
from apps.core.models import AuditLog
from apps.subjects.models import Subject

from .models import Article

DENIED = "Normy z článku navrhuje správce nebo metodik (nastavení testů nebo sportů)."


def _back(article, anchor: str = "normy-z-clanku") -> str:
    return reverse("article_edit", args=[article.pk]) + f"#{anchor}"


def _choices(request):
    """Ukazatele katalogu a sporty, pro které účet normy navrhuje (jako formulář normy)."""
    return (list(setup.available_metrics(request.user.organization)),
            context_for(request)["sports"])


def _items(article) -> list[dict]:
    return [i for i in (article.ai_podklady or {}).get("referencni_hodnoty") or []
            if isinstance(i, dict) and i.get("citace")]


def context(request, article) -> dict:
    """Část „Normy z článku“ na stránce článku."""
    if not norms.may_propose(request.user):
        return {"may_norms": False, "norm_candidates": []}
    metrics, sports = _choices(request)
    return {"may_norms": True,
            "norm_candidates": article_norms.candidates(article, metrics, sports),
            "norm_metrics": metrics, "norm_sports": sports, "norm_sexes": SEX,
            "norm_levels": Subject.Level.choices,
            "graph_norms": article.norms.filter(ai__z_clanku=article_norms.FROM_GRAPH)
            .select_related("metric").order_by("-created_at")}


@login_required
def article_norm(request, pk):
    """Návrh normy z jedné referenční hodnoty článku (text nebo tabulka)."""
    article = get_object_or_404(Article, pk=pk)
    if request.method != "POST":
        return redirect(_back(article))
    if not norms.may_propose(request.user):
        messages.error(request, DENIED)
        return redirect(_back(article))
    items = _items(article)
    raw = request.POST.get("polozka", "")
    index = int(raw) if raw.isdigit() else -1
    if not 0 <= index < len(items):
        messages.error(request, "Tuto hodnotu z článku už nejde najít – zpracujte článek znovu.")
        return redirect(_back(article))
    item = items[index]
    metrics, sports = _choices(request)
    values, errors = _parse(article_norms.form_data(request.POST, article), metrics, sports)
    if errors:
        for error in errors:
            messages.error(request, error)
        return redirect(_back(article, f"norma-{index}"))
    origin = item.get("zdroj") if item.get("zdroj") == article_norms.FROM_TABLE \
        else article_norms.FROM_TEXT
    detail = f"{article_norms.ORIGIN_LABELS[origin].capitalize()}: „{item['citace']}“"
    if item.get("skupina"):
        detail += f" Skupina ve studii: {item['skupina']}."
    norm = article_norms.propose(article, request.user, values, origin=origin, detail=detail,
                                 ai={"clanek_polozka": index, "citace": item["citace"],
                                     "skupina": item.get("skupina", "")})
    record(request, AuditLog.Action.CREATE, norm, norma=str(norm), stav="návrh",
           clanek=article.pk, z_clanku=origin)
    messages.success(request, f"Návrh normy {norm.metric.name} pro „{norm.scope_label}“ je "
                              f"u výsledku – rozhodne {_who_decides(norm)}.")
    return redirect(_back(article, f"norma-{index}"))


@login_required
def article_graph(request, pk):
    """Odečet hodnot z grafu článku: skupiny (průměr, SD) → návrhy norem."""
    article = get_object_or_404(Article, pk=pk)
    if not norms.may_propose(request.user):
        messages.error(request, DENIED)
        return redirect("article_findings", pk=article.pk)
    metrics, sports = _choices(request)
    posted = {}
    if request.method == "POST":
        posted = {k: request.POST.get(k, "") for k in (
            "metric", "sport", "level", "kde", "osa1", "osa2")}
        try:
            payload = json.loads(request.POST.get("body") or "[]")
            calibration = json.loads(request.POST.get("kalibrace") or "{}")
        except ValueError:
            payload, calibration = [], {}
        groups, errors = article_norms.graph_groups(payload)
        where = " ".join(posted["kde"].split())[:120]
        if not where:
            errors.append("Napište, kde v článku graf je (např. Obr. 2, str. 5) – aby šlo "
                          "hodnotu dohledat.")
        prepared = []
        if not errors:
            base = article_norms.form_data(request.POST, article)
            for number, group in enumerate(groups, start=1):
                data = {**base, "mean": f"{group['prumer']:g}", "sd": f"{group['sd']:g}",
                        "sex": group["pohlavi"], "age_min": str(group["vek_od"]),
                        "age_max": str(group["vek_do"]), "sample_size": str(group["n"]),
                        "mass_min": "", "mass_max": ""}
                values, problems = _parse(data, metrics, sports)
                label = group["popis"] or f"{number}."
                errors.extend(f"Skupina {label}: {problem}" for problem in problems)
                prepared.append((values, group))
        if not errors:
            for values, group in prepared:
                detail = (f"Odečteno z grafu ({where}) – přibližná hodnota."
                          + (f" Skupina: {group['popis']}." if group["popis"] else ""))
                norm = article_norms.propose(
                    article, request.user, values, origin=article_norms.FROM_GRAPH,
                    detail=detail, ai={"kde": where, "skupina": group["popis"],
                                       "kalibrace": calibration if isinstance(calibration, dict)
                                       else {}})
                record(request, AuditLog.Action.CREATE, norm, norma=str(norm), stav="návrh",
                       clanek=article.pk, z_clanku=article_norms.FROM_GRAPH)
            messages.success(request, "Odečteno, zkontrolujte čísla a řekněte, jestli je "
                                      f"použít ({len(prepared)}).")
            return redirect(reverse("article_findings", args=[article.pk]) + "#z-grafu")
        for error in errors:
            messages.error(request, error)
        # odečtené skupiny zůstanou na stránce – po opravě stačí znovu odeslat
        posted["body"] = json.dumps(groups, ensure_ascii=False)
        posted["kalibrace"] = json.dumps(calibration if isinstance(calibration, dict) else {},
                                         ensure_ascii=False)
    return render(request, "evidence/article_graph.html", {
        "article": article, "metrics": metrics, "sports": sports, "posted": posted,
        "levels": Subject.Level.choices, "sexes": SEX,
        "max_groups": article_norms.MAX_GRAPH_GROUPS,
    })
