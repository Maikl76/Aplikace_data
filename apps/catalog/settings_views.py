"""
Nastavení testování mimo testy samotné: MDC u ukazatelů (se zdrojem hodnoty)
a profily importu vestavěných přístrojů (které sloupce exportu jsou které
ukazatele). Obojí bývalo jen v administraci; tady má jeden formulář
a nápovědu, co a proč.
"""

import hashlib
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.core import access, modules
from apps.core.audit import record
from apps.core.models import AuditLog

from . import protocol_setup as setup
from . import thresholds
from .models import (
    ChangeThreshold,
    DeviceFormat,
    ImportColumn,
    ImportProfile,
    MetricDef,
    Protocol,
)
from .steps import battery_tests, catalog_status

BLANK_ROWS = 2


def _number(text):
    """„1,5“ i „1.5“ → 1.5; prázdné → None; nesmysl → ValueError."""
    text = (text or "").strip().replace(",", ".").replace(" ", "")
    return float(text) if text else None


def _denied(request, reason):
    return render(request, "core/odepreno.html", {"duvod": reason}, status=403)


def _shared(user):
    return Q(organization__isnull=True) | Q(organization=user.organization)


# --- MDC u ukazatelů ------------------------------------------------------------------

def _metric_rows(user, sport=None):
    """
    Ukazatele testů v balíčcích (klíčové první) a ostatní ukazatele katalogu.
    ``sport`` = pro koho se pracuje: u každého ukazatele hodnota přímo pro sport
    (jinak obecná pro informaci); bez sportu obecné hodnoty.
    """
    status = catalog_status(user)
    rows = {}
    for protocol in sorted(status["protocols"].values(), key=lambda p: p.name):
        for pm in protocol.protocol_metrics.all():
            row = rows.setdefault(pm.metric.pk, {"metric": pm.metric, "tests": [], "key": False})
            row["tests"].append(protocol.name)
            row["key"] = row["key"] or pm.is_primary
    in_batteries = sorted(rows.values(), key=lambda r: (not r["key"], r["metric"].name))
    others = [{"metric": m, "tests": [], "key": False}
              for m in MetricDef.objects.filter(_shared(user), is_active=True).order_by("name")
              if m.pk not in rows]
    # rozhoduje ten, kdo za oblast odpovídá: o hodnotě pro sport metodik sportu,
    # o obecné správce nebo metodik odpovědný za produkt
    groups, proposals = _threshold_counts()
    own = {}
    if sport is not None:
        for item in ChangeThreshold.objects.filter(sport=sport,
                                                   status=ChangeThreshold.Status.ACTIVE):
            if item.specificity == 1:
                own[(item.metric_id, item.kind)] = item
    for row in in_batteries + others:
        metric = row["metric"]
        row["editable"] = thresholds.may_decide(user, metric, sport)
        row["groups"] = groups.get(metric.pk, 0)
        row["proposals"] = proposals.get(metric.pk, 0)
        if sport is None:
            row["mdc"], row["swc"], row["source"] = metric.mdc, metric.swc, metric.mdc_source
            row["mdc_general"] = row["swc_general"] = None
        else:
            mdc, swc = own.get((metric.pk, "mdc")), own.get((metric.pk, "swc"))
            row["mdc"] = mdc.value if mdc else None
            row["swc"] = swc.value if swc else None
            row["source"] = mdc.source_label if mdc else ""
            row["mdc_general"], row["swc_general"] = metric.mdc, metric.swc
    return status, in_batteries, others


def _threshold_counts() -> tuple[dict, dict]:
    """Kolik má ukazatel platných hodnot pro skupiny a kolik návrhů čeká."""
    from collections import Counter

    groups, proposals = Counter(), Counter()
    for item in ChangeThreshold.objects.filter(
            status__in=[ChangeThreshold.Status.ACTIVE, ChangeThreshold.Status.PROPOSED]):
        if item.status == ChangeThreshold.Status.PROPOSED:
            proposals[item.metric_id] += 1
        elif not item.is_general:
            groups[item.metric_id] += 1
    return groups, proposals


