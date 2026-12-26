"""
Fakta pro jazykový model.

Model nedostane přístup k databázi ani k surovým datům – dostane tenhle
výtah. Všechno v něm je spočítané pravidly a analytikou a **zaokrouhlené
přesně tak, jak se to smí objevit v textu**. Kontrola čísel pak porovnává
text proti tomuhle výtahu; model tedy nemůže napsat číslo, které tu není.

Klient vystupuje pod pseudonymním kódem. Jméno model nikdy nedostane.
"""

from apps.analytics import queries
from apps.analytics.services import NEED_PERCENTILES, NEED_SD, NormIndex, find_norm
from apps.catalog.models import ProtocolMetric
from apps.catalog.thresholds import UNSET, mdc_on, resolve, swc_value

from . import followup, narrative
from .results import change_verdict

MAX_METRICS = 20
MAX_ASYMMETRIES = 5
# text To hlavní je jeden pro všechny (apps.reports.readers)
READERS = "klient, jeho trenér i lékař (jeden text pro všechny)"


def build(session, findings, citations, *, composition=None, adjustments=None) -> dict:
    """
    Fakta pro model a pro kontrolu čísel. S ``composition`` (skladba zprávy) jen
    z bloků, které ve zprávě jsou – o skryté části model nic nedostane, a proto
    o ní nic nenapíše (blocks.filter_facts). S ``adjustments`` (úpravy zprávy)
    bez skrytých nálezů, doporučení a ukazatelů a s přeformulovaným zněním.
    """
    from . import adjust, blocks, souvislosti

    findings = adjust.apply_findings(findings, adjustments)
    hidden = adjust.hidden_metrics(adjustments, session)     # výsledky vyřazené z téhle zprávy
    # souvislosti mezi metodikami mají vlastní kapitolu i vlastní fakta (bez genotypu)
    regular = [f for f in findings if not souvislosti.is_connection(f)]

    subject = session.subject
    facts = {
        "ctenar": READERS,
        "kontext": _context(session),
        "klient": {
            "kod": subject.code,
            "sport": str(subject.sport) if subject.sport_id else "neuvedeno",
            "pohlavi": subject.get_sex_display().lower(),
            "vek": subject.age_on(session.date),
            "uroven": subject.get_level_display().lower(),
        },
        "datum_mereni": session.date.strftime("%d. %m. %Y"),
        "protokoly": sorted({run.protocol.name for run in session.protocol_runs.all()}),
        "nalezy": [
            {"zavaznost": f.get_severity_display().lower(), "text": f.text}
            for f in regular if not f.suppressed
        ],
        "nalezy_bez_doporuceni": [
            {"text": f.text, "duvod": f.suppressed_reason}
            for f in findings if f.suppressed
        ],
    }
    # jen když nějaké jsou – fakta (a otisk souhrnu) zpráv bez souvislostí se nemění
    if linked := souvislosti.facts(findings, adjustments):
        facts["souvislosti"] = linked
    # produkty dne: co klient absolvoval a co dostává (jen den s produkty)
    from apps.measurements import selection

    if products := selection.report_products(session):
        facts["produkty"] = [{"nazev": p["nazev"], "co_absolvoval": p["absolvuje"],
                              "co_dostane": p["dostane"]} for p in products]
    facts |= {
        "doporuceni_z_pravidel": narrative.recommendations(findings, adjustments),
        "klicove_metriky": _key_metrics(session),
        "cile": _goals(session),
        "doporuceni_z_minula": followup.facts(session),
        "vyvoj": _trends(session),
        "asymetrie": _asymmetries(session),
        "cmj_ods": _ods(session, hidden),
        "podminky": _conditions(session),
        "rpe": _rpe(session),
        "citace": [_citation(c, i) for i, c in enumerate(citations, start=1)],
    }
    # prahy a tréninkové zóny zátěžového testu – jen den s testem se zónami (fakta a otisk
    # souhrnu ostatních zpráv se nemění)
    from . import zones_report

    if zone_items := zones_report.for_session(session, refresh=False):
        facts["treninkove_zony"] = zones_report.facts(zone_items)
    # co výsledky znamenají pro sport – jen když sport má platné nároky (fakta a otisk
    # souhrnu zpráv jiných sportů se nemění)
    from . import sport_profile

    if profile := sport_profile.build(session, hidden=hidden):
        # odkud je cílové pásmo, má podrobná zpráva pro lékaře u ukazatele – text bez zdrojů
        facts["profil_sportu"] = sport_profile.facts(profile, sources=False)
    return adjust.filter_facts(blocks.filter_facts(facts, composition, session, hidden=hidden),
                               adjustments, session)


