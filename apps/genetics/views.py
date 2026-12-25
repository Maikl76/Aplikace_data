"""
Společné pro stránky genetiky a karta genu.

* Karta – celá odborná karta genu (texty, zdroje, důkazy, historie) s kontrolou a tlačítky
  stavu; běžná práce jde přes čtyři otázky (gene_views.py), sem vedou Odborné podrobnosti.
* Zpráva pro lékaře a nepovinný dotazník klienta; seznam klientů a tři kroky jsou
  v client_views.py, Další nastavení v more_views.py.
"""

from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.audit import record
from apps.core.models import AuditLog, Role
from apps.measurements import questionnaires
from apps.measurements.models import QuestionnaireResponse
from apps.reports.models import Report
from apps.subjects.models import Subject

from . import card_help, clients, crypto, research, seed, services
from .models import Domain, GeneCard


def _catalog(model, user):
    """Sdílené záznamy a záznamy pracoviště uživatele."""
    return model.objects.filter(Q(organization__isnull=True) | Q(organization=user.organization))


def _is_admin(user) -> bool:
    return user.is_superuser or user.role == Role.ADMIN


def _may_research(user) -> bool:
    """
    Anonymizovaný export a frekvence: správce, nebo účet s přístupem ke genetice
    i k exportům dat (genotypy jsou genetická data – samotné exporty nestačí).
    """
    from apps.core import access

    return access.manage(user) or (access.can(user, "genetics") and access.can(user, "exports"))


RESEARCH_DENIED = ("Výzkumný export genetiky stáhne správce, nebo účet s přístupem ke genetice "
                   "i k exportům dat. Přístup nastavuje správce v Kolegové → Přístup.")


def _denied(request, reason):
    return render(request, "core/odepreno.html", {"duvod": reason}, status=403)


# --- pravidla s genotypem a měření ve zprávě pro lékaře ---------------------------------

def _genetic_rules(user) -> list:
    """
    Pravidla laboratoře, která čtou genotyp (souvislosti mezi metodikami): u každého, za
    které oblasti čeká na schválení garantem a jestli ho může schválit tento uživatel.
    """
    from django.db.models import Q

    from apps.catalog import protocol_setup as catalog_setup
    from apps.core import access
    from apps.rules import souvislosti as rule_links
    from apps.rules.models import Rule

    # stránku schválení vidí správce, kdo pravidla upravuje, a garant dotčené oblasti
    may_all = access.manage(user) or catalog_setup.can_edit_sports(user)
    out = []
    for rule in (Rule.objects.filter(Q(organization__isnull=True) | Q(organization=user.organization))
                 .exclude(status__in=[Rule.Status.REPLACED, Rule.Status.REJECTED])
                 .select_related("applies_to_sport").order_by("name")):
        if not rule_links.uses_genetics(rule.condition):
            continue
        rule.pending = ["varianta není v panelu" if d is None else d.name
                        for d in rule_links.missing_approvals(rule)]
        rule.mine = rule_links.can_approve(rule, user)
        rule.may_open = may_all or rule.mine or any(
            d.guarantors.filter(pk=user.pk).exists() for d in rule_links.domains_for(rule))
        out.append(rule)
    out.sort(key=lambda r: (not r.mine, not r.pending, r.name))
    return out


def measurement_mode(domains) -> dict:
    """Měření v genetické zprávě: hodnoty, jen dostupnost (první verze), nebo po oblastech."""
    with_values = [d.name for d in domains if d.show_measurements]
    mode = ("hodnoty" if domains and len(with_values) == len(domains) else
            "dostupnost" if not with_values else "smisene")
    return {"mode": mode, "with_values": with_values}


