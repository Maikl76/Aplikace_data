"""
Návrhy pravidel pomocí AI – z článků knihovny.

Jak to běží (na pozadí, jako návrhy MDC a norem z literatury):

1. Podklady jsou jen ZAŘAZENÉ články knihovny (kurátor je ověřil):
   - „z článku“ – jeden článek: celý text z uloženého PDF, jinak abstrakt,
     vždy i hlavní zjištění;
   - „pro ukazatel nebo sport“ – nejvýš MAX_ARTICLES článků navázaných na
     ukazatel (přímo, nebo přes test, ve kterém se měří) a/nebo na sport,
     nejdřív články s hranicemi v podkladech, pak nejsilnější důkaz a nejnovější;
     hlavní zjištění a abstrakt;
   - vždy i HRANICE z podkladů článku (Article.ai_podklady): vypsala je AI při
     zpracování článku z celého textu, s větou ověřenou proti textu – PDF proto
     nemusí být v aplikaci uložené. Když AI v celém textu hranici nenašla a PDF
     uložené není, článek se přeskočí (z abstraktu by nic nového nevzniklo).
2. Model dostane článek, katalog pracoviště (ukazatele, druhy podmínek, pole
   textů, sporty) a existující pravidla. Vrátí pravidla s doslovnou větou
   z článku, ve které práh stojí; když článek práh pro rozhodnutí nemá,
   vrátí prázdný seznam.
3. Kontrola v kódu, modelu se nevěří. Návrh se ZAHODÍ (důvod se zapíše do
   běhu), když: zápis podmínky neprojde kontrolou jako u ručního pravidla;
   citovaná věta v článku doslova není nebo v ní není práh; text nálezu
   či doporučení používá pole, která podmínka nenabízí, nebo obsahuje čísla
   mimo pole (ve zprávě by neprošla kontrolou čísel); stejný návrh už byl
   odmítnut nebo už čeká ve frontě.
4. VAROVÁNÍ (návrh zůstane): populace studie a sport pravidla, zkouška na
   posledních testovacích dnech (nesedne nikdy / sedne skoro vždy), podobné
   pravidlo, změna bez MDC a z-skóre bez normy (nikdy nesedne).
5. Návrh se uloží jako pravidlo ve stavu NÁVRH s článkem jako zdrojem
   a podklady v ``Rule.ai``. Platit začne, až ho odpovědný metodik schválí;
   úprava založí novou verzi (v historii zůstane, co navrhla AI), odmítnutý
   návrh zůstane v historii.

Odchází jen text článku a katalog – nic o sportovcích. Zkoušku na datech dělá
aplikace sama (apps.rules.engine), model ji nevidí.
"""

import json
import logging
import re
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Case, IntegerField, Q, Value, When
from django.utils import timezone
from django.utils.text import slugify

from apps.catalog.models import MetricDef, Norm
from apps.core import access, entrance
from apps.evidence.models import Article, EvidenceLevel
from apps.measurements.models import Mode, TestSession
from apps.subjects.models import Sport

from . import engine
from .models import Rule, RuleArticle, RuleSuggestionRun, Severity

logger = logging.getLogger(__name__)

Status = Rule.Status
MAX_ARTICLES = 5          # článků na jeden běh „pro ukazatel nebo sport“
MAX_PER_ARTICLE = 3       # uložených návrhů z jednoho článku
TEST_DAYS = 30            # zkouška na posledních testovacích dnech
STALLED_MINUTES = 30

KINDS = {"hodnota": "metric", "asymetrie": "asymmetry", "zmena": "change", "zskore": "z"}
SEVERITIES = {"info": Severity.INFO, "informativni": Severity.INFO, "low": Severity.LOW,
              "nizka": Severity.LOW, "medium": Severity.MEDIUM, "stredni": Severity.MEDIUM,
              "high": Severity.HIGH, "vysoka": Severity.HIGH}
SIDES = {"L": "L", "P": "R", "R": "R"}
FIELDS_SHOWN = {
    "metric": "{metric} {value_txt} {threshold_txt} {unit} {speed_txt}",
    "asymmetry": "{metric} {index_txt} {left_txt} {right_txt} {silnejsi} {threshold_txt} {unit}",
    "change": "{metric} {delta_txt} {predchozi} {value_txt} {mdc_txt} {unit}",
    "z": "{metric} {z} {value_txt} {norma} {citace} {unit}",
}
FIELD = re.compile(r"\{[^{}]*\}")

