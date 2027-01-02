"""
Profil klienta vůči nárokům sportu – co výsledky znamenají pro jeho sport.

Samotné výsledky říkají, co se naměřilo. Aby zpráva řekla, **co z toho plyne**, potřebuje
vědět, které schopnosti v daném sportu rozhodují (nároky sportu, apps.catalog.SportDemand)
a jak si v nich klient stojí:

1. každý ukazatel nároku se posoudí v pořadí rozhodování (docs/postaveni.md): nejdřív
   **vlastní data** (interní reference – klienti pracoviště stejného sportu, pohlaví a věku,
   má-li skupina aspoň minimum klientů), pak **norma**, která pro klienta platí, a nakonec
   **cílové pásmo** nároku (hranice metodika); bez všeho postavení posoudit nejde;
2. ze svých ukazatelů dostane schopnost verdikt: silná stránka / na úrovni / rezerva;
3. rezervy se seřadí podle důležitosti schopnosti ve sportu – první tři jsou **priority**;
4. k prioritám se spočítá **cíl a plán** (goal_plan.py): kam výsledek dostat, proč, co dělat
   a co čekat – směr tréninku i plán jen ze schválených poznatků (apps.evidence.Insight).

Všechno tu je výpočet nad daty, která zpráva už má (stejné hodnoty, normy a chyby měření
jako tabulky výsledků) – jazykový model nic neposuzuje, jen z toho smí psát. Výsledek je
obyčejný slovník: při vydání zprávy se zmrazí ve snímku, aby pozdější změna nároků sportu
vydanou zprávu nezměnila.
"""

from __future__ import annotations

from django.db.models import Q

from apps.catalog.models import Direction, SportDemand

from . import goal_plan
from .goal_plan import MAX_TRAINING, NORM, OWN, TARGET
from .removed import NOTHING

# postavení ukazatele
ABOVE, LEVEL, BELOW, OFF, UNKNOWN = "nad", "uroven", "pod", "mimo", "nelze"
# postavení schopnosti
STRONG, AT_LEVEL, RESERVE, NO_BASIS, NOT_MEASURED = "silna", "uroven", "rezerva", "nelze", "nemereno"
STANDING_LABELS = {STRONG: "silná stránka", AT_LEVEL: "na úrovni", RESERVE: "rezerva",
                   NO_BASIS: "nelze posoudit", NOT_MEASURED: "neměřeno"}
PARTS = (("silne", "Silné stránky"), ("rezervy", "Kde je rezerva"),
         ("priority", "Priority na další období"), ("priste", "Co ověřit příště"))

LOW_PERCENTILE, HIGH_PERCENTILE = 25, 75    # pod / nad = mimo prostřední polovinu skupiny
MAX_PRIORITIES = 3
MAX_UNMEASURED = 3                          # neměřených schopností v „co ověřit příště“
MAX_INDICATORS = 4                          # ukazatelů schopnosti v tabulce
MAX_ITEM = 600                              # délka jedné věty závěru (úprava diagnostika)
MAX_ITEMS = 8


def _unit(metric) -> str:
    return "" if metric.unit in ("", "-") else f" {metric.unit}"


def _against_target(value: float, metric, indicator) -> tuple[str, str, float]:
    """Hodnota proti cílovému pásmu nároku: (postavení, slovně, jak daleko od pásma)."""
    low, high = indicator.target_low, indicator.target_high
    under = low is not None and value < low
    over = high is not None and value > high
    if low is not None and high is not None and high > low:
        width = high - low
    else:
        width = abs(low if low is not None else high) or 1.0
    distance = ((low - value) if under else (value - high) if over else 0.0) / width
    band = indicator.target_label
    if metric.direction == Direction.HIGHER:
        if under:
            return BELOW, f"pod cílovým pásmem ({band})", distance
        if over:
            return ABOVE, f"nad cílovým pásmem ({band})", distance
    elif metric.direction == Direction.LOWER:
        if over:
            return BELOW, f"horší než cílové pásmo ({band})", distance
        if under:
            return ABOVE, f"lepší než cílové pásmo ({band})", distance
    else:       # optimum v pásmu, ukazatel bez směru: mimo pásmo je rezerva na obě strany
        if under:
            return OFF, f"pod cílovým pásmem ({band})", distance
        if over:
            return OFF, f"nad cílovým pásmem ({band})", distance
    return LEVEL, f"v cílovém pásmu ({band})", 0.0


