"""
Historie (Nastavení → Další nastavení): kdo co otevřel, změnil, vydal a smazal.

Čte záznam, který aplikace vede sama (AuditLog, apps/core/audit.py), a říká ho česky. Záznam
drží jméno třídy a podrobnosti pod klíči z ``record(…, klíč=hodnota)``; co se z nich ukáže a jak
se to řekne, určují slovníky níže. Nový klíč do nich patří taky, hlídá to tests/test_historie.py.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from itertools import groupby

from django.apps import apps
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from . import access
from .cestina import datum, datum_s_dnem
from .models import AuditLog, Role, default_organization

Action = AuditLog.Action
PAGE = 150                      # záznamů na stránku
LONGEST = 120                   # znaků jedné podrobnosti

CHIPS = {Action.VIEW: ("otevření", ""), Action.CREATE: ("nové", "badge-good"),
         Action.UPDATE: ("změna", "badge-accent"), Action.DELETE: ("smazání", "badge-bad"),
         Action.EXPORT: ("stažení", "badge-warn"), Action.RELEASE: ("vydání", "badge-good")}
# výběr nahoře; první platí, když si nikdo nevybere
KINDS = (("zmeny", "Změny", (Action.CREATE, Action.UPDATE, Action.DELETE, Action.RELEASE)),
         ("otevreni", "Kdo co otevřel", (Action.VIEW,)),
         ("vydani", "Vydané a stažené", (Action.RELEASE, Action.EXPORT)),
         ("smazani", "Smazané", (Action.DELETE,)),
         ("vse", "Všechno", tuple(Action)))

# čeho se záznam týká, když to český název tabulky neříká srozumitelně
NOUNS = {"Organization": "nastavení", "User": "účet", "Subject": "karta klienta",
         "Protocol": "test", "ProtocolRun": "test", "MetricDef": "výsledek", "Sport": "sport",
         "GeneVariant": "gen", "GeneCard": "karta genu", "GeneInteraction": "souhra genů",
         "GenePanel": "zápis genetické laboratoře", "Domain": "oblast genů",
         "GeneticSample": "genetický výsledek", "ImportBatch": "soubor z přístroje",
         "DeviceFormat": "přístroj", "QuestionnaireResponse": "dotazník",
         "ReferenceRule": "interní reference", "SportFill": "návrhy pro sport",
         "RuleSuggestionRun": "návrhy pravidel", "InsightRun": "návrhy poznatků",
         "TestBattery": "balíček pro sport", "Justification": "zdůvodnění testu"}

# podrobnost, která tu věc pojmenuje, když už neexistuje
NAMED = {"User": "kolega", "Report": "cislo", "TeamReport": "tymova_zprava", "Norm": "norma",
         "Rule": "pravidlo", "TestKind": "produkt", "ReportTemplate": "sablona",
         "SavedText": "nadpis", "Sport": "sport", "SportDemand": "sport", "ReferenceRule": "sport",
         "GeneInteraction": "interakce", "Domain": "oblast", "Questionnaire": "dotaznik",
         "TestBattery": "baterie", "TestSession": "datum", "ProtocolRun": "test",
         "Consent": "rozsah"}
# podrobnosti, u kterých stačí hodnota
PLAIN = frozenset((
    "akce anonymizace baterie cil cislo clanek co datum dotaznik druh genetika interakce jmeno "
    "nalez nalezy nastaveni navrhy_pravidel norma oblast panel polozka pravidlo prenos produkt "
    "rezim rozsah sablona sdileni sport status tymova_zprava udaje uprava upraveno "
    "vlastni_informace vysledek zmena zmeny").split())
# co patří na začátek a na konec; PostgreSQL pořadí klíčů, jak se zapsaly, nedrží
FIRST = ("nastaveni", "genetika", "prenos", "co", "uprava", "uprava_vracena", "cast", "polozka",
         "zmeny", "zmena", "role", "akce", "stav", "puvodni", "nove")
LAST = ("pro", "jen", "zdroj", "oprava_ze_zpravy", "duvod", "duvod_opravy", "oduvodneni",
        "odůvodnění")
# a u kterých stačí, že jsou
SAID = {"automaticky": "připravila se sama", "identita": "jméno a osobní údaje",
        "krok_zpet": "krok zpět", "nahled_sablony": "náhled šablony",
        "navrh_ai": "návrh modelu", "navrh_od": "text navrhl model",
        "navrh_skladby": "části navrhl model", "overeno": "ověřené",
        "podklady": "z podkladů aplikace", "podminky": "podmínky testu",
        "posunuta": "posunutá", "predano_metodikovi": "předané metodikovi",
        "prepsat_modelem": "text přepisuje model", "prijat_navrh": "přijatý návrh modelu",
        "souhrn_sablonou": "text znovu z výsledků", "stupne": "stupně zátěžového testu",
        "treninkove_zony": "tréninkové zóny", "vraceno_zpet": "import vrácený zpět",
        "vydano": "vydaná", "vznikl_sam": "připravila se sama", "vyzkum": "výzkumný export",
        "z_doi": "podle DOI", "z_pdf": "z PDF", "zahozen_navrh": "zahozený návrh modelu"}
# technické, čtenáři nic neřeknou (čísla záznamů, kroky průvodce), nebo je říká už název
HIDDEN = frozenset(("gen historie karta kod kolega konflikty krok model nahrazuje precteno "
                    "pripominka psani ukol zaznam").split())
LABELS = {
    "age_bounds": "věkové hranice", "age_mode": "věk podle", "aktualizovano": "přepsané hodnoty",
    "baterie": "balíčky pro sport", "beze_zmeny": "beze změny", "by_level": "podle úrovně",
    "cast": "část",
    "casti": "části zprávy", "clanky": "články",
    "dny": "testovací dny", "drive": "dřív", "dulezitost": "důležitost", "duvod": "důvod",
    "duvod_opravy": "důvod", "garant": "garant genů", "geny": "geny",
    "hlavni_vysledek": "hlavní výsledek",
    "hodnot": "uložené hodnoty", "hodnota": "hodnota", "hodnoty": "uložené hodnoty",
    "interni_reference": "interní reference", "jen": "jen pro",
    "jmena_neulozena": "neuložená jména", "karty": "smí navrhovat texty ke genům", "kde": "kde",
    "klienti": "noví klienti", "klienti_produktu": "klienti produktů",
    "koncepty": "připravené zprávy", "max_years": "nejstarší měření (roky)",
    "mdc_swc": "MDC a SWC", "mereni": "měření z", "metrik": "ukazatele",
    "min_subjects": "nejméně klientů", "minimum": "nejméně klientů",
    "modul_k": "volitelný modul k", "nadpis": "nadpis", "naroky": "nároky sportu",
    "navrh": "návrh", "nazev": "název", "neobvykla_cisla": "neobvyklá čísla",
    "neplatne_pokusy": "neplatné pokusy", "nepocitano": "nepočítané hodnoty", "normy": "normy",
    "nove": "nově", "novych_metrik": "nové ukazatele", "obdobi": "období", "oblasti": "oblasti",
    "obvykle_rozmezi": "obvyklé rozmezí", "odebran_test": "odebraný test",
    "odebrane_testy": "odebrané testy", "odeslano": "odeslané", "oduvodneni": "důvod",
    "odůvodnění": "důvod", "omezeni": "omezení zátěže", "opakovani_tydnu": "opakovat po (týdny)",
    "oprava": "opravené", "oprava_ze_zpravy": "ze zprávy", "osob": "klienti", "otazka": "otázka",
    "plan": "další měření", "plneni_doporuceni": "posouzená doporučení", "pocet": "počet",
    "podle": "podle dne", "ponechano": "nechané beze změny",
    "potvrzeno_neobvyklych": "potvrzené neobvyklé hodnoty", "pouzito": "použité",
    "poznatky": "poznatky", "pravidla": "pravidla", "preskoceni_sportovci": "vynechaní klienti",
    "preskoceno": "vynechané", "pridan_produkt": "přidaný produkt", "pridan_test": "přidaný test",
    "pridana_cast": "přidaná část", "pridane_testy": "přidané testy",
    "pridano_testu": "přidané testy", "prijemce": "komu", "pristroj": "přístroj", "pro": "pro",
    "produkty": "produkty", "puvodni": "původně", "role": "role",
    "sablon_zprav": "šablony zpráv", "schopnost": "schopnost",
    "schvaleni_genetiky": "schválil garant genů",
    "schvaleni_genetiky_zruseno": "zrušená schválení garanta",
    "sdileni_odvolano": "odvolaná sdílení", "session": "testovací dny",
    "sezona_od": "sezóna od měsíce", "skladba": "části zprávy", "skupina": "skupina",
    "sloupcu": "sloupce", "slozka": "složka", "small_group": "malá skupina",
    "smazane": "smazané", "smazano": "smazané", "smi": "smí", "soubor": "soubor",
    "souhlas": "souhlas", "sportovci": "klienti", "sportovcu": "klienti",
    "sporty": "sporty", "stav": "stav", "stazeno": "stažená z oběhu", "test": "test",
    "testovacich_dnu": "testovací dny", "testu": "testy", "testy": "testy", "trener": "trenér",
    "tymy": "týmy", "typ_testu": "typ testu", "ucet": "účet", "ucty": "účty",
    "ukazatel": "ukazatel", "ukazatel_z_clanku": "nový ukazatel", "ukazatele": "ukazatele",
    "ukazatelu": "ukazatele", "ukolu": "úkoly", "upozorneni": "odeslaná upozornění",
    "uprava_vracena": "vrácené", "verze": "verze", "verzi": "verze",
    "vychozi_mereni": "výchozí měření", "vychozi_mereni_od": "výchozí měření od",
    "z_clanku": "z článku", "z_testu": "z testu", "zalozeno": "založené", "zaver": "závěr",
    "zdroj": "zdroj", "zmeneno": "změněné", "zmenene": "změněné", "zprava": "zpráva",
    "zpravy_odlozeno": "odložené zprávy"}
# ano/ne, kde i „ne“ něco říká
SWITCHES = {"all_sports": ("vidí všechny klienty", "už nevidí všechny klienty"),
            "all_families": ("odpovídá za všechny produkty", "odpovídá jen za některé produkty"),
            "zobrazena": ("vrácená do zprávy", "vyřazená ze zprávy"), "genetika": ("genetika", ""),
            "zapnuto": ("zapnuté", "vypnuté"), "vypnuto": ("vypnuté", "zapnuté"),
            "enabled": ("zapnuté", "vypnuté")}
_READERS = {"sportovec": "klienta", "trener": "trenéra", "lekar": "lékaře"}
# kódy v hodnotách podle klíče; prázdný text = neukazovat
WORDS = {
    "age_mode": {"rocnik": "ročníku narození", "vek": "věku v den měření"},
    "akce": {
        "stazeni_z_obehu": "stažená z oběhu", "k_revizi": "vrácená k revizi", "ulozit": "uložené",
        "pouzit": "použité", "nepouzit": "nepoužité", "upravit": "upravené", "vratit": "vrácené",
        "odebrat": "odebrané", "schvalit": "schválené", "vyradit": "vyřazené",
        "vyridit": "vyřízená", "otevrit": "znovu otevřená", "zaloha": "záloha spuštěná ručně",
        "udrzba": "údržba spuštěná ručně", "stav": "stav poslaný e-mailem",
        "navrh": "přijatý návrh modelu", "dalsi": "uložené", "prehled": "uložené",
        "vratit_rozhodnuti": "vrácené rozhodnutí", "accepted": "ponechané", "overeno": "ověřené",
        "oduvodnit": "odůvodněné", "nova_karta": "", "genetika_udelit": "udělený",
        "genetika_odvolat": "odvolaný", "odebrat_ucet": "odebraný přístup k účtu",
        "pripominka_mereni": "připomínka měření", "vypnout": "vypnutý", "zapnout": "zapnutý",
        "deaktivovat": "deaktivovaná", "aktivovat": "znovu aktivní", "nechceme": "jen tady",
        "zrusit": "zrušené", "prijmout": "přijatý návrh", "odmitnout": "odmítnutý návrh"},
    "co": {"mdc": "MDC", "swc": "SWC"},
    "druh": {"athlete": "pro klienta", "guardian": "pro zákonného zástupce", "sport": "",
             "jine": "", "testovani": "", "obdobi": "za období", "genetika": "genetická"},
    "genetika": {
        "souhlas_udelit": "souhlas s genetickým vyšetřením", "klient": "zařazení do genetiky",
        "souhlas_odvolat": "odvolaný souhlas s genetickým vyšetřením", "gen": "", "oblast": "",
        "odebrat": "odebrání z genetiky", "zapis_laboratore": "", "garanti": "garanti genů",
        "karty": "karty genů ze souboru", "potvrdit": "potvrzený", "nepatri": "nepatří klientovi",
        "cil": "cíl genetického vyšetření", "zakazane_vety": "věty, které ve zprávě být nesmí"},
    "jen": _READERS, "pro": _READERS,
    "nalezy": {"hotovo": "vyřízený"},
    "nastaveni": {
        "pristup": "", "pracoviste": "pracoviště", "popisy": "popisy pro klienta", "mdc": "MDC",
        "mdc_skupiny": "chyba měření", "provoz": "zálohy a provoz", "naroky_sportu": "nároky sportu",
        "interni_reference": "interní reference", "interni_reference_pravidla": "",
        "profily_importu": "čtení souborů z přístrojů", "mdc_z_dat": "chyba měření z vlastních dat",
        "mereni_v_geneticke_zprave": "měření v genetické zprávě"},
    "omezeni": {"partial": "částečné", "none": "žádné", "full": "úplné"},
    "otazka": {"popis": "co znamená", "srovnani": "s čím se srovnává", "zmena": "změna",
               "upozorneni": "upozornění", "dela": "co gen dělá", "dop": "co doporučit",
               "vysledek": "co znamená výsledek", "mez": "co se z něj poznat nedá"},
    "plan": {"datum": "k vybranému datu", "vlastni": "vlastní odstup", "baterie": "podle balíčku"},
    "prenos": {"nastaveni": "nastavení", "kopie": "kopie celé aplikace",
               "genetika": "genetika a články"},
    "rezim": {"dostupnost": "jen co je změřené", "hodnoty": "i s hodnotami"},
    "role": access.ROLE_NAMES,
    "rozsah": {"testing": "funkční testování", "longitudinal": "opakované měření",
               "handover": "předání zprávy lékaři", "research": "výzkum",
               "genetics": "genetická data", "microbiome": "mikrobiom",
               "coach": "sdílení s trenérem"},
    "sdileni": {"potvrdit": "sdílení s trenérem potvrzené", "odvolat": "sdílení s trenérem odvolané",
                "zapnuto": "sdílení s trenérem zapnuté", "zadost": "žádost o sdílení s trenérem",
                "zadost-trener": "trenér žádá o sdílení"},
    "small_group": {"zvlast": "zvlášť", "vsechny": "se všemi"},
    "souhlas": {"genetika": "s genetickým vyšetřením"},
    "status": {"approved": "zařazený v knihovně", "rejected": "vyřazený", "draft": "nezařazený"},
    "stav": {"platna": "platí", "navrh": "návrh", "vyrazena": "vyřazené", "vypnuta": "vypnuté",
             "odmitnuta": "odmítnuté", "approved": "schválené", "rejected": "zamítnuté",
             "hypothesis": "hypotéza"},
    "zdroj": {"vsichni": "všichni klienti", "vyzkum": "klienti se souhlasem s výzkumem"}}
# kódy, které mají v katalogu název: klíč → model
CODES = {"vysledek": "catalog.MetricDef", "ukazatel": "catalog.MetricDef",
         "ukazatele": "catalog.MetricDef", "dotaznik": "catalog.Questionnaire",
         "pravidlo": "rules.Rule", "produkty": "catalog.TestKind", "testy": "catalog.Protocol"}


@dataclass
class Line:
    """Jeden řádek historie; stejné záznamy hned po sobě jsou jeden řádek s počtem."""

    time: str
    who: str
    chip: tuple
    title: str
    client: str = ""
    url: str = ""
    text: str = ""
    count: int = 1
    day: date | None = None
    same: tuple = field(default=(), repr=False)


def visible(user):
    """Záznamy, které správce vidí; na serveru s víc pracovišti jen ty svého pracoviště."""
    rows = AuditLog.objects.select_related("user").order_by("-pk")
    if user.is_superuser or default_organization() is not None:
        return rows
    from apps.subjects.models import Subject

    return rows.filter(Q(user__organization=user.organization_id)
                       | Q(subject_code__in=Subject.objects.for_user(user).values("code")))


def noun(entry) -> str:
    """Čeho se záznam týká: „zpráva“, „karta klienta“, „norma“."""
    if name := NOUNS.get(entry.object_type):
        return name
    model = _models().get(entry.object_type)
    return str(model._meta.verbose_name) if model else entry.object_type


def _models() -> dict:
    return {model.__name__: model for model in apps.get_models()}


def lines(entries, user) -> list[Line]:
    """Řádky historie od nejnovějšího; záznamy musí být seřazené stejně."""
    from apps.subjects import search
    from apps.subjects.models import Subject

    entries = list(entries)
    names, codes = _object_names(entries), _code_names(entries)
    clients = {s.code: s for s in Subject.objects.for_user(user).filter(
        code__in={e.subject_code for e in entries if e.subject_code})}
    people = search.names_for(clients.values(), user)
    out = []
    for e in entries:
        same = (e.user_id, e.action, e.object_type, e.object_id, str(e.detail))
        moment = timezone.localtime(e.timestamp)
        if out and out[-1].same == same and out[-1].day == moment.date():
            out[-1].count += 1
            continue
        client = clients.get(e.subject_code)
        name = names.get((e.object_type, e.object_id)) or _said_name(e, codes)
        title = f"{noun(e)} {name}".strip()
        out.append(Line(
            time=f"{moment.hour}:{moment.minute:02d}", day=moment.date(), same=same, who=_who(e),
            chip=CHIPS.get(e.action, (e.action, "")), title=title[:1].upper() + title[1:],
            client=(f"{people[client.pk]} ({client.code})" if client and people.get(client.pk)
                    else e.subject_code),
            url=reverse("subject_detail", args=[client.pk]) if client else "",
            text=" · ".join(_details(e, codes, title))))
    return out


def days(rows: list[Line]) -> list[tuple[str, list[Line]]]:
    """Řádky po dnech: „Dnes, čtvrtek 2. 1. 2027“."""
    today = timezone.localdate()
    near = {0: "Dnes, ", 1: "Včera, "}
    return [(f"{near.get((today - day).days, '')}{datum_s_dnem(day)}", list(group))
            for day, group in groupby(rows, key=lambda row: row.day)]


def _who(entry) -> str:
    if entry.user is None:
        return "aplikace"                     # sledovaná složka, údržba, odkaz bez přihlášení
    name = entry.user.get_full_name() or entry.user.get_username()
    return name + {Role.ATHLETE: " (klient)", Role.COACH: " (trenér)"}.get(entry.user.role, "")


def _object_names(entries) -> dict:
    """{(třída, číslo): název} – jen u toho, co ještě existuje."""
    from apps.reports.models import AUDIENCE_FOR

    say = {"Report": lambda r: f"{r.report_number} {AUDIENCE_FOR.get(r.audience, '')}",
           "TestSession": lambda s: datum(s.date),
           "ProtocolRun": lambda r: f"{r.protocol.name}, {datum(r.session.date)}",
           "QuestionnaireResponse": lambda r: r.questionnaire.name,
           "Goal": lambda g: g.metric.name, "Consent": lambda c: c.get_scope_display(),
           "ExternalExam": lambda e: e.get_exam_type_display(),
           "User": lambda u: u.get_full_name() or u.get_username(),
           "MetricDef": lambda m: m.name, "Protocol": lambda p: p.name, "Rule": lambda r: r.name,
           "Insight": lambda i: f"„{i.client_text}“",
           "ImportBatch": lambda b: b.raw_file.original_name,
           "Organization": lambda o: "", "SettingsTransfer": lambda t: "", "Subject": lambda s: ""}
    wanted, out, known = {}, {}, _models()
    for e in entries:
        if e.object_type in known and e.object_id.isdigit():
            wanted.setdefault(e.object_type, set()).add(int(e.object_id))
    with_client = {e.object_type for e in entries if e.subject_code}
    for kind, ids in wanted.items():
        name = say.get(kind) or (None if kind in with_client else str)
        if name is not None:
            found = known[kind]._base_manager.select_related().in_bulk(ids)
            out.update({(kind, str(pk)): name(item) for pk, item in found.items()})
    return out


def _code_names(entries) -> dict:
    """{klíč: {kód: název}} pro podrobnosti, které drží jen kód z katalogu."""
    used = {key for e in entries for key in (e.detail or {}) if key in CODES}
    by_model = {path: dict(apps.get_model(path).objects.values_list("code", "name"))
                for path in {CODES[key] for key in used}}
    return {key: by_model[CODES[key]] for key in used}


def _said_name(entry, codes: dict) -> str:
    """Název smazané věci z podrobností záznamu."""
    key = NAMED.get(entry.object_type, "")
    return _value(key, (entry.detail or {}).get(key), codes.get(key, {}))


def _details(entry, codes: dict, title: str) -> list[str]:
    """Podrobnosti po částech; co už říká název nebo předchozí část, se neopakuje."""
    detail, out = entry.detail or {}, []
    for label, wanted in (("nově smí", True), ("už nesmí", False)):
        if names := [access.LABELS[key] for key, value in detail.items()
                     if key in access.LABELS and value is wanted]:
            out.append(f"{label}: {', '.join(names)}")
    for key, value in sorted(detail.items(), key=lambda item: _place(item[0])):
        if key in HIDDEN or key in access.LABELS:
            continue
        plain = key in PLAIN and not isinstance(value, int)          # číslo samo nic neřekne
        label = "" if plain else LABELS.get(key, key.replace("_", " "))
        if key in SAID:
            text, label = SAID[key] if value else "", ""
        elif key in SWITCHES and isinstance(value, bool):
            text, label = SWITCHES[key][not value], ""
        else:
            text = _value(key, value, codes.get(key, {}))
        said = " ".join([title, *out]).lower()
        if not text or (text.lower() in said and (not label or len(text) > 8)):
            continue
        if len(text) > LONGEST:
            text = text[:LONGEST].rsplit(" ", 1)[0] + "…"
        out.append(f"{label}: {text}" if label else text)
    return out


def _place(key: str) -> int:
    if key in FIRST:
        return FIRST.index(key) - len(FIRST)
    return LAST.index(key) + 1 if key in LAST else 0


def _value(key: str, value, names: dict) -> str:
    """Hodnota slovy; nula, nic a číslo záznamu jsou prázdné."""
    if value is None:
        return "zrušené" if key in ("vychozi_mereni", "sezona_od") else ""
    if isinstance(value, dict):
        if "co" in value:                     # opravené číslo: bylo → je
            return f"{value['co']}: {value.get('puvodne') or '—'} → {value.get('nove') or '—'}"
        if key == "nastaveni":                # volby části zprávy
            return "jiné zobrazení"
        said = {k: _value("", v, names) for k, v in value.items()}
        return ", ".join(f"{k.upper() if len(k) < 4 else k} {text}"
                         for k, text in said.items() if text)
    if isinstance(value, list | tuple):
        return ", ".join(filter(None, (_value(key, v, names) for v in value)))
    if value is True:
        return "ano"
    if not value or (isinstance(value, int) and key in ("clanek", "sport", "z_clanku")):
        return ""
    if isinstance(value, float):
        return f"{value:g}".replace(".", ",")
    text = re.sub(r"\[\[(.+?)\]\]", r"\1", str(value))          # kód klienta v týmové zprávě
    if text in WORDS.get(key, {}):
        return WORDS[key][text]
    if key == "otazka" and re.fullmatch(r"[a-z0-9_]+", text):   # kód otázky dotazníku
        return ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}(–\d{4}-\d{2}-\d{2})?", text):
        return "–".join(datum(date.fromisoformat(part)) for part in text.split("–"))
    return names.get(text, text)
