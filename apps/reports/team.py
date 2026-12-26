"""
Týmová zpráva pro trenéra (TeamReport).

Jedna zpráva = jedna skupina (balíček pro sport) × jeden trenér × období.
Obsahuje jen klienty skupiny, kteří s tím trenérem výsledky sdílejí – stejně
jako jeho portál. Data se počítají z týmového přehledu (apps/analytics/team):
poslední hodnota do konce období, změna proti minulému měření posouzená proti
MDC stejně jako ve zprávě klienta. Nic se tu nehodnotí navíc.

Data (``compute``) jsou čistý JSON s kódy klientů: koncept je počítá živě,
vydání je zmrazí do ``TeamReport.snapshot``. Jména se doplní až při zobrazení
(``names``) podle toho, kdo zprávu čte – trenér vidí jména klientů, kteří
s ním sdílejí, laboratoř podle svého oprávnění, jinak kódy. Do zmrazených dat
ani k jazykovému modelu se jméno nedostane.
"""

from __future__ import annotations

import statistics
from datetime import date, datetime

from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from . import blocks, narrative, svg
from .models import Audience, ReportSeries, TeamReport

SERIES = "TZ"


def _day(value) -> str:
    return f"{value.day}. {value.month}. {value.year}"


# --- kdo do zprávy patří ------------------------------------------------------------

def group_subjects(user, battery) -> list:
    """Aktivní klienti skupiny (sport a kategorie balíčku) v rozsahu účtu."""
    from apps.subjects.models import Subject

    subjects = Subject.objects.for_user(user).filter(sport=battery.sport, is_active=True)
    if battery.category:
        subjects = subjects.filter(category__iexact=battery.category)
    return list(subjects.order_by("code"))


def coaches_for(user, battery) -> list[tuple]:
    """Trenéři, se kterými sdílí výsledky aspoň jeden klient skupiny: [(trenér, počet)]."""
    from apps.subjects.models import Sharing

    ids = [s.pk for s in group_subjects(user, battery)]
    counts = {}
    for sharing in (Sharing.objects.filter(subject_id__in=ids, status=Sharing.Status.ACTIVE,
                                           coach__is_active=True)
                    .select_related("coach")):
        coach, n = counts.get(sharing.coach_id, (sharing.coach, 0))
        counts[sharing.coach_id] = (coach, n + 1)
    return sorted(counts.values(), key=lambda item: (item[0].get_full_name()
                                                     or item[0].get_username()).lower())


def shared_with(subjects, coach) -> list:
    """Jen klienti, kteří s trenérem právě sdílejí (a jsou aktivní)."""
    from apps.subjects.access import subject_ids_for

    ids = subject_ids_for(coach) or set()
    return [s for s in subjects if s.pk in ids and s.is_active]


def next_number(organization) -> str:
    year = timezone.localdate().year
    prefix = f"{SERIES}-{year}-"
    last = (TeamReport.objects.filter(organization=organization, report_number__startswith=prefix)
            .order_by("-report_number").values_list("report_number", flat=True).first())
    counter = int(last.rsplit("-", 1)[1]) if last else 0
    used = (ReportSeries.objects.filter(organization=organization, prefix=prefix)
            .values_list("last", flat=True).first()) or 0
    return f"{prefix}{max(counter, used) + 1:04d}"


# --- data ---------------------------------------------------------------------------