def _against_norm(row) -> tuple[str, str, float, str] | None:
    """Hodnota proti normě klienta: (postavení, slovně, jak daleko, s kým se srovnává)."""
    from .block_data import _better_outward, percentile_of

    position = percentile_of(row)
    if position is None:
        return None
    norm = row.get("norm_pct") or row.get("norm")
    detail = row.get("pct_txt") or (f"z = {row['z_txt']}" if row.get("z_txt") else "")
    group = f"norma: {norm.scope_label}" + (f", {detail}" if detail else "")
    outward = _better_outward(row, position[0])
    if outward is None:
        return UNKNOWN, "ukazatel nemá žádoucí směr – postavení určí až cílové pásmo", 0.0, group
    if outward < LOW_PERCENTILE:
        return (BELOW, "pod úrovní srovnávací skupiny",
                (LOW_PERCENTILE - outward) / LOW_PERCENTILE, group)
    if outward > HIGH_PERCENTILE:
        return (ABOVE, "nad úrovní srovnávací skupiny",
                (outward - HIGH_PERCENTILE) / (100 - HIGH_PERCENTILE), group)
    return LEVEL, "na úrovni srovnávací skupiny", 0.0, group


def _against_group(row, band) -> tuple[str, str, float, str]:
    """Hodnota proti skupině pracoviště (vlastní data, interní reference, P25–P75)."""
    metric, value = row["metric"], row["value"]
    group = f"klienti pracoviště: {band.group_text}, n = {band.n}"
    spread = (band.p75 - band.p25) or abs(band.p50) or 1.0
    tier = band.position(value)["tier"]
    if tier == "low":
        distance = (band.p25 - value if metric.direction == Direction.HIGHER
                    else value - band.p75) / spread
        return BELOW, "pod úrovní skupiny pracoviště", distance, group
    if tier == "top":
        distance = (value - band.p75 if metric.direction == Direction.HIGHER
                    else band.p25 - value) / spread
        return ABOVE, "nad úrovní skupiny pracoviště", distance, group
    if tier == "far" or metric.direction not in (Direction.HIGHER, Direction.LOWER):
        return UNKNOWN, "ukazatel nemá žádoucí směr – postavení určí až cílové pásmo", 0.0, group
    return LEVEL, "na úrovni skupiny pracoviště", 0.0, group


# podle čeho se o postavení rozhodlo (pořadí rozhodování, docs/postaveni.md)
BASIS_LABELS = {OWN: "vlastní data", NORM: "norma", TARGET: "cílové pásmo"}
NO_BASIS_WORDS = "postavení nelze posoudit – chybí vlastní data, norma i cílové pásmo"


def judge(row, indicator=None) -> dict:
    """
    Postavení hodnoty řádku výsledků v pořadí rozhodování: 1. vlastní data (pásmo skupiny
    pracoviště v řádku, ``row["own"]``), 2. norma, 3. cílové pásmo nároku (``indicator``).
    Ukazatel bez žádoucího směru posoudí jen cílové pásmo – vlastní data i norma řeknou
    jen „nad“ a „pod“, ne „lépe“ a „hůř“.
    """
    unknown = None
    candidates = []
    if row.get("own") is not None:
        candidates.append((OWN, lambda: _against_group(row, row["own"])))
    candidates.append((NORM, lambda: _against_norm(row)))
    if indicator is not None and indicator.has_target:
        def target():
            standing, words, distance = _against_target(row["value"], row["metric"], indicator)
            return (standing, words, distance,
                    f"zdroj pásma: {indicator.target_source}" if indicator.target_source else "")
        candidates.append((TARGET, target))
    for kind, compute in candidates:
        found = compute()
        if found is None:
            continue
        standing, words, distance, basis = found
        result = {"standing": standing, "words": words,
                  "distance": round(min(distance, 5.0), 3), "basis": basis, "kind": kind,
                  # odkud je pásmo, se ukáže jen lékaři (jako ostatní zdroje)
                  "basis_is_source": kind == TARGET}
        if standing != UNKNOWN:
            return result
        unknown = unknown or result
    return unknown or {"standing": UNKNOWN, "words": NO_BASIS_WORDS, "distance": 0.0,
                       "basis": "", "kind": "", "basis_is_source": False}