@login_required
def mdc_settings(request):
    """MDC a SWC ke každému ukazateli, vždy se zdrojem hodnoty – pro zvolený sport, nebo obecně."""
    from .threshold_views import context_for

    context = context_for(request, general=True)
    sport = context["sport"]
    can_edit = thresholds.may_propose(request.user)
    status, in_batteries, others = _metric_rows(request.user, sport)
    if request.method == "POST":
        if not can_edit:
            return _denied(request, "MDC a SWC doplňuje správce nebo metodik (nastavení testů "
                                    "nebo sportů)." + access.HINT)
        wanted = request.POST.get("pro", "")
        if wanted and (sport is None or str(sport.pk) != wanted):
            messages.error(request, "Tento sport není ve vašem rozsahu – nic se neuložilo.")
            return redirect("mdc_settings")
        problems, changed = [], 0
        with transaction.atomic():
            for row in in_batteries + others:
                if not row["editable"]:
                    continue
                m = row["metric"]
                # Tady se jen doplňuje chybějící hodnota (obecná, nebo pro zvolený sport).
                # Platnou hodnotu mění stránka ukazatele – s odůvodněním a historií.
                try:
                    mdc = _number(request.POST.get(f"mdc_{m.pk}")) if row["mdc"] is None else None
                    swc = _number(request.POST.get(f"swc_{m.pk}")) if row["swc"] is None else None
                except ValueError:
                    problems.append(f"{m.name}: MDC a SWC musí být číslo – neuloženo.")
                    continue
                source = request.POST.get(f"zdroj_{m.pk}", "").strip()[:300]
                if mdc is not None and not source:
                    problems.append(f"{m.name}: k hodnotě MDC doplňte zdroj – neuloženo.")
                    continue
                if mdc is not None:
                    thresholds.set_value(m, "mdc", mdc, user=request.user, sport=sport,
                                         source_kind=_source_kind(source), citation=source)
                if swc is not None:
                    thresholds.set_value(m, "swc", swc, user=request.user, sport=sport,
                                         source_kind=_source_kind(source) if source
                                         else ChangeThreshold.SourceKind.EXPERT,
                                         citation=source)
                if mdc is not None or swc is not None:
                    changed += 1
        record(request, AuditLog.Action.UPDATE, request.user.organization or request.user,
               nastaveni="mdc", zmeneno=changed, pro=sport.name if sport else "obecné")
        for problem in problems:
            messages.warning(request, problem)
        where = f" pro {sport.phrase}" if sport else ""
        messages.success(request, f"Uloženo{where}, změněné ukazatele: {changed}." if changed
                         else "Uloženo, beze změn.")
        return redirect(reverse("mdc_settings") + (f"?pro={sport.pk}" if sport else ""))
    return render(request, "catalog/mdc.html", {
        "rows": in_batteries, "others": others, "can_edit": can_edit, **context,
        "any_editable": any(r["editable"] for r in in_batteries + others),
        "key_total": len(status["key_metrics"]), "key_missing": len(status["no_mdc"]),
        "mdc_only": modules.mdc_only(),
    })


def _source_kind(text: str) -> str:
    """Zdroj z přehledu MDC: vlastní reliabilita, nebo literatura."""
    own = re.search(r"vlastn|reliabilit[ay]\s+ftvs|naše|naši", text or "", re.IGNORECASE)
    return ChangeThreshold.SourceKind.OWN_STUDY if own else ChangeThreshold.SourceKind.LITERATURE


# --- MDC z vlastních dat ---------------------------------------------------------------

def _estimate_params(request, user):
    """Skupina (tým, sport, všichni v rozsahu účtu), období a největší odstup měření."""
    from datetime import date, timedelta

    from django.utils import timezone

    from apps.subjects.models import Sport, Subject, Team

    params = request.POST if request.method == "POST" else request.GET
    teams = list(Team.objects.for_user(user).select_related("sport").order_by("name"))
    sports = list(Sport.objects.for_user(user).order_by("name"))
    group = params.get("skupina", "")
    subjects = Subject.objects.for_user(user)
    label = "všichni klienti"
    if group.startswith("tym-"):
        team = next((t for t in teams if f"tym-{t.pk}" == group), None)
        if team is not None:
            subjects, label = subjects.filter(team=team), f"tým {team.name}"
    elif group.startswith("sport-"):
        sport = next((sp for sp in sports if f"sport-{sp.pk}" == group), None)
        if sport is not None:
            subjects, label = subjects.filter(sport=sport), f"sport {sport.name}"
    today = timezone.localdate()
    try:
        date_to = date.fromisoformat(params.get("do", "")) if params.get("do") else today
        date_from = (date.fromisoformat(params.get("od", "")) if params.get("od")
                     else date_to - timedelta(days=365))
    except ValueError:
        date_from, date_to = today - timedelta(days=365), today
    if date_from > date_to:
        date_from, date_to = date_to, date_from
    try:
        max_gap = min(max(int(params.get("odstup", "") or 14), 1), 365)
    except ValueError:
        max_gap = 14
    return {"team_choices": [(f"tym-{t.pk}", t.name + (f" ({t.sport.name})" if t.sport else ""))
                             for t in teams],
            "sport_choices": [(f"sport-{sp.pk}", sp.name) for sp in sports],
            "group": group, "group_label": label,
            "subjects": subjects, "date_from": date_from, "date_to": date_to,
            "max_gap": max_gap}