def compute(subjects, battery, date_from: date, date_to: date, *, today: date | None = None
            ) -> dict:
    """Data týmové zprávy (JSON): tabulka, rozložení, hlavní zprávy, na koho se zaměřit, plán."""
    from apps.analytics.team import MIN_GROUP, columns_for, team_table
    from apps.subjects import retest

    subjects = list(subjects)
    columns = columns_for(battery.protocols()) if battery is not None else []
    table = team_table(subjects, columns, today=date_to, until=date_to)
    cols = [{"nazev": c["metric"].name, "upresneni": c["label"], "jednotka": c["unit"],
             "test": c["protocol"].name, "desetinna": c["metric"].decimals} for c in columns]
    rows = []
    for row in table["rows"]:
        subject = row["subject"]
        cells = []
        for cell in row["cells"]:
            if cell is None:
                cells.append(None)
                continue
            in_period = cell["date"] >= date_from
            verdict = cell["verdict"] if in_period else None
            cells.append({
                "hodnota": cell["value_txt"], "cislo": cell["value"], "datum": _day(cell["date"]),
                "v_obdobi": in_period, "tier": cell.get("tier", "") if in_period else "",
                "zmena": verdict["delta_txt"] if verdict else "",
                "druh": verdict["kind"] if verdict else "",
                "slovo": verdict["text"] if verdict else "",
            })
        rows.append({"pk": subject.pk, "kod": subject.code, "bunky": cells,
                     "v_obdobi": any(c and c["v_obdobi"] for c in cells)})
    # ukazatel, který ve skupině nikdo nemá změřený, do zprávy nepatří
    keep = [i for i in range(len(cols)) if any(r["bunky"][i] for r in rows)]
    cols = [cols[i] for i in keep]
    for row in rows:
        row["bunky"] = [row["bunky"][i] for i in keep]

    distribution = []
    for index, col in enumerate(cols):
        values = [r["bunky"][index]["cislo"] for r in rows
                  if r["bunky"][index] and r["bunky"][index]["v_obdobi"]]
        if len(values) < 2:
            continue
        d = col["desetinna"]
        item = {**col, "values": values, "n": len(values), "median": statistics.median(values),
                "median_txt": svg.cz(statistics.median(values), d), "p25": None, "p75": None,
                "range_txt": ""}
        if len(values) >= MIN_GROUP:
            q1, _, q3 = statistics.quantiles(values, n=4, method="inclusive")
            item.update(p25=q1, p75=q3, range_txt=f"{svg.cz(q1, d)}–{svg.cz(q3, d)}")
        distribution.append(item)

    focus = []
    for row in rows:
        worse = [f"{col['nazev']}{' (' + col['upresneni'] + ')' if col['upresneni'] else ''} "
                 f"{cell['zmena']}{' ' + col['jednotka'] if col['jednotka'] else ''}"
                 for col, cell in zip(cols, row["bunky"], strict=True)
                 if cell and cell["druh"] == "worse"]
        if worse:
            focus.append({"pk": row["pk"], "kod": row["kod"], "zhorseni": worse})
    missing = [{"pk": r["pk"], "kod": r["kod"]} for r in rows if not r["v_obdobi"]]

    status_text = {"planned": "naplánováno", "booked": "objednávka čeká na schválení",
                   "overdue": "po termínu", "soon": "brzy", "ok": "", "none": "bez termínu"}
    plan, without = [], 0
    for p in retest.plans_for(subjects, today=today or timezone.localdate()):
        when = p.planned or p.due
        if when is None and p.status in ("none", "ok"):
            without += 1                      # bez termínu – jen počet
            continue
        plan.append({"pk": p.subject.pk, "kod": p.subject.code,
                     "termin": _day(when) if when else "",
                     "stav": status_text.get(p.status, ""), "druh": p.status})
    plan.sort(key=lambda item: ({"overdue": 0, "soon": 1, "planned": 2, "booked": 3}
                                .get(item["druh"], 4), item["kod"]))

    protocols = sorted({c["test"] for c in cols})
    return {"od": _day(date_from), "do": _day(date_to), "skupina": battery.label if battery
            else "", "sportovcu": len(rows), "mereno": sum(1 for r in rows if r["v_obdobi"]),
            "testy": protocols, "sloupce": cols, "radky": rows, "rozlozeni": distribution,
            "pozor": focus, "chybi": missing, "plan": plan, "bez_terminu": without,
            "zmeny": _changes(cols, rows), "hlavni": _highlights(cols, rows)}


def _changes(cols, rows) -> list[dict]:
    """U každého ukazatele: kolik klientů změřených v období se skutečně zlepšilo / zhoršilo."""
    out = []
    for index, col in enumerate(cols):
        cells = [r["bunky"][index] for r in rows
                 if r["bunky"][index] and r["bunky"][index]["v_obdobi"]]
        out.append({"nazev": col["nazev"] + (f" ({col['upresneni']})" if col["upresneni"] else ""),
                    "lepsi": sum(1 for c in cells if c["druh"] == "better"),
                    "horsi": sum(1 for c in cells if c["druh"] == "worse"), "n": len(cells)})
    return out


def _highlights(cols, rows) -> list[dict]:
    """Hlavní zprávy týmu: kolik klientů se u ukazatele skutečně zlepšilo / zhoršilo."""
    measured = [r for r in rows if r["v_obdobi"]]
    counts = [(c["nazev"], c["lepsi"], c["horsi"], c["n"]) for c in _changes(cols, rows)]
    items = []
    for name, better, _, n in sorted(counts, key=lambda c: -c[1]):
        if better:
            items.append({"druh": "zlepseni", "nadpis": f"Zlepšení: {name}",
                          "text": f"{better} z {n} klientů se skutečně zlepšilo (nad chybou "
                                  f"měření)."})
    for name, _, worse, n in sorted(counts, key=lambda c: -c[2]):
        if worse:
            items.append({"druh": "zhorseni", "nadpis": f"Zhoršení: {name}",
                          "text": f"{worse} z {n} klientů se skutečně zhoršilo (nad chybou "
                                  f"měření)."})
    absent = len(rows) - len(measured)
    if absent:
        items.append({"druh": "info", "nadpis": "V období neměřeno",
                      "text": f"{absent} z {len(rows)} klientů nemá v období měření."})
    if not any(i["druh"] in ("zlepseni", "zhorseni") for i in items):
        items.insert(0, {"druh": "stabilni", "nadpis": "Výsledky týmu jsou stabilní",
                         "text": "Změny klíčových ukazatelů jsou v pásmu chyby měření, nebo jde "
                                 "o první měření."})
    # nejdřív zlepšení a zhoršení střídavě podle velikosti, pak ostatní
    order = {"stabilni": 0, "zlepseni": 1, "zhorseni": 1, "info": 2}
    return sorted(items, key=lambda i: order[i["druh"]])