def _citation(item: dict, index: int) -> dict:
    """
    Článek pro model: co zjistil a s jakými omezeními – shrnutí, které
    ověřil člověk, ne celý abstrakt. Jen vyplněná pole.
    """
    article = item["article"]
    out = {"cislo": item.get("number", index), "zdroj": str(article)}
    if reason := item.get("reason"):
        out["proc_je_tu"] = reason
    if article.evidence_level:
        out["uroven_dukazu"] = article.get_evidence_level_display().lower()
    # jen hlavní zjištění, které někdo vyplnil a schválil – interní poznámka kurátora
    # bývá knihovnická („Sborník…, v PubMedu není“) a modelu by nic neřekla
    if finding := article.key_finding.strip():
        out["hlavni_zjisteni"] = finding
    if article.limitations.strip():
        out["omezeni"] = article.limitations.strip()
    if population := article.population_text():
        out["populace_studie"] = population
    out["populace_odpovida"] = item["population_matches"]
    return out


def _context(session) -> dict:
    """
    Proč se testovalo: cíl a období z objednávky (nebo z testovacího dne)
    a zranění, které uvedl klient. Jen to, co je vyplněné.
    """
    from django.conf import settings

    out = {}
    if session.season_phase:
        out["treninkove_obdobi"] = session.get_season_phase_display().lower()
    try:
        from apps.booking.models import Participant
    except ImportError:  # objednávky nejsou nainstalované
        return out
    participant = (Participant.objects.filter(session=session).select_related("request")
                   .first())
    if participant is None:
        return out
    request = participant.request
    out["cil_testovani"] = request.get_goal_display().lower()
    if request.goal_note.strip():
        out["cil_upresneni"] = request.goal_note.strip()
    if request.season_phase and "treninkove_obdobi" not in out:
        out["treninkove_obdobi"] = request.get_season_phase_display().lower()
    if settings.IDENTITY_ENCRYPTION_KEY:
        try:
            if injury := participant.injury.strip():
                out["zraneni_uvedene_klientem"] = injury
        except Exception:  # jiný klíč – raději bez zranění než pád zprávy
            pass
    return out


def _norm_words(z: float, metric) -> str:
    """Slovně, ať model nemusí z-skóre vykládat sám (a vykládá ho stejně)."""
    from apps.catalog.models import Direction

    if -1 <= z <= 1:
        return "v pásmu běžném pro srovnatelnou populaci"
    above = z > 1
    if metric.direction == Direction.HIGHER:
        return "nad normou (příznivě)" if above else "pod normou (nepříznivě)"
    if metric.direction == Direction.LOWER:
        return "nad normou (nepříznivě)" if above else "pod normou (příznivě)"
    return "nad normou" if above else "pod normou"


def _percentile_words(norm, value: float, metric) -> str:
    """Postavení v percentilech normy slovně – jen podle percentilů, které zdroj uvádí."""
    from apps.catalog.models import Direction

    points = dict(norm.percentile_points())
    position = norm.percentile_position(value)["text"]
    if 25 in points and value < points[25]:
        above = False
    elif 75 in points and value > points[75]:
        above = True
    elif 25 in points and 75 in points:
        return f"mezi 25. a 75. percentilem, v pásmu běžném pro srovnatelnou populaci ({position})"
    else:
        return f"v percentilech normy {position}"
    where = "nad 75. percentilem" if above else "pod 25. percentilem"
    if metric.direction == Direction.HIGHER:
        return f"{where} (příznivě, {position})" if above else f"{where} (nepříznivě, {position})"
    if metric.direction == Direction.LOWER:
        return f"{where} (nepříznivě, {position})" if above else f"{where} (příznivě, {position})"
    return f"{where} ({position})"


MAX_TREND_POINTS = 5


def _trends(session) -> list[dict]:
    """Vývoj klíčových metrik za víc měření (jen řady se třemi a víc body)."""
    from .results import trend_series

    out = []
    for series in trend_series(session, limit=8):
        points = series["points"][-MAX_TREND_POINTS:]
        if len(points) < 3:
            continue
        metric = series["metric"]
        out.append({
            "metrika": metric.name,
            "upresneni": _qualifiers(series["qualifiers"]),
            "jednotka": metric.unit,
            "mereni": [{"datum": day.strftime("%d. %m. %Y"),
                        "hodnota": round(value, metric.decimals)} for day, value in points],
        })
    return out


