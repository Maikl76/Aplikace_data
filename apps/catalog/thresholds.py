"""
MDC a SWC pro skupiny sportovců (ChangeThreshold).

Výběr: pro sportovce platí nejkonkrétnější platná hodnota, která na něj sedí
(sport či zaměření, pohlaví, věk v den měření, úroveň, strana, test) – stejně
jako u norem (apps.analytics.services.find_norm). Když žádná nesedí, platí
obecná hodnota ukazatele (MetricDef.mdc/swc).

Rozhodování: pro jednu skupinu je platná vždy jen jedna hodnota. Návrh
(od kolegy, z normy, od AI z literatury) začne platit, až ho přijme metodik
odpovědný za druh testu ukazatele, nebo správce. Nahrazená hodnota zůstane
v historii; nahrazení a vyřazení platné hodnoty chce odůvodnění. Obecná
hodnota se zrcadlí do MetricDef, kterou čte zbytek aplikace bez kontextu
sportovce (přehledy, kontrola nastavení, starší soubory katalogu).
"""

from collections import defaultdict
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from apps.measurements.models import Side

from .models import ChangeThreshold, MetricDef

Kind = ChangeThreshold.Kind
Status = ChangeThreshold.Status
Source = ChangeThreshold.SourceKind


class ThresholdError(Exception):
    """Rozhodnutí nejde provést – uživatel se má dozvědět proč."""


@dataclass(frozen=True)
class Threshold:
    """Hodnota MDC nebo SWC, která pro sportovce platí, a odkud je."""

    kind: str
    value: float
    scope: str                  # „florbal · ženy · 15–19 let“ / „obecná – všichni“
    source: str                 # krátký popis zdroje
    record_id: int | None = None
    typical_error: float | None = None
    level: int | None = None

    @property
    def is_general(self) -> bool:
        return self.scope == GENERAL_SCOPE

    @property
    def label(self) -> str:
        """Do zprávy a na kartu: pro koho hodnota platí, když není obecná."""
        return "" if self.is_general else self.scope


GENERAL_SCOPE = "obecná – všichni"


def general(metric, kind: str) -> Threshold | None:
    """Obecná hodnota ukazatele (MetricDef) – platí, když žádná skupina nesedí."""
    if kind == Kind.MDC:
        if metric.mdc is None:
            return None
        return Threshold(Kind.MDC, metric.mdc, GENERAL_SCOPE, metric.mdc_source or "",
                         typical_error=metric.typical_error)
    if metric.swc is None:
        return None
    return Threshold(Kind.SWC, metric.swc, GENERAL_SCOPE, "")


def _as_threshold(record) -> Threshold:
    return Threshold(record.kind, record.value, record.scope_label, record.source_label,
                     record_id=record.pk, typical_error=record.typical_error,
                     level=record.mdc_level)


def matches(record, subject, *, age=None, side: str = "", protocol=None) -> bool:
    """Sedí hodnota skupiny na sportovce a měření? Prázdné kritérium sedí vždy."""
    if record.sport_id and record.sport_id != subject.sport_id:
        return False
    if record.sex and record.sex != subject.sex:
        return False
    if record.level and record.level != subject.level:
        return False
    if record.age_min or record.age_max:
        if age is None:
            return False
        if record.age_min and age < record.age_min:
            return False
        if record.age_max and age > record.age_max:
            return False
    if record.side and record.side != (side or Side.BILATERAL):
        return False
    if record.protocol_id:
        if isinstance(protocol, str):
            return record.protocol.code == protocol
        protocol_id = getattr(protocol, "pk", protocol)
        return protocol_id is not None and record.protocol_id == protocol_id
    return True


class ThresholdIndex:
    """
    Platné hodnoty skupin načtené jedním dotazem pro celou zprávu, kartu nebo
    vyhodnocení pravidel – dál se jen vybírá v paměti (jako NormIndex).
    """

    def __init__(self, metric_ids=None):
        qs = (ChangeThreshold.objects.filter(status=Status.ACTIVE)
              .select_related("sport", "protocol"))
        if metric_ids is not None:
            qs = qs.filter(metric_id__in=list(metric_ids))
        self._by: dict[tuple, list] = defaultdict(list)
        for record in qs:
            if not record.is_general:
                self._by[(record.metric_id, record.kind)].append(record)

    def pick(self, metric, kind: str, subject=None, *, side: str = "", protocol=None,
             day=None) -> Threshold | None:
        records = self._by.get((metric.pk, kind), [])
        if subject is not None and records:
            age = subject.age_on(day)
            fitting = [r for r in records
                       if matches(r, subject, age=age, side=side, protocol=protocol)]
            if fitting:
                return _as_threshold(max(fitting, key=lambda r: (r.specificity, r.pk)))
        return general(metric, kind)

    def mdc(self, metric, subject=None, **kwargs) -> Threshold | None:
        return self.pick(metric, Kind.MDC, subject, **kwargs)

    def swc(self, metric, subject=None, **kwargs) -> Threshold | None:
        return self.pick(metric, Kind.SWC, subject, **kwargs)

    def mdc_value(self, metric, subject=None, **kwargs) -> float | None:
        found = self.mdc(metric, subject, **kwargs)
        return found.value if found else None


