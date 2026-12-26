"""
Vrátit zpět: import se odebere i se vším, co založil.

Každé uložení si zapíše, co v aplikaci vzniklo nebo se změnilo (``Journal``, jen čísla
záznamů). Vrácení to odebere: hodnoty, testy, testovací dny, nově založené klienty
i zapamatovaná čísla z přístroje – jinak by se dřívější omyl v přiřazení opakoval při každém
dalším souboru. Soubor pak zase čeká na odpověď a jde ho opravit nebo zahodit.

Nejde vrátit import, z jehož hodnot už je vydaná zpráva, ani import, jehož testy později změnil
jiný soubor. Když někdo v testech mezitím něco upravil ručně, aplikace se nejdřív zeptá.
"""

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from apps.analytics.derived import REF_PREFIX
from apps.core.sqlite import chunks
from apps.measurements.models import Measurement, ProtocolRun, TestSession, Trial
from apps.subjects import products
from apps.subjects.models import Subject, SubjectExternalId

from .models import ImportBatch


def _found(queryset, ids) -> list:
    """Záznamy podle čísel, po částech."""
    return [item for some in chunks(ids) for item in queryset.filter(pk__in=some)]


def _delete(queryset, ids) -> None:
    for some in chunks(ids):
        queryset.filter(pk__in=some).delete()


@dataclass
class Journal:
    """Co uložení importu založilo a změnilo. Drží se jako JSON v ``ImportBatch.journal``."""

    subjects: list = field(default_factory=list)       # nově založení klienti
    ids: list = field(default_factory=list)            # zapamatovaná čísla a podoby jmen
    births: list = field(default_factory=list)         # komu doplnil datum narození
    sessions: list = field(default_factory=list)       # nové testovací dny
    runs: list = field(default_factory=list)           # nové testy
    filled: list = field(default_factory=list)         # [test, čas, označení, podmínky] před vyplněním
    trials: list = field(default_factory=list)         # nové pokusy v testech, které už tu byly
    values: list = field(default_factory=list)         # nové hodnoty v nich
    changed: list = field(default_factory=list)        # [hodnota, dřívější číslo, dřívější kvalita]
    touched: list = field(default_factory=list)        # testy, které už tu byly a import je měnil
    primary: list = field(default_factory=list)        # [test, byl před uložením hlavní]
    reports: list = field(default_factory=list)        # rozepsané zprávy, které se připravily samy
    products: list = field(default_factory=list)       # [klient, produkt] doplněné na jeho kartu
    prints: dict = field(default_factory=dict)         # otisky testů po uložení (ruční úpravy)

    def seal(self, runs) -> dict:
        """Doplní otisky testů a vrátí podobu k uložení."""
        self.prints = {str(pk): text for pk, text in fingerprints(runs).items()}
        return asdict(self)

    @classmethod
    def of(cls, batch) -> "Journal | None":
        return cls(**batch.journal) if batch.journal else None

    @property
    def all_runs(self) -> set:
        return {*self.runs, *(item[0] for item in self.filled), *self.touched}


def fingerprints(run_ids) -> dict[int, str]:
    """Otisk hodnot, platnosti pokusů a RPE každého testu – pozná se podle něj ruční úprava."""
    parts: dict[int, list] = {pk: [] for pk in run_ids}
    for some in chunks(parts):
        for row in (Trial.objects.filter(protocol_run__in=some)
                    .values_list("protocol_run_id", "number", "is_valid")):
            parts[row[0]].append(f"p{row[1]}{int(row[2])}")
        for row in (Measurement.objects.filter(trial__protocol_run__in=some).values_list(
                "trial__protocol_run_id", "trial__number", "metric_id", "side", "mode", "speed",
                "segment", "value")):
            parts[row[0]].append("|".join(str(v) for v in row[1:]))
        for run, response in (ProtocolRun.objects.filter(pk__in=some, responses__isnull=False)
                              .values_list("pk", "responses")):
            parts[run].append(f"rpe{response}")
    return {pk: hashlib.md5("\n".join(sorted(items)).encode(), usedforsecurity=False)
            .hexdigest()[:16] for pk, items in parts.items()}


@dataclass
class Check:
    """Jde import vrátit? ``blockers`` ne, ``warnings`` ano, ale člověk to musí potvrdit."""

    blockers: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def possible(self) -> bool:
        return not self.blockers


