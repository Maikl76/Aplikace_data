"""
Vyhodnocování pravidel.

První vrstva doporučení: deterministická, auditovatelná, a jediné místo,
kde ve zprávě vznikají čísla. Jazykový model smí výsledek převyprávět,
ale nesmí k němu nic přidat.

Podmínka je JSON, ne Python – pravidlo musí být čitelné a zkontrolovatelné
i pro toho, kdo nekóduje, a musí jít změnit v administraci bez nasazení.

Podporované tvary podmínky
--------------------------
    {"metric": "ir_er_ratio", "op": "<", "value": 1.0, "where": {"speed": 210}}
    („where“ – strana, režim, rychlost, segment – zúží každý druh podmínky)
    {"asymmetry": "*", "op": ">", "value": 10}          # |rozdíl L-P| v %
    {"asymmetry": "grip_strength", "op": ">", "value": 10}
    {"change": "cmj_height", "op": "<", "value": 0, "require_mdc": true}
    {"change": "imtp_peak_force", "op": "<", "value": 0, "against": "vychozi"}
    („against“: „minule“ = proti minulému měření (výchozí), „vychozi“ = proti
    výchozímu měření klienta – bez něj podmínka nesedí)
    {"z": "vo2max", "op": "<", "value": -1.0}           # z-skóre proti normě
    {"answer": "ranni.spanek_h", "op": "<", "value": 6}  # odpověď v dotazníku dne
    („dotaznik.otazka“, nebo jen kód otázky – pak v kterémkoli dotazníku dne)
    {"readiness": "*", "op": ">=", "value": 4}           # počet signálů semaforu
    {"genotype": "rs1815739", "in": ["TT"]}               # genotyp z vydané genetické zprávy
    („genotyp“ jen s platným souhlasem s genetikou a z vydané genetické zprávy; pravidlo
    s genotypem dává nálezy, až ho schválí garanti dotčených oblastí – rules.souvislosti)
    {"all": [...]}  {"any": [...]}

Časové okno (Rule.window_days): 0 = hodnoty testovacího dne; N = poslední hodnota každého
ukazatele za N dní do testovacího dne (souvislosti mezi metodikami měřenými v různé dny).
Každá shoda nese „_casti“ – co se sešlo (metodika, test, ukazatel, hodnota, datum) – a příznaky
„_souvislost“ (podmínka spojuje víc metodik) a „_genetika“ (podmínka čte genotyp).

Kontraindikace (pravidlo se potlačí, pokud platí)
-------------------------------------------------
    {"load_restriction": true}     # platné omezení zátěže od lékaře
"""

import json
import logging
import operator
import string

from apps.analytics import queries
from apps.analytics.services import NEED_SD, NormIndex, find_norm
from apps.external.models import ExternalExam
from apps.measurements.models import real_side

from .models import Finding, Severity

logger = logging.getLogger(__name__)

OPERATORS = {
    "<": operator.lt, "<=": operator.le,
    ">": operator.gt, ">=": operator.ge,
    "==": operator.eq, "!=": operator.ne,
}


class RuleError(Exception):
    """Pravidlo je zapsané špatně. Hlásí se, nezamlčuje."""


# --- kontrola tvaru pravidla při ukládání -----------------------------------
#
# Špatně zapsané pravidlo dřív prošlo uložením a při vyhodnocení se buď
# tiše přeskočilo, nebo – hůř – sedělo na víc, než mělo: {"speed": 210}
# mimo "where" se ignorovalo a pravidlo pro 210 °/s našlo nález při každé
# rychlosti. Tady se tvar zkontroluje dřív, než se pravidlo uloží.

KINDS = ("metric", "asymmetry", "change", "z", "answer", "readiness", "genotype")
METRIC_KINDS = ("metric", "asymmetry", "change", "z")
WHERE_KEYS = ("side", "mode", "speed", "segment")
AGAINST = ("minule", "vychozi")

_BASE_FIELDS = {"metric", "metric_code", "unit", "value", "side", "mode", "speed", "segment",
                "mdc", "threshold", "value_txt", "threshold_txt", "mdc_txt", "speed_txt"}
TEMPLATE_FIELDS = {
    "metric": _BASE_FIELDS,
    "change": _BASE_FIELDS | {"delta", "predchozi", "delta_txt", "proti", "srovnani_datum",
                              "delta_pct_txt"},
    "z": _BASE_FIELDS | {"z", "norma", "citace"},
    "answer": {"otazka", "odpoved", "dotaznik", "unit", "value", "value_txt", "threshold",
               "threshold_txt"},
    "readiness": {"pocet", "signaly", "barva", "proti", "value", "value_txt", "threshold",
                  "threshold_txt"},
    "genotype": {"gen", "rsid", "genotyp", "genotyp_txt", "varianta"},
    "asymmetry": {"metric", "unit", "left", "right", "index_pct", "threshold", "silnejsi",
                  "mode", "speed", "segment", "side", "value", "value_txt", "index_txt",
                  "speed_txt", "threshold_txt", "left_txt", "right_txt"},
}


