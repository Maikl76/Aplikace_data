"""
Čtyři otázky u výsledku – co se nabídne a co se uloží (docs/metodika.md).

Stránka výsledku (apps/catalog/result_views.py) se ptá:

1. **Co to číslo znamená?** – věta pro klienta; když chybí, nabídne se návrh z katalogu nebo
   z článku;
2. **Je to hodně, nebo málo?** – s kým výsledek srovnat, i víc najednou: hodnoty z článků,
   vlastní hodnoty laboratoře, naši klienti. Co je zaškrtnuté, to platí;
3. **Je změna skutečná?** – jedna chyba měření: z článku, z našich měření, nebo zapsaná;
4. **Kdy má zpráva upozornit a co doporučit?** – věta „Když je … menší než …“, i víc upozornění,
   nebo vědomě bez upozornění.

Ukládá se do záznamů, které zpráva používá odjakživa (popis pro klienta, normy, MDC, pravidla),
takže mají historii: kdo, kdy a proč (Podrobnosti a historie). Kdo za výsledek odpovídá,
rozhoduje sám (thresholds.may_decide).

``sport`` = Pro koho: None odpovídá za všechny, jinak jen za klienty toho sportu. Věta pro
klienta je vždycky jedna pro všechny.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Q

from apps.evidence import findings
from apps.evidence.findings import GROUPS, INSIGHTS, LIMITS, RELIABILITY, FindingError, cz

from .answers import ALERT, MEANING
from .models import ChangeThreshold, MetricDef, Norm, Protocol, ReviewStatus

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


def sports_with_own(metric, user) -> list:
    """Sporty, které u výsledku mají (nebo mají navrženou či nalezenou v článku) vlastní hodnotu."""
    from apps.rules import simple

    from .thresholds import user_sports

    live = (ReviewStatus.ACTIVE, ReviewStatus.PROPOSED)
    ids = {r.applies_to_sport_id for r in simple.about(metric, user.organization)}
    for model in (Norm, ChangeThreshold):
        ids |= set(model.objects.filter(metric=metric, status__in=live)
                   .values_list("sport_id", flat=True))
    ids |= {f.sport.pk for f in findings.for_metric(metric, user, parts=(GROUPS,))
            if f.ready and f.sport is not None}
    return [s for s in user_sports(user) if s.pk in ids]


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


def may_edit_texts(user, record) -> bool:
    """
    Texty u výsledku a testu (``record``) doplní každý metodik, kterého se týkají: metodik
    produktu a metodik sportu u testů z balíčků svých sportů (čtou je jeho klienti a trenéři).
    """
    from apps.core import access

    from . import protocol_setup
    from .steps import battery_tests

    is_test = isinstance(record, Protocol)
    if protocol_setup.can_edit(user) and (
            access.test_allowed(user, record) if is_test else access.metric_allowed(user, record)):
        return True
    return protocol_setup.can_edit_sports(user) and bool(
        {record.pk} & battery_tests(user) if is_test else
        MetricDef.objects.filter(pk=record.pk,
                                 protocol_metrics__protocol__in=battery_tests(user)).exists())


def described_tests(metric) -> list[Protocol]:
    """Testy, které výsledek měří – klient si přečte, jak probíhají; kde je hlavní, ty první."""
    links = sorted(metric.protocol_metrics.select_related("protocol"),
                   key=lambda pm: (not pm.is_primary, pm.protocol.name))
    return list(dict.fromkeys(pm.protocol for pm in links if pm.protocol.is_active))


def _words(text) -> str:
    return " ".join((text or "").split())[:MAX_TEXT]


def text_mark(text: str) -> str:
    """Otisk textu při otevření stránky – pozná se podle něj, že ho mezitím změnil někdo jiný."""
    return hashlib.sha256(_words(text).encode("utf-8")).hexdigest()[:16]


def _typed(post, name: str, current: str) -> str:
    """
    Text z pole. Kdo má stránku otevřenou déle, starším textem nepřepíše, co mezitím uložil
    kolega: nezměněné pole nechá jeho text, změněné ohlásí a napíše, co platí teď.
    """
    text, base = _words(post.get(name)), post.get(f"{name}_otisk")
    if text == _words(current) or base and text_mark(text) == base:
        return current
    if base and text_mark(current) != base:
        raise SetupError(f"Text mezitím uložil někdo jiný a zní teď: „{_words(current)}“. Váš "
                         "zůstal v poli, zkontrolujte ho a uložte znovu.")
    return text


def save_meaning(metric, user, post) -> str:
    """Věta pro klienta, a když je formulář má, i věta pro trenéra a jak probíhá test."""
    fields = [("popis", metric, "athlete_text"), ("trener", metric, "coach_text")] + [
        (f"test_{test.pk}", test, "athlete_text") for test in described_tests(metric)
        if may_edit_texts(user, test)]
    if not _words(post.get("popis")):
        raise SetupError("Napište větu, nebo dejte Přeskočit.")
    changed = [(record, attr, text) for name, record, attr in fields if name in post
               and (text := _typed(post, name, getattr(record, attr))) != getattr(record, attr)]
    for record, attr, text in changed:
        setattr(record, attr, text)
        record.save(update_fields=[attr, "updated_at"])
    return "Věta pro klienta je uložená."


def suggest_texts(metric, user) -> dict:
    """Návrh vět modelem: {"popis", "trener", "test_<pk>"}; neuloží se, metodik ho zkontroluje."""
    from . import client_texts

    tests = [t for t in described_tests(metric) if may_edit_texts(user, t)]
    try:
        found = client_texts.suggest([(metric, [t.name for t in tests])], tests)
    except client_texts.SuggestError as exc:
        raise SetupError(f"Model větu nenavrhl: {exc}") from exc
    words = found["ukazatele"].get(metric.code) or {}
    return {"popis": words.get("sportovec") or "", "trener": words.get("trener") or "",
            **{f"test_{t.pk}": (found["testy"].get(t.code) or {}).get("sportovec") or ""
               for t in tests}}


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


def _values_of(norm) -> tuple:
    return norm.scope_key, norm.mean, norm.sd, tuple(sorted((norm.percentiles or {}).items()))


def compare_state(metric, user, sport=None) -> Compare:
    """Co jde vybrat: hodnoty z článků, vlastní hodnoty laboratoře, naši klienti."""
    unit = _unit(metric)
    rows = [n for n in Norm.objects.filter(
        _shared(user), metric=metric, sport=sport,
        status__in=[Norm.Status.ACTIVE, Norm.Status.PROPOSED])
        .select_related("sport", "article").order_by("pk") if n.is_usable]
    rows.sort(key=lambda n: n.status != Norm.Status.ACTIVE)
    out = Compare(literature=[_norm_choice(n, metric, user) for n in rows if not n.lab_value],
                  lab=[_norm_choice(n, metric, user) for n in rows if n.lab_value],
                  own=own_state(metric, user))
    known = {_values_of(n) for n in rows}
    for found in findings.for_metric(metric, user, parts=(GROUPS,)):
        # hodnoty jiného sportu patří pod něj; bez sportu jde vybrat pro všechny i jen pro tenhle
        if found.problem or found.sport not in (None, sport):
            continue
        found.sport = sport
        draft = Norm(metric=metric, **findings._norm_fields(found))
        if _values_of(draft) in known:            # tytéž hodnoty už jsou v nabídce jako norma
            continue
        choice = Choice(f"nalez-{found.article.pk}-{found.key}", group_title(draft, unit),
                        source=found.article.short_cite, quote=found.quote, found=found,
                        scope=draft.scope_key, note=", ".join(
                            n.removesuffix(", platí pro všechny klienty") if sport else n
                            for n in found.notes))
        if not findings.may_decide(user, found):
            choice.note = ("zaškrtnutím navrhnete, rozhodne "
                           + findings.who_decides(user, metric, sport))
        out.literature.append(choice)
    return out


def own_state(metric, user) -> dict:
    """„Naši klienti“: zapnuto? kolik lidí zatím je (jen v laboratoři – zvenku se nečte)."""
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
def save_comparisons(metric, user, post, sport=None) -> list[str]:
    """
    Zaškrtnuté platí, odškrtnuté přestane (v historii zůstane), nově zapsané vlastní hodnoty
    začnou platit. Vrací upozornění pro uživatele.
    """
    from . import norms

    state = compare_state(metric, user, sport)
    chosen = set(post.getlist("srovnani"))
    own = "nasi" in chosen and state.own["enabled"]
    typed = "vlastni" in chosen
    picked = _picked(state, chosen)
    # sport se odškrtnutím všeho vrátí ke společným hodnotám
    checked = [c for c in state.literature + state.lab if c.checked and (c.locked or sport)]
    if not (picked or checked or own or typed):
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
            findings.use(choice.found, user, sport=sport)
        elif not choice.checked and not choice.locked:
            norms.activate(choice.record, user=user, reason=FROM_QUESTION["srovnani"])
    if typed:
        _save_lab_values(metric, user, post, fields, sport)
    if sport is None and metric.own_data != own:         # naši klienti jsou volba pro všechny
        metric.own_data = own
        metric.save(update_fields=["own_data", "updated_at"])
    return _broken_alerts(metric, user)


def _save_lab_values(metric, user, post, fields: dict, sport=None) -> Norm:
    from . import norms

    if not norms.may_decide(user, metric, sport):
        raise SetupError("Vlastní hodnoty laboratoře zapisuje metodik produktu, pro sport jeho "
                         "metodik.")
    source = " ".join((post.get("odkud") or "").split())[:300]
    norm = norms.propose(
        metric, user=user, organization=user.organization, lab_value=True, sport=sport,
        sex=fields["pohlavi"],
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

def own_estimate(metric, user, sport=None) -> dict | None:
    """
    Chyba měření z vlastních opakovaných měření (posledních 365 dní, odstup do 14 dnů), u sportu
    jen z jeho klientů: hodnota a text, nebo proč ještě nejde. Jen v laboratoři; zvenku None.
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
    people = Subject.objects.for_user(user)
    results = reliability.estimate(metric, people if sport is None else people.filter(sport=sport),
                                   start, today)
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
            "source": reliability.source_text(result, level=90,
                                              group=sport.phrase if sport else "všichni klienti",
                                              date_from=start, date_to=today, metric=metric)}