@login_required
def mdc_estimate(request, pk):
    """
    MDC z vlastních opakovaných měření: TE ze sousedních měřených dnů skupiny
    v období, MDC90 / MDC95 a SWC; uloží se k ukazateli i se zdrojem.
    """
    from apps.analytics import reliability

    metric = get_object_or_404(MetricDef.objects.filter(_shared(request.user)), pk=pk)
    params = _estimate_params(request, request.user)
    # odhad pro sport ukládá metodik sportu, ze všech klientů (obecný) metodik produktu
    editable = thresholds.may_decide(request.user, metric, _estimate_scope(params)["sport"])
    results = reliability.estimate(metric, params["subjects"], params["date_from"],
                                   params["date_to"], max_gap=params["max_gap"])
    if request.method == "POST":
        if not editable:
            return _denied(request, "Odhad pro sport ukládá metodik sportu, obecný (ze všech "
                                    "klientů) správce nebo metodik odpovědný "
                                    "za produkt." + access.HINT)
        chosen = next((r for r in results if r["ok"] and r["label"] == request.POST.get("kombinace", "")
                       ), None)
        level = 95 if request.POST.get("uroven") == "95" else 90
        if chosen is None:
            messages.error(request, "Z vybraných dat se MDC spočítat nedá – zkontrolujte "
                                    "skupinu, období a odstup měření.")
            return redirect(request.get_full_path())
        d = metric.decimals + 1
        source = reliability.source_text(
            chosen, level=level, group=params["group_label"], date_from=params["date_from"],
            date_to=params["date_to"], metric=metric)
        side = chosen["combo"][0] if chosen["combo"][0] in ("L", "R") else ""
        common = {"source_kind": ChangeThreshold.SourceKind.OWN_DATA, "citation": source,
                  "sample_size": chosen["n_subjects"], "side": side, **_estimate_scope(params),
                  "detail": (f"Kombinace: {chosen['label']}. " if chosen["label"] else "")
                  + f"Odstup měření nejvýš {params['max_gap']} dní."}
        reason = (f"odhad z vlastních dat ({params['group_label']}, "
                  f"{params['date_from']:%d. %m. %Y}–{params['date_to']:%d. %m. %Y})")
        saved = thresholds.set_value(metric, "mdc", round(chosen["mdc95" if level == 95
                                                                else "mdc90"], d),
                                     user=request.user, reason=reason, mdc_level=level,
                                     typical_error=round(chosen["te"], d), **common)
        if request.POST.get("swc") and chosen["swc"] is not None:
            thresholds.set_value(metric, "swc", round(chosen["swc"], d), user=request.user,
                                 reason=reason, swc_method=ChangeThreshold.SwcMethod.SD,
                                 **common)
        record(request, AuditLog.Action.UPDATE, metric, nastaveni="mdc_z_dat",
               ukazatel=metric.code, skupina=saved.scope_label,
               nove={"te": saved.typical_error, "mdc": saved.value}, zdroj=source)
        messages.success(request, f"{metric.name}: uložena MDC{level} "
                                  f"{str(saved.value).replace('.', ',')} {metric.unit} "
                                  f"z vlastních dat pro „{saved.scope_label}“. Další srovnání "
                                  "ji použijí hned.")
        return redirect(reverse("mdc_metric", args=[metric.pk]))
    scope = _estimate_scope(params)
    return render(request, "catalog/mdc_estimate.html", {
        "metric": metric, "results": results, "editable": editable, **params,
        "query": request.GET.urlencode(),
        "save_for": ChangeThreshold(metric=metric, kind="mdc", value=0, **scope).scope_label,
    })


