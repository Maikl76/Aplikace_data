"""
Návrhy MDC a SWC z literatury pro ukazatel a skupinu sportovců.

Jak to běží (na pozadí, jako návrhy AI v revizi genových karet):

1. Model z popisu ukazatele, testu a skupiny napíše 1–2 anglické dotazy do
   PubMedu (bez modelu se použije dotaz z názvu testu).
2. Kandidáti: nejdřív články z knihovny navázané na ukazatel nebo jeho testy,
   pak PubMed (abstrakty). U článku z knihovny je za abstraktem i část
   PODKLADY Z ČLÁNKU – čísla spolehlivosti (u norem referenční hodnoty), která
   AI vypsala při zpracování článku z celého textu, s ověřenou větou
   (Article.ai_podklady). Články s podklady jdou první.
3. Model z abstraktů vypíše populaci, test a čísla reliability (MDC, SEM/TE,
   ICC, SD mezi osobami, SWC) – ke každému číslu doslovnou větu ze zdroje.
4. Kontrola v kódu, modelu se nevěří: věta musí v abstraktu doslova stát
   a číslo ve větě; jednotka musí sedět s ukazatelem (nebo jít převést);
   MDC ze SEM nebo z ICC a SD spočítá aplikace (MDC95 = 1,96 · √2 · SEM,
   SEM = SD · √(1 − ICC); Weir 2005), SWC = 0,2 × SD.
5. Shodu se skupinou ohodnotí kód (sport podle posudku modelu, pohlaví,
   věk, velikost vzorku) a uloží nejvýš tři nejlepší nálezy jako návrhy.
   Platit začnou, až je přijme ten, kdo za skupinu odpovídá (metodik sportu,
   u obecné hodnoty správce nebo metodik se všemi sporty a druhem testu).

Stejnou cestou hledá návrhy norem apps.catalog.norm_ai (sdílí kandidáty,
kontrolu vět a čísel, převod jednotek a hodnocení shody se skupinou).

Odchází jen popis ukazatele, testu a skupiny a abstrakty článků – nic
o sportovcích. Bez internetu (PubMed) se použije jen knihovna článků.
"""

import json
import logging
import math
import re
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone

from .models import ChangeThreshold, Protocol, ThresholdSearch

logger = logging.getLogger(__name__)

Kind = ChangeThreshold.Kind
CANDIDATES = 8
PROPOSALS = 3
STALLED_MINUTES = 20
Z95 = 1.96
STATS = ("MDC95", "MDC90", "SEM", "TE", "CV", "ICC", "SD", "SWC")
SPORT_SCORE = {"stejny": 3, "podobny": 1, "jiny": -2, "neuvedeno": 0}
QUERY_CHARS = re.compile(r"^[A-Za-z0-9 \"'()\[\]/\-*,.:]+$")

QUERY_PROMPT = """Jsi knihovník pro sportovní vědu. Z popisu ukazatele a skupiny sportovců \
napiš 1–2 dotazy do PubMedu v angličtině, které najdou studie reliability (test–retest) tohoto \
měření: typická chyba, SEM, ICC, MDC, případně SWC nebo SD mezi sportovci. Používej jen \
anglická slova, sousloví v uvozovkách a operátory AND a OR. Dotaz ať není příliš úzký: \
populaci (sport, věk) přidej jen do jednoho z dotazů.

Odpověz POUZE platným JSON: {"dotazy": ["...", "..."]}"""

