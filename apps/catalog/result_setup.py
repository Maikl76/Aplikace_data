"""
Čtyři otázky u výsledku – co se nabídne a co se uloží (docs/metodika.md).

Stránka výsledku (apps/catalog/result_views.py) se ptá:

1. **Co to číslo znamená?** – věta pro klienta; když chybí, nabídne se návrh z katalogu nebo
   z článku;
2. **Je to hodně, nebo málo?** – s kým výsledek srovnat, i víc najednou: hodnoty z článků,
   vlastní hodnoty laboratoře, naši sportovci. Co je zaškrtnuté, to platí;
3. **Je změna skutečná?** – jedna chyba měření: z článku, z našich měření, nebo zapsaná;
4. **Kdy má zpráva upozornit a co doporučit?** – věta „Když je … menší než …“, i víc upozornění,
   nebo vědomě bez upozornění.

Ukládá se do záznamů, které zpráva používá odjakživa (popis pro klienta, normy, MDC, pravidla),
takže odpovědi jsou vidět i v Dalším nastavení a mají tam historii: kdo, kdy a proč. Kdo za
výsledek odpovídá, rozhoduje sám (thresholds.may_decide).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Q

from apps.evidence import findings
from apps.evidence.findings import GROUPS, INSIGHTS, LIMITS, RELIABILITY, FindingError, cz

from .answers import ALERT, MEANING
from .models import ChangeThreshold, Norm

MAX_TEXT = 600
SHOWN = 8                     # hodnot z článků hned, zbytek sbalený
FROM_QUESTION = {"srovnani": "Vybráno v otázce Je to hodně, nebo málo?",
                 "odskrtnuto": "Odškrtnuto v otázce Je to hodně, nebo málo?",
                 "zmena": "Vybráno v otázce Je změna skutečná?",
                 "upozorneni": "Nastaveno v otázce Kdy má zpráva upozornit?"}


class SetupError(ValueError):
    """Odpověď nejde uložit – důvod pro uživatele."""


@dataclass
class Choice:
    """Jedna nabídnutá možnost: hodnoty z článku, vlastní hodnoty, chyba měření…"""

    value: str                          # co formulář pošle
    title: str
    source: str = ""
    quote: str = ""
    note: str = ""
    checked: bool = False
    locked: str = ""                    # proč ji účet nezmění (rozhoduje někdo jiný)
    scope: tuple = ()                   # skupina, pro kterou platí – pro jednu jen jedny hodnoty
    record: object = None
    found: object = None


@dataclass
class Compare:
    literature: list = field(default_factory=list)
    lab: list = field(default_factory=list)
    own: dict = field(default_factory=dict)

    @property
    def shown(self) -> list:
        """Zaškrtnuté vždy, jinak prvních pár – ostatní jsou sbalené."""
        first = [c for c in self.literature if c.checked]
        rest = [c for c in self.literature if not c.checked]
        return first + rest[:max(0, SHOWN - len(first))]

    @property
    def more(self) -> list:
        shown = {c.value for c in self.shown}
        return [c for c in self.literature if c.value not in shown]


def _shared(user) -> Q:
    return Q(organization__isnull=True) | Q(organization=user.organization)


def _unit(metric) -> str:
    return "" if metric.unit in ("", "-") else f" {metric.unit}"


# --- 1. co to číslo znamená ------------------------------------------------------------------------

def meaning_suggestion(metric, user) -> tuple[str, str]:
    """(návrh věty, odkud je) – když výsledek ještě popis nemá."""
    from .seed_data import CLIENT_SENTENCES

    if text := CLIENT_SENTENCES.get(metric.code):
        return text, "návrh z katalogu"
    for found in findings.for_metric(metric, user, parts=(INSIGHTS,)):
        if found.question == MEANING and found.open:
            return found.title, f"z článku {found.article.short_cite}"
    return "", ""


def save_meaning(metric, user, post) -> str:
    text = " ".join((post.get("popis") or "").split())[:MAX_TEXT]
    if not text:
        raise SetupError("Napište větu, nebo dejte Přeskočit.")
    if text != metric.athlete_text:
        metric.athlete_text = text
        metric.save(update_fields=["athlete_text", "updated_at"])
    return "Věta pro klienta je uložená."


# --- 2. je to hodně, nebo málo ----------------------------------------------------------------------

def group_title(norm, unit: str) -> str:
    """„Ženy 18–30 let, tenis: 31,2 ± 4,4 cm“."""
    words = findings.group_words(
        {"pohlavi": norm.sex, "vek_od": norm.age_min, "vek_do": norm.age_max,
         "uroven": norm.get_level_display().lower() if norm.level else "",
         "hmotnost_od": norm.mass_min, "hmotnost_do": norm.mass_max}, norm.sport)
    where = [norm.get_side_display().lower() + " strana" if norm.side else "",
             norm.get_mode_display().lower() if norm.mode else "",
             f"{cz(norm.speed)} °/s" if norm.speed is not None else ""]
    head = ", ".join(filter(None, [words, *where]))
    values = findings.values_words({"prumer": norm.mean, "sd": norm.sd,
                                    "percentily": norm.percentiles or {}}, unit)
    return f"{head[:1].upper()}{head[1:]}: {values}"


def _norm_choice(norm, metric, user) -> Choice:
    from . import norms

    proposal = norm.status == Norm.Status.PROPOSED
    choice = Choice(f"norma-{norm.pk}", group_title(norm, _unit(metric)), record=norm,
                    source=norm.short_source, checked=not proposal, scope=norm.scope_key,
                    quote=(norm.ai or {}).get("citace", "") if isinstance(norm.ai, dict) else "")
    if proposal:
        choice.note = "návrh" + (f" ({norm.proposed_by_name})" if norm.proposed_by_name else "")
    if not norms.may_decide(user, metric, norm.sport_id):
        choice.locked = (f"rozhoduje metodik – {norm.sport.phrase}" if norm.sport_id
                         else "rozhoduje metodik produktu")
    return choice


def compare_state(metric, user) -> Compare:
    """Co jde vybrat: hodnoty z článků, vlastní hodnoty laboratoře, naši sportovci."""
    unit = _unit(metric)
    rows = [n for n in Norm.objects.filter(
        _shared(user), metric=metric, status__in=[Norm.Status.ACTIVE, Norm.Status.PROPOSED])
        .select_related("sport", "article").order_by("pk") if n.is_usable]
    rows.sort(key=lambda n: (n.status != Norm.Status.ACTIVE, n.sport_id is not None))
    out = Compare(literature=[_norm_choice(n, metric, user) for n in rows if not n.lab_value],
                  lab=[_norm_choice(n, metric, user) for n in rows if n.lab_value],
                  own=own_state(metric, user))
    for found in findings.for_metric(metric, user, parts=(GROUPS,)):
        if not found.ready:
            continue
        draft = Norm(metric=metric, **findings._norm_fields(found))
        choice = Choice(f"nalez-{found.article.pk}-{found.key}", group_title(draft, unit),
                        source=found.article.short_cite, quote=found.quote, found=found,
                        scope=draft.scope_key, note=", ".join(found.notes))
        if not findings.may_decide(user, found):
            choice.note = "zaškrtnutím navrhnete, rozhodne " + findings.who_decides(user, metric)
        out.literature.append(choice)
    return out


def own_state(metric, user) -> dict:
    """„Naši sportovci“: zapnuto? kolik lidí zatím je (jen v laboratoři – zvenku se nečte)."""
    from apps.analytics.reference import ReferenceIndex
    from apps.core import entrance

    org = user.organization
    enabled = bool(org is not None and org.reference_enabled)
    state = {"enabled": enabled, "checked": enabled and metric.own_data is not False,
             "n": 0, "min": None, "outer": entrance.is_outer()}
    if enabled and not state["outer"]:
        index = ReferenceIndex(org, only=[metric.pk])
        largest = index.largest(metric)
        state.update(n=largest["n"] if largest else 0,
                     min=largest["min"] if largest else index.min_subjects)
    state["enough"] = state["min"] is not None and state["n"] >= state["min"]
    return state


def _picked(state: Compare, chosen: set) -> list[Choice]:
    return [c for c in state.literature + state.lab if c.value in chosen]


def _same_group(choices: list[Choice]) -> tuple | None:
    """Dvojice zaškrtnutých hodnot z článků pro tutéž skupinu – platit může jen jedna."""
    seen: dict = {}
    for choice in choices:
        if (other := seen.setdefault(choice.scope, choice)) is not choice:
            return other, choice
    return None


@transaction.atomic
def save_comparisons(metric, user, post) -> list[str]:
    """
    Zaškrtnuté platí, odškrtnuté přestane (v historii zůstane), nově zapsané vlastní hodnoty
    začnou platit. Vrací upozornění pro uživatele.
    """
    from . import norms

    state = compare_state(metric, user)
    chosen = set(post.getlist("srovnani"))
    own = "nasi" in chosen and state.own["enabled"]
    typed = "vlastni" in chosen
    picked = _picked(state, chosen)
    locked = [c for c in state.literature + state.lab if c.locked and c.checked]
    if not (picked or locked or own or typed):
        raise SetupError("Vyberte aspoň jedno srovnání, nebo dejte Přeskočit.")
    for group in (state.literature, state.lab):
        clash = _same_group([c for c in group if c.value in chosen or (c.locked and c.checked)])
        if clash:
            raise SetupError(f"Pro stejnou skupinu jde vybrat jen jedny hodnoty: "
                             f"{clash[0].title} ({clash[0].source}), nebo {clash[1].title} "
                             f"({clash[1].source}).")
    fields = findings.read_group(post) if typed else None
    # nejdřív přestane platit odškrtnuté, teprve pak začnou platit nové hodnoty
    for choice in state.literature + state.lab:
        if choice.checked and choice.value not in chosen and not choice.locked:
            norms.retire(choice.record, user=user, reason=FROM_QUESTION["odskrtnuto"])
    for choice in picked:
        if choice.found is not None:
            findings.use(choice.found, user)
        elif not choice.checked and not choice.locked:
            norms.activate(choice.record, user=user, reason=FROM_QUESTION["srovnani"])
    if typed:
        _save_lab_values(metric, user, post, fields)
    if metric.own_data != own:
        metric.own_data = own
        metric.save(update_fields=["own_data", "updated_at"])
    return _broken_alerts(metric, user)


def _save_lab_values(metric, user, post, fields: dict) -> Norm:
    from . import norms

    if not norms.may_decide(user, metric, None):
        raise SetupError("Vlastní hodnoty laboratoře zapisuje metodik produktu.")
    source = " ".join((post.get("odkud") or "").split())[:300]
    norm = norms.propose(
        metric, user=user, organization=user.organization, lab_value=True, sex=fields["pohlavi"],
        age_min=fields["vek_od"], age_max=fields["vek_do"], mean=fields["prumer"],
        sd=fields["sd"], sample_size=fields["n"],
        source_citation="Vlastní hodnoty laboratoře" + (f": {source}" if source else ""))
    return norms.activate(norm, user=user, reason=FROM_QUESTION["srovnani"])


def _broken_alerts(metric, user) -> list[str]:
    """Upozornění „horší než běžné rozmezí“ potřebuje hodnoty s průměrem a SD."""
    from apps.rules import simple

    if findings.worse_possible(metric):
        return []
    broken = [r for r in simple.about(metric, user.organization, statuses=("platna",))
              if r.sentence is not None and r.sentence.op == simple.WORSE]
    if not broken:
        return []
    return ["Upozornění „horší než běžné rozmezí“ teď nemá s čím srovnávat a ve zprávě se "
            "neukáže – vyberte hodnoty z článku nebo vlastní hodnoty, nebo v otázce Kdy má "
            "zpráva upozornit napište hranici číslem."]


# --- 3. je změna skutečná -----------------------------------------------------------------------------

def own_estimate(metric, user) -> dict | None:
    """
    Chyba měření z vlastních opakovaných měření (posledních 365 dní, odstup do 14 dnů): hodnota
    a text, nebo proč ještě nejde. Jen v laboratoři; zvenku None.
    """
    from datetime import timedelta

    from django.utils import timezone

    from apps.analytics import reliability
    from apps.core import entrance
    from apps.subjects.models import Subject

    if entrance.is_outer():
        return None
    today = timezone.localdate()
    start = today - timedelta(days=365)
    results = reliability.estimate(metric, Subject.objects.for_user(user), start, today)
    # obecná hodnota jen z měření bez strany a režimu; ostatní spočítá podrobná stránka
    result = next((r for r in results if r["combo"] in (("B", "", None, ""), ("", "", None, ""))),
                  None)
    if result is None or not result["ok"]:
        people = result["n_subjects"] if result else 0
        return {"ok": False, "people": people, "needed": reliability.MIN_SUBJECTS,
                "sides": bool(results) and result is None}
    d = metric.decimals + 1
    return {"ok": True, "value": round(result["mdc90"], d), "te": round(result["te"], d),
            "people": result["n_subjects"], "warnings": result["warnings"],
            "source": reliability.source_text(result, level=90, group="všichni sportovci",
                                              date_from=start, date_to=today, metric=metric)}


def change_state(metric, user) -> dict:
    """Možnosti chyby měření: co platí teď, z článků, z našich měření, vlastní."""
    from . import thresholds

    unit = _unit(metric)
    current = thresholds.general(metric, "mdc")
    options = []
    if current is not None:
        options.append(Choice("soucasna", f"{cz(current.value)}{unit}", source=current.source,
                              checked=True, note="platí teď"))
    proposals = (ChangeThreshold.objects.filter(metric=metric, kind="mdc",
                                                status=ChangeThreshold.Status.PROPOSED)
                 .select_related("sport", "article").order_by("pk"))
    for item in proposals:
        if item.is_general:
            who = f" ({item.proposed_by_name})" if item.proposed_by_name else ""
            options.append(Choice(f"hodnota-{item.pk}", f"{cz(item.value)}{unit}",
                                  source=item.source_label, note=f"návrh{who}", record=item))
    for found in findings.for_metric(metric, user, parts=(RELIABILITY,)):
        if found.ready:
            who = found.item.get("populace") or found.article.population_text()
            options.append(Choice(
                f"nalez-{found.article.pk}-{found.key}", f"{cz(found.item['mdc'])}{unit}",
                source=found.article.short_cite, quote=found.quote, found=found,
                note=", ".join(filter(None, [found.item.get("vypocet"), who, *found.notes]))))
    estimate = own_estimate(metric, user)
    if not any(o.checked for o in options) and options:
        options[0].checked = True
    groups = [g for g in (ChangeThreshold.objects.filter(
        metric=metric, kind="mdc", status=ChangeThreshold.Status.ACTIVE).select_related("sport"))
        if not g.is_general]
    return {"options": options, "estimate": estimate, "groups": groups,
            "default": next((o.value for o in options if o.checked),
                            "data" if estimate and estimate["ok"] else "rucne")}


@transaction.atomic
def save_change(metric, user, post) -> str:
    from . import thresholds

    chosen = post.get("zmena") or ""
    state = change_state(metric, user)
    option = next((o for o in state["options"] if o.value == chosen), None)
    unit = _unit(metric)
    if option is not None:
        if option.found is not None:
            findings.use(option.found, user)
        elif option.record is not None:
            thresholds.activate(option.record, user=user, reason=FROM_QUESTION["zmena"])
        return f"Chyba měření: {option.title}."
    if chosen == "data" and state["estimate"] and state["estimate"]["ok"]:
        made = state["estimate"]
        thresholds.set_value(metric, "mdc", made["value"], user=user, mdc_level=90,
                             typical_error=made["te"], sample_size=made["people"],
                             source_kind=ChangeThreshold.SourceKind.OWN_DATA,
                             citation=made["source"], reason=FROM_QUESTION["zmena"])
        return f"Chyba měření z našich měření: {cz(made['value'])}{unit}."
    if chosen == "rucne":
        value = findings._number(post, "mdc", "chybu měření", required=True)
        if value <= 0:
            raise SetupError("Chyba měření musí být větší než nula.")
        source = " ".join((post.get("odkud") or "").split())[:300]
        thresholds.set_value(metric, "mdc", float(value), user=user,
                             source_kind=ChangeThreshold.SourceKind.EXPERT,
                             citation=source, reason=FROM_QUESTION["zmena"])
        return f"Chyba měření: {cz(value)}{unit}."
    raise SetupError("Vyberte, odkud chyba měření je, nebo dejte Přeskočit.")


# --- 4. kdy upozornit a co doporučit --------------------------------------------------------------------

def alert_state(metric, user, *, editing: str = "") -> dict:
    """
    Upozornění, která výsledek má (platná a návrhy), a předvyplněná věta: upravované pravidlo,
    jinak první nepoužitá hranice a doporučení z článků (i u „Přidat další“, editing="nove").
    """
    from apps.rules import rights, simple

    rules = simple.about(metric, user.organization)
    for rule in rules:
        rule.editable = rights.may_edit_rule(user, rule)
        rule.words = simple.words(metric, rule.sentence) if rule.sentence is not None else ""
        rule.article = next((link.article for link in rule.rule_articles.all()), None)
    active = [r for r in rules if r.is_active]
    edited = next((r for r in rules if str(r.pk) == editing and r.editable
                   and r.sentence is not None), None)
    found = [f for f in findings.for_metric(metric, user, parts=(LIMITS, INSIGHTS)) if f.ready]
    limits = [f for f in found if f.part == LIMITS]
    advice = [f for f in found if f.part == INSIGHTS and f.question == ALERT]
    form = {"op": "<" if metric.direction != "lower" else ">", "value": "", "text": "",
            "source": "", "limit": None, "rule": None}
    if edited is not None:
        form.update(op=edited.sentence.op, value=cz(edited.sentence.value),
                    text=edited.recommendation_template, source=edited.experience, rule=edited,
                    kind=edited.sentence.kind)
    elif not active or editing == "nove":
        text = " ".join(f.title for f in advice[:1])
        limit = next((f for f in limits if f.item.get("druh") in (None, "", "hodnota")), None)
        if limit is not None:
            form.update(op=limit.item["operator"], value=cz(limit.item["prah"]), limit=limit)
            text = limit.item.get("doporuceni") or text
        elif text and findings.worse_possible(metric):
            form["op"] = simple.WORSE
        form["text"] = text
    return {"rules": rules, "active": active, "form": form, "limits": limits, "advice": advice,
            "proposals": [r for r in rules if not r.is_active],
            "worse": findings.worse_possible(metric), "operators": _operators(metric, form)}


def _operators(metric, form: dict) -> list[tuple[str, str]]:
    from apps.rules import simple

    out = [("<", "je menší než"), (">", "je větší než")]
    if form["op"] in ("<=", ">="):
        out.append((form["op"], simple.OPERATOR_WORDS[form["op"]]))
    if findings.worse_possible(metric) or form["op"] == simple.WORSE:
        out.append((simple.WORSE, "je horší než běžné rozmezí"))
    return out


def _sentence(metric, post, base=None):
    from apps.rules import simple

    text = " ".join((post.get("doporuceni") or "").split())[:1000]
    if problem := simple.problem_with(text):
        raise SetupError(problem)
    op = post.get("operator") or ""
    if op == simple.WORSE:
        if not findings.worse_possible(metric):
            raise SetupError("„Horší než běžné rozmezí“ potřebuje hodnoty z článku nebo vlastní "
                             "hodnoty z otázky Je to hodně, nebo málo?")
        return simple.Sentence(simple.WORSE, None, simple.METRIC, text)
    if op not in ("<", ">", "<=", ">="):
        raise SetupError("Vyberte, kdy má zpráva upozornit.")
    value = findings._number(post, "prah", "hranici", required=True)
    kind = base.kind if base is not None and base.op != simple.WORSE else simple.METRIC
    return simple.Sentence(op, value, kind, text)


@transaction.atomic
def save_alert(metric, user, post) -> str:
    """Nové upozornění, nebo úprava platného (nová verze pravidla, dosavadní v historii)."""
    from apps.rules import rights, simple

    source = " ".join((post.get("odkud") or "").split())[:300]
    rule = next((r for r in simple.about(metric, user.organization)
                 if str(r.pk) == (post.get("pravidlo") or "")), None)
    sentence = _sentence(metric, post, rule.sentence if rule is not None else None)
    if rule is not None:
        if rule.sentence is None or not rights.may_edit_rule(user, rule):
            raise SetupError("Tohle upozornění mění metodik, který za něj odpovídá.")
        simple.change(rule, user, metric, sentence, reason=FROM_QUESTION["upozorneni"],
                      experience=source if source else None)
        return "Upozornění je uložené."
    condition = simple.condition_of(metric, sentence)
    if not rights.may_edit(user, condition, None):
        raise SetupError("Upozornění zapisuje metodik produktu.")
    same = next((r for r in simple.about(metric, user.organization, statuses=("platna",))
                 if r.condition == condition), None)
    if same is not None:
        raise SetupError("Stejné upozornění už výsledek má – upravte ho v seznamu nad větou.")
    found = _limit_from(metric, user, post)
    if found is not None and (found.item["operator"], found.item["prah"]) == (
            sentence.op, sentence.value):
        found.item["doporuceni"] = sentence.recommendation
        findings.use(found, user)
    else:
        simple.create(user, metric, sentence, reason=FROM_QUESTION["upozorneni"],
                      experience=source or "Zkušenost laboratoře")
        findings.clear_no_alert(metric)
    return "Upozornění je nastavené."


def _limit_from(metric, user, post):
    key = post.get("nalez") or ""
    return next((f for f in findings.for_metric(metric, user, parts=(LIMITS,))
                 if f.ready and f.key == key), None) if key else None


@transaction.atomic
def set_no_alert(metric, user) -> str:
    """Vědomě bez upozornění – otázka je zodpovězená, zpráva na nic neupozorní."""
    from apps.rules import simple

    if simple.about(metric, user.organization, statuses=("platna",)):
        raise SetupError("Výsledek upozornění má. Nejdřív ho v seznamu zrušte.")
    metric.no_alert = True
    metric.save(update_fields=["no_alert", "updated_at"])
    return "Zpráva u výsledku na nic neupozorní."


def decide_rule(metric, user, pk: str, action: str) -> str:
    """Zrušit platné upozornění, přijmout nebo odmítnout návrh."""
    from apps.rules import rights, simple, versions

    rule = next((r for r in simple.about(metric, user.organization) if str(r.pk) == pk), None)
    if rule is None:
        raise SetupError("Tohle upozornění už tu není.")
    if not rights.may_edit_rule(user, rule):
        raise SetupError("Tohle upozornění mění metodik, který za něj odpovídá.")
    try:
        if action == "zrusit":
            versions.retire(rule, user=user, reason="Zrušeno u výsledku v otázce Kdy má zpráva "
                                                    "upozornit?")
            return f"Upozornění „{rule.name}“ je zrušené."
        if action == "prijmout":
            versions.activate(rule, user=user, reason=FROM_QUESTION["upozorneni"])
            findings.clear_no_alert(metric)
            return f"Upozornění „{rule.name}“ platí."
        versions.reject(rule, user=user, reason="Odmítnuto u výsledku.")
        return f"Návrh „{rule.name}“ je odmítnutý."
    except versions.VersionError as exc:
        raise SetupError(str(exc)) from exc


ERRORS = (SetupError, FindingError)