def compose(data: dict) -> str:
    """Souhrn týmové zprávy ze šablony – jen počty, žádná jména ani kódy."""
    n, m = data["sportovcu"], data["mereno"]
    parts = [f"Skupina {data['skupina']}, období {data['od']} – {data['do']}: výsledky s trenérem "
             f"sdílí {n} {narrative.plural(n, 'klient', 'klienti', 'klientů')}, měření "
             f"v období má {m} z nich"
             + (f" ({', '.join(data['testy'])})" if data["testy"] else "") + "."]
    changes = [c for c in data.get("zmeny", []) if c["lepsi"] or c["horsi"]]
    if changes:
        lines = []
        for c in changes:
            bits = ([f"zlepšení {c['lepsi']} z {c['n']}"] if c["lepsi"] else []) + (
                [f"zhoršení {c['horsi']} z {c['n']}"] if c["horsi"] else [])
            lines.append(f"• {c['nazev']}: {', '.join(bits)}")
        parts.append("Skutečné změny proti minulému měření (nad chybou měření):\n"
                     + "\n".join(lines))
    else:
        parts.append("Změny klíčových ukazatelů jsou v pásmu chyby měření, nebo jde o první "
                     "měření.")
    absent = data["sportovcu"] - data["mereno"]
    if absent:
        parts.append(f"V období nemá měření {absent} "
                     f"{narrative.plural(absent, 'klient', 'klienti', 'klientů')}.")
    parts.append("Hodnoty jednotlivých klientů jsou v tabulce týmu níže.")
    return "\n\n".join(parts)


def facts(data: dict) -> dict:
    """Čísla, která smí souhrn obsahovat (kontrola čísel jako u ostatních zpráv)."""
    return {"skupina": data["skupina"], "od": data["od"], "do": data["do"],
            "sportovcu": data["sportovcu"], "mereno": data["mereno"],
            "testy": data["testy"], "zmeny": data.get("zmeny", []), "hlavni": data["hlavni"],
            "sloupce": [c["nazev"] + " " + c["upresneni"] for c in data["sloupce"]]}


# --- koncept, vydání, stažení ------------------------------------------------------

@transaction.atomic
def build_draft(battery, coach, *, date_from: date, date_to: date, user) -> TeamReport:
    from .services import ReportError

    if date_from > date_to:
        raise ReportError("Období: datum „od“ musí být před datem „do“.")
    subjects = shared_with(group_subjects(user, battery), coach)
    if not subjects:
        raise ReportError("S tímto trenérem nesdílí výsledky žádný klient skupiny.")
    data = compute(subjects, battery, date_from, date_to)
    if not data["mereno"]:
        raise ReportError(f"V období {date_from:%d.%m.%Y} – {date_to:%d.%m.%Y} nemá měření "
                          f"žádný klient skupiny, který s trenérem sdílí.")
    organization = battery.sport.organization
    type(organization).objects.select_for_update().get(pk=organization.pk)
    composition, source = blocks.composition_for(organization, blocks.TEAM, Audience.COACH,
                                                 battery.sport)
    text = compose(data)
    if problems := narrative.verify_numbers(text, [], facts(data)):
        raise ReportError(f"Text souhrnu obsahuje čísla bez opory v datech: {', '.join(problems)}.")
    report = TeamReport.objects.create(
        organization=organization, report_number=next_number(organization), coach=coach,
        battery=battery, group_label=battery.label, period_from=date_from, period_to=date_to,
        composition=composition, composition_source=source, summary=text,
        summary_generated=text, summary_skladba=blocks.facts_signature(composition, blocks.TEAM),
        created_by=user)
    report.subjects.set(subjects)
    return report


def current_data(report) -> dict:
    """Vydaná zpráva = zmrazená data; koncept se počítá živě (jen z klientů, kteří sdílejí)."""
    if report.snapshot:
        return report.snapshot
    subjects = shared_with(list(report.subjects.all()), report.coach)
    return compute(subjects, report.battery, report.period_from, report.period_to)