EXTRACT_PROMPT = """Jsi odborný asistent metodika laboratoře funkční diagnostiky sportovců. \
Z abstraktů článků vypíšeš čísla o chybě měření (reliabilitě) ukazatele, aby metodik mohl \
stanovit MDC nebo SWC pro skupinu sportovců. Návrh posoudí a přijme člověk; ty nic \
nerozhoduješ.

Dostaneš JSON: ukazatel (název, jednotka, testy, přístroj), skupinu (pro koho hodnotu \
hledáme), co hledáme (MDC nebo SWC) a články A1… s abstrakty. U článku z knihovny může \
být za abstraktem i část SPOLEHLIVOST MĚŘENÍ Z ČLÁNKU – věty vypsané z celého textu; \
čísla z nich platí stejně, citaci opiš z řádku „Věta“ přesně.

Pravidla, která nesmíš porušit:
1. Jen čísla, která v abstraktu doslova stojí. Ke každému číslu přidej celou větu \
z abstraktu, ve které je – doslovně, beze změn.
2. Nic nepočítej a nepřeváděj; výpočet MDC ze SEM nebo z ICC udělá aplikace.
3. Článek, který reliabilitu tohoto měření (stejný ukazatel, srovnatelný test) neuvádí, vynech.
4. Populaci popiš podle článku (počet osob, věk, pohlaví, sport, úroveň); co článek neuvádí, \
nech prázdné.
5. "druh" je jedno z: MDC95, MDC90, SEM, TE (typická chyba), CV (v procentech), ICC, \
SD (směrodatná odchylka mezi osobami), SWC. "jednotka" opiš ze zdroje (cm, N, %, …).
6. Shodu se skupinou posuď: "sport_shoda" je stejny, podobny, jiny, nebo neuvedeno.

Odpověz POUZE platným JSON:
{"nalezy": [{"clanek": "A1", "populace": {"n": 24, "vek": "18–25 let", \
"pohlavi": "M|F|oba", "sport": "", "uroven": ""}, "test": "jak se měřilo", \
"odstup": "odstup měření", "statistiky": [{"druh": "SEM", "hodnota": 1.2, "jednotka": "cm", \
"veta": "doslovná věta z abstraktu"}], "sport_shoda": "neuvedeno", \
"shoda": "jedna věta o shodě se skupinou", "vyhrady": "jedna věta"}]}"""


class SearchError(Exception):
    """Hledání nejde spustit – uživatel se má dozvědět proč."""


# --- stav -----------------------------------------------------------------------------------

def available() -> bool:
    from apps.reports import llm

    return llm.is_enabled()


def unavailable_reason() -> str:
    from apps.reports import llm

    if not settings.LLM_ENABLED:
        return ("Jazykový model není zapnutý – návrhy z literatury zapne správce v Nastavení → "
                "Klíče a model.")
    return llm.blocked_reason()


def _stalled(search) -> bool:
    return (search.status == ThresholdSearch.Status.PENDING
            and search.updated_at < timezone.now() - timedelta(minutes=STALLED_MINUTES))


def state(metric, kinds=(Kind.MDC, Kind.SWC)) -> dict:
    searches = list(metric.threshold_searches.filter(kind__in=kinds)
                    .select_related("started_by")[:5])
    for search in searches:
        search.stalled = _stalled(search)
    return {"available": available(), "reason": "" if available() else unavailable_reason(),
            "running": [s for s in searches if s.status == ThresholdSearch.Status.PENDING
                        and not s.stalled],
            "searches": searches[:3]}


# --- spuštění -------------------------------------------------------------------------------

def _scope_dict(scope: dict) -> dict:
    return {"sport": scope["sport"].pk if scope.get("sport") else None,
            "sex": scope.get("sex") or "", "age_min": scope.get("age_min"),
            "age_max": scope.get("age_max"), "level": scope.get("level") or "",
            "side": scope.get("side") or "", "mode": scope.get("mode") or "",
            "speed": scope.get("speed"),
            "protocol": scope["protocol"].pk if scope.get("protocol") else None}


def _scope_objects(metric, data: dict) -> dict:
    from apps.subjects.models import Sport

    return {"sport": Sport.objects.filter(pk=data.get("sport")).first() if data.get("sport")
            else None,
            "sex": data.get("sex") or "", "age_min": data.get("age_min"),
            "age_max": data.get("age_max"), "level": data.get("level") or "",
            "side": data.get("side") or "", "mode": data.get("mode") or "",
            "speed": data.get("speed"),
            "protocol": Protocol.objects.filter(pk=data.get("protocol")).first()
            if data.get("protocol") else None}


