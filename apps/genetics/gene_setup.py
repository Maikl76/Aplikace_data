"""
Uložení odpovědí na čtyři otázky u genu (apps/genetics/answers.py).

Garant oblasti rozhoduje sám a jeho odpověď platí hned. Kolega, který gen smí upravovat
(správce, určený metodik), odpověď jen navrhne: garant ji potvrdí, upraví, nebo zamítne.

Co se při uložení stane s kartou:

- návrh karty se stane platnou kartou, jakmile garant potvrdí, co znamená výsledek – bez toho
  zpráva o genu nemá co říct;
- odpověď, která u platné karty chyběla, se doplní na místě; změna odpovědi, která už platila,
  je nová verze karty (stará zůstane v historii) – co jednou platilo, se nepřepisuje;
- rozpracovaná odborná verze (průvodce kartou) dostane stejnou změnu, aby ji při schválení
  nevrátila zpátky – jen kde ji mezitím nikdo neupravil sám.

Každá změna textu zůstává v revizních záznamech karty: původní a nové znění, kdo a kdy.
"""

import copy

from django.db import transaction
from django.utils import timezone

from . import answers, services, wording
from .answers import DOES, LIMITS, MEANS
from .models import (
    ANSWER_REASON,
    CardRevision,
    GeneCard,
    GenotypeText,
    Recommendation,
    person_label,
)

MAX_TEXT = 2000
OWN_LIMIT = 500


class AnswerError(ValueError):
    """Odpověď nejde uložit – uživatel se musí dozvědět proč."""


# --- co odpověď obsahuje ----------------------------------------------------------------------

def base(card, key: str, *, with_proposal: bool = True) -> dict:
    """
    Znění, ze kterého se vychází: návrh kolegy, jinak karta. ``{"text": …}``,
    ``{"texty": {genotyp: …}}``, nebo ``{"doporuceni": [{"puvodni", "genotyp", "text",
    "pouzit"}], "vlastni": ""}`` – texty i se značkami a štítky zdrojů.
    """
    if with_proposal and (found := answers.proposal(card, key).get("obsah")):
        return copy.deepcopy(found)
    if key in (DOES, LIMITS):
        return {"text": answers.raw_texts(card, key)[0]}
    if key == MEANS:
        return {"texty": dict(zip(card.variant.genotypes, answers.raw_texts(card, key),
                                  strict=True))}
    return {"doporuceni": [{"puvodni": r.text, "genotyp": r.genotype, "text": r.text,
                            "pouzit": r.is_active and not wording.missing(r.text)}
                           for r in card.recommendations.all()], "vlastni": ""}


def _typed(post, name: str) -> str:
    text = wording.tidy(post.get(f"text_{name}", ""))
    if len(text) > MAX_TEXT:
        raise AnswerError(f"Text je delší než {MAX_TEXT} znaků – zkraťte ho.")
    if services.MARKER.search(text) or "[OVĚŘIT" in text or "[DOPLNIT" in text:
        raise AnswerError("V textu zůstala pracovní značka v hranatých závorkách – smažte ji.")
    return text


def _text(post, name: str, raw: str) -> str:
    """Znění po odpovědi: přepsané, bez označených vět, nebo potvrzené tak, jak je."""
    if post.get(f"uprav_{name}"):
        typed = _typed(post, name)
        # beze změny zůstanou u vět zdroje; přepsaný text je garantův
        return wording.confirmed(raw) if typed == wording.shown(raw) else typed
    return wording.confirmed(raw, drop=bool(post.get(f"bez_{name}")))


def read(card, key: str, post) -> dict:
    """Odpověď z formuláře v podobě ``base()``; pole jsou v templates/genetics/otazky/."""
    start = base(card, key)
    if key in (DOES, LIMITS):
        return {"text": _text(post, "odpoved", start["text"])}
    if key == MEANS:
        return {"texty": {g: _text(post, g, raw) for g, raw in start["texty"].items()}}
    chosen, rows = set(post.getlist("doporuceni")), []
    for number, row in enumerate(start["doporuceni"]):
        name, use = str(number), str(number) in chosen
        text = row["text"]
        if use and post.get(f"uprav_{name}"):
            typed = _typed(post, name)
            text = wording.confirmed(text) if typed == wording.shown(text) else typed
        elif use and wording.missing(text):
            raise AnswerError("Doporučení, ve kterém chybí údaj ("
                              f"{wording.missing(text)}), nejde použít – doplňte ho, nebo ho "
                              "nechte nezaškrtnuté.")
        elif use:
            text = wording.confirmed(text)
        rows.append({**row, "text": text, "pouzit": use})
    own = wording.tidy(post.get("vlastni", "")) if "vlastni" in chosen else ""
    if "vlastni" in chosen and not own:
        raise AnswerError("Napište vlastní doporučení, nebo ho nechte nezaškrtnuté.")
    if len(own) > OWN_LIMIT:
        raise AnswerError(f"Vlastní doporučení má nejvýš {OWN_LIMIT} znaků.")
    return {"doporuceni": rows, "vlastni": own}


