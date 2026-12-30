"""
Import: soubor → přečtení (staging) → otázky → uložení.

Soubor se nejdřív jen přečte. Koho v něm aplikace poznala, rozhoduje matching.py, na co se
zeptat, review.py; když je všechno jasné, uloží se hned (review.process). Uložení si zapíše,
co založilo, aby šel import vrátit zpět (undo.py).

Zdrojový soubor se archivuje a pozná podle otisku obsahu. Tentýž soubor podruhé nic nezdvojí:
doplní jen to, co v aplikaci ještě není. Dva exporty téhož měření se můžou lišit v bajtech
(Excel si nese čas vytvoření), stejné testy proto hlídá ještě identifikace testu ze zdroje.
"""

import hashlib
import io
import logging
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from itertools import groupby

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Count, Exists, F, OuterRef
from django.utils import timezone

from apps.catalog.models import MetricDef, Protocol
from apps.core.sqlite import chunks
from apps.measurements import unusual
from apps.measurements.models import (
    Measurement,
    ProtocolRun,
    RawFile,
    TestSession,
    Trial,
)
from apps.subjects.models import Subject, SubjectExternalId, SubjectIdentity

from . import matching
from .adapters import ParsedRow, detect_adapter, get_adapter, registry
from .models import ImportBatch, StagedMeasurement
from .undo import Journal

logger = logging.getLogger(__name__)

SKIP = matching.SKIP   # odpověď „vynechat“: tuhle osobu ze souboru neukládat


class ImportError_(Exception):
    """Import se nepovedl způsobem, který má uživatel vidět."""


class NothingNew(ImportError_):
    """Soubor už v aplikaci je a nic nového nepřináší. ``batch`` = kde je uložený."""

    def __init__(self, message: str, batch=None):
        super().__init__(message)
        self.batch = batch


