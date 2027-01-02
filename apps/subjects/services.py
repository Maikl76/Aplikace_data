"""
Ruční založení a úprava klienta v aplikaci.

Jméno, datum narození a kontakt jdou do šifrované identity, provozní
záznam nese jen kód, sport, kategorii a rok narození. Navíc se uloží
otisky jména (a jména s datem narození), aby ho pozdější export z VALD
nebo jiného přístroje poznal a nezaložil podruhé.
"""

from functools import partial

from django.db import transaction
from django.utils import timezone

from .models import Consent, Sport, Subject, SubjectExternalId, SubjectIdentity

# Souhlasy, které se nabízejí ve formuláři (genetika a mikrobiom se tu nesbírají).
FORM_CONSENTS = [Consent.Scope.TESTING, Consent.Scope.LONGITUDINAL,
                 Consent.Scope.REPORT_HANDOVER, Consent.Scope.RESEARCH]


def _tokens(text: str) -> frozenset:
    from apps.ingest.adapters.vald import normalize_name

    return frozenset(normalize_name(text).split())


def find_duplicates(organization, first_name, last_name, birth_date, *, exclude=None):
    """
    Klienti se stejným jménem (pořadí slov a diakritika nehrají roli).

    Vrací (stejné jméno i datum narození, jen stejné jméno). U klienta
    bez uloženého data narození se porovná aspoň rok.
    """
    wanted = _tokens(f"{first_name} {last_name}")
    exact, same_name = [], []
    identities = (SubjectIdentity.objects.filter(subject__organization=organization)
                  .select_related("subject"))
    if exclude is not None:
        identities = identities.exclude(subject=exclude)
    for identity in identities:
        try:
            if _tokens(identity.full_name) != wanted:
                continue
            birth = identity.birth_date
        except Exception:  # jiný klíč, poškozený záznam
            continue
        subject = identity.subject
        if birth == birth_date or (birth is None and subject.birth_year == birth_date.year):
            exact.append(subject)
        else:
            same_name.append(subject)
    return exact, same_name


def _sport(organization, data):
    if name := (data.get("new_sport") or "").strip():
        from django.utils.text import slugify

        sport = Sport.objects.filter(organization=organization, name__iexact=name).first()
        if sport:
            return sport
        code, base, n = slugify(name)[:32] or "sport", slugify(name)[:29] or "sport", 2
        while Sport.objects.filter(organization=organization, code=code).exists():
            code, n = f"{base}-{n}", n + 1
        return Sport.objects.create(organization=organization, name=name, code=code)
    return data.get("sport")


def _learn_name(subject, first_name, last_name, birth_date):
    from apps.ingest.adapters.vald import identity_ids

    for system, value in identity_ids(f"{first_name} {last_name}", birth_date).items():
        SubjectExternalId.objects.get_or_create(subject=subject, system=system, value=value)


def _consents(subject, data):
    wanted, today = set(data.get("consents", [])), timezone.localdate()
    valid = [c for c in subject.consents.all() if c.is_valid]
    for scope in FORM_CONSENTS:
        granted = [c for c in valid if c.scope == scope]
        if scope in wanted and not granted:
            Consent.objects.create(subject=subject, scope=scope, granted_on=today,
                                   note="zadáno v aplikaci")
        elif scope not in wanted:
            for consent in granted:         # může jich být víc (i z objednávky)
                consent.revoked_on = today
                consent.save(update_fields=["revoked_on", "updated_at"])
    if data.get("consent_document"):
        _attach_document(subject, data["consent_document"])


def _attach_document(subject, upload):
    """
    Jeden podepsaný papír platí pro všechny zaškrtnuté souhlasy. Přiloží se k těm, které dokument
    ještě nemají; když ho mají všechny, nový ho nahradí (oprava špatného skenu).
    """
    valid = [c for c in subject.consents.filter(scope__in=FORM_CONSENTS) if c.is_valid]
    first, *others = [c for c in valid if not c.document] or valid
    old = {c.document.name for c in (first, *others) if c.document}
    first.document.save(f"{subject.code}-{upload.name}", upload)
    for consent in others:
        consent.document = first.document.name
        consent.save(update_fields=["document", "updated_at"])
    for name in old:
        if not Consent.objects.filter(document=name).exists():
            transaction.on_commit(partial(first.document.storage.delete, name))


def _apply_profile(subject, organization, data):
    """Údaje bez identity: sport, tým, pohlaví, kategorie, úroveň, strana, poznámka."""
    subject.sport = _sport(organization, data)
    team = data.get("team")
    subject.team = team if team is not None and team.sport_id == subject.sport_id else None
    subject.sex = data["sex"]
    if data.get("birth_date"):
        subject.birth_year = data["birth_date"].year
    subject.category = data.get("category", "").strip()
    subject.level = data["level"]
    subject.dominant_side = data.get("dominant_side", "")
    subject.note = data.get("note", "").strip()
    subject.save()
    if "products" in data:
        subject.products.set(data["products"])