def mdc_for(metric, subject=None, *, index=None, **kwargs) -> Threshold | None:
    """MDC pro sportovce bez připraveného indexu (jeden dotaz na ukazatel)."""
    index = index or ThresholdIndex(metric_ids=[metric.pk])
    return index.mdc(metric, subject, **kwargs)


def value(threshold: Threshold | None) -> float | None:
    return threshold.value if threshold is not None else None


UNSET = object()


def swc_value(swc) -> float | None:
    """SWC pro výpočet: Threshold nebo číslo; None = SWC se neposuzuje."""
    if isinstance(swc, Threshold):
        return swc.value
    return swc if isinstance(swc, (int, float)) and swc > 0 else None


def resolve(metric, mdc=UNSET) -> float | None:
    """
    MDC pro výpočet: hodnota pro sportovce, když ji volající zná (číslo nebo
    Threshold; None = žádná), jinak obecná hodnota ukazatele.
    """
    if mdc is UNSET:
        return metric.mdc
    if isinstance(mdc, Threshold):
        return mdc.value
    return mdc


def has_any(metric, kind: str = Kind.MDC) -> bool:
    """Má ukazatel obecnou hodnotu, nebo aspoň pro jednu skupinu?"""
    if general(metric, kind) is not None:
        return True
    return ChangeThreshold.objects.filter(metric=metric, kind=kind,
                                          status=Status.ACTIVE).exists()


# --- kdo rozhoduje ---------------------------------------------------------------------------

def may_decide(user, metric, sport=None) -> bool:
    """
    Kdo přijme, nahradí a vyřadí hodnotu – vždy ten, kdo za danou oblast odpovídá:

    - hodnotu pro sport či zaměření metodik toho sportu (sport v rozsahu účtu
      a nastavení sportů) – stejně jako normy toho sportu;
    - obecnou hodnotu (pro všechny sporty) správce, nebo metodik se všemi
      sporty odpovědný za druh testu ukazatele – mění výstupy všech sportů.
    """
    from apps.core import access

    from . import protocol_setup

    if access.manage(user):
        return True
    sport_id = getattr(sport, "pk", sport)
    if sport_id is not None:
        return protocol_setup.can_edit_sports(user) and access.sport_allowed(user, sport_id)
    return (protocol_setup.can_edit(user) and access.family_allowed(user, metric.family)
            and access.sport_allowed(user, None))


def may_propose(user) -> bool:
    """Navrhnout hodnotu (druhý názor s vlastním zdrojem) smí každý s nastavením testů nebo sportů."""
    from . import protocol_setup

    return protocol_setup.can_edit(user) or protocol_setup.can_edit_sports(user)


def user_sports(user):
    """Sporty a zaměření, pro které účet pracuje (rozsah účtu; správce a účet bez omezení všechny)."""
    from apps.subjects.models import Sport

    return Sport.objects.for_user(user).order_by("kind", "name")


def restricted_to_sports(user) -> bool:
    """Účet s výběrem sportů – pracuje jen pro ně, obecnou hodnotu nemění."""
    from apps.core import access

    return not access.sport_allowed(user, None)


def _person(user) -> str:
    """Celé jméno do záznamu (přenáší se s katalogem – přihlašovací jméno ne)."""
    return user.get_full_name() if user is not None else ""


# --- zápis ---------------------------------------------------------------------------------------

def active_for_scope(metric, kind: str, scope_key: tuple, *, exclude=None):
    """Platná hodnota téže skupiny (nebo None)."""
    for record in ChangeThreshold.objects.filter(metric=metric, kind=kind, status=Status.ACTIVE):
        if record.scope_key == scope_key and record.pk != getattr(exclude, "pk", exclude):
            return record
    return None


def _mirror(metric, kind: str, record) -> None:
    """Obecná hodnota do MetricDef (record None = obecná hodnota vyřazena)."""
    if kind == Kind.MDC:
        metric.mdc = record.value if record else None
        metric.typical_error = record.typical_error if record else None
        metric.mdc_source = record.source_label[:300] if record else ""
        fields = ["mdc", "typical_error", "mdc_source", "updated_at"]
    else:
        metric.swc = record.value if record else None
        fields = ["swc", "updated_at"]
    metric.save(update_fields=fields)


