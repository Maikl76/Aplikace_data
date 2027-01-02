"""
Normy v aplikaci: referenční hodnoty, proti kterým zpráva staví výsledek
(průměr ± SD → z-skóre, percentily → postavení „P50–P75“), vždy se zdrojem.
Fungují stejně jako MDC a SWC:

- **Pro koho**: metodik s výběrem sportů pracuje vždy pro svůj sport (co
  doplní, platí pro jeho sport); správce a metodik produktu pro obecné
  normy, nebo pro vybraný sport (threshold_views.context_for).
- **Jedna platná norma pro skupinu** (sport, pohlaví, věk, úroveň, strana,
  režim, rychlost, test); ostatní jsou návrhy. Nahrazení a vyřazení chce
  odůvodnění, historie zůstává (apps.catalog.norms).
- **Rozhoduje ten, kdo za oblast odpovídá**: o normě sportu metodik sportu,
  o obecné normě správce nebo metodik odpovědný za druh
  testu. Navrhnout smí každý s nastavením testů nebo sportů.

Stránky (odkaz *Podrobnosti a historie* u otázky Je to hodně, nebo málo?):
stránka ukazatele (co platí, skupiny, návrhy, návrh z literatury, historie),
formulář normy (nová norma, návrh, nová verze) a oprava
citace. Pro klienta platí nejkonkrétnější platná norma, která na něj sedí
(apps.analytics.services.find_norm).
"""


from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.core import access
from apps.core.audit import record
from apps.core.models import AuditLog
from apps.evidence.models import Article
from apps.measurements.models import Mode, Side
from apps.subjects.models import Subject

from . import norms as rules
from . import protocol_setup as setup
from .models import PERCENTILE_KEYS, MetricDef, Norm, Protocol
from .result_setup import _unit
from .steps import catalog_status
from .threshold_views import context_for, heading, product_codes, qualifier_options

PERCENTILES = PERCENTILE_KEYS
SEX = [("", "obě pohlaví"), ("F", "ženy"), ("M", "muži")]
MODES = [c for c in Mode.choices if c[0]]
Status = Norm.Status


def _shared(user):
    return Q(organization__isnull=True) | Q(organization=user.organization)


def _denied(request, reason):
    return render(request, "core/odepreno.html", {"duvod": reason}, status=403)


def _num(text, *, integer=False):
    """„1,5“ i „1.5“ → číslo; prázdné → None; nesmysl → ValueError."""
    text = (text or "").strip().replace(",", ".").replace(" ", "")
    if not text:
        return None
    return int(float(text)) if integer else float(text)


def _cz(value) -> str:
    """Číslo s desetinnou čárkou, jak se píše ve zprávách."""
    return f"{value:g}".replace(".", ",")


def values_text(norm) -> str:
    return norm.values_text


def matching_subjects(user, *, sport=None, sex="", level="", age_min=None, age_max=None,
                      mass_min=None, mass_max=None) -> int:
    """
    Kolika aktivním klientům pracoviště by norma dnes sedla (sport, pohlaví, úroveň, věk;
    hmotnost podle posledního vážení).
    """
    subjects = Subject.objects.for_user(user).filter(is_active=True)
    if sport is not None:
        subjects = subjects.filter(sport=sport)
    if sex:
        subjects = subjects.filter(sex=sex)
    if level:
        subjects = subjects.filter(level=level)
    with_mass = mass_min is not None or mass_max is not None
    if not (age_min or age_max or with_mass):
        return subjects.count()
    masses = _last_masses(subjects) if with_mass else {}
    count = 0
    for subject in subjects:
        if age_min or age_max:
            try:
                age = subject.age_on()
            except Exception:  # bez klíče jména nejdou číst – věk pak neznáme
                age = None
            if age is None or (age_min and age < age_min) or (age_max and age > age_max):
                continue
        if with_mass:
            mass = masses.get(subject.pk)
            if mass is None or (mass_min is not None and mass < mass_min) or (
                    mass_max is not None and mass > mass_max):
                continue
        count += 1
    return count


def _last_masses(subjects) -> dict:
    """Poslední zvážená hmotnost klientů: {pk klienta: kg}."""
    from apps.measurements.models import Measurement

    out = {}
    for subject_id, value in (Measurement.objects.counted().filter(
            metric__code="body_mass",
            trial__protocol_run__session__subject__in=subjects)
            .order_by("trial__protocol_run__session__date", "trial__number")
            .values_list("trial__protocol_run__session__subject_id", "value")):
        out[subject_id] = value
    return out