def _hash_content(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _next_subject_code(organization) -> str:
    existing = (
        Subject.objects.filter(organization=organization, code__startswith="FTVS-")
        .values_list("code", flat=True)
    )
    numbers = [int(c.rsplit("-", 1)[1]) for c in existing if c.rsplit("-", 1)[1].isdigit()]
    return f"FTVS-{max(numbers, default=0) + 1:04d}"


# --- načtení souboru --------------------------------------------------------------------

@transaction.atomic
def stage_file(*, uploaded_file, user, organization, adapter_code="auto",
               protocol=None, device="", target=None) -> ImportBatch:
    """
    Přečte soubor a připraví ho k uložení. ``target`` = odkud se nahrávalo (test, testovací den,
    skupina). Soubor z přístroje, který aplikace nezná, se neodmítne: počká (stav UNKNOWN), až ho
    metodik jednou vysvětlí.
    """
    data = uploaded_file.read()
    content_hash = _hash_content(data)
    existing = RawFile.objects.filter(content_hash=content_hash).first()
    if existing is not None:
        batches = existing.import_batches.filter(organization=organization)
        if waiting := batches.filter(status__in=ImportBatch.WAITING).first():
            return _still_waiting(waiting, data, user=user, target=target)
        if existing.import_batches.filter(status=ImportBatch.Status.COMMITTED).exists():
            return load_again(existing, user=user, organization=organization, target=target)
        _forget(existing)

    if adapter_code in ("", "auto"):
        adapter_code = detect_adapter(io.BytesIO(data), organization)
        if adapter_code is None:
            columns = _columns_or_error(uploaded_file.name, data)
    try:
        adapter = get_adapter(adapter_code) if adapter_code else None
    except KeyError as exc:                   # přístroj mezitím někdo smazal
        raise ImportError_("Vybraný přístroj v aplikaci není – nechte ho poznat podle "
                           "souboru.") from exc
    raw_file = RawFile.objects.create(
        file=ContentFile(data, name=uploaded_file.name),
        original_name=uploaded_file.name,
        content_hash=content_hash,
        device=device or (adapter.device if adapter else ""),
        format=uploaded_file.name.rsplit(".", 1)[-1].lower()[:40],
        size_bytes=len(data),
    )
    batch = ImportBatch.objects.create(
        organization=organization, raw_file=raw_file, adapter=adapter_code or "",
        protocol=protocol, uploaded_by=user, summary={"cil": target} if target else {},
    )
    if adapter is None:
        return _wait_for_device(batch, columns)
    return _parse_into(batch, adapter, data, user=user)


def _still_waiting(batch, data: bytes, *, user, target) -> ImportBatch:
    """Tentýž soubor podruhé, než na první někdo odpověděl: pokračuje se v tom prvním."""
    if not ImportBatch.objects.for_user(user).filter(pk=batch.pk).exists():
        raise ImportError_(f"Soubor „{batch.raw_file.original_name}“ už nahrál někdo jiný a čeká "
                           "na jeho odpověď.")
    summary = {k: v for k, v in (batch.summary or {}).items() if k != "cil"}
    batch.summary = {**summary, "cil": target} if target else summary   # odkud se nahrálo teď
    batch.save(update_fields=["summary"])
    if batch.status == ImportBatch.Status.PARSED:
        return recognize(batch, user)
    if code := batch.adapter or detect_adapter(io.BytesIO(data), batch.organization):
        return read_again(batch, user=user, adapter_code=code)     # přístroj mezitím někdo přidal
    return batch


def _wait_for_device(batch, columns: list[str]) -> ImportBatch:
    """Přístroj, ze kterého soubor je, aplikace nezná: soubor počká, až ho metodik vysvětlí."""
    batch.adapter, batch.status = "", ImportBatch.Status.UNKNOWN
    batch.summary = {**_kept(batch, "cil", "predano"), "sloupcu": len(columns)}
    batch.save(update_fields=["adapter", "status", "summary"])
    return batch


def _kept(batch, *keys) -> dict:
    """Co ze souhrnu přežije nové čtení souboru: odkud se nahrálo a komu je předaný."""
    return {key: (batch.summary or {})[key] for key in keys if key in (batch.summary or {})}


def _columns_or_error(name: str, data: bytes) -> list[str]:
    """Sloupce neznámé tabulky; soubor, který tabulkou s výsledky není, odmítne."""
    from .device_setup import is_number, read_sample

    try:
        sample = read_sample(io.BytesIO(data))
    except Exception as exc:              # poškozený nebo úplně jiný soubor
        reason = str(exc) if isinstance(exc, ValueError) else ""
        raise ImportError_(f"V souboru „{name}“ není tabulka s výsledky. "
                           + (reason or "Vyberte soubor z přístroje (Excel nebo CSV).")) from exc
    if not any(is_number(cell) for row in sample.rows for cell in row):
        raise ImportError_(f"V souboru „{name}“ nejsou žádné naměřené hodnoty. Vyberte soubor "
                           "z přístroje (Excel nebo CSV).")
    return [c for c in sample.header if c]


def load_again(raw_file, *, user, organization, target=None) -> ImportBatch:
    """Soubor, který už je uložený: přidá jen to, co v aplikaci ještě není."""
    batch = restage(raw_file, user=user, organization=organization, target=target)
    nothing = batch.status == ImportBatch.Status.PARSED and nothing_new(batch)
    saved = _move_note(batch, stays=nothing)
    if nothing:
        batch.purge_staging()
        batch.delete()
        when = timezone.localtime(saved.saved_at)
        raise NothingNew(f"Soubor „{raw_file.original_name}“ už je uložený od "
                         f"{when.day}. {when.month}. {when.year} {when:%H:%M} a nic nového v něm "
                         "není.", saved)
    return batch


def _move_note(batch, *, stays: bool) -> ImportBatch:
    """
    Poznámka „tenhle test aplikace nezná“ patří k poslednímu načtení souboru. ``stays`` = nic
    nového v něm není, zůstane u posledního uloženého importu (ten vrací), jen podle dneška.
    """
    summary = batch.summary or {}
    saved = list(batch.raw_file.import_batches.filter(status=ImportBatch.Status.COMMITTED)
                 .order_by("-pk"))
    given = next((s.summary["predano"] for s in saved if (s.summary or {}).get("predano")), None)
    for i, old in enumerate(saved):
        clean = {k: v for k, v in (old.summary or {}).items()
                 if k not in ("nezname_testy", "predano")}
        if stays and i == 0 and summary.get("nezname_testy"):
            clean["nezname_testy"] = summary["nezname_testy"]
            clean.update({"predano": given} if given else {})
        if clean != old.summary:
            old.summary = clean
            ImportBatch.objects.filter(pk=old.pk).update(summary=clean)
    if not stays and given and summary.get("nezname_testy"):
        batch.summary = {**summary, "predano": given}
        batch.save(update_fields=["summary"])
    return saved[0]


def _forget(raw_file) -> None:
    """Zahozený nebo neúspěšný pokus: nové nahrání začne čistě (i soubor na disku)."""
    for old in raw_file.import_batches.all():
        old.purge_staging()
        old.delete()
    raw_file.file.delete(save=False)
    raw_file.delete()


STALE_DAYS = 30


def expire_stale(*, days: int = STALE_DAYS) -> int:
    """
    Nedokončené importy, na které ``days`` dní nikdo nesáhl, smaže i se souborem.

    Čekající import drží jména tak, jak stála v souboru (souhrn, staging),
    a zahozený import drží soubor na disku. Rozpracovaný import, na který
    se zapomnělo, by tam zůstal navždy. Uložené importy se nemažou nikdy.
    """
    limit = timezone.now() - timedelta(days=days)
    stale = list(ImportBatch.objects.filter(updated_at__lt=limit)
                 .exclude(status=ImportBatch.Status.COMMITTED).select_related("raw_file"))
    for batch in stale:
        raw = batch.raw_file
        batch.purge_staging()
        batch.delete()
        # Soubor pryč, pokud ho nedrží jiný (uložený) import ani provedení testu.
        if raw.protocol_run_id is None and not raw.import_batches.exists():
            raw.file.delete(save=False)
            raw.delete()
    return len(stale)


def known_formats(organization) -> list[str]:
    from django.db.models import Q

    from apps.catalog.models import DeviceFormat

    devices = DeviceFormat.objects.filter(is_active=True).filter(
        Q(organization=organization) | Q(organization__isnull=True))
    return [a.label for a in registry.values()] + [d.name for d in devices]


def restage(raw_file, *, user, organization, target=None) -> ImportBatch:
    """
    Znovu načte už uložený soubor – třeba když v nastavení přístroje přibyl
    ukazatel. Uložení pak doplní chybějící hodnoty a nic nezdvojí.
    """
    batch = raw_file.import_batches.filter(status=ImportBatch.Status.COMMITTED).first()
    if batch is None:
        raise ImportError_("Soubor nebyl uložen, není co načítat znovu.")
    new_batch = ImportBatch.objects.create(
        organization=organization, raw_file=raw_file, adapter=batch.adapter,
        protocol=batch.protocol, uploaded_by=user, summary={"cil": target} if target else {},
    )
    return read_again(new_batch, user=user)


def read_again(batch, *, user, adapter_code: str | None = None) -> ImportBatch:
    """Přečte soubor importu od začátku (po vysvětlení přístroje, po vrácení zpět)."""
    if adapter_code and adapter_code != batch.adapter:
        batch.adapter = adapter_code
        batch.save(update_fields=["adapter"])
    try:
        batch.raw_file.file.open("rb")
        data = batch.raw_file.file.read()
        batch.raw_file.file.close()
    except OSError as exc:
        raise ImportError_(f"Původní soubor „{batch.raw_file.original_name}“ na disku chybí. "
                           "Nahrajte ho znovu.") from exc
    batch.purge_staging()
    try:
        adapter = get_adapter(batch.adapter)
    except KeyError:                          # přístroj mezitím někdo smazal
        return _wait_for_device(batch, _columns_or_error(batch.raw_file.original_name, data))
    return _parse_into(batch, adapter, data, user=user)


def _parse_into(batch, adapter, data: bytes, *, user) -> ImportBatch:
    adapter.file_mark = batch.raw_file.content_hash[:12]
    try:
        rows = list(adapter.parse(io.BytesIO(data)))
    except Exception as exc:  # adaptér může narazit na cokoli
        batch.status = ImportBatch.Status.FAILED
        batch.error = f"{type(exc).__name__}: {exc}"
        batch.save(update_fields=["status", "error"])
        logger.exception("Import %s selhal", batch.pk)
        return batch

    unknown = dict(adapter.unknown_tests)
    kept = _kept(batch, "cil")
    if not rows and unknown:
        # v souboru jsou jen testy, které aplikace nezná: čeká na vysvětlení, neukládá „nic“
        batch.status = ImportBatch.Status.UNKNOWN
        batch.summary = {**_kept(batch, "cil", "predano"), "nezname_testy": unknown}
        batch.save(update_fields=["status", "summary"])
        return batch
    _stage_rows(batch, rows, protocol=batch.protocol)
    batch.status = ImportBatch.Status.PARSED
    batch.summary = {**summarize(batch), **kept, "nezname_testy": unknown,
                     "nezmapovane_sloupce": list(adapter.unmapped_columns),
                     "nenactene_sloupce": list(adapter.ignored_columns),
                     "poznamky": list(adapter.notes)}
    batch.save(update_fields=["status", "summary"])
    return recognize(batch, user)


def recognize(batch, user) -> ImportBatch:
    """
    Kdo to je: jisté shody zapíše k řádkům, u ostatních zůstane otázka (matching.py). Volá se
    po načtení a znovu při otevření kontroly – klient mohl mezitím přibýt.
    """
    people = matching.people(batch, user)
    subjects = dict((batch.summary or {}).get("subjects") or {})
    now = dict(batch.staged.order_by().values_list("subject_key", "subject").distinct())
    for person in people:
        found = person.subject if person.sure else None
        if now.get(person.key) != (found.pk if found else None):
            batch.staged.filter(subject_key=person.key).update(subject=found)
        subjects[person.key] = {**subjects.get(person.key, {}),
                                "kod": found.code if found else None,
                                "shoda": person.why if found else ""}
    batch.summary = {**batch.summary, "subjects": subjects,
                     "novych_sportovcu": sum(1 for p in people if not p.sure)}
    batch.save(update_fields=["summary"])
    return batch


def _stage_rows(batch, rows, *, protocol=None):
    """Uloží přečtené řádky a označí čísla mimo obvyklé rozmezí a ukazatele, které katalog nezná."""
    metrics = {m.code: m for m in MetricDef.objects.filter(is_active=True)}
    protocols = {p.code: p for p in Protocol.objects.filter(is_active=True)}

    subjects_in_file: dict[str, dict] = {}
    runs: dict[str, dict] = {}
    staged = []
    for row in rows:                     # PostgreSQL delší text odmítne (SQLite ne)
        row.subject_key, row.run_key = row.subject_key[:128], row.run_key[:200]
    rows = _distinct_trials(rows)
    for row in rows:
        info = subjects_in_file.setdefault(
            row.subject_key, {"hint": row.subject_hint, "ids": {}, "attrs": {}, "runs": set()})
        info["ids"].update({k: v for k, v in row.subject_ids.items() if v})
        info["attrs"].update({k: v for k, v in row.subject_attrs.items() if v not in (None, "")})
        if row.run_key:
            info["runs"].add(row.run_key)
            runs.setdefault(row.run_key, {"conditions": row.run_conditions})

        metric = metrics.get(row.metric_code)
        flag, message = StagedMeasurement.Flag.OK, ""
        if metric is None:
            flag = StagedMeasurement.Flag.UNKNOWN_METRIC
            message = f"Ukazatel „{row.metric_code}“ není v katalogu."
        elif not metric.is_plausible(row.value):
            flag = StagedMeasurement.Flag.OUT_OF_RANGE
            message = f"Obvykle bývá {unusual.span_text(metric)}."
        staged.append(StagedMeasurement(
            batch=batch,
            row_number=row.row_number,
            subject_hint=row.subject_hint[:200],
            subject_key=row.subject_key,
            protocol_code=row.protocol_code,
            protocol=protocols.get(row.protocol_code) or protocol,
            session_date=row.session_date,
            run_key=row.run_key,
            run_started_at=row.run_started_at,
            metric_code=row.metric_code,
            metric=metric,
            trial_number=row.trial_number,
            side=row.side,
            mode=row.mode,
            speed=row.speed,
            segment=row.segment,
            value=row.value,
            flag=flag,
            message=message[:255],
        ))

    StagedMeasurement.objects.bulk_create(staged, batch_size=1000)
    unstable = _unstable_trials(rows, metrics)
    existing_runs = ProtocolRun.objects.filter(
        session__organization=batch.organization,
        external_ref__in=list(runs)).count() if runs else 0

    # Údaje o osobách (jméno pro založení identity, identifikátory) se drží
    # v souhrnu jen do uložení nebo zahození importu – pak se mažou.
    batch.summary = {
        "subjects": {
            key: {"hint": info["hint"], "ids": info["ids"], "attrs": info["attrs"],
                  "testu": len(info["runs"]) or 1}
            for key, info in subjects_in_file.items()
        },
        "runs": runs,
        "existujici_testy": existing_runs,
        "nestabilni_pokusy": unstable[:30],
        "nestabilnich_celkem": len(unstable),
    }


def _distinct_trials(rows) -> list:
    """
    Jeden pokus = jedno číslo pokusu. Tentýž řádek podruhé se vynechá; jiný řádek se stejným
    číslem (přístroj pokusy nečísluje) dostane další číslo – zahodit naměřenou hodnotu nebo dát
    dvě do jednoho pokusu by se neukázalo a výsledek by neseděl.
    """
    values: dict[tuple, dict] = defaultdict(dict)          # test → {(pokus, místo): hodnota}
    highest: Counter = Counter()
    out = []
    for (test, number, _), group in groupby(rows, key=lambda r: (_test(r), r.trial_number,
                                                                 r.row_number)):
        own: dict[tuple, ParsedRow] = {}
        for row in group:                 # dva sloupce s týmž ukazatelem v jednom řádku: platí první
            own.setdefault((row.metric_code, row.side, row.mode, row.speed, row.segment), row)
        stored = values[test]
        clash = [place for place in own if (number, place) in stored]
        if any(stored[(number, place)] != own[place].value for place in clash):
            number = highest[test] + 1
        else:
            for place in clash:
                del own[place]
        for place, row in own.items():
            row.trial_number = number
            stored[(number, place)] = row.value
            out.append(row)
        highest[test] = max(highest[test], number)
    return out


def _test(row) -> tuple:
    """Ke kterému testu řádek patří – podle zdroje, nebo podle klienta, dne a testu."""
    return (row.subject_key, row.run_key) if row.run_key else (
        row.subject_key, row.session_date, row.protocol_code)


def _unstable_trials(rows, metrics) -> list[dict]:
    """
    Testy, kde se pokusy liší víc, než je u metriky obvyklé (CV nad mezí
    z katalogu). Ukáže se v náhledu – ještě v laboratoři jde pokus zopakovat.
    """
    from apps.reports.results import trial_cv

    groups = defaultdict(list)
    info = {}
    for row in rows:
        metric = metrics.get(row.metric_code)
        if (metric is None or metric.trial_cv_limit is None
                or not metric.is_plausible(row.value)):     # na nesmysl se ptá Sedí hodnoty?
            continue
        key = (row.run_key or f"{row.subject_key}:{row.session_date}:{row.protocol_code}",
               row.metric_code, row.side, row.mode, row.speed, row.segment)
        groups[key].append(row.value)
        info[key] = (row, metric)

    out = []
    for key, values in groups.items():
        cv = trial_cv(values)
        row, metric = info[key]
        if cv is not None and cv > metric.trial_cv_limit:
            out.append({"sportovec": row.subject_hint,
                        "datum": row.session_date.isoformat() if row.session_date else "",
                        "cas": row.run_started_at.isoformat() if row.run_started_at else "",
                        "metrika": metric.name, "strana": row.side,
                        "cv": round(cv, 1), "mez": metric.trial_cv_limit,
                        "hodnoty": [round(v, metric.decimals) for v in values]})
    out.sort(key=lambda u: -u["cv"])
    return out


def summarize(batch) -> dict:
    """Souhrn pro náhled: co se našlo a na co se má člověk podívat."""
    staged = batch.staged.order_by()      # bez řazení podle řádků, jinak distinct nic nesloučí
    previous = batch.summary or {}
    subjects = previous.get("subjects", {})
    flags = Counter(staged.values_list("flag", flat=True))
    dates = [d for d in staged.values_list("session_date", flat=True).distinct() if d]
    keys = set(staged.values_list("subject_key", flat=True).distinct())
    matched = set(staged.filter(subject__isnull=False)
                  .values_list("subject_key", flat=True).distinct())
    runs = previous.get("runs", {})
    return {
        "hodnot": staged.count(),
        "sportovcu": len(keys),
        "novych_sportovcu": len(keys - matched),
        "testu": len(runs) or staged.values("protocol_code", "subject_key",
                                            "session_date").distinct().count(),
        "existujici_testy": previous.get("existujici_testy", 0),
        "metrik": staged.filter(metric__isnull=False).values("metric_code").distinct().count(),
        "protokolu": staged.filter(protocol__isnull=False)
        .values("protocol_code").distinct().count(),
        "testy": sorted(set(staged.filter(protocol__isnull=False)
                            .values_list("protocol__name", flat=True))),
        "mimo_rozsah": flags.get(StagedMeasurement.Flag.OUT_OF_RANGE, 0),
        "novych_hodnot_bez_data": staged.filter(session_date__isnull=True).count(),
        "nezname_metriky": sorted(set(staged.filter(
            flag=StagedMeasurement.Flag.UNKNOWN_METRIC).values_list("metric_code", flat=True))),
        "datum_od": min(dates).isoformat() if dates else None,
        "datum_do": max(dates).isoformat() if dates else None,
        "subjects": subjects,
        "runs": runs,
        "subject_attrs": previous.get("subject_attrs", {}),
        "nestabilni_pokusy": previous.get("nestabilni_pokusy", []),
        "nestabilnich_celkem": previous.get("nestabilnich_celkem", 0),
    }


def scope_problem(batch, user) -> str:
    """
    Účet, který vidí jen vybrané klienty, nesmí importem uložit jiného
    ani založit nového (nový by neměl sport ani produkt a účet by ho neviděl).
    Vrací větu pro uživatele, nebo prázdný řetězec.
    """
    from apps.core import access

    if access.scope(user) is None:
        return ""
    staged = batch.staged.exclude(subject_key__in=skipped_keys(batch))
    new_keys = set(staged.filter(subject__isnull=True)
                   .exclude(subject_key="").values_list("subject_key", flat=True))
    visible = Subject.objects.for_user(user).values_list("pk", flat=True)
    outside = set(staged.filter(subject__isnull=False).exclude(subject__in=visible)
                  .values_list("subject_key", flat=True))
    if not new_keys and not outside:
        return ""
    parts = []
    if outside:
        parts.append(f"klienti, které váš účet nevidí ({len(outside)})")
    if new_keys:
        parts.append("noví klienti, které smí založit jen účet, který vidí všechny "
                     f"({len(new_keys)})")
    return ("Soubor nejde uložit, jsou v něm " + " a ".join(parts) + ". Přiřaďte je ke klientům, "
            "které vidíte, vynechte je, nebo soubor předejte kolegovi, který vidí všechny klienty.")


def skipped_keys(batch) -> set[str]:
    return set((batch.summary or {}).get("preskocit") or [])


def set_skipped(batch, keys) -> None:
    """Zapamatuje, kteří klienti ze souboru se při uložení přeskočí."""
    summary = dict(batch.summary or {})
    if set(keys) != set(summary.get("preskocit") or []):
        summary["preskocit"] = sorted(keys)
        batch.summary = summary
        batch.save(update_fields=["summary"])


def apply_assignments(batch, assignments: dict, user) -> int:
    """
    Odpovědi na Kdo to je?: {klíč ze souboru: číslo klienta | None nebo NEW =
    nový | SKIP = vynechat}. Vynechaná osoba se neuloží ani s hodnotami;
    soubor jde kdykoli nahrát znovu a doplnit ji.
    """
    changed = 0
    allowed = Subject.objects.for_user(user) if user else Subject.objects.all()
    skipped = skipped_keys(batch)
    for key, value in assignments.items():
        if value == SKIP:
            skipped.add(key)
            continue
        skipped.discard(key)
        new = value in (None, "", matching.NEW)
        subject = None if new else allowed.filter(pk=value).first()
        if subject is None and not new:
            continue
        changed += batch.staged.filter(subject_key=key).exclude(subject=subject).update(
            subject=subject)
    set_skipped(batch, skipped)
    return changed


def clear_personal_data(batch):
    """Po uložení nebo zahození: pryč se jmény a identifikátory ze souhrnu."""
    summary = dict(batch.summary or {})
    subjects = summary.pop("subjects", {})
    for key in ("subject_attrs", "runs", "nestabilni_pokusy", "ceka", "vraceno"):
        summary.pop(key, None)
    if not summary.get("nezname_testy"):       # předává se jen kvůli neznámému testu
        summary.pop("predano", None)
    summary["sportovci_kody"] = sorted({i.get("kod") for i in subjects.values() if i.get("kod")})
    batch.summary = summary


def nothing_new(batch) -> bool:
    """Je všechno ze souboru v aplikaci už teď – se stejnými, nebo ručně opravenými čísly?"""
    rows = list(batch.staged.filter(metric__isnull=False, protocol__isnull=False))
    refs = {}
    for chunk in chunks((batch.summary or {}).get("runs") or {}):
        refs.update(ProtocolRun.objects.filter(
            session__organization=batch.organization,
            external_ref__in=chunk).values_list("external_ref", "pk"))
    stored = {}
    for chunk in chunks(refs.values()):
        for m in Measurement.objects.filter(trial__protocol_run__in=chunk).select_related("trial"):
            stored[(m.trial.protocol_run_id, m.trial.number, *_where(m))] = m
    for row in rows:
        if not row.run_key:                    # starý Excel bez označení testů: jen podle klienta a dne
            if not _stored_without_ref(row):
                return False
        else:
            m = stored.get((refs.get(row.run_key), row.trial_number, *_where(row)))
            if m is None or (m.value != row.value and not _by_hand(m)):
                return False
    return True


def _by_hand(m) -> bool:
    """Číslo, které někdo zapsal nebo opravil ručně – soubor z přístroje ho nepřepíše."""
    return m.note == unusual.EDITED or m.quality == Measurement.Quality.MANUAL


def _where(m) -> tuple:
    return (m.metric_id, m.side, m.mode, m.speed, m.segment)


def _stored_without_ref(row) -> bool:
    return row.subject_id is not None and Measurement.objects.filter(
        trial__protocol_run__session__subject=row.subject_id,
        trial__protocol_run__session__date=row.session_date,
        trial__protocol_run__protocol=row.protocol_id, trial__number=row.trial_number,
        metric=row.metric_id, side=row.side, mode=row.mode, speed=row.speed, segment=row.segment,
        value=row.value).exists()


def value_key(row) -> str:
    """Jeden ukazatel jedné osoby (strana, režim…) – k němu patří odpověď Sedí hodnoty?"""
    raw = "|".join(str(v) for v in (row.subject_key, row.run_key, *_where(row)))
    return hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()[:12]


# --- uložení ------------------------------------------------------------------------------

@transaction.atomic
def commit_batch(batch, *, user, default_date=None, skip_out_of_range=False, days=None,
                 decisions=None, sport=None) -> dict:
    """
    Uloží přečtený soubor do testovacích dnů.

    ``default_date`` = den pro řádky bez data, ``days`` = opravené dny {den v souboru: správný
    den}, ``decisions`` = odpovědi na Sedí hodnoty? {value_key: je to správně?}, ``sport`` = sport
    nových klientů. Číslo mimo obvyklé rozmezí bez odpovědi se uloží, ale nepočítá se, dokud ho
    někdo nepotvrdí (apps/measurements/unusual.py) – mlčky zahodit naměřená data by bylo horší.

    Test, který už v aplikaci je (stejná identifikace ve zdroji), se nezdvojí: chybějící hodnoty
    se doplní, změněné (přístroj test přepočítal) aktualizují; hodnota, kterou mezitím někdo
    opravil ručně, zůstane. Co uložení založilo, si import zapíše – jde vrátit zpět (undo.py).
    """
    if batch.status != ImportBatch.Status.PARSED:
        raise ImportError_("Tenhle soubor na uložení nečeká.")
    batch.status = ImportBatch.Status.COMMITTED
    if not (ImportBatch.objects.filter(pk=batch.pk, status=ImportBatch.Status.PARSED)
            .update(status=batch.status)):
        raise ImportError_("Tenhle soubor právě uložil někdo jiný.")      # dvojí kliknutí

    summary = batch.summary or {}
    subjects_info = summary.get("subjects", {})
    legacy_attrs = summary.get("subject_attrs", {})
    runs_info = summary.get("runs", {})
    journal = Journal()
    result = {"sportovci": 0, "session": 0, "testy": 0, "hodnoty": 0,
              "aktualizovano": 0, "ponechano": 0, "preskoceno": 0, "nepocitano": 0,
              "jmena_neulozena": 0}
    # Nahráno ze stránky testu: jeho provedení dostane přednost před prvním
    # prázdným – záleží na tom u opakovaného měření téhož testu v jednom dni.
    target_run = ProtocolRun.objects.filter(
        pk=(summary.get("cil") or {}).get("run"), session__organization=batch.organization,
        external_ref="").annotate(n=Count("trials__measurements")).filter(n=0).first()

    def planned_run(session, protocol):
        """Prázdné provedení pro zápis: cílové z testu, jinak první prázdné toho dne."""
        nonlocal target_run
        if (target_run is not None and target_run.session_id == session.pk
                and target_run.protocol_id == protocol.pk):
            run, target_run = target_run, None
            return run
        from apps.measurements.planning import empty_run

        return empty_run(session, protocol)

    rows = list(batch.staged.select_related("metric", "protocol", "subject"))
    skipped = skipped_keys(batch)
    result["preskoceni_sportovci"] = len({r.subject_key for r in rows if r.subject_key in skipped})
    rows = [r for r in rows if r.subject_key not in skipped]

    # 1) klienti – existující doplnit o nové identifikátory, chybějící založit
    subjects: dict[str, Subject] = {}
    for row in rows:
        if row.subject_key in subjects:
            continue
        info = subjects_info.get(row.subject_key, {})
        if row.subject is not None:
            subject = row.subject
        else:
            subject = _create_subject(batch, row, info, legacy_attrs, result, sport=sport)
            journal.subjects.append(subject.pk)
            result["sportovci"] += 1
        journal.ids += _learn_ids(subject, info.get("ids", {}))
        if _fill_birth_date(subject, info.get("attrs", {})):
            journal.births.append(subject.pk)
        subjects[row.subject_key] = subject

    # 2) testovací dny, provedení, pokusy
    days = days or {}
    sessions: dict[tuple, TestSession] = {}
    runs: dict[str, ProtocolRun] = {}
    run_is_new: dict[str, bool] = {}
    existing_refs = {}
    for chunk in chunks(runs_info):
        existing_refs.update({r.external_ref: r for r in ProtocolRun.objects.filter(
            session__organization=batch.organization, external_ref__in=chunk)})
    trials: dict[tuple, Trial] = {}
    # testy, ve kterých uložení opravdu něco přidalo nebo změnilo (opakovaný soubor jen část)
    changed_runs: dict[int, ProtocolRun] = {}

    def session_for(subject, day):
        key = (subject.pk, day)
        if key not in sessions:
            sessions[key], created = TestSession.objects.get_or_create(
                organization=batch.organization, subject=subject, date=day,
                defaults={"operator": user,
                          "note": f"Import: {batch.raw_file.original_name}"},
            )
            if created:
                journal.sessions.append(sessions[key].pk)
                result["session"] += 1
        return sessions[key]

    def fill(run, started, ref, conditions):
        """Naplánovaný prázdný test se vyplní; co v něm bylo, si import pamatuje pro vrácení."""
        journal.filled.append([run.pk, run.started_at.isoformat() if run.started_at else "",
                               run.external_ref, run.conditions])
        run.started_at, run.external_ref = started or run.started_at, ref
        run.conditions = {**run.conditions, **conditions}
        run.save(update_fields=["started_at", "external_ref", "conditions"])

    new_measurements = []
    pending_updates = []
    for row in rows:
        if row.metric_id is None or row.protocol_id is None:
            result["preskoceno"] += 1
            continue
        if skip_out_of_range and row.flag == StagedMeasurement.Flag.OUT_OF_RANGE:
            result["preskoceno"] += 1
            continue
        day = days.get(row.session_date, row.session_date) or default_date
        if day is None:
            result["preskoceno"] += 1
            continue
        subject = subjects[row.subject_key]
        started = _moved(row.run_started_at, day)

        run_key = row.run_key or f"bez-id:{subject.pk}:{day}:{row.protocol_id}"
        if run_key not in runs:
            is_new = True
            if row.run_key and row.run_key in existing_refs:
                run, is_new = existing_refs[row.run_key], False
            elif row.run_key:
                session = session_for(subject, day)
                conditions = runs_info.get(row.run_key, {}).get("conditions", {})
                # Test naplánovaný podle balíčku (prázdné provedení) se vyplní,
                # místo aby vedle něj vzniklo druhé.
                run = planned_run(session, row.protocol)
                if run is not None:
                    fill(run, started, row.run_key, conditions)
                else:
                    run = ProtocolRun.objects.create(
                        session=session, protocol=row.protocol,
                        started_at=started, external_ref=row.run_key,
                        conditions=conditions,
                    )
                    journal.runs.append(run.pk)
                result["testy"] += 1
            else:
                # Zdroj bez identifikace testu (starý Excel): první provedení
                # protokolu toho dne, jinak nové. get_or_create by spadl, když
                # jich je víc (opakované měření).
                session = session_for(subject, day)
                if (run := planned_run(session, row.protocol)) is not None:
                    fill(run, None, "", {})
                elif (run := session.protocol_runs.filter(protocol=row.protocol)
                      .order_by("started_at", "pk").first()) is not None:
                    is_new = False
                else:
                    run = ProtocolRun.objects.create(session=session, protocol=row.protocol)
                    journal.runs.append(run.pk)
                    result["testy"] += 1
            runs[run_key], run_is_new[run_key] = run, is_new
            if is_new:
                changed_runs[run.pk] = run
            # i prázdný naplánovaný test může mít pokusy (vymazané číslo, neplatný pokus)
            for trial in run.trials.all():
                trials[(run.pk, trial.number)] = trial

        run = runs[run_key]
        trial = trials.get((run.pk, row.trial_number))
        if trial is None:
            trial = Trial.objects.create(protocol_run=run, number=row.trial_number)
            trials[(run.pk, row.trial_number)] = trial
            journal.trials.append(trial.pk)

        quality = _quality(row, decisions)
        values = {"trial": trial, "metric_id": row.metric_id, "side": row.side,
                  "mode": row.mode, "speed": row.speed, "segment": row.segment}
        if run_is_new[run_key]:
            new_measurements.append(Measurement(**values, value=row.value, quality=quality))
            result["nepocitano"] += int(quality in Measurement.NOT_COUNTED)
        else:
            pending_updates.append((run, values, row.value, quality, value_key(row)))

    Measurement.objects.bulk_create(new_measurements, batch_size=1000)
    result["hodnoty"] += len(new_measurements)
    for run in _update_values(pending_updates, decisions or {}, journal, result):
        if run.pk not in changed_runs:
            changed_runs[run.pk] = run
            journal.touched.append(run.pk)

    touched = {(run.session_id, run.protocol_id) for run in changed_runs.values()}
    journal.primary = mark_primary_runs(touched)
    # Odvozené ukazatele (DSI z CMJ a IMTP) podle nových hodnot.
    from apps.analytics.derived import recompute
    from apps.reports import auto as report_auto
    from apps.reports import services as report_services
    from apps.subjects import products

    result["koncepty"] = []
    session_ids = {s for s, _ in touched}
    journal.products = products.remember(session_ids)
    for session in (TestSession.objects.filter(pk__in=session_ids)
                    .select_related("subject", "organization")):
        recompute(session)
        # koncept zprávy, který už den má, si přepočte nálezy podle nových hodnot
        report_services.data_changed(session)
        draft = report_auto.ensure_draft(session, user=user)
        if draft is not None:
            result["koncepty"].append(draft.report_number)
            journal.reports.append(draft.pk)

    batch.committed_at = timezone.now()
    batch.journal = journal.seal(changed_runs)
    batch.summary = {**summary, "vysledek": result, "prehled": _overview(changed_runs.values())}
    clear_personal_data(batch)
    batch.save(update_fields=["status", "summary", "journal", "committed_at", "updated_at"])
    batch.purge_staging()
    return result


def _moved(started: datetime | None, day):
    """Čas testu v opraveném dni (hodiny a minuty zůstanou)."""
    if started is None:
        return None
    local = timezone.localtime(started)
    if local.date() == day:
        return started
    return timezone.make_aware(datetime.combine(day, local.time()))


def _quality(row, decisions) -> str:
    """Kvalita ukládané hodnoty: obvyklá, potvrzená člověkem, nebo se nepočítá."""
    if row.flag != StagedMeasurement.Flag.OUT_OF_RANGE:
        return Measurement.Quality.OK
    answer = (decisions or {}).get(value_key(row))
    if answer is None:
        return Measurement.Quality.OUT_OF_RANGE            # rozhodne se později (Čeká na vás)
    return Measurement.Quality.CONFIRMED if answer else Measurement.Quality.EXCLUDED


def _update_values(pending, decisions: dict, journal, result: dict) -> list:
    """
    Hodnoty testů, které už v aplikaci jsou: chybějící doplnit, změněné aktualizovat. Vrací
    testy, ve kterých se opravdu něco změnilo.
    """
    existing, changed = {}, []
    for chunk in chunks({values["trial"].pk for _, values, *_ in pending}):
        for m in Measurement.objects.filter(trial_id__in=chunk):
            existing[(m.trial_id, *_where(m))] = m
    for run, values, value, quality, key in pending:
        current = existing.get((values["trial"].pk, values["metric_id"], values["side"],
                                values["mode"], values["speed"], values["segment"]))
        if current is None:
            new = Measurement.objects.create(**values, value=value, quality=quality)
            journal.values.append(new.pk)
            result["hodnoty"] += 1
        elif current.value == value:
            if key not in decisions or current.quality == quality:
                continue
            journal.changed.append([current.pk, current.value, current.quality])
            current.quality = quality
            current.save(update_fields=["quality"])
        elif _by_hand(current):
            result["ponechano"] += 1             # opravené ručně – oprava má přednost
            continue
        else:
            journal.changed.append([current.pk, current.value, current.quality])
            current.value, current.quality = value, quality
            current.save(update_fields=["value", "quality"])
            result["aktualizovano"] += 1
        changed.append(run)
        result["nepocitano"] += int(quality in Measurement.NOT_COUNTED)
    return changed


def _overview(runs) -> dict:
    """Co je v uloženém souboru: testovací dny klientů a testy (jen čísla záznamů a názvy testů)."""
    sessions = {s.pk: s for chunk in chunks({run.session_id for run in runs})
                for s in TestSession.objects.filter(pk__in=chunk)}
    subjects = {}
    for run in runs:                    # u klienta s víc dny poslední z nich
        day = sessions[run.session_id]
        if day.subject_id not in subjects or subjects[day.subject_id].date < day.date:
            subjects[day.subject_id] = day
    dates = sorted({s.date.isoformat() for s in sessions.values()})
    return {"klienti": [[pk, day.pk] for pk, day in subjects.items()][:200],
            "klientu": len(subjects), "dny": dates[:60],
            "testy": sorted({run.protocol.name for run in runs})}


def mark_primary_runs(pairs: set[tuple]) -> list[list]:
    """
    Když se test ten den měřil víckrát, hodnotou dne je první měření; další (třeba po zátěži)
    zůstávají jako opakovaná. Prázdný naplánovaný test hlavní být nemůže – hodnota dne by
    chyběla. Vrací změny: [číslo testu, byl předtím hlavní].
    """
    changes = []
    measured = Exists(Measurement.objects.filter(trial__protocol_run=OuterRef("pk")))
    for session_id, protocol_id in pairs:
        same_day = list(ProtocolRun.objects.filter(session_id=session_id, protocol_id=protocol_id)
                        .annotate(measured=measured)
                        .order_by("-measured", F("started_at").asc(nulls_first=True),
                                  "created_at", "pk"))
        for index, run in enumerate(same_day):
            should = index == 0
            if run.is_primary != should:
                changes.append([run.pk, run.is_primary])
                run.is_primary = should
                run.save(update_fields=["is_primary"])
    return changes


def _learn_ids(subject, ids: dict) -> list[int]:
    """Zapamatuje si, jak klienta zná zdroj – příště ho pozná sám. Vrací nové záznamy."""
    new = []
    for system, value in ids.items():
        if value and system in SubjectExternalId.System.values:
            entry, created = SubjectExternalId.objects.get_or_create(
                subject=subject, system=system, value=str(value)[:128])
            if created:
                new.append(entry.pk)
    return new


def _fill_birth_date(subject, attrs: dict) -> bool:
    """Dřív založený klient bez data narození ho dostane z exportu, který ho má."""
    from datetime import date

    from django.conf import settings

    if not attrs.get("birth_date") or not settings.IDENTITY_ENCRYPTION_KEY:
        return False
    identity = SubjectIdentity.objects.filter(subject=subject).first()
    if identity is None or identity.birth_date_enc:
        return False
    identity.set_birth_date(date.fromisoformat(attrs["birth_date"]))
    identity.save(update_fields=["birth_date_enc", "updated_at"])
    return True


def _create_subject(batch, row, info: dict, legacy_attrs: dict, result: dict, *,
                    sport=None) -> Subject:
    """
    Nový klient dostane pseudonymní kód. Jméno se uloží jen do šifrované
    identity (a jen když je nastavený šifrovací klíč); provozní tabulky
    nesou jen kód.
    """
    from django.conf import settings

    attrs = {**legacy_attrs.get(row.subject_key, {}), **info.get("attrs", {})}
    subject = Subject.objects.create(
        organization=batch.organization,
        code=_next_subject_code(batch.organization),
        source_key="" if info.get("ids") else row.subject_key,
        sport=sport,
        birth_year=attrs.get("birth_year"),
        sex=attrs.get("sex") or "X",
        note=f"Založeno importem {batch.raw_file.original_name}",
    )
    if attrs.get("last_name"):
        if settings.IDENTITY_ENCRYPTION_KEY:
            from datetime import date

            identity = SubjectIdentity(subject=subject)
            identity.set_names(attrs.get("first_name", ""), attrs["last_name"])
            if attrs.get("birth_date"):
                identity.set_birth_date(date.fromisoformat(attrs["birth_date"]))
            identity.save()
        else:
            result["jmena_neulozena"] += 1
    return subject
