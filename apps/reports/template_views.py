"""
Šablony zpráv (Metodika testování → Další nastavení → Šablony zpráv): výchozí skladba zprávy
pro produkt, pro sport nebo zaměření (či obecně) a pro čtenáře.

- Šablonu produktu (jen zpráva z testovacího dne) upravuje metodik produktu
  (nastavení testů, produkt v rozsahu) nebo správce; šablonu sportu metodik toho
  sportu (nastavení sportů a sport v rozsahu účtu), obecnou správce nebo účet se
  všemi sporty – stejně jako pravidla a normy. Ostatní šablony jen čtou.
- Koncept zprávy vznikne podle nejkonkrétnější šablony (produkt dne → sport →
  obecná → výchozí skladba); metodik pak skladbu u zprávy upraví. Změna šablony už
  vzniklé ani vydané zprávy nemění.
- Šablona nálezy ani doporučení z pravidel skrýt nesmí – skrýt je jde jen
  u konkrétní zprávy s důvodem.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.views.decorators.clickjacking import xframe_options_sameorigin

from apps.core import access, entrance
from apps.core.audit import record
from apps.core.models import AuditLog
from apps.subjects.models import Sport

from . import blocks
from .models import AUDIENCE_FOR, Audience, Report, ReportTemplate

PRODUCT_KEY = "p-"          # klíč šablony produktu v adrese: p-<kód produktu>


def may_edit(user, sport_id, product=None) -> bool:
    """
    Šablonu produktu metodik produktu (nastavení testů) nebo správce; šablonu sportu
    metodik sportu, obecnou (sport_id None) jen účet se všemi sporty.
    """
    if product is not None:
        from apps.catalog import protocol_setup

        return access.manage(user) or (protocol_setup.can_edit(user)
                                       and access.family_allowed(user, product.code))
    return access.can(user, "settings_sports") and access.sport_allowed(user, sport_id)


def _target(request, key, kind):
    """(sport, produkt) podle klíče v adrese: „vse“ obecná, číslo sport, „p-<kód>“ produkt."""
    if str(key).startswith(PRODUCT_KEY):
        from apps.catalog.models import TestKind

        product = TestKind.objects.filter(code=str(key)[len(PRODUCT_KEY):]).first()
        if product is None or kind != blocks.TESTING:
            raise Http404("Šablonu produktu má jen zpráva z testovacího dne.")
        return None, product
    return _sport(request, key), None


def _key(sport, product) -> str:
    if product is not None:
        return PRODUCT_KEY + product.code
    return str(sport.pk) if sport is not None else "vse"


def _sport(request, sport_key):
    if sport_key in ("vse", "", None):
        return None
    try:
        return Sport.objects.for_user(request.user).get(pk=int(sport_key))
    except (ValueError, Sport.DoesNotExist):
        raise Http404("Sport není v rozsahu účtu.") from None


def _kind(kind):
    if kind not in blocks.TEMPLATE_KINDS:
        raise Http404("Takový druh zprávy šablonu nemá.")
    return kind


def _audience(audience, kind=None):
    allowed = blocks.KIND_AUDIENCES.get(kind, Audience.values)
    if audience not in Audience.values or audience not in allowed:
        raise Http404("Neznámý čtenář.")
    return audience


@login_required
def template_list(request):
    """Přehled: druh zprávy × (obecná + sporty účtu) × čtenář; šablona, nebo výchozí skladba."""
    from apps.measurements import selection

    sports = list(Sport.objects.for_user(request.user).order_by("name"))
    products = [row["kind"] for row in selection.products(request.user)]
    templates = {(t.kind, t.sport_id, t.product_id, t.audience): t
                 for t in ReportTemplate.objects.filter(organization=request.user.organization)
                 .select_related("sport", "product")}
    sections = []
    for kind in blocks.TEMPLATE_KINDS:
        audiences = [(a, label) for a, label in Audience.choices
                     if a in blocks.KIND_AUDIENCES.get(kind, Audience.values)]
        rows = []
        # šablony produktů jen u zprávy z testovacího dne (produkty dne)
        for product in products if kind == blocks.TESTING else []:
            rows.append({
                "sport": None, "product": product, "key": _key(None, product),
                "editable": may_edit(request.user, None, product),
                "cells": [{"audience": a, "label": label,
                           "template": templates.get((kind, None, product.pk, a))}
                          for a, label in audiences],
            })
        for sport in [None, *sports]:
            sport_id = getattr(sport, "pk", None)
            rows.append({
                "sport": sport, "product": None, "key": _key(sport, None),
                "editable": may_edit(request.user, sport_id),
                "cells": [{"audience": a, "label": label,
                           "template": templates.get((kind, sport_id, None, a))}
                          for a, label in audiences],
            })
        sections.append({"kind": kind, "label": blocks.KIND_LABELS[kind], "rows": rows,
                         "audiences": [(a, label) for a, label in Audience.choices
                                       if a in blocks.KIND_AUDIENCES.get(kind, Audience.values)]})
    return render(request, "reports/template_list.html", {
        "sections": sections, "audiences": Audience.choices,
        "may_any": access.can(request.user, "settings_sports"),
    })


def _composer_rows(composition):
    rows = []
    for entry in composition:
        block = blocks.BLOCKS[entry["blok"]]
        rows.append({**entry, "typ": block,
                     "options": [(o, entry["volby"].get(o.key, o.default)) for o in block.options],
                     # v šabloně se povinné části neskrývají – jen u zprávy s důvodem
                     "needs_reason": False, "locked": bool(block.mandatory),
                     "has_content": True, "missing": False, "metric_choices": ()})
    return rows


@login_required
def template_edit(request, kind, audience, sport_key):
    kind = _kind(kind)
    audience = _audience(audience, kind)
    sport, product = _target(request, sport_key, kind)
    sport_id = getattr(sport, "pk", None)
    org = request.user.organization
    template = ReportTemplate.objects.filter(organization=org, kind=kind, audience=audience,
                                             sport=sport, product=product).first()
    editable = may_edit(request.user, sport_id, product)
    inherited, source = blocks.composition_for(org, kind, audience, sport,
                                               products=[product] if product else (),
                                               skip_own=True)
    composition = (blocks.normalize_template(template.composition, kind) if template
                   else inherited)
    url = reverse("report_template_edit", args=[kind, audience, _key(sport, product)])

    if request.method == "POST":
        if not editable:
            return render(request, "core/odepreno.html", {
                "duvod": ("Šablonu produktu upravuje metodik produktu, šablonu sportu metodik "
                          "toho sportu, obecnou správce nebo účet se všemi sporty."
                          + access.HINT)}, status=403)
        action = request.POST.get("akce", "ulozit")
        if action == "smazat":
            if template is not None:
                record(request, AuditLog.Action.DELETE, template, sablona=template.label)
                template.delete()
                messages.success(request, f"Šablona smazána – zprávy vzniknou podle: {source}.")
            return redirect(url)
        if action.startswith("predvolba:"):
            new = blocks.preset(kind, action.split(":", 1)[1])
        else:
            new = blocks.from_post(request.POST, kind)
            if action == "pridat":
                new = blocks.add(new, request.POST.get("novy", ""), kind)
            elif action.startswith("odebrat:"):
                new = blocks.remove(new, action.split(":", 1)[1], kind)
        new = blocks.normalize_template(new, kind)
        name = request.user.get_full_name() or request.user.get_username()
        created = template is None
        template, _ = ReportTemplate.objects.update_or_create(
            organization=org, kind=kind, audience=audience, sport=sport, product=product,
            defaults={"composition": new, "changed_by": request.user, "changed_by_name": name,
                      "note": " ".join(request.POST.get("poznamka", "").split())[:300]})
        record(request, AuditLog.Action.CREATE if created else AuditLog.Action.UPDATE, template,
               sablona=template.label, skladba=blocks.summary_text(new))
        messages.success(request, "Šablona uložena – nové koncepty zpráv vzniknou podle ní."
                         if created else "Šablona uložena.")
        return redirect(url)

    present = {e["blok"] for e in composition}
    library = [(group, [b for b in items if b.multiple or b.key not in present])
               for group, items in blocks.library(kind)]
    return render(request, "reports/template_edit.html", {
        "kind": kind, "kind_label": blocks.KIND_LABELS[kind], "audience": audience,
        "audience_for": AUDIENCE_FOR[audience], "sport": sport, "product": product,
        "template": template, "source": source, "editable": editable,
        "rows": _composer_rows(composition),
        "library": [(g, items) for g, items in library if items],
        "presets": blocks.presets(kind),
        "preview_url": reverse("report_template_preview",
                               args=[kind, audience, _key(sport, product)]),
        "sample": entrance.lab(lambda: _sample_session(request.user, sport, product)
                               is not None, False),
        "preview_lab_only": entrance.is_outer(),
    })


def _team_preview(request, audience, sport):
    """Náhled šablony týmové zprávy: první skupina sportu za posledních 90 dnů (bez trenéra)."""
    from apps.catalog.models import TestBattery
    from apps.subjects.models import Sport as SportModel

    from . import team
    from .models import TeamReport
    from .team_views import default_period

    batteries = TestBattery.objects.filter(sport__in=SportModel.objects.for_user(request.user))
    if sport is not None:
        batteries = batteries.filter(sport=sport)
    battery = batteries.select_related("sport").first()
    if battery is None:
        raise Http404("Pro náhled chybí skupina (baterie testů).")
    org = request.user.organization
    template = ReportTemplate.objects.filter(organization=org, kind=blocks.TEAM,
                                             audience=audience, sport=sport,
                                             product=None).first()
    composition = (blocks.normalize_template(template.composition, blocks.TEAM) if template
                   else blocks.composition_for(org, blocks.TEAM, audience, sport)[0])
    date_from, date_to = default_period()
    report = TeamReport(organization=org, report_number="NÁHLED ŠABLONY", coach=request.user,
                        battery=battery, group_label=battery.label, period_from=date_from,
                        period_to=date_to, composition=composition,
                        summary="Souhrn sestaví šablona při vzniku zprávy.")
    data = team.compute(team.group_subjects(request.user, battery), battery, date_from, date_to)
    context = {"report": report, "data": data, "jmena": team.names(report, data, request.user),
               "session": None, "subject": None, "coach_name": "(trenér)",
               "generated_at": None, "hidden_parts": []}
    context["blocks"] = blocks.instances(report, context)
    record(request, AuditLog.Action.VIEW, battery, nahled_sablony=f"tym/{audience}")
    return HttpResponse(render_to_string("reports/report.html", context))


def _sample_session(user, sport, product=None):
    """
    Poslední testovací den sportu, nebo produktu (u obecné šablony jakýkoli) – na náhled
    šablony.
    """
    from apps.measurements.models import TestSession

    sessions = TestSession.objects.for_user(user).select_related("subject__sport")
    if product is not None:
        sessions = sessions.filter(products=product)
    elif sport is not None:
        sessions = sessions.filter(subject__sport=sport)
    return sessions.order_by("-date", "-pk").first()


@login_required
@xframe_options_sameorigin
def template_preview(request, kind, audience, sport_key):
    """Náhled šablony na posledním testovacím dni sportu – nic se neukládá."""
    from . import services

    kind = _kind(kind)
    audience = _audience(audience, kind)
    sport, product = _target(request, sport_key, kind)
    if kind == blocks.TEAM:
        return _team_preview(request, audience, sport)
    session = _sample_session(request.user, sport, product)
    if session is None:
        raise Http404("Pro náhled chybí testovací den.")
    org = request.user.organization
    template = ReportTemplate.objects.filter(organization=org, kind=kind, audience=audience,
                                             sport=sport, product=product).first()
    composition = (blocks.normalize_template(template.composition, kind) if template
                   else blocks.composition_for(org, kind, audience, sport,
                                               products=[product] if product else ())[0])
    if kind == blocks.PERIOD:
        # souhrn za posledních 12 měsíců do posledního testovacího dne sportu
        from datetime import timedelta

        from . import period

        report = Report(organization=session.organization, subject=session.subject,
                        kind=Report.Kind.PERIOD, period_to=session.date,
                        period_from=session.date - timedelta(days=365), audience=audience,
                        title=period.TITLES[audience], composition=composition,
                        report_number="NÁHLED ŠABLONY",
                        summary="Souhrn napíše model nebo šablona při vzniku zprávy.")
    else:
        report = Report(organization=session.organization, subject=session.subject,
                        session=session, audience=audience, title=services.TITLES[audience],
                        composition=composition, report_number="NÁHLED ŠABLONY",
                        summary="Souhrn napíše model nebo šablona při vzniku zprávy.")
    record(request, AuditLog.Action.VIEW, session, subject_code=session.subject.code,
           nahled_sablony=f"{kind}/{audience}/{sport_key}")
    context = services.report_context(report)
    return HttpResponse(render_to_string(services.template_for(report), context))