def change_state(metric, user, sport=None) -> dict:
    """Možnosti chyby měření: co platí teď, z článků, z našich měření, vlastní."""
    from . import thresholds
    from .threshold_views import sport_value

    unit = _unit(metric)
    general, own = thresholds.general(metric, "mdc"), sport_value(metric, "mdc", sport)
    current = general if sport is None else own
    options = []
    if current is not None:
        options.append(Choice("soucasna", f"{cz(current.value)}{unit}", checked=True,
                              source=current.source if sport is None else current.source_label,
                              note="platí teď"))
    if sport is not None and general is not None:
        options.append(Choice("spolecna", f"Společná hodnota {cz(general.value)}{unit}",
                              source=general.source, checked=own is None, record=own,
                              note="platí teď" if own is None else "jako u ostatních sportů"))
    proposals = (ChangeThreshold.objects.filter(metric=metric, kind="mdc", sport=sport,
                                                status=ChangeThreshold.Status.PROPOSED)
                 .select_related("sport", "article").order_by("pk"))
    for item in proposals:
        if item.specificity == (1 if sport else 0):
            who = f" ({item.proposed_by_name})" if item.proposed_by_name else ""
            options.append(Choice(f"hodnota-{item.pk}", f"{cz(item.value)}{unit}",
                                  source=item.source_label, note=f"návrh{who}", record=item))
    taken = {o.title for o in options}
    for found in findings.for_metric(metric, user, parts=(RELIABILITY,)):
        # co platí jinde (pro všechny, pro jiný sport), jde vybrat i tady
        if not found.problem and f"{cz(found.item['mdc'])}{unit}" not in taken:
            who = found.item.get("populace") or found.article.population_text()
            options.append(Choice(
                f"nalez-{found.article.pk}-{found.key}", f"{cz(found.item['mdc'])}{unit}",
                source=found.article.short_cite, quote=found.quote, found=found,
                note=", ".join(filter(None, [found.item.get("vypocet"), who, *found.notes]))))
    estimate = own_estimate(metric, user, sport)
    if not any(o.checked for o in options) and options:
        options[0].checked = True
    groups = [g for g in (ChangeThreshold.objects.filter(
        metric=metric, kind="mdc", status=ChangeThreshold.Status.ACTIVE).select_related("sport"))
        if not g.is_general and (sport is None or g.sport_id == sport.pk and g.specificity > 1)]
    return {"options": options, "estimate": estimate,
            "groups": [f"{g.scope_label} ({cz(g.value)}{unit})" for g in groups],
            "default": next((o.value for o in options if o.checked),
                            "data" if estimate and estimate["ok"] else "rucne")}


