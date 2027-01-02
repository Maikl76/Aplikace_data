"""
Cíl a plán u rezervy (docs/naroky-sportu.md) – co má klient dělat, proč a co čekat.

Zpráva k prioritě z výsledků klienta složí nejvýš čtyři řádky:

- **Cíl** – kam výsledek dostat: cíl domluvený s klientem, jinak hranice, pod kterou je
  rezervou (kraj běžného rozmezí nebo cílového pásma). Poměr dvou sil se zlepšuje tou slabší,
  cíl je proto u ní;
- **Proč** – co je to za hranici a co z toho, na čem schopnost stojí (nároky sportu), klient
  už v pořádku má a kde je rezerva i tam;
- **Co dělat** – plán ze schváleného poznatku, když je pro tenhle výsledek a klient odpovídá
  lidem ve studii. Jinak, a při platném omezení zátěže, jen směr tréninku;
- **Co čekat** – zlepšení ze studie přepočtené na hodnotu klienta.

Je to výpočet, jazykový model do něj nemluví.
"""

from __future__ import annotations

from django.utils import timezone

from apps.analytics.charts import cz, qualifier_label
from apps.analytics.derived import PARTS
from apps.catalog.models import Direction, TestFamily
from apps.core.cestina import datum, maly_zacatek, ze

from . import sentences

# podle čeho se o postavení výsledku rozhodlo (sport_profile.judge)
OWN, NORM, TARGET = "vlastni_data", "norma", "pasmo"
GOAL, WHY, DO, EXPECT = "Cíl", "Proč", "Co dělat", "Co čekat"
LABELS = (GOAL, WHY, DO, EXPECT)
MAX_TRAINING = 2                            # směrů tréninku u jedné schopnosti
MAX_PLANS = 2                               # různých plánů v jedné zprávě, víc naráz nikdo nezvládne
TOLERANCE = 0.05                            # o kolik se smí podíl složek lišit od poměru z přístroje
MOST_OF_GAP = 0.8                           # zlepšení ze studie pokryje aspoň tolik z cesty k cíli


def directions(insights: list[dict]) -> str:
    """Směry tréninku do jedné věty: „Zařadit odrazy; dát přednost…“ (bez tečky na konci)."""
    texts = [i["text"].rstrip(". ") for i in insights if i["text"]][:MAX_TRAINING]
    return "; ".join([*texts[:1], *map(maly_zacatek, texts[1:])])


def _name(row) -> str:
    label = qualifier_label({**row["qualifiers"], "mode": ""})
    return maly_zacatek(row["metric"].name) + (f" ({label})" if label else "")


def _text(row, value: float) -> str:
    return cz(value, row["metric"].decimals)


def _limit(row, judged: dict, item) -> float | None:
    """Hodnota, na které výsledek přestane být rezervou."""
    if judged["kind"] == TARGET:
        low, high = item.target_low, item.target_high
        return low if low is not None and row["value"] < low else high
    low, high = ((row["own"].p25, row["own"].p75) if judged["kind"] == OWN else
                 sentences.middle_half(row) or (None, None))
    return high if row["metric"].direction == Direction.LOWER else low


def _weaker_part(row, limit: float, rows) -> tuple | None:
    """
    Slabší ze dvou sil, ze kterých poměr je, a kam ji zvednout, aby poměr vyšel na ``limit``.
    None = složky se neměřily nebo k poměru nesedí (jiný režim přístroje).
    """
    q, parts = row["qualifiers"], []
    for code in PARTS.get(row["metric"].code, ()):
        same = [r for r in rows if r["metric"].code == code
                and r["qualifiers"]["side"] == q["side"] and r["qualifiers"]["speed"] == q["speed"]
                and r["qualifiers"]["mode"] in (q["mode"], "con")]
        # přístroj režim u poměru nemusí uvést, počítá ho z koncentrických hodnot
        parts.append(next((r for r in same if r["qualifiers"]["mode"] == q["mode"]), None)
                     or next(iter(same), None))
    if len(parts) != 2 or None in parts or not parts[1]["value"] or not limit:
        return None
    top, bottom = parts
    if abs(top["value"] / bottom["value"] - row["value"]) > TOLERANCE * abs(row["value"]):
        return None
    if row["value"] > limit:
        return bottom, top["value"] / limit
    return top, bottom["value"] * limit


def _agreed(subject, row):
    """
    Cíl domluvený s klientem, ke kterému ještě míří – má přednost před spočítaným. Smyšlený
    klient ze Zkoušky na hodnotě (bez ``pk``) žádný nemá.
    """
    from apps.subjects.goals import meets

    metric = row["metric"]
    if subject.pk is None or row["qualifiers"]["side"] not in ("", "B") or metric.direction not in (
            Direction.HIGHER, Direction.LOWER):
        return None
    goal = subject.goals.filter(metric=metric, is_active=True).first()
    return goal if goal and not meets(metric, row["value"], goal.target_value) else None


def _why_limit(row, judged: dict, item) -> str:
    if judged["kind"] == TARGET:
        return f"Cílové pásmo je {item.target_label}."
    if judged["kind"] == OWN:
        return ("Tam začíná běžné rozmezí našich klientů "
                f"({row['own'].group_text.replace(' · ', ', ')}).")
    norm = row.get("norm_pct") or row["norm"]
    return f"Tam začíná běžné rozmezí pro {sentences.group_phrase(norm)}."