PROMPT = """Jsi metodik laboratoře funkční diagnostiky na fakultě tělesné výchovy \
a sportu. Z vědeckého článku navrhuješ PRAVIDLA pro automatické hodnocení výsledků \
testování sportovce: když podmínka pravidla sedí, zpráva dostane nález (větu s čísly) \
a doporučení. Tvůj návrh zkontroluje a schválí metodik.

Pravidla, která nesmíš porušit:
1. Pravidlo navrhni JEN tehdy, když článek uvádí konkrétní práh nebo hranici pro \
rozhodnutí (např. poměr pod určitou hodnotou, asymetrie nad určitý počet %, hodnota \
spojená s vyšším rizikem nebo s doporučením). Průměry skupin ani popis výsledků nestačí. \
Když takový práh v článku není, vrať {"pravidla": []}.
2. Ke každému pravidlu uveď v poli "citace" DOSLOVNOU větu z článku (v jazyce článku, \
přesně jak v textu stojí), ve které je práh. Práh v poli "prah" musí být číslo z té věty \
(u poměru nebo procent stejné číslo, jen jinak zapsané, např. 0.66 a 66 %).
3. Používej jen ukazatele z katalogu (pole "ukazatel" = kód z katalogu; u asymetrie \
může být "*" = každý ukazatel měřený oboustranně). Sport jen z katalogu sportů (kód), \
nebo prázdný, když pravidlo platí pro všechny.
4. Text nálezu a doporučení piš česky. Čísla do nich dávej VÝHRADNĚ přes pole ve \
složených závorkách, která druh podmínky nabízí; jiná čísla text obsahovat nesmí.
5. Doporučení formuluj opatrně („zvážit…“, „ověřit…“), bez diagnóz a bez léčby.
6. Nenavrhuj pravidlo, které už v seznamu existujících pravidel je.
7. Nejvýš tři pravidla.
8. Když text obsahuje HRANICE Z ČLÁNKU, vycházej hlavně z nich – vypsala je AI \
z celého textu článku. Citaci pak opiš z řádku „Věta“ přesně, jak tam stojí.

Druhy podmínek ("druh"):
- "hodnota": naměřená hodnota ukazatele proti prahu
- "asymetrie": rozdíl levé a pravé strany v % proti prahu
- "zmena": změna proti minulému měření v jednotkách ukazatele (záporný práh = pokles); \
nález vznikne jen při změně větší než chyba měření (MDC)
- "zskore": o kolik směrodatných odchylek je hodnota od normy (např. -1)

Odpověz POUZE objektem JSON v tomto tvaru:
{"pravidla": [{"nazev": "krátký český název", "druh": "hodnota|asymetrie|zmena|zskore",
"ukazatel": "kód", "operator": "<|<=|>|>=", "prah": 1.0, "strana": "L|P|prázdné",
"rezim": "con|ecc|iso|prázdné", "rychlost": null, "sport": "kód nebo prázdné",
"zavaznost": "info|low|medium|high", "text_nalezu": "…", "text_doporuceni": "…",
"citace": "doslovná věta z článku", "populace": "kdo byl ve studii (sport, pohlaví, věk, n)",
"proc": "jednou větou, proč je pravidlo užitečné"}]}"""


class SuggestError(Exception):
    """Návrh nejde spustit – důvod pro uživatele."""


def available() -> bool:
    from apps.catalog import threshold_ai

    return threshold_ai.available()


def unavailable_reason() -> str:
    from apps.catalog import threshold_ai

    return threshold_ai.unavailable_reason()


def stalled(run) -> bool:
    return (run.status == RuleSuggestionRun.Status.RUNNING
            and run.updated_at < timezone.now() - timedelta(minutes=STALLED_MINUTES))


def recent_runs(organization, limit=3) -> list:
    runs = list(RuleSuggestionRun.objects.filter(organization=organization)
                .select_related("article", "metric", "sport", "started_by")[:limit])
    for run in runs:
        run.stalled = stalled(run)
    return runs


