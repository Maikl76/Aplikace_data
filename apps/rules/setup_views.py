"""
Pravidla v aplikaci: přehled s kroky (co chybí), formulář pravidla a zkouška na
posledních testovacích dnech – u každého dne je vidět, jestli pravidlo sedlo,
a když ne, proč.

Formulář je jedna věta: „Když [ukazatel] [je menší než] [hodnota], napiš do
zprávy [nález] a doporuč [doporučení]“, pod ní odkud hranice je (článek, nebo
vlastní zkušenost jednou větou). Název, kód, závažnost, časové okno
a kontraindikace jsou v Dalších možnostech; prázdný název a prázdný text nálezu
doplní aplikace z věty. Z hranice v podkladech článku jde pravidlo předvyplnit
(?clanek=…&hranice=…).

Složitější podmínka (asymetrie, změna, z-skóre, dotazník, semafor, genotyp, víc
podmínek, strana a režim) se skládá ve staviteli z řádků (druh, ukazatel,
operátor, práh, kde platí); obojí se ukládá do stejného JSON, jaký čte
vyhodnocování (apps/rules/engine.py). Vnořené skupiny (any uvnitř all) stavitel
neumí – ty se upravují jako JSON.
"""

import json
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from apps.catalog import protocol_setup as setup
from apps.catalog.models import MetricDef
from apps.catalog.norm_views import article_choices
from apps.core import access
from apps.core.audit import record
from apps.core.models import AuditLog
from apps.evidence.models import Article
from apps.measurements.models import Mode, Side, TestSession
from apps.subjects.models import Sport

from . import engine, souvislosti, versions
from .engine import KINDS, OPERATORS, RuleError, validate_condition, validate_template
from .models import Rule, RuleArticle, Severity
from .steps import (
    _cz,
    _shared,
    describe,
    kinds_in,
    metric_codes,
    panel_variants,
    rule_status,
    rule_steps,
    unit_text,
)

KIND_LABELS = [
    ("metric", "Hodnota ukazatele", "naměřená hodnota proti prahu, např. poměr IR/ER < 1"),
    ("asymmetry", "Asymetrie stran", "rozdíl levé a pravé v % proti prahu; „všechny ukazatele“ "
                                      "= každý ukazatel měřený oboustranně"),
    ("change", "Změna proti minulému / výchozímu měření",
     "rozdíl proti poslednímu dřívějšímu měření téhož ukazatele, nebo proti výchozímu "
     "měření sportovce; bez MDC se o změně nic netvrdí"),
    ("z", "Z-skóre vůči normě", "o kolik SD se hodnota liší od normy, která sportovci sedí"),
    ("answer", "Odpověď v dotazníku", "odpověď sportovce v dotazníku dne (ranní připravenost, "
                                      "RPE) proti prahu; „nevím“ nikdy nesedí"),
    ("readiness", "Semafor připravenosti", "počet signálů dne: odpovědi za prahem a klíčové "
                                           "ukazatele zhoršené nad MDC; 4 a víc = červená"),
    ("genotype", "Genotyp (genetika)", "genotyp z poslední vydané genetické zprávy sportovce "
                                       "(jen s platným souhlasem); jen spolu s podmínkou "
                                       "z měření nebo dotazníku – pravidlo pak schvaluje i garant "
                                       "genetické oblasti"),
]
MODES = [c for c in Mode.choices if c[0]]
ROW_FIELDS = ("kind", "metric", "op", "value", "side", "mode", "speed", "segment", "against",
              "question", "variant", "genotypes")
EMPTY_ROW = {"kind": "metric", "metric": "", "op": "<", "value": "", "side": "", "mode": "",
             "speed": "", "segment": "", "mdc": True, "against": "minule", "question": "",
             "variant": "", "genotypes": ""}
MAX_ROWS = 12
MAX_WINDOW = 365

# Jednoduchá věta (výchozí podoba formuláře) a stavitel (složitější podmínka).
SENTENCE, BUILDER = "veta", "stavitel"
# operátor slovy ve větě „Když … [je menší než] …“
OPERATOR_WORDS = {"<": "je menší než", "<=": "je nejvýš", ">": "je větší než",
                  ">=": "je aspoň", "==": "je rovno", "!=": "není rovno"}
# výchozí text nálezu („Výška výskoku 28,5 cm je pod hranicí 30 cm.“) a název pravidla
FINDING_WORDS = {"<": "je pod hranicí", "<=": "je na hranici nebo pod ní",
                 ">": "je nad hranicí", ">=": "je na hranici nebo nad ní",
                 "==": "je rovno hranici", "!=": "se liší od hranice"}
NAME_WORDS = {"<": "pod", "<=": "nejvýš", ">": "nad", ">=": "aspoň", "==": "rovno",
              "!=": "jiné než"}
SOURCE_ARTICLE, SOURCE_EXPERIENCE = "clanek", "zkusenost"
SENTENCE_ERRORS = {
    "Podmínka 1: vyberte ukazatel.": "Ve větě vyberte ukazatel.",
    "Podmínka 1: doplňte práh.": "Ve větě doplňte hodnotu – hranici, od které pravidlo platí.",
    "Podmínka 1: práh musí být číslo.": "Hodnota ve větě musí být číslo (např. 1,5).",
}

# Pole šablon slovy – nabídka pod textem nálezu. Pořadí = pořadí v nabídce.
FIELD_HELP = {
    "metric": "název ukazatele", "metric_code": "kód ukazatele", "unit": "jednotka",
    "value": "hodnota (číslo)", "value_txt": "hodnota s desetinnou čárkou",
    "threshold": "práh (číslo)", "threshold_txt": "práh s čárkou",
    "side": "strana", "mode": "režim", "speed": "rychlost (číslo)", "speed_txt": "rychlost (text)",
    "segment": "segment", "mdc": "MDC (číslo)", "mdc_txt": "MDC s čárkou",
    "delta": "změna (číslo)", "delta_txt": "změna se znaménkem", "predchozi": "minulá hodnota",
    "z": "z-skóre", "norma": "průměr normy", "citace": "citace normy",
    "left": "levá (číslo)", "right": "pravá (číslo)", "left_txt": "levá s čárkou",
    "right_txt": "pravá s čárkou", "index_pct": "rozdíl stran v % (číslo)",
    "index_txt": "rozdíl stran v % s čárkou", "silnejsi": "silnější strana (levá / pravá)",
    "proti": "proti čemu (minulému / výchozímu měření)", "srovnani_datum": "datum srovnání",
    "delta_pct_txt": "změna v %", "otazka": "text otázky", "odpoved": "odpověď slovy",
    "dotaznik": "název dotazníku", "pocet": "počet signálů", "signaly": "signály slovy",
    "barva": "barva semaforu", "gen": "gen (např. ACTN3)", "rsid": "rsID varianty",
    "genotyp": "genotyp (kanonický zápis)", "genotyp_txt": "genotyp i s jiným zápisem (RR…)",
    "varianta": "varianta",
}
PREFERRED = ("value_txt", "threshold_txt", "unit", "metric", "speed_txt", "side", "mode",
             "delta_txt", "delta_pct_txt", "proti", "predchozi", "mdc_txt", "z", "norma",
             "citace", "index_txt", "left_txt", "right_txt", "silnejsi", "otazka", "odpoved",
             "pocet", "signaly", "barva", "gen", "genotyp_txt")