def _conditions(session) -> dict:
    """Prostředí a stav klienta – jen to, co je vyplněné."""
    out = {}
    if session.temperature_c is not None:
        out["teplota_c"] = round(session.temperature_c, 1)
    if session.humidity_pct is not None:
        out["vlhkost_procent"] = round(session.humidity_pct)
    if session.fatigue_rating:
        out["subjektivni_unava_1_10"] = session.fatigue_rating
    if session.season_phase:
        out["faze_sezony"] = session.get_season_phase_display().lower()
    return out


def _rpe(session) -> list[dict]:
    """Vnímané úsilí (RPE) po testech nebo za celý den."""
    from apps.measurements import questionnaires

    out = []
    for item in questionnaires.summary(session):
        if item["questionnaire"].code != questionnaires.RPE:
            continue
        for a in item["answers"]:
            out.append({"po_testu": item["after"] or "celý testovací den",
                        "hodnota": a["value"], "skala": f"0–{a['max']}",
                        "slovne": a["label"]})
    return out


PLAIN_CHANGE = "jen změna, bez posouzení (laboratoř chybu měření nepoužívá)"


def _assessment(metric, delta: float, mdc=UNSET, swc=None) -> str:
    """
    Slovní posouzení změny proti MDC – stejná slova pro minule, sezónu i období.
    ``mdc`` = hodnota pro klienta (skupina); bez ní obecná hodnota ukazatele.
    ``swc`` (pro klienta) doplní u skutečné změny praktickou významnost.
    """
    if not mdc_on():                # MDC vypnuté (Co aplikace ukazuje)
        return PLAIN_CHANGE
    mdc = resolve(metric, mdc)
    if mdc is None:
        return "nelze posoudit, metrika nemá stanovenou MDC"
    if abs(delta) >= mdc:
        smer, _ = change_verdict(metric, delta, mdc)
        smer = "posun" if smer == "skutečný posun" else smer
        text = f"{smer} přesahující chybu měření"
        if (value := swc_value(swc)) is not None:
            text += (", prakticky významná změna (nad SWC)" if abs(delta) >= value
                     else ", ale menší než nejmenší prakticky významná změna (SWC)")
        return text
    return "v pásmu chyby měření, bez prokazatelného posunu"


def _series_of_day(session) -> dict:
    """Řady klíčových metrik končící tímto dnem – pro srovnání se sezónou a maximem."""
    out = {}
    for s in queries.primary_metric_series(session.subject, limit_metrics=50, until=session.date):
        if s["points"][-1][0] != session.date:
            continue
        q = s["qualifiers"]
        out[(s["metric"].code, q["side"], q["mode"], q["speed"], q["segment"])] = s
    return out


def _long_term(metric, points, value, subject, mdc=UNSET, swc=None) -> dict:
    """
    Proti výchozímu měření, od začátku sezóny, osobní maximum a vývoj za 12 měsíců
    – do položky klíčové metriky. ``mdc`` = hodnota pro klienta (skupina).
    """
    from apps.analytics.compare import compare

    d = metric.decimals
    mdc = resolve(metric, mdc)
    cmp = compare(metric, points, sport=subject.sport, baseline_date=subject.baseline_date,
                  baseline_label=subject.baseline_label, mdc=UNSET if mdc is None else mdc,
                  swc=swc)
    item = {}
    if (b := cmp["baseline"]) and not b["is_baseline"]:
        item["proti_vychozimu_mereni"] = {
            "vychozi_mereni": b["date"].strftime("%d. %m. %Y"),
            **({"popis": b["label"]} if b["label"] else {}),
            "hodnota": round(b["value"], d),
            "zmena": round(round(value, d) - round(b["value"], d), d),
            "procent": b["pct"],
            "posouzeni": _assessment(metric, value - b["value"], mdc, swc),
        }
    elif b:
        item["proti_vychozimu_mereni"] = "toto je výchozí měření"
    if cmp["season"]:
        c = cmp["season"]
        item["od_zacatku_sezony"] = {
            "prvni_mereni": c["date"].strftime("%d. %m. %Y"), "hodnota": round(c["value"], d),
            "zmena": round(round(value, d) - round(c["value"], d), d),
            "posouzeni": _assessment(metric, value - c["value"], mdc, swc),
        }
    elif cmp["season_first"]:
        item["od_zacatku_sezony"] = "první měření v sezóně"
    if cmp["best"]:
        b = cmp["best"]
        item["osobni_maximum"] = {"hodnota": round(b["value"], d),
                                  "datum": b["date"].strftime("%d. %m. %Y"), "stav": b["state"]}
    if cmp["period"]:
        pr = cmp["period"]
        item["za_12_mesicu"] = {
            "zmena": round(round(value, d) - round(pr["value"], d), d), "procent": pr["pct"],
            "pocet_mereni": pr["count"], "posouzeni": _assessment(metric, value - pr["value"], mdc, swc),
        }
    return item