# --- podklady ---------------------------------------------------------------------------------

def _shared(organization):
    return Q(organization__isnull=True) | Q(organization=organization)


MAX_CANDIDATES = 300      # zařazených článků k ukazateli či sportu, ze kterých se vybírá


def _candidates(metric=None, sport=None) -> list[Article]:
    """Zařazené články k ukazateli (přímo nebo přes test) a/nebo sportu, nejsilnější důkaz první."""
    articles = Article.objects.filter(status=Article.Status.APPROVED)
    if metric is not None:
        articles = articles.filter(Q(metrics=metric)
                                   | Q(protocols__protocol_metrics__metric=metric))
    if sport is not None:
        articles = articles.filter(sports=sport)
    order = Case(*[When(evidence_level=value, then=Value(i))
                   for i, value in enumerate(EvidenceLevel.values)],
                 default=Value(99), output_field=IntegerField())
    return list(articles.distinct().annotate(evidence_order=order)
                .order_by("evidence_order", "-year", "pk")[:MAX_CANDIDATES])


def topic_articles(metric=None, sport=None) -> list[Article]:
    """
    Články pro běh „pro ukazatel nebo sport“: nejdřív ty s hranicemi v podkladech; bez
    ty, ve kterých AI v celém textu hranici nenašla (a PDF uložené nemají).
    """
    from apps.evidence import ai_draft

    usable = [a for a in _candidates(metric, sport)
              if not ai_draft.nothing_in_basis(a, "prahy")]
    usable.sort(key=lambda a: not (a.ai_podklady or {}).get("prahy"))     # stabilní řazení
    return usable[:MAX_ARTICLES]


def article_text(article, *, full: bool, basis: str = "prahy") -> tuple[str, str]:
    """
    Text pro model a kontrolu citací: hlavní zjištění, podklady článku (hranice nebo
    poznatky s větami z celého textu) a celý text (uložené PDF) nebo abstrakt.
    """
    from apps.evidence import ai_draft

    parts, source = [], "abstrakt"
    if article.key_finding.strip():
        parts.append(f"Hlavní zjištění (kurátor): {article.key_finding.strip()}")
    if extra := ai_draft.basis_text(article, basis):
        parts.append(extra)
    body = article.abstract.strip()
    if full:
        try:
            body, source = ai_draft.source_for(article)
        except ai_draft.DraftError:
            body = article.abstract.strip()
    if body:
        parts.append(body)
    if not parts:
        raise SuggestError("Článek nemá hlavní zjištění, abstrakt ani PDF s textem.")
    if extra:
        source = f"podklady z textu článku + {source}"
    return "\n\n".join(parts), source


def catalog_text(organization, sport=None) -> tuple[str, dict]:
    """Katalog pro model a slovníky pro kontrolu: ukazatele, sporty, pravidla."""
    from .steps import describe

    metrics = {m.code: m for m in (MetricDef.objects.filter(_shared(organization),
                                                            is_active=True)
                                   .prefetch_related("protocol_metrics__protocol")
                                   .order_by("family", "name"))}
    sports = {s.code.lower(): s for s in Sport.objects.filter(organization=organization)}
    rules = list(Rule.objects.filter(_shared(organization))
                 .exclude(status__in=[Status.REPLACED]).select_related("applies_to_sport"))
    lines = ["KATALOG UKAZATELŮ (kód | název | jednotka | lepší je | testy)"]
    for m in metrics.values():
        tests = ", ".join(sorted({pm.protocol.name for pm in m.protocol_metrics.all()}))
        lines.append(f"{m.code} | {m.name} | {m.unit or '-'} | "
                     f"{m.get_direction_display().lower()} | {tests or '-'}")
    lines.append("\nSPORTY (kód | název)")
    lines += [f"{s.code} | {s.name}" for s in sports.values()] or ["(žádné)"]
    if sport is not None:
        lines.append(f"\nPravidla jsou pro sport: {sport.code} ({sport.name}).")
    lines.append("\nPOLE PRO TEXTY podle druhu podmínky")
    for czech, kind in KINDS.items():
        lines.append(f"- {czech}: {FIELDS_SHOWN[kind]}")
    lines.append("\nEXISTUJÍCÍ PRAVIDLA (nenavrhuj znovu)")
    current = [r for r in rules if r.status != Status.REJECTED]
    lines += [f"- {r.name}: {describe(r.condition, metrics)}"
              + (f" ({r.applies_to_sport.name})" if r.applies_to_sport_id else "")
              for r in current] or ["(žádná)"]
    return "\n".join(lines), {"metrics": metrics, "sports": sports, "rules": rules}