def _fits(user, norm) -> int | None:
    from apps.core import entrance

    if entrance.is_outer():                # počet klientů je údaj z dat – jen v laboratoři
        return None
    return matching_subjects(user, sport=norm.sport, sex=norm.sex, level=norm.level,
                             age_min=norm.age_min, age_max=norm.age_max,
                             mass_min=norm.mass_min, mass_max=norm.mass_max)


def _norms(user, metric=None):
    qs = Norm.objects.filter(_shared(user)).select_related("metric", "sport", "protocol",
                                                           "replaced_by", "article")
    return qs.filter(metric=metric) if metric is not None else qs


def _metric(request, pk):
    return get_object_or_404(MetricDef.objects.filter(_shared(request.user)), pk=pk)


def _protocols(metric):
    return (Protocol.objects.filter(protocol_metrics__metric=metric)
            .distinct().order_by("name"))


def _url(metric, anchor="", sport=None) -> str:
    query = f"?pro={sport.pk}" if sport is not None else ""
    return reverse("norm_metric", args=[metric.pk]) + query + (f"#{anchor}" if anchor else "")


def _who_decides(norm) -> str:
    if norm.sport_id:
        return f"metodik – {norm.sport.phrase}"
    return "správce nebo metodik odpovědný za produkt"


def _incomplete(norm) -> bool:
    return not norm.is_usable or len(norm.source_citation.strip()) < 30


# --- stránka ukazatele ------------------------------------------------------------------------

def _range_rows(user, metric, active, sport) -> list[dict]:
    """Co platí: skupina a její běžné rozmezí na společné ose; vybraný sport první."""
    from apps.analytics.charts import cz
    from apps.reports.sentences import middle_half

    people, codes = access.Responsibility(user.organization), product_codes(metric)
    rows = []
    for norm in sorted(active, key=lambda n: (
            bool(n.sport_id), sport is None or n.sport_id != sport.pk,
            n.sport.name if n.sport_id else "", n.sex, n.age_min or 0, n.pk)):
        head, more = heading(norm)
        half = middle_half({"norm": norm if norm.mean is not None and norm.sd else None,
                            "norm_pct": norm})
        rows.append({
            "norm": norm, "head": head, "more": more, "half": half,
            "text": "–".join(cz(x, metric.decimals) for x in half) + _unit(metric) if half else "",
            "may_decide": rules.may_decide(user, metric, norm.sport_id),
            "fits": _fits(user, norm), "incomplete": _incomplete(norm),
            "who": ", ".join(people.for_sport(norm.sport_id) if norm.sport_id
                             else people.for_products(codes)) or "správce"})
    drawn = [row["half"] for row in rows if row["half"]]
    if drawn:                                  # všechna rozmezí na jedné ose, aby šla porovnat
        low, high = min(x for x, _ in drawn), max(x for _, x in drawn)
        room = (high - low) * .2 or abs(high) * .2 or 1
        for row in rows:
            if row["half"]:
                start, end = (100 * (x - low + room) / (high - low + 2 * room) for x in row["half"])
                row.update(start=f"{start:.1f}", width=f"{end - start:.1f}")
    return rows


