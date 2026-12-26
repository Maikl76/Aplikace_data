"""
Jméno klienta v textech – výmaz osobních údajů (GDPR).

Jméno je šifrované v identitě, ale objeví se i jinde: aplikace ho píše do hlavičky zprávy
(když ji někdo vydá se jménem) a lidé do textů a poznámek. Při výmazu ho proto ve všem, co ke
klientovi patří, nahradí jeho kód – i ve vydaných zprávách a v jejich PDF. Nic jiného se
v nich nemění: čísla, nálezy ani citace článků (autor se může jmenovat stejně).

Jméno se pozná i skloňované („Adame“, „Smyšlenému“), jen s velkým písmenem na začátku.
"""

import json
import re
from html import escape, unescape

from django.apps import apps
from django.core.files.base import ContentFile

from .search import plain

# Kde může být jméno napsané: záznamy klienta a jejich pole. Že tu žádné nechybí, hlídá
# tests/test_vymaz_jmena.py – nové textové pole u klienta se musí zařadit.
PLACES = (
    ("subjects.Goal", "subject", ("note",)),
    ("subjects.Consent", "subject", ("note",)),
    ("subjects.Sharing", "subject", ("note",)),
    ("external.ExternalExam", "subject", ("external_reference", "note")),
    ("genetics.GeneticSample", "subject", ("external_reference", "note", "invalid_reason")),
    ("genetics.Genotype", "sample__subject", ("note",)),
    ("measurements.TestSession", "subject", ("location", "note")),
    ("measurements.ProtocolRun", "session__subject", ("conditions", "note")),
    ("measurements.Trial", "protocol_run__session__subject", ("invalid_reason",)),
    ("measurements.Measurement", "trial__protocol_run__session__subject", ("note",)),
    ("measurements.Answer", "response__subject", ("text",)),
    ("reports.ReportDelivery", "report__subject", ("recipient", "note")),
    ("reports.RecommendationReview", "report__subject", ("text", "note")),
    ("reports.ModelTrial", "report__subject", ("text",)),
)
# Zpráva: texty od lidí a modelu. Snímek nálezů a citací zůstává, úpravy v něm ne.
REPORT_FIELDS = ("title", "summary", "summary_generated", "custom_note", "generation_note",
                 "ai_rating_note", "withdrawn_reason", "advice", "advice_offer", "adjustments",
                 "edit_steps", "conclusion", "composition", "reader_compositions",
                 "composition_proposal")
TEAM_FIELDS = ("title", "summary", "summary_generated", "custom_note", "generation_note",
               "withdrawn_reason", "adjustments", "edit_steps", "composition")
CITATIONS = {"literatura", "citace", "zdroje", "clanky"}       # klíče příloh, které se nemění

_WORD = re.compile(r"[^\W\d_]+")
_PARTICLES = "van|von|der|den|de|del|della|la|le|da|di|du|dos|al|el|bin|ibn"
_JOIN = re.compile(rf"(?:\s|-|‑|&nbsp;|\b(?:{_PARTICLES})\b)*")
# Tvary jednotného čísla a přivlastňovací („Adamův“, „Janina“) podle konce slova, bez diakritiky.
_OWN = ("uv", "ova", "ovo", "ove", "ovy", "ovu", "ovou")
_ENDINGS = {
    "a": ("a", "y", "e", "i", "u", "o", "ou", "ovi", "in", "ina", "ino", "iny", "inu", *_OWN),
    "y": ("y", "eho", "emu", "em", "ym", "a", "e", "ou", "u"),
    "i": ("i", "iho", "imu", "im"),
    "e": ("e", "i", "ovi", "em", "iho", "imu", "im"),
    "o": ("o", "a", "u", "e", "ovi", "em", *_OWN),
    "": ("", "a", "u", "e", "i", "ovi", "em", *_OWN),
}