def validate_condition(condition, *, metrics=None, variants=None, genotype: bool = True) -> None:
    """
    Zkontroluje tvar podmínky. Chybu hlásí česky a s nápovědou, jak to má být.

    ``metrics`` = množina kódů ukazatelů, které existují; když je dána,
    odhalí i překlep v kódu (pravidlo s překlepem by jinak nikdy nesedělo).
    ``variants`` = {rsID: GeneVariant}; když je dáno, ověří variantu i genotypy.
    ``genotype=False`` – podmínka genotyp nečte (scénář genové karty: karta sama
    je výklad genotypu).
    """
    _validate(condition, metrics=metrics, variants=variants)
    _check_genotype_layout(condition, allowed=genotype)


def _check_genotype_layout(condition, *, allowed: bool = True) -> None:
    """
    Genotyp jen jako jedna z podmínek, které musí platit všechny („all“), vedle aspoň
    jedné podmínky z měření, dotazníku nebo semaforu. Sám, nebo ve skupině „any“, by
    pravidlo vydalo nález jen kvůli genotypu – výklad genotypu patří do genové karty.
    """
    found = {"genotype": False, "other": False}

    def walk(node, in_any: bool) -> None:
        if not isinstance(node, dict):
            return
        for group in ("all", "any"):
            if isinstance(node.get(group), list):
                for part in node[group]:
                    walk(part, in_any or group == "any")
                return
        if "genotype" in node:
            if not allowed:
                raise RuleError("Tady podmínka genotyp číst nesmí – scénář genové karty se "
                                "váže na genotyp karty sám.")
            if in_any:
                raise RuleError("Genotyp nesmí být ve skupině „any“ (stačí jedna podmínka) – "
                                "pravidlo by pak mohlo platit jen kvůli genotypu. Dejte ho do "
                                "„all“ vedle podmínky z měření nebo dotazníku.")
            found["genotype"] = True
        elif any(k in node for k in KINDS):
            found["other"] = True

    walk(condition, False)
    if found["genotype"] and not found["other"]:
        raise RuleError("Genotyp nesmí v pravidle stát sám: přidejte do „all“ aspoň jednu "
                        "podmínku z měření, dotazníku nebo semaforu. Výklad samotného "
                        "genotypu patří do genové karty a genetické zprávy.")


def _validate(condition, *, metrics=None, variants=None) -> None:
    if not isinstance(condition, dict) or not condition:
        raise RuleError('Podmínka musí být neprázdný objekt JSON, např. '
                        '{"metric": "ir_er_ratio", "op": "<", "value": 1.0}.')
    for group in ("all", "any"):
        if group in condition:
            if extra := sorted(set(condition) - {group}):
                raise RuleError(f"U „{group}“ nesmí být další klíče ({', '.join(extra)}).")
            parts = condition[group]
            if not isinstance(parts, list) or not parts:
                raise RuleError(f"„{group}“ musí být neprázdný seznam podmínek.")
            for part in parts:
                _validate(part, metrics=metrics, variants=variants)
            return

    kinds = [k for k in KINDS if k in condition]
    if len(kinds) != 1:
        raise RuleError("Podmínka musí mít právě jeden z klíčů "
                        f"{', '.join(KINDS)}, all, any (má: {', '.join(kinds) or 'žádný'}).")
    kind = kinds[0]
    code = condition[kind]
    if kind == "genotype":
        _validate_genotype(condition, variants)
        return
    if kind == "readiness":
        if code != "*":
            raise RuleError('U semaforu připravenosti je „readiness“ vždy „*“: '
                            '{"readiness": "*", "op": ">=", "value": 4}.')
    elif kind == "answer":
        if not isinstance(code, str) or not code or code.count(".") > 1:
            raise RuleError("„answer“ musí být kód otázky, nebo „dotaznik.otazka“ "
                            "(např. ranni.spanek_h).")
    elif not isinstance(code, str) or not code:
        raise RuleError(f"„{kind}“ musí být kód ukazatele"
                        + (" nebo „*“ (všechny ukazatele)" if kind == "asymmetry" else "")
                        + ".")
    if (metrics is not None and kind in METRIC_KINDS and code not in metrics
            and not (kind == "asymmetry" and code == "*")):
        raise RuleError(f"Ukazatel s kódem „{code}“ v katalogu není.")
    if condition.get("op") not in OPERATORS:
        raise RuleError(f"Neznámý operátor {condition.get('op')!r}; povolené: "
                        f"{', '.join(OPERATORS)}.")
    value = condition.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RuleError("„value“ (práh) musí být číslo.")

    allowed = {kind, "op", "value"}
    if kind in METRIC_KINDS:
        allowed.add("where")
    if kind == "change":
        allowed |= {"require_mdc", "against"}
    if unknown := sorted(set(condition) - allowed):
        hint = ""
        if misplaced := [k for k in unknown if k in WHERE_KEYS]:
            example = ", ".join(f'"{k}": {_json(condition[k])}' for k in misplaced)
            hint = (f" Strana, režim, rychlost a segment patří do „where“: "
                    f'{{"where": {{{example}}}}} – mimo něj se ignorují a pravidlo by sedělo '
                    f"při každé rychlosti.")
        raise RuleError(f"Neznámé klíče v podmínce: {', '.join(unknown)}.{hint}")
    where = condition.get("where", {})
    if not isinstance(where, dict):
        raise RuleError('„where“ musí být objekt, např. {"speed": 210}.')
    if bad := sorted(set(where) - set(WHERE_KEYS)):
        raise RuleError(f"„where“ smí obsahovat jen {', '.join(WHERE_KEYS)}; "
                        f"ne {', '.join(bad)}.")
    if "speed" in where and (isinstance(where["speed"], bool)
                             or not isinstance(where["speed"], (int, float))):
        raise RuleError("„speed“ ve „where“ musí být číslo (°/s).")
    for key in ("side", "mode", "segment"):
        if key in where and not isinstance(where[key], str):
            raise RuleError(f"„{key}“ ve „where“ musí být text.")
    if "require_mdc" in condition and not isinstance(condition["require_mdc"], bool):
        raise RuleError("„require_mdc“ musí být true nebo false.")
    if "against" in condition and condition["against"] not in AGAINST:
        raise RuleError("„against“ je „minule“ (proti minulému měření) nebo „vychozi“ "
                        "(proti výchozímu měření klienta).")