@login_required
def norm_metric(request, pk):
    metric = _metric(request, pk)
    user = request.user
    context = context_for(request, general=True)
    sport = context["sport"]
    may_propose = rules.may_propose(user)
    if request.method == "POST":
        if not may_propose:
            return _denied(request, "Normy navrhuje metodik (nastavení testů nebo sportů) nebo "
                                    "správce." + access.HINT)
        return _post(request, metric, sport)
    from . import norm_ai

    norms = list(_norms(user, metric))
    active = [n for n in norms if n.status == Status.ACTIVE]
    unit = _unit(metric)
    proposals = sorted((n for n in norms if n.status == Status.PROPOSED),
                       key=lambda n: n.created_at, reverse=True)
    for norm in proposals:
        norm.may_decide = rules.may_decide(user, metric, norm.sport_id)
        now = rules.active_for_scope(norm)
        norm.text = norm.values_text + unit
        norm.ted = f"{now.values_text}{unit}, {now.short_source}" if now is not None else ""
    history = sorted((n for n in norms if n.status in (Status.REPLACED, Status.RETIRED,
                                                       Status.REJECTED)),
                     key=lambda n: n.decided_at or n.updated_at, reverse=True)
    for norm in history:
        norm.co = norm.values_text + unit
        norm.novy = norm.replaced_by.values_text + unit if norm.replaced_by else ""
    return render(request, "catalog/norm_metric.html", {
        "metric": metric, "unit": unit, **context, "may_propose": may_propose,
        "rows": _range_rows(user, metric, active, sport),
        "for_all": any(n.is_general for n in active),
        "our_clients": bool(user.organization and user.organization.reference_enabled
                            and metric.own_data is not False),
        "proposals": proposals,
        "history": history, "ai": norm_ai.state(metric),
        "initial": {"sport": sport.pk if sport else None},
        "allow_general": not context["restricted"],
        "protocols": _protocols(metric), "levels": Subject.Level.choices,
        "sides": [(Side.LEFT, "levá"), (Side.RIGHT, "pravá"), (Side.BILATERAL, "oboustranně")],
        "qualifiers": qualifier_options(metric),
    })


def _not_yours(request, metric, sport, norm_sport=None):
    who = (f"o normě pro {norm_sport.phrase} rozhoduje jeho metodik" if norm_sport is not None
           else "o obecné normě rozhoduje správce nebo metodik odpovědný za "
                "produkt")
    messages.error(request, f"Tady jen navrhujete – {who}.")
    return redirect(_url(metric, "navrhy", sport))


def _post(request, metric, sport):
    user = request.user
    action = request.POST.get("akce", "")
    if action == "navrh_ai":
        from . import norm_ai

        return norm_ai.start_view(request, metric, sport)
    norm = get_object_or_404(_norms(user, metric), pk=request.POST.get("zaznam") or 0)
    if not rules.may_decide(user, metric, norm.sport_id):
        return _not_yours(request, metric, sport, norm.sport)
    reason = request.POST.get("reason", "").strip()[:2000]
    try:
        if action == "prijmout":
            if norm.status != Status.PROPOSED:
                raise rules.NormError("Přijmout jde jen návrh.")
            rules.activate(norm, user=user, reason=reason)
            if norm.ai:
                from . import threshold_ai

                threshold_ai.on_accept(norm, note="Navrženo AI jako zdroj normy ukazatele – "
                                                  "k ověření.")
            record(request, AuditLog.Action.UPDATE, norm, norma=str(norm), stav="platí",
                   odůvodnění=reason[:200])
            messages.success(request, f"Norma {norm.values_text} teď platí pro "
                                      f"„{norm.scope_label}“.")
            return redirect(_url(metric, "platne", sport))
        if action == "odmitnout":
            rules.reject(norm, user=user, reason=reason)
            record(request, AuditLog.Action.UPDATE, norm, norma=str(norm), stav="odmítnut návrh")
            messages.info(request, f"Návrh normy pro „{norm.scope_label}“ odmítnut.")
            return redirect(_url(metric, "navrhy", sport))
        if action == "vyradit":
            rules.retire(norm, user=user, reason=reason)
            record(request, AuditLog.Action.UPDATE, norm, norma=str(norm), stav="vyřazena",
                   odůvodnění=reason[:200])
            messages.success(request, f"Norma pro „{norm.scope_label}“ vyřazena – pro tuto "
                                      "skupinu teď platí obecnější norma (je-li).")
            return redirect(_url(metric, "platne", sport))
    except rules.NormError as exc:
        messages.error(request, str(exc))
        return redirect(_url(metric, "navrhy" if action != "vyradit" else "platne", sport))
    messages.error(request, "Neznámá akce.")
    return redirect(_url(metric, sport=sport))


# --- formulář: nová norma, návrh, nová verze ----------------------------------------------------

FIELDS = ("metric", "sport", "sex", "age_min", "age_max", "mass_min", "mass_max", "level", "side",
          "mode", "speed", "protocol", "mean", "sd", "sample_size", "source_citation",
          "source_doi", "note", "article", "reason")


