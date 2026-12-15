"""
Verze a stavy pravidel – stejně jako u MDC a norem.

- Každá verze pravidla je vlastní záznam se stejným kódem. Změna podmínky,
  textů, závažnosti, kontraindikace nebo sportu (SUBSTANTIVE_FIELDS) založí
  novou verzi; dosavadní zůstane jako „nahrazené“ i s nálezy, které vytvořila,
  a s odkazem na verzi, která ji nahradila. Proč se změnilo, kdo a kdy, je
  u nové verze (u platného pravidla je odůvodnění povinné – mění zprávy).
- Název, zdroje (články) a poznámky ke zdrojům se mění u aktuální verze bez
  nové verze – nemění, co pravidlo ve zprávě tvrdí.
- Stav aktuální verze: „návrh“ (vypnuté, čeká na ověření prahu), „platné“
  (dává nálezy), „vyřazené“ (vypnuté po provozu), „odmítnuté“ (návrh, který
  se nepoužije – zůstává v historii). Zapnutí, vyřazení a odmítnutí je
  rozhodnutí s datem, jménem a odůvodněním (u vyřazení povinné).
- Návrh od AI (apps.rules.ai) nese podklady v ``Rule.ai``; když ho metodik
  upraví, podklady přejdou do nové verze (s příznakem „upraveno“), aby návrh
  zůstal ve frontě Návrhy AI, dokud ho někdo neschválí nebo neodmítne.
- Smazat jde jen pravidlo, jehož žádná verze nedala nález – jinak vyřadit.
"""

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from .models import SUBSTANTIVE_FIELDS, Finding, Rule, RuleArticle

Status = Rule.Status


class VersionError(Exception):
    """Úpravu nebo rozhodnutí nejde provést – důvod pro uživatele."""


def person(user) -> str:
    """Celé jméno do záznamu (přenáší se s katalogem – přihlašovací jméno ne)."""
    return user.get_full_name() if user is not None else ""


def versions(rule):
    """Všechny verze pravidla (stejné pracoviště a kód), od nejnovější."""
    return (Rule.objects.filter(organization_id=rule.organization_id, code=rule.code)
            .select_related("replaced_by").order_by("-version"))


def current(rule) -> Rule:
    """Aktuální verze pravidla (ze starší verze po řetězu nahrazení)."""
    seen = set()
    while rule.status == Status.REPLACED and rule.replaced_by_id and rule.pk not in seen:
        seen.add(rule.pk)
        rule = rule.replaced_by
    return rule


def has_findings(rule) -> bool:
    """Dala některá verze pravidla nález? (z vnějšího vchodu to nejde zjistit – bere se, že ano)"""
    from apps.core import entrance

    return entrance.in_use(lambda: Finding.objects.filter(
        rule__organization_id=rule.organization_id, rule__code=rule.code).exists())


def substantive_change(rule, values: dict) -> bool:
    return any(field in values and getattr(rule, field) != values[field]
               for field in SUBSTANTIVE_FIELDS)


def create(organization, values: dict, *, user=None, activate: bool = False,
           reason: str = "") -> Rule:
    """První verze pravidla: návrh (vypnuté), nebo rovnou platné."""
    now = timezone.now()
    rule = Rule(organization=organization, version=1, reason=(reason or "").strip(),
                status=Status.ACTIVE if activate else Status.PROPOSED,
                proposed_by=user, proposed_by_name=person(user), **values)
    if activate:
        rule.decided_by, rule.decided_by_name, rule.decided_at = user, person(user), now
    rule.save()
    return rule