def _validate_genotype(condition, variants=None) -> None:
    code = condition.get("genotype")
    if not isinstance(code, str) or not code.strip():
        raise RuleError("„genotype“ musí být rsID varianty z genetického panelu, např. "
                        "„rs1815739“.")
    wanted = condition.get("in")
    if (not isinstance(wanted, list) or not wanted
            or not all(isinstance(g, str) and g.strip() for g in wanted)):
        raise RuleError('U genotypu „in“ vyjmenuje genotypy, při kterých podmínka platí, '
                        'např. {"genotype": "rs1815739", "in": ["TT"]}.')
    if unknown := sorted(set(condition) - {"genotype", "in"}):
        raise RuleError(f"Neznámé klíče u genotypu: {', '.join(unknown)} – podmínka na genotyp "
                        "má jen „genotype“ a „in“.")
    if variants is not None:
        variant = variants.get(code)
        if variant is None:
            raise RuleError(f"Varianta {code} v genetickém panelu není.")
        if bad := [g for g in wanted if g not in (variant.genotypes or [])]:
            raise RuleError(f"{variant.label}: neznámý genotyp {', '.join(bad)} – známé jsou "
                            f"{', '.join(variant.genotypes or [])}.")


def _json(value) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)


def validate_contraindication(contraindication) -> None:
    """Kontraindikace: zatím jen platné omezení zátěže od lékaře."""
    if contraindication in (None, {}, ""):
        return
    if not isinstance(contraindication, dict):
        raise RuleError('Kontraindikace musí být objekt JSON: {"load_restriction": true}.')
    if unknown := sorted(set(contraindication) - {"load_restriction"}):
        raise RuleError(f"Neznámé klíče v kontraindikaci: {', '.join(unknown)}. "
                        'Podporované je jen {"load_restriction": true} '
                        "(pravidlo se potlačí, když má klient platné omezení zátěže).")
    if not isinstance(contraindication["load_restriction"], bool):
        raise RuleError("„load_restriction“ musí být true nebo false.")


def template_fields(condition) -> set[str]:
    """Pole, která může šablona nálezu u této podmínky použít."""
    if not isinstance(condition, dict):
        return set()
    if "all" in condition:
        return set().union(*(template_fields(p) for p in condition["all"]))
    if "any" in condition:
        # Shoda přijde vždy jen z jedné části – jisté je jen to, co mají všechny.
        return set.intersection(*(template_fields(p) for p in condition["any"]))
    kind = next(k for k in KINDS if k in condition)
    return set(TEMPLATE_FIELDS[kind])