def palette() -> list[dict]:
    """Nabídka polí pro šablony po druzích podmínky (nejužitečnější první)."""
    out = []
    for kind, label, _ in KIND_LABELS:
        fields = engine.TEMPLATE_FIELDS[kind]
        ordered = [f for f in PREFERRED if f in fields] + sorted(f for f in fields
                                                                 if f not in PREFERRED)
        out.append({"kind": kind, "label": label,
                    "fields": [(f, FIELD_HELP.get(f, "")) for f in ordered]})
    return out


def _denied(request, reason):
    return render(request, "core/odepreno.html", {"duvod": reason}, status=403)


def _num(text):
    """„1,5“ i „1.5“ → číslo (celé zůstane celé); prázdné → None; nesmysl → ValueError."""
    text = (text or "").strip().replace(",", ".").replace(" ", "")
    if not text:
        return None
    value = float(text)
    return int(value) if value.is_integer() and "." not in text else value


def _num_txt(value) -> str:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return "" if value is None else str(value)
    return f"{value:g}".replace(".", ",")


# --- přehled ---------------------------------------------------------------------------------

FILTERS = {"napric": "napříč metodikami", "genetika": "s genotypem"}


@login_required
def rule_list(request):
    from . import ai

    user = request.user
    status = rule_status(user)
    # filtr přehledu: pravidla napříč metodikami (souvislosti), nebo jen s genotypem
    shown_filter = request.GET.get("druh", "")
    shown_filter = shown_filter if shown_filter in FILTERS else ""
    can_edit = setup.can_edit_sports(user)
    from apps.genetics.services import may_view_genotypes

    sees_genetics = may_view_genotypes(user)
    for r in status["rules"]:
        r.editable = can_edit and access.sport_allowed(user, r.applies_to_sport_id)
        # počet nálezů pravidla s genotypem jen s přístupem ke genetice (prozradil by genotypy)
        r.count_hidden = r.genetic and not sees_genetics
    # návrhy AI čekají ve vlastní frontě; v tabulce jsou pravidla, o kterých už se rozhodlo
    proposals = [r for r in status["rules"] if r.status == Rule.Status.PROPOSED and r.ai]
    metrics = {m.code: m for m in MetricDef.objects.filter(_shared(user))}
    for r in proposals:
        r.article = next((link.article for link in r.rule_articles.all()), None)
        r.finding_preview = ai.preview(r.finding_template, r.condition, metrics)
        r.recommendation_preview = ai.preview(r.recommendation_template, r.condition, metrics)
    rejected = list(Rule.objects.filter(_shared(user), status=Rule.Status.REJECTED)
                    .select_related("applies_to_sport").order_by("-decided_at", "-pk")[:20])
    for r in rejected:
        r.condition_text = describe(r.condition, metrics)
    runs = ai.recent_runs(user.organization) if user.organization_id else []
    decided = [r for r in status["rules"] if r not in proposals]
    counts = {"napric": sum(r.cross for r in decided), "genetika": sum(r.genetic for r in decided)}
    if shown_filter == "napric":
        decided = [r for r in decided if r.cross]
    elif shown_filter == "genetika":
        decided = [r for r in decided if r.genetic]
    return render(request, "rules/list.html", {
        "rules": decided, "filter": shown_filter, "filter_label": FILTERS.get(shown_filter, ""),
        "filter_counts": counts,
        "steps": rule_steps(user, status), "proposals": proposals, "rejected": rejected,
        "can_edit": can_edit, "active": len(status["active"]),
        "restricted": access.scope(user) is not None,
        "ai_available": ai.available(), "ai_reason": "" if ai.available() else ai.unavailable_reason(),
        "runs": runs, "running": [r for r in runs if r.status == "bezi" and not r.stalled],
        "ai_metrics": _ai_metrics(user) if can_edit else [],
        "ai_sports": list(Sport.objects.for_user(user).order_by("name")) if can_edit else [],
        "general_allowed": access.sport_allowed(user, None),
        "model_choices": _model_choices() if can_edit and ai.available() else [],
    })


def _ai_metrics(user):
    """Ukazatele, ke kterým je v knihovně aspoň jeden zařazený článek (přímo nebo přes test)."""
    approved = Article.objects.filter(status=Article.Status.APPROVED)
    ids = set(approved.values_list("metrics", flat=True))
    ids |= set(approved.values_list("protocols__protocol_metrics__metric", flat=True))
    return list(MetricDef.objects.filter(_shared(user), pk__in=ids - {None}, is_active=True)
                .order_by("name"))


def _model_choices():
    from apps.reports import ai_models

    return ai_models.choices()


# --- návrhy pravidel pomocí AI ----------------------------------------------------------------

@login_required
@require_POST
def rule_ai_start(request):
    """Spustí návrhy AI: z článku (clanek), nebo pro ukazatel a/nebo sport."""
    from apps.reports import ai_models

    from . import ai

    user = request.user
    if not setup.can_edit_sports(user):
        return _denied(request, "Návrhy pravidel spouští správce nebo metodik sportu.")
    post = request.POST
    back = reverse("rules_settings") + "#navrhy-ai"
    article = (Article.objects.filter(pk=post.get("clanek")).first()
               if post.get("clanek", "").isdigit() else None)
    metric = (MetricDef.objects.filter(_shared(user), pk=post.get("ukazatel")).first()
              if post.get("ukazatel", "").isdigit() else None)
    sport = None
    if post.get("sport"):
        sport = Sport.objects.for_user(user).filter(pk=post.get("sport")).first() \
            if post.get("sport", "").isdigit() else None
        if sport is None:
            messages.error(request, "Vyberte sport ze svého rozsahu.")
            return redirect(back)
    if article is None and sport is None and not access.sport_allowed(user, None):
        messages.error(request, "Vyberte sport ze svého rozsahu – pravidla pro všechny sporty "
                                "navrhuje správce nebo účet se všemi sporty.")
        return redirect(back)
    model = post.get("model") if ai_models.is_offered(post.get("model") or "") else None
    try:
        run = ai.start(user=user, article=article, metric=metric, sport=sport, model=model)
    except ai.SuggestError as exc:
        messages.error(request, str(exc))
        return redirect(reverse("article_edit", args=[article.pk]) if article else back)
    record(request, AuditLog.Action.CREATE, run, navrhy_pravidel=run.target_label,
           model=run.model)
    if run.status == run.Status.RUNNING:
        messages.info(request, f"AI navrhuje pravidla {run.target_label} – návrhy se objeví "
                               "v části Návrhy AI, stránka se po dokončení obnoví sama.")
    else:
        messages.info(request, ai.summary(run))
    return redirect(back)