@login_required
@require_POST
def measurement_mode_set(request):
    """Jeden přepínač pro všechny oblasti: hodnoty měření, nebo jen dostupnost (V1)."""
    user = request.user
    if not _is_admin(user):
        return _denied(request, "Měření v genetické zprávě nastavuje správce.")
    wanted = request.POST.get("rezim")
    if wanted not in ("hodnoty", "dostupnost"):
        messages.error(request, "Neznámé nastavení měření.")
        return redirect("genetics_testing")
    domains = _catalog(Domain, user).filter(is_active=True).order_by("order", "pk")
    first = domains.first()
    changed = domains.exclude(show_measurements=(wanted == "hodnoty")).update(
        show_measurements=(wanted == "hodnoty"), updated_at=timezone.now())
    if first is not None:
        record(request, AuditLog.Action.UPDATE, first, nastaveni="mereni_v_geneticke_zprave",
               rezim=wanted, oblasti=changed)
    messages.success(request, "Zpráva pro lékaře teď uvádí hodnoty měření (test, datum, kvalita, "
                              "norma jen s referenčním souborem)." if wanted == "hodnoty" else
                     "Zpráva pro lékaře teď uvádí jen, které výsledky měření jsou k dispozici – "
                     "bez hodnot a bez vyhodnocení.")
    return redirect("genetics_testing")


@login_required
def research_export(request):
    """Anonymizovaný ZIP pro výzkum – jen osoby se souhlasem s výzkumem, od pěti osob."""
    from django.http import HttpResponse

    if not _may_research(request.user):
        return _denied(request, RESEARCH_DENIED)
    if not crypto.configured():
        messages.error(request, crypto.CHYBI)
        return redirect("genetics_research")
    try:
        content, count = research.build_export(request.user.organization, request.user)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("genetics_research")
    record(request, AuditLog.Action.EXPORT, request.user.organization, vyzkum="genetika",
           osob=count)
    name = f"vyzkum-genetika-{timezone.localdate():%Y-%m-%d}.zip"
    return HttpResponse(content, content_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})


# --- karta -----------------------------------------------------------------------

def _card(request, pk):
    return get_object_or_404(
        _catalog(GeneCard, request.user).select_related("variant", "variant__domain"), pk=pk)


@login_required
def card(request, pk):
    from .card_wizard import _goal_options
    from .interaction_views import variant_interactions

    card = _card(request, pk)
    variant = card.variant
    texts = {t.genotype: t for t in card.genotype_texts.all()}
    recommendations = list(card.recommendations.all())
    goals = dict(_goal_options())
    for rec in recommendations:
        rec.goal_labels = [goals.get(g, g) for g in rec.goals or []]
    genotypes = [{
        "code": g, "label": variant.genotype_label(g), "text": texts.get(g),
        "recommendations": [r for r in recommendations if r.genotype == g],
    } for g in variant.genotypes]
    versions = list(variant.cards.order_by("version"))
    may_edit = services.may_edit_card(request.user, card)
    working = next((v for v in reversed(versions)
                    if v.status in GeneCard.EDITABLE and v.pk != card.pk), None)
    return render(request, "genetics/card.html", {
        "card": card, "variant": variant, "genotypes": genotypes,
        "general": [r for r in recommendations if not r.genotype],
        "evidence": card.evidence.select_related("article"),
        "sources": card.sources.select_related("article"),
        "forbidden": card.forbidden_statements.all(),
        "scenarios": card.scenarios.prefetch_related("texts"),
        "interactions": variant_interactions(request.user, variant),
        "revisions": card.revisions.all(),
        "checklist": services.checklist(card) if card.is_editable else None,
        "versions": versions,
        "may_approve": services.may_approve(request.user, card),
        "may_edit": may_edit,
        "may_retire": _is_admin(request.user),
        "has_working": variant.cards.filter(status__in=GeneCard.EDITABLE).exists(),
        "napoveda": card_help.for_card(card, may_edit=may_edit, working=working),
    })


@login_required
@require_POST
def card_action(request, pk):
    card = _card(request, pk)
    action = request.POST.get("akce")
    user = request.user
    if action in ("k_revizi", "vratit", "nova_verze") and not services.may_edit_card(user, card):
        return _denied(request, services.EDITORS_TEXT)
    try:
        if action == "k_revizi":
            services.submit_for_review(card)
            messages.success(request, f"{card.variant.topic}: karta čeká na garanta oblasti "
                                      f"„{card.variant.domain}“.")
        elif action == "vratit":
            services.return_to_draft(card)
            messages.info(request, f"Karta {card} je zase návrh k úpravě.")
        elif action == "schvalit":
            services.approve(card, by=user)
            messages.success(request, f"{card.variant.topic}: celá karta je potvrzená, zpráva "
                                      "od teď používá její texty.")
        elif action == "nova_verze":
            new = services.new_version(card, by=user)
            messages.success(request, f"Vznikla rozpracovaná verze {new.version}. Zpráva používá "
                                      "dosavadní, dokud garant novou nepotvrdí.")
            return redirect("genetics_card_edit", pk=new.pk)
        elif action == "vyradit":
            if not _is_admin(user):
                return _denied(request, "Vyřadit kartu smí jen správce.")
            services.retire(card)
            messages.info(request, f"Karta {card} je vyřazená.")
        else:
            messages.error(request, "Neznámá akce.")
    except PermissionError as exc:
        return _denied(request, str(exc))
    except ValueError as exc:
        messages.error(request, str(exc))
    record(request, AuditLog.Action.UPDATE, card, karta=str(card), akce=action)
    return redirect("genetics_card", pk=card.pk)


