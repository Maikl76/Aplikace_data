"""
Nastavení genetiky v aplikaci: kdo za co odpovídá, geny z Wordu a stránka Jak to funguje.
Geny a jejich texty vede gene_views.py, zápis laboratoře lab_views.py, novou kartu průvodce
kartou (card_wizard.py). Administrace Djanga zůstává jen „pro pokročilé“.
"""

import tempfile
from pathlib import Path

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse

from apps.core.audit import record
from apps.core.models import AuditLog, Role, User

from . import seed, services
from .cards_import import import_cards
from .models import (
    Domain,
    GenePanel,
    GeneVariant,
    PanelItem,
    person_label,
)
from .views import _catalog, _denied, _is_admin

PANEL_CODE = "panel-laboratore"


def _may_setup(user) -> bool:
    """Nastavení genetiky pro celé pracoviště (panel laboratoře, karty z Wordu): jen správce."""
    return _is_admin(user)


# --- kroky nastavení ---------------------------------------------------------------

def setup_steps(user) -> list[dict]:
    """Příprava genetiky ve třech krocích: kdo odpovídá, zápis laboratoře, texty genů."""
    from . import answers, notation

    genes = [g for g in answers.genes(user) if g.variant.is_active]
    without = [g for g in genes if not g.guarantors]
    panel = notation.panel_of(user)
    items = notation.items(panel)
    left = [i for i in items if i.confirmed_at is None]
    speaking = sum(1 for g in genes if g.in_report)
    editor = services.may_manage_cards(user)
    return [
        {"n": 1, "title": "Kdo za geny odpovídá", "done": bool(genes) and not without,
         "text": ("Každý gen má garanta." if genes and not without else
                  "Vyberte, kdo bude texty potvrzovat – stačí jedna osoba pro všechny geny."),
         "url": reverse("genetics_setup_guarantors"), "button": "Určit garanta",
         "admin_only": True},
        {"n": 2, "title": "Jak laboratoř píše výsledky", "done": bool(items) and not left,
         "text": ("Zápis je potvrzený podle vzorového výsledku." if items and not left else
                  "Potvrdí se jednou podle vzorového výsledku; bez toho nejde výsledek opsat."),
         "url": reverse("genetics_lab"), "button": "Potvrdit zápis"},
        {"n": 3, "title": "Co zpráva o genech řekne", "done": bool(genes) and speaking == len(genes),
         "text": (f"Zpráva umí mluvit o {speaking} {_of(len(genes))} genů."
                  if genes else "Zatím žádný gen."),
         "url": reverse("genetics_genes"), "button": "Geny", "admin_only": not editor,
         "who": "odpovídá garant, správce a určený metodik mohou text navrhnout"},
    ]


def clients_step(user) -> list[dict]:
    """Kolik klientů genetiky čeká na další krok – jen pro toho, kdo je vidí, a v laboratoři."""
    from apps.core import entrance

    from . import clients

    if entrance.is_outer() or not services.may_view_genotypes(user):
        return []
    waiting = [c for c in clients.clients(user) if c.waiting]
    if not waiting:
        return [{"n": 4, "title": "Klienti", "done": True, "text": "Na nic se nečeká.",
                 "url": reverse("genetics_clients"), "button": "Klienti"}]
    count = len(waiting)
    who = "klient čeká" if count == 1 else "klienti čekají" if count < 5 else "klientů čeká"
    return [{"n": 4, "title": "Klienti", "done": False, "count": count,
             "text": f"{count} {who} na další krok. Na řadě je: {waiting[0].status}.",
             "url": waiting[0].url, "button": waiting[0].button}]


def _of(count: int) -> str:
    from apps.core.cestina import ze

    return ze(count)


# --- 1. garanti ---------------------------------------------------------------------

