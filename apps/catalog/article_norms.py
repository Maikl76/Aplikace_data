"""
Normy z článku (Články → článek → Normy z článku; docs/normy.md, docs/clanky.md).

Normu – průměr ± SD nebo percentily skupiny sportovců – jde z článku dostat dvěma cestami:

- **z textu a z tabulek** ji vypíše AI při zpracování článku (podklady „referenční
  hodnoty“): každá skupina s doslovnou větou nebo řádkem tabulky, ve kterém aplikace
  čísla ověřila, a s podmínkami (sport, pohlaví, věk, úroveň, hmotnost, počet);
- **z grafu** ji odečte člověk klikáním (stránka Odečíst z grafu): obrázek grafu se
  vloží do stránky, dvě hodnoty na ose určí měřítko, klik na průměr a konec chybové
  úsečky dá průměr a SD (bez SD norma nejde). Hodnota je přibližná – norma je tak
  označená.

Každý návrh jde do Norem jako návrh ke schválení (apps.catalog.norms) – rozhoduje ten,
kdo za skupinu odpovídá. Článek zůstane u normy jako zdroj, věta z článku (nebo místo
grafu a body) v podkladech normy.
"""

from __future__ import annotations

from .models import ARTICLE_ORIGINS, PERCENTILE_KEYS, Norm
from .norms import LEVELS, normalize

FROM_TEXT, FROM_TABLE, FROM_GRAPH = "text", "tabulka", "graf"
ORIGIN_LABELS = ARTICLE_ORIGINS
MAX_GRAPH_GROUPS = 12


def citation(article) -> str:
    """Citace normy z článku v knihovně: autoři (rok). Název. Časopis."""
    from .norm_views import citation_of

    return citation_of(article)[:500]


def _fold(text: str) -> str:
    from .norms import _fold as fold

    return fold(text)


def guess_metric(article, name: str, metrics):
    """Ukazatel katalogu k veličině z článku: přiřazený k článku, jinak podle názvu."""
    wanted = _fold(name)
    if not wanted:
        return None
    linked = {m.pk for m in article.metrics.all()}
    ranked = sorted(metrics, key=lambda m: m.pk not in linked)
    for metric in ranked:
        names = {_fold(metric.name), _fold(metric.code.replace("_", " "))}
        if wanted in names or any(n and (n in wanted or wanted in n) for n in names):
            return metric
    return None


def guess_sport(text: str, sports):
    """Sport z popisu skupiny („hokejisté, muži“) – jen ze sportů v rozsahu účtu."""
    folded = _fold(text)
    for sport in sports:
        stem = _fold(sport.name)[:5]
        if stem and stem in folded:
            return sport
    return None


def _value(number) -> str:
    return "" if number is None else f"{number:g}"


def candidates(article, metrics, sports) -> list[dict]:
    """
    Referenční hodnoty z podkladů článku jako předvyplněné návrhy normy: ukazatel,
    podmínky platnosti, hodnoty a věta z článku; u už navržené odkaz na normu.
    """
    basis = article.ai_podklady or {}
    items = [i for i in basis.get("referencni_hodnoty") or []
             if isinstance(i, dict) and i.get("citace")]
    proposed = {n.ai.get("clanek_polozka"): n for n in Norm.objects.filter(article=article)
                .exclude(ai__isnull=True).select_related("metric")
                if isinstance(n.ai, dict) and n.ai.get("clanek_polozka") is not None}
    out = []
    for index, item in enumerate(items):
        group = item.get("skupina") or ""
        metric = guess_metric(article, item.get("velicina") or "", metrics)
        sport = guess_sport(" ".join(filter(None, [item.get("sport"), group])), sports)
        level = normalize(item.get("uroven") or "", LEVELS) or ""
        percentiles = item.get("percentily") or {}
        data = {
            "metric": str(metric.pk) if metric else "", "sport": str(sport.pk) if sport else "",
            "sex": item.get("pohlavi") if item.get("pohlavi") in ("F", "M") else "",
            "age_min": _value(item.get("vek_od")), "age_max": _value(item.get("vek_do")),
            "level": level, "mass_min": _value(item.get("hmotnost_od")),
            "mass_max": _value(item.get("hmotnost_do")),
            "mean": _value(item.get("prumer")), "sd": _value(item.get("sd")),
            "sample_size": _value(item.get("n")),
            **{f"p{p}": _value(percentiles.get(p)) for p in PERCENTILE_KEYS},
        }
        out.append({"index": index, "item": item, "data": data,
                    "origin": item.get("zdroj") if item.get("zdroj") in (FROM_TEXT, FROM_TABLE)
                    else FROM_TEXT,
                    "percentiles": [(p, data[f"p{p}"]) for p in PERCENTILE_KEYS],
                    "norm": proposed.get(index)})
    return out


def form_data(post, article) -> dict:
    """Data formuláře normy (catalog.norm_views._parse) z návrhu u článku."""
    from .norm_views import FIELDS, PERCENTILES

    data = {f: (post.get(f) or "").strip() for f in FIELDS}
    data.update({f"p{p}": (post.get(f"p{p}") or "").strip() for p in PERCENTILES})
    data.update({"side": "", "mode": "", "speed": "", "protocol": "",
                 "source_citation": citation(article), "source_doi": article.doi or "",
                 "article": str(article.pk), "note": "", "reason": ""})
    return data


def propose(article, user, values: dict, *, origin: str, detail: str, ai: dict) -> Norm:
    """Návrh normy z článku – do Norem ke schválení (rozhoduje, kdo za skupinu odpovídá)."""
    from . import norms

    values = dict(values)
    metric = values.pop("metric")
    return norms.propose(metric, user=user, organization=user.organization, **values,
                         detail=detail[:4000], ai={"z_clanku": origin, **ai})


def graph_groups(payload) -> tuple[list[dict], list[str]]:
    """
    Body odečtené z grafu (JSON ze stránky): [{"popis", "prumer", "sd", …}] → ověřené
    skupiny a chyby. Čísla počítá prohlížeč z kalibrace osy; tady se jen kontrolují.
    """
    import math

    errors, groups = [], []
    rows = payload if isinstance(payload, list) else []
    for number, row in enumerate(rows[:MAX_GRAPH_GROUPS], start=1):
        if not isinstance(row, dict):
            continue
        if row.get("sd") in (None, ""):
            errors.append(f"Skupina {number}: chybí SD – klikněte i na konec chybové úsečky.")
            continue
        try:
            mean, sd = float(row.get("prumer")), float(row["sd"])
        except (TypeError, ValueError):
            errors.append(f"Skupina {number}: průměr nebo SD není číslo.")
            continue
        if not (math.isfinite(mean) and math.isfinite(sd)) or sd <= 0:
            errors.append(f"Skupina {number}: průměr nebo SD nejde použít.")
            continue
        groups.append({"popis": " ".join(str(row.get("popis") or "").split())[:200],
                       "prumer": round(mean, 4), "sd": round(sd, 4),
                       "pohlavi": row.get("pohlavi") if row.get("pohlavi") in ("F", "M") else "",
                       "vek_od": row.get("vek_od") or "", "vek_do": row.get("vek_do") or "",
                       "uroven": row.get("uroven") or "", "n": row.get("n") or ""})
    if not groups and not errors:
        errors.append("Odečtěte aspoň jednu skupinu: klik na průměr a na konec chybové "
                      "úsečky.")
    return groups, errors
