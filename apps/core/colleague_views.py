"""
Nastavení → Kolegové (jen správce): seznam účtů a jedna stránka na kolegu
(apps/core/colleague_form.py). Heslo si kolega nastaví sám z odkazu – poštovní server není
potřeba; tentýž odkaz slouží jako „zapomenuté heslo“.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from . import access, two_factor
from . import colleagues as service
from .audit import record
from .cestina import abecedne
from .colleague_form import CHOSEN, EVERYONE, NOBODY, Answers, Options
from .models import AuditLog, Role, TwoFactor, User, default_organization
from .roles import COLLEAGUE_ROLES

LINK_KEY = "odkaz_pro"           # komu se na seznamu ukáže odkaz na heslo (jednou, v relaci)


def _people(request):
    """Účty kolegů pracoviště správce (bez smazaných a bez klientů)."""
    organization = request.user.organization or default_organization()
    return User.objects.filter(organization=organization, role__in=COLLEAGUE_ROLES,
                               deleted_at__isnull=True)


@login_required
@access.require("manage")
def colleagues(request):
    """Kdo s aplikací pracuje a co v ní smí. POST = akce s účtem ze stránky kolegy."""
    people = _people(request)
    if request.method == "POST":
        return _action(request, people)
    link = link_for = None
    if pk := request.session.pop(LINK_KEY, None):
        link_for = people.filter(pk=pk, is_active=True).first()
        if link_for is not None:
            link = request.build_absolute_uri(
                reverse("password_setup", args=[service.password_link_token(link_for)]))
    from apps.catalog.models import TestKind

    rows = sorted(people.select_related("access").prefetch_related(
        "access__sports", "access__teams", "access__client_products", "guaranteed_domains"),
        key=lambda p: (abecedne(p.last_name), abecedne(p.first_name), p.username))
    products = dict(TestKind.choices())
    for person in rows:
        person.line = access.line(person, products=products)
        person.no_password = not person.has_usable_password()
        person.unconfirmed = (person.role in access.SCOPED_ROLES and not person.is_superuser
                              and not getattr(getattr(person, "access", None), "configured", False))
    return render(request, "core/colleagues.html", {
        "people": [p for p in rows if p.is_active], "off": [p for p in rows if not p.is_active],
        "link": link, "link_for": link_for, "link_days": service.LINK_DAYS,
        # na počítači v laboratoři je v adrese localhost – odkaz jinde nic neotevře
        "link_local": request.get_host().split(":")[0] in ("localhost", "127.0.0.1"),
    })


def _action(request, people):
    """Odkaz na heslo, vypnout, zapnout, zrušit kód z telefonu, smazat."""
    target = get_object_or_404(people, pk=request.POST.get("ucet"))
    action, name = request.POST.get("akce"), target.get_full_name() or target.get_username()
    if target.pk == request.user.pk:
        messages.error(request, "Vlastní účet si tu nevypnete ani nesmažete. Heslo změníte v Můj "
                                "účet (klíč vlevo dole).")
    elif action == "odkaz":
        request.session[LINK_KEY] = target.pk
        record(request, AuditLog.Action.UPDATE, target, kolega=target.get_username(),
               akce="odkaz na heslo")
    elif action in ("vypnout", "zapnout"):
        target.is_active = action == "zapnout"
        target.save(update_fields=["is_active"])
        record(request, AuditLog.Action.UPDATE, target, kolega=target.get_username(), akce=action)
        messages.info(request, f"Účet {name} je zapnutý." if target.is_active else
                      f"Účet {name} je vypnutý a nejde se s ním přihlásit. Data zůstala.")
    elif action == "kod":
        # kolega přišel o telefon: správce kód zruší, kolega si v laboratoři nastaví nový
        if two_factor.cancel(target):
            record(request, AuditLog.Action.UPDATE, target, kolega=target.get_username(),
                   akce="kód z telefonu zrušen správcem")
            messages.info(request, f"Kód z telefonu účtu {name} je zrušený. Nový si kolega "
                                   "nastaví v Můj účet.")
        else:
            messages.info(request, f"Účet {name} kód z telefonu nastavený nemá.")
    elif action == "smazat":
        try:
            info = service.delete_colleague(target, by=request.user)
        except service.ColleagueError as exc:
            messages.error(request, str(exc))
        else:
            record(request, AuditLog.Action.DELETE, User(pk=info.pop("pk")), **info)
            messages.success(request, f"Účet {name} je smazaný. " + (
                "Jméno zůstalo jen v historii."
                if info["historie"] else "V aplikaci po něm nic nezůstalo."))
    else:
        messages.error(request, "Neznámá akce.")
    return redirect("colleagues")


@login_required
@access.require("manage")
def colleague_new(request):
    """Nový kolega: tři otázky, uložení založí účet a ukáže odkaz na heslo."""
    return _form(request, None)


@login_required
@access.require("manage")
def colleague(request, pk):
    """Kolega: tytéž otázky vyplněné, dole odkaz na heslo, vypnutí, smazání a historie."""
    return _form(request, get_object_or_404(_people(request), pk=pk))


@login_required
def colleague_access(request, pk):
    """Starší adresa přístupu kolegy."""
    return redirect("colleague", pk=pk, permanent=True)


def _form(request, person):
    organization = request.user.organization or default_organization()
    options = Options.of(organization, person)
    itself = person is not None and person.pk == request.user.pk
    if request.method == "POST":
        answers = Answers.read(request.POST, organization, options, person, itself=itself)
        if request.POST.get("nahled"):
            return render(request, "core/_kolega_ukazka.html", _shown(answers, options))
        if answers.check():
            return _save(request, answers)
    else:
        answers = (Answers.of(person, itself=itself) if person is not None
                   else Answers(organization, clients="" if options.choosable else EVERYONE))
    return render(request, "core/colleague.html", {
        **_shown(answers, options), "options": options,
        "roles": [(role, access.ROLE_NAMES[role], text) for role, text in options.roles.items()],
        "details": _details(answers), "itself": itself,
        "live": {"role": answers.role, "klienti": answers.clients, "f": answers.flags,
                 "produkty": EVERYONE if answers.all_products else CHOSEN,
                 "sporty": [str(s.pk) for s in answers.sports],
                 "sablony": {role: access.preset(role) for role in options.roles}},
        "EVERYONE": EVERYONE, "CHOSEN": CHOSEN, "NOBODY": NOBODY,
        "history": access.history(person) if person is not None else [],
        "code_set": person is not None and TwoFactor.objects.filter(
            user=person, confirmed_at__isnull=False).exists(),
        "may_delete": person is not None and not itself and not person.is_superuser,
    })


def _shown(answers: Answers, options: Options) -> dict:
    """Co je vedle otázek: koho kolega uvidí a co smí."""
    return {"a": answers, "headline": answers.headline(),
            "sentences": answers.sentences(dict(options.products)),
            "login_name": answers.suggested_username()}


def _details(answers: Answers) -> list[dict]:
    """„Upřesnit, co smí“: zaškrtnutá oprávnění po skupinách."""
    return [{"title": title, "items": [
        {"key": key, "label": label, "help": text, "on": bool(answers.flags.get(key)),
         "reader": key in access.READER_FLAGS} for key, label, text in items]}
        for title, items in access.DETAILS]


def _save(request, answers: Answers):
    new = answers.person is None
    try:
        person = answers.save(request)
    except service.ColleagueError as exc:
        messages.error(request, str(exc))
        return redirect("colleagues")
    if new:
        request.session[LINK_KEY] = person.pk
    else:
        messages.success(request, f"Uloženo: {person.get_full_name()}.")
    if person.role == Role.COACH and new:
        messages.info(request, "Trenér uvidí klienty, až mu to sami dovolí na své kartě v portálu.")
    return redirect("colleagues")
