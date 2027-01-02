"""
Nastavení (jen správce): Pracoviště a Další nastavení – zálohy a provoz, kopie zálohy na jiném
disku, klíče a model. Kolegové mají vlastní soubor (colleague_views.py), připomínky taky
(remark_views.py). Metodika, genetika, zprávy a import mají své další nastavení u sebe.
"""

from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count
from django.shortcuts import redirect, render
from django.utils import timezone

from . import access, backup, backup_copy, entrance, history, maintenance, modules
from .audit import record
from .models import AuditLog, Remark, Role, TwoFactor, User
from .roles import COLLEAGUE_ROLES


@login_required
def workplace(request):
    """
    Nastavení: správci se otevře na kolezích. Ostatní nastavují jen metodiku (a zvenku nic
    jiného není), starý odkaz je proto pošle tam.
    """
    here = access.manage(request.user) and not entrance.is_outer()
    return redirect("colleagues" if here else "products")


def _organization(request):
    """Pracoviště správce; bez něj není co nastavovat (vrací None a řekne proč)."""
    if request.user.organization is None:
        messages.error(request, "Účet nemá pracoviště, přiřadí ho správce serveru.")
    return request.user.organization


# --- Pracoviště ------------------------------------------------------------------------------

@login_required
@access.require("manage")
def organization_settings(request):
    """Název pracoviště, týmy a co aplikace dělá a ukazuje. Jedno tlačítko uloží všechno."""
    from apps.catalog.models import TestKind
    from apps.subjects.models import Sport, Team

    org = _organization(request)
    if org is None:
        return redirect("colleagues")
    sports = list(Sport.objects.for_user(request.user).order_by("name"))
    teams = list(Team.objects.filter(organization=org).select_related("sport")
                 .annotate(klientu=Count("subjects")).order_by("sport__name", "name"))
    products = TestKind.choices()
    if request.method == "POST":
        _save_organization(request, org, sports, teams, products)
        return redirect("workplace_org")
    return render(request, "core/organization.html", {
        "org": org, "sports": sports, "teams": teams,
        "parts": [_part(org, module, sports, products) for module in modules.MODULES]})


EVERYWHERE, CHOSEN, NOWHERE = "vse", "vybrane", "ne"       # kde se část používá


def _offer(module, sports, products) -> list[tuple]:
    """
    Z čeho se u části vybírá: [(pole, nadpis, [(kód, název)])]. Jen MDC a SWC patří k výsledku, a tím
    i k produktu; ostatní části patří ke sportu.
    """
    codes = [(s.code, s.name) for s in sports]
    if module.key != "mdc":
        return [("sporty", "", codes)]
    return [("sporty", "Podle sportu: všechny výsledky jeho klientů", codes),
            ("produkty", "Podle produktu: jeho výsledky u všech klientů", products)]


def _part(org, module, sports, products) -> dict:
    """Jedna část pro stránku: k čemu je, kde se používá a z čeho se vybírá."""
    only = getattr(org, module.only)
    groups = [(field, title, [(code, name, code in modules.chosen(only, field))
                              for code, name in options])
              for field, title, options in _offer(module, sports, products) if options]
    picked = any(on for _, _, options in groups for _, _, on in options)
    return {"key": module.key, "label": module.label, "text": module.text,
            "off_text": module.off_text, "groups": groups,
            "state": NOWHERE if not getattr(org, module.field) else
            CHOSEN if picked else EVERYWHERE}


def _save_organization(request, org, sports, teams, products) -> None:
    post, problems, done = request.POST, [], {}
    with transaction.atomic():
        name = " ".join(post.get("nazev", "").split())[:200]
        if not name:
            problems.append("Pracoviště musí mít název, zůstal původní.")
        elif name != org.name:
            org.name = done["nazev"] = name
        if "prepinace" in post and org.auto_draft != ("auto_draft" in post):
            org.auto_draft = "auto_draft" in post
            done["Zprávy připravovat samy"] = "zapnuto" if org.auto_draft else "vypnuto"
        for module in modules.MODULES:
            problems += _save_part(post, org, module, _offer(module, sports, products), done)
        org.save(update_fields=["name", "auto_draft", *(m.field for m in modules.MODULES),
                                *(m.only for m in modules.MODULES), "updated_at"])
        problems += _save_teams(post, org, sports, teams, done)
    if done:
        record(request, AuditLog.Action.UPDATE, org, nastaveni="pracoviste",
               **{key.replace(" ", "_"): value for key, value in done.items()})
    for problem in problems:
        messages.warning(request, problem)
    messages.success(request, "Pracoviště je uložené.")