@login_required
def rule_ai_state(request, pk):
    """Stav běhu návrhů (HTMX dotaz každých pár sekund); hotovo → obnovit stránku."""
    from django.http import HttpResponse
    from django.utils import timezone

    from . import ai
    from .models import RuleSuggestionRun

    run = get_object_or_404(RuleSuggestionRun, pk=pk, organization=request.user.organization)
    if run.status != run.Status.RUNNING or ai.stalled(run):
        response = HttpResponse("")
        response["HX-Refresh"] = "true"
        return response
    seconds = int((timezone.now() - run.created_at).total_seconds())
    return HttpResponse(f"{seconds // 60} min {seconds % 60:02d} s")


@login_required
@require_POST
def rule_ai_decide(request, pk):
    """Návrh AI: schválit (zapne s důvodem), nebo odmítnout (zůstane v historii)."""
    user = request.user
    if not setup.can_edit_sports(user):
        return _denied(request, "Návrhy schvaluje správce nebo metodik sportu.")
    rule = get_object_or_404(Rule.objects.filter(_shared(user)), pk=pk)
    if not access.sport_allowed(user, rule.applies_to_sport_id):
        return _denied(request, "Tenhle návrh schvaluje metodik jeho sportu nebo správce.")
    action, reason = request.POST.get("akce"), request.POST.get("duvod", "").strip()
    back = reverse("rules_settings") + "#navrhy-ai"
    try:
        if action == "schvalit":
            if not reason:
                raise versions.VersionError("Napište, proč návrh schvalujete – uloží se do "
                                            "historie pravidla.")
            versions.activate(rule, user=user, reason=reason)
            text = f"Pravidlo {rule.name} je schválené a platné – dává nálezy do zpráv."
        elif action == "odmitnout":
            versions.reject(rule, user=user, reason=reason)
            text = f"Návrh {rule.name} je odmítnutý – zůstává v historii a znovu se nenavrhne."
        else:
            raise versions.VersionError("Neznámá akce.")
    except versions.VersionError as exc:
        messages.error(request, str(exc))
        return redirect(back)
    record(request, AuditLog.Action.UPDATE, rule, pravidlo=rule.code, verze=rule.version,
           stav=rule.status, duvod=rule.decision_reason, navrh_ai=True)
    messages.success(request, text)
    return redirect(back)


# --- formulář ---------------------------------------------------------------------------------

FIELDS = ("name", "code", "sport", "severity", "finding_template", "recommendation_template")


def _row(part) -> dict | None:
    """Jedna jednoduchá podmínka jako řádek stavitele; None = nejde (vnořená skupina)."""
    if not isinstance(part, dict):
        return None
    kind = next((k for k in KINDS if k in part), None)
    if kind is None:
        return None
    where = part.get("where") if isinstance(part.get("where"), dict) else {}
    code = str(part.get(kind) or "")
    wanted = part.get("in") if isinstance(part.get("in"), list) else []
    return {"kind": kind, "metric": code if kind in engine.METRIC_KINDS else "",
            "question": code if kind == "answer" else "",
            "variant": code if kind == "genotype" else "",
            "genotypes": ", ".join(str(g) for g in wanted) if kind == "genotype" else "",
            "op": str(part.get("op") or "<"),
            "value": _num_txt(part.get("value")), "side": str(where.get("side") or ""),
            "mode": str(where.get("mode") or ""), "speed": _num_txt(where.get("speed")),
            "segment": str(where.get("segment") or ""),
            "mdc": bool(part.get("require_mdc", True)),
            "against": "vychozi" if part.get("against") == "vychozi" else "minule"}


def rows_from_condition(condition) -> tuple[list[dict], str] | None:
    """Řádky stavitele a skupina (all / any); None, když je podmínka vnořená."""
    if not isinstance(condition, dict):
        return None
    group = "all" if "all" in condition else "any" if "any" in condition else ""
    parts = condition.get(group) if group else [condition]
    if not isinstance(parts, list):
        return None
    rows = [_row(p) for p in parts]
    if any(r is None for r in rows):
        return None
    return rows, group or "all"


def _genotype_part(i: int, row: dict, variants: dict | None, errors: list) -> dict:
    """Řádek „genotyp“ → {"genotype": rsID, "in": [genotypy]} (zápis RR, C/T → kanonický)."""
    rsid = (row.get("variant") or "").strip()
    raw = [g for g in re.split(r"[,;\s]+", row.get("genotypes") or "") if g]
    if not rsid:
        errors.append(f"Podmínka {i}: vyberte genovou variantu.")
    if not raw:
        errors.append(f"Podmínka {i}: napište genotypy, při kterých podmínka platí (např. TT).")
    variant = (variants or {}).get(rsid)
    if rsid and variants is not None and variant is None:
        errors.append(f"Podmínka {i}: varianta {rsid} v genetickém panelu není.")
    genotypes = []
    for text in raw:
        value = variant.canonical(text) if variant is not None else text.upper()
        if value is None:
            errors.append(f"Podmínka {i}: {variant.label} nemá genotyp „{text}“ – známé jsou "
                          f"{', '.join(variant.genotype_label(g) for g in variant.genotypes)}.")
        elif value not in genotypes:
            genotypes.append(value)
    return {"genotype": rsid, "in": genotypes}


def condition_from_rows(rows: list[dict], group: str,
                        variants: dict | None = None) -> tuple[dict, list[str]]:
    """
    Řádky stavitele → JSON podmínky; chyby zápisu čísel se hlásí po řádcích.
    ``variants`` = rsID → GeneVariant (řádek „genotyp“: varianta a genotypy z panelu).
    """
    parts, errors = [], []
    for i, row in enumerate(rows, start=1):
        kind = row["kind"] if row["kind"] in KINDS else "metric"
        if kind == "genotype":
            parts.append(_genotype_part(i, row, variants, errors))
            continue
        if kind == "readiness":
            metric = "*"
        elif kind == "answer":
            metric = row.get("question", "").strip()
            if not metric:
                errors.append(f"Podmínka {i}: vyberte otázku dotazníku.")
        else:
            metric = row["metric"].strip()
            if not metric:
                errors.append(f"Podmínka {i}: vyberte ukazatel.")
            elif metric == "*" and kind != "asymmetry":
                errors.append(f"Podmínka {i}: „všechny ukazatele“ jde jen u asymetrie stran.")
        part = {kind: metric, "op": row["op"] if row["op"] in OPERATORS else "<"}
        try:
            value = _num(row["value"])
        except ValueError:
            value = None
            errors.append(f"Podmínka {i}: práh musí být číslo.")
        if value is None and not any(e.startswith(f"Podmínka {i}: práh") for e in errors):
            errors.append(f"Podmínka {i}: doplňte práh.")
        part["value"] = value if value is not None else 0
        where = {}
        for key in ("side", "mode", "segment"):
            if row[key].strip():
                where[key] = row[key].strip()
        try:
            speed = _num(row["speed"])
        except ValueError:
            speed = None
            errors.append(f"Podmínka {i}: rychlost musí být číslo (°/s).")
        if speed is not None:
            where["speed"] = speed
        if where and kind in engine.METRIC_KINDS:
            part["where"] = where
        if kind == "change":
            part["require_mdc"] = bool(row["mdc"])
            if row.get("against") == "vychozi":
                part["against"] = "vychozi"
        parts.append(part)
    if not parts:
        errors.append("Přidejte aspoň jednu podmínku.")
        return {}, errors
    return (parts[0] if len(parts) == 1 else {group if group in ("all", "any") else "all": parts},
            errors)


