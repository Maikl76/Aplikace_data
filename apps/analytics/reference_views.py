"""
Metodika testování → Další nastavení → Srovnání s našimi klienty (interní reference).

- **Pracoviště** (jen správce): zapnutí pro celé pracoviště, z koho se reference
  počítají (souhlasy – právní otázka za celé pracoviště) a minimum skupiny
  pracoviště (nejméně MIN_SUBJECTS_FLOOR).
- **Pravidla skupin**: obecná pravidla pracoviště nastavuje správce, vlastní
  pravidla sportu metodik toho sportu (sport v rozsahu účtu a nastavení sportů)
  – stejně jako u MDC a norem. *Náhled* spočítá skupiny s pravidly z formuláře
  bez uložení; *Vrátit na obecná pravidla* vlastní pravidla sportu smaže.
- **Skupiny a jejich pásma** jen pro sporty z rozsahu účtu; u skupin pod
  minimem jen počet klientů – z P25, mediánu a P75 malé skupiny by šly
  dopočítat hodnoty jednotlivců.

Pro koho se pracuje, vybírá „Pro koho“ jako u MDC a norem: metodik s výběrem
sportů vždy svůj sport, správce a účet se všemi sporty obecná pravidla, dokud
sport nevybere.
"""

import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse

from apps.catalog import protocol_setup
from apps.catalog.models import AGE_BOUND_MAX, AGE_BOUND_MIN, AGE_BOUNDS_MAX, ReferenceRule
from apps.catalog.threshold_views import context_for
from apps.core import access
from apps.core.audit import record
from apps.core.models import AuditLog, Organization

from .reference import (
    MIN_SUBJECTS_CEILING,
    MIN_SUBJECTS_FLOOR,
    ReferenceIndex,
    reference_steps,
    rules_text,
)

MAX_YEARS = 30
RULE_FIELDS = ("enabled", "age_bounds", "age_mode", "small_group", "by_level", "max_years",
               "min_subjects")


def may_set_rules(user, sport) -> bool:
    """Obecná pravidla jen správce; pravidla sportu správce, nebo metodik toho sportu."""
    if access.manage(user):
        return True
    if sport is None:
        return False
    return protocol_setup.can_edit_sports(user) and access.sport_allowed(user, sport.pk)


def org_minimum(organization) -> int:
    return max(MIN_SUBJECTS_FLOOR, organization.reference_min_subjects or 0)


def _url(sport, anchor="") -> str:
    return (reverse("reference_settings") + (f"?pro={sport.pk}" if sport is not None else "")
            + anchor)


def _whole_number(raw: str, label: str, low: int, high: int, errors: list, *, hint=""):
    """Celé číslo v mezích, nebo None (prázdné pole); chybu připíše do ``errors``."""
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        number = int(raw)
    except ValueError:
        errors.append(f"{label}: zadejte celé číslo, nebo pole nechte prázdné.")
        return None
    if not low <= number <= high:
        errors.append(hint or f"{label}: {low} až {high}, nebo prázdné.")
        return None
    return number


def parse_rule(post, organization, sport) -> tuple[ReferenceRule, list[str]]:
    """Pravidla z formuláře jako neuložený záznam a seznam chyb (prázdný = v pořádku)."""
    errors: list[str] = []
    bounds = []
    for part in (p for p in re.split(r"[\s,;]+", post.get("hranice", "").strip()) if p):
        try:
            number = int(part)
        except ValueError:
            errors.append(f"Věková hranice „{part}“ není celé číslo.")
            continue
        if not AGE_BOUND_MIN <= number <= AGE_BOUND_MAX:
            errors.append(f"Věková hranice {number} je mimo rozsah {AGE_BOUND_MIN}–{AGE_BOUND_MAX} let.")
            continue
        bounds.append(number)
    bounds = sorted(set(bounds))
    if len(bounds) > AGE_BOUNDS_MAX:
        errors.append(f"Věkových hranic může být nejvýš {AGE_BOUNDS_MAX}.")
    age_mode = post.get("vek", "")
    small_group = post.get("mala", "")
    values = {
        "age_bounds": bounds,
        "age_mode": age_mode if age_mode in ReferenceRule.AgeMode.values
        else ReferenceRule.AgeMode.AGE,
        "small_group": small_group if small_group in ReferenceRule.SmallGroup.values
        else ReferenceRule.SmallGroup.ADULTS,
        "by_level": bool(post.get("uroven")),
        "enabled": bool(post.get("zapnuto_sport")) if sport is not None else True,
        "max_years": _whole_number(post.get("stari", ""), "Stáří hodnot", 1, MAX_YEARS, errors),
        "min_subjects": None,
    }
    if sport is not None:      # obecná pravidla mají minimum pracoviště (nastavuje správce výše)
        floor = org_minimum(organization)
        values["min_subjects"] = _whole_number(
            post.get("minimum_sportu", ""), "Minimum skupiny", floor, MIN_SUBJECTS_CEILING, errors,
            hint=(f"Minimum skupiny pro sport smí být jen vyšší než minimum pracoviště ({floor}), "
                  f"nejvýš {MIN_SUBJECTS_CEILING} – nebo pole nechte prázdné."))
    return ReferenceRule(organization=organization, sport=sport, **values), errors


