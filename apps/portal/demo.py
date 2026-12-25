"""Ukázkové účty pro veřejnou ukázku: portál (klient, rodič, trenér) a metodik."""

from django.conf import settings

from apps.core.models import Role, User

USERNAMES = ("klient", "rodic", "trener", "metodik")
OLD_USERNAME = "sportovec"      # účet klienta v ukázkách založených do 12/2026


def create_demo_accounts(org, password) -> list[str]:
    """
    Účty se stejným heslem jako admin: klient (FTVS-0001), rodič
    (zástupce FTVS-0002) a trenér (sdílení s 0001 a 0003, žádost u 0002).
    Jména jsou vymyšlená; bez šifrovacího klíče zůstanou jen kódy.

    Zakládá jen chybějící účty a na existující nesahá – jde pouštět při
    každé aktualizaci ukázky. Vrací jména nově založených účtů.
    """
    from apps.subjects import accounts
    from apps.subjects.models import Guardian, Subject, SubjectIdentity

    subjects = {s.code: s for s in Subject.objects.filter(
        organization=org, code__in=["FTVS-0001", "FTVS-0002", "FTVS-0003"])}
    if len(subjects) < 3:
        return []
    names = {"FTVS-0001": ("Jana", "Ukázková"), "FTVS-0002": ("Tomáš", "Ukázkový"),
             "FTVS-0003": ("Petra", "Vzorová")}
    for code, (first, last) in names.items():
        identity, _ = SubjectIdentity.objects.get_or_create(subject=subjects[code])
        if settings.IDENTITY_ENCRYPTION_KEY and not identity.first_name_enc:
            identity.set_names(first, last)
            identity.save()

    # ukázka založená dřív: účet klienta se přejmenuje, heslo i data zůstanou
    if not User.objects.filter(username="klient").exists():
        User.objects.filter(username=OLD_USERNAME, organization=org, role=Role.ATHLETE).update(
            username="klient", email="klient@example.cz")

    created = []

    def make(username, role, **extra):
        if User.objects.filter(username=username).exists():
            return None
        user = User(username=username, email=f"{username}@example.cz", organization=org,
                    role=role, **extra)
        user.set_password(password)
        user.save()
        created.append(username)
        return user

    if athlete := make("klient", Role.ATHLETE):
        identity = SubjectIdentity.objects.get(subject=subjects["FTVS-0001"])
        if identity.user_id is None:
            identity.user = athlete
            identity.save(update_fields=["user"])
    if parent := make("rodic", Role.ATHLETE):
        Guardian.objects.get_or_create(
            identity=SubjectIdentity.objects.get(subject=subjects["FTVS-0002"]), user=parent)
    if coach := make("trener", Role.COACH, first_name="Karel", last_name="Ukázkový"):
        by = User.objects.filter(username="klient").first() or coach
        for code in ("FTVS-0001", "FTVS-0003"):
            accounts.start_sharing(subjects[code], coach, by=by)
        accounts.request_sharing(subjects["FTVS-0002"], coach, by=coach)
    # Metodik: odpovídá za sport ukázkových klientů a za silovou plošinu, bez jmen.
    if methodologist := make("metodik", Role.METHODOLOGIST, first_name="Eva",
                             last_name="Metodička"):
        from apps.core import access

        profile = access.grant(methodologist, all_sports=False, all_families=False,
                               families=["force_plate"], configured=True)
        profile.sports.set({s.sport for s in subjects.values() if s.sport_id})
    return created