def sentence_fits(rows: list[dict], json_mode: bool = False) -> bool:
    """Jde podmínka napsat jednoduchou větou? Jedna hodnota ukazatele bez strany a režimu."""
    if json_mode or len(rows) != 1:
        return False
    row = rows[0]
    return (row["kind"] == "metric" and row["metric"] not in ("", "*")
            and not any((row.get(k) or "").strip() for k in ("side", "mode", "speed", "segment")))


def _sentence_fields(data: dict) -> None:
    """Věta z prvního řádku stavitele (stejná podmínka, jen jinak napsaná)."""
    row = data["rows"][0] if data["rows"] else EMPTY_ROW
    # nové pravidlo (bez řádků) začíná větou; vnořená podmínka (JSON) zůstane ve staviteli
    fits = not data["json_mode"] and (sentence_fits(data["rows"]) or not data["rows"])
    data.update({"s_metric": row["metric"] if fits else "", "s_op": row["op"] if fits else "<",
                 "s_value": row["value"] if fits else "",
                 "mode": SENTENCE if fits else BUILDER})


def _form_data(rule, post=None) -> dict:
    if post is not None:
        data = {f: post.get(f, "").strip() for f in FIELDS}
        data.update({
            "activate": bool(post.get("zapnout_hned")),
            "reason": post.get("duvod_zmeny", "").strip()[:2000],
            "load_restriction": bool(post.get("load_restriction")),
            "group": post.get("group", "all"), "json_mode": bool(post.get("json_mode")),
            "condition_json": post.get("condition_json", "").strip(),
            "window": post.get("window_days", "").strip(),
            "rows": [], "new_articles": [],
            # bez pole podminka (starší formulář, skripty) platí stavitel
            "mode": SENTENCE if post.get("podminka") == SENTENCE else BUILDER,
            "s_metric": post.get("s_metric", "").strip(), "s_op": post.get("s_op", "<"),
            "s_value": post.get("s_value", "").strip(),
            "source": post.get("zdroj", ""),
            "experience": " ".join(post.get("zkusenost", "").split())[:500],
        })
        try:
            count = min(int(post.get("row_count") or 0), MAX_ROWS)
        except ValueError:
            count = 0
        for i in range(count):
            row = {f: post.get(f"r{i}_{f}", "").strip() for f in ROW_FIELDS}
            row["mdc"] = bool(post.get(f"r{i}_mdc"))
            if (row["metric"] or row["value"] or row["question"] or row["variant"]
                    or row["kind"] == "readiness"):
                data["rows"].append(row)
        try:
            count = min(int(post.get("nra_count") or 0), 10)
        except ValueError:
            count = 0
        for i in range(count):
            article = post.get(f"nra{i}_article", "").strip()
            if article:
                data["new_articles"].append({"article": article,
                                             "note": post.get(f"nra{i}_note", "").strip()[:500]})
        if data["mode"] == SENTENCE:          # věta = jeden řádek stavitele
            data.update({"group": "all", "json_mode": False, "rows": [{
                **EMPTY_ROW, "metric": data["s_metric"],
                "op": data["s_op"] if data["s_op"] in OPERATORS else "<",
                "value": data["s_value"]}]})
        return data
    if rule is None:
        data = {**dict.fromkeys(FIELDS, ""), "severity": Severity.MEDIUM, "activate": False,
                "reason": "", "load_restriction": True, "group": "all", "json_mode": False,
                "condition_json": "", "window": "", "rows": [], "new_articles": [],
                "source": SOURCE_ARTICLE, "experience": ""}
        _sentence_fields(data)
        return data
    parsed = rows_from_condition(rule.condition)
    data = {
        "name": rule.name, "code": rule.code, "sport": str(rule.applies_to_sport_id or ""),
        "severity": rule.severity, "finding_template": rule.finding_template,
        "recommendation_template": rule.recommendation_template, "activate": False,
        "reason": "",
        "load_restriction": bool((rule.contraindication or {}).get("load_restriction")),
        "group": parsed[1] if parsed else "all", "json_mode": parsed is None,
        "condition_json": json.dumps(rule.condition, ensure_ascii=False, indent=1),
        "window": str(rule.window_days) if rule.window_days else "",
        "rows": parsed[0] if parsed else [], "new_articles": [],
        "experience": rule.experience,
        "source": (SOURCE_EXPERIENCE if rule.experience and not rule.rule_articles.exists()
                   else SOURCE_ARTICLE),
    }
    _sentence_fields(data)
    return data


def default_finding(condition: dict, metrics: dict) -> str:
    """
    Text nálezu, když ho metodik nenapíše: „{metric} {value_txt} cm je pod hranicí
    {threshold_txt} cm.“ – jen u věty (jedna hodnota ukazatele), jinak prázdný.
    """
    metric = metrics.get(condition.get("metric")) if "metric" in condition else None
    op = condition.get("op")
    if metric is None or op not in FINDING_WORDS:
        return ""
    unit = f" {unit_text(metric)}" if unit_text(metric) else ""
    return f"{{metric}} {{value_txt}}{unit} {FINDING_WORDS[op]} {{threshold_txt}}{unit}."


def default_name(condition: dict, metrics: dict) -> str:
    """Název z podmínky: „Výška výskoku pod 30 cm“; složená podmínka slovy (zkrácená)."""
    metric = metrics.get(condition.get("metric")) if "metric" in condition else None
    if metric is not None and condition.get("op") in NAME_WORDS:
        unit = f" {unit_text(metric)}" if unit_text(metric) else ""
        return f"{metric.name} {NAME_WORDS[condition['op']]} {_cz(condition.get('value'))}{unit}"
    return describe(condition, metrics)[:200]


THRESHOLD_KINDS = {"asymetrie": "asymmetry", "zmena": "change"}


