"""
Laboratoř a zápis výsledků: kdo test dělá a jak genotypy píše (apps/genetics/notation.py).

Potvrzuje se jednou podle vzorového výsledku – správce nebo kterýkoli garant, a jen v laboratoři:
když se zápis mění a výsledky už jsou opsané, musí se rozhodnout, zda se mají přečíst znovu.
Zvenku je stránka jen ke čtení.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import redirect, render

from apps.core import entrance
from apps.core.audit import record
from apps.core.models import AuditLog

from . import notation
from .models import Domain, person_label
from .views import _catalog, _denied, _is_admin

REREAD, KEEP = "precist", "nechat"


def may_confirm(user) -> bool:
    return _is_admin(user) or _catalog(Domain, user).filter(guarantors=user).exists()


def _row(item, post=None) -> dict:
    """Gen s možnými zápisy; u genu, kde to z písmen nejde poznat, se nic nepředvybere."""
    variant, now = item.variant, notation.current(item)
    ambiguous = notation.is_ambiguous(variant)
    chosen = now.key if item.confirmed_at or (item.genotype_map and not ambiguous) else (
        "" if ambiguous else notation.CARD)
    own = dict((g, lab) for lab, g in now.writes) if now.key == notation.OTHER else {}
    if post is not None:
        chosen = post.get(f"zapis_{item.pk}", "")
        own = {g: post.get(f"vlastni_{item.pk}_{g}", "") for g in variant.genotypes}
    return {
        "item": item, "variant": variant, "ambiguous": ambiguous, "chosen": chosen,
        "forms": notation.forms(variant), "options": notation.options(variant),
        "own": [(g, variant.genotype_label(g), own.get(g, "")) for g in variant.genotypes],
        "confirmed_by": person_label(item.confirmed_by) or item.confirmed_by_name,
    }


def _chosen_form(row: dict, post):
    """Vybraný zápis genu, None = zatím nevím; chybný vlastní zápis je ValueError."""
    key = row["chosen"]
    if key == notation.OTHER:
        return notation.own_form(row["variant"], {
            g: post.get(f"vlastni_{row['item'].pk}_{g}", "") for g in row["variant"].genotypes})
    return next((f for f in row["forms"] if f.key == key), None)


def _changed_with_results(rows) -> list[dict]:
    """Geny, u kterých se zápis mění a už mají opsané výsledky (jejich počet je v ``results``)."""
    out = []
    for row in rows:
        if row["form"] is None or notation.same(row["item"], row["form"]):
            continue
        row["results"] = notation.samples_of(row["item"]).count()
        if row["results"]:
            out.append(row)
    return out


@login_required
def notation_page(request):
    from .setup_views import _panel_for

    user = request.user
    may = may_confirm(user) and not entrance.is_outer()
    # nový gen v panelu ještě být nemusí (a na novém pracovišti ani panel) – doplní se tady
    panel = _panel_for(user) if may else notation.panel_of(user)
    items = notation.items(panel)
    rows, changed = [], []
    if request.method == "POST":
        if entrance.is_outer():
            return _denied(request, "Zápis výsledků se potvrzuje z počítače v laboratoři, kde "
                                    "je vzorový výsledek i opsané výsledky klientů.")
        if not may:
            return _denied(request, "Zápis laboratoře potvrzuje správce nebo garant.")
        rows = [_row(i, request.POST) for i in items]
        done = _save(request, panel, rows)
        if done is not None:
            return done
        changed = [r for r in rows if r.get("results")]
    rows = rows or [_row(i) for i in items]
    return render(request, "genetics/lab.html", {
        "panel": panel, "rows": rows, "may": may, "changed": changed,
        "outer": entrance.is_outer(), "question": notation.LAB_QUESTION,
        "any_ambiguous": any(r["ambiguous"] for r in rows),
        "ready": bool(items) and all(i.confirmed_at for i in items),
        "provider": (request.POST.get("laborator", "") if request.method == "POST"
                     else panel.provider if panel else ""),
    })


def _save(request, panel, rows):
    """Uloží potvrzený zápis; None = na stránce něco chybí (zůstanou vyplněné hodnoty)."""
    post, user = request.POST, request.user
    try:
        for row in rows:
            row["form"] = _chosen_form(row, post)
    except ValueError as exc:
        messages.error(request, str(exc))
        return None
    if not post.get("porovnano"):
        messages.error(request, "Zaškrtněte, že jste zápis porovnali se vzorovým výsledkem "
                                "z laboratoře.")
        return None
    changed = _changed_with_results(rows)
    how = post.get("drive")
    if changed and how not in (REREAD, KEEP):
        messages.error(request, "Zápis se mění u genů, které už mají opsané výsledky – vyberte "
                                "dole, co s nimi.")
        return None
    reread = 0
    with transaction.atomic():
        panel.provider = post.get("laborator", "").strip()[:200]
        panel.save(update_fields=["provider", "updated_at"])
        for row in rows:
            item = row["item"]
            if row["form"] is None:
                item.confirmed_at = item.confirmed_by = None
                item.confirmed_by_name = ""
                item.save(update_fields=["confirmed_at", "confirmed_by", "confirmed_by_name"])
                continue
            reread += notation.confirm(item, row["form"], by=user,
                                       reread=how == REREAD and row in changed)
    record(request, AuditLog.Action.UPDATE, panel, genetika="zapis_laboratore",
           geny=[r["variant"].gene for r in rows if r["form"] is not None], precteno=reread)
    left = [r["variant"].topic for r in rows if r["form"] is None]
    if left:
        messages.warning(request, "Uloženo. Zápis zbývá potvrdit u: " + ", ".join(left)
                         + ". Výsledky ostatních genů už opsat jde.")
    else:
        messages.success(request, "Zápis laboratoře je potvrzený, výsledky jde opisovat.")
    if reread:
        messages.warning(request, f"Znovu přečtené výsledky, u kterých se změnil genotyp: "
                                  f"{reread}. Dřív vydané zprávy mají starý výklad – vydejte "
                                  "jejich novou verzi.")
    return redirect("genetics_lab" if left else "genetics_genes")