def _goals(session) -> list[dict]:
    """Cíle klienta k datu měření: cíl, aktuální hodnota, kolik zbývá a posouzení proti MDC."""
    from apps.subjects import goals as goals_module

    out = []
    for p in goals_module.goals_for(session.subject, until=session.date, today=session.date):
        if p.current is None:
            continue
        d = p.metric.decimals
        item = {"metrika": p.metric.name, "jednotka": p.metric.unit, "cil": round(p.target, d),
                "aktualni": round(p.current, d), "zbyva": p.remaining_shown,
                "posouzeni": p.verdict()}
        if p.goal.due_date:
            item["do"] = p.goal.due_date.strftime("%d. %m. %Y")
        if p.reached_on:
            item["splneno"] = p.reached_on.strftime("%d. %m. %Y")
        out.append(item)
    return out


def _key_metrics(session) -> list[dict]:
    """Klíčové metriky dne: hodnota, změna proti minule, sezóna a maximum, srovnání s normou."""
    primary = set(
        ProtocolMetric.objects.filter(is_primary=True).values_list("metric__code", flat=True)
    )
    current = queries.session_metric_values(session)
    previous = queries.previous_session_values(session)
    series = _series_of_day(session)
    norms = NormIndex(own_data=session.organization)

    out = []
    for key, entry in sorted(current.items(), key=lambda kv: kv[1]["metric"].name):
        metric = entry["metric"]
        if metric.code not in primary:
            continue
        d = metric.decimals
        where = {"side": entry["side"], "mode": entry.get("mode", ""),
                 "speed": entry.get("speed"), "protocol": entry.get("protocol"),
                 "day": session.date}
        mdc = norms.thresholds.mdc(metric, session.subject, **where)
        swc = norms.thresholds.swc(metric, session.subject, **where)
        item = {
            "metrika": metric.name,
            "upresneni": _qualifiers(entry),
            "hodnota": round(entry["value"], d),
            "jednotka": metric.unit,
        }

        before = previous.get(key)
        if before is not None:
            delta = entry["value"] - before["value"]
            item["predchozi_hodnota"] = round(before["value"], d)
            # Rozdíl zaokrouhlených hodnot, ne zaokrouhlený rozdíl: čtenář
            # si ho ověří odečtením čísel, která vidí (37,5 − 36,9 = 0,6).
            item["zmena"] = round(item["hodnota"] - item["predchozi_hodnota"], d)
            item["zmena_posouzeni"] = _assessment(metric, delta, mdc, swc)
            if mdc is not None:
                item["mdc"] = round(mdc.value, d)
                if not mdc.is_general:          # MDC pro skupinu, do které klient patří
                    item["mdc_plati_pro"] = mdc.scope
            if swc is not None:                 # nejmenší prakticky významná změna
                item["swc"] = round(swc.value, d + 1)
                if not swc.is_general:
                    item["swc_plati_pro"] = swc.scope
        if (s := series.get(key)) and len(s["points"]) > 1:
            item.update(_long_term(metric, s["points"], entry["value"], session.subject,
                                   s.get("mdc", UNSET), s.get("swc")))

        # z-skóre z nejkonkrétnější normy s průměrem ± SD, postavení v percentilech
        # z nejkonkrétnější normy s percentily; u obou pro koho platí a zdroj
        where_norm = {"side": entry["side"], "mode": entry["mode"], "speed": entry["speed"],
                      "protocol": entry.get("protocol"), "day": session.date, "norms": norms}
        norm = find_norm(metric, session.subject, need=NEED_SD, **where_norm)
        if norm is not None and (z := norm.z_score(entry["value"])) is not None:
            item["z_skore_vuci_norme"] = round(z, 1)
            item["norma_prumer"] = round(norm.mean, d)
            item["vuci_norme"] = _norm_words(z, metric)
            item["norma_zdroj"] = norm.short_source
            if not norm.is_general:
                item["norma_plati_pro"] = norm.scope_label
        pct = find_norm(metric, session.subject, need=NEED_PERCENTILES, **where_norm)
        if pct is not None and (position := pct.percentile_position(entry["value"])):
            item["percentil_vuci_norme"] = position["text"]
            item["postaveni_v_percentilech"] = _percentile_words(pct, entry["value"], metric)
            if norm is None or pct.pk != norm.pk:
                item["percentily_zdroj"] = pct.short_source
                if not pct.is_general:
                    item["percentily_plati_pro"] = pct.scope_label
        # pořadí rozhodování (docs/postaveni.md): vlastní data pracoviště mají přednost
        qualifiers = {"side": entry["side"], "mode": entry.get("mode", ""),
                      "speed": entry.get("speed"), "segment": entry.get("segment", "")}
        band = (norms.own.band_for(session.subject, metric, qualifiers, day=session.date)
                if norms.own is not None and metric.own_data is not False else None)
        if band is not None:
            item["vuci_vlastnim_datum"] = (f"{band.position(entry['value'])['text']} "
                                           "skupiny klientů pracoviště")
            item["vlastni_data_pasmo"] = f"P25–P75 {band.range_txt} {metric.unit}".strip()
            item["vlastni_data_skupina"] = f"{band.group_text}, n = {band.n}"
            item["postaveni_podle"] = "vlastní data"
        elif "vuci_norme" in item or "postaveni_v_percentilech" in item:
            item["postaveni_podle"] = "norma"
        # metodik může zvolit víc srovnání: vedle hlavní normy i druhá opora (vlastní hodnoty
        # laboratoře, nebo norma z literatury)
        if other := _other_comparison(metric, entry["value"], session.subject, norm or pct,
                                      where_norm):
            item["dalsi_srovnani"] = other

        out.append(item)
        if len(out) >= MAX_METRICS:
            break
    return out


