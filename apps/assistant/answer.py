"""
Asistentka – odpověď na dotaz k aplikaci.

1. V nápovědě se najdou pasáže k otázce (apps.assistant.knowledge) – ty tazatel vidí hned.
2. Běží-li jazykový model (stejné pravidlo jako u souhrnů zpráv: lokální nebo v síti
   pracoviště, cloudový jen ve zkušebním provozu), složí z pasáží krátkou odpověď – na
   pozadí, stránka se na ni doptává. Bez modelu zůstanou pasáže.
3. Kód odpověď zkontroluje: odkazy jen značkou ``[[cil:klíč]]`` ze seznamu stránek, na
   které účet smí; zdroje ``[n]`` jen z předaných pasáží; žádné jiné adresy.

Model dostane otázku, pasáže nápovědy, roli účtu, stránku, na které se ptá, a **názvy**
nehotových kroků nastavení s počty. O sportovcích nedostane nic. Dotaz se ukládá bez účtu.
"""

from __future__ import annotations

import html
import logging
import re
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from . import knowledge, targets, todo
from .models import AssistantQuestion

logger = logging.getLogger(__name__)

MAX_QUESTION = 500
MAX_PASSAGES = 6
MIN_QUESTION = 3
NO_MODEL = "Jazykový model tu teď neběží – ukazuji, co k tomu říká nápověda."

SYSTEM = """Jsi Asistentka – nápověda aplikace pro funkční testování sportovců v laboratoři. \
Radíš lidem z laboratoře, jak aplikaci nastavit a používat. Jsi program, ne člověk.

Pravidla:
1. Odpovídej česky, věcně a krátce: nejvýš asi osm vět, nebo krátký číslovaný postup. Vykej.
2. Vycházej JEN z pasáží nápovědy, které dostaneš. Co v nich není, nevíš – řekni to jednou \
větou a doporuč poslat Připomínku správci. Nic si nedomýšlej, zvlášť ne čísla, prahy, názvy \
tlačítek a stránek.
3. Za tvrzení uveď číslo pasáže v hranatých závorkách, například [2].
4. Kde se to v aplikaci dělá, řekni značkou [[cil:klíč]] – jen s klíčem ze seznamu stránek. \
Jiné odkazy ani adresy nepiš.
5. O konkrétních sportovcích nic nevíš a výsledky nevykládáš. Na takový dotaz odpověz, že \
výsledky vykládá zpráva a diagnostik.
6. Sama v aplikaci nic neděláš – jen radíš a ukazuješ, kde to je.
7. Piš v odstavcích nebo číslovaným seznamem; žádné nadpisy ani tabulky."""


def user_context(user, page: str) -> dict:
    """Co se o tazateli předá modelu: role, stránka, nehotové kroky (názvy, počty), cíle."""
    return {"role": user.get_role_display(), "page": page,
            "pending": todo.pending_titles(user), "targets": targets.for_user(user)}


def _prompt(question: str, passages, context: dict) -> list[dict]:
    pages = "\n".join(f"- {key} – {t['title']}" for key, t in context["targets"].items())
    pending = "; ".join(context["pending"]) or "nic"
    blocks = "\n\n".join(f"[{n}] {p.source} › {p.heading}\n{p.text}"
                         for n, p in enumerate(passages, start=1))
    user = (f"Kdo se ptá: role {context['role']}; je na stránce {context['page'] or '?'}.\n"
            f"Nehotové kroky jeho nastavení (v závorce počet): {pending}.\n\n"
            f"Stránky, na které smíš odkázat (klíč – název):\n{pages}\n\n"
            f"Pasáže nápovědy:\n\n{blocks}\n\nOtázka: {question}")
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


TARGET = re.compile(r"\[\[\s*cil\s*:\s*([a-z0-9_]+)\s*\]\]", re.I)
CITATION = re.compile(r"\[(\d{1,2})\]")
URL = re.compile(r"(?:https?://|www\.)\S+", re.I)
BROKEN = re.compile(r"\[\[[^\]]*\]\]")


def clean(text: str, passage_count: int, allowed: dict) -> tuple[str, list[str]]:
    """
    Odpověď modelu po kontrole: neznámé cíle a zdroje pryč, žádné adresy.
    Vrací (text se značkami [[cil:klíč]] a [n], použité cíle).
    """
    text = URL.sub("", text or "")
    used: list[str] = []

    def keep_target(match):
        key = match.group(1).lower()
        if key not in allowed:
            return ""
        if key not in used:
            used.append(key)
        return f"[[cil:{key}]]"

    text = TARGET.sub(keep_target, text)
    # zbylé dvojité závorky (zkomolená značka) pryč – ale ne ty ověřené
    text = BROKEN.sub(lambda m: m.group(0) if TARGET.fullmatch(m.group(0)) else "", text)
    text = CITATION.sub(lambda m: m.group(0) if 1 <= int(m.group(1)) <= passage_count else "",
                        text)
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.M)             # nadpisy Markdownu
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" +([.,;:])", r"\1", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text, used


def render(text: str, allowed: dict) -> str:
    """Zkontrolovaná odpověď → bezpečné HTML (odkazy „otevřít a ukázat“, zdroje)."""
    out = html.escape(text, quote=False)
    out = re.sub(r"\*\*([^*\n]+)\*\*", r"<strong>\1</strong>", out)

    def link(match):
        target = allowed.get(match.group(1).lower())
        if target is None:
            return ""
        return (f'<a class="asist-cil" href="{html.escape(target["url"])}" '
                f'data-asist-ukaz="{html.escape(target["selector"])}" '
                f'data-asist-text="{html.escape(target["title"])}">{html.escape(target["title"])}'
                "</a>")

    out = TARGET.sub(link, out)
    out = CITATION.sub(r'<sup class="asist-zdroj">[\1]</sup>', out)
    return out.replace("\n", "<br>")