def _save_part(post, org, module, offer, done: dict) -> list[str]:
    """Část u všech, jen u vybraných, nebo nikde. Co ve formuláři není, zůstane, jak je."""
    state, before = post.get(module.key), (getattr(org, module.field), getattr(org, module.only))
    if state == NOWHERE:
        now, said = (False, before[1]), "nepoužívá se"      # výběr čeká na příští zapnutí
    elif state == EVERYWHERE:
        now, said = (True, {}), "u všech"
    elif state == CHOSEN:
        only = {field: [code for code, _ in options
                        if code in post.getlist(f"{module.key}_{field}")]
                for field, _, options in offer}
        if not any(only.values()):
            what = "sport ani produkt" if len(offer) > 1 else "sport"
            return [f"{module.label}: nevybrali jste žádný {what}, zůstalo to, jak to bylo."]
        now, said = (True, only), "jen " + ", ".join(
            name for field, _, options in offer for code, name in options if code in only[field])
    else:
        return []
    if now != before:
        setattr(org, module.field, now[0])
        setattr(org, module.only, now[1])
        done[module.label] = said
    return []


def _save_teams(post, org, sports, teams, done: dict) -> list[str]:
    """Přejmenované, nové a smazané týmy; vrací věty o tom, co se neuložilo nebo změnilo."""
    from apps.subjects.models import Team

    from .models import Access

    problems, sport_by_pk = [], {str(s.pk): s for s in sports}
    taken = {(t.sport_id, t.name.casefold()): t.pk for t in teams}

    def free(name: str, sport, pk=None) -> bool:
        return taken.get((sport.pk, name.casefold()), pk) == pk

    for team in teams:
        if post.get("smazat_tym") == str(team.pk):
            limited = list(Access.objects.filter(teams=team))
            done["smazaný tým"] = team.name
            team.delete()                  # klienti zůstanou, jen bez týmu
            problems += [f"{_name(user)} nevidí žádného klienta: vybraný byl jen tým, který "
                         "jste smazali. Klienty určíte v Kolegové."
                         for user in access.left_without_clients(limited)]
            continue
        name = " ".join(post.get(f"t{team.pk}_name", team.name).split())[:120]
        # sport týmu s klienty se nemění: klientům by zůstal původní a platily by jiné normy
        sport = (team.sport if team.klientu else
                 sport_by_pk.get(post.get(f"t{team.pk}_sport", ""), team.sport))
        if (name, sport.pk) == (team.name, team.sport_id):
            continue
        if not name or not free(name, sport, team.pk):
            problems.append(f"Tým {team.name} zůstal, jak byl: " + (
                f"{sport.name} už tým „{name}“ má." if name else "chybí název."))
            continue
        team.name, team.sport = name, sport
        team.save()
        done["tým"] = name
    name = " ".join(post.get("nt_name", "").split())[:120]
    sport = sport_by_pk.get(post.get("nt_sport", ""))
    if name and sport is None:
        problems.append(f"Nový tým „{name}“ se neuložil: vyberte sport.")
    elif name and not free(name, sport):
        problems.append(f"Nový tým se neuložil: {sport.name} už tým „{name}“ má.")
    elif name:
        Team.objects.create(organization=org, name=name, sport=sport)
        done["nový tým"] = name
    return problems


def _name(user) -> str:
    return user.get_full_name() or user.get_username()


# --- Další nastavení ----------------------------------------------------------------------

@login_required
@access.require("manage")
def settings_more(request):
    """Další nastavení: zálohy, připomínky, přenos, klíče a model – každé s dnešním stavem."""
    from apps.assistant.models import AssistantQuestion
    from apps.genetics import crypto as genetics_crypto
    from apps.reports import llm

    org = _organization(request)
    if org is None:
        return redirect("colleagues")
    info = maintenance.status(org)
    return render(request, "core/settings_more.html", {
        "operations": {"problems": len(info["problems"]), "text": operations_text(info)},
        "remarks": Remark.objects.filter(organization=org, status=Remark.Status.OPEN).count(),
        "questions": AssistantQuestion.objects.filter(organization=org).count(),
        "keys": {"names": bool(settings.IDENTITY_ENCRYPTION_KEY),
                 "genetics": genetics_crypto.configured()},
        "model": llm.describe(), "outside": _outside(org),
    })


