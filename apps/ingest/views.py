"""
Import: Nahrát (a co čeká na odpověď), Uložené, Další nastavení.

Soubor se načte hned po přetažení. Jasný se rovnou uloží, u ostatních se aplikace zeptá jen na
to, co neví (review.py). Uložený jde vrátit zpět (undo.py). Soubor z neznámého přístroje jednou
vysvětlí metodik (explain_views.py).
"""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.views.decorators.http import require_POST

from apps.catalog.models import Protocol
from apps.core import access
from apps.core.audit import record
from apps.core.cestina import datum, datum_s_dnem
from apps.core.models import AuditLog
from apps.core.sqlite import chunks
from apps.measurements import unusual

from . import device_views, explain, review, services, undo, watch
from .models import ImportBatch, StagedMeasurement, WatchedFile

SAVED_SHOWN = 40
VALUES_SHOWN = 300


# --- Nahrát ------------------------------------------------------------------------------

@login_required
def import_list(request):
    # Zapomenuté náhledy drží jména ze souboru – po měsíci se uklidí samy.
    services.expire_stale()
    done = [int(pk) for pk in request.GET.get("hotovo", "").split(",") if pk.isdigit()]
    saved = ImportBatch.objects.for_user(request.user).filter(
        pk__in=done, status=ImportBatch.Status.COMMITTED).select_related("raw_file", "uploaded_by")
    return render(request, "ingest/import_list.html", {
        "saved": describe(saved, request.user),
        "waiting": explain.waiting(request.user),
        "unusual": unusual.count(request.user),
        "watched": watched_state(request.user.organization),
        "can_draft": access.can(request.user, "reports_draft"),
    })


@login_required
def import_upload(request):
    """
    Nahrání jednoho nebo víc souborů. Co je jasné, se rovnou uloží; soubor, u kterého aplikace
    něco neví, počká na odpověď. Nahráno z testu, dne nebo Týmového testování: po uložení zpět.
    """
    files = request.FILES.getlist("file")
    if request.method != "POST" or not files:
        return redirect("import_list")
    protocol = None
    if (protocol_id := request.POST.get("protocol", "")).isdigit():
        protocol = Protocol.objects.filter(pk=protocol_id).first()
    target = upload_target(request)

    saved, waiting = [], []
    for uploaded in files:
        try:
            batch = services.stage_file(
                uploaded_file=uploaded, user=request.user,
                organization=request.user.organization,
                adapter_code=request.POST.get("adapter", "auto"),
                protocol=protocol, target=target)
            if batch.status == ImportBatch.Status.FAILED:
                messages.error(request, f"{uploaded.name}: soubor se nepodařilo přečíst "
                                        f"({batch.error})")
                continue
            _, result = review.process(batch, request.user)
        except services.NothingNew as exc:
            messages.info(request, already_saved(exc, request.user))
            continue
        except services.ImportError_ as exc:
            messages.error(request, str(exc))
            continue
        if result is None:
            waiting.append(batch)
        else:
            record(request, AuditLog.Action.CREATE, batch, **result)
            saved.append((batch, result))

    if len(waiting) == 1 and len(files) == 1:
        return redirect(waiting_url(waiting[0], request.user))
    if target.get("zpet") and saved and not waiting:
        for batch, result in saved:
            messages.success(request, saved_message(batch, result))
        return redirect(target["zpet"])
    for _, result in saved:
        warn_names(request, result)
    if target.get("zpet") and not saved and not waiting:
        return redirect(target["zpet"])            # nic nového nebo chyba: zůstat, odkud se nahrávalo
    done = QueryDict(mutable=True)
    if saved:
        done["hotovo"] = ",".join(str(batch.pk) for batch, _ in saved)
    return redirect(f"{reverse('import_list')}{'?' + done.urlencode() if saved else ''}")