def _indicator(row, demand_indicator) -> dict:
    metric, q = row["metric"], row["qualifiers"]
    out = {
        "key": [metric.code, q["mode"], q["speed"], q["segment"], q["side"]],
        "name": metric.name + (f" ({row['label']})" if row.get("label") else ""),
        "metric": metric.code,
        "value_txt": row["value_txt"], "unit": _unit(metric).strip(),
        "change": (f"{row['delta_txt']}{_unit(metric)} proti minulému měření – {row['verdict']}"
                   if row.get("delta_txt") and row.get("verdict") else ""),
        "change_kind": row.get("verdict_kind") or "",
    }
    out.update(judge(row, demand_indicator))
    return out


def _ability_standing(indicators: list[dict]) -> str:
    if not indicators:
        return NOT_MEASURED
    if any(i["standing"] == OFF for i in indicators):
        return RESERVE              # poměr mimo pásmo nevyváží ani silné svaly kolem
    below = sum(i["standing"] == BELOW for i in indicators)
    above = sum(i["standing"] == ABOVE for i in indicators)
    if not below and not above and all(i["standing"] == UNKNOWN for i in indicators):
        return NO_BASIS
    if below > above:
        return RESERVE
    if above > below:
        return STRONG
    return AT_LEVEL


# ukazatele, které o silné stránce nebo rezervě rozhodly
DECISIVE = {STRONG: (ABOVE,), RESERVE: (BELOW, OFF)}


def _ability_name(demand) -> str:
    """„Výkon v testu blízkém sportu“ čtenáři nic neřekne – místo něj, co se měří."""
    if demand.ability.code != "specificky-vykon":
        return demand.ability.name
    return ", ".join(i.metric.name for i in demand.indicators.all()) or demand.ability.name


def _insights(sport, abilities, subject, day) -> dict:
    """Schválené poznatky k schopnostem: {id schopnosti: {"trenink": [...], "naroky": [...]}}."""
    from apps.evidence.models import Article, Insight

    # jen schválené poznatky ze zařazených článků (článek, který knihovna nepřijala, se necituje)
    rows = (Insight.objects.filter(status=Insight.Status.APPROVED, ability__in=abilities,
                                   article__status=Article.Status.APPROVED)
            .filter(Q(sport=sport) | Q(sport__isnull=True))
            .select_related("article", "ability", "metric").prefetch_related("article__sports"))
    scored = []
    for insight in rows:
        matches = insight.article.matches_population(subject, day)
        scored.append(((insight.sport_id is None, not matches,
                        not insight.article.has_sport(sport), insight.article.evidence_rank,
                        -(insight.article.year or 0), insight.pk), insight, matches))
    out: dict = {}
    for _, insight, matches in sorted(scored, key=lambda item: item[0]):
        bucket = out.setdefault(insight.ability_id, {"trenink": [], "naroky": []})
        bucket[insight.kind].append({
            "text": insight.client_text.strip(), "statement": insight.statement.strip(),
            "source": str(insight.article), "population_matches": matches,
            # plán: pro který výsledek je, o kolik ho ve studii zlepšil a smí-li ho klient dostat
            "plan": insight.plan.strip(), "effect": insight.effect,
            "metric": insight.metric.code if insight.metric_id else "",
            "covers": insight.article.covers(subject, day),
        })
    return out