def operations_text(info: dict) -> str:
    """Jedna věta o zálohách: „Poslední záloha dnes ve 22:03, volných 62 GB.“"""
    at = (info["backup"]["server"]["at"] if info["backup"]["server"] is not None
          else info["backup"]["at"])
    parts = [f"Poslední záloha {when(at)}" if at else
             "Záloha zatím neproběhla" if info["sqlite"] else "Zálohu dělá server"]
    if info["disk"]["free_gb"] is not None:
        parts.append(f"na disku je volných {info['disk']['free_gb']:.0f} GB")
    return ", ".join(parts) + "."


def when(moment) -> str:
    """„dnes ve 22:03“, „včera v 7:15“, „21. 12. 2026“."""
    local = timezone.localtime(moment)
    days = (timezone.localdate() - local.date()).days
    if days > 1:
        return f"{local.day}. {local.month}. {local.year}"
    # ve dvě, ve tři, ve čtyři, ve dvanáct až čtrnáct, ve dvacet a dál
    vocal = local.hour in (2, 3, 4, 12, 13, 14) or local.hour >= 20
    return (f"{'včera' if days == 1 else 'dnes'} {'ve' if vocal else 'v'} "
            f"{local.hour}:{local.minute:02d}")


def _outside(org) -> dict | None:
    """Přihlášení z internetu: jen když ho instalace nabízí (docs/server.md)."""
    from . import two_factor

    if not two_factor.offered():
        return None
    accounts = (User.objects.filter(organization=org, is_active=True, deleted_at__isnull=True,
                                    role__in=COLLEAGUE_ROLES).exclude(role=Role.COACH))
    return {"accounts": accounts.count(), "url": settings.OUTER_URL,
            "inside": settings.TWO_FACTOR_INSIDE,
            "with_code": TwoFactor.objects.filter(user__in=accounts,
                                                  confirmed_at__isnull=False).count()}


# --- Historie -----------------------------------------------------------------------------

@login_required
@access.require("manage")
def history_page(request):
    """Kdo co otevřel, změnil, vydal a smazal (apps/core/history.py). Jen ke čtení."""
    from apps.subjects import search

    get = request.GET
    kind, _, actions = next((k for k in history.KINDS if k[0] == get.get("co")), history.KINDS[0])
    entries = history.visible(request.user)
    people = User.objects.filter(pk__in=entries.order_by().values("user")).order_by(
        "last_name", "username")
    who = next((p for p in people if str(p.pk) == get.get("kdo")), None)
    entries = entries.filter(action__in=actions)
    if who is not None:
        entries = entries.filter(user=who)
    if client := get.get("klient", "").strip():
        found = {s.code for s in search.search(request.user, client, limit=None)}
        entries = entries.filter(subject_code__in=found | {client.upper()})
    try:                        # rozmezím, ne timestamp__date: to by prošlo celou tabulku
        day = date.fromisoformat(get.get("den", ""))
        start, end = (timezone.make_aware(datetime.combine(d, time.min))
                      for d in (day, day + timedelta(days=1)))
    except (ValueError, OverflowError):
        day = None
    else:
        entries = entries.filter(timestamp__gte=start, timestamp__lt=end)
    if (before := get.get("pred", "")).isdigit() and len(before) < 19:      # víc databáze nebere
        entries = entries.filter(pk__lt=before)
    page = list(entries[:history.PAGE + 1])
    older = ""
    if len(page) > history.PAGE:
        params = get.copy()
        params["pred"] = page[history.PAGE - 1].pk
        older = params.urlencode()
    return render(request, "core/history.html", {
        "days": history.days(history.lines(page[:history.PAGE], request.user)), "older": older,
        "kinds": history.KINDS, "kind": kind, "people": people, "who": who,
        "client": client, "day": day.isoformat() if day else "",
        "filtered": bool(client or day or who)})


# --- Zálohy a provoz ----------------------------------------------------------------------