@transaction.atomic
def change(rule, values: dict, *, user=None, reason: str = "") -> tuple[Rule, bool, dict]:
    """
    Uloží úpravu pravidla. Podstatná změna = nová verze (dosavadní nahrazená).

    Vrací (aktuální verze, vznikla nová verze?, {pk původní vazby na článek:
    vazba u aktuální verze}) – vazby na články se do nové verze zkopírují.
    """
    if rule.status == Status.REPLACED:
        raise VersionError("Tohle je starší verze pravidla – upravte aktuální.")
    reason = (reason or "").strip()
    links = {link.pk: link for link in rule.rule_articles.all()}
    if not substantive_change(rule, values):
        for field, value in values.items():
            setattr(rule, field, value)
        rule.save()
        return rule, False, links
    if rule.status == Status.ACTIVE and not reason:
        raise VersionError("Pravidlo platí a dává nálezy do zpráv – napište, proč ho měníte. "
                           "Odůvodnění se uloží do historie verzí.")
    now = timezone.now()
    new = Rule(organization=rule.organization, code=rule.code, name=rule.name,
               version=_next_version(rule), status=rule.status, reason=reason,
               proposed_by=user, proposed_by_name=person(user))
    for field in ("condition", "contraindication", "severity", "finding_template",
                  "recommendation_template", "applies_to_sport", "name", "window_days",
                  "experience"):
        setattr(new, field, values.get(field, getattr(rule, field)))
    # schválení garanty genetiky platí jen pro verzi, kterou garant viděl – nová verze ho nemá
    if rule.ai and rule.status == Status.PROPOSED:   # upravený návrh AI zůstává ve frontě
        new.ai = {**rule.ai, "upraveno": True}
    if rule.status == Status.ACTIVE:          # platí dál – rozhodl ten, kdo změnu udělal
        new.decided_by, new.decided_by_name, new.decided_at = user, person(user), now
    elif rule.status == Status.RETIRED:       # vypnuté zůstává vypnuté, se stejným důvodem
        new.decided_by, new.decided_by_name = rule.decided_by, rule.decided_by_name
        new.decided_at, new.decision_reason = rule.decided_at, rule.decision_reason
    new.save()
    mapping = {}
    for pk, link in links.items():
        mapping[pk] = RuleArticle.objects.create(rule=new, article=link.article,
                                                 relevance_note=link.relevance_note)
    rule.status = Status.REPLACED
    rule.replaced_by = new
    rule.save(update_fields=["status", "replaced_by", "updated_at"])
    return new, True, mapping


def _next_version(rule) -> int:
    top = (Rule.objects.filter(organization_id=rule.organization_id, code=rule.code)
           .aggregate(top=Max("version"))["top"])
    return (top or 0) + 1


def activate(rule, *, user=None, reason: str = "") -> Rule:
    """Vypnuté pravidlo (návrh, vyřazené) začne dávat nálezy."""
    if rule.status not in (Status.PROPOSED, Status.RETIRED):
        raise VersionError("Zapnout jde jen vypnuté pravidlo (návrh nebo vyřazené).")
    rule.status = Status.ACTIVE
    _decide(rule, user, reason)
    return rule


def retire(rule, *, user=None, reason: str = "") -> Rule:
    """Platné pravidlo přestane dávat nálezy – vždy s odůvodněním."""
    if rule.status != Status.ACTIVE:
        raise VersionError("Vyřadit jde jen platné pravidlo.")
    if not (reason or "").strip():
        raise VersionError("Napište, proč pravidlo vyřazujete – uloží se do historie.")
    rule.status = Status.RETIRED
    _decide(rule, user, reason)
    return rule


def reject(rule, *, user=None, reason: str = "") -> Rule:
    """Návrh se nepoužije; zůstane v historii (i s důvodem, je-li uveden)."""
    if rule.status != Status.PROPOSED:
        raise VersionError("Odmítnout jde jen návrh.")
    rule.status = Status.REJECTED
    _decide(rule, user, reason)
    return rule


def _decide(rule, user, reason):
    rule.decided_by, rule.decided_by_name = user, person(user)
    rule.decided_at = timezone.now()
    rule.decision_reason = (reason or "").strip()
    rule.save(update_fields=["status", "decided_by", "decided_by_name", "decided_at",
                             "decision_reason", "updated_at"])


@transaction.atomic
def delete(rule) -> int:
    """Smaže pravidlo se všemi verzemi – jen když žádná nedala nález."""
    if has_findings(rule):
        raise VersionError("Pravidlo má nálezy ve zprávách, proto nejde smazat. Vyřaďte ho – "
                           "nálezy i historie zůstanou dohledatelné.")
    all_versions = list(versions(rule))
    Rule.objects.filter(pk__in=[r.pk for r in all_versions]).update(replaced_by=None)
    for version in all_versions:
        version.delete()
    return len(all_versions)


def one_current(organization_id, code) -> None:
    """
    Po načtení katalogu: aktuální smí být jen nejnovější verze kódu – starší,
    které by zůstaly nenahrazené (souběžná úprava na dvou počítačích), se nahradí
    nejbližší novější verzí.
    """
    rows = list(Rule.objects.filter(organization_id=organization_id, code=code)
                .order_by("version"))
    for older, newer in zip(rows, rows[1:], strict=False):
        if older.status != Status.REPLACED or older.replaced_by_id is None:
            older.status, older.replaced_by = Status.REPLACED, newer
            older.save(update_fields=["status", "replaced_by", "updated_at"])