def _other_comparison(metric, value, subject, main, where) -> dict | None:
    """
    Druhá opora srovnání, když metodik zvolil normu z literatury i vlastní hodnoty laboratoře:
    ta, která není hlavní (``main``). Jinak None.
    """
    from .results import against_norms

    if main is None:
        return None
    found = against_norms(metric, value, subject, lab=not main.lab_value, **where)
    if found is None:
        return None
    norm, pct = found["norm"], found["norm_pct"]
    source = norm or pct
    out = {"podle": "vlastní hodnoty laboratoře" if source.lab_value else "norma z literatury",
           "zdroj": source.short_source}
    if norm is not None:
        out |= {"prumer": round(norm.mean, metric.decimals),
                "z_skore": round(norm.z_score(value), 1),
                "slovy": _norm_words(norm.z_score(value), metric)}
    if pct is not None:
        out["percentil"] = found["pct_txt"]
    if not source.is_general:
        out["plati_pro"] = source.scope_label
    return out


def _ods(session, hidden=()) -> dict | None:
    """Výsledek – příčina – strategie u CMJ, aby model uměl říct, proč se výška změnila."""
    from .results import protocol_results

    for block in protocol_results(session, hidden=hidden):
        if not block["ods"]:
            continue
        out = {"interpretace": text} if (text := block["ods"]["text"]) else {}
        for group in block["ods"]["groups"]:
            items = []
            for row in group["rows"]:
                d = row["metric"].decimals
                item = {"metrika": row["metric"].name, "hodnota": round(row["value"], d),
                        "jednotka": row["metric"].unit}
                if row["verdict"]:
                    item["zmena_posouzeni"] = row["verdict"]
                    item["zmena"] = float(row["delta_txt"].replace("−", "-").replace(",", "."))
                items.append(item)
            out[group["role"]] = items
        return out
    return None


def _asymmetries(session, threshold_pct: float = 10.0) -> list[dict]:
    rows = sorted(queries.session_asymmetries(session, threshold_pct=threshold_pct),
                  key=lambda r: abs(r["index_pct"]), reverse=True)[:MAX_ASYMMETRIES]
    return [
        {
            "metrika": r["metric"].name,
            "upresneni": _qualifiers(r["qualifiers"]),
            "rozdil_procent": round(abs(r["index_pct"]), 1),
            # „vyšší“, ne „silnější“: u stability (plocha CoP) nebo časů je
            # vyšší hodnota horší, takže „silnější strana“ by lhala.
            "vyssi_hodnota": "vlevo" if r["index_pct"] > 0 else "vpravo",
            "nad_prahem": r["exceeds_threshold"],
            "prah_procent": round(threshold_pct),
        }
        for r in rows
    ]


def _qualifiers(q: dict) -> str:
    from apps.measurements.models import Mode, Side

    bits = []
    if q.get("segment"):
        bits.append(q["segment"])
    side = q.get("side")
    if side and side != Side.BILATERAL:
        bits.append(Side(side).label.lower())
    if q.get("mode"):
        bits.append(Mode(q["mode"]).label.lower())
    if q.get("speed") is not None:
        bits.append(f"{q['speed']:g} °/s")
    return ", ".join(bits)