def start(metric, *, kind: str, scope: dict, user=None, model: str | None = None,
          defer: bool = False):
    """
    Spustí hledání pro ukazatel a skupinu. Na pozadí; bez LLM_BACKGROUND (testy) hned.
    S ``defer`` jen založí hledání – spustí ho volající přes execute() (Doplnit návrhy
    v Hodnocení sportu: jedno hledání po druhém).
    """
    from apps.reports.ai_models import default_model

    if not available():
        raise SearchError(unavailable_reason())
    label = ChangeThreshold(metric=metric, kind=kind, value=0, **scope).scope_label
    running = metric.threshold_searches.filter(status=ThresholdSearch.Status.PENDING,
                                               kind=kind, scope_label=label)
    if any(not _stalled(s) for s in running):
        raise SearchError(f"Hledání {Kind(kind).label} pro „{label}“ už běží.")
    search = ThresholdSearch.objects.create(metric=metric, kind=kind, scope=_scope_dict(scope),
                                            scope_label=label, model=model or default_model(),
                                            started_by=user)
    if defer:
        return search
    if not settings.LLM_BACKGROUND:
        run(search.pk)
        search.refresh_from_db()
        return search
    import threading

    def work():
        from django.db import connection

        try:
            execute(search.pk)
        finally:
            connection.close()

    transaction.on_commit(lambda: threading.Thread(target=work, daemon=True).start())
    return search


def execute(search_pk: int, runner=None) -> None:
    """Celé hledání; nic nesmí nechat hledání viset ve stavu „hledá se“."""
    try:
        (runner or run)(search_pk)
    except Exception as exc:
        logger.exception("Hledání v literatuře %s selhalo", search_pk)
        ThresholdSearch.objects.filter(pk=search_pk).update(
            status=ThresholdSearch.Status.FAILED, note=f"Hledání selhalo: {exc}"[:500])


def start_view(request, metric, sport=None):
    """Formulář „Navrhnout z literatury“ na stránce ukazatele (``sport`` = kontext stránky)."""
    from .threshold_views import ScopeError, read_scope

    url = reverse("mdc_metric", args=[metric.pk]) + (f"?pro={sport.pk}" if sport else "")
    kind = request.POST.get("kind") if request.POST.get("kind") in Kind.values else Kind.MDC
    try:
        scope = read_scope(request.POST, request.user, metric)
        search = start(metric, kind=kind, scope=scope, user=request.user)
    except ScopeError as exc:
        messages.error(request, str(exc))
        return redirect(url + "#literatura")
    except ValueError:
        messages.error(request, "Věk a rychlost musí být čísla.")
        return redirect(url + "#literatura")
    except SearchError as exc:
        messages.error(request, str(exc))
        return redirect(url + "#literatura")
    if search.status == ThresholdSearch.Status.PENDING:
        messages.info(request, f"Hledám {search.get_kind_display()} pro „{search.scope_label}“ "
                               "v knihovně a v PubMedu – návrhy se objeví v části Návrhy "
                               "(obnovte stránku za minutu či dvě).")
    else:
        messages.info(request, _summary(search))
    return redirect(url + "#navrhy")


def _summary(search) -> str:
    if search.status == ThresholdSearch.Status.FAILED:
        return f"Hledání se nepodařilo: {search.note}"
    if not search.found:
        return f"Z literatury jsem pro „{search.scope_label}“ nic použitelného nenašel. {search.note}"
    return (f"Z literatury: {search.found} návrh(y) {search.get_kind_display()} pro "
            f"„{search.scope_label}“ – zkontrolujte je v části Návrhy.")


# --- podklady ---------------------------------------------------------------------------------