def check(batch, user) -> Check:
    """Co brání vrácení importu a o co by se vrácením přišlo."""
    from apps.reports.models import Report

    out = Check()
    if batch.status != ImportBatch.Status.COMMITTED:
        out.blockers.append("Tenhle soubor není uložený.")
        return out
    journal = Journal.of(batch)
    if journal is None:
        out.blockers.append("Starší import si nezapsal, co založil, takže ho vrátit nejde. Chybnou "
                            "hodnotu opravte přímo v testu.")
        return out
    runs = _found(ProtocolRun.objects.select_related("session__subject", "protocol"),
                  journal.all_runs)
    sessions = {s.pk for s in _found(TestSession.objects.all(),
                                     {run.session_id for run in runs} | set(journal.sessions))}
    seen = {s.pk for s in _found(TestSession.objects.for_user(user), sessions)}
    if sessions - seen:
        out.blockers.append("V souboru jsou i klienti, které váš účet nevidí. Vrátit ho může "
                            "kolega, který vidí všechny.")
        return out
    released = sorted({number for some in chunks(sessions)
                       for number in Report.objects.filter(session__in=some)
                       .exclude(status=Report.Status.DRAFT)
                       .values_list("report_number", flat=True)})
    if released:
        out.blockers.append(
            f"Z těchto hodnot už je vydaná zpráva {', '.join(released[:3])}"
            f"{' a další' if len(released) > 3 else ''}, proto soubor vrátit nejde. Opravte "
            "hodnotu přímo v testu a zprávu vydejte v nové verzi.")
    if later := _later(batch, journal):
        out.blockers.append(f"Stejné testy pak doplnil soubor {later.raw_file.original_name}. "
                            "Vraťte nejdřív ten.")
    if written := _written_drafts(journal, sessions):
        out.warnings.append(f"Rozepsaná zpráva {', '.join(written[:3])}"
                            f"{' a další' if len(written) > 3 else ''} se smaže i s textem, "
                            "který do ní někdo napsal.")
    now = fingerprints([run.pk for run in runs])
    edited = [run for run in runs if now[run.pk] != journal.prints.get(str(run.pk))]
    if edited:
        from apps.subjects.search import names_for

        names = names_for({run.session.subject for run in edited}, user)
        who = [f"{names.get(run.session.subject_id) or run.session.subject.code} "
               f"({run.protocol.name})" for run in edited]
        out.warnings.append("Od uložení v těchhle testech někdo něco upravil nebo doplnil: "
                            f"{', '.join(who[:5])}{' a další' if len(who) > 5 else ''}. "
                            "Vrácením o tyhle úpravy přijdete.")
    return out


def _written_drafts(journal, sessions) -> list[str]:
    """Rozepsané zprávy s něčí prací, které vrácením zmizí (dnu nezbudou hodnoty)."""
    from apps.reports.models import Report

    kept = _kept_days(journal, sessions)
    return sorted({report.report_number for some in chunks(sessions)
                   for report in Report.objects.filter(session__in=some,
                                                       status=Report.Status.DRAFT)
                   if (report.pk in journal.reports or report.session_id not in kept)
                   and (report.summary_edited or report.custom_note.strip() or report.adjustments
                        or report.conclusion or report.advice is not None
                        or report.edit_steps)})        # cokoliv změněného na stránce zprávy


def _kept_days(journal, sessions) -> set[int]:
    """Dny, ve kterých po vrácení nějaké naměřené hodnoty zůstanou."""
    runs, values = {*journal.runs, *(item[0] for item in journal.filled)}, set(journal.values)
    return {session for some in chunks(sessions)
            for pk, run, session in Measurement.objects.filter(
                trial__protocol_run__session__in=some)
            .exclude(trial__protocol_run__external_ref__startswith=REF_PREFIX)
            .values_list("pk", "trial__protocol_run_id", "trial__protocol_run__session_id")
            if run not in runs and pk not in values}


def _later(batch, journal):
    """Novější uložený import, který měnil některý ze stejných testů."""
    runs = journal.all_runs
    for other in (ImportBatch.objects.filter(organization=batch.organization,
                                             status=ImportBatch.Status.COMMITTED,
                                             committed_at__gt=batch.committed_at)
                  .exclude(pk=batch.pk).select_related("raw_file").order_by("-committed_at")):
        theirs = Journal.of(other)
        if theirs is not None and runs & theirs.all_runs:
            return other
    return None