@login_required
def setup_guarantors(request):
    """
    Kdo za geny odpovídá: jedním výběrem jedna osoba pro všechny, nebo po oblastech.
    Oblast se přidává a upravuje na vlastní stránce (domain_views).
    """
    if not _is_admin(request.user):
        return _denied(request, "Kdo za geny odpovídá, nastavuje správce.")
    from .domain_views import is_default

    everything = list(_catalog(Domain, request.user)
                      .prefetch_related("guarantors", "variants", "metrics")
                      .order_by("order", "name"))
    for domain in everything:
        domain.vychozi = is_default(domain)
        domain.geny = sorted((v for v in domain.variants.all() if v.is_active),
                             key=lambda v: (v.order, v.gene))
    domains = [d for d in everything if d.is_active]
    people = list(User.objects.filter(organization=request.user.organization, is_active=True,
                                      role__in=(Role.ADMIN, Role.LAB, Role.METHODOLOGIST))
                  .order_by("last_name", "username"))
    if request.method == "POST":
        if request.POST.get("akce") == "vsem":
            person = next((p for p in people if str(p.pk) == request.POST.get("osoba")), None)
            if person is None:
                messages.error(request, "Vyberte, kdo bude za geny odpovídat.")
                return redirect("genetics_setup_guarantors")
            for domain in domains:
                domain.guarantors.set([person])
            text = f"Za všechny geny odpovídá {person_label(person)}."
        else:
            for domain in domains:
                chosen = request.POST.getlist(f"garant_{domain.pk}")
                domain.guarantors.set([p for p in people if str(p.pk) in chosen])
            text = "Uloženo, kdo za co odpovídá."
        record(request, AuditLog.Action.UPDATE, request.user.organization, genetika="garanti")
        messages.success(request, text)
        return redirect("genetics_genes")
    rows = [{"domain": d, "chosen": {u.pk for u in d.guarantors.all()}} for d in domains]
    everyone = {pk for row in rows for pk in row["chosen"]}
    return render(request, "genetics/setup_guarantors.html", {
        "rows": rows, "people": people, "inactive": [d for d in everything if not d.is_active],
        # jedna osoba pro všechno = všude tatáž a nikdo jiný
        "single": (next(iter(everyone)) if len(everyone) == 1
                   and all(row["chosen"] for row in rows) else None),
        "nobody": not everyone})


# --- 2. karty z Wordu ---------------------------------------------------------------

@login_required
def setup_cards(request):
    if not _may_setup(request.user):
        return _denied(request, "Karty z Wordu načítá správce.")
    variants = _catalog(GeneVariant, request.user).count()
    if request.method == "POST":
        upload = request.FILES.get("soubor")
        if upload is None or not upload.name.lower().endswith(".docx"):
            messages.error(request, "Vyberte soubor Word (.docx) s genovými kartami.")
            return redirect("genetics_setup_cards")
        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as handle:
            for chunk in upload.chunks():
                handle.write(chunk)
            path = Path(handle.name)
        try:
            seed.seed_domains()
            result = import_cards(path, organization=None, user=request.user)
        except Exception as exc:  # poškozený nebo cizí soubor – uživatel se musí dozvědět co
            messages.error(request, f"Soubor nejde načíst: {exc}")
            return redirect("genetics_setup_cards")
        finally:
            path.unlink(missing_ok=True)
        record(request, AuditLog.Action.CREATE, request.user.organization, genetika="karty",
               zalozeno=len(result.created), preskoceno=len(result.skipped))
        if result.created:
            messages.success(request, "Načteno: " + ", ".join(result.created)
                             + ". Texty jsou návrhy – zpráva je použije, až je garant potvrdí.")
        if result.skipped:
            messages.info(request, "Už v katalogu (nepřepsáno): " + ", ".join(result.skipped))
        if not result.created and not result.skipped:
            messages.warning(request, "V souboru nebyla žádná karta (nadpis 1 ve tvaru „GEN / rsID“).")
        return redirect("genetics_genes")
    return render(request, "genetics/setup_cards.html", {"variants": variants})


# --- panel laboratoře ----------------------------------------------------------------------

def _panel_for(user):
    panel = _catalog(GenePanel, user).filter(is_active=True).order_by("pk").first()
    if panel is None:
        panel = GenePanel.objects.create(organization=None, code=PANEL_CODE,
                                         name="Panel laboratoře")
    known = set(panel.items.values_list("variant_id", flat=True))
    for order, variant in enumerate(_catalog(GeneVariant, user).order_by("order", "gene"), start=1):
        if variant.pk not in known:
            PanelItem.objects.create(panel=panel, variant=variant, order=order,
                                     genotype_map={a: g for g, a in variant.genotype_aliases.items()})
    return panel


# --- jak to funguje ---------------------------------------------------------------------

@login_required
def guide(request):
    from . import guide_content

    return render(request, "genetics/guide.html", {
        "steps": setup_steps(request.user), "kapitoly": guide_content.chapters(),
        "may_manage_cards": services.may_manage_cards(request.user)})


@login_required
def guide_chapter(request, slug):
    """Kapitola průvodce: kroky se snímky a očíslovanými značkami (ukázková data)."""
    from django.http import Http404

    from . import guide_content

    data = guide_content.chapter(slug)
    if data is None:
        raise Http404("Kapitola průvodce neexistuje.")
    chapters = guide_content.chapters()
    i = [c["slug"] for c in chapters].index(data["slug"])
    return render(request, "genetics/guide_chapter.html", {
        "chapter": data, "chapters": chapters,
        "prev": chapters[i - 1] if i > 0 else None,
        "next": chapters[i + 1] if i + 1 < len(chapters) else None,
    })
