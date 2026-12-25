"""
Souvislosti mezi metodikami (rozhodnutí 12/2026).

Pravidlo laboratoře může spojit výsledky z různých produktů (spiroergometrie,
silová diagnostika…), dotazník, semafor připravenosti i **genotyp** z vydané genetické
zprávy. Když spojuje aspoň dvě metodiky, je to **souvislost**: ve zprávě z testování
má vlastní kapitolu „Souvislosti mezi metodikami“ (co se sešlo, co z toho plyne,
další krok, zdroje) místo řádku mezi nálezy.

- Hodnoty z různých dnů spojí časové okno pravidla (``Rule.window_days``).
- Pravidlo s genotypem dává nálezy, až tuto verzi schválí **garanti všech dotčených
  genetických oblastí** (``Rule.genetics_approvals``) – vedle běžného zapnutí metodikem.
  Texty pravidla s genotypem nesmí obsahovat nepřípustný výrok (genetika, ForbiddenStatement).
- Souvislost s genetikou uvidí jen čtenář, který smí genetiku (sportovec a lékař
  s platným souhlasem a vydanou genetickou zprávou); trenér jen souvislosti bez genetiky
  (apps.reports.souvislosti).
"""

from django.utils import timezone

from .engine import KINDS

GENETICS = "Genetika"
QUESTIONNAIRE = "Dotazník"
READINESS = "Semafor připravenosti"


class ApprovalError(Exception):
    """Schválení garantem nejde provést – důvod pro uživatele."""


def parts(condition) -> list[dict]:
    """Jednoduché podmínky (i ze složených all / any) v pořadí zápisu."""
    if not isinstance(condition, dict):
        return []
    for group in ("all", "any"):
        if group in condition and isinstance(condition[group], list):
            out = []
            for part in condition[group]:
                out.extend(parts(part))
            return out
    return [condition] if any(k in condition for k in KINDS) else []


def genotype_codes(condition) -> list[str]:
    """rsID variant, na které se podmínka odkazuje."""
    out = []
    for part in parts(condition):
        code = part.get("genotype")
        if isinstance(code, str) and code and code not in out:
            out.append(code)
    return out


def uses_genetics(condition) -> bool:
    return bool(genotype_codes(condition))


def methodologies(condition, *, cache: dict | None = None) -> list[str]:
    """
    Metodiky, které podmínka spojuje: produkt u ukazatelů (Spiroergometrie, Silová
    diagnostika…), Dotazník, Semafor připravenosti, Genetika. „Asymetrie všech ukazatelů“
    metodiku neurčuje. ``cache`` = sdílená paměť pro víc pravidel (kód ukazatele → metodika).
    """
    from apps.catalog.models import MetricDef, TestKind

    cache = cache if cache is not None else {}
    labels = []
    for part in parts(condition):
        kind = next(k for k in KINDS if k in part)
        if kind == "genotype":
            label = GENETICS
        elif kind == "answer":
            label = QUESTIONNAIRE
        elif kind == "readiness":
            label = READINESS
        else:
            code = part.get(kind)
            if not isinstance(code, str) or code == "*":
                continue
            if code not in cache:
                if "_druhy" not in cache:
                    cache["_druhy"] = dict(TestKind.objects.values_list("code", "name"))
                family = (MetricDef.objects.filter(code=code).values_list("family", flat=True)
                          .first())
                cache[code] = cache["_druhy"].get(family, family or "")
            label = cache[code]
        if label and label not in labels:
            labels.append(label)
    return labels


def is_cross(condition, *, cache: dict | None = None) -> bool:
    """Spojuje podmínka aspoň dvě metodiky (nebo měření s genotypem)?"""
    return len(methodologies(condition, cache=cache)) >= 2


# ---------------------------------------------------------------------------
# Schválení garanty genetických oblastí
# ---------------------------------------------------------------------------

def _variants(rule):
    from apps.genetics.models import GeneVariant

    codes = genotype_codes(rule.condition)
    if not codes:
        return []
    found = (GeneVariant.objects.filter(rsid__in=codes).select_related("domain")
             .order_by("domain__order", "gene"))
    if rule.organization_id:
        own = found.filter(organization_id=rule.organization_id)
        found = own if own.exists() else found
    return list(found)


