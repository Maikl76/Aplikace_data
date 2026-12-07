"""Filtry pro bloky zprávy (volby bloků se uplatní až při vykreslení)."""

from django import template

register = template.Library()


@register.filter
def klicove(results, only_key):
    """Výsledky testů jen s klíčovými ukazateli – test bez klíčového ukazatele vypadne."""
    if not only_key:
        return results
    out = []
    for block in results or []:
        rows = [r for r in block.get("rows", []) if r.get("is_primary")]
        if rows:
            out.append({**block, "rows": rows})
    return out


@register.filter
def prvnich(items, count):
    """Prvních n položek (n z volby bloku)."""
    try:
        return list(items or [])[:max(0, int(count))]
    except (TypeError, ValueError):
        return items


@register.filter
def jmeno(row, names):
    """Týmová zpráva: jméno sportovce podle toho, kdo zprávu čte – jinak kód."""
    try:
        return (names or {}).get(row["pk"]) or row["kod"]
    except (TypeError, KeyError):
        return ""