def build(session, rows=None, asymmetries=None, *, hidden=NOTHING, removed=()) -> dict | None:
    """
    Profil klienta v testovacím dni vůči platným nárokům jeho sportu – nebo None, když
    sport žádné platné nároky nemá (zpráva pak tuhle část nemá).

    ``rows`` jsou řádky výsledků zprávy (results.protocol_results, i s vlastními daty
    pracoviště); bez nich se spočítají (bez výsledků ``hidden``, které někdo z téhle zprávy
    vyřadil). ``removed`` = řádky, které se naměřily a ve zprávě nejsou: o schopnosti, ze které
    nic nezbylo, zpráva mlčí – není to „neměřeno“.
    """
    from apps.core import modules

    subject = session.subject
    if not subject.sport_id or not modules.used("naroky", subject.sport, session.organization):
        return None       # bez sportu, nebo se u něj nároky nepoužívají (Co aplikace ukazuje)
    demands = list(SportDemand.objects.filter(sport_id=subject.sport_id,
                                              status=SportDemand.Status.ACTIVE)
                   .select_related("ability", "sport")
                   .prefetch_related("indicators__metric"))
    if not demands:
        return None
    from . import results as results_module

    if rows is None:
        from apps.analytics.services import NormIndex

        norms = NormIndex(own_data=session.organization)
        tests = results_module.protocol_results(session, norms=norms, hidden=hidden)
        rows = [r for block in tests for r in block["rows"]]
        removed = results_module.removed_rows(tests)
    if asymmetries is None:
        asymmetries = [a for a in results_module.asymmetries(session)
                       if not hidden.covers_sides(a["metric"], a["qualifiers"])]
    by_metric: dict[int, list] = {}
    seen = set()
    for row in rows:
        key = (row["metric"].pk, row.get("key"))
        if key in seen:                       # tatáž hodnota ve dvou testech dne jen jednou
            continue
        seen.add(key)
        by_metric.setdefault(row["metric"].pk, []).append(row)
    lost: dict[int, list] = {}
    for row in removed:
        lost.setdefault(row["metric"].pk, []).append(row)
    insights = _insights(subject.sport, [d.ability for d in demands], subject, session.date)

    # whole = postavení schopností i s vyřazenými výsledky, telling = na čem stojí jejich verdikt,
    # bands = co o které hodnotě řeklo cílové pásmo
    abilities, whole, telling, bands = [], [], [], []
    origins: dict[str, dict] = {}              # {kód schopnosti: {klíč ukazatele: (řádek, nárok)}}
    for demand in demands:
        indicators, metric_ids, missing, gone = [], set(), [], []
        origin = origins[demand.ability.code] = {}
        for item in demand.indicators.all():
            metric_ids.add(item.metric_id)
            measured, away = by_metric.get(item.metric_id, []), lost.get(item.metric_id, [])
            if not measured and not away:
                missing.append(item.metric.name)
            for row in measured:
                indicators.append(_indicator(row, item))
                origin[tuple(indicators[-1]["key"])] = (row, item)
            gone.extend(_indicator(row, item) for row in away)
        whole.append(_ability_standing([*indicators, *gone]))
        telling += [i["key"] for i in [*indicators, *gone]
                    if i["standing"] in DECISIVE.get(whole[-1], ())]
        bands += [[*i["key"], i["words"]] for i in indicators if i["kind"] == TARGET]
        if gone and not indicators:                # měřilo se, jen to někdo ze zprávy vyřadil
            continue
        standing = _ability_standing(indicators)
        # první ty, které o postavení rozhodly (nejdál od úrovně), neposouzené nakonec
        indicators.sort(key=lambda i: (i["standing"] == UNKNOWN,
                                       i["standing"] not in DECISIVE.get(standing, ()),
                                       -i["distance"]))
        # rozdíly stran jdou od největšího – z režimů a rychlostí ukazatele stačí ten první
        widest: dict[int, dict] = {}
        for a in asymmetries:
            if a["exceeds_threshold"] and a["metric"].pk in metric_ids:
                widest.setdefault(a["metric"].pk, a)
        sides = [f"{a['metric'].name}{' (' + a['label'] + ')' if a.get('label') else ''}: "
                 f"stranový rozdíl {a['index_txt']} % (vyšší hodnota {a['stronger']})"
                 for a in widest.values()]
        found = insights.get(demand.ability_id, {"trenink": [], "naroky": []})
        why = demand.why.strip() or next((i["text"] for i in found["naroky"]), "")
        abilities.append({
            "code": demand.ability.code,
            "ability": _ability_name(demand),
            "ability_text": demand.ability.client_text,
            "importance": demand.importance,
            "importance_label": demand.get_importance_display(),
            "standing": standing,
            "indicators": indicators[:MAX_INDICATORS],
            "not_measured": missing,
            "sides": sides,
            "why": why,
            "training": found["trenink"][:MAX_TRAINING],
            "evidence": found["naroky"][:MAX_TRAINING],
            "severity": max((i["distance"] for i in indicators
                             if i["standing"] in (BELOW, OFF)), default=0.0),
        })
    if not abilities:
        return None
    for row in abilities:
        row["standing_label"] = STANDING_LABELS[row["standing"]]
    abilities.sort(key=lambda r: -r["importance"])       # stabilní: uvnitř důležitosti pořadí nároků
    reserves = sorted((r for r in abilities if r["standing"] == RESERVE),
                      key=lambda r: (-r["importance"], -r["severity"]))
    # v pořádku je jen schopnost, kterou nevyvrací ani nic z vyřazených výsledků
    fine = {d.ability.code for d, standing in zip(demands, whole, strict=True)
            if standing in (STRONG, AT_LEVEL)}
    _add_goals(reserves[:MAX_PRIORITIES], abilities, demands, origins, insights, subject, rows,
               fine)
    sources = sorted({i["source"] for r in abilities for i in r["training"] + r["evidence"]}
                     | {r["goal"]["source"] for r in reserves if r.get("goal", {}).get("planned")})
    profile = {
        "sport": subject.sport.name,
        "is_sport": subject.sport.is_sport,
        "abilities": abilities,
        "priorities": [r["ability"] for r in reserves[:MAX_PRIORITIES]],
        "sources": sources,
        "telling": telling,
        "bands": bands,
    }
    profile["parts"] = conclusion(profile)
    assessed = [r for r in abilities if r["standing"] in (STRONG, AT_LEVEL, RESERVE)]
    # schopnosti, které se měřily, ale postavení posoudit nejde – co má metodik doplnit
    profile["gaps"] = [{"ability": r["ability"],
                        "indicators": [i["name"] for i in r["indicators"]
                                       if i["standing"] == UNKNOWN]}
                       for r in abilities if r["standing"] == NO_BASIS]
    # věta o všech schopnostech platí, jen když ji nevyvrací ani nic z vyřazených výsledků
    judged = {STRONG, RESERVE} if assessed else {STRONG, AT_LEVEL, RESERVE}
    profile["empty_note"] = "" if any(profile["parts"].values()) or judged & set(whole) else (
        "Hodnocené schopnosti jsou na úrovni srovnávací skupiny nebo v cílovém pásmu – "
        "výrazná silná stránka ani rezerva se v tomto měření neukázala." if assessed else
        "Postavení v jednotlivých schopnostech zatím nejde posoudit – k měřeným ukazatelům "
        "chybí vlastní data, norma i cílové pásmo. Přehled ukazuje, které schopnosti "
        f"{'sport' if subject.sport.is_sport else 'zaměření'} vyžaduje a co se měřilo.")
    return profile