def _check(card, key: str, new: dict) -> None:
    """Co odpověď musí splnit: nic prázdného, žádný výrok, který zpráva nesmí říct."""
    if key in (DOES, LIMITS):
        texts = {"Text pro klienta": new["text"]}
    elif key == MEANS:
        texts = {f"Text pro výsledek {card.variant.genotype_label(g)}": t
                 for g, t in new["texty"].items()}
    else:
        texts = {f"Doporučení „{wording.client(r['text'])[:50]}…“": r["text"]
                 for r in new["doporuceni"] if r["pouzit"]}
        if new["vlastni"]:
            texts["Vlastní doporučení"] = new["vlastni"]
    for label, text in texts.items():
        if not wording.client(text):
            raise AnswerError(f"{label}: nic nezbylo – napište vlastní znění.")
        if text.rstrip(". ").endswith("…") or "…;" in text or " … " in text:
            raise AnswerError(f"{label}: místo tří teček doplňte chybějící údaj.")
        if hits := services.forbidden_in(card, wording.client(text)):
            raise AnswerError(f"{label} obsahuje výrok, který zpráva nesmí říct: „{hits[0]}“.")


# --- zápis do karty -----------------------------------------------------------------------------

def _history(card, part: str, key: str, old: str, new: str, by) -> None:
    if (old or "").strip() == (new or "").strip():
        return
    decision = CardRevision.Decision
    CardRevision.objects.create(
        card=card, part=part[:120], original=old, proposal=new,
        reason=f"{ANSWER_REASON} „{answers.question(key).title}“",
        decision=decision.ACCEPTED if new.strip() else decision.REMOVED,
        decision_note=("Potvrzeno garantem." if wording.client(old) == wording.client(new)
                       else "Znění garanta."),
        decided_by=by, decided_at=timezone.now(), created_by=by)


def _write(card, key: str, new: dict, *, by, history: bool = True) -> None:
    """Zapíše znění do karty; doporučení se páruje podle původního znění a genotypu."""
    log = _history if history else (lambda *args: None)
    if key in (DOES, LIMITS):
        name, part = (("biology_client", "Biologická funkce pro klienta") if key == DOES
                      else ("limitations", "Omezení interpretace"))
        old = getattr(card, name)
        setattr(card, name, new["text"])
        card.save(update_fields=[name, "updated_at"])
        log(card, part, key, old, new["text"], by)
    elif key == MEANS:
        for order, (genotype, text) in enumerate(new["texty"].items()):
            row, _ = GenotypeText.objects.get_or_create(card=card, genotype=genotype,
                                                        defaults={"order": order})
            old, row.client_text = row.client_text, text
            row.save(update_fields=["client_text"])
            log(card, f"Text pro genotyp {genotype}", key, old, text, by)
    else:
        rows = {(r["puvodni"], r["genotyp"]): r for r in new["doporuceni"]}
        for rec in card.recommendations.all():
            row = rows.get((rec.text, rec.genotype))
            if row is None:
                continue
            old, rec.text, rec.is_active = rec.text, row["text"], row["pouzit"]
            rec.save(update_fields=["text", "is_active"])
            log(card, f"Doporučení – {rec.get_kind_display().lower()}", key, old, rec.text, by)
        if new["vlastni"]:
            last = max((r.order for r in card.recommendations.all()), default=-1)
            Recommendation.objects.create(card=card, kind=Recommendation.Kind.OTHER,
                                          basis=Recommendation.Basis.GENERAL,
                                          text=new["vlastni"], order=last + 1)
            log(card, "Vlastní doporučení", key, "", new["vlastni"], by)
    _forget(card)


def _forget(card) -> None:
    """Zahodí dřív načtené texty karty, ať otisk vychází z právě zapsaných."""
    if hasattr(card, "_prefetched_objects_cache"):
        card._prefetched_objects_cache = {}


def _confirm(card, key: str, by) -> None:
    records = answers.records(card)
    records[key] = {"kdo": person_label(by), "kdy": timezone.now().isoformat(),
                    "otisk": answers.fingerprint(card, key)}
    card.answers = records
    card.save(update_fields=["answers", "updated_at"])


