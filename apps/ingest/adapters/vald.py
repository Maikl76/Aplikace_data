"""
Adaptéry na exporty z VALD Hubu.

**ForceDecks** („ForceDecks Test Results Export“): nad tabulkou je sedm
řádků s popisem exportu, pak hlavička začínající sloupcem „Athlete“.
Jeden řádek = jeden pokus („Trial 1“, u stoje na jedné noze „Left (1)“).
Bilaterální metriky mají vedle souhrnného sloupce i varianty „(Left)“
a „(Right)“ – ty se uloží jako levá a pravá strana.

**HumanTrak**: hlavička hned v prvním řádku, jeden řádek = celý test,
čísla bývají uložená jako text.

Co se z exportu importuje, určují profily importu v katalogu
(ImportProfile) – ne tento kód. Adaptér jen čte.
"""

import csv
import io
import re
import unicodedata
from collections.abc import Iterator
from datetime import date, datetime, time
from typing import IO

from django.utils import timezone

from apps.subjects.crypto import search_hash

from .base import BaseAdapter, ParsedRow, register

FORCEDECKS_TITLE = "ForceDecks Test Results Export"
# „Trial 2“, u stoje na jedné noze „Left (1)“; někdy jen číslo
TRIAL_RE = re.compile(r"(?:(Left|Right)\s*\((\d+)\)|(?:Trial\s*|^)(\d+))", re.IGNORECASE)


# --- čtení souboru -----------------------------------------------------------

def read_rows(fileobj: IO[bytes]) -> list[list]:
    """Řádky tabulky z xlsx nebo csv, jako seznamy buněk."""
    fileobj.seek(0)
    head = fileobj.read(4)
    fileobj.seek(0)
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        raise ValueError("Tohle je starý formát Excelu (.xls). Uložte soubor v Excelu jako .xlsx "
                         "a nahrajte ho znovu.")
    if head.startswith(b"PK"):
        import openpyxl

        workbook = openpyxl.load_workbook(fileobj, read_only=True, data_only=True)
        try:
            return [list(row) for row in workbook.worksheets[0].iter_rows(values_only=True)]
        finally:
            workbook.close()

    raw = fileobj.read()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):            # „Text v kódu Unicode“ z Excelu
        text = raw.decode("utf-16")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1250", errors="replace")
    return [row for row in csv.reader(io.StringIO(text), delimiter=_delimiter(text))]


def _delimiter(text: str) -> str:
    """
    Oddělovač sloupců. Středník nebo tabulátor vyhrává, když je na většině řádků – počet by
    zmátly desetinné čárky („71,5;14,2“).
    """
    lines = [line for line in text[:5000].splitlines() if line.strip()][:20]
    for mark in ";\t":
        if 2 * sum(mark in line for line in lines) > len(lines):
            return mark
    return ","


def _cell(value) -> str:
    return "" if value is None else str(value).strip()


def _number(value) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip().replace(",", "."))
    except ValueError:
        return None


SLASHED = re.compile(r"^\s*(\d{1,2})/(\d{1,2})/\d{4}")


def month_first(values) -> bool:
    """
    Píše přístroj datum americky (12/24/2026)? Pozná se podle celého sloupce: druhé číslo je
    někde větší než 12 a první nikde. Jeden řádek by to nerozhodl a den by se tiše prohodil
    s měsícem.
    """
    pairs = [(int(m.group(1)), int(m.group(2))) for v in values
             if isinstance(v, str) and (m := SLASHED.match(v))]
    return any(b > 12 for _, b in pairs) and not any(a > 12 for a, _ in pairs)


CLOCKS = ("", " %H:%M:%S", " %H:%M", " %I:%M:%S %p", " %I:%M %p")


def _text_datetime(text: str, *, us: bool) -> datetime | None:
    text = " ".join(text.replace("T", " ", 1).split()) if text[:4].isdigit() else text
    slashed = "%m/%d/%Y" if us else "%d/%m/%Y"
    for day in (slashed, "%d.%m.%Y", "%d. %m. %Y", "%Y-%m-%d"):
        for clock in CLOCKS:
            for candidate in (text, text[:19]):          # „…:33.120“, „…+02:00“
                try:
                    return datetime.strptime(candidate, day + clock)
                except ValueError:
                    continue
    return None


def _datetime(value, clock=None, *, us: bool = False) -> datetime | None:
    """Datum a čas testu jako aware datetime v časové zóně aplikace (``us`` = month_first)."""
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, date):
        moment = datetime.combine(value, time())
    else:
        moment = _text_datetime(_cell(value), us=us)
        if moment is None:
            return None
    if clock is not None:
        if isinstance(clock, time):
            moment = datetime.combine(moment.date(), clock)
        elif (text := _cell(clock)) and re.match(r"^\d{1,2}:\d{2}", text):
            hours, minutes = text.split(":")[:2]
            moment = datetime.combine(moment.date(), time(int(hours), int(minutes[:2])))
    moment = moment.replace(microsecond=0)
    if timezone.is_naive(moment):
        moment = timezone.make_aware(moment)
    return moment