# --- spuštění ---------------------------------------------------------------------------------

def start(*, user, article=None, metric=None, sport=None, model: str | None = None,
          defer: bool = False):
    """
    Spustí návrhy pravidel. Na pozadí; bez LLM_BACKGROUND (testy) hned. S ``defer``
    jen založí běh – spustí ho volající (stránka článku: pravidla, pak poznatky).
    """
    from apps.reports.ai_models import default_model

    if not available():
        raise SuggestError(unavailable_reason())
    if article is not None and article.status != Article.Status.APPROVED:
        raise SuggestError("Pravidla jde navrhovat jen ze zařazeného článku – nejdřív ho zařaďte.")
    if article is None and metric is None and sport is None:
        raise SuggestError("Vyberte ukazatel nebo sport, pro který má AI pravidla navrhnout.")
    if article is None and not topic_articles(metric, sport):
        if _candidates(metric, sport):
            raise SuggestError("Zařazené články k tomuto ukazateli a sportu hranici pro "
                               "rozhodnutí neuvádějí (AI ji v jejich celém textu nenašla) – "
                               "pravidlo z nich nevznikne.")
        raise SuggestError("K tomuto ukazateli a sportu není v knihovně žádný zařazený článek.")
    organization = user.organization
    running = RuleSuggestionRun.objects.filter(organization=organization, article=article,
                                               metric=metric, sport=sport,
                                               status=RuleSuggestionRun.Status.RUNNING)
    if any(not stalled(r) for r in running):
        raise SuggestError("Návrh pravidel pro tento článek nebo téma už běží.")
    run = RuleSuggestionRun.objects.create(organization=organization, started_by=user,
                                           article=article, metric=metric, sport=sport,
                                           model=model or default_model())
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
        logger.exception("Návrhy pravidel %s selhaly", run_pk)
        RuleSuggestionRun.objects.filter(pk=run_pk).update(
            status=RuleSuggestionRun.Status.FAILED, error=f"Běh selhal: {exc}"[:500],
            finished_at=timezone.now())


def _run(run_pk: int) -> None:
    from apps.evidence.ai_draft import DraftError, _json_value
    from apps.reports import llm

    run = RuleSuggestionRun.objects.select_related(
        "organization", "started_by", "article", "metric", "sport").get(pk=run_pk)
    articles = [run.article] if run.article_id else topic_articles(run.metric, run.sport)
    catalog, lookup = catalog_text(run.organization, run.sport)
    from apps.evidence.ai_draft import nothing_in_basis

    for article in articles:
        run.articles += 1
        label = str(article)
        if nothing_in_basis(article, "prahy"):
            run.notes.append({"clanek": label, "text": "AI při zpracování celého textu článku "
                                                       "žádnou hranici pro rozhodnutí nenašla."})
            continue
        try:
            text, source = article_text(article, full=run.article_id is not None)
        except SuggestError as exc:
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
        items = data.get("pravidla") if isinstance(data, dict) else None
        items = [i for i in (items or []) if isinstance(i, dict)]
        if not items:
            run.notes.append({"clanek": label, "text": "Model v článku nenašel práh pro pravidlo."})
            continue
        saved = 0
        for item in items:
            if saved >= MAX_PER_ARTICLE:
                break
            rule, reason = propose(item, article, text, source, run, lookup)
            if rule is None:
                run.discarded.append({"clanek": label, "nazev": str(item.get("nazev") or "")[:120],
                                      "duvod": reason})
            else:
                saved += 1
                run.proposed += 1
                lookup["rules"].append(rule)
        run.save()
    run.status = RuleSuggestionRun.Status.DONE
    run.finished_at = timezone.now()
    run.save()


