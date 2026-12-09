"""
Importní pipeline: soubor -> staging -> kontrola -> uložení.

Import nikdy nezapisuje rovnou do provozních tabulek. Nejdřív se všechno
rozparsuje do stagingu a označí příznaky ("neznámý sportovec", "mimo
věrohodný rozsah"), člověk to potvrdí, teprve pak se to uloží.

Zdrojový soubor se archivuje a identifikuje otiskem obsahu – tentýž soubor
podruhé pipeline odmítne. Je to pojistka proti dvojkliku, ne sémantická
deduplikace: dva exporty téhož měření se můžou lišit v bajtech (Excel si
nese čas vytvoření). Duplicitní hodnoty proto hlídá ještě get_or_create
nad kvalifikátory při ukládání.
"""

import hashlib
import io
import logging
from collections import Counter
from datetime import timedelta

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from apps.catalog.models import MetricDef, Protocol
from apps.measurements.models import (
    Measurement,
    ProtocolRun,
    RawFile,
    TestSession,
    Trial,
)
from apps.subjects.models import Subject, SubjectExternalId, SubjectIdentity

from .adapters import detect_adapter, get_adapter, registry
from .models import ImportBatch, StagedMeasurement

logger = logging.getLogger(__name__)


class ImportError_(Exception):
    """Import se nepovedl způsobem, který má uživatel vidět."""


