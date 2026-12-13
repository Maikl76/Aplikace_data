"""
Návrhy norem z literatury pro ukazatel a skupinu sportovců – stejná cesta jako
návrhy MDC a SWC (apps.catalog.threshold_ai), jiná čísla:

1. Model z popisu ukazatele, testu a skupiny napíše 1–2 anglické dotazy do
   PubMedu na normativní a referenční hodnoty (bez modelu dotaz z kódu testu).
2. Kandidáti: články z knihovny navázané na ukazatel nebo jeho testy, pak
   PubMed (abstrakty).
3. Model z abstraktů vypíše populaci (n, věk, pohlaví, sport, úroveň), metodu
   (test, přístroj, výpočet) a hodnoty ukazatele – průměr, SD a percentily –,
   ke každému číslu doslovnou větu ze zdroje. Řekne, zda jde o normativní
   studii, nebo jen o popis vzorku v jiné studii.
4. Kontrola v kódu, modelu se nevěří: věta musí v abstraktu doslova stát
   a každé číslo ve své větě; jednotka musí sedět s ukazatelem, nebo se
   převede; průměr a SD patří k sobě, SD musí být kladná, percentily růst.
5. Shodu se skupinou ohodnotí kód (sport a metoda podle posudku modelu,
   pohlaví, věk, velikost vzorku; normativní studie má přednost) a uloží
   nejvýš tři nejlepší nálezy jako návrhy normy pro zvolenou skupinu.
   Platit začnou, až je přijme ten, kdo za skupinu odpovídá.

Průměr ± SD ze studie popisuje jen její vzorek – normou je, když vzorek
odpovídá skupině, je dost velký a měřil se stejnou metodou. Proto je u každého
návrhu shoda se skupinou a výhrady. Odchází jen popis ukazatele, testu
a skupiny a abstrakty článků – nic o sportovcích.
"""

import json
import logging

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect
from django.urls import reverse

from . import threshold_ai as base
from .models import Norm, ThresholdSearch

logger = logging.getLogger(__name__)

KIND = ThresholdSearch.SearchKind.NORM
PERCENTILES = ("P5", "P10", "P25", "P50", "P75", "P90", "P95")
VALUES = ("PRUMER", "SD", *PERCENTILES)
ALIASES = {"MEAN": "PRUMER", "PRŮMĚR": "PRUMER", "AVERAGE": "PRUMER", "MEDIAN": "P50",
           "MEDIÁN": "P50"}
METHOD_SCORE = {"stejna": 2, "podobna": 0, "jina": -3, "neuvedeno": -1}
SMALL_SAMPLE = 30

QUERY_PROMPT = """Jsi knihovník pro sportovní vědu. Z popisu ukazatele a skupiny sportovců \
napiš 1–2 dotazy do PubMedu v angličtině, které najdou normativní nebo referenční hodnoty \
tohoto ukazatele (průměr ± SD, percentily) pro srovnatelnou populaci sportovců. Používej jen \
anglická slova, sousloví v uvozovkách a operátory AND a OR. Dotaz ať není příliš úzký: \
populaci (sport, věk, pohlaví) přidej jen do jednoho z dotazů.

Odpověz POUZE platným JSON: {"dotazy": ["...", "..."]}"""