# --- jeden návrh: kontrola, varování, uložení ------------------------------------------------

def build_condition(item: dict, metrics: dict) -> tuple[dict | None, str]:
    """Podmínka z ploché odpovědi modelu; zápis se kontroluje jako u ručního pravidla."""
    kind = KINDS.get(slugify(str(item.get("druh") or "")).replace("-", ""))
    if kind is None:
        return None, f"neznámý druh podmínky „{item.get('druh')}“"
    code = str(item.get("ukazatel") or "").strip()
    if kind == "asymmetry" and code in ("*", "vse", "všechny", ""):
        code = "*"
    elif code not in metrics:
        return None, f"ukazatel „{code}“ v katalogu není"
    op = str(item.get("operator") or "").strip()
    if op not in engine.OPERATORS:
        return None, f"neplatný operátor „{op}“"
    try:
        value = float(str(item.get("prah")).replace(",", ".").strip())
    except ValueError:
        return None, "práh není číslo"
    condition = {kind: code, "op": op, "value": int(value) if value == int(value) else value}
    where = {}
    side = SIDES.get(str(item.get("strana") or "").strip().upper()[:1], "")
    if side:
        where["side"] = side
    mode = str(item.get("rezim") or "").strip().lower()
    if mode:
        if mode not in Mode.values:
            return None, f"neznámý režim „{mode}“"
        where["mode"] = mode
    speed = item.get("rychlost")
    if speed not in (None, "", 0, "0"):
        try:
            where["speed"] = int(float(str(speed).replace(",", ".")))
        except ValueError:
            return None, "rychlost není číslo"
    if where:
        condition["where"] = where
    if kind == "change":
        condition["require_mdc"] = True
    try:
        engine.validate_condition(condition, metrics=set(metrics), genotype=False)
    except engine.RuleError as exc:
        return None, f"zápis podmínky: {exc}"
    return condition, ""


def _numbers_outside_fields(template: str) -> list[str]:
    from apps.reports.narrative import NUMBER

    return NUMBER.findall(FIELD.sub("", template or ""))


def _threshold_in(value: float, quote: str) -> bool:
    from apps.evidence.ai_draft import threshold_in

    return threshold_in(value, quote)


def _quote_in(quote: str, text: str) -> bool:
    """Stojí věta v textu? Na rozdělení slov na konci řádku, interpunkci a diakritice nezáleží."""
    from apps.evidence.pdf_article import norm

    quote = norm(quote)
    return bool(quote) and quote in norm(text)


def _target(condition: dict) -> tuple:
    kind = next((k for k in engine.KINDS if k in condition), "")
    return kind, condition.get(kind)


def _same_proposal(a: Rule, condition: dict, sport_id) -> bool:
    return (a.applies_to_sport_id == sport_id
            and json.dumps(a.condition, sort_keys=True) == json.dumps(condition, sort_keys=True))


def _sport_for(item, article, run, sports) -> tuple[Sport | None, str]:
    """Sport pravidla: zvolený u běhu; jinak sport od modelu, jsou-li v rozsahu účtu."""
    user = run.started_by
    if run.sport_id:
        return run.sport, ""
    sport = sports.get(str(item.get("sport") or "").strip().lower())

    def allowed(s):
        return user is None or access.sport_allowed(user, s.pk if s else None)

    if sport is not None and allowed(sport):
        return sport, ""
    if allowed(None):
        return None, ""
    mine = list(Sport.objects.for_user(user)) if user else []
    article_sports = set(article.sports.values_list("pk", flat=True))
    chosen = next((s for s in mine if s.pk in article_sports), mine[0] if mine else None)
    if chosen is None:
        return None, "účet nemá přidělený sport – pravidlo pro všechny sporty navrhuje správce"
    return chosen, ""


NOT_TRIED = ("Návrh vznikl přes internet – na testovacích dnech se nezkoušel. Před schválením "
             "ho vyzkoušejte v laboratoři (Upravit → Vyzkoušet na datech).")