def _estimate_scope(params) -> dict:
    """Pro koho se odhad uloží: sport skupiny (u týmu jeho sport), u všech obecně."""
    from apps.subjects.models import Sport, Team

    group = params["group"]
    sport = None
    if group.startswith("sport-") and group[6:].isdigit():
        sport = Sport.objects.filter(pk=group[6:]).first()
    elif group.startswith("tym-") and group[4:].isdigit():
        team = Team.objects.filter(pk=group[4:]).select_related("sport").first()
        sport = team.sport if team is not None else None
    return {"sport": sport}


# --- popisy pro klienta ----------------------------------------------------------------

MAX_TEXT = 600              # stejně jako věta pro klienta na stránce výsledku


def _norm(text: str) -> str:
    return " ".join((text or "").split())[:MAX_TEXT]


def _text(post, name: str) -> str:
    return _norm(post.get(name, ""))


TEXTS_DENIED = ("Popisy pro klienta doplňuje správce nebo metodik – s nastavením testů u "
                "produktů, za které odpovídá, s nastavením sportů u testů v balíčcích svých sportů."
                + access.HINT)


def _fingerprint(text: str) -> str:
    """Otisk popisu při otevření stránky – pozná, že ho mezitím uložil někdo jiný."""
    return hashlib.sha256(_norm(text).encode("utf-8")).hexdigest()[:16]


def _changed_text(post, name: str, current: str) -> tuple[str | None, bool]:
    """
    Co uložit do pole popisu: (nový text, nebo None = nechat; konflikt?).

    Ukládá se jen pole, které uživatel na stránce změnil. Kdo má stránku otevřenou
    déle, tak starším textem nepřepíše popis, který mezitím uložil kolega; když
    totéž pole změnili oba, jeho verze se neuloží a vrátí se konflikt. Formulář bez
    otisku (stránka otevřená před aktualizací aplikace) se uloží jako dřív.
    """
    text = _text(post, name)
    if text == _norm(current):
        return None, False
    base = post.get(f"{name}_otisk")
    if base is None:
        return text, False
    if _fingerprint(text) == base:            # pole neměnil – platí text kolegy
        return None, False
    if _fingerprint(current) != base:         # změnil ho mezitím i kolega
        return None, True
    return text, False