EXTRACT_PROMPT = """Jsi odborný asistent metodika laboratoře funkční diagnostiky sportovců. \
Z abstraktů článků vypíšeš hodnoty ukazatele v populaci (průměr ± SD, percentily), aby metodik \
mohl stanovit normu pro skupinu sportovců. Návrh posoudí a přijme člověk; ty nic nerozhoduješ.

Dostaneš JSON: ukazatel (název, jednotka, testy, přístroj), skupinu (pro koho normu hledáme) \
a články A1… s abstrakty. U článku z knihovny může být za abstraktem i část REFERENČNÍ \
HODNOTY Z ČLÁNKU – věty a řádky tabulek vypsané z celého textu; čísla z nich platí \
stejně, citaci opiš z řádku „Věta“ přesně.

Pravidla, která nesmíš porušit:
1. Jen čísla, která v abstraktu doslova stojí. Ke každému číslu přidej celou větu \
z abstraktu, ve které je – doslovně, beze změn.
2. Nic nepočítej a nepřeváděj (ani jednotky, ani chybu průměru na SD).
3. Hodnoty musí patřit tomuto ukazateli; jiné články vynech. Když článek uvádí víc skupin \
(muži a ženy, věkové kategorie), vypiš každou jako samostatný nález.
4. Populaci popiš podle článku (počet osob, věk, pohlaví, sport, úroveň); co článek neuvádí, \
nech prázdné.
5. "druh" je jedno z: PRUMER, SD, P5, P10, P25, P50 (medián), P75, P90, P95. "jednotka" \
opiš ze zdroje (cm, N, %, …). Chyba průměru (SE, SEM) ani interval spolehlivosti není SD – \
nevypisuj je.
6. "typ_studie" je normativni (studie referenčních hodnot, velký vzorek populace), nebo \
popis_vzorku (charakteristika vzorku v jiné studii).
7. Shodu se skupinou posuď: "sport_shoda" je stejny, podobny, jiny, nebo neuvedeno; \
"metoda_shoda" (test, přístroj a výpočet ve srovnání s testy ukazatele) je stejna, podobna, \
jina, nebo neuvedeno.

Odpověz POUZE platným JSON:
{"nalezy": [{"clanek": "A1", "populace": {"n": 120, "vek": "15–18 let", \
"pohlavi": "M|F|oba", "sport": "", "uroven": ""}, "metoda": "jak se měřilo", \
"typ_studie": "normativni", "hodnoty": [{"druh": "PRUMER", "hodnota": 31.5, "jednotka": "cm", \
"veta": "doslovná věta z abstraktu"}], "sport_shoda": "neuvedeno", "metoda_shoda": "neuvedeno", \
"shoda": "jedna věta o shodě se skupinou", "vyhrady": "jedna věta"}]}"""


# --- stav a spuštění --------------------------------------------------------------------------

def state(metric) -> dict:
    return base.state(metric, kinds=(KIND,))


def start(metric, *, scope: dict, user=None, model: str | None = None, defer: bool = False):
    """
    Spustí hledání normy pro ukazatel a skupinu. Na pozadí; bez LLM_BACKGROUND (testy)
    hned. S ``defer`` jen založí hledání – spustí ho volající přes execute().
    """
    from apps.reports.ai_models import default_model

    if not base.available():
        raise base.SearchError(base.unavailable_reason())
    label = Norm(metric=metric, **scope).scope_label
    running = metric.threshold_searches.filter(status=ThresholdSearch.Status.PENDING,
                                               kind=KIND, scope_label=label)
    if any(not base._stalled(s) for s in running):
        raise base.SearchError(f"Hledání normy pro „{label}“ už běží.")
    search = ThresholdSearch.objects.create(metric=metric, kind=KIND,
                                            scope=base._scope_dict(scope), scope_label=label,
                                            model=model or default_model(), started_by=user)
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


def execute(search_pk: int) -> None:
    """Celé hledání normy; nic nesmí nechat hledání viset ve stavu „hledá se“."""
    base.execute(search_pk, runner=run)


def start_view(request, metric, sport=None):
    """Formulář „Navrhnout normu z literatury“ na stránce normy ukazatele."""
    from .threshold_views import ScopeError, read_scope

    url = reverse("norm_metric", args=[metric.pk]) + (f"?pro={sport.pk}" if sport else "")
    try:
        scope = read_scope(request.POST, request.user, metric)
        search = start(metric, scope=scope, user=request.user)
    except ScopeError as exc:
        messages.error(request, str(exc).replace("obecnou hodnotu", "obecnou normu"))
        return redirect(url + "#literatura")
    except ValueError:
        messages.error(request, "Věk a rychlost musí být čísla.")
        return redirect(url + "#literatura")
    except base.SearchError as exc:
        messages.error(request, str(exc))
        return redirect(url + "#literatura")
    if search.status == ThresholdSearch.Status.PENDING:
        messages.info(request, f"Hledám normu pro „{search.scope_label}“ v knihovně a v PubMedu "
                               "– návrhy se objeví v části Návrhy (obnovte stránku za minutu "
                               "či dvě).")
    else:
        messages.info(request, _summary(search))
    return redirect(url + "#navrhy")


def _summary(search) -> str:
    if search.status == ThresholdSearch.Status.FAILED:
        return f"Hledání se nepodařilo: {search.note}"
    if not search.found:
        return f"Z literatury jsem pro „{search.scope_label}“ nic použitelného nenašel. {search.note}"
    return (f"Z literatury: {search.found} návrh(y) normy pro „{search.scope_label}“ – "
            "zkontrolujte je v části Návrhy.")