def dry_run(rule: Rule, run) -> tuple[int, int] | None:
    """Kolik z posledních testovacích dnů by pravidlo dalo nález (nic se neukládá).

    Na vnějším vchodu se nezkouší (vrací None): k testovacím dnům se odtud aplikace
    nedostane a nedostat nemá.
    """
    if entrance.is_outer():
        return None
    sessions = (TestSession.objects.for_user(run.started_by) if run.started_by
                else TestSession.objects.filter(organization=run.organization))
    if rule.applies_to_sport_id:
        sessions = sessions.filter(subject__sport_id=rule.applies_to_sport_id)
    sessions = list(sessions.select_related("subject", "subject__sport")
                    .order_by("-date", "-pk")[:TEST_DAYS])
    hits = sum(1 for s in sessions
               if engine.evaluate_session(s, rules=[rule], persist=False))
    return hits, len(sessions)


def _warnings(rule, article, lookup, sport) -> list[str]:
    from .steps import check_rule

    out = []
    article_sports = list(article.sports.all())
    if sport is not None and article_sports and sport not in article_sports:
        out.append(f"Studie byla na jiném sportu ({', '.join(s.name for s in article_sports)}) "
                   f"než pravidlo ({sport.name}).")
    elif sport is None and article_sports:
        out.append("Pravidlo pro všechny sporty, studie jen na: "
                   + ", ".join(s.name for s in article_sports) + ".")
    elif not article_sports and article.population_sport:
        out.append(f"Populace studie: {article.population_sport} – ověřte, že sedí.")
    kind, code = _target(rule.condition)
    similar = [r for r in lookup["rules"] if r.status != Status.REJECTED
               and _target(r.condition) == (kind, code)
               and (r.applies_to_sport_id in (None, rule.applies_to_sport_id)
                    or rule.applies_to_sport_id is None)]
    if similar:
        out.append("Podobné pravidlo už je: "
                   + "; ".join(f"{r.name} ({r.status_label})" for r in similar[:3]) + ".")
    with_norm = set(Norm.objects.filter(status=Norm.Status.ACTIVE)
                    .values_list("metric_id", flat=True))
    out += check_rule(rule, lookup["metrics"], with_norm)[1]
    return out


def _unique_code(name: str, organization) -> str:
    base = slugify(name.replace("/", " "))[:56].replace("-", "_") or "pravidlo_ai"
    code, n = base, 2
    while Rule.objects.filter(_shared(organization), code=code).exists():
        code, n = f"{base}_{n}", n + 1
    return code


