"""
Tréninkové zóny u testu (Metodika testování → Další nastavení → Testy → test → Tréninkové zóny).

Metodik testu zapne zóny a vybere: zatížení (výkon na kole a veslařském trenažéru, rychlost
na běžeckém pásu), z jakých prahů se zóny počítají, metody laktátových prahů a tabulku zón.
Zapnutí doplní testu ukazatele prahů (Výkon na VT1, Tep na VT1… a vypočtené LT1, LT2).

Výpočet: apps/analytics/zones.py, data: apps/analytics/zone_data.py, popis: docs/zony.md.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from apps.analytics import zone_data
from apps.analytics import zones as z
from apps.core import access, entrance
from apps.core.audit import record
from apps.core.models import AuditLog

from . import protocol_setup as setup
from .models import Protocol


def _from_post(post) -> dict:
    """Nastavení zón z formuláře (řádky zón v pořadí, jak jsou na stránce)."""
    names, anchors = post.getlist("zona_nazev"), post.getlist("zona_kotva")
    percents, texts = post.getlist("zona_procent"), post.getlist("zona_text")
    rows = []
    for index, name in enumerate(names):
        rows.append({
            "nazev": name,
            "do": {"kotva": anchors[index] if index < len(anchors) else "",
                   "procent": percents[index] if index < len(percents) else ""},
            "text": texts[index] if index < len(texts) else "",
        })
    return {
        "zatizeni": post.get("zatizeni", ""),
        "prahy": post.get("prahy", ""),
        "lt1": {"metoda": post.get("lt1_metoda", ""), "hodnota": post.get("lt1_hodnota", "")},
        "lt2": {"metoda": post.get("lt2_metoda", ""), "hodnota": post.get("lt2_hodnota", "")},
        "zony": rows,
        "zdroj": post.get("zdroj", ""),
    }


def _form_rows(raw: dict) -> list[dict]:
    """Řádky zón pro formulář (i s neplatným zadáním, aby se nic nepřepisovalo)."""
    out = []
    for zone in raw.get("zony") or []:
        bound = zone.get("do") or {}
        out.append({"nazev": zone.get("nazev", ""), "kotva": bound.get("kotva") or "prah1",
                    "procent": bound.get("procent", "") if bound else "",
                    "text": zone.get("text", "")})
    return out


@login_required
def test_zones(request, pk):
    protocol = get_object_or_404(Protocol, pk=pk)
    if not setup.can_edit(request.user) or not access.test_allowed(request.user, protocol):
        messages.error(request, "Tréninkové zóny testu nastavuje správce nebo metodik "
                                "odpovědný za produkt, ve kterém test je.")
        return redirect("test_list")
    current = zone_data.setup_of(protocol)
    raw, errors = current or z.default_setup(), []
    if request.method == "POST":
        if "vypnout" in request.POST:
            zone_data.disable(protocol)
            record(request, AuditLog.Action.UPDATE, protocol, treninkove_zony="vypnuto")
            messages.success(request, f"Test „{protocol.name}“ už zóny nepočítá. Ukazatele "
                                      "a naměřené hodnoty zůstaly.")
            return redirect("test_zones", pk=protocol.pk)
        if "vychozi" in request.POST:
            raw = z.default_setup(request.POST.get("zatizeni"))
            raw["prahy"] = request.POST.get("prahy") or z.VENTILATORY
        else:
            raw = _from_post(request.POST)
            value, errors = z.validate(raw)
            if not errors:
                added = zone_data.enable(protocol, value)
                changed = entrance.lab(lambda: zone_data.recompute_protocol(protocol), None)
                record(request, AuditLog.Action.UPDATE, protocol, treninkove_zony=value)
                text = "Zóny jsou uložené." if current else (
                    f"Test „{protocol.name}“ teď počítá tréninkové zóny.")
                if added:
                    text += f" Do testu přibyly ukazatele: {', '.join(added)}."
                if changed:
                    text += f" Laktátové prahy se přepočítaly u {changed} měření."
                elif changed is None:
                    text += (" Laktátové prahy u dřívějších měření se přepočítají v laboratoři "
                             "(při otevření testu nebo zprávy).")
                messages.success(request, text)
                return redirect("test_zones", pk=protocol.pk)
    return render(request, "catalog/test_zones.html", {
        "protocol": protocol, "enabled": current is not None, "errors": errors,
        "data": raw, "rows": _form_rows(raw), "lt_hodnoty": _lt_values(raw),
        "loads": [(key, f"{spec['label']} ({spec['unit']})") for key, spec in z.LOADS.items()],
        "sources": list(z.SOURCES.items()),
        "lt1_methods": [(m, z.METHODS[m], z.METHOD_SOURCES[m]) for m in z.LT1_METHODS],
        "lt2_methods": [(m, z.METHODS[m], z.METHOD_SOURCES[m]) for m in z.LT2_METHODS],
        "anchors": [(key, z.ANCHOR_LABELS[key]) for key in z.ANCHORS],
        "metrics": _metrics(protocol, raw),
        "max_zones": z.MAX_ZONES,
    })


def _lt_values(raw) -> dict:
    """Hodnoty metod laktátových prahů do formuláře – číslo s čárkou, neplatné zadání jak je."""
    out = {}
    for key in ("lt1", "lt2"):
        value = (raw.get(key) or {}).get("hodnota")
        number = z.number(value)
        out[key] = (z.cz(number, 1) if number is not None and isinstance(value, (int, float))
                    else "" if value is None else str(value))
    return out


def _metrics(protocol, raw) -> dict:
    """Co laborant zapíše a co aplikace spočítá – názvy ukazatelů pro vysvětlení na stránce."""
    from apps.catalog.models import MetricDef

    load = raw.get("zatizeni") if raw.get("zatizeni") in z.LOADS else z.POWER
    names = dict(MetricDef.objects.filter(organization=None).values_list("code", "name"))
    return {
        "zapise": [names.get(code, code) for code in zone_data.entered_codes(load)],
        "spocita": [names.get(code, code) for code in zone_data.computed_codes(load)],
    }
