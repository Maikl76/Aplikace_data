"""
Návrhy poznatků z článků pomocí jazykového modelu.

Model z textu článku (hlavní zjištění, poznatky z podkladů článku, abstrakt nebo text
PDF) navrhne nejvýš čtyři poznatky dvou druhů – co ve sportu rozhoduje a co funguje
v tréninku – každý s doslovnou větou z článku. Podklady (Article.ai_podklady) vypsala AI
při zpracování článku z celého textu, s větou ověřenou proti textu – PDF proto nemusí
být v aplikaci uložené. Aplikace návrh **zkontroluje v kódu** (schopnost a sport ze seznamu,
věta opravdu v textu, nic zdvojeného ani dřív zamítnutého) a uloží ho jako **návrh**:
do zpráv jde až po schválení metodikem sportu (apps.evidence.insights).

Běží na pozadí (jako návrhy pravidel); bez LLM_BACKGROUND (testy) hned.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import insights
from .models import Article, Insight, InsightRun

logger = logging.getLogger(__name__)

MAX_ARTICLES = 10         # článků na jeden běh „pro sport“
MAX_PER_ARTICLE = 4       # uložených návrhů z jednoho článku
STALLED_MINUTES = 30
KINDS = {"naroky": Insight.Kind.DEMAND, "trenink": Insight.Kind.TRAINING}

PROMPT = """Jsi metodik laboratoře funkční diagnostiky na fakultě tělesné výchovy \
a sportu. Z vědeckého článku vybíráš POZNATKY, které laboratoř použije ve zprávách \
klientům. Každý tvůj návrh zkontroluje a schválí metodik sportu.

Dva druhy poznatků ("druh"):
- "naroky": co ve sportu rozhoduje – článek svými výsledky ukazuje, že schopnost souvisí \
s výkonem ve sportu, nebo že ji lepší sportovci mají vyšší.
- "trenink": co funguje v tréninku – článek svými výsledky ukazuje, že určitý druh \
tréninku schopnost zlepšil.

Pravidla, která nesmíš porušit:
1. Poznatek navrhni JEN tehdy, když ho článek svými výsledky opravdu dokládá. Úvod, \
hypotézy ani obecná tvrzení nestačí. Když takový poznatek v článku není, vrať \
{"poznatky": []}.
2. Ke každému poznatku uveď v poli "citace" DOSLOVNOU větu z článku (v jazyce článku, \
přesně jak v textu stojí), která poznatek dokládá.
3. "schopnost" je kód ze seznamu schopností. Poznatek, který se k žádné schopnosti \
ze seznamu nehodí, nenavrhuj.
4. "sport" je kód ze seznamu sportů, když poznatek platí pro tento sport; prázdný, \
když platí obecně.
5. "zjisteni": česky jednou až dvěma větami, co studie zjistila – s čísly ze studie \
a s tím, kdo ve studii byl.
6. "pro_klienta": česky JEDNA věta pro klienta nebo trenéra, bez čísel a bez \
dávkování. U druhu "naroky" proč na schopnosti ve sportu záleží; u druhu "trenink" \
směr tréninku (co zařadit), ne předpis – žádné počty sérií, opakování, procenta ani \
kolikrát týdně.
   U druhu "trenink" navíc do pole "plan" česky vypiš, jak se ve studii trénovalo: kolik \
týdnů, kolikrát týdně a které cviky, každý cvik na vlastní řádek s „• “ na začátku, se \
sériemi a opakováními. Jen to, co v textu článku stojí; co neuvádí, vynech. Když článek \
dávku ani cviky neuvádí, nech "plan" prázdný.
7. Neslibuj výsledek a nepiš diagnózy. Kde měla studie malý vzorek nebo jinou \
populaci, formuluj opatrně.
8. Nejvýš čtyři poznatky.
9. Když text obsahuje POZNATKY Z ČLÁNKU, vycházej hlavně z nich – vypsala je AI \
z celého textu článku. Citaci pak opiš z řádku „Věta“ přesně, jak tam stojí.