def _form_data(norm, post=None) -> dict:
    if post is not None:
        data = {f: post.get(f, "").strip() for f in FIELDS}
        data.update({f"p{p}": post.get(f"p{p}", "").strip() for p in PERCENTILES})
        return data
    if norm is None:
        return {**dict.fromkeys(FIELDS, ""), **{f"p{p}": "" for p in PERCENTILES}}
    data = {
        "metric": str(norm.metric_id), "sport": str(norm.sport_id or ""), "sex": norm.sex,
        "age_min": norm.age_min or "", "age_max": norm.age_max or "", "level": norm.level,
        "mass_min": "" if norm.mass_min is None else f"{norm.mass_min:g}",
        "mass_max": "" if norm.mass_max is None else f"{norm.mass_max:g}",
        "side": norm.side, "mode": norm.mode,
        "speed": "" if norm.speed is None else f"{norm.speed:g}",
        "protocol": str(norm.protocol_id or ""),
        "mean": "" if norm.mean is None else f"{norm.mean:g}",
        "sd": "" if norm.sd is None else f"{norm.sd:g}",
        "sample_size": norm.sample_size or "", "source_citation": norm.source_citation,
        "source_doi": norm.source_doi, "note": norm.note, "article": str(norm.article_id or ""),
        "reason": "",
    }
    for p in PERCENTILES:
        value = norm.percentiles.get(p)
        data[f"p{p}"] = "" if value is None else f"{float(value):g}"
    return data


def _parse(data: dict, metrics, sports) -> tuple[dict, list[str]]:
    errors = []
    metric = next((m for m in metrics if str(m.pk) == data["metric"]), None)
    if metric is None:
        errors.append("Vyberte ukazatel.")
    sport = next((s for s in sports if str(s.pk) == data["sport"]), None)
    if data["sport"] and sport is None:
        errors.append("Vyberte sport ze svého rozsahu.")
    # bez sportu = obecná norma; metodik s výběrem sportů ji jen navrhne (rules.may_decide)
    sex = data["sex"] if data["sex"] in ("F", "M") else ""
    level = data["level"] if data["level"] in Subject.Level.values else ""
    side = data["side"] if data["side"] in Side.values else ""
    mode = data["mode"] if data["mode"] in {m for m, _ in MODES} else ""
    protocol = None
    if data["protocol"] and metric is not None:
        protocol = _protocols(metric).filter(pk=data["protocol"]).first() \
            if data["protocol"].isdigit() else None
        if protocol is None:
            errors.append("Vyberte test, ve kterém se ukazatel měří.")
    numbers = {}
    for name, label, integer in (("age_min", "věk od", True), ("age_max", "věk do", True),
                                 ("mass_min", "hmotnost od", False),
                                 ("mass_max", "hmotnost do", False),
                                 ("speed", "rychlost", False), ("mean", "průměr", False),
                                 ("sd", "SD", False), ("sample_size", "velikost vzorku", True)):
        try:
            numbers[name] = _num(data[name], integer=integer)
        except ValueError:
            errors.append(f"Pole „{label}“ musí být číslo.")
            numbers[name] = None
    percentiles = {}
    for p in PERCENTILES:
        try:
            value = _num(data[f"p{p}"])
        except ValueError:
            errors.append(f"Percentil P{p} musí být číslo.")
            continue
        if value is not None:
            percentiles[p] = value
    ordered = [percentiles[p] for p in PERCENTILES if p in percentiles]
    if ordered != sorted(ordered):
        errors.append("Percentily musí růst od P5 k P95.")
    if numbers["age_min"] and numbers["age_max"] and numbers["age_min"] > numbers["age_max"]:
        errors.append("Věk od je větší než věk do.")
    for name in ("mass_min", "mass_max"):
        if numbers[name] is not None and not 10 <= numbers[name] <= 250:
            errors.append("Hmotnost se zadává v kilogramech (10–250 kg).")
            numbers[name] = None
    if (numbers["mass_min"] is not None and numbers["mass_max"] is not None
            and numbers["mass_min"] > numbers["mass_max"]):
        errors.append("Hmotnost od je větší než hmotnost do.")
    if numbers["sd"] is not None and numbers["sd"] <= 0:
        errors.append("SD musí být kladné číslo.")
    if numbers["speed"] is not None and numbers["speed"] <= 0:
        errors.append("Rychlost musí být kladné číslo.")
    if (numbers["mean"] is None) != (numbers["sd"] is None):
        errors.append("Průměr a SD patří k sobě – vyplňte obě, nebo nechte obě prázdné.")
    if numbers["mean"] is None and not percentiles:
        errors.append("Doplňte průměr a SD, nebo aspoň jeden percentil.")
    citation = data["source_citation"][:500]
    if len(citation) < 10:
        errors.append("Doplňte zdroj: citaci s autory, názvem, časopisem a rokem.")
    article = (Article.objects.filter(pk=data["article"]).first()
               if data["article"].isdigit() else None)
    values = {"metric": metric, "sport": sport, "sex": sex, "level": level, "side": side,
              "mode": mode, "protocol": protocol, **numbers, "percentiles": percentiles,
              "source_citation": citation, "source_doi": _doi(data["source_doi"]),
              "note": data["note"], "article": article}
    return values, errors


