"""
Stránka výsledku: čtyři otázky, každá na jedné obrazovce, a vedle nich ukázka zprávy
(docs/metodika.md). Adresa ``/sporty/vysledky/<pk>/?otazka=…&produkt=…&pro=…``.

- bez ``otazka`` je to přehled výsledku: čtyři odpovědi, u každé *Upravit*;
- ``pro`` = odpovídá se jen za klienty jednoho sportu (Pro koho), jinak za všechny;
- **Použít a dál** odpověď uloží a jde na další nezodpovězenou otázku, **Přeskočit** jen dál;
  zpátky k přeskočené otázce aplikace netahá. Po poslední otázce pokračuje dalším výsledkem
  produktu (nebo sportu), který ještě odpovědi nemá, a nakonec se vrátí, odkud se přišlo;
- ukázka vpravo se při psaní mění hned: odpověď se zkusí uložit, přečte se, co by řekla zpráva,
  a databáze se vrátí zpět (nic se neuloží).

Kdo výsledek nastavuje, rozhoduje thresholds.may_decide, o textech result_setup.may_edit_texts;
ostatní si odpovědi jen přečtou.
"""

from dataclasses import dataclass

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.core.audit import record
from apps.core.models import AuditLog

from . import answers, result_preview, result_setup, sport_state, thresholds
from .answers import ALERT, CHANGE, COMPARE, MEANING
from .models import MetricDef, Protocol, TestKind

BLANK = {"pohlavi": "", "vek_od": "", "vek_do": "", "prumer": "", "sd": "", "n": "", "odkud": ""}


@dataclass
class Place:
    """Pro koho se odpovídá a odkud se přišlo – drží se v adrese všech otázek."""

    product: object = None
    sport: object = None
    test: object = None

    def url(self, metric, question: str = "", *, sport=None, everyone: bool = False) -> str:
        """Stránka výsledku; ``sport`` / ``everyone`` = totéž, ale pro někoho jiného."""
        return answers.result_url(metric, question, self.product, test=self.test,
                                  sport=None if everyone else sport or self.sport)

    @property
    def back(self) -> tuple[str, str]:
        """Zpět: (adresa, název) testu, produktu nebo sportu, ze kterého se přišlo."""
        if self.test is not None:
            return reverse("test_edit", args=[self.test.pk]), self.test.name
        if self.product is not None:
            return (reverse("product_detail", args=[self.product.code]) + "?krok=3",
                    self.product.name)
        if self.sport is not None:
            return sport_state.sport_url(self.sport, sport_state.VALUES), self.sport.name
        return reverse("products"), "Produkty"


def _metric(request, pk):
    user = request.user
    return get_object_or_404(MetricDef.objects.filter(
        Q(organization__isnull=True) | Q(organization=user.organization), is_active=True), pk=pk)


def _place(request, metric) -> Place:
    """Z adresy; bez ní produkt, ve kterém se výsledek měří (první)."""
    from .membership import products_by_metric

    get = request.GET
    sport = next((s for s in thresholds.user_sports(request.user)
                  if str(s.pk) == (get.get("pro") or "")), None)
    test = get.get("test") or ""
    test = Protocol.objects.filter(pk=test, protocol_metrics__metric=metric).first() \
        if test.isdigit() else None
    product = TestKind.objects.filter(code=get["produkt"]).first() if get.get("produkt") else None
    if product is None and sport is None and test is None:
        product = next(iter(products_by_metric([metric.pk]).get(metric.pk, [])), None)
    return Place(product, sport, test)


def _missing(place, state) -> list[str]:
    """Nezodpovězené otázky; ze stránky sportu jen to, co se u sportu hlídá."""
    only_sport = place.sport is not None and place.product is None and place.test is None
    return [q.key for q in (sport_state.missing(state) if only_sport else state.missing)]


def _next_question(place, state, question: str) -> str:
    """Další nezodpovězená otázka za touto – vždy dopředu; žádná = ""."""
    keys = list(state.answers)
    after = keys[keys.index(question) + 1:] if question in keys else keys
    return next((k for k in _missing(place, state) if k in after), "")


def _onward(request, metric, place, question: str):
    """Kam po otázce: další otázka, další nehotový výsledek produktu (sportu), nebo zpátky."""
    user = request.user
    state = answers.result(user, metric, place.sport)
    if key := _next_question(place, state, question):
        return redirect(place.url(metric, key))
    if place.test is not None:
        return redirect(place.url(metric))
    if place.product is not None:
        metrics = [r.metric for r in answers.product(user, place.product).results]
        found = answers.Answers(metrics, user.organization)
        results = [found.state(m, place.sport) for m in metrics]
    elif place.sport is not None:
        results = sport_state.sport(user, place.sport).results
    else:
        return redirect(place.url(metric))
    order = [r.metric.pk for r in results]
    after = results[order.index(metric.pk) + 1:] if metric.pk in order else []
    upcoming = next((r for r in after if _missing(place, r)), None)
    if upcoming is None:
        return redirect(place.back[0] + ("&hotovo=1" if place.product is not None else ""))
    messages.info(request, f"{metric.name}: hotovo. Další výsledek je {upcoming.metric.name}.")
    return redirect(place.url(upcoming.metric, _missing(place, upcoming)[0]))