@login_required
def client_texts(request):
    """
    Co ukazatel znamená (pro klienta, pro trenéra) a jak test probíhá; návrh modelem.

    Řádky se nezakládají tady – vznikají samy z katalogu: ukazatel nebo test přidaný
    v Testy je tu hned (v první tabulce, je-li test v balíčku). Popis doplní každý
    metodik, kterého se týká: s nastavením testů u produktů, za které odpovídá,
    s nastavením sportů u testů v balíčcích svých sportů (popis čtou jeho klienti
    a trenéři). Správce vše. Text je jeden pro všechny sporty.
    """
    from apps.reports import llm
    from apps.reports.narrative import plural

    from . import client_texts as texts

    user = request.user
    tests_ok, sports_ok = setup.can_edit(user), setup.can_edit_sports(user)
    can_edit = tests_ok or sports_ok

    # metodik testů: testy v produktech, za které odpovídá, a jejich ukazatele
    my_tests = access.allowed_tests(user) if tests_ok else set()
    my_metrics = access.allowed_metrics(user) if tests_ok else set()

    def editable(pk, mine, in_battery: bool) -> bool:
        return bool((tests_ok and (mine is None or pk in mine)) or (sports_ok and in_battery))

    status, in_batteries, others = _metric_rows(user)
    # metodik sportu: jen testy v balíčcích sportů, které má v rozsahu
    battery = battery_tests(user)
    battery_metrics = {pm.metric_id for pk, p in status["protocols"].items() if pk in battery
                       for pm in p.protocol_metrics.all()}
    protocols = sorted(status["protocols"].values(), key=lambda p: p.name)
    for p in protocols:                      # testy v produktech a v balíčcích
        p.text_p, p.draft = p.athlete_text, False
        p.editable = editable(p.pk, my_tests, p.pk in battery)
        p.base_p = _fingerprint(p.athlete_text)
    for rows in (in_batteries, others):
        for row in rows:
            m = row["metric"]
            row.update(text_s=m.athlete_text, text_t=m.coach_text, draft=False,
                       editable=editable(m.pk, my_metrics, m.pk in battery_metrics),
                       base_s=_fingerprint(m.athlete_text), base_t=_fingerprint(m.coach_text))
    drafts = None

    if request.method == "POST":
        if not can_edit:
            return _denied(request, TEXTS_DENIED)
        if request.POST.get("akce") == "navrhnout":
            # jen tam, kde popis chybí a kde ho účet smí doplnit
            wanted = [(r["metric"], r["tests"]) for r in in_batteries + others
                      if r["editable"] and not (r["metric"].athlete_text and r["metric"].coach_text)]
            wanted_tests = [p for p in protocols if p.editable and not p.athlete_text]
            if not wanted and not wanted_tests:
                messages.info(request, "Všechny ukazatele a testy, které upravujete, už popis mají.")
                return redirect("client_texts")
            try:
                drafts = texts.suggest(wanted, wanted_tests)
            except texts.SuggestError as exc:
                messages.error(request, f"Model popisy nenavrhl: {exc}")
                return redirect("client_texts")
            asked = {m.pk for m, _ in wanted}
            asked_tests = {p.pk for p in wanted_tests}
            for row in in_batteries + others:
                d = drafts["ukazatele"].get(row["metric"].code)
                if d and row["metric"].pk in asked:
                    row["text_s"] = row["text_s"] or d["sportovec"]
                    row["text_t"] = row["text_t"] or d["trener"]
                    row["draft"] = True
            for p in protocols:
                d = drafts["testy"].get(p.code)
                if d and p.pk in asked_tests:
                    p.text_p, p.draft = d["sportovec"], True
            record(request, AuditLog.Action.UPDATE, user.organization or user,
                   nastaveni="popisy", navrh=len(drafts["ukazatele"]) + len(drafts["testy"]))
        else:
            changed, metric_codes, test_codes, conflicts = 0, [], [], []
            with transaction.atomic():
                for row in in_batteries + others:
                    if not row["editable"]:
                        continue
                    m, fields = row["metric"], []
                    for prefix, field, label in (("s", "athlete_text", "pro klienta"),
                                                 ("t", "coach_text", "pro trenéra")):
                        name = f"{prefix}_{m.pk}"
                        new, conflict = _changed_text(request.POST, name, getattr(m, field))
                        if conflict:
                            conflicts.append(f"{m.name} ({label}): „{_text(request.POST, name)}“")
                        elif new is not None:
                            setattr(m, field, new)
                            fields.append(field)
                    if fields:
                        m.save(update_fields=[*fields, "updated_at"])
                        changed += len(fields)
                        metric_codes.append(m.code)
                for p in protocols:
                    if not p.editable:
                        continue
                    name = f"p_{p.pk}"
                    new, conflict = _changed_text(request.POST, name, p.athlete_text)
                    if conflict:
                        conflicts.append(f"{p.name} (jak test probíhá): „{_text(request.POST, name)}“")
                    elif new is not None:
                        p.athlete_text = new
                        p.save(update_fields=["athlete_text", "updated_at"])
                        changed += 1
                        test_codes.append(p.code)
            record(request, AuditLog.Action.UPDATE, user.organization or user,
                   nastaveni="popisy", zmeneno=changed, ukazatele=metric_codes, testy=test_codes,
                   konflikty=len(conflicts))
            if changed:
                messages.success(request, f"Uloženo: {changed} "
                                 f"{plural(changed, 'popis změněn', 'popisy změněny', 'popisů změněno')}.")
            elif not conflicts:
                messages.success(request, "Uloženo, beze změn.")
            if conflicts:
                messages.warning(request, (
                    "Tento popis mezitím uložil někdo jiný, vaše verze se proto neuložila – "
                    "zkontrolujte aktuální text a případně ji vložte znovu: " if len(conflicts) == 1
                    else "Tyto popisy mezitím uložil někdo jiný, vaše verze se proto neuložily – "
                         "zkontrolujte aktuální texty a případně je vložte znovu: ")
                    + "; ".join(conflicts))
            return redirect("client_texts")

    key = list(status["key_metrics"].values())
    metric_rows = in_batteries + others
    n_metrics = sum(1 for r in metric_rows if r["editable"])
    n_tests = sum(1 for p in protocols if p.editable)
    edits_all = n_metrics == len(metric_rows) and n_tests == len(protocols)
    return render(request, "catalog/client_texts.html", {
        "rows": in_batteries, "others": others, "protocols": protocols, "can_edit": can_edit,
        "drafts": drafts, "llm_on": llm.is_enabled(),
        "key_total": len(key), "key_missing": sum(1 for m in key if not m.athlete_text),
        "edits_any": bool(n_metrics or n_tests), "edits_all": edits_all,
        "edit_scope": _edit_scope(tests_ok, sports_ok, n_metrics, n_tests, edits_all),
    })