def _apply(subject, identity, organization, data):
    _apply_profile(subject, organization, data)

    from . import crypto

    identity.subject = subject
    identity.set_names(data["first_name"].strip(), data["last_name"].strip())
    identity.set_birth_date(data["birth_date"])
    identity.email_enc = crypto.encrypt(data.get("email", "").strip())
    identity.phone_enc = crypto.encrypt(data.get("phone", "").strip())
    identity.save()
    _learn_name(subject, data["first_name"].strip(), data["last_name"].strip(),
                data["birth_date"])
    _consents(subject, data)


def choices_for(user, subject=None) -> dict:
    """
    Z čeho jde klientovi vybrat sport, tým a produkt. Účet, který vidí klienty podle produktu, je
    vidí s jakýmkoli sportem, proto vybírá ze všech – jinak by úprava jiného údaje sport smazala.
    """
    from apps.catalog.models import TestKind
    from apps.core import access

    from .models import Team

    scope = access.scope(user)
    sports, teams = Sport.objects.for_user(user), Team.objects.for_user(user)
    organization = subject.organization if subject is not None else user.organization
    if scope is not None and scope.products:
        sports = Sport.objects.filter(organization=organization)
        teams = Team.objects.filter(organization=organization)
    has = subject.products.all() if subject is not None else ()
    return {"sports": sports.order_by("name"),
            "teams": teams.select_related("sport").order_by("name"),
            "products": TestKind.measured(also=has)}


def preset_for(user) -> dict:
    """Nový klient účtu, který vidí jediný sport nebo produkt: rovnou s ním."""
    from apps.core import access

    scope = access.scope(user)
    if scope is None or scope.teams or len(scope.sports) + len(scope.products) != 1:
        return {}
    return {"sport": next(iter(scope.sports))} if scope.sports else {
        "products": list(scope.products)}


def may_create(user) -> bool:
    """
    Nového klienta založí účet s oprávněním Klienti, který vidí jména (zadává se jméno
    a duplicity se hlídají podle něj). Podle toho se nabízí odkaz „Založit nového klienta“.
    """
    from apps.core import access

    return access.can(user, "subjects_edit") and user.sees_identity


def has_name(subject) -> bool:
    """Má klient uložené jméno? Klient z importu bez jmen je vedený jen pod kódem."""
    identity = SubjectIdentity.objects.filter(subject=subject).first()
    return identity is not None and bool(identity.first_name_enc or identity.last_name_enc)


@transaction.atomic
def create_subject(organization, data) -> Subject:
    from apps.ingest.services import _next_subject_code

    subject = Subject(organization=organization, code=_next_subject_code(organization))
    _apply(subject, SubjectIdentity(), organization, data)
    return subject


@transaction.atomic
def update_subject(subject, data) -> Subject:
    identity = SubjectIdentity.objects.filter(subject=subject).first() or SubjectIdentity()
    _apply(subject, identity, subject.organization, data)
    return subject


@transaction.atomic
def update_profile(subject, data) -> Subject:
    """Úprava účtem bez oprávnění ke jménům: identita (jméno, narození, kontakty) zůstane."""
    _apply_profile(subject, subject.organization, data)
    _consents(subject, data)
    return subject


def initial(subject, *, identity: bool = True) -> dict:
    """Hodnoty pro formulář úprav (dešifrovaná identita jen s oprávněním ke jménům)."""
    data = {"sport": subject.sport_id, "team": subject.team_id, "sex": subject.sex,
            "products": [kind.pk for kind in subject.products.all()],
            "category": subject.category,
            "level": subject.level, "dominant_side": subject.dominant_side,
            "note": subject.note,
            "consents": [c.scope for c in subject.consents.all() if c.is_valid]}
    found = SubjectIdentity.objects.filter(subject=subject).first() if identity else None
    if found is not None:
        data.update(first_name=found.first_name, last_name=found.last_name,
                    birth_date=found.birth_date, email=found.email, phone=found.phone)
    return data


# ---------------------------------------------------------------------------
# Deaktivace, smazání a anonymizace
# ---------------------------------------------------------------------------

class SubjectError(Exception):
    """Akci s klientem nejde provést – uživatel se musí dozvědět proč."""


def blockers(subject) -> list[str]:
    """Co klient má a smazáním by se ztratilo; prázdný seznam = založený omylem, smazat jde."""
    from apps.measurements.removal import session_blockers

    out = []
    if any(session_blockers(session) for session in subject.sessions.all()):
        out.append("naměřená data")
    if subject.reports.exists() or subject.team_reports.exists():
        out.append("zprávu")
    if subject.genetic_samples.exists():
        out.append("genetický výsledek")
    if subject.questionnaire_responses.filter(session__isnull=True).exists():
        out.append("vyplněný dotazník")
    return out


def set_active(subject, active: bool) -> None:
    subject.is_active = active
    subject.save(update_fields=["is_active"])


