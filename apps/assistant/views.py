"""
Asistentka – pohledy: panel (co teď, průvodci, dotazy), dotaz a vyzvednutí odpovědi,
hodnocení „pomohlo?“, přehled dotazů pro správce a hlas (řeč na text, čtení nahlas).

Jen pro role laboratoře; portál sportovce a trenéra asistentku nemá (middleware je
sem ani nepustí). Asistentka nic nemění – jediné, co ukládá, je anonymní dotaz.
Nahrávka řeči se neukládá vůbec a řeč, která není oslovením, se zahodí.
"""

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

from apps.core import access

from . import answer as answers
from . import targets, todo, tours
from . import voice as voices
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


# --- hlas ------------------------------------------------------------------------------

def _flag(request, name: str) -> bool:
    return request.POST.get(name) == "1"


@_lab_only
@require_POST
def voice(request):
    """
    Co bylo řečeno a co s tím. V laboratoři přijde úsek řeči (WAV) a přepíše se v tomto
    počítači; ve zkušebním provozu přijde text, který rozpoznal prohlížeč. Vrací jen výklad
    (povel, otázka…) – řeč, která není oslovením ani povelem průvodce, se nevrací.
    Nic se tu neukládá.
    """
    mode = voices.stt_mode()
    if mode == "off":
        return JsonResponse({"chyba": "Hlas je vypnutý."}, status=404)
    if mode == "local":
        # Větší tělo by Django při čtení odložil do dočasného souboru – nahrávka se ale
        # nesmí dostat na disk ani na chvíli. Proto se odmítne dřív, než se začne číst.
        if int(request.META.get("CONTENT_LENGTH") or 0) > voices.MAX_BYTES + voices.FORM_OVERHEAD:
            return JsonResponse({"chyba": "Nahrávka chybí nebo je moc dlouhá."}, status=400)
        upload = request.FILES.get("zvuk")
        if upload is None or upload.size > voices.MAX_BYTES:
            return JsonResponse({"chyba": "Nahrávka chybí nebo je moc dlouhá."}, status=400)
        try:
            text = voices.transcribe(voices.read_wav(upload.read()))
        except voices.BadAudio as exc:
            return JsonResponse({"chyba": str(exc)}, status=400)
        except voices.NotReady as exc:
            return JsonResponse({"chyba": str(exc)}, status=503)
    else:
        text = request.POST.get("text", "")
    return JsonResponse(voices.interpret(
        text, user=request.user, tour=_flag(request, "pruvodce"),
        labels=request.POST.get("tlacitka", "[]"), addressed=_flag(request, "osloveno"),
        pending=_flag(request, "ceka")))


@_lab_only
@require_POST
def speak(request):
    """Text → zvuk místním hlasem (Piper). Čte jen to, co prohlížeč už ukazuje."""
    if voices.tts_mode() != "piper":
        return JsonResponse({"chyba": "Místní hlas je vypnutý."}, status=404)
    text = voices.speakable(request.POST.get("text", ""))
    if not text:
        return JsonResponse({"chyba": "Není co číst."}, status=400)
    try:
        audio = voices.synthesize(text)
    except voices.NotReady as exc:
        return JsonResponse({"chyba": str(exc)}, status=503)
    response = HttpResponse(audio, content_type="audio/wav")
    response["Cache-Control"] = "no-store"
    return response


@_lab_only
def voice_status(request):
    """Je hlas připravený? (Při prvním zapnutí začne načítat modely na pozadí.)"""
    if not voices.enabled():
        return JsonResponse({"chyba": "Hlas je vypnutý."}, status=404)
    return JsonResponse(voices.warm_up())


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
        first = row.sources[0] if row.sources else {}
        row.first_heading = first.get("nadpis", "")
        # pasáž vybral model z častých otázek – hledání podle slov ji nenašlo
        row.picked = bool(first.get("vybral_model"))
    everything = AssistantQuestion.objects.filter(organization=user.organization)
    return render(request, "assistant/questions.html", {
        "rows": rows, "chosen": chosen if chosen in FILTERS else "", "filters": FILTERS,
        "total": everything.count(),
        "unanswered": everything.filter(status__in=[AssistantQuestion.Status.NOTHING,
                                                    AssistantQuestion.Status.FAILED]).count(),
        "unhelpful": everything.filter(helpful=False).count(),
    })