def waiting_url(batch, user) -> str:
    """Kde se na čekající soubor odpovídá."""
    if batch.status == ImportBatch.Status.UNKNOWN:
        return (reverse("import_explain", args=[batch.pk]) if device_views.can_edit(user)
                else reverse("import_list"))
    return reverse("import_detail", args=[batch.pk])


def already_saved(exc, user):
    """Tentýž soubor podruhé: kdy se uložil a kde ho najít (a případně vrátit)."""
    if exc.batch is None or not ImportBatch.objects.for_user(user).filter(pk=exc.batch.pk).exists():
        return str(exc)
    return format_html('{} <a class="link" href="{}#import-{}">Najít ho v Uložených</a>',
                       str(exc), reverse("import_saved"), exc.batch.pk)


def saved_message(batch, result: dict):
    """Hláška po uložení: kolika klientům a kudy to jde vrátit."""
    return format_html(
        '{} <a class="link" href="{}#import-{}">Vrátit zpět</a>',
        result_text(result), reverse("import_saved"), batch.pk)


def result_text(result: dict, *, start: str = "Uloženo ") -> str:
    """„Uloženo 198 hodnot, 6 testů. Založen 1 nový klient.“ (bez ``start`` pod nadpis Uloženo)."""
    from apps.reports.narrative import plural

    count, tests = result["hodnoty"], result["testy"]
    if not (count or result["aktualizovano"]):
        parts = ["Všechny testy ze souboru už v aplikaci jsou."]
    else:
        parts = [f"{start}{count} {plural(count, 'hodnota', 'hodnoty', 'hodnot')}, "
                 f"{tests} {plural(tests, 'test', 'testy', 'testů')}."]
    if n := result["sportovci"]:
        parts.append(f"{plural(n, 'Založen', 'Založeni', 'Založeno')} {n} "
                     f"{plural(n, 'nový klient', 'noví klienti', 'nových klientů')}.")
    if n := result["aktualizovano"]:
        parts.append(f"Aktualizováno {n} {plural(n, 'číslo', 'čísla', 'čísel')}, "
                     f"{plural(n, 'které', 'která', 'která')} přístroj přepočítal.")
    if n := result["ponechano"]:
        parts.append(f"{n} {plural(n, 'ručně opravené číslo zůstává', 'ručně opravená čísla zůstávají', 'ručně opravených čísel zůstává')}, jak je.")
    if n := result.get("preskoceni_sportovci"):
        parts.append(f"{n} {plural(n, 'osoba je vynechaná', 'osoby jsou vynechané', 'osob je vynechaných')}.")
    if n := result["nepocitano"]:
        parts.append(f"{n} {plural(n, 'číslo se nepočítá', 'čísla se nepočítají', 'čísel se nepočítá')}.")
    return " ".join(parts)


def warn_names(request, result: dict) -> None:
    if result.get("jmena_neulozena"):
        messages.warning(request, (
            f"Jména nových klientů ({result['jmena_neulozena']}) se neuložila – chybí "
            f"šifrovací klíč. Spusťte aplikaci přes spustit.bat, klíč se doplní sám; "
            f"jména pak doplníte v administraci (Identity klientů)."))