def _snapshot_general(metric, kind: str):
    """
    Obecná hodnota bez záznamu (zadaná dřív administrací, ukázkovými daty nebo
    starším souborem katalogu) – aby se při nahrazení neztratila z historie.
    """
    current = general(metric, kind)
    if current is None:
        return None
    record = active_for_scope(metric, kind, (None,) * len(ChangeThreshold.SCOPE_FIELDS))
    if record is not None and record.value == current.value:
        return record
    if record is not None:           # záznam neodpovídá ukazateli – změněno mimo aplikaci
        record.status = Status.REPLACED
        record.save(update_fields=["status", "updated_at"])
    return ChangeThreshold.objects.create(
        metric=metric, organization=metric.organization, kind=kind, value=current.value,
        typical_error=current.typical_error, source_kind=Source.EARLIER,
        citation=current.source[:500], status=Status.ACTIVE,
        detail="Obecná hodnota zadaná dřív mimo tuto stránku.")


@transaction.atomic
def activate(record, *, user=None, reason: str = "") -> ChangeThreshold:
    """
    Hodnota začne platit pro svou skupinu. Dosavadní platná hodnota téže
    skupiny se nahradí – to chce odůvodnění (s výjimkou stejné hodnoty).
    """
    metric = record.metric
    reason = (reason or "").strip()
    if record.is_general:
        _snapshot_general(metric, record.kind)
    current = active_for_scope(metric, record.kind, record.scope_key, exclude=record)
    if current is not None and not reason:
        raise ThresholdError(f"Pro skupinu „{record.scope_label}“ už platí "
                             f"{record.get_kind_display()} {current.value:g} – napište, proč ji "
                             "nahrazujete.")
    now = timezone.now()
    record.status = Status.ACTIVE
    record.reason = reason
    record.decided_by = user
    record.decided_by_name = _person(user)
    record.decided_at = now
    if not record.organization_id and metric.organization_id:
        record.organization = metric.organization
    record.save()
    if current is not None:
        current.status = Status.REPLACED
        current.replaced_by = record
        current.save(update_fields=["status", "replaced_by", "updated_at"])
    if record.is_general:
        _mirror(metric, record.kind, record)
    return record


@transaction.atomic
def retire(record, *, user=None, reason: str = "") -> ChangeThreshold:
    """Platná hodnota přestane platit (bez náhrady) – vždy s odůvodněním."""
    reason = (reason or "").strip()
    if record.status != Status.ACTIVE:
        raise ThresholdError("Vyřadit jde jen platnou hodnotu.")
    if not reason:
        raise ThresholdError("Napište, proč hodnotu vyřazujete.")
    record.status = Status.RETIRED
    record.reason = reason
    record.decided_by = user
    record.decided_by_name = _person(user)
    record.decided_at = timezone.now()
    record.save()
    if record.is_general:
        _mirror(record.metric, record.kind, None)
    return record


def reject(record, *, user=None, reason: str = "") -> ChangeThreshold:
    """Návrh se nepoužije; zůstane v historii (i s důvodem, je-li uveden)."""
    if record.status != Status.PROPOSED:
        raise ThresholdError("Odmítnout jde jen návrh.")
    record.status = Status.REJECTED
    record.reason = (reason or "").strip()
    record.decided_by = user
    record.decided_by_name = _person(user)
    record.decided_at = timezone.now()
    record.save()
    return record


def propose(metric, kind: str, *, user=None, **fields) -> ChangeThreshold:
    """Nový návrh (nepoužívá se, dokud ho odpovědný metodik nepřijme)."""
    return ChangeThreshold.objects.create(
        metric=metric, organization=metric.organization, kind=kind,
        status=Status.PROPOSED, proposed_by=user, proposed_by_name=_person(user), **fields)


def set_value(metric: MetricDef, kind: str, value: float, *, user=None, reason: str = "",
              **fields) -> ChangeThreshold:
    """
    Hodnotu rovnou zapsat jako platnou (odhad z vlastních dat, vlastní studie,
    ukázková data, PRODEF). Stejná hodnota téže skupiny se nezdvojí.
    """
    record = ChangeThreshold(metric=metric, kind=kind, value=value, **fields)
    current = active_for_scope(metric, kind, record.scope_key)
    if current is None and record.is_general and general(metric, kind) is not None:
        current = _snapshot_general(metric, kind)
    if current is not None and current.value == value and \
            current.source_kind == record.source_kind:
        return current
    record.proposed_by = user
    record.proposed_by_name = _person(user)
    return activate(record, user=user, reason=reason or (
        "nová hodnota z " + record.get_source_kind_display() if current else ""))