def _forms(word: str) -> set[str]:
    """Tvary jména nebo příjmení bez diakritiky a malými písmeny."""
    word = plain(word)
    if len(word) < 3:
        return {word} if word else set()
    last = word[-1] if word[-1] in _ENDINGS else ""
    stem = word[:-1] if last else word
    stems = {stem}
    if not last and re.search(r"[^aeiouy]e[cklr]$", stem):      # Marek → Marka, Pavel → Pavla
        stems.add(stem[:-2] + stem[-1])
    out = {s + end for s in stems for end in _ENDINGS[last]} | {word}
    if last == "a" and stem[-1:] in "kgh":                      # Blanka → Blance, Olga → Olze
        out.add(stem[:-1] + ("ce" if stem[-1] == "k" else "ze"))
    return out


class Names:
    """
    Jméno jednoho klienta: najde ho v textu a nahradí kódem. ``pairs`` = (jméno, příjmení);
    víc dvojic, když ho objednávka zná jinak než karta klienta.
    """

    def __init__(self, code: str, *pairs):
        self.code = code
        self.full = {" ".join(x) for first, last in pairs
                     for x in ((first, last), (last, first)) if all(x)}
        self.first = self._parts(first for first, _ in pairs)
        self.last = self._parts(last for _, last in pairs)

    @staticmethod
    def _parts(names) -> set[str]:
        return {form for name in names for word in _WORD.findall(name or "")
                for form in _forms(word)}

    def __bool__(self) -> bool:
        return bool(self.first or self.last)

    def clean(self, text: str, *, others: bool = False) -> str:
        """
        Text s kódem místo jména. ``others`` = text je i o jiných lidech (týmová zpráva):
        samotné křestní jméno zůstane, může být někoho jiného.
        """
        if not text or not self:
            return text
        found = []
        for word in _WORD.finditer(text):
            if not word.group()[0].isupper():
                continue
            form = plain(word.group())
            surname = form in self.last and len(form) > 2
            if surname or form in self.last or form in self.first:
                joined = found and _JOIN.fullmatch(text, found[-1][1], word.start())
                if joined:
                    found[-1][1], found[-1][2] = word.end(), found[-1][2] or surname
                    found[-1][3] += 1
                else:
                    found.append([word.start(), word.end(), surname, 1])
        for start, end, surname, count in reversed(found):
            lonely = count == 1 and not surname
            if lonely and (others or end - start < 3):
                continue
            text = text[:start] + self.code + text[end:]
        code = re.escape(self.code)
        return re.sub(rf"{code}\s*\(\s*{code}\s*\)", self.code, text)

    def walk(self, value, **options):
        """Totéž v JSON: projde seznamy a slovníky, citace článků vynechá."""
        if isinstance(value, str):
            return self.clean(value, **options)
        if isinstance(value, list):
            return [self.walk(item, **options) for item in value]
        if isinstance(value, dict):
            return {key: item if key in CITATIONS else self.walk(item, **options)
                    for key, item in value.items()}
        return value

    def clean_html(self, html: str, texts) -> str:
        """
        Vydaná zpráva: jméno v hlavičce a v tom, co napsal člověk (``texts``). Ostatní věty
        jsou z aplikace a z citací, v těch jméno klienta není.
        """
        if not html:
            return html
        # hlavička „Jméno Příjmení (kód)“ – i se jménem, které klient měl dřív
        code = re.escape(escape(self.code))
        html = re.sub(rf"(?<=>)\s*((?:[^\W\d_][^\s<>()]*\s+){{1,6}})\({code}\)", self._header, html)
        for name in self.full:
            html = html.replace(escape(name), escape(self.code))
        lines = {_line(line) for text in texts for line in text.splitlines()
                 if self.clean(line) != line}
        if not lines:
            return html

        def node(match):
            shown = _line(unescape(match.group()))
            mine = shown and any(shown in line or line in shown for line in lines)
            return self.clean(match.group()) if mine else match.group()

        return re.sub(r"(?<=>)[^<>]+(?=<)", node, html)

    def _header(self, match) -> str:
        """„Adam Smyšlený (kód)“ → kód; „Zpráva klienta (kód)“ zůstane, není to jméno."""
        words = match.group(1).split()
        named = all(w[0].isupper() or re.fullmatch(_PARTICLES, w) for w in words)
        return escape(self.code) if named else match.group()


