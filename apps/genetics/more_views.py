"""
Genetika → Další nastavení: všechno, co běžná práce s klienty a geny nepotřebuje, na jedné
stránce s větou, k čemu to je (docs/genetika.md). Podstránky: genetika a výsledky testů
(měření ve zprávě pro lékaře, pravidla s genotypem), zakázané věty a výzkum.

Co účet nesmí měnit nebo co jde jen v laboratoři, se nenabízí.
"""

from dataclasses import dataclass

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse

from apps.core import entrance
from apps.core.audit import record
from apps.core.models import AuditLog

from . import crypto, research, seed, services
from .models import Domain, ForbiddenStatement, GeneVariant
from .views import (
    RESEARCH_DENIED,
    _catalog,
    _denied,
    _genetic_rules,
    _is_admin,
    _may_research,
    measurement_mode,
)


@dataclass
class Item:
    key: str
    title: str
    text: str
    url: str
    waiting: int = 0


def groups(user) -> list[tuple[str, str, list[Item]]]:
    """Skupiny odkazů: (kotva, nadpis, položky)."""
    admin, inside = _is_admin(user), not entrance.is_outer()
    editor = services.may_manage_cards(user)

    def item(key, title, text, name, *args, waiting=0, anchor=""):
        return Item(key, title, text, reverse(name, args=args) + anchor, waiting)

    people = [
        item("odpovednost", "Kdo za co odpovídá",
             "Garant pro každý gen; ostatní mohou text navrhnout.",
             "genetics_setup_guarantors" if admin else "responsibilities"),
        item("laborator", "Laboratoř a zápis výsledků", "Kdo test dělá a jak výsledky píše.",
             "genetics_lab")]
    if inside or admin:
        people.append(item(
            "dotaznik", "Celý dotazník",
            f"{len(seed.QUESTIONNAIRE['questions'])} otázek pro osobní konzultaci a výzkum; "
            "zpráva potřebuje jen hlavní cíl.", "questionnaires_settings"))
    mine = [r for r in _genetic_rules(user) if r.mine]
    report = [
        item("testy", "Genetika a výsledky testů",
             "Měření vedle genu ve zprávě pro lékaře a pravidla, která spojují gen s testem.",
             "genetics_testing", waiting=len(mine)),
        item("kombinace", "Kombinace genů",
             "Co se píše o dvou a více genech najednou. Podklady pro garanty, do zprávy nejdou.",
             "genetics_interactions"),
        item("vety", "Zakázané věty", "Co zpráva o genech nesmí říct nikdy.",
             "genetics_forbidden")]
    extend = []
    if editor:
        extend.append(item("novy", "Nový gen", "Přidá gen a provede jeho texty.",
                           "genetics_card_new"))
    if admin:
        extend.append(item("word", "Načíst z Wordu", "Víc genů najednou z připravených podkladů.",
                           "genetics_setup_cards"))
        if inside:
            extend.append(item("prenos", "Přenos na jiný počítač",
                               "Geny a články v jednom souboru.", "transfer_settings"))
    if editor:
        extend.append(item("poznamky", "Odborné poznámky ke kartám",
                           "Co v podkladech zbývá ověřit. Zprávu klientovi neovlivní.",
                           "genetics_review"))
    extend.append(item("navod", "Jak to funguje", "Celá cesta na jedné stránce.",
                       "genetics_guide"))
    out = [("lide", "Lidé a laboratoř", people), ("zprava", "Zpráva", report)]
    if inside and _may_research(user):
        out.append(("vyzkum", "Výzkum", [
            item("vyzkum", "Výzkum", "Anonymní export a jak časté jsou výsledky u našich klientů.",
                 "genetics_research")]))
    out.append(("rozsireni", "Rozšíření a nápověda", extend))
    return out


@login_required
def more(request):
    return render(request, "genetics/more.html", {"groups": groups(request.user)})


@login_required
def testing(request):
    """Genetika a výsledky testů: měření ve zprávě pro lékaře a pravidla s genotypem."""
    user = request.user
    domains = list(_catalog(Domain, user).filter(is_active=True))
    return render(request, "genetics/testing.html", {
        "measurement_mode": measurement_mode(domains), "genetic_rules": _genetic_rules(user),
        "is_admin": _is_admin(user)})


@login_required
def forbidden(request):
    """Zakázané věty společné pro všechny geny; věty jednoho genu jsou v jeho kartě."""
    user = request.user
    shared = ForbiddenStatement.objects.filter(card__isnull=True).order_by("pk")
    if request.method == "POST":
        if not _is_admin(user):
            return _denied(request, "Zakázané věty mění správce.")
        from .card_wizard import _lines

        notes = {s.text: s.note for s in shared}
        lines = _lines(request.POST.get("vety", ""))
        shared.delete()
        for line in lines:
            ForbiddenStatement.objects.create(card=None, text=line, note=notes.get(line, ""))
        record(request, AuditLog.Action.UPDATE, user.organization, genetika="zakazane_vety",
               pocet=len(lines))
        messages.success(request, "Zakázané věty jsou uložené.")
        return redirect("genetics_forbidden")
    genes = []
    for variant in _catalog(GeneVariant, user).order_by("order", "gene"):
        card = variant.current_card() or variant.latest_card()
        if card is not None and (texts := [f.text for f in card.forbidden_statements.all()]):
            genes.append({"variant": variant, "card": card, "texts": texts})
    return render(request, "genetics/forbidden.html", {
        "shared": list(shared), "text": "\n".join(s.text for s in shared), "genes": genes,
        "is_admin": _is_admin(user)})


@login_required
def research_page(request):
    """Výzkum: anonymní export a četnosti genotypů u klientů se souhlasem s výzkumem."""
    user = request.user
    if not _may_research(user):
        return _denied(request, RESEARCH_DENIED)
    people, frequencies = 0, []
    if user.organization_id:
        try:
            people = len(research.eligible_subjects(user.organization, user))
            frequencies = (research.frequencies(user.organization, user)
                           if crypto.configured() else [])
        except Exception:  # bez klíče nebo s jiným klíčem genotypy nejdou číst
            people, frequencies = 0, []
    return render(request, "genetics/research.html", {
        "people": people, "minimum": research.MIN_SUBJECTS, "frequencies": frequencies})