def group_facts(record, scope: dict) -> dict:
    """Skupina pro model: popis a jednotlivá kritéria (sport, pohlaví, věk, …)."""
    group = {"popis": record.scope_label}
    if scope.get("sport"):
        group["sport_nebo_zamereni"] = scope["sport"].name
    if scope.get("sex"):
        group["pohlavi"] = "ženy" if scope["sex"] == "F" else "muži"
    if record.age_label:
        group["vek"] = record.age_label
    if scope.get("level"):
        group["uroven"] = record.get_level_display()
    if scope.get("side"):
        group["strana"] = record.get_side_display()
    if scope.get("mode"):
        group["rezim"] = record.get_mode_display()
    if scope.get("speed") is not None:
        group["rychlost_stupne_za_s"] = scope["speed"]
    return group


def metric_facts(metric, scope: dict) -> dict:
    """Ukazatel a testy pro model (u skupiny s testem jen ten test)."""
    protocols = list(Protocol.objects.filter(protocol_metrics__metric=metric).distinct())
    tests = [scope["protocol"]] if scope.get("protocol") else protocols
    return {"nazev": metric.name, "kod": metric.code, "jednotka": metric.unit,
            "popis": metric.description,
            "testy": [{"nazev": p.name, "kod": p.code, "pristroj": p.device,
                       "postup": p.description[:400]} for p in tests]}


def _facts(metric, kind: str, scope: dict) -> dict:
    """Co odchází modelu: popis ukazatele, testů a skupiny – nic o sportovcích."""
    record = ChangeThreshold(metric=metric, kind=kind, value=0, **scope)
    group = group_facts(record, scope)
    return {
        "ukazatel": metric_facts(metric, scope),
        "skupina": group,
        "hledame": ("MDC – nejmenší detekovatelnou změnu (z test–retest reliability)"
                    if kind == Kind.MDC else
                    "SWC – nejmenší prakticky významnou změnu (0,2 × SD mezi sportovci)"),
    }


def _fallback_query(metric, facts) -> str:
    words = [t["kod"].replace("_", " ") for t in facts["ukazatel"]["testy"][:2]] or [metric.code]
    ascii_words = [w for w in words if QUERY_CHARS.match(w)]
    base = " OR ".join(f'"{w}"' for w in ascii_words) or f'"{metric.code.replace("_", " ")}"'
    return f"({base}) AND (reliability OR \"test-retest\" OR \"minimal detectable change\")"


def _clean_query(text) -> str:
    text = " ".join(str(text or "").split())[:300]
    return text if text and QUERY_CHARS.match(text) else ""


def _queries(metric, facts, model, *, prompt=QUERY_PROMPT,
             fallback=None) -> tuple[list[str], str]:
    """Dotazy do PubMedu od modelu; když model nepomůže, dotaz z kódu testu."""
    from apps.evidence.ai_draft import DraftError, _json_value
    from apps.reports import llm

    note = ""
    try:
        reply = llm.chat([{"role": "system", "content": prompt},
                          {"role": "user", "content": json.dumps(facts, ensure_ascii=False)}],
                         model=model, temperature=0.2)
        data = _json_value(reply.text)
        queries = [q for q in (_clean_query(x) for x in data.get("dotazy") or []) if q][:2]
    except (llm.LLMError, DraftError, AttributeError) as exc:
        queries, note = [], f"Dotaz do PubMedu napsala aplikace ({exc})."
    return queries or [(fallback or _fallback_query)(metric, facts)], note


def _library(metric, protocol=None, *, part: str = "spolehlivost") -> list[dict]:
    """
    Články knihovny k ukazateli: abstrakt a za ním podklady z celého textu (``part``:
    čísla spolehlivosti, nebo referenční hodnoty pro normy) – články s podklady první.
    """
    from django.db.models import Q

    from apps.evidence.ai_draft import basis_quotes, basis_text
    from apps.evidence.models import Article

    filters = Q(metrics=metric) | Q(protocols__protocol_metrics__metric=metric)
    rows = []
    for a in (Article.objects.filter(filters).exclude(status=Article.Status.REJECTED)
              .distinct().order_by("-year")[:CANDIDATES * 4]):
        extra = basis_text(a, part)
        text = "\n\n".join(t for t in (a.abstract.strip(), extra) if t)
        if not text:
            continue
        # Citovat se smí jen abstrakt a doslovné věty z článku – ne souhrnné řádky,
        # které k podkladům připsala AI.
        quotes = "\n".join([a.abstract.strip(), *basis_quotes(a, part)])
        rows.append({"pmid": a.pmid, "doi": a.doi, "title": a.title, "authors": a.authors,
                     "journal": a.journal, "year": a.year, "abstract": text, "url": a.url,
                     "article_id": a.pk, "podklady": bool(extra), "citovatelne": quotes})
    rows.sort(key=lambda r: not r["podklady"])               # stabilní řazení: rok zůstane
    return rows[:CANDIDATES]