def validate_template(template: str, fields: set[str]) -> None:
    """Šablona smí používat jen pole, která pravidlo při shodě nabídne."""
    try:
        parsed = list(string.Formatter().parse(template or ""))
    except ValueError as exc:
        raise RuleError(f"Šablona má špatné složené závorky: {exc}.") from exc
    used = {name for _, name, _, _ in parsed if name}
    if bad := sorted(n for n in used if "." in n or "[" in n or not n.strip()):
        raise RuleError(f"Nepovolený výraz v šabloně: {', '.join('{' + n + '}' for n in bad)}.")
    if unknown := sorted(used - fields):
        raise RuleError(f"Šablona používá pole, která pravidlo nenabízí: "
                        f"{', '.join('{' + n + '}' for n in unknown)}. "
                        f"K dispozici: {', '.join(sorted(fields))}.")


class SafeFormatter(string.Formatter):
    """
    Formátování textu nálezu bez přístupu k atributům a indexům.

    Šablony píše správce v administraci, ale ``"{0.__class__}"`` by i tak
    otevřelo cestu dovnitř objektů. Povolené jsou jen holé názvy polí.
    """

    def get_field(self, field_name, args, kwargs):
        if "." in field_name or "[" in field_name:
            raise RuleError(f"Nepovolený výraz v šabloně: {{{field_name}}}")
        return kwargs[field_name], field_name

    def format_safe(self, template: str, values: dict) -> str:
        try:
            return self.vformat(template, (), _Missing(values))
        except RuleError:
            raise
        except Exception as exc:
            raise RuleError(f"Šablonu nelze vyplnit: {exc}") from exc


class _Missing(dict):
    """Chybějící pole v šabloně nesmí spadnout – ukáže se jako [?]."""

    def __missing__(self, key):
        logger.warning("Šablona nálezu odkazuje na neznámé pole %r", key)
        return "[?]"


formatter = SafeFormatter()


def evaluate_session(session, *, rules=None, persist: bool = True) -> list[Finding]:
    """
    Projde pravidla proti jednomu testovacímu dni.

    Vrací nálezy. Potlačené kontraindikací se NEZAHAZUJÍ – uloží se
    s příznakem a důvodem, aby bylo doložitelné, že pravidlo sedělo,
    ale doporučení se kvůli zdravotnímu omezení nevydalo.

    Bez ``rules`` se berou platná pravidla pracoviště testovacího dne a sdílená
    (bez pracoviště) – pravidla jiného pracoviště na téže instanci ne, starší
    (nahrazené) verze ani vypnutá pravidla také ne.
    """
    from django.db.models import Q

    from . import souvislosti
    from .models import Rule

    # schválení garantem genetiky hlídá vyhodnocení pro zprávy; vlastní výběr pravidel
    # (zkouška pravidla na datech) ho nepotřebuje – rozhoduje se dřív, než se výběr doplní
    gate = rules is None
    if rules is None:
        rules = (Rule.objects.filter(Q(organization__isnull=True)
                                     | Q(organization_id=session.organization_id),
                                     status=Rule.Status.ACTIVE)
                 .prefetch_related("rule_articles"))

    contexts = {0: _build_context(session)}
    restriction = ExternalExam.active_restriction_for(session.subject)
    labels: dict = {}             # metodiky ukazatelů – jednou pro všechna pravidla

    findings = []
    for rule in rules:
        if rule.applies_to_sport_id and rule.applies_to_sport_id != session.subject.sport_id:
            continue
        # pravidlo s genotypem dává nálezy, až ho schválí garanti dotčených oblastí
        if gate and not souvislosti.genetics_ready(rule):
            continue
        window = int(getattr(rule, "window_days", 0) or 0)
        if window not in contexts:
            contexts[window] = _build_context(session, window_days=window)
        try:
            matches = _evaluate(rule.condition, contexts[window])
        except RuleError as exc:
            logger.error("Pravidlo %s: %s", rule.code, exc)
            continue
        cross = souvislosti.is_cross(rule.condition, cache=labels)
        genetic = souvislosti.uses_genetics(rule.condition)

        for values in matches:
            values = {**values, "_souvislost": cross, "_genetika": genetic}
            suppressed, reason = _check_contraindication(rule, restriction)
            finding = Finding(
                session=session, rule=rule, rule_version=rule.version,
                severity=rule.severity, values=_serializable(values),
                text=formatter.format_safe(rule.finding_template, values),
                suppressed=suppressed, suppressed_reason=reason,
            )
            findings.append(finding)

    if persist:
        Finding.objects.filter(session=session).delete()
        Finding.objects.bulk_create(findings)
        findings = list(Finding.objects.filter(session=session)
                        .select_related("rule").order_by("-severity"))
    return findings


def _check_contraindication(rule, restriction) -> tuple[bool, str]:
    contraindication = rule.contraindication or {}
    if contraindication.get("load_restriction") and restriction is not None:
        return True, (
            f"Platné omezení zátěže ({restriction.get_load_restriction_display().lower()}) "
            f"z {restriction.date:%d.%m.%Y}, {restriction.provider}."
        )
    return False, ""