def upload_target(request) -> dict:
    """
    Odkud se export nahrál: z testu nebo testovacího dne (jeden klient), nebo
    z Týmového testování (skupina v jeden den). Drží se v souhrnu importu
    jako ``cil``: koho nabídnout první, kam zapsat řádky bez data a kam se
    po uložení vrátit.
    """
    from datetime import date
    from urllib.parse import parse_qsl, urlencode

    from apps.measurements.models import ProtocolRun, TestSession

    if (run_id := request.POST.get("provedeni", "")).isdigit():
        run = (ProtocolRun.objects.filter(pk=run_id, session__in=TestSession.objects
                                          .for_user(request.user))
               .select_related("session", "protocol").first())
        if run is None:
            return {}
        return {"subject": run.session.subject_id, "session": run.session_id, "run": run.pk,
                "protokol": run.protocol.code, "test": run.protocol.name,
                "den": run.session.date.isoformat(),
                "zpet": reverse("run_entry", args=[run.pk])}
    if (session_id := request.POST.get("testovaci_den", "")).isdigit():
        session = TestSession.objects.for_user(request.user).filter(pk=session_id).first()
        if session is None:
            return {}
        return {"subject": session.subject_id, "session": session.pk,
                "den": session.date.isoformat(),
                "zpet": reverse("session_detail", args=[session.pk])}
    if day_text := request.POST.get("testovani_datum"):
        try:
            day = date.fromisoformat(day_text)
        except ValueError:
            return {}
        from apps.catalog.models import TestBattery
        from apps.measurements import selection
        from apps.subjects.models import Sport, Subject

        battery = (TestBattery.objects.filter(pk=request.POST.get("testovani_baterie") or None,
                                              sport__in=Sport.objects.for_user(request.user))
                   .select_related("sport").first())
        # skupina z Týmového testování (sport, kategorie, tým); starší formulář jen balíček
        explicit = request.POST.get("testovani_skupina", "")
        group = explicit or selection.group_value(battery)
        found, label, _ = selection.group_subjects(request.user, group)
        subjects = ([s.pk for s in found] if group else
                    list(Subject.objects.for_user(request.user).filter(is_active=True)
                         .values_list("pk", flat=True)))
        back = [("datum", day.isoformat())]
        if explicit:      # zpět na tentýž výběr: skupina a co se měří
            back += [(key, value) for key, value
                     in parse_qsl(request.POST.get("testovani_dotaz", ""))
                     if key in ("skupina", "vybrano", "produkty", "balicky", "testy")]
        elif battery is not None:
            back.append(("baterie", battery.pk))
        return {"den": day.isoformat(),
                "skupina": label if explicit else (battery.label if battery else ""),
                "subjects": subjects, "zpet": reverse("today") + "?" + urlencode(back)}
    return {}


def _back_url(batch, target: dict) -> str:
    """Kam po uložení: tam, odkud se nahrávalo (jen adresa v aplikaci), jinak seznam."""
    from django.utils.http import url_has_allowed_host_and_scheme

    back = target.get("zpet") or ""
    if back.startswith("/") and url_has_allowed_host_and_scheme(back, allowed_hosts=None):
        return back
    return f"{reverse('import_list')}?hotovo={batch.pk}"


# --- kontrola: tři otázky ---------------------------------------------------------------------

def _waiting_batch(request, pk):
    return get_object_or_404(ImportBatch.objects.for_user(request.user)
                             .select_related("raw_file"), pk=pk)


@login_required
def import_detail(request, pk):
    """Kontrola souboru: Kdo to je? Kdy se měřilo? Sedí hodnoty? Vedle, co se uloží."""
    batch = _waiting_batch(request, pk)
    if batch.status == ImportBatch.Status.COMMITTED:
        return redirect(f"{reverse('import_saved')}#import-{batch.pk}")
    if batch.status not in ImportBatch.WAITING:
        messages.info(request, f"Soubor {batch.raw_file.original_name} už na odpověď nečeká. "
                               "Pokud ho chcete uložit, nahrajte ho znovu.")
        return redirect("import_list")
    if batch.status == ImportBatch.Status.UNKNOWN:
        return redirect(waiting_url(batch, request.user))
    services.recognize(batch, request.user)            # klient mohl mezitím přibýt
    found = review.build(batch, request.user)
    review.remember(found)
    return _render_check(request, found)


