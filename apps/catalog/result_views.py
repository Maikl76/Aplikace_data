"""
Stránka výsledku: čtyři otázky, každá na jedné obrazovce, a vedle nich ukázka zprávy
(docs/metodika.md). Adresa ``/sporty/vysledky/<pk>/?otazka=…&produkt=…``.

- bez ``otazka`` je to přehled výsledku: čtyři odpovědi, u každé *Upravit*;
- **Použít a dál** odpověď uloží a jde na další nezodpovězenou otázku, **Přeskočit** jen dál;
  zpátky k přeskočené otázce aplikace netahá. Po poslední otázce pokračuje dalším výsledkem
  produktu, který ještě odpovědi nemá, a nakonec se vrátí na produkt;
- ukázka vpravo se při psaní mění hned: odpověď se zkusí uložit, přečte se, co by řekla zpráva,
  a databáze se vrátí zpět (nic se neuloží).

Kdo výsledek nastavuje, rozhoduje thresholds.may_decide; ostatní si odpovědi jen přečtou.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.core.audit import record
from apps.core.models import AuditLog

from . import answers, result_preview, result_setup, thresholds
from .answers import ALERT, CHANGE, COMPARE, MEANING
from .models import MetricDef, TestKind

BLANK = {"pohlavi": "", "vek_od": "", "vek_do": "", "prumer": "", "sd": "", "n": "", "odkud": ""}


def _metric(request, pk):
    user = request.user
    return get_object_or_404(MetricDef.objects.filter(
        Q(organization__isnull=True) | Q(organization=user.organization), is_active=True), pk=pk)


def _product(request, metric):
    """Produkt, ze kterého se přišlo; jinak první, ve kterém se výsledek měří."""
    from .membership import products_by_metric

    inside = products_by_metric([metric.pk]).get(metric.pk, [])
    code = request.GET.get("produkt") or ""
    return next((k for k in inside if k.code == code), None) or (
        TestKind.objects.filter(code=code).first() if code else None) or next(iter(inside), None)


def _tests(metric) -> str:
    """„Countermovement jump“ – testy, které výsledek měří (hlavní první)."""
    links = sorted(metric.protocol_metrics.select_related("protocol"),
                   key=lambda pm: (not pm.is_primary, pm.protocol.name))
    return ", ".join(dict.fromkeys(pm.protocol.name for pm in links if pm.protocol.is_active))


def _next_question(state, question: str) -> str:
    """Další nezodpovězená otázka za touto – vždy dopředu; žádná = ""."""
    keys = list(state.answers)
    after = keys[keys.index(question) + 1:] if question in keys else keys
    return next((k for k in after if not state.answers[k]), "")


def _onward(request, metric, product, question: str):
    """Kam po otázce: další otázka, další nehotový výsledek produktu, nebo konec."""
    state = answers.result(request.user, metric)
    if key := _next_question(state, question):
        return redirect(answers.result_url(metric, key, product))
    if product is None:
        return redirect(answers.result_url(metric))
    results = answers.product(request.user, product).results
    order = [r.metric.pk for r in results]
    after = results[order.index(metric.pk) + 1:] if metric.pk in order else []
    upcoming = next((r for r in after if not r.ready), None)
    if upcoming is None:
        return redirect(reverse("product_detail", args=[product.code]) + "?krok=3&hotovo=1")
    messages.info(request, f"{metric.name}: hotovo. Další výsledek je {upcoming.metric.name}.")
    return redirect(answers.result_url(upcoming.metric, upcoming.next, product))


def _save(metric, user, question: str, post) -> tuple[str, list[str]]:
    """Uloží odpověď; vrací (co se uložilo, upozornění)."""
    if question == MEANING:
        return result_setup.save_meaning(metric, user, post), []
    if question == COMPARE:
        return "Srovnání je uložené.", result_setup.save_comparisons(metric, user, post)
    if question == CHANGE:
        return result_setup.save_change(metric, user, post), []
    return result_setup.save_alert(metric, user, post), []


def _form(request, metric, question: str) -> dict:
    """Co stránka otázky nabídne (už vyplněné hodnoty po chybě zůstanou)."""
    user, post = request.user, request.POST if request.method == "POST" else None
    if question == MEANING:
        text, source = metric.athlete_text, ""
        if not text:
            text, source = result_setup.meaning_suggestion(metric, user)
        return {"text": post.get("popis", "") if post else text, "source": source,
                "max_text": result_setup.MAX_TEXT}
    typed = {k: post.get(k, "") for k in BLANK} if post else dict(BLANK)
    if question == COMPARE:
        state = result_setup.compare_state(metric, user)
        if post:
            chosen = set(post.getlist("srovnani"))
            for choice in state.literature + state.lab:
                choice.checked = choice.value in chosen or (choice.checked and bool(choice.locked))
            state.own["checked"] = "nasi" in chosen
        return {"compare": state, "typed": typed, "typing": bool(post)
                and "vlastni" in post.getlist("srovnani")}
    if question == CHANGE:
        state = result_setup.change_state(metric, user)
        if post:
            state["default"] = post.get("zmena") or state["default"]
        return {"change": state, "typed": {**typed, "mdc": post.get("mdc", "") if post else ""}}
    state = result_setup.alert_state(metric, user, editing=request.GET.get("pravidlo", ""))
    if post and post.get("akce") == "pouzit":
        state["form"].update(op=post.get("operator", "<"), value=post.get("prah", ""),
                             text=post.get("doporuceni", ""), source=post.get("odkud", ""))
    return {"alert": state, "adding": bool(request.GET.get("pravidlo")) or not state["active"]
            or bool(post)}


def _preview(request, metric, question: str):
    """Ukázka zprávy s ještě neuloženou odpovědí: zkusí se uložit a pak se vše vrátí zpět."""
    with transaction.atomic():
        try:
            if thresholds.may_decide(request.user, metric):
                _save(metric, request.user, question, request.POST)
        except result_setup.ERRORS:
            metric.refresh_from_db()          # rozepsaná odpověď zatím nejde použít
        html = render(request, "catalog/_result_preview.html", {
            "preview": result_preview.build(metric, request.user, current=question)})
        transaction.set_rollback(True)
    return html


@login_required
def result_setup_view(request, pk):
    user, metric = request.user, _metric(request, pk)
    product = _product(request, metric)
    can_edit = thresholds.may_decide(user, metric)
    keys = [q.key for q in answers.questions(user.organization, metric)]
    question = request.GET.get("otazka") or ""
    question = question if question in keys else ""

    if request.method == "POST":
        if request.POST.get("nahled"):
            return _preview(request, metric, question)
        if not can_edit:
            messages.error(request, "Výsledek nastavuje "
                           + _deciders(user, metric) + " – odpovídá za produkt.")
            return redirect(answers.result_url(metric, question, product))
        done = _act(request, metric, product, question)
        if done is not None:
            return done

    state = answers.result(user, metric)
    questions = [{"q": q, "n": n, "answered": state.answers[q.key], "current": q.key == question,
                  "url": answers.result_url(metric, q.key, product)}
                 for n, q in enumerate(answers.questions(user.organization, metric), start=1)]
    current = next((q for q in questions if q["current"]), None)
    context = {
        "metric": metric, "product": product, "tests": _tests(metric), "can_edit": can_edit,
        "deciders": "" if can_edit else _deciders(user, metric), "state": state,
        "questions": questions, "current": current, "unit": result_setup._unit(metric).strip(),
        "preview": result_preview.build(metric, user, state=state, current=question),
        "sport_values": _sport_values(metric) if current is None else [],
    }
    if current is not None and can_edit:
        context.update(_form(request, metric, question))
        skip = _next_question(state, question)
        context["skip_url"] = (answers.result_url(metric, skip, product) if skip else "")
    return render(request, "catalog/result.html", context)


def _deciders(user, metric) -> str:
    from .threshold_views import deciders

    return ", ".join(deciders(user, metric, None)) or "správce"


def _sport_values(metric) -> list[str]:
    """Pro které sporty má výsledek vlastní hodnoty (norma, chyba měření, upozornění)."""
    from .models import ChangeThreshold, Norm

    names = set(Norm.objects.filter(metric=metric, status=Norm.Status.ACTIVE,
                                    sport__isnull=False).values_list("sport__name", flat=True))
    names |= set(ChangeThreshold.objects.filter(
        metric=metric, status=ChangeThreshold.Status.ACTIVE,
        sport__isnull=False).values_list("sport__name", flat=True))
    return sorted(names)


def _act(request, metric, product, question: str):
    """Tlačítka otázky; None = zůstat na stránce s vyplněnými hodnotami (chyba)."""
    user, post = request.user, request.POST
    action = post.get("akce") or ""
    if not question:
        return redirect(answers.result_url(metric, "", product))
    if action == "preskocit":
        return _onward(request, metric, product, question)
    try:
        if action == "bez" and question == ALERT:
            text, warnings = result_setup.set_no_alert(metric, user), []
        elif action in ("zrusit", "prijmout", "odmitnout") and question == ALERT:
            text = result_setup.decide_rule(metric, user, post.get("pravidlo") or "", action)
            record(request, AuditLog.Action.UPDATE, metric, vysledek=metric.code, otazka=question,
                   akce=action)
            messages.success(request, text)
            return redirect(answers.result_url(metric, ALERT, product))
        else:
            text, warnings = _save(metric, user, question, post)
    except result_setup.ERRORS as exc:
        messages.error(request, str(exc))
        metric.refresh_from_db()
        return None
    record(request, AuditLog.Action.UPDATE, metric, vysledek=metric.code, otazka=question)
    messages.success(request, text)
    for warning in warnings:
        messages.warning(request, warning)
    return _onward(request, metric, product, question)
