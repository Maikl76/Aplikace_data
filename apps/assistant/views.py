"""
Asistentka – pohledy: panel (co teď, průvodci, dotazy), dotaz a vyzvednutí odpovědi,
hodnocení „pomohlo?“ a přehled dotazů pro správce.

Jen pro role laboratoře; portál sportovce a trenéra asistentku nemá (middleware je
sem ani nepustí). Asistentka nic nemění – jediné, co ukládá, je anonymní dotaz.
"""

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

from apps.core import access

from . import answer as answers
from . import targets, todo, tours
from .models import AssistantQuestion

SESSION_KEY = "asistentka_dotazy"
KEPT = 6            # kolik posledních dotazů si prohlížeč pamatuje (v relaci přihlášení)


def _lab_only(view):
    def wrapper(request, *args, **kwargs):
        if not access.is_lab(request.user):
            return HttpResponseForbidden("Asistentka je jen pro laboratoř.")
        return view(request, *args, **kwargs)
    wrapper.__name__ = view.__name__
    wrapper.__doc__ = view.__doc__
    return login_required(wrapper)


def _own(request) -> list[str]:
    return list(request.session.get(SESSION_KEY, []))


def _own_question(request, token) -> AssistantQuestion:
    """Dotaz, který položil tento prohlížeč (klíč má v relaci) – cizí vyzvednout nejde."""
    if str(token) not in _own(request):
        raise AssistantQuestion.DoesNotExist
    return AssistantQuestion.objects.get(token=token)


def _cards(request, allowed) -> list[dict]:
    by_token = {str(q.token): q for q in AssistantQuestion.objects.filter(token__in=_own(request))}
    ordered = [by_token[t] for t in reversed(_own(request)) if t in by_token]
    return [answers.card(answers.release_stalled(q), allowed) for q in ordered]


@_lab_only
def panel(request):
    """Obsah panelu: co teď, zeptat se, provedu vás (načítá se až po otevření)."""
    from apps.reports import llm

    user = request.user
    allowed = targets.for_user(user)
    user_tours = tours.for_user(user)
    return render(request, "assistant/panel.html", {
        "todo": todo.overview(user),
        "tours": user_tours,
        "tours_by_key": {t["key"]: t for t in user_tours},
        "cards": _cards(request, allowed),
        "llm_enabled": llm.is_enabled(),
        "page": request.GET.get("stranka", "")[:200],
        "is_admin": access.manage(user),
        "max_question": answers.MAX_QUESTION,
    })


@_lab_only
@require_POST
def ask(request):
    """Dotaz k aplikaci: pasáže nápovědy hned, odpověď modelu se dopíše (dotazování)."""
    user = request.user
    allowed = targets.for_user(user)
    own = _own(request)
    busy = AssistantQuestion.objects.filter(token__in=own[-1:],
                                            status=AssistantQuestion.Status.WRITING).first()
    if busy is not None and not answers.stalled(busy):
        return render(request, "assistant/_note.html", {
            "text": "Ještě píšu odpověď na předchozí dotaz – chvilku strpení."})
    question = answers.ask(user, request.POST.get("otazka", ""), request.POST.get("stranka", ""))
    if question is None:
        return render(request, "assistant/_note.html", {
            "text": "Napište otázku – třeba „Jak založím účet kolegovi?“"})
    request.session[SESSION_KEY] = (own + [str(question.token)])[-KEPT:]
    return render(request, "assistant/_answer.html", {"card": answers.card(question, allowed)})


@_lab_only
def answer(request, token):
    """Stav odpovědi (dotazování z panelu, dokud model píše)."""
    try:
        question = _own_question(request, token)
    except AssistantQuestion.DoesNotExist:
        return HttpResponseForbidden("Tenhle dotaz není váš.")
    question = answers.release_stalled(question)
    return render(request, "assistant/_answer.html", {
        "card": answers.card(question, targets.for_user(request.user))})


@_lab_only
@require_POST
def rate(request, token):
    """„Pomohlo?“ – ano / ne k vlastnímu dotazu."""
    try:
        question = _own_question(request, token)
    except AssistantQuestion.DoesNotExist:
        return HttpResponseForbidden("Tenhle dotaz není váš.")
    question.helpful = request.POST.get("pomohlo") == "1"
    question.save(update_fields=["helpful", "updated_at"])
    return render(request, "assistant/_rated.html", {"q": question})


@_lab_only
def example(request, kind):
    """
    Průvodce: adresa posledního záznamu daného druhu (testovací den, zpráva, karta…),
    na který účet smí – aby šel krok otevřít sám, i když uživatel záznam nezaložil.
    Vrací jen adresu; o záznamu samotném nic.
    """
    return JsonResponse({"url": tours.example(request.user, kind)})


FILTERS = {"bez": "bez odpovědi", "nepomohlo": "nepomohlo"}


@login_required
def questions(request):
    """Přehled dotazů asistentce pro správce: na co se lidé ptají a kde nevěděla."""
    user = request.user
    if not access.manage(user):
        return render(request, "core/odepreno.html",
                      {"duvod": "Dotazy asistentce vidí správce."}, status=403)
    rows = AssistantQuestion.objects.filter(organization=user.organization)
    chosen = request.GET.get("jen", "")
    if chosen == "bez":
        rows = rows.filter(status__in=[AssistantQuestion.Status.NOTHING,
                                       AssistantQuestion.Status.FAILED])
    elif chosen == "nepomohlo":
        rows = rows.filter(helpful=False)
    rows = list(rows[:200])
    for row in rows:
        row.answer_plain = answers.plain(row.answer)
        row.documents = list(dict.fromkeys(s.get("dokument", "") for s in row.sources))
    everything = AssistantQuestion.objects.filter(organization=user.organization)
    return render(request, "assistant/questions.html", {
        "rows": rows, "chosen": chosen if chosen in FILTERS else "", "filters": FILTERS,
        "total": everything.count(),
        "unanswered": everything.filter(status__in=[AssistantQuestion.Status.NOTHING,
                                                    AssistantQuestion.Status.FAILED]).count(),
        "unhelpful": everything.filter(helpful=False).count(),
    })