def _add_goals(priorities, abilities, demands, origins, insights, subject, rows, fine) -> None:
    """
    Cíl a plán k prioritám (``goal``). Má-li schopnost víc ukazatelů, které o rezervě rozhodly,
    dostane přednost ten, ke kterému je plán, jinak nejvzdálenější od úrovně.
    """
    from apps.external.models import ExternalExam

    if not priorities:
        return
    # smyšlený klient z ukázky (bez pk) vyšetření nemá
    restricted = (subject.pk is not None
                  and ExternalExam.active_restriction_for(subject) is not None)
    by_code, used = {d.ability.code: d for d in demands}, {}
    for ability in priorities:
        demand = by_code[ability["code"]]
        base = {"ok": [r["ability"] for r in abilities if r["code"] in demand.rests_on
                       and r["standing"] in (STRONG, AT_LEVEL) and r["code"] in fine],
                "weak": [r["ability"] for r in abilities if r["code"] in demand.rests_on
                         and r["standing"] == RESERVE and r is not ability]}
        found = insights.get(demand.ability_id, {"trenink": []})["trenink"]
        goals = []
        for indicator in ability["indicators"]:
            if indicator["standing"] in DECISIVE[RESERVE]:
                row, item = origins[ability["code"]][tuple(indicator["key"])]
                if goal := goal_plan.build(row, indicator, item, subject=subject, rows=rows,
                                           insights=found, base=base, restricted=restricted,
                                           used=used):
                    goals.append({**goal, "result": [indicator["key"][0], indicator["key"][4]]})
        if goals:
            goal = ability["goal"] = min(goals, key=lambda g: not g["planned"])
            if goal["planned"]:
                used.setdefault(goal["plan"], goal["name"])