def _hash_content(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _next_subject_code(organization) -> str:
    existing = (
        Subject.objects.filter(organization=organization, code__startswith="FTVS-")
        .values_list("code", flat=True)
    )
    numbers = [int(c.rsplit("-", 1)[1]) for c in existing if c.rsplit("-", 1)[1].isdigit()]
    return f"FTVS-{max(numbers, default=0) + 1:04d}"


@transaction.atomic
def stage_file(*, uploaded_file, user, organization, adapter_code="auto",
               protocol=None, device="") -> ImportBatch:
    """Načte soubor, rozparsuje ho a připraví náhled ke kontrole."""
    data = uploaded_file.read()
    content_hash = _hash_content(data)

    if adapter_code in ("", "auto"):
        adapter_code = detect_adapter(io.BytesIO(data), organization)
        if adapter_code is None:
            raise ImportError_(
                f"Formát souboru „{uploaded_file.name}“ se nepodařilo rozpoznat. "
                f"Umím: {', '.join(known_formats(organization))}. Je-li to export z jiného "
                f"přístroje, přidejte ho v Importu → Přístroje → Přidat přístroj."
            )

    if existing := RawFile.objects.filter(content_hash=content_hash).first():
        # Nedokončený import téhož souboru není chyba – jen se vrátíme
        # k jeho náhledu. Chyba je až opakování něčeho, co už je uložené.
        pending = existing.import_batches.filter(
            status=ImportBatch.Status.PARSED, organization=organization,
        ).first()
        if pending:
            return pending
        if existing.import_batches.filter(status=ImportBatch.Status.COMMITTED).exists():
            raise ImportError_(
                f"Tento soubor už byl importován {existing.created_at:%d.%m.%Y %H:%M} "
                f"jako „{existing.original_name}“. Pokud jste mezitím doplnil profil "
                f"importu, použijte v historii importů „načíst znovu“."
            )
        # Zrušený nebo neúspěšný pokus – jde znovu. Staré pokusy (chrání
        # soubor před smazáním) i soubor na disku pryč, nový import začne čistě.
        for old in existing.import_batches.all():
            old.purge_staging()
            old.delete()
        existing.file.delete(save=False)
        existing.delete()

    adapter = get_adapter(adapter_code)
    raw_file = RawFile.objects.create(
        file=ContentFile(data, name=uploaded_file.name),
        original_name=uploaded_file.name,
        content_hash=content_hash,
        device=device or adapter.device,
        format=uploaded_file.name.rsplit(".", 1)[-1].lower(),
        size_bytes=len(data),
    )
    batch = ImportBatch.objects.create(
        organization=organization, raw_file=raw_file, adapter=adapter_code,
        protocol=protocol, uploaded_by=user,
    )
    return _parse_into(batch, adapter, data, protocol=protocol)


STALE_DAYS = 30


def expire_stale(*, days: int = STALE_DAYS) -> int:
    """
    Nedokončené importy starší než ``days`` dní smaže i se souborem.

    Náhled importu drží jména tak, jak stála v souboru (souhrn, staging),
    a zrušený import drží soubor na disku. Rozpracovaný import, na který
    se zapomnělo, by tam zůstal navždy. Uložené importy se nemažou nikdy.
    """
    limit = timezone.now() - timedelta(days=days)
    stale = list(ImportBatch.objects.filter(created_at__lt=limit)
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


def restage(raw_file, *, user, organization) -> ImportBatch:
    """
    Znovu načte už uložený soubor – třeba když v profilu importu přibyla
    metrika. Uložení pak doplní chybějící hodnoty a nic nezdvojí.
    """
    batch = raw_file.import_batches.filter(status=ImportBatch.Status.COMMITTED).first()
    if batch is None:
        raise ImportError_("Soubor nebyl uložen, není co načítat znovu.")
    adapter = get_adapter(batch.adapter)
    raw_file.file.open("rb")
    data = raw_file.file.read()
    raw_file.file.close()
    new_batch = ImportBatch.objects.create(
        organization=organization, raw_file=raw_file, adapter=batch.adapter,
        protocol=batch.protocol, uploaded_by=user,
    )
    return _parse_into(new_batch, adapter, data, protocol=batch.protocol)


def _parse_into(batch, adapter, data: bytes, *, protocol=None) -> ImportBatch:
    try:
        rows = list(adapter.parse(io.BytesIO(data)))
    except Exception as exc:  # adaptér může narazit na cokoli
        batch.status = ImportBatch.Status.FAILED
        batch.error = f"{type(exc).__name__}: {exc}"
        batch.save(update_fields=["status", "error"])
        logger.exception("Import %s selhal", batch.pk)
        return batch

    _stage_rows(batch, rows, protocol=protocol)
    batch.status = ImportBatch.Status.PARSED
    batch.summary = {**summarize(batch),
                     "nezmapovane_sloupce": list(adapter.unmapped_columns),
                     "poznamky": list(adapter.notes)}
    batch.save(update_fields=["status", "summary"])
    return batch


# Pořadí, ve kterém se sportovec páruje: od nejspolehlivějšího.
MATCH_ORDER = [
    (SubjectExternalId.System.VALD, "ID ve VALD"),
    (SubjectExternalId.System.DEVICE, "ID v přístroji"),
    (SubjectExternalId.System.NAME_BIRTH, "jméno a datum narození"),
    (SubjectExternalId.System.NAME, "jméno"),
]


def _match_subjects(organization, subjects_in_file: dict) -> dict:
    """
    Najde sportovce z aplikace ke každé osobě v souboru.

    Vrací {subject_key: (Subject | None, jak se našel, upozornění)}. Shoda
    jen podle jména platí, jen když je jednoznačná – dva Novákové znamenají
    raději nového sportovce ke kontrole než data u cizího člověka.
    """
    wanted = {(system, info["ids"][system])
              for info in subjects_in_file.values()
              for system, _ in MATCH_ORDER if info["ids"].get(system)}
    values = {value for _, value in wanted}
    owners: dict[tuple, set] = {}
    for ext in (SubjectExternalId.objects
                .filter(subject__organization=organization, value__in=values)
                .select_related("subject")):
        owners.setdefault((ext.system, ext.value), set()).add(ext.subject)

    legacy = {s.source_key: s for s in Subject.objects.filter(
        organization=organization, source_key__in=list(subjects_in_file))}

    result = {}
    for key, info in subjects_in_file.items():
        found, how, warning = None, "", ""
        for system, label in MATCH_ORDER:
            candidates = owners.get((system, info["ids"].get(system)), set())
            if len(candidates) == 1:
                found, how = next(iter(candidates)), label
                break
            if len(candidates) > 1:
                warning = (f"Podle {label} odpovídá víc sportovcům "
                           f"({', '.join(sorted(s.code for s in candidates))}).")
        if found is None and key in legacy:
            found, how = legacy[key], "dřívější import"
        result[key] = (found, how, warning)
    return result


def _stage_rows(batch, rows, *, protocol=None):
    """Uloží rozparsované řádky a přiřadí jim příznaky kontroly."""
    metrics = {m.code: m for m in MetricDef.objects.filter(is_active=True)}
    protocols = {p.code: p for p in Protocol.objects.filter(is_active=True)}

    subjects_in_file: dict[str, dict] = {}
    runs: dict[str, dict] = {}
    for row in rows:
        info = subjects_in_file.setdefault(
            row.subject_key, {"hint": row.subject_hint, "ids": {}, "attrs": {}, "runs": set()})
        info["ids"].update({k: v for k, v in row.subject_ids.items() if v})
        info["attrs"].update({k: v for k, v in row.subject_attrs.items() if v not in (None, "")})
        if row.run_key:
            info["runs"].add(row.run_key)
            runs.setdefault(row.run_key, {"conditions": row.run_conditions})

    matches = _match_subjects(batch.organization, subjects_in_file)
    existing_runs = set(
        ProtocolRun.objects.filter(session__organization=batch.organization,
                                   external_ref__in=list(runs))
        .values_list("external_ref", flat=True)
    ) if runs else set()

    staged = []
    for row in rows:
        metric = metrics.get(row.metric_code)
        subject = matches[row.subject_key][0]
        row_protocol = protocols.get(row.protocol_code) or protocol

        # Příznaky se vyhodnocují nezávisle a vybere se ten nejzávažnější.
        # Dřív to byla jedna větev if/elif a "nový sportovec" tím přebil
        # "mimo rozsah" – nesmyslná hodnota u nově zakládané osoby prošla
        # bez povšimnutí.
        problems: list[tuple[str, str]] = []
        if metric is None:
            problems.append((StagedMeasurement.Flag.UNKNOWN_METRIC,
                             f"Metrika „{row.metric_code}“ není v katalogu."))
        elif not metric.is_plausible(row.value):
            problems.append((StagedMeasurement.Flag.OUT_OF_RANGE,
                             f"Hodnota mimo věrohodný rozsah "
                             f"{metric.plausible_min:g}–{metric.plausible_max:g} "
                             f"{metric.unit}."))
        if row.run_key in existing_runs:
            problems.append((StagedMeasurement.Flag.DUPLICATE,
                             "Test už je v aplikaci – při uložení se hodnoty aktualizují."))
        if subject is None:
            problems.append((StagedMeasurement.Flag.UNKNOWN_SUBJECT,
                             "Sportovec zatím neexistuje – při uložení se založí nový."))

        flag = problems[0][0] if problems else StagedMeasurement.Flag.OK
        message = " ".join(text for _, text in problems)

        staged.append(StagedMeasurement(
            batch=batch,
            row_number=row.row_number,
            subject_hint=row.subject_hint,
            subject_key=row.subject_key,
            subject=subject,
            protocol_code=row.protocol_code,
            protocol=row_protocol,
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

    # Údaje o osobách (jméno pro založení identity, identifikátory) se drží
    # v souhrnu jen do uložení nebo zrušení importu – pak se mažou.
    batch.summary = {
        "subjects": {
            key: {"hint": info["hint"], "ids": info["ids"], "attrs": info["attrs"],
                  "testu": len(info["runs"]),
                  "kod": matches[key][0].code if matches[key][0] else None,
                  "shoda": matches[key][1], "upozorneni": matches[key][2]}
            for key, info in subjects_in_file.items()
        },
        "runs": runs,
        "existujici_testy": len(existing_runs),
        "nestabilni_pokusy": unstable[:30],
        "nestabilnich_celkem": len(unstable),
    }


def _unstable_trials(rows, metrics) -> list[dict]:
    """
    Testy, kde se pokusy liší víc, než je u metriky obvyklé (CV nad mezí
    z katalogu). Ukáže se v náhledu – ještě v laboratoři jde pokus zopakovat.
    """
    from collections import defaultdict

    from apps.reports.results import trial_cv

    groups = defaultdict(list)
    info = {}
    for row in rows:
        metric = metrics.get(row.metric_code)
        if metric is None or metric.trial_cv_limit is None:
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
    staged = batch.staged.all()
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
    Účet s rozsahem po sportech nesmí importem uložit sportovce mimo rozsah
    ani založit nového (nový by neměl sport a vypadl by z každého rozsahu).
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
        parts.append(f"{len(outside)} sportovců mimo váš rozsah sportů")
    if new_keys:
        parts.append(f"{len(new_keys)} nových sportovců, které účet s omezeným rozsahem nezakládá")
    return ("Import nejde uložit: " + " a ".join(parts) + ". V náhledu je přiřaďte ke sportovcům "
            "ve svém rozsahu, nebo import předejte kolegovi s přístupem ke všem sportům.")


def assignment_choices(batch, user) -> list[dict]:
    """
    Sportovci ze souboru a koho jim lze v náhledu přiřadit.

    Nabízí se hlavně ten, kdo má ve dnech ze souboru naplánované testování
    (Týmové testování, schválená objednávka) – tak se export spáruje i se
    sportovcem, kterého VALD zná pod jinak napsaným jménem. Import spuštěný
    z testovacího dne předvybere jeho sportovce, pokud je to jednoznačné;
    import spuštěný z Týmového testování nabídne sportovce skupiny.
    """
    from apps.subjects.search import names_for

    summary = batch.summary or {}
    subjects_info = summary.get("subjects") or {}
    target = summary.get("cil") or {}
    skipped = set(summary.get("preskocit") or [])
    staged = batch.staged.all()
    dates = {}
    for key, day in staged.values_list("subject_key", "session_date").distinct():
        if day:
            dates.setdefault(key, set()).add(day)
    current = dict(staged.filter(subject__isnull=False)
                   .values_list("subject_key", "subject").distinct())

    all_days = set().union(*dates.values()) if dates else set()
    planned = list(TestSession.objects.filter(organization=batch.organization, date__in=all_days)
                   .select_related("subject"))
    target_subject = Subject.objects.filter(organization=batch.organization,
                                            pk=target.get("subject")).first()
    # skupina z Týmového testování: její sportovci jsou v nabídce hned za naplánovanými
    group = list(Subject.objects.filter(organization=batch.organization,
                                        pk__in=target.get("subjects") or []))
    pool = {s.subject for s in planned} | ({target_subject} if target_subject else set())
    pool |= set(Subject.objects.filter(pk__in=current.values())) | set(group)
    names = names_for(pool, user)
    group.sort(key=lambda s: (names.get(s.pk) or s.code).lower())

    def label(subject, day=None):
        name = names.get(subject.pk)
        text = f"{name} ({subject.code})" if name else subject.code
        return f"{text} – testování {day:%d.%m.}" if day else text

    unmatched = [k for k in subjects_info if k not in current]
    rows = []
    for key, info in subjects_info.items():
        options, seen = [], set()
        if key in current:
            subject = next(s for s in pool if s.pk == current[key])
            options.append((subject.pk, label(subject) + " – poznán automaticky"))
            seen.add(subject.pk)
        for session in planned:
            if session.date in dates.get(key, ()) and session.subject_id not in seen:
                options.append((session.subject_id, label(session.subject, session.date)))
                seen.add(session.subject_id)
        if target_subject and target_subject.pk not in seen:
            options.append((target_subject.pk, label(target_subject) + " – z testovacího dne"))
        for subject in group:
            if subject.pk not in seen:
                options.append((subject.pk, label(subject) + f" – skupina {target.get('skupina')}"
                                if target.get("skupina") else label(subject) + " – ze skupiny"))
                seen.add(subject.pk)

        selected, how = current.get(key), ""
        if selected is None:
            # Stejná jména v jiném pořadí („Prvni Ondřej“ × „Ondřej Prvni“) u někoho,
            # kdo má ten den naplánované testování – to je skoro jistě on.
            same = {pk for pk, _ in options if _tokens(names.get(pk, "")) == _tokens(info.get("hint"))}
            if len(same) == 1:
                selected, how = same.pop(), "jméno v jiném pořadí"
        if selected is None and target_subject and (len(subjects_info) == 1 or unmatched == [key]):
            selected, how = target_subject.pk, "nahráno z testovacího dne"
        rows.append({**info, "key": key, "options": options, "selected": selected,
                     "navrh": how, "preskocit": key in skipped})
    rows.sort(key=lambda r: (r["selected"] is not None, r.get("hint", "")))
    return rows


def _tokens(name) -> frozenset:
    from .adapters.vald import normalize_name

    return frozenset(normalize_name(name or "").split())


SKIP = "preskocit"   # volba v náhledu: tohoto sportovce ze souboru neimportovat


def skipped_keys(batch) -> set[str]:
    return set((batch.summary or {}).get("preskocit") or [])


def set_skipped(batch, keys) -> None:
    """Zapamatuje, kteří sportovci ze souboru se při uložení přeskočí."""
    summary = dict(batch.summary or {})
    if set(keys) != set(summary.get("preskocit") or []):
        summary["preskocit"] = sorted(keys)
        batch.summary = summary
        batch.save(update_fields=["summary"])


def apply_assignments(batch, assignments: dict, user) -> int:
    """
    Ruční přiřazení z náhledu: {klíč ze souboru: pk sportovce | None = nový
    | SKIP = neimportovat}. Přeskočený sportovec se při uložení vynechá
    i s hodnotami; soubor jde kdykoli nahrát znovu.
    """
    changed = 0
    allowed = Subject.objects.for_user(user) if user else Subject.objects.all()
    skipped = skipped_keys(batch)
    for key, value in assignments.items():
        if value == SKIP:
            skipped.add(key)
            continue
        skipped.discard(key)
        subject = allowed.filter(pk=value).first() if value else None
        if value and subject is None:
            continue
        changed += batch.staged.filter(subject_key=key).exclude(subject=subject).update(
            subject=subject)
    set_skipped(batch, skipped)
    return changed


def restrict_to_subject(batch, subject_id) -> set[str]:
    """„Načíst jen tohoto sportovce“: klíče všech ostatních ze souboru, které se přeskočí."""
    keys = set(batch.staged.values_list("subject_key", flat=True).distinct())
    mine = set(batch.staged.filter(subject_id=subject_id)
               .values_list("subject_key", flat=True).distinct())
    return keys - mine


def clear_personal_data(batch):
    """Po uložení nebo zrušení: pryč se jmény a identifikátory ze souhrnu."""
    summary = dict(batch.summary or {})
    subjects = summary.pop("subjects", {})
    summary.pop("subject_attrs", None)
    summary.pop("runs", None)
    summary.pop("nestabilni_pokusy", None)
    summary["sportovci_kody"] = sorted({i.get("kod") for i in subjects.values() if i.get("kod")})
    batch.summary = summary


@transaction.atomic
def commit_batch(batch, *, user, default_date=None, skip_out_of_range=False) -> dict:
    """
    Uloží zkontrolovaný staging do provozních tabulek.

    Hodnoty mimo věrohodný rozsah se ve výchozím stavu ULOŽÍ, jen se
    označí ``quality=OUT_OF_RANGE``. Mlčky zahazovat naměřená data je
    horší než je mít označená – chyba přístroje je taky informace.

    Test, který už v aplikaci je (stejná identifikace ve zdroji), se
    nezdvojí: chybějící hodnoty se doplní, změněné (VALD test přepočítal)
    se aktualizují.
    """
    if batch.status != ImportBatch.Status.PARSED:
        raise ImportError_("Import není ve stavu ke kontrole.")

    summary = batch.summary or {}
    subjects_info = summary.get("subjects", {})
    legacy_attrs = summary.get("subject_attrs", {})
    runs_info = summary.get("runs", {})
    result = {"sportovci": 0, "session": 0, "testy": 0, "hodnoty": 0,
              "aktualizovano": 0, "preskoceno": 0, "jmena_neulozena": 0}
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
    skipped = set(summary.get("preskocit") or [])
    result["preskoceni_sportovci"] = len({r.subject_key for r in rows if r.subject_key in skipped})
    rows = [r for r in rows if r.subject_key not in skipped]

    # 1) sportovci – existující doplnit o nové identifikátory, chybějící založit
    subjects: dict[str, Subject] = {}
    for row in rows:
        if row.subject_key in subjects:
            continue
        info = subjects_info.get(row.subject_key, {})
        if row.subject is not None:
            subject = row.subject
        else:
            subject = _create_subject(batch, row, info, legacy_attrs, result)
            result["sportovci"] += 1
        _learn_ids(subject, info.get("ids", {}))
        _fill_birth_date(subject, info.get("attrs", {}))
        subjects[row.subject_key] = subject

    # 2) testovací dny, provedení, pokusy
    sessions: dict[tuple, TestSession] = {}
    runs: dict[str, ProtocolRun] = {}
    run_is_existing: dict[str, bool] = {}
    existing_refs = {
        r.external_ref: r for r in ProtocolRun.objects.filter(
            session__organization=batch.organization,
            external_ref__in=[k for k in runs_info])
    } if runs_info else {}
    trials: dict[tuple, Trial] = {}
    touched: set[tuple] = set()

    def session_for(subject, day):
        key = (subject.pk, day)
        if key not in sessions:
            sessions[key], created = TestSession.objects.get_or_create(
                organization=batch.organization, subject=subject, date=day,
                defaults={"operator": user,
                          "note": f"Import: {batch.raw_file.original_name}"},
            )
            result["session"] += int(created)
        return sessions[key]

    new_measurements = []
    pending_updates = []
    for row in rows:
        if row.metric_id is None or row.protocol_id is None:
            result["preskoceno"] += 1
            continue
        if skip_out_of_range and row.flag == StagedMeasurement.Flag.OUT_OF_RANGE:
            result["preskoceno"] += 1
            continue
        day = row.session_date or default_date
        if day is None:
            result["preskoceno"] += 1
            continue
        subject = subjects[row.subject_key]

        run_key = row.run_key or f"bez-id:{subject.pk}:{day}:{row.protocol_id}"
        if run_key not in runs:
            if row.run_key and row.run_key in existing_refs:
                run, is_existing = existing_refs[row.run_key], True
            elif row.run_key:
                session = session_for(subject, day)
                conditions = runs_info.get(row.run_key, {}).get("conditions", {})
                # Test naplánovaný podle baterie (prázdné provedení) se vyplní,
                # místo aby vedle něj vzniklo druhé.
                run = planned_run(session, row.protocol)
                if run is not None:
                    run.started_at, run.external_ref = row.run_started_at, row.run_key
                    run.conditions = {**run.conditions, **conditions}
                    run.save(update_fields=["started_at", "external_ref", "conditions"])
                else:
                    run = ProtocolRun.objects.create(
                        session=session, protocol=row.protocol,
                        started_at=row.run_started_at, external_ref=row.run_key,
                        conditions=conditions,
                    )
                is_existing = False
                result["testy"] += 1
            else:
                # Zdroj bez identifikace testu (starý Excel): první provedení
                # protokolu toho dne, jinak nové. get_or_create by spadl, když
                # jich je víc (opakované měření).
                session = session_for(subject, day)
                run = (planned_run(session, row.protocol)
                       or session.protocol_runs.filter(protocol=row.protocol)
                       .order_by("started_at", "pk").first())
                created = run is None
                if created:
                    run = ProtocolRun.objects.create(session=session, protocol=row.protocol)
                is_existing = not created
                result["testy"] += int(created)
            runs[run_key], run_is_existing[run_key] = run, is_existing
            touched.add((run.session_id, run.protocol_id))
            if is_existing:
                for trial in run.trials.all():
                    trials[(run.pk, trial.number)] = trial

        run = runs[run_key]
        trial = trials.get((run.pk, row.trial_number))
        if trial is None:
            trial = Trial.objects.create(protocol_run=run, number=row.trial_number)
            trials[(run.pk, row.trial_number)] = trial

        quality = (Measurement.Quality.OUT_OF_RANGE
                   if row.flag == StagedMeasurement.Flag.OUT_OF_RANGE
                   else Measurement.Quality.OK)
        values = {"trial": trial, "metric_id": row.metric_id, "side": row.side,
                  "mode": row.mode, "speed": row.speed, "segment": row.segment}
        if run_is_existing[run_key]:
            pending_updates.append((values, row.value, quality))
        else:
            new_measurements.append(Measurement(**values, value=row.value, quality=quality))

    Measurement.objects.bulk_create(new_measurements, batch_size=1000)
    result["hodnoty"] += len(new_measurements)

    existing = {}
    if pending_updates:
        trial_ids = {values["trial"].pk for values, _, _ in pending_updates}
        for m in Measurement.objects.filter(trial_id__in=trial_ids):
            existing[(m.trial_id, m.metric_id, m.side, m.mode, m.speed, m.segment)] = m
    for values, value, quality in pending_updates:
        current = existing.get((values["trial"].pk, values["metric_id"], values["side"],
                                values["mode"], values["speed"], values["segment"]))
        if current is None:
            Measurement.objects.create(**values, value=value, quality=quality)
            result["hodnoty"] += 1
        elif current.value != value:
            current.value, current.quality = value, quality
            current.save(update_fields=["value", "quality"])
            result["aktualizovano"] += 1

    _mark_primary_runs(touched)
    # Odvozené ukazatele (DSI z CMJ a IMTP) podle nových hodnot.
    from apps.analytics.derived import recompute
    from apps.reports import auto as report_auto
    from apps.reports import services as report_services

    result["koncepty"] = []
    for session in (TestSession.objects.filter(pk__in={s for s, _ in touched})
                    .select_related("subject", "organization")):
        recompute(session)
        # koncept zprávy, který už den má, si přepočte nálezy podle nových hodnot
        report_services.data_changed(session)
        draft = report_auto.ensure_draft(session, user=user)
        if draft is not None:
            result["koncepty"].append(draft.report_number)

    batch.status = ImportBatch.Status.COMMITTED
    batch.summary = {**summary, "vysledek": result}
    clear_personal_data(batch)
    batch.save(update_fields=["status", "summary"])
    batch.purge_staging()
    return result


def _mark_primary_runs(pairs: set[tuple]):
    """
    Když se protokol ten den měřil víckrát, hodnotou dne je první měření.
    Další (třeba po zátěži) zůstávají jako opakovaná měření.
    """
    for session_id, protocol_id in pairs:
        same_day = list(ProtocolRun.objects.filter(session_id=session_id,
                                                   protocol_id=protocol_id)
                        .order_by("started_at", "created_at", "pk"))
        for index, run in enumerate(same_day):
            should = index == 0
            if run.is_primary != should:
                run.is_primary = should
                run.save(update_fields=["is_primary"])


def _learn_ids(subject, ids: dict):
    """Zapamatuje si, jak sportovce zná zdroj – příště ho pozná sám."""
    for system, value in ids.items():
        if value and system in SubjectExternalId.System.values:
            SubjectExternalId.objects.get_or_create(subject=subject, system=system,
                                                    value=str(value)[:128])


def _fill_birth_date(subject, attrs: dict):
    """Dřív založený sportovec bez data narození ho dostane z exportu, který ho má."""
    from datetime import date

    from django.conf import settings

    if not attrs.get("birth_date") or not settings.IDENTITY_ENCRYPTION_KEY:
        return
    identity = SubjectIdentity.objects.filter(subject=subject).first()
    if identity is not None and not identity.birth_date_enc:
        identity.set_birth_date(date.fromisoformat(attrs["birth_date"]))
        identity.save(update_fields=["birth_date_enc", "updated_at"])


def _create_subject(batch, row, info: dict, legacy_attrs: dict, result: dict) -> Subject:
    """
    Nový sportovec dostane pseudonymní kód. Jméno se uloží jen do šifrované
    identity (a jen když je nastavený šifrovací klíč); provozní tabulky
    nesou jen kód.
    """
    from django.conf import settings

    attrs = {**legacy_attrs.get(row.subject_key, {}), **info.get("attrs", {})}
    subject = Subject.objects.create(
        organization=batch.organization,
        code=_next_subject_code(batch.organization),
        source_key="" if info.get("ids") else row.subject_key,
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