def _birth_date(value, *, us: bool = False) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    moment = _text_datetime(_cell(value), us=us)
    return moment.date() if moment else None


# --- identita klienta ----------------------------------------------------------

def normalize_name(name: str) -> str:
    """„Matěj  Čika“ → „matej cika“: bez diakritiky, malými, jedna mezera."""
    text = unicodedata.normalize("NFD", name or "")
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return " ".join(text.lower().split())


def identity_ids(name: str, birth: date | None) -> dict:
    """Hashe pro párování s klienty – jméno samotné se nikam neukládá."""
    normalized = normalize_name(name)
    ids = {}
    if normalized:
        ids["hash_jmeno"] = search_hash(normalized)
        if birth:
            ids["hash_jmeno_narozeni"] = search_hash(f"{normalized}|{birth.isoformat()}")
    return ids


def split_name(name: str) -> tuple[str, str]:
    """VALD píše „Jméno Příjmení“; víc slov = víc křestních jmen."""
    parts = (name or "").split()
    if len(parts) < 2:
        return "", name.strip()
    return " ".join(parts[:-1]), parts[-1]


def _sex(value) -> str:
    text = _cell(value).lower()
    if text.startswith(("m", "muž")):
        return "M"
    if text.startswith(("f", "ž", "w")):
        return "F"
    return "X"


def _side_variant(column: str, side: str) -> str:
    """„Concentric Peak Force [N]“ → „Concentric Peak Force (Left) [N]“."""
    if " [" in column:
        name, unit = column.split(" [", 1)
        return f"{name} ({side}) [{unit}"
    return f"{column} ({side})"


def _profiles(device: str) -> dict:
    """Testy, které aplikace z přístroje zná – i vypnuté, ať se na ně nikdo znovu neptá."""
    from apps.catalog.models import ImportProfile

    return {
        p.test_type: p
        for p in ImportProfile.objects.filter(device=device).order_by("is_active", "pk")
        .select_related("protocol").prefetch_related("columns__metric")
    }


# --- ForceDecks --------------------------------------------------------------------

@register
class ForceDecksAdapter(BaseAdapter):
    code = "vald_forcedecks"
    label = "VALD ForceDecks (Test Results Export)"
    device = "VALD ForceDecks"
    file_extensions = (".xlsx", ".csv")

    def sniff(self, fileobj: IO[bytes]) -> bool:
        try:
            rows = read_rows(fileobj)
        except Exception:
            return False
        return bool(rows) and _cell(rows[0][0] if rows[0] else "") == FORCEDECKS_TITLE

    def parse(self, fileobj: IO[bytes]) -> Iterator[ParsedRow]:
        rows = read_rows(fileobj)
        header_at = next((i for i, row in enumerate(rows[:30])
                          if row and _cell(row[0]) == "Athlete"), None)
        if header_at is None:
            raise ValueError("V souboru chybí hlavička tabulky (řádek začínající „Athlete“).")

        header = [_cell(c) for c in rows[header_at]]
        index = {name: i for i, name in enumerate(header) if name}
        for needed in ("Athlete", "Athlete Id", "Test Type", "Test Date", "Trial"):
            if needed not in index:
                raise ValueError(f"V hlavičce chybí sloupec „{needed}“.")

        def get(row, name):
            i = index.get(name)
            return row[i] if i is not None and i < len(row) else None

        profiles = _profiles(self.code)
        used_columns: set[str] = set()
        missing: set[str] = set()
        body = rows[header_at + 1:]
        us = month_first(get(row, "Test Date") for row in body)
        us_birth = month_first(get(row, "Date of Birth") for row in body)

        for row_number, row in enumerate(body, start=header_at + 2):
            name = _cell(get(row, "Athlete"))
            if not name:
                continue
            test_type = _cell(get(row, "Test Type"))
            profile = profiles.get(test_type)
            if profile is None:
                self.unknown_tests[test_type] += 1
                continue
            if not profile.is_active:         # metodik načítání tohohle testu vypnul
                continue

            started = _datetime(get(row, "Test Date"), us=us)
            athlete_id = _cell(get(row, "Athlete Id"))
            birth = _birth_date(get(row, "Date of Birth"), us=us_birth)
            first, last = split_name(name)
            ids = {"vald": athlete_id} if athlete_id else {}
            if ext := _cell(get(row, "ExtId")):
                ids["extid"] = ext
            ids.update(identity_ids(name, birth))
            subject_key = f"vald:{athlete_id}" if athlete_id else f"jmeno:{ids['hash_jmeno']}"

            conditions = {}
            if params := _cell(get(row, "Test Parameters")):
                conditions["parametry"] = params
            if tags := _cell(get(row, "Test Tags")):
                conditions["stitky"] = tags

            trial_side, trial_number = "", 1
            if match := TRIAL_RE.search(_cell(get(row, "Trial"))):
                if match.group(1):
                    trial_side = "L" if match.group(1).lower() == "left" else "R"
                    trial_number = int(match.group(2))
                else:
                    trial_number = int(match.group(3))

            common = {
                "subject_key": subject_key,
                "subject_hint": name,
                "subject_ids": ids,
                "subject_attrs": {
                    "first_name": first, "last_name": last,
                    "birth_year": birth.year if birth else None,
                    "birth_date": birth.isoformat() if birth else None,
                    "sex": _sex(get(row, "Gender")),
                },
                "protocol_code": profile.protocol.code,
                "session_date": started.date() if started else None,
                "run_key": (f"vald:{athlete_id or ids['hash_jmeno']}:{test_type}:"
                            f"{self.when(started, row_number)}"),
                "run_started_at": started,
                "run_conditions": conditions,
                "trial_number": trial_number,
                "row_number": row_number,
            }

            for column in profile.columns.all():
                # U stoje na jedné noze nese stranu pokus, ne sloupec.
                if trial_side:
                    variants = [(column.column, trial_side)]
                elif column.with_sides:
                    variants = [(column.column, "B"),
                                (_side_variant(column.column, "Left"), "L"),
                                (_side_variant(column.column, "Right"), "R")]
                else:
                    variants = [(column.column, "B")]
                found = False
                for source, side in variants:
                    if source not in index:
                        continue
                    found = True
                    used_columns.add(source)
                    value = _number(get(row, source))
                    if value is None:
                        continue
                    yield ParsedRow(
                        metric_code=column.metric.code, value=value * column.factor,
                        side=side, extra={"source_column": source}, **common,
                    )
                if not found:
                    missing.add(column.column)

        self.ignored_columns = [c for c in header[header.index("Trial") + 1:]
                                if c and c not in used_columns]
        self.note_missing(missing, "Je ve VALD Hubu nastavený stejný export jako minule?")