def from_threshold(article, index: int, metrics: dict) -> dict | None:
    """
    Pravidlo předvyplněné z hranice v podkladech článku (Pravidla a poznatky z článku):
    ukazatel (článek ho má mezi ukazateli – podle názvu, nebo jediný), operátor a hodnota,
    zdroj = článek s větou z článku, výchozí text nálezu (s významem hranice, když nemá
    čísla). Asymetrie a změna jdou do stavitele. None = taková hranice není.
    """
    items = (article.ai_podklady or {}).get("prahy") or []
    if not 0 <= index < len(items) or not isinstance(items[index], dict):
        return None
    item = items[index]
    linked = [m for m in article.metrics.all() if m.code in metrics]
    wanted = str(item.get("velicina") or "").casefold().strip()
    metric = (next((m for m in linked if m.name.casefold() == wanted), None)
              or next((m for m in linked if wanted and (wanted in m.name.casefold()
                                                        or m.name.casefold() in wanted)), None)
              or (linked[0] if len(linked) == 1 else None))
    op = item.get("operator") if item.get("operator") in OPERATORS else "<"
    kind = THRESHOLD_KINDS.get(item.get("druh"), "metric")
    row = {**EMPTY_ROW, "kind": kind, "metric": metric.code if metric else "", "op": op,
           "value": _num_txt(item.get("prah"))}
    quote = str(item.get("citace") or "").strip()
    finding = ""
    if kind == "metric" and metric is not None:
        finding = default_finding({"metric": metric.code, "op": op}, metrics)
        meaning = " ".join(str(item.get("vyznam") or "").split()).rstrip(".")
        if meaning and not re.search(r"\d", meaning):
            finding += f" {meaning[0].upper()}{meaning[1:]}."
    data = {"rows": [row], "group": "all", "json_mode": False, "finding_template": finding,
            "source": SOURCE_ARTICLE, "experience": "",
            "new_articles": [{"article": str(article.pk), "note": quote[:500]}],
            "reason": f"Hranice z článku: „{quote}“"[:2000] if quote else ""}
    fits = kind == "metric"
    data.update({"mode": SENTENCE if fits else BUILDER, "s_metric": row["metric"] if fits else "",
                 "s_op": op, "s_value": row["value"] if fits else ""})
    return data


def _free_code(user, code: str) -> str:
    """Kód odvozený z názvu, který ještě není: pod_30, pod_30_2, pod_30_3…"""
    if not Rule.objects.filter(_shared(user), code=code).exists():
        return code
    n = 2
    while Rule.objects.filter(_shared(user), code=f"{code[:60]}_{n}").exists():
        n += 1
    return f"{code[:60]}_{n}"


def _parse(data: dict, rule, metrics: dict, sports, user,
           variants: dict | None = None) -> tuple[dict, list[str]]:
    errors = []
    variants = panel_variants(user) if variants is None else variants
    sentence = data.get("mode") == SENTENCE
    if data["json_mode"]:
        try:
            condition = json.loads(data["condition_json"] or "{}")
        except ValueError as exc:
            condition, errors = {}, errors + [f"Podmínka není platný JSON: {exc}."]
    else:
        condition, row_errors = condition_from_rows(data["rows"], data["group"], variants)
        if sentence:                       # ve větě není „Podmínka 1“ – jen jedna
            row_errors = [SENTENCE_ERRORS.get(e, e) for e in row_errors]
        errors.extend(row_errors)
    if condition and not errors:
        try:
            validate_condition(condition, metrics=set(metrics), variants=variants)
        except RuleError as exc:
            errors.append(f"Podmínka: {exc}")
    condition_ok = bool(condition) and not errors

    # prázdný název (a kód) se vezme z podmínky: „Výška výskoku pod 30 cm“
    name = data["name"][:200]
    if len(name) < 3:
        if condition_ok:
            name = default_name(condition, metrics)[:200]
        elif not errors:
            errors.append("Doplňte název pravidla – tak se ukáže v přehledu.")
    if rule is None:
        typed = bool(data["code"])
        code = slugify((data["code"] or name).replace("/", " "))[:64].replace("-", "_")
        if not code:
            if name:
                errors.append("Kód pravidla nejde odvodit – napište ho (např. pomer_ir_er).")
        elif not typed:
            code = _free_code(user, code)
        elif Rule.objects.filter(_shared(user), code=code).exists():
            errors.append(f"Pravidlo s kódem „{code}“ už existuje – zvolte jiný kód.")
    else:
        code = rule.code
    sport = next((s for s in sports if str(s.pk) == data["sport"]), None)
    severity = data["severity"] if data["severity"] in Severity.values else Severity.MEDIUM
    # časové okno: poslední hodnota každého ukazatele za N dní (0 = jen testovací den)
    window = 0
    try:
        window = int(data.get("window") or 0)
    except ValueError:
        errors.append("Časové okno: napište celý počet dní (0 nebo prázdné = jen hodnoty "
                      "testovacího dne).")
    if not 0 <= window <= MAX_WINDOW:
        errors.append(f"Časové okno je 0 až {MAX_WINDOW} dní.")
        window = 0
    finding = data["finding_template"][:2000]
    recommendation = data["recommendation_template"][:2000]
    if not finding and condition_ok:          # nenapsaný nález: věta z podmínky
        finding = default_finding(condition, metrics)
    if not finding:
        errors.append("Doplňte text nálezu – věta, která se objeví ve zprávě.")
    if condition_ok:
        fields = engine.template_fields(condition)
        for label, template in (("Text nálezu", finding), ("Text doporučení", recommendation)):
            try:
                validate_template(template, fields)
            except RuleError as exc:
                errors.append(f"{label}: {exc}")
    values = {
        "name": name, "code": code, "applies_to_sport": sport, "severity": severity,
        "condition": condition,
        "contraindication": {"load_restriction": True} if data["load_restriction"] else {},
        "finding_template": finding, "recommendation_template": recommendation,
        "window_days": window,
    }
    # odkud hranice je: článek (zkušenost se smaže), nebo vlastní zkušenost jednou větou;
    # formulář bez volby zdroje (skripty) zkušenost nemění
    if data.get("source") == SOURCE_ARTICLE:
        values["experience"] = ""
    elif data.get("source") == SOURCE_EXPERIENCE:
        values["experience"] = data.get("experience", "")
        if not values["experience"]:
            errors.append("Napište jednou větou, z jaké zkušenosti hranice je – nebo vyberte "
                          "článek.")
    return values, errors


def _save_articles(rule, post, new_articles, links=None) -> None:
    """
    Zdroje aktuální verze. ``links`` = {pk vazby ve formuláři: vazba u aktuální
    verze} – po vzniku nové verze se vazby zkopírovaly a formulář zná staré pk.
    """
    links = links if links is not None else {link.pk: link for link in rule.rule_articles.all()}
    for form_pk, link in links.items():
        if post.get(f"ra{form_pk}_delete"):
            link.delete()
            continue
        note = post.get(f"ra{form_pk}_note", "").strip()[:500]
        if note != link.relevance_note:
            link.relevance_note = note
            link.save(update_fields=["relevance_note"])
    for item in new_articles:
        article = Article.objects.filter(pk=item["article"], status=Article.Status.APPROVED).first()
        if article is not None:
            RuleArticle.objects.get_or_create(rule=rule, article=article,
                                              defaults={"relevance_note": item["note"]})


def _back_article(request):
    """Článek, ze kterého uživatel přišel (?clanek=) – stránka pravidla nabídne cestu zpět."""
    raw = (request.GET.get("clanek") or request.POST.get("clanek") or "").strip()
    return Article.objects.filter(pk=raw).first() if raw.isdigit() else None


