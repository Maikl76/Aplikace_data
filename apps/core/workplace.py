"""
Nastavení: stav pracoviště (nastavovací kroky všech částí na jednom místě)
a kategorie nastavení jako dlaždice. Odpovědný člověk tu vidí, co ještě
chybí, a každý krok ho vede přímo tam. Administrace Djanga je jen zadní
vrátka „pro pokročilé“.
"""

from django.conf import settings
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from .steps import step


def workplace_steps(user) -> list[dict]:
    from apps.booking.models import Offer, Slot
    from apps.catalog.models import DeviceFormat
    from apps.genetics import crypto as genetics_crypto
    from apps.genetics.setup_views import setup_steps as genetics_steps
    from apps.ingest.models import ImportBatch
    from apps.reports import llm

    from .models import User
    from .roles import COLLEAGUE_ROLES

    org = user.organization
    shared = Q(organization__isnull=True) | Q(organization=org)

    colleagues = (User.objects.filter(organization=org, role__in=COLLEAGUE_ROLES, is_active=True)
                  .exclude(pk=user.pk).count())

    from . import entrance

    # Import, objednávky, provoz a přístupy kolegů se z vnějšího vchodu nevidí ani nepočítají
    # (kroky, které tam nevedou, se na konci vynechají).
    devices = DeviceFormat.objects.filter(shared, is_active=True).count()
    imported = entrance.lab(lambda: ImportBatch.objects.for_user(user).filter(
        status=ImportBatch.Status.COMMITTED).exists(), False)
    offers = entrance.lab(lambda: Offer.objects.for_user(user).filter(is_active=True).exists(),
                          False)
    slots = entrance.lab(lambda: Slot.objects.for_user(user).filter(
        is_active=True, start__gte=timezone.now()).exists(), False)
    genetics = [g for g in genetics_steps(user) if not g.get("optional")]
    genetics_done = sum(1 for g in genetics if g["done"])
    keys_ok = bool(settings.IDENTITY_ENCRYPTION_KEY) and genetics_crypto.configured()
    from . import access, maintenance

    provoz = (entrance.lab(lambda: maintenance.status(org), {"warnings": []})
              if org is not None else {"warnings": ["Účet bez pracoviště."]})
    pending_access = access.unconfigured(org) if org is not None else []
    model = llm.describe()
    # seznam Kdo za co odpovídá jednou – z něj krok odpovědností i oba postupy
    from apps.catalog import responsibility

    metodika = responsibility.overview(user, outer=entrance.is_outer())
    model_text = (model["blocked"] if model["blocked"] else
                  f"Jazykový model: cloudový ({model['host']}), jen pro zkušební provoz "
                  "se smyšlenými daty." if model["remote"] and model["enabled"] else
                  "Jazykový model je zapnutý (lokální)." if model["enabled"] else
                  "Jazykový model je vypnutý, souhrny píše šablona.")

    return _for_entrance([
        step(1, "Kolegové", colleagues > 0,
             (f"{colleagues} účtů kolegů." if colleagues else
              "Zatím jen vy. Každý kolega má mít vlastní účet s rolí."),
             url=reverse("colleagues"), button="Kolegové", admin_only=True),
        responsibility_step(user, data=metodika),
        *lane_summaries(user, data=metodika),
        step(5, "Přístroje a import", devices > 0 or imported,
             (f"{devices} přístrojů s profilem" + (", import už proběhl." if imported else ".")
              if devices or imported else
              "Exporty z VALD aplikace pozná sama; další přístroj přidáte průvodcem v Importu."),
             url=reverse("import_list"), button="Import", optional=True,
             admin_only=not access.can(user, "measure")) | {"who": "importuje účet s oprávněním k měření"},
        step(7, "Objednávky", offers and slots,
             ("Nabídka i volné termíny jsou vypsané." if offers and slots else
              "Klienti se objednávají sami, když je nabídka a volné termíny."),
             url=reverse("booking_offers"), button="Nabídka a termíny", optional=True,
             admin_only=not access.can(user, "bookings")) | {"who": "vyřizuje účet s oprávněním Objednávky"},
        step(8, "Genetika", genetics_done == len(genetics),
             f"{genetics_done} z {len(genetics)} kroků nastavení hotových.",
             url=reverse("genetics_home"), button="Genetika", optional=True),
        step(9, "Klíče a model", keys_ok and not model["blocked"],
             (("Šifrovací klíče jsou nastavené. " if keys_ok else
               "Chybí šifrovací klíč – jména nebo genotypy se neuloží. ") + model_text),
             url=reverse("about") + "#technika", button="Jak nastavit", admin_only=True),
        step(10, "Provoz a zálohy", not provoz["warnings"],
             (" ".join(provoz["warnings"]) if provoz["warnings"]
              else entrance.lab(lambda: operations_text(provoz), "")),
             url=reverse("operations"), button="Provoz a zálohy",
             count=len(provoz["warnings"]) or None, admin_only=True),
        step(11, "Přístupy kolegů", not pending_access,
             (f"{len(pending_access)} účtů má přístup jen podle výchozí šablony role – nastavte "
              "sporty, jména a oprávnění a potvrďte." if pending_access else
              "Každý účet kolegy má přístup nastavený správcem: na co vidí a co smí."),
             url=reverse("colleagues"), button="Kolegové", admin_only=True,
             count=len(pending_access) or None),
    ])


