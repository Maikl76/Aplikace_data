"""
Stránka „Co jsme v článku našli“ (docs/clanky.md, apps/evidence/findings.py).

U každého nálezu *Použít*, *Upravit* nebo *Nepoužít*, najednou *Použít vše*, a vedle toho
**Doplnit vlastní informaci** – co AI v článku nenašla. Po *Hotovo* stránka ukáže, kolik ze
čtyř vět teď zpráva u výsledků umí, a nabídne doplnit zbytek.

Podrobnosti článku (údaje, populace, témata, štítky, pravidla a poznatky pro sporty) jsou na
původním formuláři (views.article_edit).
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.catalog import norms
from apps.core.audit import record
from apps.core.models import AuditLog

from . import ai_draft, findings, pdf_article
from .models import Article

DENIED = "Co se z článku použije, vybírá správce nebo metodik, který upravuje knihovnu článků."


def _back(article, anchor: str = "", query: str = ""):
    url = reverse("article_findings", args=[article.pk])
    return redirect(url + (f"?{query}" if query else "") + (f"#{anchor}" if anchor else ""))


def _summary(article) -> dict:
    """O čem článek je: hlavní zjištění a omezení – z návrhu AI, dokud ho člověk nepotvrdí."""
    draft = article.ai_draft or {}
    fresh = article.ai_draft_ready and "hlavni_zjisteni" in draft
    topics = draft.get("temata") if isinstance(draft.get("temata"), dict) else {}
    names = [i.get("nazev") for key in ("ukazatele", "testy") for i in topics.get(key) or []]
    names = names or [m.name for m in article.metrics.all()] + [
        p.name for p in article.protocols.all()]
    proposed = (draft.get("udaje") or {}).get("nazev") or ""
    title = proposed if fresh and proposed and pdf_article.is_placeholder(article.title) else \
        article.title
    return {"title": title,
            "finding": article.key_finding or (draft.get("hlavni_zjisteni") if fresh else ""),
            "limits": article.limitations or (draft.get("omezeni") if fresh else ""),
            "check": draft.get("cisla_k_overeni") or [] if fresh else [],
            "biblio": draft.get("udaje_k_overeni") or [] if fresh else [],
            "names": list(dict.fromkeys(n for n in names if n)), "fresh": fresh}


@login_required
def article_findings(request, pk):
    from .views import can_edit

    article = get_object_or_404(Article.objects.prefetch_related("metrics", "protocols"), pk=pk)
    editor = can_edit(request.user)
    if request.method == "POST":
        if not editor:
            messages.error(request, DENIED)
            return _back(article)
        return _post(request, article)
    ai_draft.clear_stalled(article)
    catalog = findings.Catalog(request.user).load([article])
    found = findings.found_in(article, request.user, catalog)
    if request.GET.get("hotovo"):
        return render(request, "evidence/findings_done.html", _done(request, article, found))
    for item in found:
        item.replaces = findings.replaces(item)
        item.already = findings.already_alerts(item, request.user)
        item.may_decide = findings.may_decide(request.user, item)
        item.deciders = ("" if item.may_decide or item.metric is None
                         else findings.who_decides(request.user, item.metric))
        item.typed = _typed(item)
    draft = article.ai_draft or {}
    ready = [f for f in found if f.ready]
    return render(request, "evidence/findings.html", {
        "article": article, "found": found, "ready": len(ready),
        "open": sum(1 for f in found if f.open), "summary": _summary(article), "editor": editor,
        "waiting": findings.is_waiting(article), "metrics": catalog.metrics,
        "sports": catalog.sports, "own_kinds": findings.OWN_KINDS, "own_label": findings.OWN_LABEL,
        "typed": {}, "ai_error": draft.get("chyba") or "",
        "duplicate": pdf_article.duplicate_of(article, ((draft.get("udaje") or {}).get("nazev", "")
                                                        if not article.ai_writing else "")),
        **_reading(article), **_more(request, article)})


def _reading(article) -> dict:
    """Jde článek (znovu) přečíst pomocí AI, a z čeho?"""
    from apps.reports import ai_models, llm

    enabled = llm.is_enabled()
    return {"llm_enabled": enabled, "has_basis": bool(article.ai_podklady),
            "can_read": enabled and bool(article.pdf or article.abstract.strip()),
            "max_pdf_mb": ai_draft.MAX_PDF_MB,
            "model_choices": ai_models.choices() if enabled else []}


def _more(request, article) -> dict:
    """Zbytek článku, který se do vět o výsledku nehodí: metodika testu a nové výsledky."""
    from . import justification_views
    from .views import _new_metrics

    topics = (article.ai_draft or {}).get("temata")
    topics = topics if isinstance(topics, dict) and "chyba" not in topics else {}
    graph = list(article.norms.filter(ai__z_clanku="graf", status="navrh")
                 .select_related("metric", "sport"))
    for norm in graph:
        norm.deciders = ("" if norms.may_decide(request.user, norm.metric, norm.sport_id)
                         else findings.who_decides(request.user, norm.metric))
    return {"new_metrics": _new_metrics(request, article, topics) if topics else [],
            "graph_norms": graph, **justification_views.context(request, article)}


def _typed(found) -> dict:
    """Předvyplněná pole úpravy nálezu."""
    item = found.item
    return {"pohlavi": item.get("pohlavi") or "", "vek_od": item.get("vek_od") or "",
            "vek_do": item.get("vek_do") or "", "prumer": findings.cz(item.get("prumer")),
            "sd": findings.cz(item.get("sd")), "n": item.get("n") or "",
            "mdc": findings.cz(item.get("mdc")), "operator": item.get("operator") or "<",
            "prah": findings.cz(item.get("prah")), "doporuceni": item.get("doporuceni") or "",
            "text": item.get("pro_klienta") or item.get("zjisteni") or "",
            "sport": found.sport.pk if found.sport is not None else ""}


def _done(request, article, found) -> dict:
    """Po Hotovo: u kterých výsledků se článek použil a kolik vět zpráva umí."""
    from apps.catalog import answers, result_preview

    user, metrics = request.user, {}
    for item in found:
        if item.state in (findings.USED, findings.PROPOSED) and item.metric is not None:
            metrics.setdefault(item.metric.pk, item.metric)
    asked = answers.Answers(metrics.values(), user.organization)
    states = [asked.state(m) for m in metrics.values()]
    upcoming = next((s for s in states if not s.ready), None)
    shown = upcoming or next(iter(states), None)
    return {"article": article, "states": states, "upcoming": upcoming,
            "used": sum(f.state == findings.USED for f in found),
            "proposed": sum(f.state == findings.PROPOSED for f in found),
            "next_url": answers.result_url(upcoming.metric, upcoming.next) if upcoming else "",
            "preview": (result_preview.build(shown.metric, user, state=shown) if shown else None)}


def _post(request, article):
    user, post = request.user, request.POST
    action = post.get("akce") or ""
    if action == "precist":
        from .views import start_reading

        upload = request.FILES.get("pdf_soubor")
        try:
            if upload is not None:
                ai_draft.check_pdf(upload)
                if post.get("ulozit_pdf"):
                    article.pdf.save(upload.name, upload, save=True)
            messages.info(request, start_reading(request, article, upload))
        except ai_draft.DraftError as exc:
            messages.error(request, f"AI článek teď přečíst nemůže: {exc}")
        return _back(article)
    if action == "hotovo":
        findings.finish(article, user)
        record(request, AuditLog.Action.UPDATE, article, nalezy="hotovo", status=article.status)
        return _back(article, query="hotovo=1")

    catalog = findings.Catalog(user).load([article])
    if action == "pouzit-vse":
        return _use_all(request, article, catalog)
    if action == "graf":
        return _use_graph_norm(request, article)
    try:
        if action == "doplnit":
            found = findings.add_own(article, post, catalog)
            if found is None:
                messages.success(request, "Poznámka je u článku uložená.")
                return _back(article)
            record(request, AuditLog.Action.CREATE, article, vlastni_informace=found.title)
            try:
                messages.success(request, findings.use(found, user))
            except findings.FindingError as exc:
                messages.warning(request, f"Informace je u článku uložená. {exc}")
            return _back(article, found.key)
        found = findings.find(article, user, post.get("nalez") or "", catalog)
        if found is None:
            messages.error(request, "Tenhle nález už v článku není – stránka se mezitím změnila.")
            return _back(article)
        text = _decide(found, action, user, post, catalog)
    except findings.FindingError as exc:
        messages.error(request, str(exc))
        return _back(article, post.get("nalez") or "vlastni")
    record(request, AuditLog.Action.UPDATE, article, nalez=found.title[:200], akce=action)
    messages.success(request, text)
    return _back(article, found.key if action != "odebrat" else "nalezy")


def _decide(found, action: str, user, post, catalog) -> str:
    """Jedno tlačítko u nálezu; vrací větu, co se stalo."""
    if action == "pouzit":
        if post.get("vysledek"):                    # výsledek vybral člověk u nálezu
            metric = next((m for m in catalog.metrics if str(m.pk) == post["vysledek"]), None)
            if metric is None:
                raise findings.FindingError("Vyberte, kterého výsledku se nález týká.")
            found = findings.assign(found, metric, catalog)
        return findings.use(found, user)
    if action == "upravit":
        if found.state in (findings.USED, findings.PROPOSED):
            findings.undo(found, user)
        return findings.use(findings.edit(found, post, catalog), user)
    if action == "nepouzit":
        findings.skip(found, user)
        return f"{found.title} – nepoužije se."
    if action == "vratit":
        return findings.undo(found, user)
    if action == "odebrat" and found.own:
        findings.remove_own(found, user)
        return "Vaše informace je z článku pryč."
    raise findings.FindingError("Neznámá akce.")


def _use_all(request, article, catalog):
    """Použít vše, co jde jedním kliknutím; co nejde, zůstane k rozhodnutí i s důvodem."""
    used, problems = 0, []
    # hranice a hodnoty první: doporučení se připojí k upozornění, které z nich vznikne
    order = {findings.GROUPS: 0, findings.RELIABILITY: 1, findings.LIMITS: 2, findings.INSIGHTS: 3}
    seen: set = set()
    for found in sorted((f for f in findings.found_in(article, request.user, catalog) if f.ready),
                        key=lambda f: order[f.part]):
        if found.part == findings.GROUPS:       # dvoje hodnoty téže skupiny: první
            group = (found.metric.pk, tuple(findings.group_key(found)))
            if group in seen:
                problems.append(f"{found.title} – pro stejnou skupinu už se použily jiné hodnoty "
                                "z článku.")
                continue
            seen.add(group)
        if other := findings.already_alerts(found, request.user):       # ne dvě upozornění naráz
            problems.append(f"{found.title} – výsledek už upozorňuje, když {other}. Chcete-li "
                            "obě, dejte Použít u nálezu.")
            continue
        try:
            findings.use(found, request.user)
            used += 1
        except findings.FindingError as exc:
            problems.append(f"{found.title} – {exc}")
    record(request, AuditLog.Action.UPDATE, article, nalezy="použít vše", pouzito=used)
    if used:
        from apps.reports.narrative import plural

        messages.success(request, f"Použito: {used} "
                                  f"{plural(used, 'nález', 'nálezy', 'nálezů')}.")
    for text in problems[:4]:
        messages.warning(request, text)
    return _back(article, "nalezy")


def _use_graph_norm(request, article):
    """Hodnoty odečtené z grafu: návrh normy začne platit, nebo se odmítne."""
    norm = article.norms.filter(pk=request.POST.get("norma") or 0, status="navrh").first()
    if norm is None:
        messages.error(request, "Hodnota z grafu už tu není.")
        return _back(article)
    if not norms.may_decide(request.user, norm.metric, norm.sport_id):
        messages.error(request, "Rozhodne " + findings.who_decides(request.user, norm.metric) + ".")
        return _back(article)
    try:
        if request.POST.get("jak") == "nepouzit":
            norms.reject(norm, user=request.user, reason="Nepoužito u článku.")
            messages.success(request, "Hodnoty z grafu se nepoužijí.")
        else:
            findings.accept(article, request.user, metric=norm.metric)
            norms.activate(norm, user=request.user, reason=f"Použito {findings._source(article)}.")
            messages.success(request, f"Hodnoty z grafu platí u výsledku {norm.metric.name}.")
    except norms.NormError as exc:
        messages.error(request, str(exc))
    return _back(article)