def _denied(request, reason):
    return render(request, "core/odepreno.html", {"duvod": reason}, status=403)


def _save_workplace(request, org, sport):
    post = request.POST
    try:
        minimum = int(post.get("minimum", org.reference_min_subjects))
    except ValueError:
        minimum = org.reference_min_subjects
    org.reference_min_subjects = max(MIN_SUBJECTS_FLOOR, min(minimum, MIN_SUBJECTS_CEILING))
    source = post.get("zdroj", "")
    if source in Organization.ReferenceSource.values:
        org.reference_source = source
    org.reference_enabled = bool(post.get("zapnuto"))
    org.save(update_fields=["reference_min_subjects", "reference_source", "reference_enabled",
                            "updated_at"])
    record(request, AuditLog.Action.UPDATE, org, nastaveni="interni_reference",
           zdroj=org.reference_source, minimum=org.reference_min_subjects,
           zapnuto=org.reference_enabled)
    messages.success(request, "Nastavení interních referencí pro pracoviště je uložené.")
    return redirect(_url(sport, "#pracoviste"))


def _save_rule(request, org, sport, stored, candidate):
    rule = stored or ReferenceRule(organization=org, sport=sport)
    created = rule.pk is None
    for field in RULE_FIELDS:
        setattr(rule, field, getattr(candidate, field))
    rule.changed_by = request.user
    rule.changed_by_name = request.user.get_full_name()   # jméno, ne přihlašovací účet (přenáší se)
    rule.save()
    record(request, AuditLog.Action.CREATE if created else AuditLog.Action.UPDATE, rule,
           nastaveni="interni_reference_pravidla",
           sport=sport.name if sport is not None else "obecná pravidla",
           **{field: getattr(rule, field) for field in RULE_FIELDS})
    messages.success(request, (f"Pravidla interních referencí pro {sport.phrase} jsou uložená."
                               if sport is not None else
                               "Obecná pravidla interních referencí jsou uložená."))
    return redirect(_url(sport, "#pravidla"))


@login_required
def reference_settings(request):
    user = request.user
    org = user.organization
    if org is None:
        messages.error(request, "Účet nemá pracoviště, přiřadí ho správce serveru.")
        return redirect("workplace")
    context = context_for(request)
    sport = context["sport"]
    # jen sporty z rozsahu účtu; ve vybraném sportu jen ten; bez omezení i klienti bez sportu
    shown = {sport.pk} if sport is not None else {s.pk for s in context["sports"]}
    if sport is None and not context["restricted"]:
        shown.add(None)
    stored = ReferenceRule.objects.filter(organization=org, sport=sport).first()
    is_admin = access.manage(user)
    may_rules = may_set_rules(user, sport)
    candidate, errors, preview = None, [], False

    if request.method == "POST":
        action = request.POST.get("akce", "")
        if action == "pracoviste":
            if not is_admin:
                return _denied(request, "Zapnutí, souhlasy a minimum pracoviště nastavuje správce.")
            return _save_workplace(request, org, sport)
        if action not in ("nahled", "ulozit", "obecna"):
            messages.error(request, "Neznámá akce.")
            return redirect(_url(sport))
        if not may_rules:
            return _denied(request, "Obecná pravidla interních referencí nastavuje správce."
                           if sport is None else
                           f"Pravidla pro {sport.phrase} nastavuje metodik toho sportu nebo správce.")
        if action == "obecna":
            if sport is not None and stored is not None:
                record(request, AuditLog.Action.DELETE, stored,
                       nastaveni="interni_reference_pravidla", sport=sport.name)
                stored.delete()
                messages.success(request, f"{sport.name} se zase řídí obecnými pravidly pracoviště.")
            return redirect(_url(sport, "#pravidla"))
        candidate, errors = parse_rule(request.POST, org, sport)
        if action == "ulozit" and not errors:
            return _save_rule(request, org, sport, stored, candidate)
        preview = action == "nahled" and not errors

    key = sport.pk if sport is not None else None
    index = ReferenceIndex(org, override={key: candidate} if preview else None)
    effective = index.rule_for(sport.pk) if sport is not None else index.general
    rows = index.overview(shown)
    return render(request, "catalog/reference.html", {
        **context, "url_base": reverse("reference_settings"),
        "org": org, "index": index, "rows": rows, "summary": index.summary(shown),
        "steps": reference_steps(index, sport=sport, sport_ids=shown),
        "is_admin": is_admin, "may_rules": may_rules, "stored": stored,
        "own": sport is not None and stored is not None,
        "rule": candidate if candidate is not None else effective,
        "rules_text": rules_text(index, sport), "preview": preview, "errors": errors,
        "deciders": access.Responsibility(org).for_sport(sport.pk) if sport is not None else [],
        "show_level": any(r["level"] for r in rows),
        "sources": Organization.ReferenceSource.choices,
        "age_modes": ReferenceRule.AgeMode.choices,
        "small_groups": ReferenceRule.SmallGroup.choices,
        "floor": MIN_SUBJECTS_FLOOR, "ceiling": MIN_SUBJECTS_CEILING,
        "org_min": org_minimum(org), "max_years_limit": MAX_YEARS,
        "bound_min": AGE_BOUND_MIN, "bound_max": AGE_BOUND_MAX,
    })