def plain(text: str) -> str:
    """Odpověď pro přehled správce: značky cílů nahrazené názvem stránky."""
    all_targets = {t.key: t.title for t in targets.TARGETS}
    return TARGET.sub(lambda m: "„" + all_targets.get(m.group(1).lower(), m.group(1)) + "“",
                      text or "")


def passages_of(question: AssistantQuestion) -> list:
    """Pasáže, ze kterých dotaz vyšel (které v nápovědě ještě jsou)."""
    by_key = knowledge.index().by_key
    return [p for p in (by_key.get(s.get("klic", "")) for s in question.sources) if p]


def ask(user, text: str, page: str = "") -> AssistantQuestion | None:
    """
    Založí dotaz (bez účtu), najde pasáže a případně spustí psaní odpovědi modelem.
    Vrací None, když je otázka prázdná.
    """
    from apps.reports import llm

    text = " ".join((text or "").split())[:MAX_QUESTION]
    if len(text) < MIN_QUESTION:
        return None
    found = knowledge.search(text, limit=MAX_PASSAGES)
    question = AssistantQuestion(
        organization=user.organization, page=(page or "")[:200], question=text,
        sources=[{"klic": p.key, "dokument": p.source, "nadpis": p.heading} for p in found])
    context = user_context(user, page)
    question.targets = [t["key"] for t in targets.for_passages(found, context["targets"])]
    if not found:
        question.status = AssistantQuestion.Status.NOTHING
    elif not llm.is_enabled():
        question.status = AssistantQuestion.Status.PASSAGES
        question.note = NO_MODEL
    else:
        question.status = AssistantQuestion.Status.WRITING
    question.save()
    if question.is_writing:
        _start(question.pk, context)
        if not settings.LLM_BACKGROUND:
            question.refresh_from_db()          # odpověď se napsala hned – ukázat ji rovnou
    return question


def _start(pk: int, context: dict) -> None:
    """Na pozadí ve vlákně (jako souhrny zpráv); bez LLM_BACKGROUND – v testech – hned."""
    if not settings.LLM_BACKGROUND:
        write(pk, context)
        return
    import threading

    from django.db import connection, transaction

    def run():
        try:
            write(pk, context)
        except Exception as exc:  # dotaz nesmí zůstat viset ve stavu „píše“
            logger.exception("Odpověď asistentky na dotaz %s selhala", pk)
            AssistantQuestion.objects.filter(pk=pk, status=AssistantQuestion.Status.WRITING) \
                .update(status=AssistantQuestion.Status.FAILED, note=str(exc)[:300])
        finally:
            connection.close()

    transaction.on_commit(lambda: threading.Thread(target=run, daemon=True).start())


def write(pk: int, context: dict) -> AssistantQuestion:
    """Model složí odpověď z pasáží; po kontrole se uloží k dotazu."""
    from apps.reports import llm

    question = AssistantQuestion.objects.get(pk=pk)
    passages = passages_of(question)
    try:
        reply = llm.chat(_prompt(question.question, passages, context))
    except llm.LLMError as exc:
        question.status = AssistantQuestion.Status.FAILED
        question.note = f"Model odpověď nedal: {exc}"[:300]
        question.save(update_fields=["status", "note", "updated_at"])
        return question
    text, used = clean(reply.text, len(passages), context["targets"])
    question.model, question.seconds = reply.model, reply.seconds
    if not text:
        question.status = AssistantQuestion.Status.FAILED
        question.note = "Model vrátil prázdnou odpověď."
    else:
        question.status = AssistantQuestion.Status.ANSWERED
        question.answer = text
        # stránky, které jmenovala odpověď; když žádnou, zůstanou ty k nalezeným pasážím
        question.targets = used[:4] or question.targets
    question.save(update_fields=["status", "answer", "note", "model", "seconds", "targets",
                                 "updated_at"])
    return question


def stalled(question: AssistantQuestion) -> bool:
    """Psaní, které se nedokončilo (restart aplikace, model neodpověděl)."""
    from apps.reports.ai_models import default_model, timeout_for

    if not question.is_writing:
        return False
    limit = timeout_for(default_model()) + 60
    return question.created_at < timezone.now() - timedelta(seconds=limit)


def release_stalled(question: AssistantQuestion) -> AssistantQuestion:
    if stalled(question):
        question.status = AssistantQuestion.Status.FAILED
        question.note = "Model neodpověděl včas – ukazuji, co k tomu říká nápověda."
        question.save(update_fields=["status", "note", "updated_at"])
    return question


def card(question: AssistantQuestion, allowed: dict) -> dict:
    """Podklad pro kartu odpovědi v panelu."""
    passages = passages_of(question)
    shown = [{"n": n, "source": p.source, "heading": p.heading, "url": p.url,
              "html": knowledge.render(p.text)} for n, p in enumerate(passages, start=1)]
    return {
        "q": question,
        "answer_html": render(question.answer, allowed) if question.answer else "",
        "passages": shown,
        "targets": [allowed[key] for key in question.targets if key in allowed],
        "nothing": question.status == AssistantQuestion.Status.NOTHING,
    }
