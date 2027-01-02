"""Filtry pro bloky zprávy (volby bloků se uplatní až při vykreslení)."""

from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
def rozpis(text):
    """
    Doporučení po řádcích (apps.reports.goal_plan): cíl tučně, u dalších řádků popisek, cviky
    odsazené. Zalomení je i jako <br>, podle něj se řádky poznají při úpravě kliknutím (markup).
    """
    from apps.reports.goal_plan import GOAL, LABELS

    lines = (text or "").splitlines()
    if len(lines) < 2:
        return text or ""
    out = []
    for line in lines:
        label, colon, rest = line.partition(":")
        if not colon or label not in LABELS:
            out.append(format_html('<span class="rozpis{}">{}</span>',
                                   " bod" if line[:1] in "•-–" else "", line))
        elif label == GOAL:
            out.append(format_html('<strong class="rozpis cil">{}</strong>', line))
        else:
            out.append(format_html('<span class="rozpis"><strong>{}:</strong>{}</span>',
                                   label, rest))
    return mark_safe("<br>\n".join(out))      # každý řádek už je ošetřený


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
    """
    Prvních n položek (n z volby bloku). Graf má svoje místo (``place``) i s vyřazenými: když
    někdo jeden vyřadí, další se místo něj neukáže.
    """
    try:
        return [item for index, item in enumerate(items or [])
                if item.get("place", index) < int(count)]
    except (TypeError, ValueError):
        return items


@register.filter
def jmeno(row, names):
    """Týmová zpráva: jméno klienta podle toho, kdo zprávu čte – jinak kód."""
    try:
        return (names or {}).get(row["pk"]) or row["kod"]
    except (TypeError, KeyError):
        return ""


@register.filter
def radky(text):
    """Text po řádcích bez prázdných – v krátké zprávě je řádek jedna věta."""
    return [line.strip() for line in str(text or "").splitlines() if line.strip()]