def _edit_scope(tests_ok, sports_ok, n_metrics, n_tests, edits_all) -> str:
    """Jedna věta pod formulářem: co účet upravuje (správce a účet, který smí vše, nic)."""
    from apps.reports.narrative import plural

    if not (tests_ok or sports_ok):
        return ("Popisy doplňuje správce nebo metodik – s nastavením testů u produktů, za které "
                "odpovídá, s nastavením sportů u testů v balíčcích svých sportů.")
    if edits_all:
        return ""
    parts = " a ".join(text for ok, text in ((sports_ok, "z balíčků svých sportů"),
                                             (tests_ok, "z produktů, za které odpovídáte"))
                       if ok)
    if not (n_metrics or n_tests):
        return f"Upravit můžete ukazatele a testy {parts} – zatím tu žádné nejsou."
    return (f"Upravit můžete {n_metrics} {plural(n_metrics, 'ukazatel', 'ukazatele', 'ukazatelů')}"
            f" a {n_tests} {plural(n_tests, 'test', 'testy', 'testů')} – ty {parts}. "
            "Ostatní jen čtete.")


# --- profily importu vestavěných přístrojů ---------------------------------------------

def _builtin_profiles(user):
    return (ImportProfile.objects.filter(_shared(user))
            .exclude(device__startswith=DeviceFormat.PREFIX)
            .select_related("protocol").prefetch_related("columns__metric", "protocol__protocol_metrics")
            .order_by("device", "test_type"))


def _factor(text) -> float:
    value = _number(text)
    if value is None:
        return 1.0
    if value == 0:
        raise ValueError("násobek nesmí být nula")
    return value


def _same_metric(profile, metric, first: str, second: str) -> str:
    return (f"{profile}: „{metric.name}“ už se načítá ze sloupce „{first}“. Sloupec „{second}“ "
            "se neuložil, jeden ukazatel může mít jen jeden sloupec.")