@transaction.atomic
def save_change(metric, user, post, sport=None) -> str:
    from . import thresholds

    chosen = post.get("zmena") or ""
    state = change_state(metric, user, sport)
    option = next((o for o in state["options"] if o.value == chosen), None)
    unit = _unit(metric)
    if option is not None:
        if option.found is not None:
            findings.use(option.found, user, sport=sport)
        elif option.value == "spolecna":
            if option.record is not None:          # sport se vrací ke společné hodnotě
                thresholds.retire(option.record, user=user, reason=FROM_QUESTION["zmena"])
        elif option.record is not None:
            thresholds.activate(option.record, user=user, reason=FROM_QUESTION["zmena"])
        return f"Chyba měření: {option.title}."
    if chosen == "data" and state["estimate"] and state["estimate"]["ok"]:
        made = state["estimate"]
        thresholds.set_value(metric, "mdc", made["value"], user=user, sport=sport, mdc_level=90,
                             typical_error=made["te"], sample_size=made["people"],
                             source_kind=ChangeThreshold.SourceKind.OWN_DATA,
                             citation=made["source"], reason=FROM_QUESTION["zmena"])
        return f"Chyba měření z našich měření: {cz(made['value'])}{unit}."
    if chosen == "rucne":
        value = findings._number(post, "mdc", "chybu měření", required=True)
        if value <= 0:
            raise SetupError("Chyba měření musí být větší než nula.")
        source = " ".join((post.get("odkud") or "").split())[:300]
        thresholds.set_value(metric, "mdc", float(value), user=user, sport=sport,
                             source_kind=ChangeThreshold.SourceKind.EXPERT,
                             citation=source, reason=FROM_QUESTION["zmena"])
        return f"Chyba měření: {cz(value)}{unit}."
    raise SetupError("Vyberte, odkud chyba měření je, nebo dejte Přeskočit.")


