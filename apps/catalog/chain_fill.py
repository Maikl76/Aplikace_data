"""
Hodnocení sportu → Doplnit návrhy z knihovny (docs/hodnoceni-sportu.md).

Jedno klepnutí projde buňky, které ve sportu chybějí, a pustí návrhy AI jeden po
druhém (lokální model zvládne jeden dotaz naráz):

1. normy a MDC u ukazatelů bez nich – podle důležitosti schopnosti (rozhodující
   první); AI hledá v knihovně článků (s podklady z celého textu) a v PubMedu;
2. pravidla u ukazatelů rozhodujících a důležitých schopností – jen ze zařazených
   článků knihovny pro sport, ve kterých AI hranici našla (nebo je ještě nečetla);
3. poznatky ze zařazených článků sportu, ze kterých poznatek ještě nevznikl.

Nic se samo neschvaluje: návrhy čekají ve svých frontách (normy, MDC, pravidla,
poznatky) stejně jako po klepnutí na stránce ukazatele. Modelu odchází jen
katalog a články – nic o sportovcích.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import chain
from .models import MetricDef, SportDemand, SportFill, ThresholdSearch

logger = logging.getLogger(__name__)

MAX_SEARCHES = 8          # norem a MDC na jedno klepnutí (každé hledání = dva dotazy na model)
MAX_RULES = 3             # běhů pravidel na jedno klepnutí (každý až pět článků)
STALLED_MINUTES = 30      # tak dlouho bez pohybu → běh se nedokončil (restart aplikace)

WAITING, RUNNING, FOUND, NOTHING, SKIPPED, FAILED = (
    "ceka", "bezi", "navrh", "nic", "preskoceno", "chyba")
TASK_STATES = {WAITING: "čeká", RUNNING: "právě běží", FOUND: "návrh", NOTHING: "nic",
               SKIPPED: "přeskočeno", FAILED: "chyba"}
KIND_LABELS = {"nor": "Norma", "mdc": "MDC", "pravidla": "Pravidla", "poznatky": "Poznatky"}


class FillError(Exception):
    """Doplnit návrhy teď nejde – text pro uživatele."""


def may_fill(user, sport) -> bool:
    """Správce, nebo metodik s nastavením sportů, který pro tento sport pracuje."""
    from apps.core import access

    from . import protocol_setup

    if access.manage(user):
        return True
    return protocol_setup.can_edit_sports(user) and access.sport_allowed(user, sport.pk)


def available() -> bool:
    from . import threshold_ai

    return threshold_ai.available()


def unavailable_reason() -> str:
    from . import threshold_ai

    return threshold_ai.unavailable_reason()


def stalled(fill) -> bool:
    return (fill.status == SportFill.Status.RUNNING
            and fill.updated_at < timezone.now() - timedelta(minutes=STALLED_MINUTES))


def latest(sport):
    """Poslední doplnění pro sport; nedokončené po restartu aplikace se uzavře."""
    fill = SportFill.objects.filter(sport=sport).select_related("started_by").first()
    if fill is not None and stalled(fill):
        fill.status = SportFill.Status.FAILED
        fill.notes = [*fill.notes, "Doplňování se nedokončilo (aplikace se mezitím "
                                   "restartovala) – spusťte ho znovu."]
        fill.finished_at = timezone.now()
        fill.save(update_fields=["status", "notes", "finished_at", "updated_at"])
    return fill


# --- plán ----------------------------------------------------------------------------------------

def _task(kind: str, metric=None, demand=None, *, name: str = "") -> dict:
    where = (f"{demand.ability.name} · {demand.get_importance_display()}" if demand is not None
             else "")
    return {"druh": kind, "metric": metric.pk if metric is not None else None,
            "nazev": name or (metric.name if metric is not None else ""), "kde": where,
            "stav": WAITING, "zaznam": None, "vysledek": ""}


def tried(sport) -> dict:
    """
    Úkoly, které od poslední změny v knihovně článků skončily bez návrhu:
    {(druh, ukazatel): kdy}. Další klepnutí je nezkouší znovu – výsledek by byl stejný.
    """
    from django.db.models import Max

    from apps.evidence.models import Article

    changed = Article.objects.aggregate(last=Max("updated_at"))["last"]
    fills = SportFill.objects.filter(sport=sport, status=SportFill.Status.DONE)
    if changed is not None:
        fills = fills.filter(created_at__gt=changed)
    out = {}
    for fill in fills.order_by("created_at"):
        for task in fill.tasks:
            key = (task.get("druh"), task.get("metric"))
            if task.get("stav") == NOTHING:
                out[key] = fill.created_at
            elif task.get("stav") == FOUND:
                out.pop(key, None)
    return out


def plan(data: dict) -> tuple[list[dict], list[str]]:
    """
    Úkoly pro chybějící buňky řetězu (chain.build) a poznámky, co z knihovny nevznikne.
    Pořadí: normy a MDC podle důležitosti schopnosti, pak pravidla, pak poznatky.
    """
    from apps.evidence import insight_ai
    from apps.rules import ai as rules_ai

    sport = data["sport"]
    done_before = tried(sport)
    skipped = []

    def fresh(task) -> bool:
        if (task["druh"], task["metric"]) in done_before:
            skipped.append(f"{KIND_LABELS[task['druh']]} – {task['nazev']}")
            return False
        return True

    ordered = [(a["demand"], r) for a in data["abilities"] for r in a["rows"]] + \
              [(None, r) for r in data["others"]]
    searches, seen = [], set()
    for demand, row in ordered:
        for key in ("position", "change"):
            kind = row[key].fill
            if kind and (kind, row["metric"].pk) not in seen:
                seen.add((kind, row["metric"].pk))
                searches.append(_task(kind, row["metric"], demand))

    important = SportDemand.Importance.IMPORTANT
    rules, without_articles, seen = [], [], set()
    for demand, row in ordered:
        metric = row["metric"]
        if (demand is None or demand.importance < important
                or row["rules"].fill != "pravidla" or metric.pk in seen):
            continue
        seen.add(metric.pk)
        if rules_ai.topic_articles(metric, sport):
            rules.append(_task("pravidla", metric, demand))
        else:
            without_articles.append(metric.name)

    insights = []
    if any(a["demand"].importance >= important and a["insights"].fill == "poznatky"
           for a in data["abilities"]):
        if insight_ai.waiting_articles(sport):
            insights.append(_task("poznatky", name=f"ze zařazených článků pro {sport.name}"))
        else:
            insights = None

    notes = []
    if without_articles:
        notes.append(f"Pravidla pro {', '.join(without_articles)}: v knihovně není zařazený "
                     f"článek pro {sport.name}, ve kterém by AI hranici našla – pravidlo "
                     "z knihovny nevznikne (nevadí, když ji literatura neuvádí).")
    if insights is None:
        insights = []
        notes.append(f"Poznatky: v knihovně není zařazený článek pro {sport.name}, ze kterého "
                     "by poznatek ještě nevznikl – přidejte článek s výsledky pro tento sport.")
    searches = [t for t in searches if fresh(t)]
    rules = [t for t in rules if fresh(t)]
    insights = [t for t in insights if fresh(t)]
    if skipped:
        notes.append(f"Bez návrhu už skončilo (od poslední změny v knihovně článků): "
                     f"{'; '.join(skipped)}. Znovu se to zkusí, až v knihovně přibude nebo se "
                     "změní článek; norma a MDC jdou hned zkusit i u ukazatele (Navrhnout "
                     "z literatury).")
    left = max(0, len(searches) - MAX_SEARCHES) + max(0, len(rules) - MAX_RULES)
    if left:
        notes.append(f"Na jedno klepnutí nejvýš {MAX_SEARCHES} hledání norem a MDC "
                     f"a {MAX_RULES} běhy pravidel – zbývající ({left}) doplní další klepnutí.")
    return searches[:MAX_SEARCHES] + rules[:MAX_RULES] + insights, notes


# --- spuštění ------------------------------------------------------------------------------------

def start(sport, user, *, outer: bool = False, model: str | None = None) -> SportFill:
    """Naplánuje a spustí doplnění. Na pozadí; bez LLM_BACKGROUND (testy) hned."""
    from apps.reports.ai_models import default_model

    if not may_fill(user, sport):
        raise FillError("Doplnit návrhy smí správce nebo metodik tohoto sportu.")
    if not available():
        raise FillError(unavailable_reason())
    last = latest(sport)
    if last is not None and last.status == SportFill.Status.RUNNING:
        raise FillError("Doplňování návrhů pro tento sport už běží – průběh vidíte níže.")
    tasks, notes = plan(chain.build(sport, user, outer=outer))
    if not tasks:
        raise FillError(" ".join(["Z knihovny teď není co doplnit.", *notes]))
    fill = SportFill.objects.create(sport=sport, started_by=user, tasks=tasks, notes=notes,
                                    model=model or default_model())
    if not settings.LLM_BACKGROUND:
        execute(fill.pk)
        fill.refresh_from_db()
        return fill
    import threading

    def work():
        from django.db import connection

        try:
            execute(fill.pk)
        finally:
            connection.close()

    transaction.on_commit(lambda: threading.Thread(target=work, daemon=True).start())
    return fill


def execute(fill_pk: int) -> None:
    """Celé doplnění; nic nesmí nechat běh viset ve stavu „doplňuje se“."""
    try:
        _run(fill_pk)
    except Exception:
        logger.exception("Doplnění návrhů %s selhalo", fill_pk)
        SportFill.objects.filter(pk=fill_pk).update(status=SportFill.Status.FAILED,
                                                    finished_at=timezone.now())


def _run(fill_pk: int) -> None:
    fill = SportFill.objects.select_related("sport", "started_by").get(pk=fill_pk)
    for task in fill.tasks:
        task["stav"] = RUNNING
        fill.save(update_fields=["tasks", "updated_at"])
        try:
            task["zaznam"], task["stav"], task["vysledek"] = _do(task, fill)
        except Exception as exc:          # jeden úkol nesmí zastavit ostatní
            logger.exception("Úkol doplnění návrhů %s selhal", fill_pk)
            task["stav"], task["vysledek"] = FAILED, f"Nepodařilo se: {exc}"[:300]
        fill.save(update_fields=["tasks", "updated_at"])
    fill.status = SportFill.Status.DONE
    fill.finished_at = timezone.now()
    fill.save(update_fields=["status", "finished_at", "updated_at"])


def _waiting(count: int, what: str) -> str:
    """„1 návrh normy čeká“, „3 návrhy normy čekají“, „5 návrhů normy čeká na schválení“."""
    from apps.reports.narrative import plural

    noun = plural(count, "návrh", "návrhy", "návrhů")
    verb = "čekají" if 2 <= count <= 4 else "čeká"
    return f"{count} {noun} {what} {verb} na schválení."


def _nothing(search) -> str:
    """Proč hledání nic nepřineslo – krátce (celá poznámka hledání je na stránce ukazatele)."""
    offline = "PubMed teď nejde použít" in (search.note or "")
    if not search.candidates:
        return ("V knihovně není k ukazateli článek s abstraktem nebo podklady"
                + (" a PubMed teď nejde použít." if offline else " a PubMed nic nenašel."))
    return (f"Prošlé články: {search.candidates} – číslo, které by šlo ověřit větou ze zdroje, "
            "se nenašlo." + (" PubMed teď nejde použít – prošla se jen knihovna." if offline
                             else ""))


def _do(task: dict, fill) -> tuple[int | None, str, str]:
    """Jeden úkol: (záznam běhu, stav, výsledek jednou větou)."""
    from apps.evidence import insight_ai
    from apps.rules import ai as rules_ai

    from . import norm_ai, threshold_ai

    sport, user, model = fill.sport, fill.started_by, fill.model
    if user is None:
        return None, SKIPPED, "Účet, který doplňování spustil, už v aplikaci není."
    kind = task["druh"]
    metric = MetricDef.objects.filter(pk=task["metric"]).first() if task["metric"] else None
    if kind in ("nor", "mdc", "pravidla") and metric is None:
        return None, SKIPPED, "Ukazatel už v katalogu není."

    if kind in ("nor", "mdc"):
        try:
            if kind == "nor":
                search = norm_ai.start(metric, scope={"sport": sport}, user=user, model=model,
                                       defer=True)
                norm_ai.execute(search.pk)
            else:
                search = threshold_ai.start(metric, kind="mdc", scope={"sport": sport},
                                            user=user, model=model, defer=True)
                threshold_ai.execute(search.pk)
        except threshold_ai.SearchError as exc:
            return None, SKIPPED, str(exc)
        search.refresh_from_db()
        if search.status == ThresholdSearch.Status.FAILED:
            return search.pk, FAILED, search.note
        if search.found:
            return search.pk, FOUND, _waiting(search.found, "normy" if kind == "nor" else "MDC")
        return search.pk, NOTHING, _nothing(search)

    module = rules_ai if kind == "pravidla" else insight_ai
    try:
        if kind == "pravidla":
            run = rules_ai.start(user=user, metric=metric, sport=sport, model=model, defer=True)
        else:
            run = insight_ai.start(user=user, sport=sport, model=model, defer=True)
    except module.SuggestError as exc:
        return None, SKIPPED, str(exc)
    module.execute(run.pk)
    run.refresh_from_db()
    if run.status == run.Status.FAILED:
        return run.pk, FAILED, run.error or "Běh selhal."
    what = "pravidel" if kind == "pravidla" else "poznatků"
    if run.proposed:
        return run.pk, FOUND, _waiting(run.proposed, what)
    note = next((n.get("text") for n in run.notes if isinstance(n, dict) and n.get("text")), "")
    return run.pk, NOTHING, (f"Prošlé články: {run.articles} – návrh nevznikl."
                             + (f" {note}" if note else ""))


# --- stav pro stránku ----------------------------------------------------------------------------

def _queue_url(task: dict, sport) -> str:
    """Kde návrh čeká na schválení – s cestou zpět na Hodnocení sportu."""
    from urllib.parse import urlencode

    from django.urls import reverse

    if task["druh"] in ("nor", "mdc") and task.get("metric"):
        name = "norm_metric" if task["druh"] == "nor" else "mdc_metric"
        return chain.link(name, task["metric"], sport=sport)
    if task["druh"] == "pravidla":
        return chain.link("rules_settings", sport=sport)
    if task["druh"] == "poznatky":
        return reverse("insight_list") + "?" + urlencode({"sport": sport.pk, "zpet": "hodnoceni"})
    return ""


def view_state(fill) -> dict | None:
    """Poslední doplnění pro stránku: úkoly s popisky, kolik hotovo, co právě běží."""
    if fill is None:
        return None
    tasks = [{**t, "druh_label": KIND_LABELS.get(t["druh"], t["druh"]),
              "stav_label": TASK_STATES.get(t["stav"], t["stav"]),
              "url": _queue_url(t, fill.sport) if t["stav"] == FOUND else ""}
             for t in fill.tasks]
    done = sum(1 for t in tasks if t["stav"] not in (WAITING, RUNNING))
    return {"fill": fill, "tasks": tasks, "done": done, "total": len(tasks),
            "running": fill.status == SportFill.Status.RUNNING,
            "current": next((t for t in tasks if t["stav"] == RUNNING), None),
            "found": sum(1 for t in tasks if t["stav"] == FOUND)}