def _may_edit(user, metric, sport, question: str) -> bool:
    if question == MEANING:
        return result_setup.may_edit_texts(user, metric)
    return thresholds.may_decide(user, metric, sport)


def _save(metric, user, question: str, post, sport=None) -> tuple[str, list[str]]:
    """Uloží odpověď; vrací (co se uložilo, upozornění)."""
    if question == MEANING:
        return result_setup.save_meaning(metric, user, post), []
    if question == COMPARE:
        return "Srovnání je uložené.", result_setup.save_comparisons(metric, user, post, sport)
    if question == CHANGE:
        return result_setup.save_change(metric, user, post, sport), []
    return result_setup.save_alert(metric, user, post, sport), []


def _meaning_form(metric, user, post) -> dict:
    """Věta pro klienta a další texty: pro trenéra a jak probíhá test."""
    from apps.reports import llm

    drafts, source = {}, ""
    if post and post.get("akce") == "navrhnout":
        try:
            drafts, source = result_setup.suggest_texts(metric, user), "navrhl jazykový model"
        except result_setup.SetupError as exc:
            drafts = {"chyba": str(exc)}
        post = None
    text = post.get("popis", "") if post else drafts.get("popis") or metric.athlete_text
    if not text and not post:
        text, source = result_setup.meaning_suggestion(metric, user)
    mark = result_setup.text_mark
    return {"text": text, "source": source, "max_text": result_setup.MAX_TEXT,
            "otisk": mark(metric.athlete_text), "otisk_trener": mark(metric.coach_text),
            "navrh_chyba": drafts.get("chyba", ""), "navrhnout": llm.is_enabled(),
            "coach": post.get("trener", "") if post else
            metric.coach_text or drafts.get("trener", ""),
            "popisy_testu": [{"test": t, "pole": f"test_{t.pk}", "otisk": mark(t.athlete_text),
                              "text": post.get(f"test_{t.pk}", "") if post else
                              t.athlete_text or drafts.get(f"test_{t.pk}", "")}
                             for t in result_setup.described_tests(metric)
                             if result_setup.may_edit_texts(user, t)]}


def _form(request, metric, question: str, sport) -> dict:
    """Co stránka otázky nabídne (už vyplněné hodnoty po chybě zůstanou)."""
    user, post = request.user, request.POST if request.method == "POST" else None
    if question == MEANING:
        return _meaning_form(metric, user, post)
    typed = {k: post.get(k, "") for k in BLANK} if post else dict(BLANK)
    if question == COMPARE:
        state = result_setup.compare_state(metric, user, sport)
        if post:
            chosen = set(post.getlist("srovnani"))
            for choice in state.literature + state.lab:
                choice.checked = choice.value in chosen or (choice.checked and bool(choice.locked))
            state.own["checked"] = "nasi" in chosen
        return {"compare": state, "typed": typed, "typing": bool(post)
                and "vlastni" in post.getlist("srovnani")}
    if question == CHANGE:
        from apps.core import modules

        state = result_setup.change_state(metric, user, sport)
        if post:
            state["default"] = post.get("zmena") or state["default"]
        only = modules.mdc_only()
        return {"change": state, "typed": {**typed, "mdc": post.get("mdc", "") if post else ""},
                "jen_pro": only.names if only is not None and sport is None
                and metric.pk not in only.metrics else ()}
    state = result_setup.alert_state(metric, user, sport, editing=request.GET.get("pravidlo", ""))
    if post and post.get("akce") == "pouzit":
        state["form"].update(op=post.get("operator", "<"), value=post.get("prah", ""),
                             text=post.get("doporuceni", ""), source=post.get("odkud", ""))
    return {"alert": state, "adding": bool(request.GET.get("pravidlo")) or not state["active"]
            or bool(post), "may_general": thresholds.may_decide(user, metric)}