# --- 4. kdy upozornit a co doporučit --------------------------------------------------------------------

def _alerts(metric, user, sport, **kwargs) -> list:
    """Upozornění pro všechny, u sportu i jeho vlastní; ostatních sportů se otázka netýká."""
    from apps.rules import simple

    return [r for r in simple.about(metric, user.organization, **kwargs)
            if r.applies_to_sport_id in (None, getattr(sport, "pk", None))]


def alert_state(metric, user, sport=None, *, editing: str = "") -> dict:
    """
    Upozornění, která výsledek má (platná a návrhy), a předvyplněná věta: upravované pravidlo,
    jinak první nepoužitá hranice a doporučení z článků (i u „Přidat další“, editing="nove").
    """
    from apps.rules import rights, simple

    scope = getattr(sport, "pk", None)
    rules = [r for r in _alerts(metric, user, sport) if r.is_active
             or r.applies_to_sport_id == scope]
    for rule in rules:          # společné upozornění se mění pro všechny, ne z jednoho sportu
        rule.editable = rule.applies_to_sport_id == scope and rights.may_edit_rule(user, rule)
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
def save_alert(metric, user, post, sport=None) -> str:
    """Nové upozornění, nebo úprava platného (nová verze pravidla, dosavadní v historii)."""
    from apps.rules import rights, simple

    source = " ".join((post.get("odkud") or "").split())[:300]
    rule = next((r for r in _alerts(metric, user, sport)
                 if str(r.pk) == (post.get("pravidlo") or "")), None)
    sentence = _sentence(metric, post, rule.sentence if rule is not None else None)
    if rule is not None:
        if (rule.sentence is None or rule.applies_to_sport_id != getattr(sport, "pk", None)
                or not rights.may_edit_rule(user, rule)):
            raise SetupError("Tohle upozornění mění metodik, který za něj odpovídá.")
        simple.change(rule, user, metric, sentence, reason=FROM_QUESTION["upozorneni"],
                      experience=source if source else None)
        return "Upozornění je uložené."
    condition = simple.condition_of(metric, sentence)
    if not rights.may_edit(user, condition, getattr(sport, "pk", None)):
        raise SetupError("Upozornění zapisuje metodik produktu, pro sport jeho metodik.")
    same = next((r for r in _alerts(metric, user, sport, statuses=("platna",))
                 if r.condition == condition), None)
    if same is not None:
        raise SetupError("Stejné upozornění už výsledek má – upravte ho v seznamu nad větou.")
    found = _limit_from(metric, user, post)
    if found is not None and (found.item["operator"], found.item["prah"]) == (
            sentence.op, sentence.value):
        found.item["doporuceni"] = sentence.recommendation
        findings.use(found, user, sport=sport)
    else:
        simple.create(user, metric, sentence, reason=FROM_QUESTION["upozorneni"],
                      experience=source or "Zkušenost laboratoře", sport=sport)
        if sport is None:
            findings.clear_no_alert(metric)
    return "Upozornění je nastavené."