def _save_profiles(post, profiles, protocols, metrics, user) -> list[str]:
    problems = []
    protocol_by_pk = {str(p.pk): p for p in protocols}
    metric_by_pk = {str(m.pk): m for m in metrics}
    with transaction.atomic():
        for profile in profiles:
            if not getattr(profile, "editable", True):
                continue
            protocol = protocol_by_pk.get(post.get(f"p{profile.pk}_protocol", ""))
            if protocol is not None and not access.test_allowed(user, protocol):
                problems.append(f"{profile}: test {protocol.name} není v žádném vašem produktu "
                                "– neuloženo.")
                continue
            if protocol is not None:
                profile.protocol = protocol
            profile.is_active = f"p{profile.pk}_active" in post
            profile.save()
            seen, taken = set(), {}         # taken: ukazatel → sloupec, který ho už plní
            for column in list(profile.columns.all()):
                name = post.get(f"c{column.pk}_column", column.column).strip()[:200]
                if f"c{column.pk}_delete" in post or not name:
                    column.delete()
                    continue
                metric = metric_by_pk.get(post.get(f"c{column.pk}_metric", ""))
                if metric is None:
                    problems.append(f"{profile}: sloupec „{name}“ nemá ukazatel – neuloženo.")
                    continue
                if name in seen:
                    problems.append(f"{profile}: sloupec „{name}“ je uvedený dvakrát – neuloženo.")
                    continue
                try:
                    factor = _factor(post.get(f"c{column.pk}_factor"))
                except ValueError:
                    problems.append(f"{profile}: sloupec „{name}“ má špatný násobek – neuloženo.")
                    continue
                if metric.pk in taken:
                    problems.append(_same_metric(profile, metric, taken[metric.pk], name))
                    continue
                seen.add(name)
                taken[metric.pk] = name
                column.column, column.metric, column.factor = name, metric, factor
                column.with_sides = f"c{column.pk}_sides" in post
                column.save()
            for i in range(BLANK_ROWS):
                name = post.get(f"n{profile.pk}_{i}_column", "").strip()[:200]
                if not name:
                    continue
                metric = metric_by_pk.get(post.get(f"n{profile.pk}_{i}_metric", ""))
                if metric is None:
                    problems.append(f"{profile}: nový sloupec „{name}“ nemá ukazatel – neuloženo.")
                    continue
                if name in seen or profile.columns.filter(column=name).exists():
                    problems.append(f"{profile}: sloupec „{name}“ už tu je, podruhé se neuložil.")
                    continue
                try:
                    factor = _factor(post.get(f"n{profile.pk}_{i}_factor"))
                except ValueError:
                    problems.append(f"{profile}: nový sloupec „{name}“ má špatný násobek – neuloženo.")
                    continue
                if metric.pk in taken:
                    problems.append(_same_metric(profile, metric, taken[metric.pk], name))
                    continue
                seen.add(name)
                taken[metric.pk] = name
                ImportColumn.objects.create(profile=profile, column=name, metric=metric,
                                            factor=factor,
                                            with_sides=f"n{profile.pk}_{i}_sides" in post)
        device = post.get("np_device", "")
        test_type = post.get("np_test_type", "").strip()[:120]
        protocol = protocol_by_pk.get(post.get("np_protocol", ""))
        if test_type or protocol is not None:
            if device not in ImportProfile.Device.values:
                problems.append("Další test z VALD: vyberte přístroj.")
            elif not test_type:
                problems.append("Další test z VALD: napište název testu přesně tak, jak je v souboru.")
            elif protocol is None:
                problems.append("Další test z VALD: vyberte test v aplikaci.")
            elif not access.test_allowed(user, protocol):
                problems.append(f"Další test z VALD: {protocol.name} není v žádném vašem "
                                "produktu.")
            elif ImportProfile.objects.filter(device=device, test_type=test_type).exists():
                problems.append(f"Další test z VALD: „{test_type}“ už aplikace zná.")
            else:
                ImportProfile.objects.create(organization=user.organization, device=device,
                                             test_type=test_type, protocol=protocol)
    return problems


@login_required
def import_profiles(request):
    """Které sloupce exportu VALD jsou které ukazatele – a který typ testu je který test."""
    from apps.ingest.device_views import can_edit, load_waiting

    allowed = can_edit(request.user)
    profiles = list(_builtin_profiles(request.user))
    mine = access.allowed_tests(request.user)
    for profile in profiles:
        profile.editable = allowed and (mine is None or profile.protocol_id in mine)
    protocols = list(Protocol.objects.filter(_shared(request.user), is_active=True).order_by("name"))
    metrics = list(MetricDef.objects.filter(_shared(request.user), is_active=True)
                   .order_by("family", "name"))
    if request.method == "POST":
        if not allowed:
            return _denied(request, "Co se načítá z přístrojů, nastavuje metodik nebo správce.")
        problems = _save_profiles(request.POST, profiles, protocols, metrics, request.user)
        record(request, AuditLog.Action.UPDATE, request.user.organization or request.user,
               nastaveni="profily_importu")
        for problem in problems:
            messages.warning(request, problem)
        messages.success(request, "Uloženo.")
        load_waiting(request)
        return redirect("import_profiles")
    labels = dict(ImportProfile.Device.choices)
    groups = []
    for profile in profiles:
        own = {pm.metric_id for pm in profile.protocol.protocol_metrics.all()}
        profile.rows = list(profile.columns.all())
        profile.blank = range(BLANK_ROWS)
        profile.metric_groups = [
            (f"Ukazatele testu {profile.protocol.name}", [m for m in metrics if m.pk in own]),
            ("Další ukazatele z katalogu", [m for m in metrics if m.pk not in own]),
        ]
        if not groups or groups[-1]["code"] != profile.device:
            groups.append({"code": profile.device, "label": labels.get(profile.device, profile.device),
                           "profiles": []})
        groups[-1]["profiles"].append(profile)
    return render(request, "catalog/import_profiles.html", {
        "groups": groups, "protocols": protocols, "metrics": metrics, "can_edit": allowed,
        "devices": ImportProfile.Device.choices,
    })