def domains_for(rule) -> list:
    """Genetické oblasti, jejichž varianty pravidlo čte (jejich garanti ho schvalují)."""
    out = []
    for variant in _variants(rule):
        if variant.domain not in out:
            out.append(variant.domain)
    return out


def missing_approvals(rule) -> list:
    """Dotčené oblasti, jejichž garant tuto verzi pravidla ještě neschválil."""
    if not uses_genetics(rule.condition):
        return []
    approved = {a.get("oblast") for a in (rule.genetics_approvals or [])}
    domains = domains_for(rule)
    if not domains:                       # varianta v panelu není – pravidlo se nepoužije
        return [None]
    return [d for d in domains if d.code not in approved]


def genetics_ready(rule) -> bool:
    """Smí pravidlo dávat nálezy z hlediska genetiky (bez genotypu vždy)?"""
    return not missing_approvals(rule)


def forbidden_problems(rule) -> list[str]:
    """
    Nepřípustné výroky v textech pravidla s genotypem – stejná kontrola jako u genetické
    zprávy (globální a ze schválených karet) a navíc výroky karet dotčených variant.
    """
    from apps.genetics.report import forbidden_hits
    from apps.genetics.services import forbidden_in

    if not uses_genetics(rule.condition):
        return []
    texts = (rule.finding_template or "", rule.recommendation_template or "")
    hits = list(forbidden_hits(*texts))
    for card in [v.current_card() for v in _variants(rule)]:
        for text in texts:
            for hit in forbidden_in(card, text):
                if hit not in hits:
                    hits.append(hit)
    return hits


def can_approve(rule, user) -> list:
    """Dotčené oblasti, za které uživatel jako garant může tuto verzi schválit."""
    return [d for d in missing_approvals(rule)
            if d is not None and d.guarantors.filter(pk=user.pk).exists()]


def approve(rule, user) -> list:
    """
    Garant schválí tuto verzi pravidla za své dotčené oblasti. Nová verze pravidla
    schválení nemá (versions.change). Vrací oblasti, za které schválil.
    """
    if not uses_genetics(rule.condition):
        raise ApprovalError("Pravidlo genotyp nečte – schválení garantem nepotřebuje.")
    if not rule.is_current:
        raise ApprovalError("Tohle je starší verze pravidla – schvaluje se aktuální.")
    mine = can_approve(rule, user)
    if not mine:
        raise ApprovalError("Schválit může jen garant dotčené genetické oblasti, která ještě "
                            "schválení nemá (Genetika → Další nastavení → Kdo za co odpovídá).")
    if problems := forbidden_problems(rule):
        raise ApprovalError("Text pravidla obsahuje nepřípustný výrok: „"
                            + "“, „".join(problems) + "“. Upravte ho a pak schvalte.")
    now = timezone.now().isoformat(timespec="minutes")
    name = user.get_full_name() or user.get_username()
    rule.genetics_approvals = [*(rule.genetics_approvals or []), *(
        {"oblast": d.code, "nazev_oblasti": d.name, "kdo": user.pk, "jmeno": name, "kdy": now}
        for d in mine)]
    rule.save(update_fields=["genetics_approvals", "updated_at"])
    return mine


def is_own(approval: dict, user) -> bool:
    """
    Schválení tohoto uživatele. Přenesené s katalogem nese jen jméno (účty se mezi
    instalacemi liší) – pak podle jména, a jen když je uživatel garantem té oblasti.
    """
    if approval.get("kdo") is not None:
        return approval.get("kdo") == user.pk
    from apps.genetics.models import Domain

    name = user.get_full_name() or user.get_username()
    return (approval.get("jmeno") == name
            and Domain.objects.filter(code=approval.get("oblast"), guarantors=user).exists())


def own_approvals(rule, user) -> list[dict]:
    return [a for a in (rule.genetics_approvals or []) if is_own(a, user)]


def withdraw_approval(rule, user) -> int:
    """Garant vezme své schválení zpět (třeba po nové literatuře). Vrací počet zrušených."""
    before = list(rule.genetics_approvals or [])
    rule.genetics_approvals = [a for a in before if not is_own(a, user)]
    removed = len(before) - len(rule.genetics_approvals)
    if removed:
        rule.save(update_fields=["genetics_approvals", "updated_at"])
    return removed