def build_context(session, window_days: int = 0) -> dict:
    """
    Hodnoty jednoho testovacího dne pro vyhodnocení podmínek (i mimo pravidla);
    s ``window_days`` poslední hodnota každého ukazatele za N dní.
    """
    return _build_context(session, window_days=window_days)


def evaluate(condition, context) -> list[dict]:
    """Shody podmínky nad připraveným kontextem; prázdný seznam = nesedí."""
    return _evaluate(condition, context)


def trial_context(day, subject, values: dict, previous: dict) -> dict:
    """
    Kontext pro zkoušku pravidel na zadané hodnotě (Hodnocení sportu → Zkouška na
    hodnotě): jen zadané hodnoty smyšleného klienta. Výchozí měření, stranové rozdíly,
    dotazníky, semafor ani genotyp tu nejsou – nic se nečte z dat klientů.
    """
    from types import SimpleNamespace

    return _Context({
        "session": SimpleNamespace(date=day, subject=subject,
                                   organization_id=subject.organization_id),
        "values": values, "previous": previous, "asymmetries": [], "subject": subject,
        "norms": NormIndex(), "baseline": {}, "answers": [], "readiness": None,
        "genotypes": {},
    })


class _Context(dict):
    """
    Kontext dne; výchozí měření, odpovědi a semafor se dopočítají, až když
    je některé pravidlo potřebuje (většina pravidel je nepotřebuje).
    """

    def __missing__(self, key):
        from apps.analytics import baseline, readiness

        if key == "baseline":
            value = baseline.values_for(self["session"])
        elif key == "genotypes":
            value = _genotypes(self["session"])
        elif key == "protocols":
            from apps.catalog.models import Protocol

            value = {p.code: p for p in Protocol.objects.all()}
        elif key == "kinds":
            from apps.catalog.models import TestKind

            value = dict(TestKind.objects.values_list("code", "name"))
        elif key == "answers":
            value = _answers(self["session"])
        elif key == "readiness":
            value = readiness.for_session(self["session"], values=self["values"],
                                          previous=self["previous"],
                                          baseline_values=self["baseline"])
        else:
            raise KeyError(key)
        self[key] = value
        return value


def _genotypes(session) -> dict:
    """
    Genotypy pro podmínku „genotyp“: jen s platným souhlasem s genetikou a jen z poslední
    vydané genetické zprávy klienta – schválené karty, ověřený vzorek, stejné genotypy,
    jaké klient dostal. Bez toho žádné, a pravidlo s genotypem nesedí. {rsID: řádek}.
    """
    from django.utils import timezone

    from apps.genetics import services as genetics
    from apps.reports.models import Report

    subject = session.subject
    if not genetics.consent_state(subject).valid:
        return {}
    report = (Report.objects.filter(subject=subject, kind=Report.Kind.GENETICS,
                                    status=Report.Status.RELEASED)
              .order_by("-released_at", "-pk").first())
    if report is None or not report.snapshot:
        return {}
    day = _day(timezone.localtime(report.released_at)) if report.released_at else ""
    out = {}
    for row in (report.snapshot.get("genetika") or {}).get("genotypy", []):
        if row.get("genotyp") and row.get("karta") not in ("—", None, "") and row.get("rsid"):
            out[row["rsid"]] = {**row, "zprava": report.report_number, "vydano": day}
    return out


def _answers(session) -> list:
    from apps.measurements.models import Answer

    return list(Answer.objects.filter(response__session=session)
                .select_related("question", "response__questionnaire"))


def _build_context(session, window_days: int = 0) -> dict:
    norms = NormIndex()
    # s časovým oknem poslední hodnota každého ukazatele za N dní (u každé její datum)
    values = (queries.window_metric_values(session, window_days) if window_days
              else queries.session_metric_values(session))
    # MDC, která pro klienta platí – skupina podle sportu, věku v den měření,
    # strany a testu, jinak obecná hodnota ukazatele
    for entry in values.values():
        entry.setdefault("date", session.date)
        entry["mdc"] = norms.thresholds.mdc_value(
            entry["metric"], session.subject, side=entry["side"], mode=entry.get("mode", ""),
            speed=entry.get("speed"), protocol=entry.get("protocol"), day=entry["date"])
    return _Context({
        "session": session,
        "values": values,
        "previous": queries.previous_session_values(session),
        "asymmetries": queries.session_asymmetries(session),
        "subject": session.subject,
        "norms": norms,
    })