def _candidates(metric, queries: list[str], *, part: str = "spolehlivost") -> tuple[list[dict], str]:
    """Knihovna a PubMed, bez dvojic; (seznam, poznámka pro uživatele)."""
    from apps.evidence import lookup

    rows = _library(metric, part=part)
    seen_pmids = {r["pmid"] for r in rows if r.get("pmid")}
    seen_dois = {(r.get("doi") or "").lower() for r in rows if r.get("doi")}
    note = ""
    try:
        ids = []
        for query in queries:
            for pmid in lookup.search_pubmed(query, retmax=CANDIDATES):
                if pmid not in ids and pmid not in seen_pmids:
                    ids.append(pmid)
        for row in lookup.fetch_pubmed_many(ids[:CANDIDATES]):
            doi = (row.get("doi") or "").lower()
            if (doi and doi in seen_dois) or not row.get("abstract"):
                continue
            rows.append(row)
    except lookup.LookupError_ as exc:
        note = f"PubMed teď nejde použít ({exc}) – prošel jsem jen knihovnu článků."
    return rows[:CANDIDATES], note


# --- kontrola a výpočet --------------------------------------------------------------------------

def _norm_text(text: str) -> str:
    text = (text or "").replace(" ", " ").replace("\xa0", " ")
    text = text.replace("–", "-").replace("—", "-").replace("−", "-")
    text = text.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    return " ".join(text.split()).lower()


def _number_in(value: float, sentence: str) -> bool:
    from apps.evidence.ai_draft import unsupported_numbers

    return not unsupported_numbers(f"{value:g}", sentence)


def _unit_key(unit: str) -> str:
    return (unit or "").strip().lower().replace("²", "2").replace(" ", "")


def _factor(stat_unit: str, metric_unit: str):
    """Převod jednotky statistiky na jednotku ukazatele; None = nejde."""
    from apps.ingest.device_setup import FACTORS

    a, b = _unit_key(stat_unit), _unit_key(metric_unit)
    if a == b or (not a and b in ("", "-")):
        return 1.0
    return FACTORS.get((a, b))


def verify(finding: dict, candidates: dict, metric, kind: str) -> tuple[dict | None, list[str]]:
    """
    Ověří nález modelu proti abstraktu a spočítá hodnotu. Vrací (hodnota, výhrady);
    hodnota None = nález nejde použít (výhrady říkají proč).
    """
    issues = []
    article = candidates.get(str(finding.get("clanek") or ""))
    if article is None:
        return None, ["Model odkázal na článek, který mezi podklady není."]
    abstract = _norm_text(article.get("citovatelne") or article.get("abstract") or "")
    stats = {}
    for item in finding.get("statistiky") or []:
        if not isinstance(item, dict):
            continue
        kind_ = str(item.get("druh") or "").upper().replace(" ", "")
        try:
            value = float(str(item.get("hodnota")).replace(",", "."))
        except (TypeError, ValueError):
            continue
        sentence = str(item.get("veta") or "")
        if kind_ not in STATS or not sentence.strip():
            continue
        if _norm_text(sentence) not in abstract:
            issues.append(f"{kind_} {value:g}: věta v abstraktu doslova není – vynecháno.")
            continue
        if not _number_in(value, sentence):
            issues.append(f"{kind_} {value:g}: číslo ve větě ze zdroje není – vynecháno.")
            continue
        stats.setdefault(kind_, {"value": value, "unit": str(item.get("jednotka") or ""),
                                 "sentence": sentence.strip()})
    computed = _compute(stats, metric, kind, issues)
    return computed, issues