def _rule_url(rule, back_article, anchor="") -> str:
    url = reverse("rule_edit", args=[rule.pk])
    if back_article is not None:
        url += f"?clanek={back_article.pk}"
    return url + (f"#{anchor}" if anchor else "")


def _decide(request, rule):
    """Zapnout / vyřadit aktuální verzi – rozhodnutí s odůvodněním do historie."""
    action, reason = request.POST.get("akce"), request.POST.get("duvod", "")
    back_article = _back_article(request)
    try:
        if action == "zapnout":
            if rule.ai and rule.status == Rule.Status.PROPOSED and not reason.strip():
                raise versions.VersionError("Napište, proč návrh AI schvalujete – uloží se do "
                                            "historie pravidla.")
            versions.activate(rule, user=request.user, reason=reason)
            text = f"Pravidlo {rule.name} je platné – dává nálezy do zpráv."
        elif action == "odmitnout":
            versions.reject(rule, user=request.user, reason=reason)
            text = f"Návrh {rule.name} je odmítnutý – zůstává v historii."
        else:
            versions.retire(rule, user=request.user, reason=reason)
            text = f"Pravidlo {rule.name} je vyřazené – nálezy už nedává; historie zůstává."
    except versions.VersionError as exc:
        messages.error(request, str(exc))
        return redirect(_rule_url(rule, back_article))
    record(request, AuditLog.Action.UPDATE, rule, pravidlo=rule.code, verze=rule.version,
           stav=rule.status, duvod=rule.decision_reason)
    messages.success(request, text)
    return redirect(_rule_url(rule, back_article, "stav"))


@login_required
def rule_edit(request, pk=None):
    user = request.user
    if not setup.can_edit_sports(user):
        return _denied(request, "Pravidla zapisuje správce nebo metodik sportu.")
    rule = get_object_or_404(Rule.objects.filter(_shared(user)), pk=pk) if pk else None
    back_article = _back_article(request)
    if rule is not None and not rule.is_current:
        latest = versions.current(rule)
        messages.info(request, f"Verze {rule.version} je starší a nahrazená – otevírá se aktuální "
                               f"verze {latest.version}; starší najdete v historii.")
        return redirect(_rule_url(latest, back_article, "historie"))
    if rule is not None and not access.sport_allowed(user, rule.applies_to_sport_id):
        return _denied(request, "Tohle pravidlo upravuje správce nebo metodik jeho sportu – "
                                "váš rozsah ho nezahrnuje.")
    if rule is not None and request.method == "POST" and \
            request.POST.get("akce") in ("zapnout", "vyradit", "odmitnout"):
        return _decide(request, rule)
    metrics = {m.code: m for m in MetricDef.objects.filter(_shared(user)).order_by("family", "name")}
    sports = list(Sport.objects.for_user(user).order_by("name"))
    variants = panel_variants(user)
    if request.method == "POST":
        data = _form_data(None, request.POST)
        values, errors = _parse(data, rule, metrics, sports, user, variants)
        if not errors and not access.sport_allowed(
                user, values["applies_to_sport"].pk if values.get("applies_to_sport") else None):
            errors.append("Vyberte sport ze svého rozsahu – pravidlo napříč sporty zapisuje správce.")
        if not errors:
            created, bumped, links = rule is None, False, None
            try:
                if created:
                    rule = versions.create(user.organization, values, user=user,
                                           activate=data["activate"], reason=data["reason"])
                else:
                    rule, bumped, links = versions.change(rule, values, user=user,
                                                          reason=data["reason"])
            except versions.VersionError as exc:
                errors.append(str(exc))
        if not errors:
            new_articles = ([] if data.get("source") == SOURCE_EXPERIENCE
                            else data["new_articles"])
            _save_articles(rule, request.POST, new_articles, links)
            record(request, AuditLog.Action.CREATE if created else AuditLog.Action.UPDATE, rule,
                   pravidlo=rule.code, verze=rule.version, stav=rule.status, duvod=rule.reason)
            messages.success(request, f"Pravidlo {rule.name} je uložené"
                             + (f" jako verze {rule.version}; dosavadní verze zůstává v historii "
                                "i s nálezy, které vytvořila." if bumped else ".")
                             + ("" if rule.is_active else " Je vypnuté – nálezy dává až platné."))
            if souvislosti.uses_genetics(rule.condition) and souvislosti.missing_approvals(rule):
                messages.info(request, "Pravidlo čte genotyp: nálezy dá, až je platné a tuto verzi "
                                       "schválí garant každé dotčené genetické oblasti (Schválení "
                                       "garanty genetiky u pravidla).")
            status = rule_status(user)
            saved = next((r for r in status["rules"] if r.pk == rule.pk), None)
            for warning in (saved.warnings if saved else []):
                messages.warning(request, warning)
            if back_article is not None:        # přišel od článku – zůstane u pravidla s cestou zpět
                return redirect(_rule_url(rule, back_article, "stav"))
            return redirect(reverse("rules_settings") + f"#pravidlo-{rule.pk}")
        for error in errors:
            messages.error(request, error)
    else:
        data = _form_data(rule)
        threshold = request.GET.get("hranice", "")
        if rule is None and back_article is not None and threshold.isdigit():
            prefilled = from_threshold(back_article, int(threshold), metrics)
            if prefilled is not None:
                data.update(prefilled)
    if not data["rows"] and not data["json_mode"]:
        data["rows"] = [dict(EMPTY_ROW)]
    links = list(rule.rule_articles.select_related("article")) if rule else []
    history = list(versions.versions(rule)) if rule else []
    for version in history:
        version.condition_text = describe(version.condition, metrics)
    return render(request, "rules/form.html", {
        "rule": rule, "data": data, "links": links, "restricted": access.scope(user) is not None,
        "metrics": [m for m in metrics.values() if m.is_active], "sports": sports,
        "severities": Severity.choices, "kinds": KIND_LABELS, "operators": list(OPERATORS),
        "sides": Side.choices, "modes": MODES, "palette": palette(),
        "articles": article_choices(), "max_rows": MAX_ROWS,
        "questions": _question_choices(user),
        "variants": _variant_choices(variants),
        "findings": versions.has_findings(rule) if rule else False,
        "history": history,
        "condition_text": describe(rule.condition, metrics) if rule else "",
        "methodologies": souvislosti.methodologies(rule.condition) if rule else [],
        "genetics": genetics_state(rule, user) if rule else None,
        "empty_row": dict(EMPTY_ROW), "max_window": MAX_WINDOW,
        "back_article": back_article,
        "operator_words": list(OPERATOR_WORDS.items()), "finding_words": FINDING_WORDS,
        "sentence_ok": sentence_fits(data["rows"], data["json_mode"]),
        "more_open": bool(data["severity"] != Severity.MEDIUM or data["window"] not in ("", "0")
                          or not data["load_restriction"]
                          or (data["name"] and rule is None)),
    })