def _render_check(request, found, *, status=200):
    from apps.subjects.models import Subject
    from apps.subjects.search import picker_options

    batch, summary = found.batch, found.batch.summary or {}
    target = summary.get("cil") or {}
    subjects = Subject.objects.for_user(request.user).filter(organization=batch.organization)
    only = None
    if target.get("subject") and len(found.people) > 1:
        only = subjects.filter(pk=target["subject"]).first()
    problem_flag = StagedMeasurement.Flag.UNKNOWN_METRIC
    unknown, _ = explain.unknown_tests(batch)
    options = picker_options(subjects, request.user)
    # nepoznané osoby bez jediného podobného klienta: založí se jako nové, stačí jeden pohled
    fresh = [p for p in found.asked if not p.candidates and not p.outside]
    return render(request, "ingest/import_detail.html", {
        "batch": batch, "review": found, "cil": target, "summary": summary,
        "preview": review.preview(found),
        "count": len([p for p in found.people if p.choice != review.SKIP]),
        "days_text": days_text(found.file_days),
        "options": options,
        "similar": [p for p in found.asked if p.candidates or p.outside], "fresh": fresh,
        "live": {"osoby": {p.key: p.choice for p in found.people},
                 "hinty": {p.key: p.hint for p in found.people},
                 "jmena": _choice_names(found, options)},
        "only": only, "only_name": _name(only, request.user) if only else "",
        "unknown_tests": explain.unknown_text(unknown), "can_explain": device_views.can_edit(request.user),
        "values": batch.staged.select_related("metric", "protocol")[:VALUES_SHOWN],
        "value_count": batch.staged.count(),
        "unknown_metrics": batch.staged.filter(flag=problem_flag).exists(),
        "has_key": bool(settings.IDENTITY_ENCRYPTION_KEY),
    }, status=status)


def _choice_names(found, options) -> dict[str, str]:
    """{číslo klienta: jméno} pro živý náhled – koho aplikace nabízí i koho jde vyhledat."""
    names = {str(o["id"]): o["label"] for o in options}
    for person in found.people:
        if person.sure and person.subject and person.name:
            names[str(person.subject.pk)] = person.name
        names.update({str(c.subject.pk): c.name for c in person.candidates})
    return names


def _name(subject, user) -> str:
    from apps.subjects.search import names_for

    return names_for([subject], user).get(subject.pk) or subject.code


def days_text(days) -> str:
    if not days:
        return ""
    if len(days) == 1:
        text = datum_s_dnem(days[0])
        return text[0].upper() + text[1:]
    from apps.reports.narrative import plural

    return (f"{len(days)} {plural(len(days), 'den', 'dny', 'dnů')}, od {datum(days[0])} do "
            f"{datum(days[-1])}")


@login_required
def import_commit(request, pk):
    """Odpovědi na otázky: když chybí, vrátí se kontrola s větou u otázky; jinak uložit."""
    batch = _waiting_batch(request, pk)
    if request.method != "POST" or batch.status != ImportBatch.Status.PARSED:
        return redirect("import_detail", pk=pk)
    target = (batch.summary or {}).get("cil") or {}
    found = review.build(batch, request.user)
    if not review.answer(found, request.POST, request.user):
        return _render_check(request, found, status=422)
    try:
        result = review.save(found, request.user)
    except services.ImportError_ as exc:
        messages.error(request, str(exc))
        return redirect("import_detail", pk=pk)
    record(request, AuditLog.Action.CREATE, batch, **result)
    if target.get("zpet"):
        messages.success(request, saved_message(batch, result))
    warn_names(request, result)
    return redirect(_back_url(batch, target))


@login_required
def import_cancel(request, pk):
    """Zahodit čekající soubor: nic z něj se neuloží, jména ze souhrnu zmizí hned."""
    batch = _waiting_batch(request, pk)
    if request.method == "POST" and batch.status != ImportBatch.Status.COMMITTED:
        batch.status = ImportBatch.Status.CANCELLED
        services.clear_personal_data(batch)
        batch.save(update_fields=["status", "summary", "updated_at"])
        batch.purge_staging()
        messages.info(request, f"Soubor {batch.raw_file.original_name} je zahozený, nic se z něj "
                               "neuložilo.")
    return redirect("import_list" if access.can(request.user, "measure") else "device_list")