def _why_base(base: dict) -> str:
    """Na čem schopnost stojí: co z toho je v pořádku (tam se nemusí hledat) a co je taky rezerva."""
    def names(kind):
        return ", ".join(maly_zacatek(name) for name in base.get(kind) or [])

    out = f"V pořádku už je {names('ok')}, tam brzda nejspíš není." if base.get("ok") else ""
    if base.get("weak"):
        out += (" Rezerva je i tady" if out else "Rezerva je i v tom, na čem stojí") + \
            f": {names('weak')}."
    return out


def _expect(row, limit: float, plan: dict, notes: list) -> str:
    """„Ve studii to přineslo v průměru zlepšení o 3,8 %, u vás by to bylo asi 6 km/h.“"""
    if not plan["effect"] or plan["metric"] != row["metric"].code:
        return ""
    unit, step = sentences.unit_of(row["metric"]), abs(row["value"]) * plan["effect"] / 100
    text = ("Ve studii to přineslo v průměru zlepšení o "
            f"{cz(plan['effect'], 1).removesuffix(',0')} %")
    shown = _text(row, step)
    if not float(shown.replace(",", ".")):
        return text + "."
    text += f", u vás by to bylo asi {shown}{unit}."
    if step < MOST_OF_GAP * abs(limit - row["value"]):
        text += " Na celý cíl bude potřeba víc času."
    if (mdc := row.get("mdc")) and step < mdc.value:
        notes.append(f"očekávané zlepšení je menší než chyba měření ({_text(row, mdc.value)}{unit}),"
                     " jedno měření ho nemusí poznat")
    return text


def build(row, judged: dict, item, *, subject, rows, insights, base: dict,
          restricted: bool, used: dict | None = None) -> dict | None:
    """
    Doporučení k jednomu výsledku, který je rezervou: ``text`` po řádcích, ``on`` = říká i co
    dělat, ``notes`` = co má vědět člověk, který zprávu vydává. None = cíl se nepočítá (složení
    těla, zdroj hranici neuvádí, nebo se od hodnoty po zaokrouhlení neliší).

    ``judged`` a ``item`` = postavení výsledku a ukazatel nároku (sport_profile.judge), ``rows`` =
    výsledky dne, ``insights`` = schválené poznatky o tréninku schopnosti v pořadí vhodnosti,
    ``base`` = {"ok": […], "weak": […]} schopnosti, na kterých tahle stojí, ``used`` = {plán:
    cíl}, co už zpráva předepsala u důležitějších cílů.
    """
    used = used or {}
    # váhu a tuk nikomu, hlavně dětem, číslem nepředepisujeme – to patří odborníkovi
    limit = (None if row["metric"].family == TestFamily.BODY_COMPOSITION
             else _limit(row, judged, item))
    if limit is None:
        return None
    why = _why_limit(row, judged, item)
    if judged["kind"] == TARGET and (weaker := _weaker_part(row, limit, rows)):
        bound = "nejvýš" if row["value"] > limit else "aspoň"
        why = (f"{row['metric'].name} máte {_text(row, row['value'])}, má být {bound} "
               f"{_text(row, limit)}. Zlepší ho slabší ze dvou sil, ze kterých se počítá, proto "
               "je cíl u ní.")
        row, limit = weaker
    if agreed := _agreed(subject, row):
        limit = agreed.target_value
        ahead = agreed.due_date and agreed.due_date >= timezone.localdate()
        why = "Tenhle cíl máte domluvený" + (f" do {datum(agreed.due_date)}." if ahead else ".")
    before, after = _text(row, row["value"]), _text(row, limit)
    if before == after:
        return None
    name = _name(row)
    title = (f"{name} {ze(int(abs(row['value']))).split()[0]} {before} na {after}"
             f"{sentences.unit_of(row['metric'])}")

    notes, expect = [], ""
    fitting = [i for i in insights if i["metric"] in ("", row["metric"].code)]
    plans = [i for i in fitting if i["plan"]]
    plan = None if restricted else next((i for i in plans if i["covers"]), None)
    too_many = bool(plan) and plan["plan"] not in used and len(used) >= MAX_PLANS
    if too_many:
        plan = None
    what = plan["plan"] if plan else directions(fitting)
    if what and not plan:
        what += "."
    if plan:
        expect = _expect(row, limit, plan, notes)
        if plan["plan"] in used:            # jeden trénink na dva cíle se neopisuje
            what = f"Stejný trénink jako u cíle {used[plan['plan']]}."
            notes.append(f"plán je vypsaný u cíle {used[plan['plan']]}, nechte zaškrtnutý i ten")
    elif too_many:
        notes.append(f"jen směr, plány už má zpráva {MAX_PLANS} a víc najednou se nedá zvládnout")
    elif restricted and what:
        what += " Platí omezení zátěže, proberte to nejdřív s lékařem nebo fyzioterapeutem."
        notes.append("kvůli omezení zátěže jen směr bez plánu")
    elif plans:
        notes.append("plán se neukázal, klient neodpovídá lidem ve studii (věk, pohlaví)")
    lines = [(GOAL, title), (WHY, " ".join(filter(None, [why, _why_base(base)]))),
             (DO, what), (EXPECT, expect)]
    return {"title": title, "text": "\n".join(f"{label}: {text}" for label, text in lines if text),
            "on": bool(what), "notes": notes, "planned": bool(plan), "name": name,
            "plan": plan["plan"] if plan else "", "source": plan["source"] if plan else ""}