def _doi(text: str) -> str:
    return (text or "")[:120].removeprefix("https://doi.org/").removeprefix("doi:").strip()


def citation_of(a) -> str:
    """Citace z článku v knihovně: autoři (rok). název. časopis."""
    return " ".join(filter(None, [
        f"{a.authors.strip().rstrip('.')}." if a.authors else "",
        f"({a.year})." if a.year else "", f"{a.title.strip().rstrip('.')}.",
        f"{a.journal.strip().rstrip('.')}." if a.journal else ""]))


def article_choices():
    """Schválené články pro výběr ve formulářích (normy, pravidla, karty)."""
    out = []
    for a in Article.objects.filter(status=Article.Status.APPROVED).order_by("-year", "title")[:300]:
        label = f"{a.authors.split(',')[0] if a.authors else a.title[:40]} {a.year or ''}: {a.title[:70]}"
        out.append({"pk": a.pk, "label": label.strip(), "citation": citation_of(a), "doi": a.doi})
    return out


@login_required
def norm_new(request):
    """
    Formulář normy: nová norma nebo návrh (z přehledu či stránky
    ukazatele), nebo nová verze platné normy (?nahradit=…, skupina a čísla
    předvyplněné; uložení starou nahradí s odůvodněním).
    """
    user = request.user
    if not rules.may_propose(user):
        return _denied(request, "Normy navrhuje správce nebo metodik (nastavení testů nebo "
                                "sportů)." + access.HINT)
    context = context_for(request, general=True)
    sport_ctx = context["sport"]
    status = catalog_status(user)
    key_ids = set(status["key_metrics"])
    metrics = list(setup.available_metrics(user.organization))
    sports = context["sports"]
    replace_pk = request.POST.get("nahradit") or request.GET.get("nahradit") or ""
    replace = (_norms(user).filter(pk=replace_pk, status=Status.ACTIVE).first()
               if replace_pk.isdigit() else None)
    if replace is not None and not rules.may_decide(user, replace.metric, replace.sport_id):
        return _denied(request, f"Novou verzi této normy zakládá {_who_decides(replace)} – "
                                "váš rozsah ji nezahrnuje. Můžete přidat vlastní návrh.")
    if replace is not None and replace.metric not in metrics:
        metrics.append(replace.metric)
    if request.method == "POST":
        data = _form_data(None, request.POST)
        if replace is not None:
            data["metric"] = str(replace.metric_id)   # nová verze patří k témuž ukazateli
        values, errors = _parse(data, metrics, sports)
        if not errors:
            return _save(request, values, data, sport_ctx, replace)
        for error in errors:
            messages.error(request, error)
    else:
        data = _form_data(replace)
        if replace is None:
            if metric := request.GET.get("ukazatel"):
                data["metric"] = metric
            if sport_ctx is not None:
                data["sport"] = str(sport_ctx.pk)
    metric = next((m for m in metrics if str(m.pk) == data["metric"]), None)
    # „Uložit, platí hned“ jen tomu, kdo může u ukazatele o něčem rozhodnout (o které
    # skupině smí, ověří uložení; jinak se norma uloží jako návrh)
    if metric is not None:
        decides_any = rules.may_decide(user, metric, None) or any(
            rules.may_decide(user, metric, s.pk) for s in sports)
    else:
        decides_any = rules.may_propose(user)
    return render(request, "catalog/norm_form.html", {
        **context, "data": data, "replace": replace, "metric": metric,
        "key_metrics": [m for m in metrics if m.pk in key_ids],
        "other_metrics": [m for m in metrics if m.pk not in key_ids],
        "sports": sports, "allow_general": not context["restricted"],
        "protocols": list(_protocols(metric)) if metric else [],
        "sexes": SEX, "levels": Subject.Level.choices, "sides": Side.choices,
        "modes": MODES, "percentile_rows": [(p, data[f"p{p}"]) for p in PERCENTILES],
        "has_percentiles": any(data[f"p{p}"] for p in PERCENTILES),
        "narrow": any(data[f] for f in ("level", "side", "mass_min", "mass_max", "mode", "speed",
                                        "protocol")),
        "unit": _unit(metric).strip() if metric else "",
        "articles": article_choices(), "may_decide_any": decides_any,
    })