@login_required
@require_POST
def import_hand_over(request, pk):
    """Laborant předá soubor z neznámého přístroje metodikovi – nahrávat ho znovu nemusí."""
    batch = _waiting_batch(request, pk)
    if batch.status != ImportBatch.Status.UNKNOWN and not (batch.summary or {}).get("nezname_testy"):
        return redirect("import_list")
    explain.hand_over(batch, request.user)
    record(request, AuditLog.Action.UPDATE, batch, predano_metodikovi=True)
    if explain.explainers(batch.organization):
        messages.success(request, "Předáno. Metodik soubor uvidí u přístrojů, a jakmile ho vysvětlí, "
                                  "načte se sám.")
    else:
        messages.warning(request, "Předáno, ale přístroje tu zatím nemá kdo nastavit. Správce to "
                                  "někomu povolí v Nastavení → Kolegové.")
    return redirect("import_saved" if request.POST.get("zpet") == "ulozene" else "import_list")


# --- Uložené -------------------------------------------------------------------------------------

@login_required
def import_saved(request):
    """Uložené soubory: co v nich bylo, kdo je nahrál, a Vrátit zpět."""
    q = request.GET.get("q", "").strip()
    batches = (ImportBatch.objects.for_user(request.user)
               .filter(status=ImportBatch.Status.COMMITTED).defer("journal")
               .select_related("raw_file", "uploaded_by"))
    batches = sorted(batches.order_by("-pk")[:2000], key=lambda b: b.saved_at, reverse=True)
    if q:
        batches = _search(batches, q, request.user)
    rows = describe(batches[:SAVED_SHOWN], request.user)
    return render(request, "ingest/saved.html", {
        "rows": rows, "q": q, "more": len(batches) > SAVED_SHOWN,
        "old": any(not row["undo"] for row in rows)})


def _search(batches, q: str, user) -> list:
    from apps.subjects.search import plain, search

    needle = plain(q)
    clients = {s.pk for s in search(user, q, limit=None)}
    out = []
    for batch in batches:
        inside = {pk for pk, _ in ((batch.summary or {}).get("prehled") or {}).get("klienti", [])}
        if needle in plain(batch.raw_file.original_name) or inside & clients:
            out.append(batch)
    return out


def describe(batches, user) -> list[dict]:
    """Uložené soubory do seznamu a do hlášky: klienti s odkazem na jejich den, testy, dny."""
    from datetime import date

    from apps.subjects.models import Subject
    from apps.subjects.search import names_for

    batches = list(batches)
    clients = {pk for b in batches
               for pk, _ in ((b.summary or {}).get("prehled") or {}).get("klienti", [])}
    seen = {s.pk: s for some in chunks(clients)
            for s in Subject.objects.for_user(user).filter(pk__in=some)}
    names = names_for(list(seen.values()), user)
    known = explain.known_types()
    undoable = set(ImportBatch.objects.filter(pk__in=[b.pk for b in batches])
                   .exclude(Q(journal={}) | Q(journal=None)).values_list("pk", flat=True))
    rows = []
    for batch in batches:
        summary = batch.summary or {}
        overview = summary.get("prehled") or {}
        people = [{"name": names.get(pk) or seen[pk].code, "session": session}
                  for pk, session in overview.get("klienti", []) if pk in seen]
        dates = [date.fromisoformat(d) for d in overview.get("dny", [])]
        unknown, explained = explain.unknown_tests(batch, known)
        rows.append({
            "batch": batch, "people": people[:4], "others": max(0, len(people) - 4),
            "count": _clients(overview.get("klientu", len(summary.get("sportovci_kody") or []))),
            "tests": overview.get("testy", []), "days": days_text(dates),
            "day": dates[0] if len(dates) == 1 else None,
            "result": result_text({"ponechano": 0, "nepocitano": 0, **summary["vysledek"]},
                                  start="") if summary.get("vysledek") else "",
            "nothing": bool(summary.get("vysledek")) and not (
                summary["vysledek"].get("hodnoty") or summary["vysledek"].get("aktualizovano")),
            "undo": batch.pk in undoable,
            "unknown": explain.unknown_text(unknown, saved=True), "explained": explained,
            "handed": bool(summary.get("predano")), "can_explain": device_views.can_edit(user),
        })
    return rows