def _line(text: str) -> str:
    return " ".join(text.replace("\xa0", " ").split())


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    items = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return [text for item in items for text in _strings(item)]


def _changes(obj, fields, names, **options) -> dict:
    out = {}
    for name in fields:
        old = getattr(obj, name)
        new = names.walk(old, **options)
        if new != old:
            limit = getattr(obj._meta.get_field(name), "max_length", None)
            out[name] = new[:limit] if limit and isinstance(new, str) else new
    return out


def _report(report, names) -> bool:
    """Jedna zpráva klienta; vrací, jestli v ní jméno bylo. PDF se podle ní vyrobí znovu."""
    from apps.reports import services

    changes = _changes(report, REPORT_FIELDS, names)
    snapshot = report.snapshot or {}
    if (edits := names.walk(snapshot.get("upravy"))) != snapshot.get("upravy"):
        changes["snapshot"] = {**snapshot, "upravy": edits}
    texts = _strings([getattr(report, name) for name in REPORT_FIELDS] + [snapshot.get("upravy")])
    for name in ("rendered_html", "rendered_web"):
        old = getattr(report, name)
        if (new := names.clean_html(old, texts)) != old:
            changes[name] = new
    if report.show_name:
        changes["show_name"] = False
    if not changes:
        return False
    for name, value in changes.items():
        setattr(report, name, value)
    if "rendered_html" in changes and report.pdf:
        file = report.pdf.name.rsplit("/", 1)[-1]
        report.pdf.delete(save=False)                 # bez WeasyPrint zůstane zpráva jen k tisku
        if pdf := services.render_pdf(report):
            report.pdf.save(file, ContentFile(pdf), save=False)
        changes["pdf"] = report.pdf.name or ""
    if report.data_json:
        file = report.data_json.name.rsplit("/", 1)[-1]
        try:
            with report.data_json.open("rb") as handle:
                data = json.load(handle)
        except FileNotFoundError:                     # příloha na disku chybí
            data = None
        if (clean := names.walk(data)) != data:
            report.data_json.delete(save=False)
            report.data_json.save(file, ContentFile(
                json.dumps(clean, ensure_ascii=False, indent=2).encode()), save=False)
            changes["data_json"] = report.data_json.name
    type(report).objects.filter(pk=report.pk).update(**changes)
    return True


def forget_name(subject, names: Names) -> tuple[int, int]:
    """
    Nahradí jméno kódem ve všem, co ke klientovi patří. Volá se, dokud je jméno ještě známé.
    Vrací (počet zpráv, počet poznámek a dalších záznamů), ve kterých jméno bylo.

    Když jméno známé není (identitu už někdo smazal), zmizí aspoň z hlaviček zpráv, kam ho
    napsala aplikace – tam se pozná podle kódu za ním.
    """
    reports = sum(_report(report, names) for report in subject.reports.all())
    if not names:
        return reports, 0
    subject.baseline_label = names.clean(subject.baseline_label)
    subject.save(update_fields=["baseline_label"])
    for team_report in subject.team_reports.all():
        if changes := _changes(team_report, TEAM_FIELDS, names, others=True):
            type(team_report).objects.filter(pk=team_report.pk).update(**changes)
            reports += 1
    others = 0
    audit = ("core.AuditLog", {"subject_code": subject.code}, ("detail",))
    for label, lookup, fields in (*((m, {p: subject}, f) for m, p, f in PLACES), audit):
        model = apps.get_model(label)
        for row in model.objects.filter(**lookup).only("pk", *fields).iterator():
            if changes := _changes(row, fields, names):
                model.objects.filter(pk=row.pk).update(**changes)
                others += 1
    return reports, others