def _in_units(stat, metric, issues, name):
    if not _unit_key(stat["unit"]) and _unit_key(metric.unit) not in ("", "-"):
        issues.append(f"U {name} model neopsal jednotku – beru jednotku ukazatele "
                      f"({metric.unit}); ověřte ve zdroji.")
        return stat["value"]
    factor = _factor(stat["unit"], metric.unit)
    if factor is None:
        issues.append(f"{name} je v jednotce „{stat['unit']}“, ukazatel v „{metric.unit}“ – "
                      "převod nejde, hodnota se nepoužila.")
        return None
    return stat["value"] * factor


def _compute(stats: dict, metric, kind: str, issues: list) -> dict | None:
    d = metric.decimals + 1

    def done(value, how, sentences, **extra):
        return {"value": round(value, d), "how": how, "sentences": sentences, **extra}

    if kind == Kind.MDC:
        for name, level in (("MDC95", 95), ("MDC90", 90)):
            if name in stats and (v := _in_units(stats[name], metric, issues, name)) is not None:
                return done(v, f"{name} uvedená ve studii", [stats[name]["sentence"]], level=level)
        for name in ("SEM", "TE"):
            if name in stats and (v := _in_units(stats[name], metric, issues, name)) is not None:
                mdc = Z95 * math.sqrt(2) * v
                return done(mdc, f"MDC95 = 1,96 × √2 × {name} ({v:g} {metric.unit})".strip(),
                            [stats[name]["sentence"]], level=95, typical_error=round(v, d))
        if "ICC" in stats and "SD" in stats and 0 < stats["ICC"]["value"] < 1:
            sd = _in_units(stats["SD"], metric, issues, "SD")
            if sd is not None:
                sem = sd * math.sqrt(1 - stats["ICC"]["value"])
                return done(Z95 * math.sqrt(2) * sem,
                            f"SEM = SD × √(1 − ICC) = {sd:g} × √(1 − {stats['ICC']['value']:g}) "
                            f"= {sem:.3g}; MDC95 = 1,96 × √2 × SEM",
                            [stats["SD"]["sentence"], stats["ICC"]["sentence"]], level=95,
                            typical_error=round(sem, d))
        if "CV" in stats and _unit_key(metric.unit) != "%":
            issues.append("Studie uvádí chybu jen v procentech (CV) – bez průměru populace ji "
                          "na jednotky ukazatele převést nejde.")
        return None
    if "SWC" in stats and (v := _in_units(stats["SWC"], metric, issues, "SWC")) is not None:
        return done(v, "SWC uvedená ve studii", [stats["SWC"]["sentence"]], method="jine")
    if "SD" in stats and (v := _in_units(stats["SD"], metric, issues, "SD")) is not None:
        return done(0.2 * v, f"SWC = 0,2 × SD mezi sportovci ({v:g} {metric.unit})".strip(),
                    [stats["SD"]["sentence"]], method="sd02")
    return None


def _ages(text: str) -> tuple[float, float] | None:
    numbers = [float(x.replace(",", ".")) for x in re.findall(r"\d+(?:[.,]\d+)?", text or "")]
    numbers = [n for n in numbers if 5 <= n <= 90]
    if not numbers:
        return None
    return min(numbers), max(numbers)