def _clients(n: int) -> str:
    from apps.reports.narrative import plural

    return f"{n} {plural(n, 'klient', 'klienti', 'klientů')}" if n else ""


@login_required
@require_POST
def import_undo(request, pk):
    """Vrátit zpět: odebere všechno, co soubor přinesl; o ruční úpravy se nejdřív zeptá."""
    batch = _waiting_batch(request, pk)
    found = undo.check(batch, request.user)
    if not found.possible:
        messages.error(request, " ".join(found.blockers))
        return redirect(f"{reverse('import_saved')}#import-{pk}")
    if found.warnings and not request.POST.get("presto"):
        return render(request, "ingest/undo.html", {"batch": batch, "warnings": found.warnings})
    try:
        result = undo.undo(batch, user=request.user)
    except services.ImportError_ as exc:
        messages.error(request, str(exc))
        return redirect("import_saved")
    record(request, AuditLog.Action.DELETE, batch, vraceno_zpet=True, **result)
    batch.refresh_from_db()
    if batch.status not in ImportBatch.WAITING:         # soubor už nejde přečíst
        messages.success(request, "Vráceno zpět, v aplikaci po souboru nic nezůstalo.")
        return redirect("import_saved")
    messages.success(request, "Vráceno zpět, v aplikaci po souboru nic nezůstalo. Můžete ho tady "
                              "opravit a uložit znovu, nebo zahodit.")
    return redirect(waiting_url(batch, request.user))


@login_required
@require_POST
def import_restage(request, pk):
    """Načíst uložený soubor znovu – doplní ukazatele, které v nastavení přístroje přibyly."""
    batch = _waiting_batch(request, pk)
    try:
        again = services.load_again(batch.raw_file, user=request.user,
                                    organization=request.user.organization)
        if again.status == ImportBatch.Status.FAILED:
            raise services.ImportError_(f"Soubor se nepodařilo přečíst ({again.error}).")
        _, result = review.process(again, request.user)
    except services.NothingNew:
        messages.info(request, f"V souboru {batch.raw_file.original_name} není nic, co by v "
                               "aplikaci chybělo.")
        return redirect("import_saved")
    except services.ImportError_ as exc:
        messages.error(request, str(exc))
        return redirect("import_saved")
    if result is None:
        return redirect(waiting_url(again, request.user))
    record(request, AuditLog.Action.CREATE, again, **result)
    return redirect(f"{reverse('import_list')}?hotovo={again.pk}")


# --- Další nastavení ---------------------------------------------------------------------------------

@login_required
def import_more(request):
    """Přístroje, sledovaná složka a sloupce exportů – k běžnému nahrávání nejsou potřeba."""
    org = request.user.organization
    return render(request, "ingest/more.html", {
        "devices": device_views.device_cards(request.user),
        "can_edit_devices": device_views.can_edit(request.user),
        "watched": watched_state(org, files=True),
        "stale_days": services.STALE_DAYS,
    })


def watched_state(org, *, files: bool = False) -> dict:
    """Sledovaná složka: kde je, jestli hlídač běží a co se v ní naposledy stalo."""
    return {
        "dir": settings.IMPORT_WATCH_DIR,
        "checked_at": org.import_checked_at if org else None,
        "running": bool(org) and watch.is_running(org),
        "files": (list(WatchedFile.objects.filter(organization=org).select_related("batch")[:12])
                  if files and org else []),
        "now": timezone.now(),
    }
