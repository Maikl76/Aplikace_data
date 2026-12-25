"""
Kolega na jedné stránce (Nastavení → Kolegové): tři otázky – kdo to je, co bude dělat a které
klienty uvidí – a vedle věty, co to znamená. Stejná stránka zakládá nový účet i upravuje hotový.

Odpovědi (``Answers``) jsou jediné místo, ze kterého vzniká ukázka vedle otázek i uložený
přístup. O tom, co z přístupu plyne, rozhoduje apps/core/access.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q

from . import access, colleagues
from .audit import record
from .models import Access, AuditLog, Organization, Role, User
from .roles import COLLEAGUE_ROLES, STAFF_ROLES, sync_groups

# Co bude dělat: role a čím se liší od ostatních
ROLES = (
    (Role.LAB, "měří, nahrává soubory a připravuje zprávy"),
    (Role.METHODOLOGIST, "nastavuje testy a vydává zprávy"),
    (Role.RESEARCHER, "jen čte, jména nevidí"),
    (Role.COACH, "vidí jen klienty, kteří to dovolí"),
    (Role.ADMIN, "může všechno"),
)
# Které klienty uvidí
EVERYONE, CHOSEN, NOBODY = "vse", "vybrane", "nikdo"


@dataclass
class Answers:
    organization: Organization
    person: User | None = None              # upravovaný účet; None = nový
    itself: bool = False                    # správce upravuje vlastní účet – roli si nezmění
    first_name: str = ""
    last_name: str = ""
    email: str = ""
    username: str = ""
    role: str = Role.LAB
    clients: str = ""                       # EVERYONE / CHOSEN / NOBODY; prázdné = bez odpovědi
    sports: list = field(default_factory=list)
    client_products: list = field(default_factory=list)     # klienti, kteří mají tyhle produkty
    teams: list = field(default_factory=list)
    flags: dict = field(default_factory=lambda: access.preset(Role.LAB))
    all_products: bool = True
    products: list = field(default_factory=list)       # kódy produktů, za které odpovídá
    guarantor: list = field(default_factory=list)      # oblasti genů, které potvrzuje
    editor: list = field(default_factory=list)         # oblasti, kde smí texty navrhovat
    errors: dict = field(default_factory=dict)

    # --- odkud odpovědi jsou -------------------------------------------------------------

    @classmethod
    def of(cls, person: User, *, itself: bool = False) -> Answers:
        """Uložený účet. Komu přístup ještě nikdo nenastavil, dostane nabídnutou roli."""
        answers = cls(person.organization, person, itself, person.first_name, person.last_name,
                      person.email, person.username, person.role)
        if person.role == Role.COACH:
            return answers
        answers.guarantor = list(person.guaranteed_domains.all())
        profile = access.profile(person)
        if not answers.scoped or profile is None:
            answers.flags, answers.clients = access.preset(person.role), EVERYONE
            return answers
        answers.editor = list(person.card_domains.all())
        answers.all_products = profile.all_families
        answers.products = list(profile.families or [])
        if access.waiting(person):
            answers.flags = access.preset(person.role)
            return answers
        answers.flags = {key: bool(getattr(profile, key)) for key in access.FLAGS}
        answers.sports, answers.teams = list(profile.sports.all()), list(profile.teams.all())
        answers.client_products = list(profile.client_products.all())
        answers.clients = (EVERYONE if profile.all_sports else
                           CHOSEN if answers.chosen else
                           NOBODY if profile.configured else "")
        return answers

    @classmethod
    def read(cls, post, organization, options: Options, person: User | None = None, *,
             itself: bool = False) -> Answers:
        """Odpovědi z formuláře."""
        def text(name: str, size: int = 150) -> str:
            return " ".join((post.get(name) or "").split())[:size]

        def chosen(name: str, items) -> list:
            wanted = set(post.getlist(name))
            return [item for item in items if str(item.pk) in wanted]

        role = post.get("role", "")
        if itself or role not in options.roles:
            role = person.role if person is not None else Role.LAB
        answers = cls(organization, person, itself, text("first_name"), text("last_name"),
                      text("email", 254).lower(),
                      person.username if person is not None else text("username").lower(), role)
        clients = post.get("klienti", "")
        answers.clients = clients if clients in (EVERYONE, CHOSEN, NOBODY) else ""
        if clients == CHOSEN:
            answers.sports = chosen("sporty", options.sports)
            answers.client_products = chosen("klienti_produktu", options.client_products)
            # tým vybraného sportu je v něm celý; samostatně se neukládá
            whole = {s.pk for s in answers.sports}
            answers.teams = [t for t in chosen("tymy", options.teams) if t.sport_id not in whole]
        # Zaškrtnutá oprávnění patří k roli, pro kterou je stránka ukázala. Bez JavaScriptu
        # by po změně role zůstala ta staré – platí proto šablona nové.
        if post.get("pro_roli") == role:
            answers.flags = {key: bool(post.get(key)) for key in access.FLAGS}
        else:
            answers.flags = access.preset(role)
        if role == Role.RESEARCHER:
            answers.flags = {key: on and key in access.READER_FLAGS
                             for key, on in answers.flags.items()}
        answers.all_products = post.get("produkty", EVERYONE) != CHOSEN
        wanted = set(post.getlist("produkt"))
        answers.products = [code for code, _ in options.products if code in wanted]
        if role in (Role.ADMIN, Role.LAB, Role.METHODOLOGIST):
            answers.guarantor = chosen("garant", options.domains)
        if role == Role.METHODOLOGIST:
            answers.editor = chosen("karty", options.domains)
        return answers

    # --- co z nich plyne --------------------------------------------------------------------

    @property
    def scoped(self) -> bool:
        """Role, které se vybírají klienti a oprávnění (správce vidí vše, trenér má portál)."""
        return self.role in access.SCOPED_ROLES

    @property
    def name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    def suggested_username(self) -> str:
        """Přihlašovací jméno, které účet dostane."""
        if self.person is not None or self.username:
            return self.username
        if not self.first_name or not self.last_name:
            return ""
        return colleagues.suggest_username(self.first_name, self.last_name)

    @property
    def chosen(self) -> bool:
        """Je z čeho klienty vybrat: aspoň jeden sport, produkt nebo tým?"""
        return bool(self.sports or self.client_products or self.teams)

    @property
    def undecided(self) -> bool:
        """Zatím není řečeno, které klienty uvidí."""
        return self.scoped and (not self.clients or (
            self.clients == CHOSEN and not self.chosen))

    def client_count(self) -> int:
        from apps.subjects.models import Subject

        clients = Subject.objects.filter(organization=self.organization, is_active=True)
        if self.clients == CHOSEN:
            clients = clients.filter(access.clients_q(self.sports, self.teams,
                                                      self.client_products))
        return clients.count()

    def headline(self) -> str:
        """Koho uvidí: „6 klientů, lední hokej“."""
        from apps.reports.narrative import plural

        if self.role == Role.ADMIN:
            return "Všichni klienti"
        if self.role == Role.COACH:
            return "Jen klienti, kteří to dovolí"
        if self.clients == NOBODY:
            return "Žádný klient"
        if self.undecided:
            return "Vyberte, které klienty uvidí"
        n = self.client_count()
        if self.clients == EVERYONE:
            return f"Všichni klienti ({n})"
        chosen = access.chosen_text(self.sports, self.teams, self.client_products)
        return f"{n} {plural(n, 'klient', 'klienti', 'klientů')}, {chosen}"

    def sentences(self, products: dict) -> list[tuple[bool, str]]:
        """Co účet uvidí a smí, po větách: (smí, věta)."""
        out: list[tuple[bool, str]] = []
        if self.role == Role.ADMIN:
            out += [(True, "Vidí jejich jména i genetické výsledky."),
                    (True, "Měří, vydává zprávy a nastavuje testy."),
                    (True, "Spravuje kolegy, pracoviště a zálohy.")]
            return out + self._genes()
        if self.role == Role.COACH:
            return [(True, "Vidí jejich výsledky a zprávy ve vlastním portálu."),
                    (False, "Do laboratoře se nedostane.")]
        f = self.flags
        if self.clients != NOBODY and not self.undecided:
            out.append((True, "Vidí jejich jména.") if f["names"]
                       else (False, "Místo jmen vidí jen kódy."))
        cannot_see = [text for key, text in (("bookings", "objednávky"),
                                             ("exams", "lékařská vyšetření"),
                                             ("genetics", "genetické výsledky")) if not f[key]]
        if self.role == Role.RESEARCHER:
            out.append((True, "Čte výsledky a zprávy, nic nemění."))
            out += [(True, text) for key, text in (
                ("bookings", "Vidí objednávky i s kontakty."),
                ("exams", "Vidí lékařská vyšetření."),
                ("genetics", "Vidí genetické výsledky."),
                ("exports", "Stahuje data do tabulek.")) if f[key]]
            return out + ([(False, f"Nevidí {_listed(cannot_see)}.")] if cannot_see else [])
        may_not = []
        if f["measure"]:
            out.append((True, "Zadává měření a nahrává soubory z přístrojů."))
        else:
            may_not.append("zadávat měření")
        if f["subjects_edit"]:
            out.append((True, "Zakládá a upravuje klienty."))
        else:
            may_not.append("upravovat klienty")
        if f["reports_release"]:
            out.append((True, "Připravuje a vydává zprávy."))
        elif f["reports_draft"]:
            out.append((True, "Připravuje zprávy."))
            may_not.append("vydávat zprávy")
        else:
            may_not.append("připravovat ani vydávat zprávy")
        if f["settings_tests"]:
            names = [products[code] for code in self.products if code in products]
            out.append((True, "Nastavuje všechny produkty a jejich testy.") if self.all_products
                       else (True, f"Nastavuje produkty a jejich testy: {', '.join(names)}.")
                       if names else (False, "Zatím neodpovídá za žádný produkt."))
        if f["settings_sports"]:
            out.append((True, "Nastavuje sporty: normy, pravidla a dotazníky."))
        if not f["settings_tests"] and not f["settings_sports"]:
            may_not.append("nastavovat testy a sporty")
        out += [(True, text) for key, text in (
            ("articles", "Upravuje knihovnu článků."),
            ("bookings", "Vyřizuje objednávky."),
            ("exams", "Vidí lékařská vyšetření."),
            ("genetics", "Vidí genetické výsledky."),
            ("exports", "Stahuje data do tabulek.")) if f[key]]
        out += self._genes()
        if may_not:
            out.append((False, f"Nesmí {_listed(may_not)}."))
        if cannot_see:
            out.append((False, f"Nevidí {_listed(cannot_see)}."))
        return out

    def _genes(self) -> list[tuple[bool, str]]:
        return [(True, f"{verb} texty genů: {', '.join(d.name for d in domains)}.")
                for verb, domains in (("Potvrzuje", self.guarantor), ("Navrhuje", self.editor))
                if domains]

    # --- kontrola a uložení ----------------------------------------------------------------

    def check(self) -> bool:
        """Co chybí nebo nejde; ``errors`` = {pole: věta}."""
        self.errors = {}
        if not self.first_name or not self.last_name:
            self.errors["jmeno"] = "Vyplňte jméno a příjmení."
        if self.email:
            try:
                validate_email(self.email)
            except ValidationError:
                self.errors["email"] = "E‑mail nevypadá správně."
        if self.person is None and self.username:
            if not colleagues.USERNAME.fullmatch(self.username):
                self.errors["username"] = ("Malá písmena bez diakritiky, číslice, tečka, pomlčka "
                                           "nebo podtržítko; aspoň 3 znaky.")
            elif User.objects.filter(username__iexact=self.username).exists():
                self.errors["username"] = f"Přihlašovací jméno „{self.username}“ už někdo má."
        if self.scoped:
            if not self.clients:
                self.errors["klienti"] = "Vyberte, které klienty uvidí."
            elif self.clients == CHOSEN and not self.chosen:
                self.errors["klienti"] = "Vyberte aspoň jeden sport, produkt nebo tým."
        return not self.errors

    @transaction.atomic
    def save(self, request) -> User:
        """Založí nebo upraví účet i jeho přístup a zapíše, co se změnilo."""
        new = self.person is None
        if new:
            user = colleagues.create_colleague(
                self.organization, role=self.role, first_name=self.first_name,
                last_name=self.last_name, username=self.username, email=self.email)
            changes = {}
        else:
            user, changes = self.person, self._save_person()
        if user.role != Role.COACH:
            changes.update(self._save_access(user, request.user, new=new))
        if new:
            record(request, AuditLog.Action.CREATE, user, kolega=user.get_username(),
                   role=access.ROLE_NAMES[user.role], nastaveni="pristup", **changes)
        elif changes:
            record(request, AuditLog.Action.UPDATE, user, kolega=user.get_username(),
                   nastaveni="pristup", **changes)
        self.person = user
        return user

    def _save_person(self) -> dict:
        user, changes = self.person, {}
        new = {"first_name": self.first_name, "last_name": self.last_name, "email": self.email}
        changed = [name for name, value in new.items() if getattr(user, name) != value]
        for name in changed:
            setattr(user, name, new[name])
        if changed:             # jména ani e-mail do auditu nepatří, stačí co se měnilo
            changes["udaje"] = ("změněné " + _listed(
                [text for text, names in (("jméno", ("first_name", "last_name")),
                                          ("e‑mail", ("email",))) if set(names) & set(changed)],
                "a"))
        if self.role != user.role:
            changes["role"] = (f"{access.ROLE_NAMES[user.role]} → {access.ROLE_NAMES[self.role]}")
            user.role = self.role
            user.is_staff = self.role in STAFF_ROLES
        user.save()
        sync_groups(user)
        return changes

    def _save_access(self, user: User, by: User, *, new: bool) -> dict:
        from apps.genetics.models import Domain

        profile = access.profile(user)
        before = _snapshot(profile)
        everyone = self.role == Role.ADMIN or self.clients == EVERYONE
        for key, value in (access.preset(Role.ADMIN) if self.role == Role.ADMIN
                           else self.flags).items():
            setattr(profile, key, value)
        profile.all_sports = everyone
        profile.all_families = self.role == Role.ADMIN or self.all_products
        profile.families = [] if profile.all_families else self.products
        profile.configured = True
        profile.updated_by = by
        profile.save()
        profile.sports.set([] if everyone else self.sports)
        profile.client_products.set([] if everyone else self.client_products)
        profile.teams.set([] if everyone else self.teams)
        access.forget(user)
        changes = _changed(before, _snapshot(profile), new=new)
        for key, manager, wanted in (("garant", user.guaranteed_domains, self.guarantor),
                                     ("karty", user.card_domains, self.editor)):
            had = set(manager.values_list("pk", flat=True))
            if had != {d.pk for d in wanted}:
                # oblasti jiných pracovišť a vypnuté se na stránce neukazují – zůstanou, jak jsou
                shown = set(Domain.objects.filter(_shared(self.organization), is_active=True)
                            .values_list("pk", flat=True))
                manager.remove(*Domain.objects.filter(pk__in=had & shown))
                manager.add(*wanted)
                if had & shown != {d.pk for d in wanted}:
                    changes[key] = [d.name for d in wanted]
        return changes


@dataclass(frozen=True)
class Options:
    """Z čeho se ve formuláři vybírá."""
    roles: dict                              # {role: čím se liší}
    sports: list
    client_products: list                    # produkty, podle kterých jde vybrat klienty
    teams: list
    products: list                           # [(kód, název)], za které jde odpovídat
    domains: list                            # oblasti genů

    @property
    def choosable(self) -> bool:
        """Je podle čeho klienty vybírat?"""
        return bool(self.sports or self.client_products)

    @classmethod
    def of(cls, organization, person: User | None = None) -> Options:
        from apps.catalog.models import TestKind
        from apps.genetics.models import Domain
        from apps.subjects.models import Sport, Team

        # Trenér má vlastní portál a sdílení od klientů – role se mu nemění ani na něj.
        allowed = (COLLEAGUE_ROLES if person is None else
                   (Role.COACH,) if person.role == Role.COACH else
                   (Role.ADMIN, *access.SCOPED_ROLES))
        return cls(
            roles={role: text for role, text in ROLES if role in allowed},
            sports=list(Sport.objects.filter(organization=organization).order_by("name")),
            # modul (laktát k zátěžovému testu) se měří jen se svým produktem
            client_products=list(TestKind.measured(
                also=person.access.client_products.all() if hasattr(person, "access") else ())
                .filter(parent=None)),
            teams=list(Team.objects.filter(organization=organization).select_related("sport")
                       .order_by("sport__name", "name")),
            products=TestKind.choices(),
            domains=list(Domain.objects.filter(_shared(organization), is_active=True)
                         .order_by("order", "name")))


def _shared(organization) -> Q:
    return Q(organization__isnull=True) | Q(organization=organization)


def _listed(items: list[str], last: str = "ani") -> str:
    """„objednávky, lékařská vyšetření ani genetické výsledky“ – výčet do záporné věty."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} {last} {items[-1]}"


def _snapshot(profile: Access) -> dict:
    return {**{key: getattr(profile, key) for key in access.FLAGS},
            "all_sports": profile.all_sports, "all_families": profile.all_families,
            "produkty": list(profile.families or []),
            "sporty": sorted(profile.sports.values_list("name", flat=True)),
            "klienti_produktu": sorted(profile.client_products.values_list("name", flat=True)),
            "tymy": sorted(profile.teams.values_list("name", flat=True))}


def _changed(before: dict, after: dict, *, new: bool) -> dict:
    """Do historie jen to, co se změnilo; u nového účtu, koho vidí a co smí."""
    if new:
        return {"smi": [access.LABELS[key] for key in access.FLAGS if after[key]],
                **{key: after[key] for key in ("all_sports", "sporty", "klienti_produktu", "tymy")
                   if after[key]}}
    return {key: value for key, value in after.items() if value != before[key]}