@transaction.atomic
def undo(batch, *, user) -> dict:
    """
    Odebere z aplikace všechno, co import přinesl, a soubor vrátí mezi čekající. Volá se až po
    ``check`` bez překážek. Vrací, co se odebralo (do hlášky a auditu).
    """
    from . import review, services

    batch = ImportBatch.objects.select_for_update().get(pk=batch.pk)
    journal = Journal.of(batch)
    if batch.status != ImportBatch.Status.COMMITTED or journal is None:
        raise services.ImportError_("Tenhle soubor vrátit nejde.")
    result = {"testy": 0, "hodnoty": 0, "dny": 0, "klienti": 0}
    affected = {(run.session_id, run.protocol_id)
                for run in _found(ProtocolRun.objects.all(), journal.all_runs)}

    result["hodnoty"] += _restore_updated(journal)
    result["hodnoty"] += _empty_filled(journal)
    for some in chunks(journal.runs):
        result["hodnoty"] += Measurement.objects.filter(trial__protocol_run__in=some).count()
    result["testy"] = len(journal.runs) + len(journal.filled)
    _delete(ProtocolRun.objects.all(), journal.runs)
    _restore_primary(journal, affected)
    result["dny"] = _clean_days({session for session, _ in affected}, journal)
    result["klienti"] = _forget_people(journal)
    products.forget([tuple(pair) for pair in journal.products])

    batch.status, batch.committed_at = ImportBatch.Status.PARSED, None
    cil = (batch.summary or {}).get("cil")
    batch.summary, batch.journal = {"cil": cil} if cil else {}, {}
    batch.save(update_fields=["status", "committed_at", "summary", "journal", "updated_at"])
    try:
        services.read_again(batch, user=user)
    except services.ImportError_:         # soubor na disku už není: vrátit jde, znovu číst ne
        batch.status = ImportBatch.Status.CANCELLED
        batch.save(update_fields=["status"])
        return result
    batch.summary = {**batch.summary, "vraceno": timezone.now().isoformat()}
    batch.save(update_fields=["summary"])
    if batch.status == ImportBatch.Status.PARSED:
        review.remember(review.build(batch, user))        # do seznamu: proč zase čeká
    return result


def _restore_updated(journal) -> int:
    """Testy, které tu byly už dřív: nové hodnoty pryč, změněné zpátky na dřívější číslo."""
    for pk, value, quality in journal.changed:
        Measurement.objects.filter(pk=pk).update(value=value, quality=quality)
    _delete(Measurement.objects.all(), journal.values)
    _delete(Trial.objects.filter(measurements__isnull=True), journal.trials)
    return len(journal.values) + len(journal.changed)


def _empty_filled(journal) -> int:
    """Naplánované testy, které import vyplnil, zůstanou – zase prázdné."""
    count = 0
    for pk, started, ref, conditions in journal.filled:
        run = ProtocolRun.objects.filter(pk=pk).first()
        if run is None:
            continue
        values = Measurement.objects.filter(trial__protocol_run=run)
        count += values.count()
        values.delete()
        _delete(Trial.objects.filter(protocol_run=run), journal.trials)
        run.started_at = datetime.fromisoformat(started) if started else None
        run.external_ref, run.conditions = ref, conditions
        run.save(update_fields=["started_at", "external_ref", "conditions"])
    return count


def _restore_primary(journal, affected: set) -> None:
    """Které měření dne je hlavní: jak to bylo před uložením; když to nevychází, podle pravidla."""
    from . import services

    for pk, was in journal.primary:
        ProtocolRun.objects.filter(pk=pk).update(is_primary=was)
    unclear = set()
    for session, protocol in affected:
        flags = list(ProtocolRun.objects.filter(session=session, protocol=protocol)
                     .values_list("is_primary", flat=True))
        if flags and sum(flags) != 1:
            unclear.add((session, protocol))
    services.mark_primary_runs(unclear)


def _clean_days(session_ids, journal) -> int:
    """Přepočítá dny, kterých se vrácení týká, a prázdné nově založené smaže."""
    from apps.analytics.derived import recompute
    from apps.measurements import removal
    from apps.reports import services as reports
    from apps.reports.auto import session_complete
    from apps.reports.models import Report

    removed = 0
    for session in _found(TestSession.objects.all(), session_ids | set(journal.sessions)):
        recompute(session)
        measured = Measurement.objects.filter(trial__protocol_run__session=session).exists()
        for draft in session.reports.filter(status=Report.Status.DRAFT):
            # Rozepsaná zpráva bez jediné hodnoty nemá o čem být (vydanou by zachytil check);
            # a ta, která se připravila sama, až soubor den doplnil, teď zase připravená není.
            if not measured or (draft.pk in journal.reports and not session_complete(session)):
                reports.delete_draft(draft, by_hand=False)
        if (session.pk in journal.sessions and not session.protocol_runs.exists()
                and not removal.session_blockers(session)):
            session.delete()
            removed += 1
        elif measured:
            reports.data_changed(session)
    return removed


def _forget_people(journal) -> int:
    """Zapamatovaná čísla a podoby jmen pryč; noví klienti pryč, pokud o nich nic dalšího není."""
    from apps.subjects.services import SubjectError, blockers, delete_subject

    _delete(SubjectExternalId.objects.all(), journal.ids)
    for subject in _found(Subject.objects.select_related("identity"), journal.births):
        identity = getattr(subject, "identity", None)
        if identity is not None:
            identity.set_birth_date(None)
            identity.save(update_fields=["birth_date_enc", "updated_at"])
    removed = 0
    for subject in _found(Subject.objects.all(), journal.subjects):
        used = (blockers(subject) or subject.sessions.exists() or subject.consents.exists()
                or subject.goals.exists() or subject.external_exams.exists())
        if used:
            continue                      # někdo s klientem mezitím pracuje – zůstane
        try:
            delete_subject(subject)
        except SubjectError:
            continue
        removed += 1
    return removed
