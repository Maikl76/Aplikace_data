"""
Obrazovky genetiky v aplikaci laboratoře.

* Genetika – přehled panelu, karet a fronty revize; garant tu vidí, co čeká na něj.
* Karta – čitelná podoba verze karty s kontrolou před schválením a tlačítky
  stavu (k revizi, schválit, vrátit, nová verze, vyřadit).
* Sportovec – souhlas, vzorky a genotypy; genotypy vidí jen správce a laborant.
"""

from datetime import timedelta

from django import forms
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
from apps.reports.models import Audience, Report
from apps.subjects.models import Subject

from . import card_help, crypto, research, seed, services
from .models import Domain, GeneCard, GenePanel, GeneticSample, GeneVariant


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


# --- přehled -------------------------------------------------------------------

@login_required
def home(request):
    user = request.user
    variants = list(_catalog(GeneVariant, user).select_related("domain")
                    .prefetch_related("cards").order_by("order", "gene"))
    editable = set(services.card_domains(user).values_list("pk", flat=True))
    for v in variants:
        cards = sorted(v.cards.all(), key=lambda c: c.version)
        v.approved = next((c for c in cards if c.status == GeneCard.Status.APPROVED), None)
        v.working = next((c for c in cards if c.status in GeneCard.EDITABLE), None)
        v.latest = cards[-1] if cards else None
        v.garant = v.domain.is_guarantor(user)
        v.editable = v.domain_id in editable
    review = [v for v in variants if v.working and v.working.status == GeneCard.Status.REVIEW]
    domains = list(_catalog(Domain, user).filter(is_active=True).prefetch_related("guarantors"))
    panels = list(_catalog(GenePanel, user).filter(is_active=True).prefetch_related("items"))
    from apps.core import entrance

    samples = None
    if services.may_view_genotypes(user) and not entrance.is_outer():
        rows = GeneticSample.objects.filter(subject__organization=user.organization)
        samples = {"celkem": rows.count(),
                   "neovereno": rows.filter(status=GeneticSample.Status.RECEIVED).count()}
    vyzkum = None
    if _may_research(user) and user.organization_id and not entrance.is_outer():
        try:
            eligible = len(research.eligible_subjects(user.organization, user))
            vyzkum = {"osob": eligible, "minimum": research.MIN_SUBJECTS,
                      "frekvence": research.frequencies(user.organization, user)
                      if crypto.configured() else []}
        except Exception:  # bez klíče nebo s jiným klíčem genotypy nejdou číst
            vyzkum = {"osob": 0, "minimum": research.MIN_SUBJECTS, "frekvence": []}
    from apps.core.steps import next_step

    from .interaction_views import interaction_status
    from .setup_views import setup_steps

    steps = setup_steps(user)
    return render(request, "genetics/home.html", {
        "genetic_rules": _genetic_rules(user),
        "measurement_mode": measurement_mode(domains),
        "variants": variants, "review": review, "domains": domains, "panels": panels,
        "samples": samples, "key_missing": not crypto.configured(),
        "approved_count": sum(1 for v in variants if v.approved),
        "vyzkum": vyzkum, "steps": steps,
        "next_step": next_step(steps), "interactions": interaction_status(user),
        "may_edit": services.may_manage_cards(user),
        "is_admin": _is_admin(user),
    })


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
        return redirect("genetics_home")
    domains = _catalog(Domain, user).filter(is_active=True).order_by("order", "pk")
    first = domains.first()
    changed = domains.exclude(show_measurements=(wanted == "hodnoty")).update(
        show_measurements=(wanted == "hodnoty"), updated_at=timezone.now())
    if first is not None:
        record(request, AuditLog.Action.UPDATE, first, nastaveni="mereni_v_geneticke_zprave",
               rezim=wanted, oblasti=changed)
    messages.success(request, "Genetická zpráva teď uvádí hodnoty měření (test, datum, kvalita, "
                              "norma jen s referenčním souborem)." if wanted == "hodnoty" else
                     "Genetická zpráva teď uvádí jen, které výsledky měření jsou k dispozici – "
                     "bez hodnot a bez vyhodnocení (první verze podle podkladů).")
    return redirect(reverse("genetics_home") + "#mereni-ve-zprave")


@login_required
def research_export(request):
    """Anonymizovaný ZIP pro výzkum – jen osoby se souhlasem s výzkumem, od pěti osob."""
    from django.http import HttpResponse

    if not _may_research(request.user):
        return _denied(request, RESEARCH_DENIED)
    if not crypto.configured():
        messages.error(request, crypto.CHYBI)
        return redirect("genetics_home")
    try:
        content, count = research.build_export(request.user.organization, request.user)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("genetics_home")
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
            messages.success(request, f"Karta {card} čeká na garanta oblasti "
                                      f"„{card.variant.domain}“.")
        elif action == "vratit":
            services.return_to_draft(card)
            messages.info(request, f"Karta {card} je zase návrh k úpravě.")
        elif action == "schvalit":
            services.approve(card, by=user)
            messages.success(request, f"Karta {card} je schválená – od teď je to jediné znění, "
                                      "které smí do zpráv.")
        elif action == "nova_verze":
            new = services.new_version(card, by=user)
            messages.success(request, f"Vznikla verze {new.version} jako návrh – projděte "
                                      "kroky průvodce a pošlete ji k revizi.")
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