# --- podklady ---------------------------------------------------------------------------------

def _facts(metric, scope: dict) -> dict:
    """Co odchází modelu: popis ukazatele, testů a skupiny – nic o sportovcích."""
    return {
        "ukazatel": base.metric_facts(metric, scope),
        "skupina": base.group_facts(Norm(metric=metric, **scope), scope),
        "hledame": "normu – průměr ± SD nebo percentily ukazatele v populaci srovnatelné "
                   "se skupinou, změřené srovnatelnou metodou",
    }


def _fallback_query(metric, facts) -> str:
    words = [t["kod"].replace("_", " ") for t in facts["ukazatel"]["testy"][:2]] or [metric.code]
    ascii_words = [w for w in words if base.QUERY_CHARS.match(w)]
    term = " OR ".join(f'"{w}"' for w in ascii_words) or f'"{metric.code.replace("_", " ")}"'
    return f"({term}) AND (normative OR \"reference values\" OR percentiles)"


# --- kontrola -----------------------------------------------------------------------------------

def verify(finding: dict, candidates: dict, metric) -> tuple[dict | None, list[str]]:
    """
    Ověří nález modelu proti abstraktu a připraví hodnoty normy. Vrací (hodnoty,
    výhrady); hodnoty None = nález nejde použít (výhrady říkají proč).
    """
    issues = []
    article = candidates.get(str(finding.get("clanek") or ""))
    if article is None:
        return None, ["Model odkázal na článek, který mezi podklady není."]
    abstract = base._norm_text(article.get("citovatelne") or article.get("abstract") or "")
    values = {}
    for item in finding.get("hodnoty") or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("druh") or "").upper().replace(" ", "")
        kind = ALIASES.get(kind, kind)
        try:
            value = float(str(item.get("hodnota")).replace(",", "."))
        except (TypeError, ValueError):
            continue
        sentence = str(item.get("veta") or "")
        if kind not in VALUES or not sentence.strip():
            continue
        label = "průměr" if kind == "PRUMER" else kind
        if base._norm_text(sentence) not in abstract:
            issues.append(f"{label} {value:g}: věta v abstraktu doslova není – vynecháno.")
            continue
        if not base._number_in(value, sentence):
            issues.append(f"{label} {value:g}: číslo ve větě ze zdroje není – vynecháno.")
            continue
        values.setdefault(kind, {"value": value, "unit": str(item.get("jednotka") or ""),
                                 "sentence": sentence.strip()})
    return _compute(values, metric, issues), issues


def _compute(values: dict, metric, issues: list) -> dict | None:
    d = metric.decimals + 1
    out = {"mean": None, "sd": None, "percentiles": {}, "sentences": []}
    if "PRUMER" in values and "SD" in values:
        mean = base._in_units(values["PRUMER"], metric, issues, "průměr")
        sd = base._in_units(values["SD"], metric, issues, "SD")
        if mean is not None and sd is not None:
            if sd <= 0:
                issues.append("SD není kladné číslo – průměr a SD se nepoužily.")
            else:
                out["mean"], out["sd"] = round(mean, d), round(sd, d)
                out["sentences"] += [values["PRUMER"]["sentence"], values["SD"]["sentence"]]
    elif "PRUMER" in values or "SD" in values:
        issues.append("Studie uvádí jen průměr, nebo jen SD – průměr a SD patří k sobě, "
                      "nepoužily se.")
    points = {}
    for name in PERCENTILES:
        if name in values and (v := base._in_units(values[name], metric, issues, name)) is not None:
            points[name[1:]] = round(v, d)
    ordered = [points[k] for k in sorted(points, key=int)]
    if ordered != sorted(ordered):
        issues.append("Percentily ze zdroje nerostou – nepoužily se.")
    elif points:
        out["percentiles"] = points
        out["sentences"] += [values[f"P{k}"]["sentence"] for k in sorted(points, key=int)
                             if values[f"P{k}"]["sentence"] not in out["sentences"]]
    if out["mean"] is None and not out["percentiles"]:
        return None
    parts = []
    if out["mean"] is not None:
        parts.append("průměr ± SD")
    if out["percentiles"]:
        parts.append("percentily")
    out["how"] = " a ".join(parts).capitalize() + " uvedené ve studii"
    return out