def _evaluate(condition, context) -> list[dict]:
    """Vrací seznam shod; každá shoda je slovník hodnot pro šablonu."""
    if not isinstance(condition, dict) or not condition:
        raise RuleError("Podmínka musí být neprázdný objekt.")

    if "all" in condition:
        return _combine_all(condition["all"], context)
    if "any" in condition:
        matches = []
        for part in condition["any"]:
            matches.extend(_evaluate(part, context))
        return matches

    if "metric" in condition:
        return _eval_metric(condition, context)
    if "asymmetry" in condition:
        return _eval_asymmetry(condition, context)
    if "change" in condition:
        return _eval_change(condition, context)
    if "z" in condition:
        return _eval_z(condition, context)
    if "answer" in condition:
        return _eval_answer(condition, context)
    if "readiness" in condition:
        return _eval_readiness(condition, context)
    if "genotype" in condition:
        return _eval_genotype(condition, context)

    raise RuleError(f"Neznámý tvar podmínky: {sorted(condition)}")


def _combine_all(parts, context) -> list[dict]:
    """
    ``all`` platí jen tehdy, když každá část našla aspoň jednu shodu. Hodnoty pro šablonu
    se slijí (stejné pole bere poslední část); „co se sešlo“ (_casti) se sčítá ze všech.
    """
    merged: dict = {}
    pieces: list = []
    for part in parts:
        matches = _evaluate(part, context)
        if not matches:
            return []
        pieces.extend(matches[0].get("_casti", []))
        merged.update(matches[0])
    if pieces:
        merged["_casti"] = pieces
    return [merged]


# --- co se sešlo: části shody pro kapitolu Souvislosti mezi metodikami -----------------------

def _day(value) -> str:
    """„3. 12. 2026“ – české datum bez úvodních nul (jako jinde ve zprávě)."""
    if hasattr(value, "strftime"):
        return f"{value.day}. {value.month}. {value.year}"
    return str(value or "")


def _part(context, entry, *, kind: str, shown: str) -> dict:
    """Jedna část shody: metodika (produkt), test, ukazatel s upřesněním, hodnota, datum."""
    from apps.reports.results import qualifier_label

    metric = entry["metric"]
    protocol = context["protocols"].get(entry.get("protocol"))
    family = protocol.family if protocol is not None else metric.family
    label = qualifier_label({"side": entry.get("side", ""), "mode": entry.get("mode", ""),
                             "speed": entry.get("speed"), "segment": entry.get("segment", "")})
    return {"druh": kind, "metodika": context["kinds"].get(family, family or ""),
            "test": protocol.name if protocol is not None else "",
            "co": metric.name + (f" ({label})" if label else ""), "hodnota": shown,
            "datum": _day(entry.get("date") or context["session"].date)}


def _eval_genotype(condition, context) -> list[dict]:
    """Genotyp z vydané genetické zprávy (jen se souhlasem) mezi vyjmenovanými genotypy."""
    row = context["genotypes"].get(condition["genotype"])
    if row is None or row["genotyp"] not in condition["in"]:
        return []
    shown = row.get("genotyp_txt") or row["genotyp"]
    return [{
        "gen": row.get("gen", ""), "rsid": row["rsid"], "genotyp": row["genotyp"],
        "genotyp_txt": shown, "varianta": row.get("varianta", ""),
        "_casti": [{"druh": "genotype", "metodika": "Genetika",
                    "test": f"genetická zpráva {row['zprava']}, karta {row.get('karta', '')}",
                    "zprava": row["zprava"], "karta": row.get("karta", ""),
                    "co": f"{row.get('gen', '')} ({row['rsid']})", "hodnota": shown,
                    "datum": row.get("vydano", ""), "genetika": True}],
    }]


def _op(condition):
    symbol = condition.get("op")
    if symbol not in OPERATORS:
        raise RuleError(f"Neznámý operátor {symbol!r}.")
    return OPERATORS[symbol]


def _matches_where(entry: dict, where: dict, subject=None) -> bool:
    dominant = getattr(subject, "dominant_side", "") or ""
    for key, expected in (where or {}).items():
        actual = entry.get(key)
        if key == "speed" and actual is not None and expected is not None:
            if float(actual) != float(expected):
                return False
        elif key == "side":
            if real_side(actual or "", dominant) != real_side(expected or "", dominant):
                return False
        elif actual != expected:
            return False
    return True


def _eval_metric(condition, context) -> list[dict]:
    compare = _op(condition)
    threshold = condition["value"]
    where = condition.get("where", {})

    matches = []
    for entry in context["values"].values():
        if entry["metric"].code != condition["metric"]:
            continue
        if not _matches_where(entry, where, context["subject"]):
            continue
        if compare(entry["value"], threshold):
            values = _values_for(entry, threshold=threshold)
            values["_casti"] = [_part(context, entry, kind="metric",
                                      shown=_with_unit(values["value_txt"], entry["metric"]))]
            matches.append(values)
    return matches