Odpověz POUZE objektem JSON v tomto tvaru:
{"poznatky": [{"druh": "naroky|trenink", "schopnost": "kód", "sport": "kód nebo prázdné",
"zjisteni": "…", "pro_klienta": "…", "plan": "…", "citace": "doslovná věta z článku"}]}"""


class SuggestError(Exception):
    """Návrh nejde spustit – důvod pro uživatele."""


def available() -> bool:
    from apps.catalog import threshold_ai

    return threshold_ai.available()


def unavailable_reason() -> str:
    from apps.catalog import threshold_ai

    return threshold_ai.unavailable_reason()


def stalled(run) -> bool:
    return (run.status == InsightRun.Status.RUNNING
            and run.updated_at < timezone.now() - timedelta(minutes=STALLED_MINUTES))


def recent_runs(organization, limit=3) -> list:
    runs = list(InsightRun.objects.filter(organization=organization)
                .select_related("article", "sport")[:limit])
    for run in runs:
        if stalled(run):
            run.status = InsightRun.Status.FAILED
            run.error = "Běh se nedokončil (aplikace se mezitím restartovala). Spusťte ho znovu."
            run.finished_at = timezone.now()
            run.save(update_fields=["status", "error", "finished_at", "updated_at"])
    return runs


def waiting_articles(sport) -> list[Article]:
    """
    Zařazené články sportu, ze kterých ještě žádný poznatek není – nejdřív ty s poznatky
    v podkladech; bez těch, ve kterých AI v celém textu poznatek nenašla.
    """
    from .ai_draft import nothing_in_basis

    articles = [a for a in Article.objects.filter(status=Article.Status.APPROVED, sports=sport)
                .filter(insights__isnull=True).distinct().order_by("-year", "title")
                if not nothing_in_basis(a, "poznatky")]
    articles.sort(key=lambda a: not (a.ai_podklady or {}).get("poznatky"))
    return articles


def catalog_text(organization, sport=None) -> tuple[str, dict]:
    """Seznam schopností a sportů pro model a slovníky pro kontrolu návrhů."""
    from apps.catalog import demands
    from apps.subjects.models import Sport

    abilities = {a.code: a for a in demands.abilities(organization)}
    sports = ({sport.code: sport} if sport is not None else
              {s.code: s for s in Sport.objects.filter(organization=organization)})
    lines = ["SCHOPNOSTI (kód – název: co to je):"]
    lines += [f"- {a.code} – {a.name}: {a.client_text}" for a in abilities.values()]
    lines.append("\nSPORTY (kód – název):")
    lines += [f"- {s.code} – {s.name}" for s in sports.values()]
    return "\n".join(lines), {"abilities": abilities, "sports": sports}


def start(*, user, article=None, sport=None, model: str | None = None, defer: bool = False):
    """
    Spustí návrhy poznatků: z jednoho článku, nebo z článků sportu bez poznatků. S ``defer``
    jen založí běh – spustí ho volající (stránka článku: pravidla, pak poznatky).
    """
    from apps.reports.ai_models import default_model

    if not available():
        raise SuggestError(unavailable_reason())
    if article is not None and article.status != Article.Status.APPROVED:
        raise SuggestError("Poznatky jde navrhovat jen ze zařazeného článku – nejdřív ho zařaďte.")
    if article is None and sport is None:
        raise SuggestError("Vyberte sport, z jehož článků má AI poznatky navrhnout.")
    if article is None and not waiting_articles(sport):
        raise SuggestError(f"Všechny zařazené články pro {sport.phrase} už poznatky mají, "
                           "nebo v nich AI poznatek nenašla (nebo žádný zařazený článek není).")
    organization = user.organization
    running = InsightRun.objects.filter(organization=organization, article=article, sport=sport,
                                        status=InsightRun.Status.RUNNING)
    if any(not stalled(r) for r in running):
        raise SuggestError("Návrh poznatků pro tento článek nebo sport už běží.")
    run = InsightRun.objects.create(organization=organization, started_by=user, article=article,
                                    sport=sport, model=model or default_model())
    if defer:
        return run
    if not settings.LLM_BACKGROUND:
        execute(run.pk)
        run.refresh_from_db()
        return run
    import threading

    def work():
        from django.db import connection

        try:
            execute(run.pk)
        finally:
            connection.close()

    transaction.on_commit(lambda: threading.Thread(target=work, daemon=True).start())
    return run


def execute(run_pk: int) -> None:
    """Celý běh; nic nesmí nechat běh viset ve stavu „běží“."""
    try:
        _run(run_pk)
    except Exception as exc:
        logger.exception("Návrhy poznatků %s selhaly", run_pk)
        InsightRun.objects.filter(pk=run_pk).update(
            status=InsightRun.Status.FAILED, error=f"Běh selhal: {exc}"[:500],
            finished_at=timezone.now())


def _run(run_pk: int) -> None:
    from apps.reports import llm
    from apps.rules import ai as rules_ai

    from .ai_draft import DraftError, _json_value, nothing_in_basis

    run = InsightRun.objects.select_related("organization", "started_by", "article",
                                            "sport").get(pk=run_pk)
    articles = [run.article] if run.article_id else waiting_articles(run.sport)[:MAX_ARTICLES]
    catalog, lookup = catalog_text(run.organization, run.sport)
    for article in articles:
        run.articles += 1
        label = str(article)
        if nothing_in_basis(article, "poznatky"):
            run.notes.append({"clanek": label, "text": "AI při zpracování celého textu článku "
                                                       "žádný poznatek nenašla."})
            continue
        try:
            text, source = rules_ai.article_text(article, full=True, basis="poznatky")
        except rules_ai.SuggestError as exc:
            run.notes.append({"clanek": label, "text": str(exc)})
            continue
        messages = [{"role": "system", "content": PROMPT},
                    {"role": "user", "content": f"{catalog}\n\nČLÁNEK: {article.title} "
                                                f"({article.year or '?'})\nZdroj textu: {source}"
                                                f"\n\n{text}"}]
        try:
            reply = llm.chat(messages, model=run.model, temperature=0.1)
            try:
                data = _json_value(reply.text)
            except DraftError:
                messages += [{"role": "assistant", "content": reply.text},
                             {"role": "user", "content": "Odpověz znovu, POUZE platným objektem "
                                                         "JSON se stejnými klíči, bez dalšího "
                                                         "textu."}]
                reply = llm.chat(messages, model=run.model, temperature=0.1)
                data = _json_value(reply.text)
        except (llm.LLMError, DraftError) as exc:
            run.notes.append({"clanek": label, "text": f"Model: {exc}"[:300]})
            continue
        run.model = reply.model
        items = data.get("poznatky") if isinstance(data, dict) else None
        items = [i for i in (items or []) if isinstance(i, dict)]
        if not items:
            run.notes.append({"clanek": label,
                              "text": "Model v článku nenašel poznatek, který by výsledky dokládaly."})
            continue
        saved = 0
        for item in items:
            if saved >= MAX_PER_ARTICLE:
                break
            insight, reason = propose(item, article, text, run, lookup)
            if insight is None:
                run.discarded.append({"clanek": label,
                                      "text": str(item.get("pro_klienta") or "")[:160],
                                      "duvod": reason})
            else:
                saved += 1
                run.proposed += 1
        run.save()
    run.status = InsightRun.Status.DONE
    run.finished_at = timezone.now()
    run.save()


def _sport_for(item, article, run, sports):
    """Sport poznatku: zvolený u běhu; jinak od modelu, je-li to sport článku; jinak obecný."""
    if run.sport_id:
        return run.sport
    sport = sports.get(str(item.get("sport") or "").strip().lower())
    if sport is not None and article.sports.filter(pk=sport.pk).exists():
        return sport
    return None


def propose(item: dict, article, text: str, run, lookup) -> tuple[Insight | None, str]:
    """Jeden návrh od modelu: kontrola v kódu a uložení. (poznatek, důvod zahození)"""
    from apps.rules.ai import _quote_in

    from .ai_draft import unsupported_numbers

    kind = KINDS.get(str(item.get("druh") or "").strip().lower())
    if kind is None:
        return None, "neznámý druh poznatku"
    ability = lookup["abilities"].get(str(item.get("schopnost") or "").strip().lower())
    if ability is None:
        return None, "schopnost není v seznamu"
    statement = " ".join(str(item.get("zjisteni") or "").split())[:insights.MAX_STATEMENT]
    client = " ".join(str(item.get("pro_klienta") or "").split())[:insights.MAX_CLIENT]
    quote = " ".join(str(item.get("citace") or "").split())[:insights.MAX_QUOTE]
    if not statement or not client:
        return None, "chybí zjištění nebo znění pro klienta"
    if not quote or not _quote_in(quote, text):
        return None, "doslovná věta v textu článku není"
    sport = _sport_for(item, article, run, lookup["sports"])
    existing = Insight.objects.filter(article=article, kind=kind, ability=ability,
                                      sport=sport).first()
    if existing is not None:
        return None, ("stejný poznatek už metodik zamítl"
                      if existing.status == Insight.Status.REJECTED
                      else "poznatek pro tuto schopnost už z článku je")
    plan = str(item.get("plan") or "") if kind == Insight.Kind.TRAINING else ""
    plan = "\n".join(" ".join(line.split()) for line in plan.splitlines() if line.strip())
    if unsupported_numbers(plan, text):        # dávka, která v článku není, se ani nenavrhne
        run.notes.append({"clanek": str(article), "text": "Plán se zahodil, jeho čísla v textu "
                                                          "článku nejsou."})
        plan = ""
    insight = Insight.objects.create(
        article=article, kind=kind, sport=sport, ability=ability, statement=statement,
        client_text=client, plan=plan[:insights.MAX_PLAN], quote=quote, quote_verified=True,
        status=Insight.Status.PROPOSED,
        source=Insight.Source.AI, ai_model=run.model,
        proposed_by_name=(run.started_by.get_full_name() if run.started_by_id else ""))
    return insight, ""


def summary(run) -> str:
    """Výsledek běhu jednou větou."""
    from apps.reports.narrative import plural

    if run.status == InsightRun.Status.FAILED:
        return run.error or "Běh selhal."
    text = (f"{run.proposed} {plural(run.proposed, 'návrh', 'návrhy', 'návrhů')} z {run.articles} "
            f"{plural(run.articles, 'článku', 'článků', 'článků')}")
    if run.discarded:
        text += f", {len(run.discarded)} zahozeno kontrolou"
    return text + "."