def match(finding: dict, scope: dict) -> tuple[int, list[str], list[str]]:
    """
    Shoda nálezu se skupinou – skóre pro pořadí, slova pro metodika a výhrady
    (malý vzorek, jiná metoda, jen popis vzorku).
    """
    score, words = base.match(finding, scope)
    warnings = []
    method = str(finding.get("metoda_shoda") or "neuvedeno").strip().lower()
    score += METHOD_SCORE.get(method, -1)
    words.append({"stejna": "stejná metoda", "podobna": "podobná metoda",
                  "jina": "jiná metoda"}.get(method, "metoda neuvedena"))
    if method == "jina":
        warnings.append("Studie měřila jinou metodou – hodnoty nemusí být srovnatelné.")
    if str(finding.get("typ_studie") or "").strip().lower().startswith("norm"):
        score += 2
        words.append("normativní studie")
    else:
        words.append("popis vzorku")
        warnings.append("Jde o popis vzorku v jiné studii, ne o normativní studii.")
    population = finding.get("populace") if isinstance(finding.get("populace"), dict) else {}
    try:
        n = int(float(str(population.get("n") or 0)))
    except ValueError:
        n = 0
    if 0 < n < SMALL_SAMPLE:
        warnings.append(f"Malý vzorek pro normu (n = {n}).")
    return score, words, warnings


# --- běh -----------------------------------------------------------------------------------------

def run(search_pk: int) -> None:
    from apps.evidence.ai_draft import DraftError, _json_value
    from apps.reports import llm

    search = ThresholdSearch.objects.select_related("metric", "started_by").get(pk=search_pk)
    metric = search.metric
    scope = base._scope_objects(metric, search.scope)
    facts = _facts(metric, scope)
    queries, note = base._queries(metric, facts, search.model, prompt=QUERY_PROMPT,
                                  fallback=_fallback_query)
    candidates, pubmed_note = base._candidates(metric, queries, part="referencni_hodnoty")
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
        computed, issues = verify(finding, labelled, metric)
        if computed is None:
            continue
        score, words, warnings = match(finding, search.scope | {"sport": scope["sport"]})
        found.append((score, finding, computed, warnings + issues, words))
    found.sort(key=lambda item: -item[0])
    saved = 0
    for score, finding, computed, issues, words in found[:base.PROPOSALS]:
        if _save(search, scope, finding, labelled[str(finding["clanek"])], computed, issues,
                 words, score, reply.model):
            saved += 1
    search.found = saved
    search.status = ThresholdSearch.Status.DONE
    if not saved:
        notes.append("V abstraktech jsem nenašel hodnoty, které by šlo ověřit a použít.")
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
    key = Norm(metric=metric, **scope).scope_key
    same = Norm.objects.filter(metric=metric, source_doi=doi, mean=computed["mean"],
                               sd=computed["sd"]).exclude(source_doi="")
    if any(r.scope_key == key and r.percentiles == computed["percentiles"] for r in same):
        return False        # stejný návrh (nebo už platná norma) z téhož článku
    population_text = ", ".join(str(v) for v in (
        f"n = {n}" if n else "", population.get("vek"), population.get("pohlavi"),
        population.get("sport"), population.get("uroven")) if v)
    study = ("normativní studie" if str(finding.get("typ_studie") or "").lower().startswith("norm")
             else "popis vzorku v jiné studii")
    detail = "\n".join(filter(None, [
        computed["how"] + f" ({study}).",
        "Ze studie: " + " | ".join(f"„{s}“" for s in computed["sentences"]),
        f"Populace studie: {population_text}." if population_text else "",
        f"Metoda ve studii: {finding.get('metoda')}." if finding.get("metoda") else "",
    ]))
    user = search.started_by
    Norm.objects.create(
        metric=metric, organization=getattr(user, "organization", None) or metric.organization,
        mean=computed["mean"], sd=computed["sd"], percentiles=computed["percentiles"],
        source_citation=base._citation(article) or "zdroj z PubMedu", source_doi=doi,
        sample_size=n, detail=detail[:2000], status=Norm.Status.PROPOSED,
        proposed_by=user, proposed_by_name="návrh AI z literatury",
        ai={"model": model, "hledani": search.pk, "skore": score, "shoda": words,
            "shoda_text": str(finding.get("shoda") or "")[:300],
            "vyhrady": [str(finding.get("vyhrady") or "")[:300], *issues][:6],
            "clanek": {k: article.get(k) for k in ("pmid", "doi", "title", "authors", "journal",
                                                   "year", "url", "article_id")}},
        **scope)
    return True
