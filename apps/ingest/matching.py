"""
Kdo to je? Rozpoznání klientů ze souboru.

Sama aplikace rozhodne jen tam, kde se nemůže splést: číslo klienta v přístroji, jméno s datem
narození, nebo jméno u někoho, kdo má ten den naplánované testování. Jinde se zeptá a nabídne
podobné klienty (překlep, prohozené jméno). Jmenovec s jiným datem narození ani cizí jméno pod
známým číslem nikdy nejsou automatická shoda – hodnoty by se zapsaly někomu jinému a aplikace by
si to zapamatovala i pro příště.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher

from apps.measurements.models import TestSession
from apps.subjects.models import Subject, SubjectExternalId

SIMILAR = 0.8              # od téhle podobnosti jmen se klient nabídne
SIMILAR_SAME_BIRTH = 0.45  # se stejným datem narození stačí méně (jiné křestní jméno, provdání)
OFFERED = 3
NEW, SKIP = "novy", "preskocit"
System = SubjectExternalId.System
DEVICE_IDS = (System.VALD, System.DEVICE)
TITLES = {"bc", "csc", "dis", "doc", "ing", "judr", "mba", "mgr", "mudr", "paeddr", "phd", "phdr",
          "prof", "rndr", "arch"}


def tokens(name: str) -> frozenset:
    """Slova jména bez diakritiky, čárek a titulů – na pořadí nezáleží („Novák, Jan“)."""
    from .adapters.vald import normalize_name

    words = re.split(r"[\W_]+", normalize_name(name or ""))
    return frozenset(w for w in words if w and w not in TITLES)


def similarity(a: frozenset, b: frozenset) -> float:
    """Podobnost dvou jmen 0–1: průměr nejlepších shod slov, delší slovo váží víc."""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    small, large = sorted((a, b), key=len)
    if len(small) > 1 and small < large:
        return 0.95                               # jedno jméno navíc (prostřední, dvojité příjmení)
    if len(small) == 1 and len(large) > 1:
        return 0.6 if small < large else 0.0      # jen příjmení nebo jen křestní – málo na shodu
    total = weight = 0.0
    rest = set(large)
    for word in sorted(small, key=len, reverse=True):
        best = max(rest, key=lambda other: SequenceMatcher(None, word, other).ratio())
        total += SequenceMatcher(None, word, best).ratio() * len(word)
        weight += len(word)
        rest.discard(best)
    return total / weight


@dataclass
class Candidate:
    """Klient, kterého aplikace k osobě ze souboru nabízí."""

    subject: Subject
    name: str
    why: str
    score: float
    names: float = 0.0                 # podobnost jmen
    same_birth: bool | None = None     # None = datum narození u jednoho z nich chybí


@dataclass
class Person:
    """Jedna osoba ze souboru: koho v ní aplikace poznala, nebo koho nabízí."""

    key: str
    hint: str
    words: frozenset = frozenset()     # slova jména; prázdné, když soubor jméno nemá (jen číslo)
    birth: date | None = None
    days: list = field(default_factory=list)
    tests: int = 0
    subject: Subject | None = None
    name: str = ""                     # jak se poznaný klient jmenuje v aplikaci
    sure: bool = False
    why: str = ""
    candidates: list[Candidate] = field(default_factory=list)
    choice: str = ""                   # předvolená odpověď: číslo klienta, NEW, SKIP, nebo nic
    outside: bool = False              # známý klient, kterého účet nemá ve svém rozsahu


class Directory:
    """Klienti pracoviště připravení na porovnání: jména, data narození, kdo má kdy testování."""

    def __init__(self, organization, user):
        from apps.subjects.search import names_for

        everyone = list(Subject.objects.filter(organization=organization)
                        .select_related("sport", "identity"))
        self.all = {s.pk: s for s in everyone}
        visible = (Subject.objects.for_user(user).filter(organization=organization)
                   .values_list("pk", flat=True) if user is not None else self.all)
        self.visible = set(visible)
        # Jména k nabídce jen ta, která účet smí vidět; bez nich zbývá hledání podle kódu.
        self.names = names_for(everyone, user) if user is not None else {}
        self.tokens = {pk: tokens(name) for pk, name in self.names.items()}
        self.by_word: dict[str, set] = defaultdict(set)
        for pk, words in self.tokens.items():
            for word in words:
                self.by_word[word[:3]].add(pk)
        self.by_birth: dict[date, set] = defaultdict(set)
        for s in everyone:
            if s.birth_date:
                self.by_birth[s.birth_date].add(s.pk)
        self.planned: dict[date, set] = {}
        self.organization = organization

    def label(self, subject) -> str:
        return self.names.get(subject.pk) or subject.code

    def plan(self, days) -> set:
        """Klienti, kteří mají v některý z dnů založené testování."""
        missing = [d for d in days if d not in self.planned]
        if missing:
            self.planned.update({d: set() for d in missing})
            for day, pk in TestSession.objects.filter(
                    organization=self.organization, date__in=missing).values_list(
                    "date", "subject_id"):
                self.planned[day].add(pk)
        return set().union(*(self.planned[d] for d in days)) if days else set()

    def near(self, words: frozenset, birth: date | None) -> set:
        """Klienti, u kterých má smysl jména porovnávat (společný začátek slova, datum narození)."""
        found = set(self.by_birth.get(birth, ())) if birth else set()
        for word in words:
            found |= self.by_word.get(word[:3], set())
        return found


def same_birth(subject, birth: date | None) -> bool | None:
    """Sedí datum narození? None = u jednoho z nich chybí. Bez data v aplikaci se srovná rok."""
    if birth is None:
        return None
    if subject.birth_date:
        return subject.birth_date == birth
    if subject.birth_year:
        return None if subject.birth_year == birth.year else False
    return None


def people(batch, user, *, target: dict | None = None) -> list[Person]:
    """
    Osoby ze souboru v pořadí, v jakém v něm jsou. ``target`` = odkud se nahrávalo (``cil``
    náhledu): klient testu nebo dne, nebo skupina z Týmového testování.
    """
    info = (batch.summary or {}).get("subjects") or {}
    target = target if target is not None else (batch.summary or {}).get("cil") or {}
    days = defaultdict(set)
    for key, day in batch.staged.order_by().values_list("subject_key", "session_date").distinct():
        if day:
            days[key].add(day)
    directory = Directory(batch.organization, user)
    owners = _owners(batch.organization, info)
    legacy = {s.source_key: s for s in directory.all.values()
              if s.source_key and s.source_key in info}
    out = []
    for key, entry in info.items():
        hint, attrs = entry.get("hint") or "", entry.get("attrs") or {}
        person = Person(key=key, hint=hint, tests=entry.get("testu") or 0,
                        words=frozenset() if hint.startswith("ID ") else tokens(hint),
                        birth=_date(attrs.get("birth_date")), days=sorted(days[key]))
        _recognize(person, entry.get("ids") or {}, owners, legacy.get(key), directory, target)
        out.append(person)
    unsure = [p for p in out if not p.sure]
    for person in unsure:
        _offer(person, directory, target, alone=len(out) == 1)
    return out


def _date(text) -> date | None:
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


def _owners(organization, info: dict) -> dict:
    """{(druh, hodnota): čísla klientů} pro identifikátory ze souboru a známé podoby jmen."""
    values = {str(v) for entry in info.values() for v in (entry.get("ids") or {}).values() if v}
    owners: dict[tuple, set] = defaultdict(set)
    for system, value, pk in (SubjectExternalId.objects
                              .filter(subject__organization=organization, value__in=values)
                              .values_list("system", "value", "subject_id")):
        owners[(system, value)].add(pk)
    return owners


def _recognize(person, ids: dict, owners: dict, legacy, directory, target: dict) -> None:
    """Jistá shoda, nebo nic. Pořadí od nejspolehlivějšího."""
    words = person.words
    expected = directory.plan(person.days) | set(target.get("subjects") or [])
    if target.get("subject"):
        expected.add(target["subject"])

    def found(pk, why) -> bool:
        subject = directory.all[pk]
        person.subject, person.why, person.sure = subject, why, True
        person.choice = str(pk)
        person.outside = pk not in directory.visible
        person.name = "" if person.outside else directory.label(subject)
        return True

    for system in DEVICE_IDS:
        pks = owners.get((system, str(ids.get(system) or "")), set())
        if len(pks) == 1:
            (pk,) = pks
            if _name_agrees(directory.all[pk], words, ids, owners):
                return found(pk, "číslo klienta v přístroji")
            # známé číslo, ale úplně jiné jméno: přečíslovaný přístroj, nebo dřívější omyl
            person.candidates.append(Candidate(
                subject=directory.all[pk], name=directory.label(directory.all[pk]), score=0.5,
                why="stejné číslo v přístroji, ale jiné jméno"))
            return False
    pks = owners.get((System.NAME_BIRTH, str(ids.get(System.NAME_BIRTH) or "")), set())
    if len(pks) == 1:
        return found(next(iter(pks)), "jméno a datum narození")
    # jméno v aplikaci (i v jiném pořadí slov) a otisky jmen, pod kterými klienta zná přístroj
    same_name = {pk for pk, known in directory.tokens.items() if words and known == words}
    same_name |= owners.get((System.NAME, str(ids.get(System.NAME) or "")), set())
    births = {pk: same_birth(directory.all[pk], person.birth) for pk in same_name}
    exact = [pk for pk, same in births.items() if same]
    if len(exact) == 1:
        return found(exact[0], "jméno a datum narození")
    if legacy is not None:
        return found(legacy.pk, "dřívější import")
    possible = [pk for pk, same in births.items() if same is None]
    if len(same_name) == 1 and possible and possible[0] in expected:
        return found(possible[0], "jméno, testování má naplánované")
    return False


def _name_agrees(subject, words: frozenset, ids: dict, owners: dict) -> bool:
    """Patří jméno ze souboru klientovi, kterému patří číslo z přístroje?"""
    known = owners.get((System.NAME, str(ids.get(System.NAME) or "")), set())
    if not words or subject.pk in known:
        return True
    try:
        name = tokens(subject.identity.full_name)
    except Exception:        # bez jména, bez klíče, jiný klíč – není s čím porovnat
        return True
    return not name or similarity(words, name) >= SIMILAR


def _offer(person, directory, target: dict, *, alone: bool) -> None:
    """Koho nabídnout, když si aplikace není jistá, a co předvolit."""
    words = person.words
    planned = directory.plan(person.days) | set(target.get("subjects") or [])
    mine = target.get("subject") if alone else None
    offered = {c.subject.pk for c in person.candidates}
    near = directory.near(words, person.birth) | ({mine} if mine else set())
    for pk in near & directory.visible - offered:
        subject = directory.all[pk]
        names = similarity(words, directory.tokens.get(pk, frozenset()))
        birth = same_birth(subject, person.birth)
        # podobné jméno, ale jiné datum narození: jiný člověk, pokud ho ten den nečekáme
        enough = 0.95 if birth is False and pk not in planned else SIMILAR
        if not (names >= enough or (birth and names >= SIMILAR_SAME_BIRTH)
                or (pk in planned and names >= 0.6) or pk == mine):
            continue
        reasons = []
        if pk == mine:
            reasons.append("nahráváte k jeho testování")
        if names:
            reasons.append("stejné jméno" if names == 1 else "podobné jméno" if names >= 0.6
                           else "jiné jméno")
        if birth:
            reasons.append("stejné datum narození")
        elif birth is False:
            known = subject.birth_date
            reasons.append("jiné datum narození" + (
                f" ({known.day}. {known.month}. {known.year})"
                if known and pk in directory.names else ""))
        elif pk not in planned and names == 1:
            reasons.append("datum narození nejde ověřit")
        if pk in planned:
            reasons.append("ten den má testování")
        if not subject.is_active:
            reasons.append("neaktivní klient")
        person.candidates.append(Candidate(
            subject=subject, name=directory.label(subject), why=", ".join(reasons), names=names,
            same_birth=birth, score=names + (0.5 if birth else -0.35 if birth is False else 0)
            + (0.15 if pk in planned else 0) + (0.3 if pk == mine else 0)))
    person.candidates.sort(key=lambda c: (-c.score, c.name))
    person.candidates = person.candidates[:OFFERED]
    person.choice = _preselect(person, mine)
    if person.choice.isdigit():
        best = person.candidates[0]
        person.subject, person.name, person.why = best.subject, best.name, best.why


def _preselect(person, mine) -> str:
    """
    Předvolí se jen to, co je skoro jisté; u jmenovce s jiným datem narození a u cizího jména pod
    známým číslem musí odpovědět člověk. Nikdo podobný v aplikaci není → nový klient.
    """
    if not person.candidates:
        return NEW
    best = person.candidates[0]
    others = [c for c in person.candidates[1:] if c.score > best.score - 0.1]
    if others:
        return ""
    if best.same_birth and best.names >= SIMILAR:
        return str(best.subject.pk)
    if best.same_birth is None and best.names == 1:
        return str(best.subject.pk)
    if (best.subject.pk == mine and best.same_birth is not False
            and (not person.words or best.names >= SIMILAR)):
        return str(best.subject.pk)
    return ""
