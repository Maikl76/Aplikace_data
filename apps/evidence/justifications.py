"""
Zdůvodnění metodiky z článků (Články → článek → Zdůvodnění metodiky; u testu v Metodice
testování → Testy → test; docs/clanky.md).

Tři otázky o testu laboratoře, na které odpovídá literatura: **proč tento test**, **jak se
měří** a **jak přesně měří**. AI je vypíše při zpracování článku – proč a jak z podkladů
„zduvodneni“, přesnost z podkladů „spolehlivost“ (ICC, SEM…) – vždy s doslovnou větou
ověřenou v textu článku. Člověk vybere test (a případně ukazatel), zkontroluje větu česky
a uloží. Platí hned, když ho uloží metodik odpovědný za produkt nebo správce; jinak je
to návrh, který oni schválí (na stránce článku nebo u testu).
"""

from __future__ import annotations

import re

from django.utils import timezone

from apps.catalog.models import MetricDef, Protocol

from .models import Justification

Kind = Justification.Kind
Status = Justification.Status
MAX_STATEMENT = 600
MAX_QUOTE = 1200
FROM_BASIS, FROM_RELIABILITY = "z", "s"         # id návrhu: z0 = zdůvodnění, s0 = spolehlivost
_SUBJECT = re.compile(r"^p(\d+)(?:-m(\d+))?$")


def may_decide(user, protocol) -> bool:
    """Zdůvodnění testu schvaluje správce nebo metodik produktu, ve kterém test je."""
    from apps.catalog import protocol_setup
    from apps.core import access

    return protocol_setup.can_edit(user) and access.test_allowed(user, protocol)


def may_propose(user) -> bool:
    """Zapisuje (na stránce článku) ten, kdo upravuje knihovnu článků."""
    from apps.core import access

    return access.can(user, "articles")


def who_decides(protocol, organization) -> str:
    """„Eva Metodická“, nebo „správce“ – kdo zdůvodnění testu schválí."""
    from apps.core import access

    codes = protocol.products.values_list("code", flat=True)
    names = access.Responsibility(organization).for_products(codes)
    return ", ".join(names) if names else "správce"


# --- čeho se zdůvodnění týká: test, nebo ukazatel testu ------------------------------------

def subjects() -> list[dict]:
    """
    Aktivní testy s ukazateli pro výběr „Čeho se týká“ (celý test, nebo jeden ukazatel).
    Test s jediným ukazatelem se nabízí jen jako test – ukazatel je tentýž.
    """
    out = []
    for protocol in (Protocol.objects.filter(is_active=True)
                     .prefetch_related("protocol_metrics__metric").order_by("name")):
        metrics = sorted({pm.metric for pm in protocol.protocol_metrics.all()},
                         key=lambda m: m.name)
        out.append({"protocol": protocol, "value": f"p{protocol.pk}", "single": len(metrics) == 1,
                    "measures": metrics,
                    "metrics": [{"metric": m, "value": f"p{protocol.pk}-m{m.pk}"}
                                for m in metrics] if len(metrics) > 1 else []})
    return out


def parse_subject(value: str) -> tuple[Protocol | None, MetricDef | None]:
    """„p3“ = celý test 3, „p3-m12“ = ukazatel 12 testu 3 (jen ukazatel, který test měří)."""
    found = _SUBJECT.match((value or "").strip())
    if not found:
        return None, None
    protocol = Protocol.objects.filter(pk=found.group(1), is_active=True).first()
    if protocol is None or found.group(2) is None:
        return protocol, None
    metric = MetricDef.objects.filter(pk=found.group(2),
                                      protocol_metrics__protocol=protocol).first()
    return (protocol, metric) if metric is not None else (None, None)


def _fold(text: str) -> str:
    from apps.catalog.norms import _fold as fold

    return fold(text)


def guess_subject(article, test: str, quantity: str, options: list[dict]) -> str:
    """Předvýběr: ukazatel podle názvu veličiny, test podle článku nebo podle názvu."""
    from apps.catalog.article_norms import guess_metric

    linked = {p.pk for p in article.protocols.all()}
    pool = {m.pk: m for o in options for m in o["measures"]}
    metric = guess_metric(article, quantity, list(pool.values())) if quantity else None
    if metric is not None:
        holders = [o for o in options if any(m.pk == metric.pk for m in o["measures"])]
        chosen = next((o for o in holders if o["protocol"].pk in linked), None) or (
            holders[0] if len(holders) == 1 else None)
        if chosen is not None:
            return chosen["value"] if chosen["single"] else f"p{chosen['protocol'].pk}-m{metric.pk}"
    wanted = _fold(test)

    def stems(text):                    # „dynamometr“ i „dynamometrie“ → „dynamo“
        return {word[:6] for word in text.split() if len(word) >= 5}

    def fits(option):                   # název testu, přístroj a produkt
        protocol = option["protocol"]
        names = [n for n in (_fold(protocol.name), _fold(protocol.device),
                             _fold(protocol.family_label)) if n]
        return any(n in wanted or wanted in n or stems(n) & stems(wanted) for n in names)

    by_name = [o for o in options if wanted and fits(o)]
    chosen = (next((o for o in by_name if o["protocol"].pk in linked), None)
              or (by_name[0] if len(by_name) == 1 else None))
    if chosen is None:
        mine = [o for o in options if o["protocol"].pk in linked]
        chosen = mine[0] if len(mine) == 1 else None
    return chosen["value"] if chosen is not None else ""


# --- návrhy z podkladů článku ----------------------------------------------------------------

def _plain(text: str) -> str:
    return " ".join(str(text or "").split())


def _cz(value) -> str:
    return f"{value:g}".replace(".", ",")