def _variant_choices(variants: dict) -> list[dict]:
    """Varianty panelu pro řádek „genotyp“: rsID, gen, oblast a známé genotypy (i jiný zápis)."""
    return [{"rsid": v.rsid, "label": f"{v.gene} ({v.rsid})", "domain": v.domain.name,
             "genotypes": ", ".join(v.genotype_label(g) for g in v.genotypes)}
            for v in sorted(variants.values(), key=lambda v: (v.domain.name, v.gene))]


def genetics_state(rule, user) -> dict | None:
    """
    Schválení garanty genetiky u pravidla s genotypem: dotčené oblasti a kdo je schválil,
    za které oblasti může schvalovat tento uživatel, nepřípustné výroky v textech.
    """
    if rule is None or not souvislosti.uses_genetics(rule.condition):
        return None
    approvals = {a.get("oblast"): a for a in (rule.genetics_approvals or [])}
    domains = []
    for domain in souvislosti.domains_for(rule):
        domains.append({"domain": domain, "approval": approvals.get(domain.code),
                        "guarantors": [g.get_full_name() or g.get_username()
                                       for g in domain.guarantors.all()]})
    mine = souvislosti.can_approve(rule, user) if rule.is_current else []
    return {"domains": domains, "mine": mine, "missing": souvislosti.missing_approvals(rule),
            "forbidden": souvislosti.forbidden_problems(rule),
            "own": souvislosti.own_approvals(rule, user),
            "ready": souvislosti.genetics_ready(rule)}


def _may_see_rule_genetics(user, rule) -> bool:
    """Stránku schválení vidí správce, kdo pravidla upravuje, a garant dotčené oblasti."""
    if access.manage(user) or setup.can_edit_sports(user):
        return True
    return any(d.guarantors.filter(pk=user.pk).exists() for d in souvislosti.domains_for(rule))


@login_required
def rule_genetics(request, pk):
    """
    Schválení pravidla s genotypem garantem genetické oblasti: co pravidlo spojuje, texty,
    zdroje, kontrola nepřípustných výroků. Garant schvaluje za své oblasti (jen aktuální
    verzi) a může schválení vzít zpět; nová verze pravidla schválení nemá.
    """
    user = request.user
    rule = get_object_or_404(Rule.objects.filter(_shared(user)), pk=pk)
    if not souvislosti.uses_genetics(rule.condition):
        messages.info(request, "Pravidlo genotyp nečte – schválení garantem nepotřebuje.")
        return (redirect("rule_edit", pk=pk) if setup.can_edit_sports(user)
                else redirect("genetics_home"))
    if not _may_see_rule_genetics(user, rule):
        return _denied(request, "Schválení pravidla s genotypem vidí správce, metodik pravidel "
                                "a garant dotčené genetické oblasti.")
    if request.method == "POST":
        action = request.POST.get("akce")
        try:
            if action == "schvalit":
                done = souvislosti.approve(rule, user)
                record(request, AuditLog.Action.UPDATE, rule, pravidlo=rule.code,
                       verze=rule.version, schvaleni_genetiky=", ".join(d.name for d in done))
                messages.success(request, "Schváleno za " + ", ".join(d.name for d in done)
                                 + (". Pravidlo dává nálezy, je-li platné." if
                                    souvislosti.genetics_ready(rule) else
                                    ". Čeká ještě na garanty dalších oblastí."))
            elif action == "zrusit":
                removed = souvislosti.withdraw_approval(rule, user)
                if removed:
                    record(request, AuditLog.Action.UPDATE, rule, pravidlo=rule.code,
                           verze=rule.version, schvaleni_genetiky_zruseno=removed)
                    messages.info(request, "Schválení je zrušené – pravidlo nálezy nedává, dokud "
                                           "ho garant znovu neschválí.")
            else:
                messages.error(request, "Neznámá akce.")
        except souvislosti.ApprovalError as exc:
            messages.error(request, str(exc))
        return redirect("rule_genetics", pk=rule.pk)
    metrics = {m.code: m for m in MetricDef.objects.filter(_shared(user))}
    return render(request, "rules/genetics.html", {
        "rule": rule, "genetics": genetics_state(rule, user),
        "condition_text": describe(rule.condition, metrics),
        "methodologies": souvislosti.methodologies(rule.condition),
        "links": list(rule.rule_articles.select_related("article")),
        "may_edit": setup.can_edit_sports(user) and access.sport_allowed(
            user, rule.applies_to_sport_id),
    })


@login_required
@require_POST
def rule_delete(request, pk):
    if not setup.can_edit_sports(request.user):
        return _denied(request, "Pravidla maže správce nebo metodik sportu.")
    rule = get_object_or_404(Rule.objects.filter(_shared(request.user)), pk=pk)
    if not access.sport_allowed(request.user, rule.applies_to_sport_id):
        return _denied(request, "Tohle pravidlo maže správce nebo metodik jeho sportu.")
    label = rule.name
    from apps.core import entrance

    if entrance.is_outer():
        messages.error(request, f"Smazat pravidlo {entrance.LAB_ONLY_DELETE} "
                                "Vyřadit ho můžete i odsud.")
        return redirect("rule_edit", pk=pk)
    if versions.has_findings(rule):
        messages.error(request, "Pravidlo má nálezy ve zprávách, proto nejde smazat. Vyřaďte "
                                "ho – nálezy i historie zůstanou dohledatelné.")
        return redirect("rule_edit", pk=pk)
    record(request, AuditLog.Action.DELETE, rule, pravidlo=rule.code,
           verzi=versions.versions(rule).count())
    count = versions.delete(rule)
    messages.info(request, f"Pravidlo {label} je smazané" + (f" se všemi {count} verzemi."
                                                            if count > 1 else "."))
    return redirect("rules_settings")


def _question_choices(user) -> list[dict]:
    """Otázky dotazníků s číselnou odpovědí (škála, číslo, ano/ne) pro podmínku „odpověď“."""
    from apps.catalog.models import Question

    out = []
    for q in (Question.objects.filter(questionnaire__in=_questionnaires(user),
                                      kind__in=[Question.Kind.SCALE, Question.Kind.NUMBER,
                                                Question.Kind.YESNO])
              .select_related("questionnaire").order_by("questionnaire__name", "order")):
        out.append({"code": f"{q.questionnaire.code}.{q.code}", "text": q.text,
                    "questionnaire": q.questionnaire.name,
                    "hint": q.signal_text() or (f"{q.scale_min}–{q.scale_max}"
                                                if q.kind == Question.Kind.SCALE else q.unit)})
    return out


def _questionnaires(user):
    from apps.catalog.models import Questionnaire

    return Questionnaire.objects.filter(_shared(user), is_active=True)


# --- zkouška na datech -------------------------------------------------------------------------

SESSIONS = 20


def _qualifiers(entry) -> str:
    bits = []
    if entry["side"] and entry["side"] != Side.BILATERAL:
        bits.append(dict(Side.choices).get(entry["side"], entry["side"]).lower())
    if entry["mode"]:
        bits.append(dict(Mode.choices).get(entry["mode"], entry["mode"]).lower())
    if entry["speed"] is not None:
        bits.append(f"{_cz(entry['speed'])} °/s")
    if entry["segment"]:
        bits.append(entry["segment"])
    return f" ({', '.join(bits)})" if bits else ""