def _limit_from(metric, user, post):
    key = post.get("nalez") or ""
    return next((f for f in findings.for_metric(metric, user, parts=(LIMITS,))
                 if f.ready and f.key == key), None) if key else None


@transaction.atomic
def set_no_alert(metric, user) -> str:
    """Vědomě bez upozornění – otázka je zodpovězená, zpráva na nic neupozorní."""
    if _alerts(metric, user, None, statuses=("platna",)):
        raise SetupError("Výsledek upozornění má. Nejdřív ho v seznamu zrušte.")
    metric.no_alert = True
    metric.save(update_fields=["no_alert", "updated_at"])
    return "Zpráva u výsledku na nic neupozorní."


def decide_rule(metric, user, pk: str, action: str, sport=None) -> str:
    """Zrušit platné upozornění, přijmout nebo odmítnout návrh."""
    from apps.rules import rights, simple, versions

    rule = next((r for r in simple.about(metric, user.organization) if str(r.pk) == pk
                 and r.applies_to_sport_id == getattr(sport, "pk", None)), None)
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
            if sport is None:
                findings.clear_no_alert(metric)
            return f"Upozornění „{rule.name}“ platí."
        versions.reject(rule, user=user, reason="Odmítnuto u výsledku.")
        return f"Návrh „{rule.name}“ je odmítnutý."
    except versions.VersionError as exc:
        raise SetupError(str(exc)) from exc


ERRORS = (SetupError, FindingError)