# --- sportovec -------------------------------------------------------------------

class SampleForm(forms.Form):
    provider = forms.CharField(label="Laboratoř", max_length=200, required=False)
    sampled_on = forms.DateField(label="Datum odběru", required=False,
                                 widget=forms.DateInput(attrs={"type": "date"}))
    reported_on = forms.DateField(label="Datum výsledku", required=False,
                                  widget=forms.DateInput(attrs={"type": "date"}))
    external_reference = forms.CharField(label="Reference laboratoře", max_length=120,
                                         required=False)
    note = forms.CharField(label="Poznámka", max_length=255, required=False)

    def __init__(self, panel, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.panel = panel
        self.items = list(panel.active_items())
        if not self.fields["provider"].initial:
            self.fields["provider"].initial = panel.provider
        for item in self.items:
            self.fields[f"g_{item.variant_id}"] = forms.CharField(
                label=item.variant.label, max_length=16, required=False,
                help_text=", ".join(item.variant.genotype_label(g) for g in item.variant.genotypes),
                widget=forms.TextInput(attrs={"placeholder": "zápis laboratoře"}))
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "input mt-1")

    def genotype_fields(self):
        return [(item, self[f"g_{item.variant_id}"]) for item in self.items]

    def genotypes(self) -> dict:
        return {item.variant_id: self.cleaned_data.get(f"g_{item.variant_id}", "")
                for item in self.items}


def _subject(request, pk):
    return get_object_or_404(Subject.objects.for_user(request.user).select_related("sport"), pk=pk)


@login_required
def subject(request, pk):
    if not services.may_view_genotypes(request.user):
        return _denied(request, "Genetická data sportovců vidí jen účet s přístupem ke genetice "
                                "(nastavuje správce v Kolegové → Přístup).")
    subject = _subject(request, pk)
    record(request, AuditLog.Action.VIEW, subject, subject_code=subject.code, genetika=True)
    state = services.consent_state(subject)
    panels = list(_catalog(GenePanel, request.user).filter(is_active=True))
    panel = None
    if panels:
        wanted = request.GET.get("panel") or request.POST.get("panel")
        panel = next((p for p in panels if str(p.pk) == str(wanted)), panels[0])
    entry_blocked = (crypto.CHYBI if not crypto.configured()
                     else state.blocked_reason or ("Sportovec nemá platný souhlas s genetickými daty."
                                                   if not state.valid else "")
                     if panels else "Není žádný aktivní panel variant (Genetika → krok 3 Panel a laboratoř).")
    form = SampleForm(panel) if panel else None
    if request.method == "POST" and request.POST.get("akce") == "vzorek":
        if entry_blocked:
            messages.error(request, entry_blocked)
            return redirect("genetics_subject", pk=pk)
        form = SampleForm(panel, request.POST)
        if form.is_valid():
            sample = services.record_sample(subject, panel, by=request.user,
                                            data=form.cleaned_data, genotypes=form.genotypes())
            record(request, AuditLog.Action.CREATE, sample, subject_code=subject.code,
                   panel=str(panel))
            unclear = sample.genotypes.exclude(quality="ok").count()
            messages.success(request, "Vzorek je uložený (neověřený)."
                             + (f" {unclear}× nejasný nebo chybějící zápis – zkontrolujte."
                                if unclear else ""))
            return redirect("genetics_subject", pk=pk)
    samples = list(subject.genetic_samples.select_related("panel", "verified_by", "entered_by")
                   .prefetch_related("genotypes__variant").order_by("-created_at"))
    for s in samples:
        s.rows = [_genotype_row(g) for g in s.genotypes.all() if g.variant.is_active]
    response = questionnaires.latest(subject, seed.QUESTIONNAIRE_CODE)
    from apps.reports import llm
    from apps.reports.ai_models import choices as model_choices
    from apps.reports.models import Report

    from .report import AUDIENCES

    reports = list(Report.objects.filter(subject=subject, kind=Report.Kind.GENETICS)
                   .order_by("-created_at"))
    usable = [s for s in samples if s.is_usable]
    steps = _subject_steps(state, samples, usable, response, reports)
    return render(request, "genetics/subject.html", {
        "reports": reports, "usable_samples": usable, "steps": steps,
        "next_step": next((s for s in steps if not s["done"]), None),
        "audiences": [(a, Audience(a).label) for a in AUDIENCES],
        "model_choices": model_choices() if llm.is_enabled() else [],
        "subject": subject, "display_name": subject.display_for(request.user),
        "state": state, "samples": samples, "panels": panels, "panel": panel, "form": form,
        "entry_blocked": entry_blocked,
        "questionnaire": questionnaires.questionnaire(seed.QUESTIONNAIRE_CODE,
                                                     request.user.organization),
        "response": response,
        "answers": questionnaires.sections(response.questionnaire, response) if response else [],
    })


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
    """Dotazník ke genetickému vyšetření vyplněný v laboratoři (za sportovce nebo s ním)."""
    if not services.may_view_genotypes(request.user):
        return _denied(request, "Dotazník genetiky otevře jen účet s přístupem ke genetice.")
    subject = _subject(request, pk)
    form = questionnaires.questionnaire(seed.QUESTIONNAIRE_CODE, request.user.organization)
    if form is None:
        messages.error(request, "Dotazník genetiky není v katalogu (seed_catalog ho založí).")
        return redirect("genetics_subject", pk=pk)
    previous = questionnaires.latest(subject, seed.QUESTIONNAIRE_CODE)
    missing, values = [], None
    if request.method == "POST":
        values = questionnaires.parse_answers(form, request.POST)
        missing = questionnaires.missing_required(form, values)
        if not missing:
            source = (QuestionnaireResponse.Source.SUBJECT if request.POST.get("vyplnil") == "sportovec"
                      else QuestionnaireResponse.Source.OPERATOR)
            response = questionnaires.save_standalone(subject, form, values, source=source)
            record(request, AuditLog.Action.UPDATE, response, subject_code=subject.code,
                   dotaznik=form.code)
            messages.success(request, "Dotazník je uložený.")
            return redirect("genetics_subject", pk=pk)
        messages.error(request, "Doplňte povinné otázky, nebo u nich zvolte „nevím“ / „netýká se“.")
    return render(request, "measurements/questionnaire_form.html", {
        "questionnaire": form, "subject": subject, "previous": previous, "missing": missing,
        "sections": questionnaires.sections(form, previous, values=values, missing=missing),
        "back_url": reverse("genetics_subject", args=[subject.pk]),
        "back_label": f"Genetika · {subject.display_for(request.user)}",
        "who": True,
    })