def _for_entrance(steps: list[dict]) -> list[dict]:
    """Vnější vchod: jen kroky, které vedou na stránku dostupnou zvenku; čísla podle pořadí."""
    from . import entrance

    kept = [s for s in steps if not entrance.is_outer() or entrance.url_visible(s["url"])]
    for number, item in enumerate(kept, start=1):
        item["n"] = number
    return kept


def responsibility_step(user, *, outer: bool = False, data: dict | None = None) -> dict:
    """Krok „Kdo za co odpovídá“: druhy testů a sporty bez odpovědného metodika."""
    from apps.catalog import responsibility

    data = data if data is not None else responsibility.overview(user, outer=outer)
    nobody = data["nobody"]
    names = ", ".join(r.title for r in nobody[:4]) + (" …" if len(nobody) > 4 else "")
    text = (f"Bez odpovědného metodika: {names} – nastavuje je jen správce. Odpovědné určíte "
            "v Kolegové → Přístup (druhy testů i v Druzích testů)." if nobody else
            "Každý druh testu v bateriích i každý sport má odpovědného metodika."
            if data["has_methodologists"] else
            "Pracoviště zatím nemá metodiky – druhy testů i sporty nastavuje správce.")
    return step(0, "Kdo za co odpovídá", not nobody, text, url=reverse("responsibilities"),
                button="Kdo za co odpovídá", count=len(nobody) or None, admin_only=True)


def lane_summaries(user, *, outer: bool = False, data: dict | None = None) -> list[dict]:
    """
    Postup metodika testu a metodika sportu jako dva kroky: první věc, která v postupu
    chybí, a kdo za ni odpovídá (apps/catalog/responsibility.py).
    """
    from apps.catalog import responsibility

    from .steps import next_step

    data = data if data is not None else responsibility.overview(user, outer=outer)
    out = []
    for title, lane, default in (
            ("Postup metodika testu", responsibility.test_lane(user, data["kinds"]),
             "test_list"),
            ("Postup metodika sportu", responsibility.sport_lane(user, data["sports"]),
             "sport_list")):
        if not lane:                # postup vypnuté části (Zaměření a baterie) není
            continue
        upcoming = next_step(lane)
        required = [s for s in lane if not s.get("optional")]
        done = sum(1 for s in required if s["done"])
        if upcoming is None:
            text = "Všechny kroky jsou hotové."
        else:
            # kdo za další krok odpovídá, ukáže krok sám (owner) – ne věta navíc
            text = (f"Hotovo {done} z {len(required)} kroků. Další: {upcoming['title']} – "
                    f"{upcoming['text']}")
        out.append(step(0, title, not any(not s["done"] for s in required), text,
                        url=(upcoming or {}).get("url") or reverse(default),
                        button=(upcoming or {}).get("button") or "Otevřít",
                        count=(upcoming or {}).get("count"))
                   | {"owner": (upcoming or {}).get("owner", ""),
                      "mine": (upcoming or {}).get("mine", True)})
    return out


