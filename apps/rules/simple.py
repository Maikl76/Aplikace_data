"""
Upozornění jednou větou (docs/metodika.md, docs/pravidla.md).

„Když je výška výskoku [menší než] [30] cm, napiš upozornění a doporuč …“ – pravidlo
s jednou podmínkou na jednom ukazateli. Stejně se skládá na stránce výsledku (otázka Kdy má
zpráva upozornit), u hranice nalezené v článku i v jednoduchém formuláři pravidla. Složitější
podmínky (víc ukazatelů, strana, režim, dotazník, genotyp) má formulář pravidla.

Vedle hranice s číslem jde zvolit **horší než běžné rozmezí**: pravidlo sedne, když je hodnota
v horší čtvrtině srovnávací skupiny (stejná hranice jako věta „pod běžným rozmezím“ ve
zprávě). Opírá se o normu s průměrem a SD – hodnoty z článku, nebo vlastní hodnoty laboratoře.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db.models import Q
from django.utils.text import slugify

from apps.catalog.models import Direction

from . import souvislosti, versions
from .models import Rule, RuleArticle

WORSE = "horsi"                           # „horší než běžné rozmezí“
QUARTER = 0.6745                          # 25. a 75. percentil = ± 0,6745 SD
METRIC, ASYMMETRY, CHANGE = "metric", "asymmetry", "change"

# operátor ve větě „Když je … [menší než] …“, v textu nálezu a v názvu pravidla
OPERATOR_WORDS = {"<": "je menší než", "<=": "je nejvýš", ">": "je větší než",
                  ">=": "je aspoň", "==": "je rovno", "!=": "není rovno"}
FINDING_WORDS = {"<": "je pod hranicí", "<=": "je na hranici nebo pod ní",
                 ">": "je nad hranicí", ">=": "je na hranici nebo nad ní",
                 "==": "je rovno hranici", "!=": "se liší od hranice"}
NAME_WORDS = {"<": "pod", "<=": "nejvýš", ">": "nad", ">=": "aspoň", "==": "rovno",
              "!=": "jiné než"}
KINDS = (METRIC, ASYMMETRY, CHANGE)


@dataclass
class Sentence:
    """Obsah věty: porovnání, hranice, co doporučit a co překročení znamená."""

    op: str
    value: float | None = None            # u „horší než běžné rozmezí“ se nezadává
    kind: str = METRIC
    recommendation: str = ""
    meaning: str = ""                     # „častější zranění nohou“ – význam hranice z článku


def _unit(metric) -> str:
    from .steps import unit_text

    text = unit_text(metric)
    return f" {text}" if text else ""


def _cz(value) -> str:
    return f"{value:g}".replace(".", ",")


def _upper(text: str) -> str:
    return text[:1].upper() + text[1:]


# --- podmínka a texty ------------------------------------------------------------------------------

def condition_of(metric, sentence: Sentence) -> dict:
    if sentence.op == WORSE:
        above = metric.direction == Direction.LOWER
        return {"z": metric.code, "op": ">" if above else "<",
                "value": QUARTER if above else -QUARTER}
    value = sentence.value
    value = int(value) if float(value).is_integer() else value
    out = {sentence.kind: metric.code, "op": sentence.op, "value": value}
    if sentence.kind == CHANGE:
        out["require_mdc"] = True
    return out


def read(rule, metric=None) -> Sentence | None:
    """Pravidlo jako jedna věta; None = složitější podmínka (upraví ji formulář pravidla)."""
    condition = rule.condition if isinstance(rule.condition, dict) else {}
    parts = souvislosti.parts(condition)
    if len(parts) != 1 or "all" in condition or "any" in condition or condition.get("where"):
        return None
    if metric is not None and metric.code not in (condition.get(k) for k in (*KINDS, "z")):
        return None
    op, value = condition.get("op"), condition.get("value")
    text = rule.recommendation_template
    if "z" in condition:
        if abs(abs(value or 0) - QUARTER) > 1e-6 or op not in ("<", ">"):
            return None
        return Sentence(WORSE, None, METRIC, text)
    kind = next((k for k in KINDS if k in condition), None)
    if kind is None or op not in OPERATOR_WORDS or condition[kind] == "*":
        return None
    return Sentence(op, value, kind, text)


def default_finding(condition: dict, metrics: dict) -> str:
    """
    Text nálezu, když ho metodik nenapíše: „{metric} {value_txt} cm je pod hranicí
    {threshold_txt} cm.“ – jen u jedné podmínky na hodnotu ukazatele, jinak prázdný.
    """
    metric = metrics.get(condition.get("metric")) if "metric" in condition else None
    op = condition.get("op")
    if metric is None or op not in FINDING_WORDS:
        return ""
    unit = _unit(metric)
    return f"{{metric}} {{value_txt}}{unit} {FINDING_WORDS[op]} {{threshold_txt}}{unit}."


def default_name(condition: dict, metrics: dict) -> str:
    """Název z podmínky: „Výška výskoku pod 30 cm“; složená podmínka slovy (zkrácená)."""
    from .steps import describe

    metric = metrics.get(condition.get("metric")) if "metric" in condition else None
    if metric is not None and condition.get("op") in NAME_WORDS:
        return (f"{metric.name} {NAME_WORDS[condition['op']]} {_cz(condition.get('value'))}"
                f"{_unit(metric)}")
    return describe(condition, metrics)[:200]


def finding_text(metric, sentence: Sentence) -> str:
    """Text nálezu (šablona) k větě – s významem hranice z článku, když nemá čísla."""
    unit = _unit(metric)
    if sentence.op == WORSE:
        where = ("horší než běžné rozmezí" if metric.direction == Direction.LOWER
                 else "pod běžným rozmezím")
        return f"{{metric}} {{value_txt}}{unit} je {where}."
    if sentence.kind == ASYMMETRY:
        text = ("Rozdíl stran u ukazatele {metric} je {index_txt} %, silnější je {silnejsi} "
                "strana (hranice {threshold_txt} %).")
    elif sentence.kind == CHANGE:
        text = f"{{metric}} se proti {{proti}} měření změnila o {{delta_txt}}{unit}."
    else:
        text = default_finding({METRIC: metric.code, "op": sentence.op}, {metric.code: metric})
    meaning = " ".join(sentence.meaning.split()).rstrip(".")
    if meaning and not any(c.isdigit() or c in "{}" for c in meaning):
        text += f" {_upper(meaning)}."
    return text


def name_of(metric, sentence: Sentence) -> str:
    if sentence.op == WORSE:
        return f"{metric.name} horší než běžné rozmezí"[:200]
    if sentence.kind == ASYMMETRY:
        return f"{metric.name} – rozdíl stran {NAME_WORDS[sentence.op]} {_cz(sentence.value)} %"[:200]
    if sentence.kind == CHANGE:
        return (f"{metric.name} – změna {NAME_WORDS[sentence.op]} {_cz(sentence.value)}"
                f"{_unit(metric)}")[:200]
    return default_name(condition_of(metric, sentence), {metric.code: metric})[:200]


def words(metric, sentence: Sentence) -> str:
    """„je menší než 30 cm“ – podmínka slovy pro seznam upozornění u výsledku."""
    if sentence.op == WORSE:
        return "je horší než běžné rozmezí"
    if sentence.kind == CHANGE and (text := _change_words(metric, sentence)):
        return text
    sign = " %" if sentence.kind == ASYMMETRY else _unit(metric)
    what = {ASYMMETRY: "má rozdíl stran, který ", CHANGE: "se změní a změna "}.get(sentence.kind, "")
    return f"{what}{OPERATOR_WORDS[sentence.op]} {_cz(sentence.value)}{sign}"


def _change_words(metric, sentence: Sentence) -> str:
    """„klesne o víc než chyba měření“, „stoupne o víc než 2 cm“; jiný zápis prázdný."""
    down = sentence.op in ("<", "<=") and sentence.value <= 0
    if not down and not (sentence.op in (">", ">=") and sentence.value >= 0):
        return ""
    size = ("chyba měření" if sentence.value == 0
            else f"{_cz(abs(sentence.value))}{_unit(metric)}")
    return f"{'klesne' if down else 'stoupne'} o víc než {size}"


def on_worse_side(metric, sentence: Sentence) -> bool:
    """
    Upozorňuje věta na horší výsledek? (Tam patří doporučení, co trénovat – ne k rozdílu stran
    ani k hranici, nad kterou je výsledek naopak dobrý.)
    """
    if sentence.op == WORSE:
        return True
    if sentence.kind == ASYMMETRY:
        return False
    if metric.direction == Direction.HIGHER:
        return sentence.op in ("<", "<=")
    if metric.direction == Direction.LOWER:
        return sentence.op in (">", ">=")
    return True


def problem_with(text: str) -> str:
    """Doporučení je obyčejná věta – složené závorky patří jen do šablon ve formuláři pravidla."""
    return "Doporučení napište bez složených závorek." if any(c in text for c in "{}") else ""


# --- zápis -------------------------------------------------------------------------------------------

def _shared(organization) -> Q:
    return Q(organization__isnull=True) | Q(organization=organization)


def free_code(organization, name: str) -> str:
    """Kód odvozený z názvu, který na pracovišti ještě není: pod_30, pod_30_2, pod_30_3…"""
    code = slugify(name.replace("/", " "))[:64].replace("-", "_") or "pravidlo"
    if not Rule.objects.filter(_shared(organization), code=code).exists():
        return code
    n = 2
    while Rule.objects.filter(_shared(organization), code=f"{code[:60]}_{n}").exists():
        n += 1
    return f"{code[:60]}_{n}"


def create(user, metric, sentence: Sentence, *, article=None, quote: str = "",
           experience: str = "", activate: bool = True, reason: str = "", sport=None) -> Rule:
    """Nové pravidlo z věty; zdrojem je článek s větou, nebo zkušenost laboratoře."""
    name = name_of(metric, sentence)
    values = {"name": name, "code": free_code(user.organization, name),
              "applies_to_sport": sport, "condition": condition_of(metric, sentence),
              "contraindication": {"load_restriction": True},
              "finding_template": finding_text(metric, sentence),
              "recommendation_template": sentence.recommendation.strip()[:2000],
              "experience": "" if article is not None else experience[:500]}
    rule = versions.create(user.organization, values, user=user, activate=activate,
                           reason=reason)
    if article is not None:
        RuleArticle.objects.get_or_create(rule=rule, article=article,
                                          defaults={"relevance_note": quote[:500]})
    return rule


def change(rule, user, metric, sentence: Sentence, *, reason: str, experience=None) -> Rule:
    """
    Upraví pravidlo z věty (nová verze, dosavadní zůstane v historii). Vlastní text nálezu
    zůstane; výchozí se napíše znovu podle nové hranice.
    """
    before = read(rule, metric)
    values = {"condition": condition_of(metric, sentence),
              "recommendation_template": sentence.recommendation.strip()[:2000]}
    if before is not None and rule.finding_template.startswith(finding_text(metric, before)):
        rest = rule.finding_template[len(finding_text(metric, before)):]
        values["finding_template"] = finding_text(metric, sentence) + rest
    if before is not None and rule.name == name_of(metric, before):
        values["name"] = name_of(metric, sentence)
    if experience is not None:
        values["experience"] = experience[:500]
    return versions.change(rule, values, user=user, reason=reason)[0]


def add_recommendation(rule, user, text: str, *, reason: str, article=None,
                       quote: str = "") -> Rule:
    """Přidá větu na konec doporučení pravidla (když tam ještě není)."""
    text = text.strip()
    if text and text not in rule.recommendation_template:
        joined = " ".join(filter(None, [rule.recommendation_template.strip(), text]))
        rule = versions.change(rule, {"recommendation_template": joined[:2000]}, user=user,
                               reason=reason)[0]
    if article is not None:
        RuleArticle.objects.get_or_create(rule=rule, article=article,
                                          defaults={"relevance_note": quote[:500]})
    return rule


def remove_recommendation(rule, user, text: str, *, reason: str) -> Rule:
    """Větu z doporučení zase odebere (Vrátit u nálezu z článku)."""
    if text and text in rule.recommendation_template:
        rest = " ".join(rule.recommendation_template.replace(text, " ").split())
        rule = versions.change(rule, {"recommendation_template": rest}, user=user,
                               reason=reason)[0]
    return rule


def concerns(rule, metric) -> bool:
    """Pracuje pravidlo s ukazatelem (i jen jednou ze svých podmínek)?"""
    return any(leaf.get(k) == metric.code for leaf in souvislosti.parts(rule.condition)
               for k in (*KINDS, "z"))


def about(metric, organization, *, statuses=(Rule.Status.ACTIVE, Rule.Status.PROPOSED)) -> list[Rule]:
    """
    Pravidla, která s ukazatelem pracují (i spolu s jiným) – platná první. ``rule.sentence`` je
    věta (Sentence), nebo None u složitější podmínky.
    """
    out = []
    for rule in (Rule.objects.filter(_shared(organization), status__in=statuses)
                 .select_related("applies_to_sport").prefetch_related("rule_articles__article")
                 .order_by("pk")):
        if concerns(rule, metric):
            rule.sentence = read(rule, metric)
            out.append(rule)
    out.sort(key=lambda r: (not r.is_active, r.applies_to_sport_id is not None))
    return out