def _subject_steps(state, samples, usable, response, reports) -> list[dict]:
    """Pět kroků u sportovce: souhlas → vzorek → ověření → dotazník → zpráva."""
    from apps.core.steps import step

    received = [s for s in samples if s.status == GeneticSample.Status.RECEIVED]
    return [
        step(1, "Souhlas", state.valid,
             state.blocked_reason or ("platí" if state.valid else "zapište převzatý podepsaný "
                                                               "souhlas, nebo ho dá sportovec v portálu"),
             url="#souhlas"),
        step(2, "Vzorek a výsledek", bool(usable or received),
             "opište genotypy z výsledku laboratoře", url="#vzorek"),
        step(3, "Ověření", bool(usable),
             ("potvrďte, že výsledek patří tomuto sportovci" if received else "po založení vzorku"),
             url="#overeni"),
        step(4, "Dotazník", response is not None,
             "cíl, trénink, zkušenost, kofein, laktóza – v portálu nebo tady", url="#dotaznik"),
        step(5, "Zpráva", bool(reports), "sestavte koncept, zkontrolujte a vydejte", url="#zprava"),
    ]


def _genotype_row(genotype) -> dict:
    try:
        value, raw = genotype.value, genotype.raw
    except Exception:
        value, raw = "", "(nejde přečíst – jiný nebo chybějící klíč)"
    return {"variant": genotype.variant, "value": value, "raw": raw,
            "label": genotype.variant.genotype_label(value) if value else "",
            "quality": genotype.get_quality_display(), "ok": genotype.quality == "ok"}


@login_required
@require_POST
def subject_action(request, pk):
    if not services.may_view_genotypes(request.user):
        return _denied(request, "Genetická data mění jen účet s přístupem ke genetice.")
    subject = _subject(request, pk)
    action = request.POST.get("akce")
    try:
        if action == "souhlas_udelit":
            services.grant_consent(subject, by=request.user,
                                   note="podepsaný souhlas převzala laboratoř")
            messages.success(request, "Souhlas s genetickými daty je zapsaný.")
        elif action == "souhlas_odvolat":
            services.revoke_consent(subject, by=request.user)
            messages.info(request, "Souhlas je odvolaný; genotypy sportovce jsou smazané.")
        elif action in ("overit", "nevalidni"):
            sample = get_object_or_404(subject.genetic_samples, pk=request.POST.get("vzorek"))
            if action == "overit":
                services.verify_sample(sample, by=request.user)
                messages.success(request, "Vzorek je ověřený – výsledek patří sportovci.")
            else:
                services.invalidate_sample(sample, reason=request.POST.get("duvod", "")
                                           or "neuvedeno")
                messages.info(request, "Vzorek je označený jako nevalidní.")
        else:
            messages.error(request, "Neznámá akce.")
    except ValueError as exc:
        messages.error(request, str(exc))
    record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code,
           genetika=action)
    return redirect("genetics_subject", pk=pk)