def add_telling(blocks, profile) -> None:
    """
    O čem zpráva mluví jako o silné stránce nebo rezervě, to v ní musí být i vidět: výsledky,
    které o tom rozhodly, patří mezi klíčové, i když je test jako klíčové nemá.
    """
    told = {tuple(key[:4]) for key in (profile or {}).get("telling") or []}
    for block in blocks:
        known = {r["metric"].pk for r in block["short"]}
        block["telling"] = told
        block["short"] = block["short"] + [r for r in block["rows"] if r["metric"].pk not in known
                                           and combination(r) in told]


def combination(row) -> tuple:
    """Ukazatel s režimem, rychlostí a segmentem – bez strany."""
    q = row["qualifiers"]
    return row["metric"].code, q["mode"], q["speed"], q["segment"]


# --- závěr ve čtyřech částech ---------------------------------------------------------

def _indicator_phrase(indicator: dict, ability: str) -> str:
    unit = f" {indicator['unit']}" if indicator["unit"] else ""
    name = "" if indicator["name"] == ability else f"{indicator['name']} "
    return f"{name}{indicator['value_txt']}{unit} – {indicator['words']}"


def _ability_sentence(row: dict, standings: tuple) -> str:
    shown = [i for i in row["indicators"] if i["standing"] in standings] or [
        i for i in row["indicators"] if i["standing"] != UNKNOWN]
    text = f"{row['ability']} ({row['importance_label']}): " + "; ".join(
        _indicator_phrase(i, row["ability"]) for i in shown[:3]) + "."
    return text + (f" {row['why']}" if row["why"] else "")


def conclusion(profile: dict) -> dict[str, list[str]]:
    """
    Závěr sestavený z profilu: silné stránky, rezervy, priority a co ověřit příště.
    Každá věta má oporu v tabulce schopností; směr tréninku jen ze schválených poznatků.
    """
    abilities = profile["abilities"]
    by_name = {r["ability"]: r for r in abilities}
    strengths = [_ability_sentence(r, (ABOVE,)) for r in abilities if r["standing"] == STRONG]
    reserves = [_ability_sentence(by_name[name], (BELOW, OFF)) for name in
                [r["ability"] for r in sorted((r for r in abilities if r["standing"] == RESERVE),
                                              key=lambda r: (-r["importance"], -r["severity"]))]]
    reserves += [side + "." for r in abilities for side in r["sides"]]
    priorities = []
    for name in profile["priorities"]:
        row = by_name[name]
        directions = goal_plan.directions(row["training"])
        priorities.append(row["goal"]["text"] if row.get("goal") else
                          f"{name}: {directions}." if directions else f"{name}.")
    later = []
    for name in profile["priorities"]:
        metrics = ", ".join(dict.fromkeys(i["name"] for i in by_name[name]["indicators"]
                                          if i["standing"] in (BELOW, OFF)))
        what = "" if metrics == name else f" – {metrics} –"
        later.append(f"{name}: zopakovat měření{what} a ověřit, zda se rezerva zmenšuje.")
    # co sport vyžaduje a tentokrát se neměřilo (nejdůležitější první, ať seznam nezahltí)
    unmeasured = [row for row in abilities if row["standing"] == NOT_MEASURED
                  and row["importance"] >= SportDemand.Importance.IMPORTANT]
    for row in unmeasured[:MAX_UNMEASURED]:
        later.append(f"{row['ability']} ({row['importance_label']}): tentokrát bez měření – "
                     "doplnit test.")
    parts = {"silne": strengths, "rezervy": reserves, "priority": priorities, "priste": later}
    # věta = jeden řádek („proč“ může mít odstavce); jen cíl a plán má řádky záměrně
    return {key: items if key == "priority" else [" ".join(item.split()) for item in items]
            for key, items in parts.items()}


