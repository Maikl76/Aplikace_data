"""
Uložené texty: co si někdo napsal do zprávy, jde uložit a příště vložit (docs/zpravy.md).

Text patří tam, kde vznikl: vlastní text jako část zprávy (i s nadpisem), doporučení a slovo
z laboratoře v genetické zprávě. V nabídce jsou napřed vlastní texty, pak texty kolegů; mění
a maže je ten, kdo je uložil, a správce.

Uložený text se použije u jiných lidí. Jméno ani kód klienta v něm proto být nesmí a na číslo
z jeho výsledků aplikace upozorní.
"""

from collections import Counter

from apps.core import access

from .models import SavedText

Kind = SavedText.Kind


class SavedTextError(Exception):
    """Text uložit nejde – srozumitelně proč."""


def kind_for(report) -> str:
    """Kam patří pole vlevo na stránce zprávy (u části zprávy je to vždycky vlastní text)."""
    return Kind.GENETICS if getattr(report, "is_genetic", False) else Kind.ADVICE


def visible(user):
    """Texty pracoviště, které účet smí vložit."""
    return SavedText.objects.filter(organization=user.organization).select_related("author")


def may_edit(user, saved) -> bool:
    return access.can(user, "reports_draft") and (saved.author_id == user.pk or access.manage(user))


def offer(user, kind: str) -> list[tuple[str, list]]:
    """Nabídka „Vložit uložený text“: [(čí jsou, texty)], napřed vlastní."""
    texts = sorted(visible(user).filter(kind=kind), key=lambda t: t.label.lower())
    labels = Counter(t.label for t in texts)
    for text in texts:                     # dva texty pod stejným nadpisem se poznají podle začátku
        text.shown = (text.label if labels[text.label] == 1
                      else SavedText.shorten(f"{text.label}: {text.text}"))
    mine = [t for t in texts if t.author_id == user.pk]
    others = [t for t in texts if t.author_id != user.pk]
    return [(label, items) for label, items in (("Moje texty", mine), ("Od kolegů", others)) if items]


def _tidy(text: str) -> str:
    return "\n".join(line.rstrip() for line in (text or "").replace("\r\n", "\n").split("\n")).strip()


def _same(a: str, b: str) -> bool:
    return " ".join(a.split()).lower() == " ".join(b.split()).lower()


def save(user, kind: str, text: str, title: str = "", *,
         report=None) -> tuple[SavedText | None, str]:
    """
    Uloží text pro další zprávy. ``report`` = zpráva, ze které pochází (hlídá se jméno klienta
    a jeho čísla). Vrací (nově uložený text, co říct člověku); None = už mezi uloženými byl.
    """
    if kind not in Kind.values:
        raise SavedTextError("Takový text uložit nejde.")
    if user.organization is None:
        raise SavedTextError("Účet nemá přiřazené pracoviště, nastaví ho správce.")
    text, title = _tidy(text), " ".join((title or "").split())[:200]
    if kind != Kind.TEXT:
        title = ""                                       # nadpis má jen část zprávy
    _check(text, title, user, report)
    if any(_same(t.text, text) and _same(t.title, title) for t in visible(user).filter(kind=kind)):
        return None, "Tenhle text už mezi uloženými je."
    saved = SavedText.objects.create(organization=user.organization, kind=kind, title=title,
                                     text=text, author=user)
    note = "Uloženo. Příště ho najdete ve výběru Vložit uložený text."
    if numbers := _client_numbers(report, text):
        what, end = (("je v něm číslo", "o") if len(numbers) == 1 else ("jsou v něm čísla", "a"))
        note += (f" Pozor, {what} z výsledků tohohle klienta ({', '.join(numbers)}), "
                 f"u jiného by neplatil{end}.")
    return saved, note


def change(saved, text: str, title: str = "") -> SavedText:
    """Úprava uloženého textu; zprávy, do kterých ho někdo vložil, se nemění."""
    text, title = _tidy(text), " ".join((title or "").split())[:200]
    _check(text, title)
    saved.text, saved.title = text, title if saved.kind == Kind.TEXT else ""
    saved.save(update_fields=["text", "title", "updated_at"])
    return saved


def _check(text: str, title: str, user=None, report=None) -> None:
    if not text:
        raise SavedTextError("Napište text, který se má uložit.")
    if len(text) > SavedText.MAX_TEXT:
        raise SavedTextError(f"Text je delší než {SavedText.MAX_TEXT} znaků. Zkraťte ho.")
    if report is not None and _names_client(report, f"{title}\n{text}", user):
        raise SavedTextError("V textu je jméno nebo kód klienta. Uložený text použijete i u jiných, "
                             "napište ho bez něj.")


def _names_client(report, text: str, user) -> bool:
    """Je v textu kód nebo jméno klienta (u týmové zprávy kohokoliv z týmu)?"""
    from apps.subjects.erase import Names
    from apps.subjects.search import name_parts_for

    team = getattr(report, "is_team", False)
    subjects = list(report.subjects.all()) if team else [report.subject]
    if any(subject.code and subject.code in text for subject in subjects):
        return True
    # jen účtu, který jména vidí – jinému by odpověď prozradila, jestli jméno uhodl
    names = name_parts_for(subjects, user)
    return any(Names(s.code, names[s.pk]).clean(text, others=team) != text
               for s in subjects if s.pk in names)


def _client_numbers(report, text: str) -> list[str]:
    """Naměřená čísla klienta v textu: s desetinami nebo aspoň trojciferná (dávky ani roky ne)."""
    from . import narrative

    if report is None or getattr(report, "is_genetic", False) or getattr(report, "is_team", False):
        return []
    found = [raw for raw in narrative.NUMBER.findall(text)
             if "," in raw or "." in raw
             or (value := abs(int(raw.replace("−", "-")))) >= 100 and not 1900 <= value <= 2100]
    if not found:
        return []
    allowed: set = set()
    narrative._numbers_in(narrative.report_facts(report)[1], allowed)
    strange = set(narrative.unsupported_in(" ".join(found), allowed))
    return list(dict.fromkeys(raw for raw in found if raw not in strange))