def _next_version(card, by) -> GeneCard:
    """
    Nová platná verze se stejným obsahem; dosavadní zůstane v historii. Rozpracovaná odborná
    verze se posune za ni, aby nejvyšší číslo mělo pořád to, na čem se pracuje.
    """
    newest = card.variant.cards.order_by("-version").first()
    version = newest.version + 1
    if newest.is_editable:
        newest.version, version = version, newest.version
        newest.save(update_fields=["version", "updated_at"])
    fresh = services.copy_card(card, by=by, version=version)
    now = timezone.now()
    GeneCard.objects.filter(pk=card.pk).update(status=GeneCard.Status.SUPERSEDED, updated_at=now)
    fresh.status, fresh.approved_by, fresh.approved_at = GeneCard.Status.APPROVED, by, now
    fresh.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
    return fresh


def _publish(card, by) -> None:
    """Návrh karty začne platit, jakmile zpráva o genu má co říct."""
    if card.is_editable and MEANS in answers.valid(card):
        card.status = GeneCard.Status.APPROVED
        card.approved_by, card.approved_by_name = by, ""
        card.approved_at = timezone.now()
        card.save(update_fields=["status", "approved_by", "approved_by_name", "approved_at",
                                 "updated_at"])


def _working(variant):
    """Karta, do které jde odpověď: platná, návrh; ze samotného původního znění vznikne návrh."""
    card = answers.live(variant)
    if card is None:
        raise AnswerError("Gen zatím nemá kartu.")
    if card.is_approved or card.is_editable:
        return card
    return services.new_version(card)


@transaction.atomic
def apply(variant, key: str, new: dict, *, by) -> GeneCard:
    """Odpověď garanta: zapíše znění, potvrdí ho a vrátí kartu, která od teď platí."""
    card = _working(variant)
    before = answers.content(card, key)
    drafts = [d for d in variant.cards.filter(status__in=GeneCard.EDITABLE).exclude(pk=card.pk)
              if answers.content(d, key) == before]
    if card.is_approved and key in answers.valid(card) and _changes(card, key, new):
        card = _next_version(card, by)
    _write(card, key, new, by=by)
    _confirm(card, key, by)
    _publish(card, by)
    for draft in drafts:
        draft.refresh_from_db()
        _write(draft, key, new, by=by, history=False)
        _confirm(draft, key, by)
    return card


def _changes(card, key: str, new: dict) -> bool:
    """Řekne zpráva po uložení něco jiného než teď?"""
    if key in (DOES, LIMITS):
        return wording.client(new["text"]) != answers.content(card, key)
    if key == MEANS:
        return {g: wording.client(t) for g, t in new["texty"].items()} != answers.content(card, key)
    now = [(wording.client(r.text), r.genotype) for r in card.recommendations.all() if r.is_active]
    after = [(wording.client(r["text"]), r["genotyp"]) for r in new["doporuceni"] if r["pouzit"]]
    return bool(new["vlastni"]) or now != after


@transaction.atomic
def propose(variant, key: str, new: dict, *, by) -> GeneCard:
    """Návrh kolegy: leží vedle platné odpovědi a zprávu nemění, dokud ho garant nepotvrdí."""
    card = _working(variant)
    records = answers.records(card)
    records[key] = {**records.get(key, {}),
                    "navrh": {"kdo": person_label(by), "kdy": timezone.now().isoformat(),
                              "obsah": new}}
    card.answers = records
    card.save(update_fields=["answers", "updated_at"])
    return card


def save(variant, user, key: str, post) -> str:
    """Uloží odpověď garanta, nebo návrh kolegy; vrací větu, co se stalo."""
    card = answers.live(variant)
    if card is None:
        raise AnswerError("Gen zatím nemá kartu.")
    new = read(card, key, post)
    _check(card, key, new)
    title = answers.question(key).title
    if services.may_approve(user, card):
        if key in answers.valid(card) and not _changes(card, key, new):
            if answers.proposal(card, key):
                reject(variant, key)
            return f"{title} Beze změny."
        apply(variant, key, new, by=user)
        return f"{title} Uloženo, platí od teď."
    if key in answers.valid(card) and not _changes(card, key, new):
        return f"{title} Beze změny."
    propose(variant, key, new, by=user)
    return f"{title} Návrh je uložený, potvrdí ho garant."


def try_out(variant, user, key: str, post) -> None:
    """
    Zapíše rozepsanou odpověď, jako by ji garant potvrdil – pro živou ukázku. Volá se jen
    uvnitř transakce, která se pak vrátí zpět; rozepsané znění, které uložit nejde, se přeskočí.
    """
    card = answers.live(variant)
    if card is None:
        return
    new = read(card, key, post)
    _check(card, key, new)
    apply(variant, key, new, by=user)


@transaction.atomic
def reject(variant, key: str) -> None:
    """Zamítne návrh kolegy; odpověď zůstane, jak byla."""
    card = answers.live(variant)
    records = answers.records(card)
    if key in records:
        records[key].pop("navrh", None)
        if not records[key]:
            records.pop(key)
        card.answers = records
        card.save(update_fields=["answers", "updated_at"])