def _eval_asymmetry(condition, context) -> list[dict]:
    compare = _op(condition)
    threshold = condition["value"]
    wanted = condition["asymmetry"]
    where = condition.get("where", {})

    matches = []
    for row in context["asymmetries"]:
        if wanted != "*" and row["metric"].code != wanted:
            continue
        if not _matches_where({"side": "", **row["qualifiers"]}, where):
            continue
        if compare(abs(row["index_pct"]), threshold):
            q = row["qualifiers"]
            matches.append({
                "metric": row["metric"].name,
                "unit": row["metric"].unit,
                "left": round(row["left"], row["metric"].decimals),
                "right": round(row["right"], row["metric"].decimals),
                "index_pct": round(row["index_pct"], 1),
                "threshold": threshold,
                "silnejsi": "levá" if row["index_pct"] > 0 else "pravá",
                "mode": q.get("mode", ""), "speed": q.get("speed"),
                "segment": q.get("segment", ""), "side": "",
                "value": round(abs(row["index_pct"]), 1),
                "value_txt": _cz(abs(row["index_pct"]), 1),
                "index_txt": _cz(abs(row["index_pct"]), 1),
                "speed_txt": "" if q.get("speed") is None else f"{q['speed']:g}",
                "threshold_txt": _cz(threshold, 0),
                "left_txt": _cz(row["left"], row["metric"].decimals),
                "right_txt": _cz(row["right"], row["metric"].decimals),
                "_casti": [_part(context, {"metric": row["metric"], "side": "", **q,
                                           "protocol": row.get("protocol")},
                                 kind="asymmetry",
                                 shown=f"rozdíl stran {_cz(abs(row['index_pct']), 1)} %")],
            })
    return matches


def _eval_change(condition, context) -> list[dict]:
    """
    Změna proti předchozímu měření, s "against": "vychozi" proti výchozímu
    měření klienta. Bez MDC se o ní nic netvrdí.
    """
    compare = _op(condition)
    threshold = condition["value"]
    require_mdc = condition.get("require_mdc", True)
    where = condition.get("where", {})
    against = condition.get("against", "minule")
    reference = context["baseline"] if against == "vychozi" else context["previous"]

    matches = []
    for key, entry in context["values"].items():
        if entry["metric"].code != condition["change"]:
            continue
        if not _matches_where(entry, where, context["subject"]):
            continue
        before = reference.get(key)
        if before is None:
            continue
        delta = entry["value"] - before["value"]
        metric = entry["metric"]
        mdc = entry.get("mdc", metric.mdc)
        if require_mdc and (mdc is None or abs(delta) < mdc):
            continue
        if compare(delta, threshold):
            d = metric.decimals
            base = round(before["value"], d)
            shown = round(entry["value"], d) - base
            pct = round(shown / abs(base) * 100) if base else None
            values = _values_for(
                entry, threshold=threshold, delta=delta, predchozi=base, mdc=mdc,
                proti="výchozímu měření" if against == "vychozi" else "minulému měření",
                srovnani_datum=f"{before['date']:%d. %m. %Y}" if before.get("date") else "",
                delta_pct_txt=(f"{'+' if pct > 0 else '−'}{abs(pct)} %" if pct else "0 %"))
            values["_casti"] = [_part(context, entry, kind="change", shown=(
                f"změna {_with_unit(values['delta_txt'], metric)} proti {values['proti']}"))]
            matches.append(values)
    return matches


def _eval_answer(condition, context) -> list[dict]:
    """Odpověď v dotazníku dne proti prahu; „nevím“ a „netýká se“ nikdy nesedí."""
    compare = _op(condition)
    threshold = condition["value"]
    wanted = condition["answer"]
    questionnaire, _, question = wanted.rpartition(".")

    matches = []
    for answer in context["answers"]:
        if answer.question.code != question:
            continue
        if questionnaire and answer.response.questionnaire.code != questionnaire:
            continue
        if not answer.is_answered or answer.value is None:
            continue
        if compare(answer.value, threshold):
            q = answer.question
            matches.append({
                "otazka": q.text, "odpoved": answer.display(),
                "dotaznik": answer.response.questionnaire.name, "unit": q.unit,
                "value": answer.value, "value_txt": _cz(answer.value, 1).replace(",0", ""),
                "threshold": threshold, "threshold_txt": _cz(threshold, 1).replace(",0", ""),
                "_casti": [{"druh": "answer", "metodika": "Dotazník",
                            "test": answer.response.questionnaire.name, "co": q.text,
                            "hodnota": answer.display(),
                            "datum": _day(context["session"].date)}],
            })
    return matches