def candidates(article, options: list[dict] | None = None) -> list[dict]:
    """
    Co AI v článku našla jako zdůvodnění metodiky – předvyplněné návrhy: id, druh, věta
    česky, doslovná věta z článku, předvybraný test a u už uloženého odkaz na záznam.
    """
    basis = article.ai_podklady or {}
    options = subjects() if options is None else options
    saved = {(_plain(j.quote), j.kind): j for j in article.justifications.all()}
    out = []
    for index, item in enumerate(basis.get("zduvodneni") or []):
        if not isinstance(item, dict) or not item.get("citace") or item.get("druh") not in Kind.values:
            continue
        out.append({"id": f"{FROM_BASIS}{index}", "kind": item["druh"],
                    "statement": item.get("tvrzeni", ""), "quote": item["citace"],
                    "about": " – ".join(filter(None, [item.get("test"), item.get("velicina")])),
                    "subject": guess_subject(article, item.get("test", ""),
                                             item.get("velicina", ""), options)})
    # přesnost měření: čísla spolehlivosti se stejnou větou jako jedno zdůvodnění
    groups: dict[str, list] = {}
    for item in basis.get("spolehlivost") or []:
        if isinstance(item, dict) and item.get("citace"):
            groups.setdefault(_plain(item["citace"]), []).append(item)
    for index, (quote, items) in enumerate(groups.items()):
        first = items[0]
        stats = ", ".join(f"{i['statistika']} {_cz(i['hodnota'])}"
                          + (f" {i['jednotka']}" if i.get("jednotka") else "") for i in items)
        who = f" ({first['populace']})" if first.get("populace") else ""
        quantity = first.get("velicina") or ""
        out.append({"id": f"{FROM_RELIABILITY}{index}", "kind": Kind.PRECISION,
                    "statement": f"{quantity + ': ' if quantity else ''}{stats}{who}.",
                    "quote": quote, "about": quantity,
                    "subject": guess_subject(article, "", quantity, options)})
    for candidate in out:
        candidate["saved"] = saved.get((_plain(candidate["quote"]), candidate["kind"]))
        candidate["kind_label"] = Kind(candidate["kind"]).label
    return out


# --- uložení a rozhodnutí --------------------------------------------------------------------

def verify_quote(article, quote: str) -> bool:
    """Je doslovná věta v textu článku (hlavní zjištění, abstrakt nebo text PDF)?"""
    from apps.rules import ai

    quote = _plain(quote)
    if not quote:
        return False
    try:
        text, _ = ai.article_text(article, full=True)
    except ai.SuggestError:
        return False
    return ai._quote_in(quote, text)


def _name(user) -> str:
    """Celé jméno do záznamu (přenáší se s katalogem – přihlašovací jméno ne)."""
    return user.get_full_name() if user is not None else ""


def _decided(justification, user, status, reason="") -> None:
    justification.status = status
    justification.reason = _plain(reason)[:500]
    justification.decided_by = user
    justification.decided_by_name = _name(user)
    justification.decided_at = timezone.now()


def save(article, user, *, protocol, metric, kind, statement, quote, source, ai_model="",
         verified=None) -> tuple[Justification | None, list[str]]:
    """Nové zdůvodnění: platí hned, když ho ukládá ten, kdo o testu rozhoduje; jinak návrh."""
    errors = []
    if protocol is None:
        errors.append("Vyberte test, kterého se zdůvodnění týká.")
    if kind not in Kind.values:
        errors.append("Vyberte, na kterou otázku zdůvodnění odpovídá.")
    statement = _plain(statement)[:MAX_STATEMENT]
    if not statement:
        errors.append("Napište česky, co článek o testu dokládá.")
    if errors:
        return None, errors
    quote = _plain(quote)[:MAX_QUOTE]
    justification = Justification(
        article=article, protocol=protocol, metric=metric, kind=kind, statement=statement,
        quote=quote, source=source, ai_model=ai_model[:120], proposed_by_name=_name(user),
        quote_verified=verify_quote(article, quote) if verified is None else verified)
    if may_decide(user, protocol):
        _decided(justification, user, Status.APPROVED)
    justification.save()
    return justification, []


ACTIONS = {"schvalit": Status.APPROVED, "zamitnout": Status.REJECTED,
           "vyradit": Status.REJECTED, "vratit": Status.APPROVED}


def decide(justification, user, action: str, reason: str = "") -> str:
    """Schválit nebo zamítnout návrh, vyřadit platné, vrátit vyřazené – zpráva pro stránku."""
    _decided(justification, user, ACTIONS[action], reason)
    justification.save()
    return {"schvalit": "Zdůvodnění platí – je u testu v Metodice testování.",
            "zamitnout": "Návrh zdůvodnění je zamítnutý.",
            "vyradit": "Zdůvodnění je vyřazené – u testu už není.",
            "vratit": "Zdůvodnění zase platí."}[action]


def for_protocol(protocol) -> dict:
    """Stránka testu: platná zdůvodnění po otázkách, návrhy ke schválení a články k testu."""
    rows = list(protocol.justifications.select_related("article", "metric")
                .exclude(status=Status.REJECTED).order_by("kind", "-created_at"))
    approved = [r for r in rows if r.is_approved]
    return {
        "questions": [{"kind": value, "label": label,
                       "items": [r for r in approved if r.kind == value]}
                      for value, label in Kind.choices],
        "approved": approved,
        "proposals": [r for r in rows if r.is_proposed],
        # články knihovny navázané na test (Kdy se článek použije) – odkud zdůvodnění přidat
        "articles": list(protocol.articles.order_by("-year", "title")[:20]),
    }