@login_required
@access.require("manage")
def operations(request):
    """Zálohy a provoz: jedna věta, jestli je všechno v pořádku, a Zálohovat teď."""
    org = _organization(request)
    if org is None:
        return redirect("colleagues")
    if request.method == "POST":
        action = request.POST.get("akce", "")
        {"zaloha": _backup_now, "udrzba": _maintenance_now,
         "stav": _mail_status}.get(action, lambda request, org: None)(request, org)
        record(request, AuditLog.Action.UPDATE, org, nastaveni="provoz", akce=action)
        # z Přehledu (Čeká na správce) zase na Přehled
        return redirect("dashboard" if request.POST.get("zpet") == "prehled" else "operations")
    info = maintenance.status(org)
    subject, body = maintenance.status_message(org, info,
                                               base_url=request.build_absolute_uri("/"))
    return render(request, "core/operations.html", {
        "org": org, "info": info, "mail_subject": subject, "mail_body": body,
        "keep": settings.BACKUP_KEEP_DAILY, "text": operations_text(info),
        "last_backup": when(org.backup_at) if org.backup_at else "",
        "last_copy": when(info["copy"]["at"]) if info["copy"]["at"] else "",
        "in_web": settings.MAINTENANCE_IN_WEB, "app_dir": settings.BASE_DIR})


def _backup_now(request, org) -> None:
    try:
        result = backup.backup_sqlite(root=maintenance.daily_backup_dir(),
                                      keep=settings.BACKUP_KEEP_DAILY, label="rucni",
                                      free_space=settings.DEMO_MODE, by_day=True)
    except backup.BackupError as exc:
        messages.error(request, f"Záloha se nepovedla: {exc}")
        return
    org.backup_at, org.backup_note = timezone.now(), result.text
    org.save(update_fields=["backup_at", "backup_note", "updated_at"])
    copied = backup_copy.run(org)
    if copied is not None and not copied["ok"]:
        messages.warning(request, "Záloha na tomhle počítači je hotová, na jiné místo se "
                                  f"nezkopírovala: {copied['chyba']}")
    else:
        messages.success(request, "Záloha je hotová" + (", i na jiném místě." if copied else "."))


def _maintenance_now(request, org) -> None:
    from apps.subjects import retest

    out = maintenance.daily(org, force=True,
                            booking_url=retest.booking_link(request.build_absolute_uri("/")))
    done = (out.log.get("zaloha") or {}) if out else {}
    if done.get("ok"):
        messages.success(request, "Denní údržba proběhla.")
    else:
        messages.warning(request, "Denní údržba proběhla, ale záloha ne: "
                                  f"{done.get('chyba', 'důvod neznáme')}")


def _mail_status(request, org) -> None:
    sent = maintenance.send_status(org, force=True, base_url=request.build_absolute_uri("/"))
    if sent:
        messages.success(request, f"E‑mail se stavem odešel správcům ({sent}).")
    else:
        messages.warning(request, "E‑mail neodešel: není nastavený poštovní server, nebo žádný "
                                  "správce nemá e‑mail.")


@login_required
@access.require("manage")
def backup_copy_place(request):
    """Kam jinam zálohu ukládat: disky, které počítač vidí, nebo vlastní složka."""
    org = _organization(request)
    if org is None or not backup_copy.available():
        return redirect("operations")
    error, folder = "", org.backup_copy_dir
    if request.method == "POST":
        if request.POST.get("akce") == "nechci":
            backup_copy.refuse(org)
            record(request, AuditLog.Action.UPDATE, org, nastaveni="kopie zálohy", akce="nechceme")
            messages.info(request, "Záloha zůstává jen na tomhle počítači.")
            return redirect("operations")
        folder = request.POST.get("disk") or ""
        if folder in ("", "jina"):
            folder = request.POST.get("slozka", "")
        try:
            backup_copy.choose(org, folder)
        except backup_copy.CopyError as exc:
            error = str(exc)
        else:
            record(request, AuditLog.Action.UPDATE, org, nastaveni="kopie zálohy",
                   slozka=org.backup_copy_dir)
            messages.success(request, "První kopie je hotová. Další se tam uloží každý den samy.")
            return redirect("operations")
    drives = backup_copy.drives()
    known = {d.folder for d in drives}
    return render(request, "core/backup_copy.html", {
        "org": org, "drives": drives, "folder": folder, "error": error,
        "other": bool(folder) and folder not in known or not drives,
        "marker": backup_copy.MARKER})