def _eval_readiness(condition, context) -> list[dict]:
    """Počet signálů semaforu připravenosti proti prahu; bez semaforu nesedí."""
    state = context["readiness"]
    if state is None:
        return []
    threshold = condition["value"]
    if not _op(condition)(state["count"], threshold):
        return []
    return [{
        "pocet": state["count"], "signaly": state["signals_txt"], "barva": state["color"],
        "proti": state["against"], "value": state["count"], "value_txt": str(state["count"]),
        "threshold": threshold, "threshold_txt": _cz(threshold, 0),
        "_casti": [{"druh": "readiness", "metodika": "Semafor připravenosti", "test": "",
                    "co": "počet signálů", "hodnota": f"{state['count']} ({state['signals_txt']})",
                    "datum": _day(context["session"].date)}],
    }]


def _eval_z(condition, context) -> list[dict]:
    compare = _op(condition)
    threshold = condition["value"]
    where = condition.get("where", {})

    matches = []
    for entry in context["values"].values():
        metric = entry["metric"]
        if metric.code != condition["z"]:
            continue
        if not _matches_where(entry, where, context["subject"]):
            continue
        norm = find_norm(metric, context["subject"], side=entry["side"],
                         mode=entry["mode"], speed=entry["speed"],
                         protocol=entry.get("protocol"),
                         day=entry.get("date") or context["session"].date,
                         norms=context.get("norms"), need=NEED_SD)
        if norm is None:
            continue
        z = norm.z_score(entry["value"])
        if z is None:
            continue
        if compare(z, threshold):
            values = _values_for(entry, threshold=threshold, z=round(z, 2),
                                 norma=round(norm.mean, metric.decimals),
                                 citace=norm.source_citation)
            values["_casti"] = [_part(context, entry, kind="z", shown=(
                f"{_with_unit(values['value_txt'], metric)} (z = {_cz(z, 1)} vůči normě)"))]
            matches.append(values)
    return matches


def _with_unit(text: str, metric) -> str:
    unit = (metric.unit or "").strip()
    return f"{text} {unit}" if unit and unit not in ("-", "–", "—") else text


def _cz(value, decimals: int = 2) -> str:
    """Číslo s desetinnou čárkou pro text nálezu."""
    if value is None:
        return "—"
    return f"{float(value):.{decimals}f}".replace(".", ",")


def _precision_for(value, threshold, decimals: int) -> int:
    """
    Kolik desetinných míst, aby věta nezněla jako protimluv.

    Při hodnotě 0,9996 a prahu 1,0 by obě čísla zaokrouhlila na „1,00“
    a nález by tvrdil, že 1,00 je pod 1,00. V takovém případě se přidá
    jedno desetinné místo, dokud se čísla neliší.
    """
    if value is None or threshold is None:
        return decimals
    for extra in range(0, 4):
        if round(float(value), decimals + extra) != round(float(threshold), decimals + extra):
            return decimals + extra
    return decimals


def _values_for(entry, **extra) -> dict:
    metric = entry["metric"]
    raw = entry["value"]
    threshold = extra.get("threshold")

    # Přesnost se počítá z NEZAOKROUHLENÉ hodnoty. Kdyby se zaokrouhlilo
    # dřív, porovnávala by se už dvě stejná čísla a věta by zůstala
    # v podobě „1,00 je pod 1,00“.
    decimals = _precision_for(raw, threshold, metric.decimals)

    values = {
        "metric": metric.name,
        "metric_code": metric.code,
        "unit": metric.unit,
        "value": round(raw, decimals),
        "side": entry["side"],
        "mode": entry["mode"],
        "speed": entry["speed"],
        "segment": entry["segment"],
        "mdc": entry.get("mdc", metric.mdc),
    }
    values.update(extra)

    # Předformátované varianty pro šablony – aby text nálezu psal 1,05
    # a ne 1.05, a autor pravidla nemusel řešit formátování.
    values["value_txt"] = _cz(raw, decimals)
    if threshold is not None:
        values["threshold_txt"] = _cz(threshold, decimals)
    if "delta" in values:
        delta = values["delta"]
        values["delta_txt"] = f"{'+' if delta > 0 else '−'}{_cz(abs(delta), metric.decimals)}"
    if values.get("mdc") is not None:
        values["mdc_txt"] = _cz(values["mdc"], metric.decimals)
    values["speed_txt"] = "" if entry["speed"] is None else f"{entry['speed']:g}"
    return values


def _serializable(values: dict) -> dict:
    """Do JSONField patří jen to, co se z něj dá zase přečíst (i „co se sešlo“ – _casti)."""
    out = {}
    for key, value in values.items():
        if isinstance(value, (int, float, str, bool, type(None))):
            out[key] = value
        elif isinstance(value, (list, dict)):
            try:
                json.dumps(value)
                out[key] = value
            except (TypeError, ValueError):
                out[key] = str(value)
        else:
            out[key] = str(value)
    return out


def severity_order(finding) -> int:
    order = {Severity.HIGH: 0, Severity.MEDIUM: 1, Severity.LOW: 2, Severity.INFO: 3}
    return order.get(finding.severity, 9)