def _preview(request, metric, place, question: str):
    """Ukázka zprávy s ještě neuloženou odpovědí: zkusí se uložit a pak se vše vrátí zpět."""
    user, sport = request.user, place.sport
    with transaction.atomic():
        try:
            if _may_edit(user, metric, sport, question):
                _save(metric, user, question, request.POST, sport)
        except result_setup.ERRORS:
            metric.refresh_from_db()          # rozepsaná odpověď zatím nejde použít
        html = render(request, "catalog/_result_preview.html", {
            "preview": result_preview.build(metric, user, current=question, sport=sport)})
        transaction.set_rollback(True)
    return html


@login_required
def result_setup_view(request, pk):
    user, metric = request.user, _metric(request, pk)
    place = _place(request, metric)
    sport = place.sport
    keys = [q.key for q in answers.questions(user.organization, metric, sport)]
    question = request.GET.get("otazka") or ""
    question = question if question in keys else ""
    can_edit = _may_edit(user, metric, sport, question)

    if request.method == "POST":
        if request.POST.get("nahled"):
            return _preview(request, metric, place, question)
        if not can_edit:
            messages.error(request, "Výsledek nastavuje " + _deciders(user, metric, sport)
                           + (f", odpovídá za {sport.phrase}." if sport else
                              " – odpovídá za produkt."))
            return redirect(place.url(metric, question))
        done = _act(request, metric, place, question)
        if done is not None:
            return done

    state = answers.result(user, metric, sport)
    questions = [{"q": q, "n": n, "answered": state.answers[q.key], "current": q.key == question,
                  "own": q.key in state.own, "waiting": q.key in state.waiting,
                  "may_edit": _may_edit(user, metric, sport, q.key),
                  "url": place.url(metric, q.key)}
                 for n, q in enumerate(answers.questions(user.organization, metric, sport), 1)]
    current = next((q for q in questions if q["current"]), None)
    back_url, back_name = place.back
    context = {
        "metric": metric, "place": place, "sport": sport, "can_edit": can_edit,
        "back_url": back_url, "back_name": back_name,
        "tests": ", ".join(t.name for t in result_setup.described_tests(metric)),
        "deciders": "" if can_edit else _deciders(user, metric, sport), "state": state,
        "questions": questions, "current": current, "unit": result_setup._unit(metric).strip(),
        "preview": result_preview.build(metric, user, state=state, current=question, sport=sport),
        "pro_koho": _scopes(user, metric, place, question) if question != MEANING else None,
    }
    if current is not None and can_edit:
        context.update(_form(request, metric, question, sport))
    return render(request, "catalog/result.html", context)


def _deciders(user, metric, sport=None) -> str:
    from .threshold_views import deciders

    return ", ".join(deciders(user, metric, sport)) or "správce"


def _scopes(user, metric, place, question: str) -> dict:
    """
    Volba Pro koho: všichni a sporty, které u výsledku mají něco vlastního (i ten, ze kterého se
    přišlo); ostatní sporty jsou v rozbalovacím výběru.
    """
    shown = result_setup.sports_with_own(metric, user)
    if place.sport is not None and place.sport not in shown:
        shown.append(place.sport)
    return {"vsichni": place.url(metric, question, everyone=True),
            "sporty": [(s, place.url(metric, question, sport=s)) for s in shown],
            "dalsi": [(s, place.url(metric, question, sport=s))
                      for s in thresholds.user_sports(user) if s not in shown]}


def _act(request, metric, place, question: str):
    """Tlačítka otázky; None = zůstat na stránce s vyplněnými hodnotami (chyba, návrh modelu)."""
    user, post, sport = request.user, request.POST, place.sport
    action = post.get("akce") or ""
    if not question:
        return redirect(place.url(metric))
    if action == "preskocit":
        return _onward(request, metric, place, question)
    if action == "navrhnout" and question == MEANING:
        return None
    try:
        if action == "bez" and question == ALERT:
            if not thresholds.may_decide(user, metric):
                raise result_setup.SetupError("Bez upozornění platí pro všechny sporty, nastaví "
                                              "to metodik produktu.")
            text, warnings = result_setup.set_no_alert(metric, user), []
        elif action in ("zrusit", "prijmout", "odmitnout") and question == ALERT:
            text = result_setup.decide_rule(metric, user, post.get("pravidlo") or "", action,
                                            sport)
            record(request, AuditLog.Action.UPDATE, metric, vysledek=metric.code, otazka=question,
                   akce=action)
            messages.success(request, text)
            return redirect(place.url(metric, ALERT))
        else:
            text, warnings = _save(metric, user, question, post, sport)
    except result_setup.ERRORS as exc:
        messages.error(request, str(exc))
        metric.refresh_from_db()
        return None
    record(request, AuditLog.Action.UPDATE, metric, vysledek=metric.code, otazka=question,
           **({"pro": sport.name} if sport else {}))
    messages.success(request, text)
    for warning in warnings:
        messages.warning(request, warning)
    return _onward(request, metric, place, question)