def operations_text(info: dict) -> str:
    """Jedna věta o provozu: záloha, údržba, disk."""
    from django.utils import timezone as tz

    parts = []
    b = info["backup"]
    if info["sqlite"]:
        parts.append(f"Záloha {tz.localtime(b['at']):%d.%m.%Y %H:%M}" if b["at"]
                     else "Záloha zatím neproběhla")
    else:
        parts.append("Databáze na serveru, zálohuje ji deploy/backup.sh")
    m = info["maintenance"]
    parts.append(f"údržba {tz.localtime(m['at']):%d.%m.%Y %H:%M}" if m["at"] else "údržba neběžela")
    if info["disk"]["free_gb"] is not None:
        parts.append(f"{info['disk']['free_gb']:.1f} GB volných".replace(".", ","))
    return ", ".join(parts) + "."


def pending_count(user) -> int:
    return sum(1 for s in workplace_steps(user) if not s["done"] and not s["optional"])


def settings_sections(user) -> list[dict]:
    """Kategorie nastavení: kam co patří, stav z dat a tlačítko přímo tam."""
    from apps.catalog.models import ImportProfile, Questionnaire
    from apps.catalog.steps import catalog_status, sports_count
    from apps.evidence.models import Article
    from apps.genetics.setup_views import setup_steps as genetics_steps
    from apps.subjects.models import Team

    from .models import Remark, User
    from .roles import COLLEAGUE_ROLES

    org = user.organization
    shared = Q(organization__isnull=True) | Q(organization=org)
    c = catalog_status(user)
    colleagues = (User.objects.filter(organization=org, role__in=COLLEAGUE_ROLES, is_active=True)
                  .exclude(pk=user.pk).count())
    from . import entrance

    teams = Team.objects.filter(organization=org).count()
    profiles = ImportProfile.objects.filter(shared, is_active=True).count()
    questionnaires = Questionnaire.objects.filter(shared).count()
    articles = Article.objects.filter(status=Article.Status.APPROVED).count()
    remarks = entrance.lab(lambda: Remark.objects.filter(
        organization=org, status=Remark.Status.OPEN).count(), 0)
    genetics = [g for g in genetics_steps(user) if not g.get("optional")]
    from apps.catalog.models import SportDemand
    from apps.evidence import insights

    demand_sports = (SportDemand.objects.filter(sport__in=[s.pk for s in c["sports"]],
                                                status=SportDemand.Status.ACTIVE)
                     .values("sport").distinct().count())
    insights_pending = insights.counts(user)[insights.Status.PROPOSED]

    def section(title, text, *, url="", button="", admin_only=False, later="", links=(), who=""):
        return {"title": title, "text": text, "url": url, "button": button,
                "admin_only": admin_only, "later": later, "links": list(links), "who": who}

    from . import modules

    on = modules.flags(user)            # Co aplikace ukazuje – vypnuté části se nenabízejí

    from . import access

    may_import = access.can(user, "measure")           # import nahrává jen účet, který smí měřit
    may_book = access.can(user, "bookings")

    return _sections_for_entrance([
        section("Pracoviště a kolegové",
                f"{org.name if org else 'bez pracoviště'}; {colleagues} účtů kolegů, {teams} týmů. "
                "U každého účtu správce nastaví, na co vidí (sporty, jména, genetika) a co smí.",
                url=reverse("workplace_org"), button="Pracoviště a týmy", admin_only=True,
                links=[("Kolegové a přístupy", reverse("colleagues"))]),
        section("Zaměření a baterie testů",
                f"{sports_count(c['sports'])}; {len(c['sports']) - len(c['sports_without'])} "
                "s baterií testů.",
                url=reverse("sport_list"), button="Zaměření a baterie") if on["sporty"] else
        section("Sporty sportovců",
                f"{sports_count(c['sports'])}. Sport u sportovce určuje, které normy platí.",
                url=reverse("sport_list"), button="Sporty"),
        section("Testy a ukazatele",
                f"{len(c['protocols'])} testů v bateriích; "
                + (f"{len(c['key_metrics']) - len(c['no_mdc'])} z {len(c['key_metrics'])} "
                   "klíčových ukazatelů má MDC." if on["mdc"] else
                   f"{len(c['key_metrics'])} klíčových ukazatelů."),
                url=reverse("test_list"), button="Testy",
                links=([("MDC u ukazatelů", reverse("mdc_settings"))] if on["mdc"] else [])
                + [("Popisy pro klienta", reverse("client_texts"))]),
        section("Přístroje a import",
                f"{profiles} profilů importu (které sloupce exportu jsou které ukazatele).",
                url=reverse("import_list") if may_import else reverse("import_profiles"),
                button="Import a přístroje" if may_import else "Sloupce exportů",
                links=[("Sloupce exportů", reverse("import_profiles"))] if may_import else []),
        section("Normy a pravidla",
                f"{c['norms']} norem, {c['rules']} aktivních pravidel. Bez norem zpráva neukáže "
                "postavení vůči referenci; pravidla dávají nálezy a doporučení.",
                url=reverse("norms_settings"), button="Normy",
                links=[("Pravidla", reverse("rules_settings")),
                       ("Interní reference", reverse("reference_settings"))]),
        *([section("Nároky sportu",
                   f"{demand_sports} z {len(c['sports'])} sportů a zaměření má schválené nároky – "
                   "zprávy jejich sportovců říkají, co výsledky znamenají pro sport (silné "
                   f"stránky, rezervy, priority). Poznatků z článků čeká na schválení: "
                   f"{insights_pending}.",
                   url=reverse("sport_demands"), button="Nároky sportu",
                   links=[("Poznatky z článků", reverse("insight_list"))])]
          if on["naroky"] else []),
        section("Dotazníky",
                f"{questionnaires} dotazníků: RPE po testu, dotazník genetiky, vlastní dotazníky "
                "k testovacímu dni.",
                url=reverse("questionnaires_settings"), button="Dotazníky"),
        section("Objednávky", "Nabídka testování a volné termíny, podle nich se klienti objednávají.",
                url=reverse("booking_offers"), button="Nabídka a termíny",
                admin_only=not may_book, who="vyřizuje účet s oprávněním Objednávky"),
        section("Články", f"{articles} článků v knihovně; zdroje pro normy, pravidla a karty.",
                url=reverse("article_list"), button="Knihovna článků"),
        section("Genetika",
                f"{sum(1 for g in genetics if g['done'])} z {len(genetics)} kroků nastavení; "
                "karty vede průvodce.",
                url=reverse("genetics_home"), button="Genetika"),
        section("Připomínky", f"{remarks} nevyřízených připomínek kolegů.",
                url=reverse("remarks"), button="Připomínky", admin_only=True),
        section("Klíče a model",
                "Šifrovací klíče a jazykový model; nastavuje se v souboru .env.",
                url=reverse("about") + "#technika", button="Jak nastavit", admin_only=True),
        section("Provoz a zálohy",
                "Denní záloha a úklid, týdenní stav správci e-mailem, místo na disku; "
                "co a kdy naposledy proběhlo.",
                url=reverse("operations"), button="Provoz a zálohy", admin_only=True),
        section("Přenos nastavení",
                "Balíček se vším, co se tu nastavuje (katalog, normy, pravidla, články, genetika, "
                "sporty, nabídka): stáhnout tady a nahrát v druhé instanci, nebo naopak. "
                "Bez sportovců a měření.",
                url=reverse("transfer_settings"), button="Přenos nastavení", admin_only=True),
    ])


def _sections_for_entrance(sections: list[dict]) -> list[dict]:
    """
    Vnější vchod: jen kategorie a odkazy, které vedou na stránku dostupnou zvenku. Když
    hlavní tlačítko vede jen do laboratoře, ale některý z odkazů ne, stane se hlavním on.
    """
    from . import entrance

    if not entrance.is_outer():
        return sections
    kept = []
    for item in sections:
        links = [(label, url) for label, url in item["links"] if entrance.url_visible(url)]
        if not entrance.url_visible(item["url"]):
            if not links:
                continue
            (item["button"], item["url"]), links = links[0], links[1:]
        item["links"] = links
        kept.append(item)
    return kept