def clean_parts(raw) -> dict[str, list[str]]:
    """Úprava diagnostika (formulář, uložená data) → čtyři seznamy vět; prázdné řádky pryč."""
    out = {}
    for key, _ in PARTS:
        value = (raw or {}).get(key) or []
        if isinstance(value, str):
            value = value.splitlines()
        items = [" ".join(str(line).split()).lstrip("•-– ").strip()[:MAX_ITEM] for line in value]
        out[key] = [item for item in items if item][:MAX_ITEMS]
    return out


def edited_parts(report) -> dict | None:
    """Závěr, jak ho upravil diagnostik – nebo None, když platí závěr sestavený z dat."""
    stored = getattr(report, "conclusion", None) or {}
    if not stored:
        return None
    return clean_parts(stored)       # i prázdné části – diagnostik je smazal záměrně


def for_report(report, profile: dict | None) -> dict | None:
    """Profil pro zprávu: s úpravou diagnostika, bez zdrojů pro klienta a trenéra."""
    from .models import Audience

    if profile is None:
        return None
    out = dict(profile)
    edited = edited_parts(report)
    out["edited"] = edited is not None
    if edited is not None:
        out["computed"] = profile["parts"]
        out["parts"] = edited
    out["empty"] = not any(out["parts"].values())
    if edited is not None:
        out["empty_note"] = ""       # diagnostik závěr smazal záměrně – zůstane jen přehled
    # zdroje poznatků a cílových pásem jen ve zprávě pro lékaře (rozhodnutí pracoviště 12/2026)
    if report.audience != Audience.CLINICIAN:
        out["sources"] = []
        out["abilities"] = [
            {**row, "indicators": [{**i, "basis": ""} if i.get("basis_is_source") else i
                                   for i in row["indicators"]]}
            for row in profile["abilities"]]
    return out


def parts_text(parts: dict) -> str:
    """Všechny věty závěru v jednom textu – pro kontrolu čísel a nepřípustných výroků."""
    return "\n".join(item for key, _ in PARTS for item in parts.get(key, []))


# --- fakta pro jazykový model ---------------------------------------------------------

def facts(profile: dict, *, sources: bool = True) -> dict:
    """
    Profil pro model: co je silná stránka, co rezerva, proč na tom ve sportu záleží a jaký
    směr tréninku laboratoř schválila. Z toho model smí vykládat – nic dalšího si nedomýšlí.
    ``sources`` = i odkud je cílové pásmo (jen zpráva pro lékaře zdroje uvádí).
    """
    def basis(i):
        return i["basis"] if sources or not i.get("basis_is_source") else ""

    def ability(row):
        out = {"schopnost": row["ability"], "dulezitost_ve_sportu": row["importance_label"],
               "postaveni": row["standing_label"],
               "ukazatele": [{"ukazatel": i["name"],
                              "hodnota": f"{i['value_txt']} {i['unit']}".strip(),
                              "postaveni": i["words"],
                              **({"proti_cemu": basis(i)} if basis(i) else {}),
                              **({"zmena": i["change"]} if i["change"] else {})}
                             for i in row["indicators"]]}
        if row["why"]:
            out["proc_na_ni_ve_sportu_zalezi"] = row["why"]
        if row["sides"]:
            out["stranove_rozdily"] = row["sides"]
        if row.get("goal"):
            out["cil"] = row["goal"]["title"]
        if row["standing"] == RESERVE and row["training"]:
            out["smer_treninku"] = [t["text"] for t in row["training"] if t["text"]]
        if row["standing"] == NOT_MEASURED:
            out["nemerene_ukazatele"] = row["not_measured"]
        return out

    return {"sport": profile["sport"],
            "schopnosti": [ability(row) for row in profile["abilities"]],
            "priority": list(profile["priorities"])}