@transaction.atomic
def delete_subject(subject) -> None:
    """
    Smazání – jen klient bez měření, zpráv a genetiky (třeba založený omylem), i s testovacími
    dny, do kterých nikdo nic nezapsal. Longitudinální data se nesmí ztratit omylem; s daty jen
    deaktivace nebo anonymizace.
    """
    if has := blockers(subject):
        raise SubjectError(f"Klienta {subject.code} nelze smazat – má {', '.join(has)}. "
                           f"Použijte deaktivaci, nebo anonymizaci (výmaz osobních údajů "
                           f"podle GDPR).")
    from apps.measurements.removal import delete_session

    from . import accounts

    for session in subject.sessions.all():
        delete_session(session)
    users = accounts.account_users(subject)
    for consent in subject.consents.all():
        if consent.document:
            consent.document.delete(save=False)
    subject.delete()
    accounts.deactivate_orphans(users)


@transaction.atomic
def anonymize(subject) -> list[str]:
    """
    Výmaz osobních údajů (GDPR): jméno, datum narození, kontakt, údaje
    z objednávek, identifikátory v přístrojích a podepsané dokumenty. Měření
    a zprávy zůstanou pod pseudonymním kódem – už je k člověku nic nepřiřadí.
    Jméno zmizí i z vydaných zpráv, jejich PDF a z poznámek (erase.py).
    Vrací, co se smazalo (pro záznam a hlášku).
    """
    from apps.booking.models import BookingRequest, Participant
    from apps.booking.services import forget_note
    from apps.ingest.models import StagedMeasurement

    from . import accounts, erase
    from .models import Sharing

    done = []
    users = accounts.account_users(subject)
    participants = list(Participant.objects.filter(subject=subject)
                        .select_related("request", "session"))
    for participant in participants:
        forget_note(participant)
    # napřed texty: jakmile zmizí identita, není podle čeho jméno poznat
    reports, notes = erase.forget_name(subject, erase.Names(subject.code, *_names(
        subject, participants)))
    if SubjectIdentity.objects.filter(subject=subject).delete()[0]:
        done.append("jméno, datum narození a kontakt")
    if reports:
        done.append(f"jméno ve zprávách ({reports})")
    if notes:
        done.append(f"jméno v poznámkách ({notes})")
    if accounts.deactivate_orphans(users):
        done.append("účet klienta / zástupce (vypnut)")
    if subject.sharings.filter(status=Sharing.Status.ACTIVE).update(
            status=Sharing.Status.REVOKED, decided_at=timezone.now()):
        done.append("sdílení s trenérem (odvoláno)")
    if subject.external_ids.all().delete()[0] or subject.source_key:
        done.append("identifikátory v přístrojích a otisky jména")
    if participants:
        Participant.objects.filter(subject=subject).update(
            first_name_enc="", last_name_enc="", birth_date_enc="", injury_enc="")
        # Objednávka jen pro tohoto člověka: kontakt a poznámka patří jemu.
        alone = [p.request_id for p in participants
                 if not Participant.objects.filter(request_id=p.request_id)
                 .exclude(subject=subject).exists()]
        BookingRequest.objects.filter(pk__in=alone).update(
            contact_name_enc="", email_enc="", phone_enc="", goal_note="")
        done.append("údaje z objednávek")
    if StagedMeasurement.objects.filter(subject=subject).exclude(subject_hint="").update(
            subject_hint="", subject_key=""):
        done.append("jméno v rozpracovaných importech")
    documents = [c for c in subject.consents.all() if c.document]
    for consent in documents:
        consent.document.delete(save=False)
        consent.save(update_fields=["document"])
    if documents:
        done.append("podepsané dokumenty souhlasů")
    subject.source_key = ""
    raw = raw_files_with(subject)
    if raw:
        done.append(f"POZOR: {raw} původních souborů z přístrojů obsahuje jméno dál – "
                    f"nemění se (jsou v nich i další klienti); je-li třeba, smažte je ručně")
    subject.note = f"Osobní údaje vymazány {timezone.localdate():%d.%m.%Y} (anonymizace)."
    subject.is_active = False
    subject.save(update_fields=["source_key", "note", "is_active"])
    return done


def _names(subject, participants) -> list[tuple[str, str]]:
    """Jména, pod kterými klienta zná karta a objednávky: [(jméno, příjmení)]."""
    out = []
    identity = SubjectIdentity.objects.filter(subject=subject).first()
    for source in (identity, *participants):
        try:
            if source is not None:
                out.append((source.first_name, source.last_name))
        except Exception:  # bez klíče nebo jiný klíč – jméno nejde přečíst
            continue
    return out


def raw_files_with(subject) -> int:
    """Původní exporty z přístrojů, ve kterých klient je (jméno v nich zůstává)."""
    from django.db.models import Q

    from apps.measurements.models import RawFile

    return (RawFile.objects.filter(Q(import_batches__staged__subject=subject)
                                   | Q(protocol_run__session__subject=subject))
            .distinct().count())