@transaction.atomic
def release(report, *, user) -> TeamReport:
    from .services import ReportError

    if not report.is_editable:
        raise ReportError("Zpráva už je vydaná.")
    if report.battery is None:
        raise ReportError("Balíček pro sport, podle kterého zpráva vznikla, už není – založte zprávu znovu.")
    # kdo mezitím sdílení ukončil, do zprávy nepatří
    subjects = shared_with(list(report.subjects.all()), report.coach)
    if not subjects:
        raise ReportError("S trenérem už nesdílí výsledky žádný klient zprávy.")
    report.subjects.set(subjects)
    report.snapshot = compute(subjects, report.battery, report.period_from, report.period_to)
    report.composition = blocks.composition_of(report)     # se všemi částmi, jak je zpráva teď má
    report.status = TeamReport.Status.RELEASED
    report.released_at = timezone.now()
    report.released_by = user
    report.edit_steps = []
    report.save()
    _notify(report)
    return report


def withdraw(report, *, user, reason: str) -> None:
    from .services import ReportError

    reason = " ".join((reason or "").split())[:300]
    if not report.is_released:
        raise ReportError("Stáhnout z oběhu jde jen vydanou zprávu.")
    if not reason:
        raise ReportError("Napište, proč zprávu stahujete – zůstane v archivu.")
    report.status = TeamReport.Status.WITHDRAWN
    report.withdrawn_at = timezone.now()
    report.withdrawn_reason = reason
    report.save(update_fields=["status", "withdrawn_at", "withdrawn_reason", "updated_at"])


def delete_draft(report) -> None:
    from . import services

    if not report.is_editable:
        raise services.ReportError("Smazat jde jen rozepsaná zpráva, vydanou stáhněte z oběhu.")
    services.burn_number(report.organization_id, report.report_number)
    report.delete()


def _notify(report) -> bool:
    """E-mail trenérovi: jen odkaz do portálu – bez jmen a výsledků."""
    from django.conf import settings
    from django.core.mail import send_mail
    from django.urls import reverse

    address = (report.coach.email or "").strip()
    if not address or not getattr(settings, "EMAIL_HOST", ""):
        return False
    base = (getattr(settings, "PUBLIC_BASE_URL", "") or "").rstrip("/")
    link = base + reverse("coach_team_report", args=[report.pk])
    try:
        send_mail("Nová týmová zpráva v portálu",
                  "Dobrý den,\n\nv portálu trenéra je nová týmová zpráva z funkčního "
                  f"testování ({report.report_number}).\n\n{link}\n\nFTVS UK",
                  None, [address])
    except Exception:  # noqa: BLE001 – pošta nesmí zastavit vydání
        return False
    return True


# --- zobrazení ----------------------------------------------------------------------

def coach_may_open(report, coach) -> bool:
    """Trenér zprávu otevře, jen dokud s ním sdílí všichni klienti ve zprávě."""
    if report.coach_id != coach.pk or not report.is_released:
        return False
    subjects = list(report.subjects.all())
    return len(shared_with(subjects, coach)) == len(subjects)


def names(report, data: dict, viewer) -> dict:
    """{pk klienta: jméno nebo kód} podle toho, kdo zprávu čte."""
    from apps.subjects.models import Subject

    if viewer is None:
        return {}
    ids = [r["pk"] for r in data.get("radky", [])]
    out = {}
    for subject in Subject.objects.filter(pk__in=ids).select_related("identity"):
        out[subject.pk] = subject.display_for(viewer)
    return out


def context(report, *, viewer=None) -> dict:
    data = current_data(report)
    ctx = {"report": report, "data": data, "jmena": names(report, data, viewer),
           "session": None, "subject": None, "display_name": "",
           "generated_at": report.released_at or timezone.now(),
           "coach_name": report.coach.get_full_name() or report.coach.get_username(),
           "hidden_parts": []}
    ctx["blocks"] = blocks.instances(report, ctx)
    return ctx


def render_html(report, *, viewer=None) -> str:
    return draw(report, context(report, viewer=viewer)).html


def draw(report, ctx: dict, *, editing: bool = False):
    """Tisková podoba s úpravami zprávy (jména podle toho, kdo ji čte)."""
    from . import edits

    return edits.dress(render_to_string("reports/report.html", ctx), report, ctx, editing=editing)


def render_web(report, *, viewer=None) -> str:
    from . import web

    return web.render(report, context(report, viewer=viewer))


def highlights(context, count: int) -> dict:
    """Blok 3 hlavní zprávy v týmové zprávě."""
    items = (context.get("data") or {}).get("hlavni") or []
    return {"items": items[:count]} if items else None


def distribution(context, volby) -> dict | None:
    items = (context.get("data") or {}).get("rozlozeni") or []
    if not items:
        return None
    return {"items": items, "svg": svg.team_strip_svg(items)}


def parse_day(text: str) -> date | None:
    try:
        return datetime.strptime((text or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        return None
