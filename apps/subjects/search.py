"""
Hledání klienta podle kódu nebo jména.

Jména jsou šifrovaná, takže je databáze neumí prohledat. Pro laboratoř
se stovkami klientů stačí jména dešifrovat v paměti a porovnat – je to
otázka milisekund. Jména vidí jen role, které na ně mají nárok; ostatní
hledají jen podle kódu.
"""

import unicodedata

from django.conf import settings
from django.db.models import Count, Exists, F, OuterRef, Subquery
from django.db.models.functions import Coalesce

from .models import Subject


def plain(text: str) -> str:
    """Text bez diakritiky malými písmeny – „Nováková“ → „novakova“ (pro hledání)."""
    text = unicodedata.normalize("NFD", text or "")
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn").lower()


_plain = plain


def _visible_identities(subjects, user):
    """Identity klientů, jejichž jména smí uživatel vidět (prázdné bez klíče)."""
    from .models import SubjectIdentity

    if not settings.IDENTITY_ENCRYPTION_KEY:
        return SubjectIdentity.objects.none()
    from .access import subject_ids_for

    qs = SubjectIdentity.objects.filter(subject__in=subjects)
    if not user.sees_identity and not user.is_superuser:
        allowed = subject_ids_for(user)
        if not allowed:
            return SubjectIdentity.objects.none()
        qs = qs.filter(subject_id__in=allowed)
    return qs


def names_for(subjects, user) -> dict[int, str]:
    """
    Jména klientů, která smí uživatel vidět: {pk: „Jméno Příjmení“}.
    Laboratoř všechna, klient svoje a dětí, trenér sdílených, výzkumník žádné.
    """
    names = {}
    for identity in _visible_identities(subjects, user):
        try:
            names[identity.subject_id] = identity.full_name
        except Exception:  # jiný klíč, poškozený záznam – radši kód než pád
            continue
    return names


def name_parts_for(subjects, user) -> dict[int, tuple[str, str]]:
    """{pk: (jméno, příjmení)} – pro hledání a řazení podle příjmení; stejná práva jako names_for."""
    parts = {}
    for identity in _visible_identities(subjects, user):
        try:
            parts[identity.subject_id] = (identity.first_name, identity.last_name)
        except Exception:  # jiný klíč, poškozený záznam – radši kód než pád
            continue
    return parts


def measured_days() -> dict:
    """
    Anotace klienta: kolik dnů se u něj měřilo a kdy naposledy. Den jen naplánovaný (zatím bez
    hodnot) se nepočítá – stejně jako na kartě klienta.
    """
    from apps.measurements.models import Measurement, TestSession

    days = TestSession.objects.filter(
        Exists(Measurement.objects.filter(trial__protocol_run__session=OuterRef("pk"))),
        subject=OuterRef("pk"))
    count = days.order_by().values("subject").annotate(n=Count("pk")).values("n")
    return {"pocet_mereni": Coalesce(Subquery(count), 0),
            "posledni_mereni": Subquery(days.order_by("-date").values("date")[:1])}


def annotate(subjects, user, *, limit: int | None = None, recent: bool = False) -> list:
    """
    Doplní ke klientům jméno k zobrazení, počet měření a poslední datum.
    ``subjects`` je queryset (ještě neoříznutý), ``recent`` řadí od
    naposledy měřených.
    """
    # Identita kvůli věku z přesného data narození – jedním dotazem, ne po řádcích.
    qs = subjects.select_related("identity").prefetch_related("products").annotate(
        **measured_days())
    if recent:
        qs = qs.order_by(F("posledni_mereni").desc(nulls_last=True), "code")
    rows = list(qs[:limit] if limit else qs)
    names = names_for(rows, user)
    for s in rows:
        s.jmeno = names.get(s.pk, "")
        s.zobrazeni = s.jmeno or s.code
    return rows


def search(user, query: str, *, limit: int | None = 8, base=None) -> list:
    """Klienti, jejichž kód nebo jméno obsahuje dotaz (bez ohledu na diakritiku); neaktivní na konci."""
    qs = (base if base is not None else Subject.objects.for_user(user)).select_related("sport")
    query = (query or "").strip()
    if not query:
        return annotate(qs.filter(is_active=True), user, limit=limit, recent=True)

    needle = _plain(query)
    by_code = set(qs.filter(code__icontains=query).values_list("pk", flat=True))
    by_name = {pk for pk, name in names_for(qs, user).items() if needle in _plain(name)}
    found = qs.filter(pk__in=by_code | by_name).order_by("-is_active", "code")
    return annotate(found, user, limit=limit)


def picker_options(subjects, user) -> list[dict]:
    """
    Klienti pro našeptávač (static/js/vyber_sportovce.js): „Příjmení Jméno (kód)“, na co chodí,
    a slova k hledání bez diakritiky. Jména jen ta, která účet smí vidět – ostatní jen pod kódem.
    """
    def words(text):
        return plain(text).replace("-", " ").split()

    subjects = list(subjects.select_related("sport", "team").prefetch_related("products"))
    parts = name_parts_for(subjects, user)
    options = []
    for subject in subjects:
        first, last = parts.get(subject.pk, ("", ""))
        name = " ".join(x for x in (last, first) if x)
        where = [subject.comes_for]
        if subject.category:
            where.append(subject.category)
        if subject.team_id:
            where.append(subject.team.name)
        options.append({
            "id": subject.pk, "label": f"{name} ({subject.code})" if name else subject.code,
            "kde": " · ".join(where), "jmeno": words(f"{first} {last}"), "prijmeni": words(last),
            "kod": plain(subject.code), "ostatni": words(" ".join(where)),
        })
    return sorted(options, key=lambda o: plain(o["label"]))


def label(items, user, subject=lambda item: item.subject) -> list:
    """
    Doplní k záznamům (testovací den, zpráva…) jméno klienta k zobrazení:
    ``item.jmeno`` je jméno, nebo kód, pokud jméno uživatel nevidí.
    """
    items = list(items)
    names = names_for([subject(i) for i in items], user)
    for item in items:
        s = subject(item)
        item.jmeno = names.get(s.pk) or s.code
    return items