def _save(request, values, data, sport_ctx, replace):
    user = request.user
    metric = values.pop("metric")
    reason = data.get("reason", "")[:2000]
    norm = rules.propose(metric, user=user, organization=user.organization, **values)
    fits = _fits(user, norm)
    fits_now = "" if fits is None else f" Z aktivních klientů pracoviště dnes sedí na {fits}."
    if request.POST.get("platna") and rules.may_decide(user, metric, norm.sport_id):
        try:
            if replace is not None and not reason.strip():
                raise rules.NormError(f"Napište, proč normu pro „{replace.scope_label}“ "
                                      "nahrazujete novou verzí.")
            rules.activate(norm, user=user, reason=reason)
            if replace is not None:
                rules.replace(replace, norm, reason=reason)
        except rules.NormError as exc:
            messages.warning(request, f"{exc} Norma zůstala jako návrh.")
            record(request, AuditLog.Action.CREATE, norm, norma=str(norm), stav="návrh")
            return redirect(_url(metric, "navrhy", sport_ctx))
        record(request, AuditLog.Action.CREATE, norm, norma=str(norm), stav="platí",
               nahrazuje=replace.pk if replace else "", odůvodnění=reason[:200])
        messages.success(request, f"Norma {metric.name} ({norm.scope_label}) platí." + fits_now)
        return redirect(_url(metric, "platne", sport_ctx))
    record(request, AuditLog.Action.CREATE, norm, norma=str(norm), stav="návrh")
    messages.success(request, f"Návrh normy {metric.name} pro „{norm.scope_label}“ uložen – "
                              f"rozhodne {_who_decides(norm)}." + fits_now)
    return redirect(_url(metric, "navrhy", sport_ctx))


# --- oprava citace, DOI a poznámky (bez nové verze) ------------------------------------------

@login_required
def norm_edit(request, pk):
    user = request.user
    norm = get_object_or_404(_norms(user), pk=pk)
    metric = norm.metric
    if norm.status != Status.ACTIVE:
        return redirect(_url(metric, "historie" if norm.status != Status.PROPOSED else "navrhy"))
    if not rules.may_decide(user, metric, norm.sport_id):
        return _denied(request, f"Tuhle normu opravuje {_who_decides(norm)} – váš rozsah ji "
                                "nezahrnuje.")
    if request.method == "POST":
        citation = request.POST.get("source_citation", "").strip()[:500]
        if len(citation) < 10:
            messages.error(request, "Doplňte zdroj: citaci s autory, názvem, časopisem a rokem.")
            return redirect(reverse("norm_edit", args=[norm.pk]))
        article_pk = request.POST.get("article", "")
        changed = rules.correct_text(
            norm, source_citation=citation, source_doi=_doi(request.POST.get("source_doi", "")),
            note=request.POST.get("note", "").strip()[:2000],
            article=Article.objects.filter(pk=article_pk).first() if article_pk.isdigit()
            else None)
        labels = {"source_citation": "citace", "source_doi": "DOI", "note": "poznámka",
                  "article": "článek"}
        if changed:
            record(request, AuditLog.Action.UPDATE, norm, norma=str(norm),
                   oprava=", ".join(labels[c] for c in changed))
            messages.success(request, "Opraveno: " + ", ".join(labels[c] for c in changed) + ".")
        else:
            messages.info(request, "Beze změny.")
        return redirect(_url(metric, "platne"))
    return render(request, "catalog/norm_edit.html", {
        "norm": norm, "metric": metric, "unit": _unit(metric), "articles": article_choices(),
    })
