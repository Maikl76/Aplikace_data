"""
Geny: seznam a čtyři otázky, každá na jedné obrazovce s ukázkou zprávy vedle (docs/genetika.md).

- bez ``otazka`` je to přehled genu: čtyři odpovědi, u každé *Upravit*;
- **Použít a dál** odpověď uloží a jde na další nezodpovězenou otázku, **Přeskočit** jen dál;
  po poslední otázce se ukáže hotový přehled a z něj jedno tlačítko na další gen;
- text je napsaný předem. Věty, které nikdo neporovnal se zdrojem, jsou zvýrazněné a zdroj je
  hned pod nimi: garant je jedním tlačítkem potvrdí, vynechá, nebo přepíše;
- ukázka vpravo se při psaní mění hned: odpověď se zkusí zapsat, přečte se, co by řekla zpráva,
  a databáze se vrátí zpět (nic se neuloží).

Garant oblasti rozhoduje sám, ostatní, kdo gen smí upravovat, odpověď navrhnou (gene_setup.py).
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core import entrance
from apps.core.audit import record
from apps.core.models import AuditLog

from . import answers, gene_setup, notation, services, sources, wording
from .answers import ADVICE, DOES, KEYS, LIMITS, MEANS, QUESTIONS
from .lab_views import may_confirm
from .models import GeneVariant, Recommendation
from .views import _catalog, _denied, _is_admin

HINTS = {
    DOES: "Jedna až tři věty pro klienta: k čemu v těle gen je.",
    MEANS: "Klient dostane jen text pro svůj výsledek.",
    LIMITS: "Aby si klient z výsledku nevyvodil víc, než říká.",
    ADVICE: "Vyberte jedno i víc, zpráva ukáže všechna vybraná.",
}


# --- seznam -------------------------------------------------------------------------------

@login_required
def gene_list(request):
    user = request.user
    everything = answers.genes(user)
    genes = [g for g in everything if g.variant.is_active]
    panel = notation.panel_of(user)
    unconfirmed = notation.unconfirmed(panel)
    nobody = bool(genes) and not any(g.guarantors for g in genes)
    # jedno modré tlačítko: dokud nikdo neodpovídá, je na řadě určit garanta
    first = None if nobody and _is_admin(user) else next(
        (g for g in genes if g.may_edit and g.next), None)
    return render(request, "genetics/genes.html", {
        "genes": genes, "off": [g for g in everything if not g.variant.is_active],
        "first": first, "is_admin": _is_admin(user), "panel": panel,
        "unconfirmed": unconfirmed, "lab_ready": panel is not None and not unconfirmed,
        "may_confirm_lab": may_confirm(user) and not entrance.is_outer(), "nobody": nobody,
        "may_new": services.may_manage_cards(user),
    })


@login_required
@require_POST
def gene_switch(request, pk):
    """Zapnout nebo vypnout gen: rozhoduje garant oblasti nebo správce."""
    variant = _variant(request, pk)
    if not (variant.domain.is_guarantor(request.user) or _is_admin(request.user)):
        return _denied(request, "Gen zapíná a vypíná garant oblasti nebo správce.")
    turn_on = request.POST.get("akce") == "zapnout"
    if variant.is_active != turn_on:
        variant.is_active = turn_on
        variant.save(update_fields=["is_active"])
        record(request, AuditLog.Action.UPDATE, variant, genetika="gen",
               stav="zapnutý" if turn_on else "vypnutý")
    if turn_on:
        messages.success(request, f"{variant.topic}: gen je zapnutý. Zpráva o něm začne mluvit, "
                                  "až bude jasné, co jeho výsledek znamená.")
        return redirect("genetics_gene", pk=variant.pk)
    messages.info(request, f"{variant.topic}: gen je vypnutý. Zpráva o něm mlčí, texty i zapsané "
                           "výsledky zůstávají.")
    return redirect("genetics_genes")


# --- gen a jeho otázky ------------------------------------------------------------------------

def _variant(request, pk) -> GeneVariant:
    return get_object_or_404(_catalog(GeneVariant, request.user).select_related("domain"), pk=pk)


def example(variant) -> str:
    """Výsledek, na kterém ukázka zprávu ukazuje: prostřední genotyp."""
    genotypes = variant.genotypes or [""]
    return genotypes[min(1, len(genotypes) - 1)]


def preview(user, variant, *, current: str = "", genotype: str = "") -> dict:
    """Co o genu řekne zpráva klientovi s daným výsledkem; na co chybí odpověď, to také."""
    gene = answers.state(user, variant)
    genotype = genotype if genotype in variant.genotypes else example(variant)
    card = gene.card
    texts: dict[str, list[str]] = {key: [] for key in KEYS}
    if card is not None:
        texts[DOES] = [wording.client(card.biology_client)]
        texts[LIMITS] = [wording.client(card.limitations)]
        row = card.genotype_texts.filter(genotype=genotype).first()
        texts[MEANS] = [wording.client(row.client_text)] if row else []
        texts[ADVICE] = [wording.client(r.text) + (" (jen k cíli, ke kterému se hodí)"
                                                   if r.goals else "")
                         for r in card.recommendations.all()
                         if r.is_active and (not r.genotype or r.genotype == genotype)]
    lines = [{"key": q.key, "answered": gene.answers[q.key], "current": q.key == current,
              "missing": q.missing, "texts": texts[q.key], "list": q.key == ADVICE,
              "proposed": q.key in gene.proposals} for q in QUESTIONS]
    return {"variant": variant, "genotype": variant.genotype_label(genotype), "lines": lines,
            "gene": gene, "options": [(g, variant.genotype_label(g), g == genotype)
                                      for g in variant.genotypes]}


def _preview(request, variant, key: str):
    """Ukázka s rozepsanou odpovědí: zkusí se zapsat a pak se vše vrátí zpět."""
    genotype = request.POST.get("ukazat", "")
    with transaction.atomic():
        try:
            with transaction.atomic():
                if key and services.may_edit_domain(request.user, variant.domain):
                    gene_setup.try_out(variant, request.user, key, request.POST)
        except gene_setup.AnswerError:
            pass                              # rozepsané znění zatím použít nejde
        html = render(request, "genetics/_gene_preview.html", {
            "preview": preview(request.user, variant, current=key, genotype=genotype)})
        transaction.set_rollback(True)
    return html


@login_required
def gene_page(request, pk):
    user, variant = request.user, _variant(request, pk)
    key = request.GET.get("otazka") or ""
    key = key if key in KEYS else ""
    if request.method == "POST":
        if request.POST.get("nahled"):
            return _preview(request, variant, key)
        done = _act(request, variant, key)
        if done is not None:
            return done
    gene = answers.state(user, variant)
    questions = [{"q": q, "n": n, "answered": gene.answers[q.key], "current": q.key == key,
                  "proposal": gene.proposals.get(q.key), "url": answers.url(variant, q.key)}
                 for n, q in enumerate(QUESTIONS, start=1)]
    current = next((q for q in questions if q["current"]), None)
    context = {
        "gene": gene, "variant": variant, "card": gene.card, "questions": questions,
        "current": current, "preview": preview(user, variant, current=key),
        "may_switch": gene.mine or _is_admin(user), "is_admin": _is_admin(user),
        "listed": any(p.pk == user.pk for p in variant.domain.guarantors.all()),
    }
    if current is None:
        context["next_gene"] = _next_gene(user, variant) if gene.may_edit else None
        if gene.card is not None:
            context.update(sources_count=gene.card.sources.count(),
                           evidence_count=gene.card.evidence.count())
    elif gene.may_edit and gene.card is not None:
        skip = _next_question(gene, key)
        context.update(_form(request, gene, key), hint=HINTS[key],
                       strand=key == MEANS and notation.is_ambiguous(variant),
                       skip_url=answers.url(variant, skip))
    return render(request, "genetics/gene.html", context)


def _next_question(gene, key: str) -> str:
    """Další otázka, která ještě čeká (na garanta i s návrhem); žádná = přehled genu."""
    for other in KEYS[KEYS.index(key) + 1:]:
        if not gene.answers[other] and (gene.mine or other not in gene.proposals):
            return other
        if gene.mine and other in gene.proposals:
            return other
    return ""


def _next_gene(user, variant):
    """Další gen, u kterého má tenhle účet co dělat."""
    todo = [g for g in answers.genes(user) if g.variant.is_active and g.may_edit and g.next
            and g.variant.pk != variant.pk]
    order = [g for g in todo if (g.variant.order, g.variant.gene) > (variant.order, variant.gene)]
    return (order or todo or [None])[0]


def _act(request, variant, key: str):
    """Tlačítka otázky; None = zůstat na stránce s vyplněnými hodnotami (chyba)."""
    user = request.user
    if not services.may_edit_domain(user, variant.domain):
        messages.error(request, services.EDITORS_TEXT)
        return redirect(answers.url(variant))
    if not key:
        return redirect(answers.url(variant))
    if request.POST.get("akce") == "nechat":
        if not variant.domain.is_guarantor(user):
            messages.error(request, "Návrh vyřídí garant oblasti.")
            return redirect(answers.url(variant, key))
        gene_setup.reject(variant, key)
        text = f"{answers.question(key).title} Návrh se nepoužije, odpověď zůstala, jak byla."
    else:
        try:
            text = gene_setup.save(variant, user, key, request.POST)
        except gene_setup.AnswerError as exc:
            messages.error(request, str(exc))
            return None
    record(request, AuditLog.Action.UPDATE, variant, gen=variant.label, otazka=key)
    messages.success(request, text)
    gene = answers.state(user, GeneVariant.objects.select_related("domain").get(pk=variant.pk))
    return redirect(answers.url(variant, _next_question(gene, key)))


# --- co otázka nabídne --------------------------------------------------------------------------

def _item(name: str, raw: str, post=None, **extra) -> dict:
    """Jedno znění: věty se zvýrazněním a pole k přepsání (po chybě s tím, co člověk napsal)."""
    rows = wording.paragraphs(raw)
    flagged = [s for paragraph in rows for s in paragraph if s.flagged]
    missing = wording.missing(raw)
    return {
        "name": name, "paragraphs": rows, "flagged": bool(flagged), "missing": missing,
        "check": any(s.check for s in flagged), "empty": not wording.client(raw),
        "labels": [label for s in flagged for label in s.labels],
        "text": (post.get(f"text_{name}", "") if post is not None and f"text_{name}" in post
                 else wording.to_complete(raw) if missing else wording.shown(raw)),
        "edit": bool(post.get(f"uprav_{name}")) if post is not None else not flagged,
        "drop": bool(post.get(f"bez_{name}")) if post is not None else False,
        **extra,
    }


def _form(request, gene, key: str) -> dict:
    card, variant = gene.card, gene.variant
    post = request.POST if request.method == "POST" else None
    start = gene_setup.base(card, key)
    proposal = gene.proposals.get(key)
    if key in (DOES, LIMITS):
        items = [_item("odpoved", start["text"], post)]
    elif key == MEANS:
        items = [_item(g, raw, post, label=variant.genotype_label(g))
                 for g, raw in start["texty"].items()]
    else:
        return {"items": _advice(card, start, post), "proposal": proposal,
                "own": (post.get("vlastni", "") if post is not None else start["vlastni"]),
                "own_checked": ("vlastni" in post.getlist("doporuceni") if post is not None
                                else bool(start["vlastni"])),
                "any_check": False, "sources": []}
    labels = list(dict.fromkeys(label for i in items for label in i["labels"]))
    return {"items": items, "proposal": proposal, "any_check": any(i["check"] for i in items),
            "blank": all(i["empty"] for i in items),
            "sources": sources.cited(card, labels)}


def _advice(card, start: dict, post) -> list[dict]:
    """Doporučení k zaškrtnutí: komu se ukáže a co v něm případně chybí."""
    from .clients import goal_options

    goals = dict(goal_options())
    by_text = {(r.text, r.genotype): r for r in card.recommendations.select_related("protocol")}
    chosen = set(post.getlist("doporuceni")) if post is not None else None
    out = []
    for number, row in enumerate(start["doporuceni"]):
        rec = by_text.get((row["puvodni"], row["genotyp"]))
        measurement = rec is not None and rec.basis == Recommendation.Basis.MEASUREMENT
        item = _item(str(number), row["text"], post)
        note = []
        if row["genotyp"]:
            note.append(f"jen pro výsledek {card.variant.genotype_label(row['genotyp'])}")
        if measurement:
            note.append("nabídka měření" + (
                ", jen klientovi s cílem: "
                + ", ".join(goals.get(g, g).lower() for g in rec.goals) if rec.goals else ""))
        item.update(checked=(str(number) in chosen if chosen is not None
                             else row["pouzit"] and not item["empty"]),
                    note="; ".join(note),
                    edit=bool(post.get(f"uprav_{number}")) if post is not None else False)
        out.append(item)
    return out
