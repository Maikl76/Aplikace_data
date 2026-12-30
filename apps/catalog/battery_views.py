"""
Zaměření (sporty i jiná) a balíčky testů – správa přímo v aplikaci, bez administrace.

Úpravy balíčku jdou přes HTMX: server vrátí překreslenou kartu balíčku
a ta se v stránce vymění. Žádný JavaScript navíc.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Max, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from apps.core import access
from apps.core.audit import record
from apps.core.models import AuditLog, default_organization
from apps.subjects.models import Sport

from .models import BatteryItem, Protocol, TestBattery


def _batteries(user):
    return TestBattery.objects.filter(sport__in=Sport.objects.for_user(user))


def _catalog_protocols(user):
    """Testy, které jde dát do balíčku: sdílené z katalogu a vlastní pracoviště, ne cizí."""

    scope = Q(organization__isnull=True)
    if user.organization_id:
        scope |= Q(organization_id=user.organization_id)
    return Protocol.objects.filter(scope)


def _card(request, battery):
    battery.available = list(_catalog_protocols(request.user).filter(is_active=True).exclude(
        pk__in=battery.items.values("protocol")).order_by("name"))
    return render(request, "catalog/_battery.html", {"battery": battery})


@login_required
def sport_list(request):
    if request.method == "POST":
        name = request.POST.get("name", "").strip()
        kind = request.POST.get("druh") or Sport.Kind.SPORT
        if kind not in Sport.Kind.values:
            kind = Sport.Kind.SPORT
        org = request.user.organization or default_organization()
        if name and not access.may_add_sport(request.user):
            messages.error(request, "Nový sport nebo zaměření zakládá správce nebo účet se "
                                    "všemi sporty a zaměřeními – sám byste ho ve svém rozsahu "
                                    "neviděl.")
            return redirect("sport_list")
        if name and org is None:
            messages.error(request, "Účet nemá přiřazené pracoviště – v administraci "
                                    "u uživatele vyberte organizaci.")
        elif name:
            code = slugify(name)[:32] or "zamereni"
            sport, created = Sport.objects.get_or_create(
                organization=org, code=code, defaults={"name": name, "kind": kind})
            if created:
                TestBattery.objects.create(organization=org, sport=sport)
                record(request, AuditLog.Action.CREATE, sport)
                messages.success(request, (f"Sport „{name}“ založen" if sport.is_sport else
                                           f"Zaměření „{name}“ založeno")
                                 + " i s prázdným balíčkem testů.")
            else:
                messages.info(request, f"{sport.kind_label} „{sport.name}“ už existuje.")
        return redirect("sport_list")

    from apps.core import entrance

    sports = Sport.objects.for_user(request.user).order_by("name")
    if not entrance.is_outer():            # počet klientů je údaj z dat – jen v laboratoři
        sports = sports.annotate(pocet_sportovcu=Count("subjects", distinct=True))
    batteries = (_batteries(request.user).select_related("sport")
                 .prefetch_related("items__protocol"))
    protocols = list(_catalog_protocols(request.user).filter(is_active=True).order_by("name"))
    by_sport = {}
    for battery in batteries:
        used = {item.protocol_id for item in battery.items.all()}
        battery.available = [p for p in protocols if p.pk not in used]
        by_sport.setdefault(battery.sport_id, []).append(battery)
    responsible = access.Responsibility(request.user.organization)
    for sport in sports:
        sport.baterie = by_sport.get(sport.pk, [])
        sport.ma_obecnou = any(not b.category for b in sport.baterie)
        sport.metodici = ", ".join(responsible.for_sport(sport.pk))
    from apps.analytics.compare import MONTHS_LOCATIVE
    from apps.core import entrance


    others = [sport for sport in sports if not sport.is_sport]
    groups = [{"kod": "sporty", "nazev": "Sporty", "popis": "balíčky podle sportu a kategorie",
               "polozky": [sport for sport in sports if sport.is_sport],
               "prazdne": "Zatím žádné sporty. Přidejte první nahoře."}]
    if others or sports:
        groups.append({
            "kod": "jina-zamereni", "nazev": "Jiná zaměření",
            "popis": "pro rekreanty a skupiny bez sportu – např. kondice a zdraví, zdravá záda, "
                     "senioři, armádní testování",
            "polozky": others,
            "prazdne": "Zatím žádné. Přidejte nahoře název a druh „Jiné zaměření“ – dostane "
                       "vlastní balíček testů, normy i pravidla jako sport."})
    return render(request, "catalog/sports.html", {
        "sports": sports, "skupiny": groups,
        "kinds": Sport.Kind.choices, "months": list(enumerate(MONTHS_LOCATIVE, start=1)),
        "may_add_sport": access.may_add_sport(request.user)})


@login_required
@require_POST
def sport_season(request, sport_pk):
    """Druh zaměření (sport / jiné) a měsíc začátku sezóny – od něj se srovnává „od začátku sezóny“."""
    from apps.analytics.compare import season_phrase

    sport = get_object_or_404(Sport.objects.for_user(request.user), pk=sport_pk)
    month = sport.season_start_month
    if "mesic" in request.POST:      # jiné zaměření sezónu nemá – měsíc se u něj neposílá
        raw = request.POST.get("mesic", "").strip()
        try:
            month = int(raw) if raw else None
            if month is not None and not 1 <= month <= 12:
                raise ValueError
        except ValueError:
            messages.error(request, "Měsíc začátku sezóny vyberte ze seznamu.")
            return redirect("sport_list")
    kind = request.POST.get("druh") or sport.kind      # starší formulář druh neposílá
    if kind not in Sport.Kind.values:
        messages.error(request, "Druh vyberte ze seznamu.")
        return redirect("sport_list")
    changed_kind = kind != sport.kind
    sport.season_start_month, sport.kind = month, kind
    sport.save(update_fields=["season_start_month", "kind", "updated_at"])
    record(request, AuditLog.Action.UPDATE, sport, sezona_od=month, druh=kind)
    season = f"sezóna začíná {season_phrase(sport, case='v')}"
    if sport.is_sport:
        text = (f"{sport.name} je teď sport; {season}." if changed_kind
                else f"{sport.name}: {season}.")
    else:
        text = (f"{sport.name} je teď jiné zaměření – srovnání od začátku sezóny se u něj "
                "neukazuje." if changed_kind else f"{sport.name}: uloženo.")
    messages.success(request, text)
    return redirect(reverse("sport_list") + ("#sporty" if sport.is_sport else "#jina-zamereni"))


def _count(n: int, one: str, few: str, many: str) -> str:
    from apps.reports.narrative import plural

    return f"{n} {plural(n, one, few, many)}"


def sport_delete_plan(sport) -> dict:
    """
    Co smazání sportu znamená. ``blockers`` – proč teď nejde (klienti, nálezy
    ve zprávách z jeho pravidel); ``removed`` – co zmizí s ním; ``warnings`` –
    účty, které by pak neviděly nikoho.
    """
    from apps.core.models import Access
    from apps.evidence.models import Article
    from apps.measurements.models import TestSession
    from apps.rules.models import Finding, Rule
    from apps.subjects.models import Subject

    from .models import Norm

    blockers, removed, warnings = [], [], []
    subjects = Subject.objects.filter(sport=sport)
    if total := subjects.count():
        inactive = subjects.filter(is_active=False).count()
        blockers.append({
            "text": (f"Sport má {_count(total, 'klienta', 'klienty', 'klientů')}"
                     + (f" (z toho {_count(inactive, 'neaktivní', 'neaktivní', 'neaktivních')})"
                        if inactive else "")
                     + ". Převeďte je do jiného sportu v údajích klienta, nebo sport "
                       "nechte – klienty ani jejich měření smazání sportu nesmaže."),
            "url": reverse("subject_list") + f"?sport={sport.pk}", "link": "Klienti sportu"})
    if foreign := Subject.objects.filter(team__sport=sport).exclude(sport=sport).count():
        blockers.append({"text": f"V týmech tohoto sportu jsou klienti jiného sportu ({foreign}) "
                                 "– nejdřív jim tým změňte.", "url": "", "link": ""})
    if Finding.objects.filter(rule__applies_to_sport=sport).exists():
        blockers.append({"text": "Pravidla tohoto sportu už vytvořila nálezy ve zprávách a ty "
                                 "musí zůstat dohledatelné. Pravidla můžete místo toho vypnout.",
                         "url": reverse("rules_settings"), "link": "Pravidla"})

    batteries = list(sport.batteries.all())
    if batteries:
        removed.append(f"balíčky pro sport: {', '.join(b.label for b in batteries)} – testy "
                       "samotné v katalogu zůstanou")
    teams = list(sport.teams.all())
    if teams:
        removed.append(f"týmy: {', '.join(t.name for t in teams)}")
    if norms := Norm.objects.filter(sport=sport).count():
        removed.append(f"normy jen pro tento sport: {norms}")
    from .models import ChangeThreshold

    if thresholds := ChangeThreshold.objects.filter(sport=sport).count():
        removed.append(f"MDC a SWC pro tento sport i s historií: {thresholds} (obecné hodnoty "
                       "ukazatelů zůstanou)")
    if rules := (Rule.objects.filter(applies_to_sport=sport)
                 .exclude(status=Rule.Status.REPLACED).count()):
        removed.append(f"pravidla jen pro tento sport: {rules}")
    from .models import ReferenceRule

    if reference := ReferenceRule.objects.filter(sport=sport).count():
        removed.append("vlastní pravidla interních referencí sportu (ostatní sporty se řídí dál "
                       "svými nebo obecnými)")
    from apps.reports.models import ReportTemplate

    if templates := ReportTemplate.objects.filter(sport=sport).count():
        removed.append(f"vlastní podoby zpráv pro sport: {templates} (hotové zprávy zůstanou, "
                       "jak jsou)")
    if articles := Article.objects.filter(sports=sport).count():
        removed.append(f"sport z populace studie u článků: {articles} (články zůstanou)")
    accesses = list(Access.objects.filter(Q(sports=sport) | Q(teams__sport=sport)).distinct()
                    .select_related("user").prefetch_related("sports", "teams"))
    if accesses:
        removed.append("sport z výběru klientů u účtů: "
                       + ", ".join(_user_name(a.user) for a in accesses))
        alone = [a for a in accesses if not a.all_sports
                 and not any(s.pk != sport.pk for s in a.sports.all())
                 and not any(t.sport_id != sport.pk for t in a.teams.all())]
        if alone:
            warnings.append({
                "text": (f"{', '.join(_user_name(a.user) for a in alone)} "
                         + ("má" if len(alone) == 1 else "mají")
                         + " vybrané jen klienty tohoto sportu – po smazání neuvidí žádného "
                           "klienta. Změníte to v Kolegové."),
                "url": reverse("colleagues"), "link": "Kolegové"})
    if sessions := TestSession.objects.filter(battery__sport=sport).count():
        removed.append(f"odkaz na balíček u testovacích dnů jiných klientů, které podle něj "
                       f"vznikly: {sessions} (dny i hodnoty zůstanou)")
    return {"blockers": blockers, "removed": removed, "warnings": warnings, "teams": teams,
            "accesses": accesses,
            "counts": {"baterie": len(batteries), "tymy": len(teams), "normy": norms,
                       "mdc_swc": thresholds,
                       "pravidla": rules, "interni_reference": reference, "clanky": articles,
                       "ucty": len(accesses)}}


def _user_name(user) -> str:
    return user.get_full_name() or user.get_username()


@login_required
def sport_delete(request, pk):
    """Smazání sportu: nejdřív přehled, co se smaže a co tomu brání; pak POST."""
    sport = get_object_or_404(Sport.objects.for_user(request.user), pk=pk)
    if not access.may_add_sport(request.user):
        messages.error(request, "Sport maže správce nebo účet se všemi sporty.")
        return redirect("sport_list")
    plan = sport_delete_plan(sport)
    if request.method == "POST" and not plan["blockers"]:
        name = sport.name
        with transaction.atomic():
            record(request, AuditLog.Action.DELETE, sport, sport=name, kod=sport.code,
                   **plan["counts"])
            for team in plan["teams"]:
                team.delete()     # tým je na sportu chráněný (PROTECT), jde první
            sport.delete()        # balíčky, normy a pravidla sportu se smažou s ním
            nobody = access.left_without_clients(plan["accesses"])
        messages.success(request, f"Sport „{name}“ smazán.")
        for user in nobody:
            messages.warning(request, f"{_user_name(user)} teď nevidí žádného klienta, vybraný "
                                      "byl jen tenhle sport. Klienty určí správce v Nastavení → "
                                      "Kolegové.")
        return redirect("sport_list")
    return render(request, "catalog/sport_delete.html", {"sport": sport, "plan": plan})


@login_required
@require_POST
def battery_add(request, sport_pk):
    sport = get_object_or_404(Sport.objects.for_user(request.user), pk=sport_pk)
    category = request.POST.get("category", "").strip()
    if TestBattery.objects.filter(sport=sport, category__iexact=category).exists():
        messages.info(request, "Takový balíček už existuje.")
    else:
        TestBattery.objects.create(organization=sport.organization, sport=sport,
                                   category=category, name=request.POST.get("name", "").strip())
        messages.success(request, "Balíček založen – přidejte do ní testy.")
    return redirect("sport_list")


@login_required
@require_POST
def battery_interval(request, pk):
    """Doporučený odstup dalšího měření u balíčku; z něj plyne, kdo je na řadě."""
    battery = get_object_or_404(_batteries(request.user), pk=pk)
    raw = request.POST.get("tydny", "").strip()
    try:
        weeks = int(raw) if raw else None
        if weeks is not None and not 1 <= weeks <= 104:
            raise ValueError
    except ValueError:
        messages.error(request, "Opakování zadejte v týdnech (1 až 104), nebo nechte prázdné.")
        return _card(request, battery) if request.headers.get("HX-Request") else redirect("sport_list")
    battery.retest_weeks = weeks
    battery.save(update_fields=["retest_weeks", "updated_at"])
    record(request, AuditLog.Action.UPDATE, battery, opakovani_tydnu=weeks)
    if request.headers.get("HX-Request"):
        return _card(request, battery)
    messages.success(request, f"Balíček {battery.label}: opakování "
                              + (f"po {weeks} týdnech." if weeks else "bez plánu."))
    return redirect("sport_list")


@login_required
@require_POST
def battery_delete(request, pk):
    from apps.core import entrance

    battery = get_object_or_404(_batteries(request.user), pk=pk)
    label = battery.label
    if entrance.is_outer():                # na balíček visí testovací dny – ty zvenku vidět nejsou
        messages.error(request, f"Smazat balíček „{label}“ {entrance.LAB_ONLY_DELETE}")
        return redirect("sport_list")
    battery.delete()
    messages.info(request, f"Balíček „{label}“ smazán. Naměřená data zůstala beze změny.")
    return redirect("sport_list")


@login_required
@require_POST
def battery_item_add(request, pk):
    battery = get_object_or_404(_batteries(request.user), pk=pk)
    protocol = get_object_or_404(_catalog_protocols(request.user), pk=request.POST.get("protocol"))
    last = battery.items.aggregate(m=Max("order"))["m"]
    BatteryItem.objects.get_or_create(battery=battery, protocol=protocol,
                                      defaults={"order": (last or 0) + 1})
    return _card(request, battery)


@login_required
@require_POST
def battery_item_remove(request, pk):
    item = get_object_or_404(BatteryItem.objects.filter(battery__in=_batteries(request.user)),
                             pk=pk)
    battery = item.battery
    item.delete()
    return _card(request, battery)


@login_required
@require_POST
def battery_item_move(request, pk, direction):
    item = get_object_or_404(BatteryItem.objects.filter(battery__in=_batteries(request.user)),
                             pk=pk)
    items = list(item.battery.items.all())
    index = items.index(item)
    target = index - 1 if direction == "nahoru" else index + 1
    if 0 <= target < len(items):
        items[index], items[target] = items[target], items[index]
        for order, it in enumerate(items, start=1):
            if it.order != order:
                it.order = order
                it.save(update_fields=["order"])
    return _card(request, item.battery)