def propose(item: dict, article, text: str, source: str, run, lookup) -> tuple[Rule | None, str]:
    """Jeden návrh modelu: zkontrolovat, doplnit varování a uložit jako návrh – nebo důvod."""
    condition, problem = build_condition(item, lookup["metrics"])
    if condition is None:
        return None, problem
    quote = " ".join(str(item.get("citace") or "").split())
    if len(quote) < 20:
        return None, "chybí doslovná věta z článku s prahem"
    if not _quote_in(quote, text):
        return None, "citovaná věta v článku není"
    value = float(condition["value"])
    if not (next(iter(condition)) == "change" and value == 0) and not _threshold_in(value, quote):
        return None, f"práh {value:g} v citované větě není"
    finding = str(item.get("text_nalezu") or "").strip()[:2000]
    recommendation = str(item.get("text_doporuceni") or "").strip()[:2000]
    if not finding:
        return None, "chybí text nálezu"
    fields = engine.template_fields(condition)
    for label, template in (("text nálezu", finding), ("text doporučení", recommendation)):
        try:
            engine.validate_template(template, fields)
        except engine.RuleError as exc:
            return None, f"{label}: {exc}"
        if numbers := _numbers_outside_fields(template):
            return None, (f"{label} obsahuje čísla mimo pole ({', '.join(numbers)}) – ve zprávě "
                          "by neprošla kontrolou čísel")
    sport, problem = _sport_for(item, article, run, lookup["sports"])
    if problem:
        return None, problem
    sport_id = sport.pk if sport else None
    for other in lookup["rules"]:
        if _same_proposal(other, condition, sport_id):
            if other.status == Status.REJECTED:
                return None, "stejný návrh už byl odmítnut"
            if other.status == Status.PROPOSED:
                return None, "stejný návrh už čeká ve frontě"
            return None, "stejné pravidlo už existuje"
    name = " ".join(str(item.get("nazev") or "").split())[:200]
    severity = SEVERITIES.get(slugify(str(item.get("zavaznost") or "")).replace("-", ""),
                              Severity.MEDIUM)
    rule = Rule(organization=run.organization, version=1, applies_to_sport=sport,
                condition=condition, contraindication={"load_restriction": True},
                severity=severity, finding_template=finding,
                recommendation_template=recommendation, status=Status.PROPOSED)
    if len(name) < 3:
        from .steps import describe

        name = describe(condition, lookup["metrics"])[:200]
    rule.name = name
    tried = dry_run(rule, run)
    warnings = _warnings(rule, article, lookup, sport)
    if tried is None:
        trial = {"sedi": 0, "dnu": 0, "jen_v_laboratori": True}
        warnings.append(NOT_TRIED)
    else:
        hits, days = tried
        trial = {"sedi": hits, "dnu": days}
        if days == 0:
            warnings.append("Zatím žádné testovací dny, na kterých by šlo pravidlo vyzkoušet.")
        elif hits == 0:
            warnings.append(f"Na posledních {days} testovacích dnech nesedlo ani jednou.")
        elif days >= 5 and hits / days > 0.5:
            warnings.append(f"Sedí u {hits} z {days} posledních testovacích dnů – práh je "
                            "možná příliš mírný.")
    why = " ".join(str(item.get("proc") or "").split())[:400]
    population = " ".join(str(item.get("populace") or "").split())[:300]
    rule.code = _unique_code(name, run.organization)
    rule.reason = f"Návrh AI z článku {article}" + (f": {why}" if why else ".")
    rule.proposed_by = run.started_by
    rule.proposed_by_name = f"návrh AI ({run.model})"[:150]
    rule.ai = {"model": run.model, "beh": run.pk, "clanek": article.pk, "citace": quote,
               "zdroj_textu": source, "proc": why, "populace": population,
               "varovani": warnings, "zkouska": trial}
    rule.save()
    RuleArticle.objects.create(rule=rule, article=article,
                               relevance_note=f"Návrh AI – citovaná věta: {quote}"[:500])
    return rule, ""


def summary(run) -> str:
    """Jednou větou, jak běh dopadl."""
    if run.status == RuleSuggestionRun.Status.FAILED:
        return f"Návrhy pravidel se nepodařily: {run.error}"
    return f"Hotovo: {run.result_text}."


# --- náhled textu návrhu (bez dat sportovců) --------------------------------------------------

PLACEHOLDERS = {"value_txt": "hodnota", "value": "hodnota", "delta_txt": "změna",
                "delta": "změna", "predchozi": "minule", "mdc_txt": "MDC", "mdc": "MDC",
                "index_txt": "rozdíl v %", "left_txt": "levá", "right_txt": "pravá",
                "silnejsi": "silnější", "z": "z-skóre", "norma": "norma",
                "citace": "zdroj normy", "delta_pct_txt": "změna v %"}


class _Placeholder(dict):
    def __missing__(self, key):
        return f"‹{PLACEHOLDERS.get(key, key)}›"


def preview(template: str, condition: dict, metrics: dict) -> str:
    """
    Text nálezu či doporučení k přečtení: práh, ukazatel a jednotka z podmínky,
    hodnoty sportovce jako ‹hodnota› – žádná skutečná data (podklady se přenášejí).
    """
    kind, code = _target(condition or {})
    metric = metrics.get(code)
    values = {}
    if metric is not None:
        values.update(metric=metric.name, metric_code=metric.code,
                      unit="" if metric.unit in ("", "-") else metric.unit)
    elif kind == "asymmetry":
        values["metric"] = "‹ukazatel›"
    threshold = (condition or {}).get("value")
    if isinstance(threshold, (int, float)):
        values["threshold_txt"] = engine._cz(threshold, metric.decimals if metric else 2)
    where = (condition or {}).get("where") or {}
    if where.get("speed") is not None:
        values["speed_txt"] = f"{where['speed']:g}"
    try:
        return engine.formatter.vformat(template or "", (), _Placeholder(values))
    except Exception:
        return template or ""