# --- zpráva a dotazník klienta (seznam a tři kroky jsou v client_views.py) ------------------

def _subject(request, pk):
    return get_object_or_404(Subject.objects.for_user(request.user).select_related("sport"), pk=pk)


@login_required
@require_POST
def report_create(request, pk):
    """Koncept genetické zprávy z ověřeného vzorku – pro sportovce nebo pro lékaře."""
    from apps.reports import llm
    from apps.reports.ai_models import is_offered

    from . import report as genetics_report

    if not services.may_view_genotypes(request.user):
        return _denied(request, "Genetickou zprávu sestaví jen účet s přístupem ke genetice.")
    subject = _subject(request, pk)
    sample = get_object_or_404(subject.genetic_samples, pk=request.POST.get("vzorek"))
    model = request.POST.get("model", "").strip()
    audience = request.POST.get("pro")
    # Dvojí kliknutí nebo obnovení stránky nesmí založit druhý koncept.
    recent = (Report.objects.filter(genetic_sample=sample, audience=audience,
                                    status=Report.Status.DRAFT,
                                    created_at__gte=timezone.now() - timedelta(minutes=2))
              .order_by("-pk").first())
    if recent is not None:
        messages.info(request, f"Koncept {recent.report_number} se právě založil – otevírám ho "
                               "místo dalšího.")
        return redirect("report_detail", pk=recent.pk)
    try:
        report = genetics_report.build_draft(
            sample, user=request.user, audience=audience,
            model=model if model and llm.is_enabled() and is_offered(model) else None)
    except genetics_report.GeneticsReportError as exc:
        messages.error(request, str(exc))
        return redirect("genetics_subject", pk=pk)
    record(request, AuditLog.Action.CREATE, report, subject_code=subject.code, genetika=True)
    return redirect("report_detail", pk=report.pk)


@login_required
def questionnaire(request, pk):
    """Nepovinný dotazník ke genetickému vyšetření vyplněný v laboratoři (za klienta nebo s ním)."""
    if not services.may_view_genotypes(request.user):
        return _denied(request, "Dotazník genetiky otevře jen účet s přístupem ke genetice.")
    subject = _subject(request, pk)
    form = questionnaires.questionnaire(seed.QUESTIONNAIRE_CODE, request.user.organization)
    if form is None:
        messages.error(request, "Dotazník genetiky není v katalogu (seed_catalog ho založí).")
        return redirect("genetics_subject", pk=pk)
    previous = questionnaires.latest(subject, seed.QUESTIONNAIRE_CODE)
    if request.method == "POST":
        values = questionnaires.parse_answers(form, request.POST)
        source = (QuestionnaireResponse.Source.SUBJECT if request.POST.get("vyplnil") == "sportovec"
                  else QuestionnaireResponse.Source.OPERATOR)
        response = questionnaires.save_standalone(subject, form, values, source=source)
        clients.goal_from(response)
        record(request, AuditLog.Action.UPDATE, response, subject_code=subject.code,
               dotaznik=form.code)
        messages.success(request, "Dotazník je uložený.")
        return redirect("genetics_subject", pk=pk)
    return render(request, "measurements/questionnaire_form.html", {
        "questionnaire": form, "subject": subject, "previous": previous, "optional": True,
        "sections": questionnaires.sections(form, previous),
        "back_url": reverse("genetics_subject", args=[subject.pk]),
        "back_label": f"Genetika · {subject.display_for(request.user)}",
        "who": True,
    })