def _genotype_reason(rule, context) -> str:
    """Proč nesedí část „genotyp“ (jen pro účet s přístupem ke genetice); prázdné = sedí."""
    from .steps import variant_label

    genotypes = context["genotypes"]
    if not genotypes:
        return ("sportovec nemá platný souhlas s genetikou a vydanou genetickou zprávu – "
                "genotyp se nečte")
    for part in souvislosti.parts(rule.condition):
        code = part.get("genotype")
        if not code:
            continue
        row = genotypes.get(code)
        if row is None:
            return (f"genotyp {variant_label(code)} ve vydané genetické zprávě není (varianta bez "
                    "schválené karty nebo bez výsledku)")
        if row["genotyp"] not in (part.get("in") or []):
            return (f"genotyp {variant_label(code)} je {row.get('genotyp_txt') or row['genotyp']}, "
                    f"podmínka chce {' nebo '.join(part.get('in') or [])}")
    return ""


def why_not(rule, session, metrics: dict) -> str:
    """Proč pravidlo ten den nesedlo: neměřilo se, chybí minulé měření či norma, nebo hodnoty."""
    from apps.analytics.services import find_norm

    if rule.applies_to_sport_id and rule.applies_to_sport_id != session.subject.sport_id:
        return f"pravidlo platí jen pro sport {rule.applies_to_sport.name}"
    context = engine.build_context(session, window_days=getattr(rule, "window_days", 0) or 0)
    codes, kinds = metric_codes(rule.condition), kinds_in(rule.condition)
    if "genotype" in kinds and (reason := _genotype_reason(rule, context)):
        return reason
    if "readiness" in kinds:
        state = context["readiness"]
        if state is None:
            return ("ten den není co posoudit: žádná odpověď s prahem signálu ani klíčový "
                    "ukazatel s MDC a s čím srovnat")
        if kinds == ["readiness"]:
            return (f"semafor ten den: {state['count']} z {state['evaluated']} signálů "
                    f"({state['color']}) – podmínka nesedí")
    if "answer" in kinds and not context["answers"]:
        return "ten den nikdo nevyplnil dotazník"
    if kinds == ["answer"]:
        shown = "; ".join(f"{a.question.text} – {a.display()}" for a in context["answers"]
                          if a.question.has_signal or a.value is not None)
        return "odpověď podmínku nesplnila" + (f": {shown}" if shown else "")
    if ("change" in kinds and _against_baseline(rule.condition)
            and not context["baseline"]):
        return ("sportovec nemá výchozí měření starší než tento den – změna proti němu "
                "se nepočítá")
    measured = {}
    window = getattr(rule, "window_days", 0) or 0
    for key, entry in context["values"].items():
        if entry["metric"].code in codes:
            measured.setdefault(entry["metric"].code, []).append((key, entry))
    if "asymmetry" in kinds and not context["asymmetries"]:
        return "ten den nebyl žádný ukazatel měřený na obou stranách, asymetrie se nepočítá"
    if missing := [metrics[c].name if c in metrics else c for c in codes if c not in measured]:
        if window:
            return f"za posledních {window} dní se neměřil ukazatel " + ", ".join(missing)
        return "ten den se neměřil ukazatel " + ", ".join(missing)
    values = []
    for entries in measured.values():
        for _key, entry in entries:
            metric = entry["metric"]
            unit = unit_text(metric)
            day = entry.get("date")
            values.append(f"{metric.name} {_cz(round(entry['value'], metric.decimals))}"
                          f"{' ' + unit if unit else ''}{_qualifiers(entry)}"
                          + (f" ({day:%d. %m. %Y})" if window and day else ""))
    if "change" in kinds and not any(key in context["previous"]
                                     for entries in measured.values() for key, _ in entries):
        return "bez dřívějšího měření téhož ukazatele se změna nepočítá; naměřeno: " + "; ".join(values)
    if "z" in kinds and not any(
            find_norm(entry["metric"], session.subject, side=entry["side"], mode=entry["mode"],
                      speed=entry["speed"], protocol=entry.get("protocol"), day=session.date,
                      norms=context["norms"], need="sd") is not None
            for entries in measured.values() for _, entry in entries):
        return "na sportovce nesedí žádná norma ukazatele; naměřeno: " + "; ".join(values)
    return "hodnoty podmínku nesplnily: " + "; ".join(values)


def _against_baseline(condition) -> bool:
    """Srovnává některá část podmínky s výchozím měřením?"""
    if not isinstance(condition, dict):
        return False
    for group in ("all", "any"):
        if isinstance(condition.get(group), list):
            return any(_against_baseline(p) for p in condition[group])
    return condition.get("against") == "vychozi"


@login_required
def rule_test(request, pk=None):
    from apps.genetics.services import may_view_genotypes

    user = request.user
    if not setup.can_edit_sports(user):
        return _denied(request, "Zkoušku pravidel spouští správce nebo metodik sportu.")
    status = rule_status(user)
    # pravidlo s genotypem zkouší jen účet s přístupem ke genetice – i „sedí“ by genotyp prozradilo
    sees_genetics = may_view_genotypes(user)
    rule, skipped = None, []
    if pk:
        rule = next((r for r in status["rules"] if r.pk == int(pk)), None)
        if rule is None:
            return _denied(request, "Takové pravidlo tu není.")
        rules = [] if rule.errors else [rule]
    else:
        rules = [r for r in status["active"] if not r.errors]
    if not sees_genetics:
        skipped = [r for r in rules if r.genetic]
        rules = [r for r in rules if not r.genetic]
    metrics = {m.code: m for m in MetricDef.objects.filter(_shared(user))}
    sessions = list(TestSession.objects.for_user(user).select_related("subject", "subject__sport")
                    .order_by("-date", "-pk")[:SESSIONS])
    rows, hits = [], 0
    if rule is not None and rule.errors:
        messages.error(request, "Pravidlo má špatný zápis, zkouška neproběhne: "
                       + " ".join(rule.errors))
    elif rule is not None and not rules:
        pass                                  # pravidlo s genotypem bez přístupu ke genetice
    else:
        for session in sessions:
            findings = engine.evaluate_session(session, rules=rules, persist=False)
            for finding in findings:          # co se sešlo – s datem každé hodnoty
                finding.parts = [p for p in (finding.values or {}).get("_casti") or []
                                 if isinstance(p, dict)]
                finding.cross = bool((finding.values or {}).get("_souvislost"))
            hits += bool(findings)
            rows.append({"session": session, "subject": session.subject.display_for(user),
                         "findings": findings,
                         "why": why_not(rule, session, metrics) if rule and not findings else ""})
    return render(request, "rules/test.html", {
        "rule": rule, "rules": rules, "rows": rows, "hits": hits, "limit": SESSIONS,
        "sessions": len(sessions), "skipped": skipped,
    })