def match(finding: dict, scope: dict) -> tuple[int, list[str]]:
    """Shoda nálezu se skupinou – skóre pro pořadí a slova pro metodika."""
    population = finding.get("populace") if isinstance(finding.get("populace"), dict) else {}
    score, words = 0, []
    sport = str(finding.get("sport_shoda") or "neuvedeno").strip().lower()
    if scope.get("sport"):
        score += SPORT_SCORE.get(sport, 0)
        words.append({"stejny": "stejný sport", "podobny": "podobný sport",
                      "jiny": "jiný sport"}.get(sport, "sport neuveden"))
    try:
        n = int(float(str(population.get("n") or 0)))
    except ValueError:
        n = 0
    if n:
        score += 2 if n >= 50 else 1 if n >= 20 else -1 if n < 10 else 0
        words.append(f"n = {n}")
    sex = str(population.get("pohlavi") or "").strip().upper()[:1]
    if scope.get("sex") and sex in ("M", "F"):
        same = sex == scope["sex"]
        score += 1 if same else -2
        words.append("stejné pohlaví" if same else "jiné pohlaví")
    ages = _ages(str(population.get("vek") or ""))
    if ages and (scope.get("age_min") or scope.get("age_max")):
        low, high = scope.get("age_min") or 0, scope.get("age_max") or 120
        overlap = ages[0] <= high and ages[1] >= low
        score += 1 if overlap else -1
        words.append("věk sedí" if overlap else "jiný věk")
    return score, words


def _citation(article: dict) -> str:
    authors = [a.strip() for a in (article.get("authors") or "").split(",") if a.strip()]
    who = authors[0] + (" et al." if len(authors) > 1 else "") if authors else ""
    parts = [f"{who} ({article.get('year')})" if who else str(article.get("year") or ""),
             article.get("title") or "", article.get("journal") or ""]
    return ". ".join(p.strip().rstrip(".") for p in parts if p and p.strip())[:500]


# --- běh -----------------------------------------------------------------------------------------

def run(search_pk: int) -> None:
    from apps.evidence.ai_draft import DraftError, _json_value
    from apps.reports import llm

    search = ThresholdSearch.objects.select_related("metric").get(pk=search_pk)
    metric = search.metric
    scope = _scope_objects(metric, search.scope)
    facts = _facts(metric, search.kind, scope)
    queries, note = _queries(metric, facts, search.model)
    candidates, pubmed_note = _candidates(metric, queries)
    search.queries, search.candidates = queries, len(candidates)
    notes = [n for n in (note, pubmed_note) if n]
    if not candidates:
        search.status, search.note = ThresholdSearch.Status.DONE, " ".join(
            notes + ["Knihovna ani PubMed nenabídly článek s abstraktem."])
        search.save()
        return
    labelled = {f"A{i}": c for i, c in enumerate(candidates, start=1)}
    data_in = {**facts, "clanky": [{"id": key, "nazev": c.get("title"), "rok": c.get("year"),
                                    "casopis": c.get("journal"), "abstrakt": c.get("abstract")}
                                   for key, c in labelled.items()]}
    messages_ = [{"role": "system", "content": EXTRACT_PROMPT},
                 {"role": "user", "content": json.dumps(data_in, ensure_ascii=False, indent=1)}]
    try:
        reply = llm.chat(messages_, model=search.model, temperature=0.1)
        try:
            data = _json_value(reply.text)
        except DraftError:
            messages_ += [{"role": "assistant", "content": reply.text},
                          {"role": "user", "content": "Odpověz znovu, POUZE platným objektem "
                                                      "JSON se stejnými klíči, bez dalšího textu."}]
            reply = llm.chat(messages_, model=search.model, temperature=0.1)
            data = _json_value(reply.text)
    except (llm.LLMError, DraftError) as exc:
        search.status, search.note = ThresholdSearch.Status.FAILED, str(exc)[:500]
        search.save()
        return
    found = []
    for finding in (data.get("nalezy") or []) if isinstance(data, dict) else []:
        if not isinstance(finding, dict):
            continue
        computed, issues = verify(finding, labelled, metric, search.kind)
        if computed is None:
            continue
        score, words = match(finding, search.scope | {"sport": scope["sport"]})
        found.append((score, finding, computed, issues, words))
    found.sort(key=lambda item: -item[0])
    saved = 0
    for score, finding, computed, issues, words in found[:PROPOSALS]:
        if _save(search, scope, finding, labelled[str(finding["clanek"])], computed, issues,
                 words, score, reply.model):
            saved += 1
    search.found = saved
    search.status = ThresholdSearch.Status.DONE
    if not saved:
        notes.append("V abstraktech jsem nenašel číslo, které by šlo ověřit a použít.")
    search.note = " ".join(notes)[:1000]
    search.model = reply.model
    search.save()