# --- HumanTrak -----------------------------------------------------------------------

HUMANTRAK_IDENTITY = {"Name", "ExternalId", "Date", "Time", "Device", "Test"}
HUMANTRAK_CONDITIONS = {"Reps": "opakovani", "Box Weight[kg]": "zatez_kg"}


@register
class HumanTrakAdapter(BaseAdapter):
    code = "vald_humantrak"
    label = "VALD HumanTrak"
    device = "VALD HumanTrak"
    file_extensions = (".xlsx", ".csv")

    def sniff(self, fileobj: IO[bytes]) -> bool:
        try:
            rows = read_rows(fileobj)
        except Exception:
            return False
        header = {_cell(c) for c in (rows[0] if rows else [])}
        return {"Name", "ExternalId", "Date", "Test"} <= header

    def parse(self, fileobj: IO[bytes]) -> Iterator[ParsedRow]:
        rows = read_rows(fileobj)
        header = [_cell(c) for c in rows[0]]
        index = {name: i for i, name in enumerate(header) if name}

        def get(row, name):
            i = index.get(name)
            return row[i] if i is not None and i < len(row) else None

        profiles = _profiles(self.code)
        used = set(HUMANTRAK_IDENTITY) | set(HUMANTRAK_CONDITIONS)
        missing: set[str] = set()
        us = month_first(get(row, "Date") for row in rows[1:])

        for row_number, row in enumerate(rows[1:], start=2):
            name = _cell(get(row, "Name"))
            if not name:
                continue
            test_type = _cell(get(row, "Test"))
            profile = profiles.get(test_type)
            if profile is None:
                self.unknown_tests[test_type] += 1
                continue
            if not profile.is_active:         # metodik načítání tohohle testu vypnul
                continue

            started = _datetime(get(row, "Date"), get(row, "Time"), us=us)
            ids = identity_ids(name, None)
            if ext := _cell(get(row, "ExternalId")):
                ids["extid"] = ext
            first, last = split_name(name)
            conditions = {key: _number(get(row, column)) for column, key
                          in HUMANTRAK_CONDITIONS.items() if _number(get(row, column)) is not None}

            common = {
                "subject_key": f"jmeno:{ids['hash_jmeno']}",
                "subject_hint": name,
                "subject_ids": ids,
                "subject_attrs": {"first_name": first, "last_name": last},
                "protocol_code": profile.protocol.code,
                "session_date": started.date() if started else None,
                "run_key": (f"humantrak:{ids['hash_jmeno']}:{test_type}:"
                            f"{self.when(started, row_number)}"),
                "run_started_at": started,
                "run_conditions": conditions,
                "trial_number": 1,
                "row_number": row_number,
            }
            for column in profile.columns.all():
                if column.column not in index:
                    missing.add(column.column)
                    continue
                used.add(column.column)
                value = _number(get(row, column.column))
                if value is None:
                    continue
                yield ParsedRow(metric_code=column.metric.code, value=value * column.factor,
                                side="B", extra={"source_column": column.column}, **common)

        self.ignored_columns = [c for c in header if c and c not in used]
        self.note_missing(missing, "Je ve VALD Hubu nastavený stejný export jako minule?")