def _save(search, scope, finding, article, computed, issues, words, score, model) -> bool:
    metric = search.metric
    doi = (article.get("doi") or "")[:120]
    population = finding.get("populace") if isinstance(finding.get("populace"), dict) else {}
    try:
        n = int(float(str(population.get("n") or 0))) or None
    except ValueError:
        n = None
    same = ChangeThreshold.objects.filter(metric=metric, kind=search.kind, doi=doi,
                                          value=computed["value"]).exclude(doi="")
    if any(r.scope_key == ChangeThreshold(metric=metric, **scope).scope_key for r in same):
        return False        # stejný návrh (nebo už platná hodnota) z téhož článku
    population_text = ", ".join(str(v) for v in (
        f"n = {n}" if n else "", population.get("vek"), population.get("pohlavi"),
        population.get("sport"), population.get("uroven")) if v)
    detail = "\n".join(filter(None, [
        computed["how"] + ".",
        "Ze studie: " + " | ".join(f"„{s}“" for s in computed["sentences"]),
        f"Populace studie: {population_text}." if population_text else "",
        f"Test ve studii: {finding.get('test')}." if finding.get("test") else "",
        f"Odstup měření: {finding.get('odstup')}." if finding.get("odstup") else "",
    ]))
    ChangeThreshold.objects.create(
        metric=metric, organization=metric.organization, kind=search.kind, value=computed["value"],
        typical_error=computed.get("typical_error"), mdc_level=computed.get("level"),
        swc_method=computed.get("method", "") if search.kind == Kind.SWC else "",
        source_kind=ChangeThreshold.SourceKind.LITERATURE, citation=_citation(article), doi=doi,
        sample_size=n, detail=detail[:2000], status=ChangeThreshold.Status.PROPOSED,
        proposed_by=search.started_by, proposed_by_name="návrh AI z literatury",
        ai={"model": model, "hledani": search.pk, "skore": score, "shoda": words,
            "shoda_text": str(finding.get("shoda") or "")[:300],
            "vyhrady": [str(finding.get("vyhrady") or "")[:300], *issues][:6],
            "clanek": {k: article.get(k) for k in ("pmid", "doi", "title", "authors", "journal",
                                                   "year", "url", "article_id")}},
        **scope)
    return True


def on_accept(record, note: str = "Navrženo AI jako zdroj MDC/SWC ukazatele – k ověření.") -> None:
    """
    Přijatý návrh z literatury (MDC, SWC i norma): článek do knihovny (navržený,
    k ověření) a vazba na ukazatel.
    """
    from apps.evidence.models import Article

    data = (record.ai or {}).get("clanek") or {}
    if record.article_id or not data:
        return
    article = None
    if data.get("article_id"):
        article = Article.objects.filter(pk=data["article_id"]).first()
    if article is None and data.get("pmid"):
        article = Article.objects.filter(pmid=data["pmid"]).first()
    if article is None and data.get("doi"):
        article = Article.objects.filter(doi__iexact=data["doi"]).first()
    if article is None:
        article = Article.objects.create(
            title=data.get("title") or getattr(record, "citation", "")
            or getattr(record, "source_citation", ""), authors=data.get("authors") or "",
            journal=(data.get("journal") or "")[:300], year=data.get("year"),
            doi=(data.get("doi") or "")[:120], pmid=(data.get("pmid") or "")[:20],
            url=(data.get("url") or "")[:500], status=Article.Status.SUGGESTED,
            curator_note=note)
    article.metrics.add(record.metric)
    record.article = article
    record.save(update_fields=["article", "updated_at"])
