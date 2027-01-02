"""
Přenos nastavení mezi instancemi (počítače v laboratoři, zkušební
provoz na webu, server).

Všechno, co se v aplikaci nastavuje – katalog testů a ukazatelů s MDC,
normy, pravidla, články, genetika, dotazníky, balíčky, sporty a týmy,
nabídka objednávek, nastavení pracoviště – žije v databázi, a databáze se
mezi instancemi nepřenáší. Tady se převádí na jeden soubor (balíček)
a zpět: v aplikaci Nastavení → Další nastavení → Přenos nastavení (stáhnout / nahrát
s náhledem), nebo příkazy export_katalog / import_katalog přes git.

Klienti, měření, zprávy, objednávky, účty ani klíče do balíčku nepatří.

Záznamy se párují podle kódů (ne podle čísel řádků, ta jsou v každé
databázi jiná). Import přidává a aktualizuje: co v souboru chybí, zůstane
v databázi beze změny – kromě genetiky, která se připravuje na jednom místě
a do ostatních instancí se zrcadlí (viz apps/genetics/transfer.py). Beze
změny se nepřepisuje ani to, co je v souboru stejné – jde pak poznat, co
přenos opravdu změnil.

Balíček „jen genetika a články“ (export_genetics_package) nese genetiku,
knihovnu článků a dotazník ke genetice – bez zkušebních úprav zbytku katalogu.
"""

import socket

from django.conf import settings
from django.core.exceptions import FieldDoesNotExist
from django.db import transaction
from django.utils import timezone

from apps.core.models import Organization
from apps.evidence.models import Article, Insight, Justification
from apps.rules import versions as rule_versions
from apps.rules.models import Rule, RuleArticle
from apps.subjects.models import Sport, Team

from .models import (
    REFERENCE_MIN_FLOOR,
    Ability,
    BatteryItem,
    ChangeThreshold,
    DemandIndicator,
    DeviceFormat,
    ImportColumn,
    ImportProfile,
    MetricDef,
    Norm,
    Protocol,
    ProtocolMetric,
    Question,
    Questionnaire,
    ReferenceRule,
    SportDemand,
    TestBattery,
    TestKind,
)
from .norms import normalize_fields

FORMAT_VERSION = 1
SKIP = {"id", "created_at", "updated_at", "organization"}
# Nastavení pracoviště, které má smysl přenášet (ne stav údržby ani název).
ORGANIZATION_SETTINGS = ("auto_draft", "reference_enabled", "reference_min_subjects",
                         "reference_source",
                         # Co aplikace ukazuje (apps/core/modules.py)
                         "show_sport_chain", "show_mdc", "mdc_only", "show_demands",
                         "show_sports", "sport_chain_only", "demands_only", "sports_only")


def instance_label() -> str:
    """Odkud balíček je: veřejná adresa, jinak jméno počítače."""
    return settings.PUBLIC_BASE_URL or socket.gethostname()


def _plain(obj, *, skip=()) -> dict:
    """Obyčejná pole záznamu – bez klíčů, cizích klíčů a časových razítek."""
    return {
        f.name: getattr(obj, f.name)
        for f in obj._meta.concrete_fields
        if f.name not in SKIP and f.name not in skip and not f.is_relation
    }


def _org(obj) -> str | None:
    return obj.organization.short_name if obj.organization_id else None


def _sport(sport) -> dict | None:
    if sport is None:
        return None
    out = {"code": sport.code, "name": sport.name, "organizace": sport.organization.short_name}
    if not sport.is_sport:      # jiné zaměření; u sportu se druh nepíše (starší soubory beze změny)
        out["druh"] = sport.kind
    return out


def _article_key(article) -> dict:
    """Článek nemá kód; pozná se podle DOI, PMID, nebo názvu a roku."""
    if article.doi:
        return {"doi": article.doi}
    if article.pmid:
        return {"pmid": article.pmid}
    return {"title": article.title, "year": article.year}


GENETICS_ONLY = "genetika"


def _meta(content: str = "") -> dict:
    meta = {"vytvoreno": timezone.now().isoformat(timespec="seconds"),
            "instance": instance_label(),
            "organizace": list(Organization.objects.order_by("short_name")
                               .values_list("short_name", flat=True))}
    if content:
        meta["obsah"] = content
    return meta


def _articles() -> list[dict]:
    return [
        {**_plain(a, skip={"pdf", "pdf_text", "pdf_cteni", "ai_draft", "ai_writing_model",
                           "ai_writing_started_at", "ai_writing_part"}),
         # Témata: ukazatele a testy podle kódu (čísla řádků se mezi databázemi liší).
         "metriky": sorted({m.code for m in a.metrics.all()}),
         "testy": sorted({p.code for p in a.protocols.all()}),
         "sporty": [_sport(sp) for sp in a.sports.order_by("code")]}
        for a in Article.objects.order_by("year", "title").prefetch_related("metrics", "protocols")
    ]


def _questionnaires(queryset) -> list[dict]:
    return [{"organizace": _org(q), **_plain(q),
             "otazky": [_plain(o, skip={"questionnaire"}) for o in q.questions.all()]}
            for q in queryset.order_by("code")]


def export_genetics_package() -> dict:
    """Jen genetika, knihovna článků a dotazník ke genetice (karty se o ně opírají)."""
    from apps.genetics.seed import QUESTIONNAIRE_CODE

    return {
        "format": FORMAT_VERSION,
        "meta": _meta(GENETICS_ONLY),
        "clanky": _articles(),
        "dotazniky": _questionnaires(Questionnaire.objects.filter(code=QUESTIONNAIRE_CODE)),
        "genetika": _genetics_export(),
    }


def export_catalog() -> dict:
    from apps.booking.models import Offer

    return {
        "format": FORMAT_VERSION,
        "meta": _meta(),
        "pracoviste": [
            {"organizace": o.short_name, **{k: getattr(o, k) for k in ORGANIZATION_SETTINGS}}
            for o in Organization.objects.order_by("short_name")
        ],
        "sporty": [
            {"organizace": _org(sp), **_plain(sp)}
            for sp in Sport.objects.select_related("organization").order_by("code")
        ],
        "tymy": [
            {"organizace": _org(t), "sport": t.sport.code, "name": t.name}
            for t in Team.objects.select_related("sport", "organization")
            .order_by("sport__code", "name")
        ],
        # Produkty (v souboru „druhy_testu“ – starší soubory platí dál): kód, název, pořadí,
        # co klient absolvuje a dostane, modul k produktu a testy v produktu (testy jsou
        # samostatné, produkt je jejich výběr). Kdo za produkt odpovídá, je přístup účtu
        # a do katalogu nepatří (přihlašovací jména ani lidé v souboru nejsou).
        "druhy_testu": [
            {"code": k.code, "name": k.name, "order": k.order,
             "description": k.description, "output": k.output,
             "parent": k.parent.code if k.parent_id else "",
             "testy": [{"organizace": _org(t), "test": t.code, "verze": t.version}
                       for t in k.protocols.order_by("code", "version")]}
            for k in TestKind.objects.select_related("parent").prefetch_related("protocols")
        ],
        "metriky": [
            {"organizace": _org(m), **_plain(m)}
            for m in MetricDef.objects.order_by("code")
        ],
        "protokoly": [
            {
                "organizace": _org(p), **_plain(p),
                "metriky": [
                    {"metrika": pm.metric.code, **_plain(pm, skip={"protocol", "metric"})}
                    for pm in p.protocol_metrics.select_related("metric").order_by("order")
                ],
            }
            for p in Protocol.objects.order_by("code", "version")
        ],
        # Přístroje z průvodce „Nový přístroj“ – jen nastavení, žádná data.
        "pristroje": [
            {"organizace": _org(d), "protokol": d.protocol.code,
             "verze_protokolu": d.protocol.version, **_plain(d)}
            for d in DeviceFormat.objects.select_related("protocol").order_by("code")
        ],
        "profily_importu": [
            {
                "organizace": _org(ip), "protokol": ip.protocol.code,
                "verze_protokolu": ip.protocol.version, **_plain(ip),
                "sloupce": [
                    {"metrika": c.metric.code, **_plain(c, skip={"profile", "metric"})}
                    for c in ip.columns.select_related("metric")
                ],
            }
            for ip in ImportProfile.objects.select_related("protocol")
            .order_by("device", "test_type")
        ],
        "baterie": [
            {"sport": _sport(b.sport), "category": b.category, "name": b.name, "note": b.note,
             "retest_weeks": b.retest_weeks,
             "protokoly": [{"kod": i.protocol.code, "verze": i.protocol.version}
                           for i in b.items.select_related("protocol")]}
            for b in TestBattery.objects.select_related("sport", "sport__organization")
            .order_by("sport__code", "category")
        ],
        # Nabídka testování pro objednávky (položky a ceny) – termíny ne, ty jsou provoz.
        "nabidka": [
            {"organizace": _org(o), **_plain(o),
             "testy": sorted({p.code for p in o.protocols.all()}),
             **({"zamereni": _sport(o.focus)} if o.focus_id else {})}
            for o in Offer.objects.select_related("organization", "focus__organization")
            .prefetch_related("protocols").order_by("order", "name")
        ],
        # Pokyny pro jazykový model k variantám zprávy (AI zprávy → Pokyny).
        "styly_zprav": _report_styles(),
        # Šablony skladby zpráv (sport nebo obecná × čtenář); kdo upravil = jen celé jméno.
        "sablony_zprav": _report_templates(),
        "ulozene_texty": _saved_texts(),
        "dotazniky": _questionnaires(Questionnaire.objects.all()),
        # Normy i s návrhy a historií (stálý klíč uid). Kdo navrhl a rozhodl, je jen
        # celé jméno (přihlašovací jména v souboru nejsou).
        "normy": [
            {"organizace": _org(n), "metrika": n.metric.code, "sport": _sport(n.sport),
             "test": n.protocol.code if n.protocol_id else None,
             "clanek": _article_key(n.article) if n.article_id else None,
             "nahrazena": str(n.replaced_by.uid) if n.replaced_by_id else None,
             **_plain(n)}
            for n in Norm.objects.select_related("metric", "sport__organization", "protocol",
                                                 "article", "replaced_by", "organization")
            .order_by("metric__code", "sex", "age_min", "speed", "created_at", "pk")
        ],
        # MDC a SWC pro skupiny klientů i s návrhy a historií. Kdo navrhl a rozhodl,
        # je jen celé jméno (přihlašovací jména v souboru nejsou).
        "mdc_skupiny": _thresholds(),
        # Pravidla interních referencí (obecná i pro sporty): jak se tvoří skupiny. Spočítaná
        # pásma ne – každá instance je počítá ze svých dat. Kdo upravil = jen celé jméno.
        "interni_reference": [
            {"organizace": r.organization.short_name, "sport": _sport(r.sport), **_plain(r)}
            for r in ReferenceRule.objects.select_related("organization", "sport__organization")
            .order_by("organization__short_name", "sport__code")
        ],
        "clanky": _articles(),
        # Schopnosti (co testy měří) a nároky sportů: které schopnosti ve sportu rozhodují,
        # jak moc, proč a čím se měří – i návrhy. Poznatky z článků i se zamítnutými (aby je
        # model nenavrhoval znovu). Kdo navrhl a rozhodl, je jen celé jméno.
        "schopnosti": [{"organizace": _org(a), **_plain(a)}
                       for a in Ability.objects.select_related("organization")
                       .order_by("order", "code")],
        "naroky_sportu": _demands(),
        "poznatky": _insights(),
        # Zdůvodnění metodiky z článků (proč test, jak se měří, jak přesně měří) i s návrhy;
        # kdo navrhl a rozhodl, je jen celé jméno.
        "zduvodneni": _justifications(),
        "genetika": _genetics_export(),
        # Pravidla se všemi verzemi (nahrazené zůstávají kvůli vydaným zprávám) a stavem;
        # kdo verzi založil a kdo rozhodl, je jen celé jméno.
        "pravidla": [
            {
                "organizace": _org(r), "sport": _sport(r.applies_to_sport), **_plain(r),
                # schválení garanty genetiky: oblast, jméno a kdy – účet se mezi instalacemi liší
                "genetics_approvals": [{k: v for k, v in a.items() if k != "kdo"}
                                       for a in (r.genetics_approvals or [])],
                "nahrazena": r.replaced_by.version if r.replaced_by_id else None,
                "clanky": [
                    {"clanek": _article_key(ra.article), "relevance_note": ra.relevance_note}
                    for ra in r.rule_articles.select_related("article")
                ],
            }
            for r in Rule.objects.order_by("code", "version")
        ],
    }


def _demands() -> list[dict]:
    return [
        {"sport": _sport(d.sport), "schopnost": d.ability.code, **_plain(d),
         "ukazatele": [{"metrika": i.metric.code, **_plain(i, skip={"demand", "metric"})}
                       for i in d.indicators.all()]}
        for d in SportDemand.objects.select_related("sport__organization", "ability")
        .prefetch_related("indicators__metric").order_by("sport__code", "ability__code")
    ]


def _insights() -> list[dict]:
    return [
        {"clanek": _article_key(p.article), "sport": _sport(p.sport),
         "schopnost": p.ability.code if p.ability_id else None,
         "metrika": p.metric.code if p.metric_id else None, **_plain(p)}
        for p in Insight.objects.select_related("article", "sport__organization", "ability",
                                                "metric")
        .order_by("article__year", "article__title", "kind", "created_at", "pk")
    ]


def _justifications() -> list[dict]:
    return [
        {"clanek": _article_key(j.article), "test": j.protocol.code,
         "metrika": j.metric.code if j.metric_id else None, **_plain(j)}
        for j in Justification.objects.select_related("article", "protocol", "metric")
        .order_by("article__year", "article__title", "protocol__code", "kind", "created_at", "pk")
    ]


def _thresholds() -> list[dict]:
    return [
        {"organizace": _org(t), "metrika": t.metric.code, "sport": _sport(t.sport),
         "test": t.protocol.code if t.protocol_id else None,
         "clanek": _article_key(t.article) if t.article_id else None,
         "nahrazena": str(t.replaced_by.uid) if t.replaced_by_id else None,
         **_plain(t)}
        for t in ChangeThreshold.objects.select_related(
            "metric", "sport__organization", "protocol", "article", "replaced_by", "organization")
        .order_by("metric__code", "kind", "created_at", "pk")
    ]


def _genetics_export() -> dict:
    from apps.genetics.transfer import export_genetics

    return export_genetics()


def _report_templates() -> list[dict]:
    from apps.reports.models import ReportTemplate

    return [{"organizace": _org(t), "sport": _sport(t.sport), "kind": t.kind,
             "audience": t.audience, "composition": t.composition, "note": t.note,
             "changed_by_name": t.changed_by_name,
             # šablona produktu (kód produktu); starší soubory klíč nemají
             **({"produkt": t.product.code} if t.product_id else {})}
            for t in ReportTemplate.objects.select_related("organization", "sport__organization",
                                                           "product")
            .order_by("organization__short_name", "kind", "sport__code", "product__code",
                      "audience")]


def _report_styles() -> list[dict]:
    from apps.reports.models import ReportStyle

    return [{"organizace": _org(st), "audience": st.audience, "kind": st.kind,
             "instructions": st.instructions}
            for st in ReportStyle.objects.select_related("organization")
            .order_by("organization__short_name", "audience", "kind")]


def _saved_texts() -> list[dict]:
    """Texty uložené pro další zprávy; kdo je uložil, se nepřenáší (účty jsou jinde jiné)."""
    from apps.reports.models import SavedText

    return [{"organizace": _org(t), "druh": t.kind, "nadpis": t.title, "text": t.text}
            for t in SavedText.objects.select_related("organization")
            .order_by("organization__short_name", "kind", "title", "text")]


class ImportError_(Exception):
    """Soubor nejde načíst – uživatel se musí dozvědět proč."""


def _same(current, new) -> bool:
    """Hodnota v databázi odpovídá hodnotě ze souboru (datum může přijít jako text)."""
    if current == new:
        return True
    if current is None or new is None:
        return False
    return str(current) == str(new)


def empty_counts() -> dict:
    return {"nove": 0, "zmenene": 0, "beze_zmeny": 0, "smazane": 0}


class _Importer:
    def __init__(self, default_org: Organization | None, changes: dict | None = None):
        self.default_org = default_org
        self.counts: dict[str, dict[str, int]] = {}
        self.last = ""          # jak dopadl poslední upsert: nove / zmenene / beze_zmeny
        self.last_object = None
        # co přesně se změnilo, pro náhled: {část: [[nove/zmenene/smazane, název, [pole]]]}
        self.changes = changes if changes is not None else {}

    def org(self, short_name):
        if short_name is None:
            return None
        found = Organization.objects.filter(short_name=short_name).first()
        if found:
            return found
        if self.default_org:
            return self.default_org
        raise ImportError_(
            f"V databázi není organizace „{short_name}“. Založte ji, nebo zadejte "
            f"--organizace se zkratkou existující organizace."
        )

    def sport(self, data):
        if not data:
            return None
        org = self.org(data["organizace"])
        sport, _ = Sport.objects.get_or_create(
            organization=org, code=data["code"],
            defaults={"name": data["name"], "kind": data.get("druh", Sport.Kind.SPORT)})
        return sport

    def count(self, label, key):
        self.counts.setdefault(label, empty_counts())[key] += 1

    def upsert(self, label, model, lookup, values):
        """Založí, nebo upraví záznam; stejný záznam nechá být (a nepřepíše mu čas změny)."""
        existing = model.objects.filter(**lookup).first()
        different = ([] if existing is None else
                     [k for k, v in values.items() if not _same(getattr(existing, k), v)])
        if existing is not None and not different:
            self.last, self.last_object = "beze_zmeny", existing
            self.count(label, self.last)
            return existing
        obj, created = model.objects.update_or_create(**lookup, defaults=values)
        self.last, self.last_object = "nove" if created else "zmenene", obj
        self.count(label, self.last)
        self.note(label, self.last, obj, [_field_label(model, k) for k in different])
        return obj

    def note(self, label, kind, obj, fields=()):
        """Název změněné položky do náhledu."""
        self.changes.setdefault(label, []).append([kind, str(obj)[:120], list(fields)])

    def changed_relations(self, label):
        """Záznam sám je stejný, ale změnily se jeho vazby nebo části – v náhledu je to změna."""
        if self.last == "beze_zmeny":
            entry = self.counts[label]
            entry["beze_zmeny"] -= 1
            entry["zmenene"] += 1
            self.last = "zmenene"
            self.note(label, self.last, self.last_object)

    def deleted(self, label, obj=""):
        self.count(label, "smazane")
        self.note(label, "smazane", obj)

    def metric(self, code, org):
        metric = (MetricDef.objects.filter(code=code, organization=org).first()
                  or MetricDef.objects.filter(code=code).first())
        if metric is None:
            raise ImportError_(f"Metrika „{code}“ v souboru chybí.")
        return metric


def _field_label(model, name: str) -> str:
    """Pole tak, jak se jmenuje v aplikaci („minimální detekovatelná změna“)."""
    try:
        return str(model._meta.get_field(name).verbose_name)
    except FieldDoesNotExist:
        return name


def _set_related(manager, objects) -> bool:
    """Nastaví vazby (témata článku); vrací, zda se změnily – kvůli poctivému náhledu."""
    objects = list(objects)
    if set(manager.values_list("pk", flat=True)) == {o.pk for o in objects}:
        return False
    manager.set(objects)
    return True


def _import_kind_links(imp, data: dict, kind_state: dict) -> None:
    """
    Produkty: modul k produktu a testy v produktu – až po testech, které odkazují.
    Soubor s „testy“ určí testy produktu přesně. Starší soubor (testy patřily do produktu
    podle „family“ a z jiných produktů se jen přidávaly – „shared_tests“) se převede na
    totéž: testy výchozího produktu a přidané. Nejstarší soubor vazby nemá – testy, které
    nejsou v žádném produktu, se dají do svého výchozího produktu.
    """
    from .membership import add_to_default

    if not any("testy" in item or "shared_tests" in item
               for item in data.get("druhy_testu", [])):
        for item in data.get("protokoly", []):
            protocol = _protocol({"protokol": item["code"], "verze_protokolu": item["version"]},
                                 imp.org(item.get("organizace")))
            if not protocol.products.exists():
                add_to_default(protocol)
    for item in data.get("druhy_testu", []):
        if not {"parent", "testy", "shared_tests"} & set(item):
            continue
        kind = TestKind.objects.get(code=item["code"])
        changed = False
        if "parent" in item:
            parent = (TestKind.objects.filter(code=item["parent"]).first()
                      if item["parent"] else None)
            if kind.parent_id != (parent.pk if parent else None):
                kind.parent = parent
                kind.save(update_fields=["parent", "updated_at"])
                changed = True
        refs = item.get("testy")
        if refs is None and "shared_tests" in item:          # starší soubor (do 12/2026)
            refs = item["shared_tests"]
            own = list(Protocol.objects.filter(family=kind.code))
        else:
            own = []
        if refs is not None:
            tests = [_protocol({"protokol": ref["test"], "verze_protokolu": ref["verze"]},
                               imp.org(ref.get("organizace")))
                     for ref in refs]
            changed |= _set_related(kind.protocols, own + [t for t in tests if t not in own])
        if changed and kind_state.get(kind.code) == "beze_zmeny":
            entry = imp.counts["produkty"]
            entry["beze_zmeny"] -= 1
            entry["zmenene"] += 1
            kind_state[kind.code] = "zmenene"


def _protocol(item: dict, org) -> Protocol:
    protocol = (Protocol.objects.filter(code=item["protokol"], version=item["verze_protokolu"],
                                        organization=org).first()
                or Protocol.objects.filter(code=item["protokol"],
                                           version=item["verze_protokolu"]).first())
    if protocol is None:
        raise ImportError_(f"Protokol „{item['protokol']}“ v souboru chybí.")
    return protocol


def _one_active(model, imported_uids: set) -> None:
    """
    Pro jednu skupinu platí jen jeden záznam: platný záznam ze souboru nahradí
    dosavadní platný záznam téže skupiny, který v souboru není (zůstane v historii).
    """
    from django.utils import timezone

    active = list(model.objects.filter(status=model.Status.ACTIVE)
                  .select_related("sport", "protocol"))
    incoming = [r for r in active if str(r.uid) in imported_uids]
    for record in incoming:
        kind = getattr(record, "kind", None)
        for other in active:
            if (other.pk != record.pk and str(other.uid) not in imported_uids
                    and other.metric_id == record.metric_id
                    and getattr(other, "kind", None) == kind
                    and other.scope_key == record.scope_key
                    and other.status == model.Status.ACTIVE):
                other.status = model.Status.REPLACED
                other.replaced_by = record
                other.reason = other.reason or "Nahrazeno při načtení katalogu."
                other.decided_at = other.decided_at or timezone.now()
                other.save(update_fields=["status", "replaced_by", "reason", "decided_at",
                                          "updated_at"])


def _import_norms(data: dict, imp) -> None:
    """
    Normy: novější soubory podle stálého klíče (uid) i s návrhy a historií;
    starší soubory (bez uid) podle toho, pro koho norma platí – jako platné.
    """
    links, uids = [], set()
    for item in data.get("normy", []):
        org = imp.org(item["organizace"])
        # Starší soubory mají úroveň, stranu a režim jako volný text.
        for lost in normalize_fields(item):
            item["note"] = f"{item.get('note', '')}\nPři převodu nešlo poznat: {lost}.".strip()
        metric = imp.metric(item["metrika"], org)
        protocol = Protocol.objects.filter(code=item["test"]).order_by("-version").first() \
            if item.get("test") else None
        article = Article.objects.filter(**item["clanek"]).first() if item.get("clanek") else None
        if item.get("uid"):
            uids.add(str(item["uid"]))
            imp.upsert("normy", Norm, {"uid": item["uid"]}, {
                **_data_fields(item, "uid", "metrika", "sport", "test", "clanek", "nahrazena"),
                "organization": org, "metric": metric, "sport": imp.sport(item["sport"]),
                "protocol": protocol, "article": article})
            if item.get("nahrazena"):
                links.append((item["uid"], item["nahrazena"]))
            continue
        lookup = {
            "organization": org, "metric": metric, "sport": imp.sport(item["sport"]),
            "status": Norm.Status.ACTIVE,
            **{k: item.get(k) for k in ("sex", "age_min", "age_max", "level",
                                        "side", "mode", "speed")},
        }
        imp.upsert("normy", Norm, lookup, {
            **_data_fields(item, "metrika", "sport", "test", "clanek", "nahrazena", *lookup),
            "protocol": protocol, "article": article})
    for uid, replaced_by in links:
        newer = Norm.objects.filter(uid=replaced_by).first()
        Norm.objects.filter(uid=uid).exclude(replaced_by=newer).update(replaced_by=newer)
    _one_active(Norm, uids)


def _import_thresholds(data: dict, imp) -> None:
    """MDC a SWC skupin podle stálého klíče (uid); obecná hodnota přišla s ukazatelem."""
    links = []
    for item in data.get("mdc_skupiny", []):
        org = imp.org(item["organizace"])
        protocol = Protocol.objects.filter(code=item["test"]).order_by("-version").first() \
            if item.get("test") else None
        article = Article.objects.filter(**item["clanek"]).first() if item.get("clanek") else None
        imp.upsert("MDC a SWC skupin", ChangeThreshold, {"uid": item["uid"]}, {
            **_data_fields(item, "uid", "metrika", "sport", "test", "clanek", "nahrazena"),
            "organization": org, "metric": imp.metric(item["metrika"], org),
            "sport": imp.sport(item["sport"]), "protocol": protocol, "article": article})
        if item.get("nahrazena"):
            links.append((item["uid"], item["nahrazena"]))
    for uid, replaced_by in links:
        newer = ChangeThreshold.objects.filter(uid=replaced_by).first()
        ChangeThreshold.objects.filter(uid=uid).exclude(replaced_by=newer).update(
            replaced_by=newer)
    _one_active(ChangeThreshold, {str(item["uid"]) for item in data.get("mdc_skupiny", [])
                                  if item.get("uid")})


REFERENCE_RULE_FIELDS = ("enabled", "age_bounds", "age_mode", "small_group", "by_level",
                         "max_years", "min_subjects", "changed_by_name")


def _import_reference_rules(data: dict, imp) -> None:
    """Pravidla interních referencí podle pracoviště a sportu (bez sportu = obecná)."""
    for item in data.get("interni_reference", []):
        org = imp.org(item["organizace"])
        if org is None:
            continue
        values = {k: item[k] for k in REFERENCE_RULE_FIELDS if k in item}
        if values.get("age_mode") not in ReferenceRule.AgeMode.values:
            values["age_mode"] = ReferenceRule.AgeMode.AGE
        if values.get("small_group") not in ReferenceRule.SmallGroup.values:
            values["small_group"] = ReferenceRule.SmallGroup.ADULTS
        if values.get("min_subjects"):
            values["min_subjects"] = max(REFERENCE_MIN_FLOOR, int(values["min_subjects"]))
        sport = imp.sport(item["sport"]) if item.get("sport") else None
        imp.upsert("pravidla interních referencí", ReferenceRule,
                   {"organization": org, "sport": sport}, values)


def _data_fields(item: dict, *remove) -> dict:
    return {k: v for k, v in item.items() if k not in {"organizace", *remove}}


def _ability(code, org):
    """Schopnost podle kódu: vlastní pracoviště, jinak sdílená."""
    if not code:
        return None
    return (Ability.objects.filter(code=code, organization=org).first()
            or Ability.objects.filter(code=code, organization__isnull=True).first()
            or Ability.objects.filter(code=code).first())


def _import_demands(data: dict, imp) -> None:
    """
    Schopnosti podle kódu a nároky sportů podle sportu a schopnosti (sport má schopnost
    nejvýš jednou) – i s ukazateli a cílovými pásmy; ukazatel, který v souboru u nároku
    není, se odebere (neúplný soubor bez seznamu ukazatelů je nechá být).
    """
    for item in data.get("schopnosti", []):
        org = imp.org(item["organizace"])
        imp.upsert("schopnosti", Ability, {"organization": org, "code": item["code"]},
                   _data_fields(item, "code"))
    for item in data.get("naroky_sportu", []):
        sport = imp.sport(item["sport"])
        ability = _ability(item["schopnost"], sport.organization)
        if ability is None:
            raise ImportError_(f"Nárok sportu {sport.name} odkazuje na schopnost "
                               f"„{item['schopnost']}“, která v souboru není.")
        demand = imp.upsert("nároky sportu", SportDemand, {"sport": sport, "ability": ability},
                            _data_fields(item, "sport", "schopnost", "ukazatele"))
        changed, kept = False, set()
        for row in item.get("ukazatele", []):
            metric = imp.metric(row["metrika"], sport.organization)
            kept.add(metric.pk)
            values = {k: v for k, v in row.items() if k != "metrika"}
            existing = demand.indicators.filter(metric=metric).first()
            if existing is None:
                DemandIndicator.objects.create(demand=demand, metric=metric, **values)
                changed = True
            elif any(not _same(getattr(existing, k), v) for k, v in values.items()):
                for key, value in values.items():
                    setattr(existing, key, value)
                existing.save()
                changed = True
        removed = demand.indicators.exclude(metric_id__in=kept)
        if "ukazatele" in item and removed.exists():
            removed.delete()
            changed = True
        if changed:
            imp.changed_relations("nároky sportu")


def _import_insights(data: dict, imp) -> None:
    """Poznatky z článků podle stálého klíče (uid); článek musí být v souboru nebo v knihovně."""
    for item in data.get("poznatky", []):
        article = Article.objects.filter(**item["clanek"]).first()
        if article is None:
            raise ImportError_(f"Poznatek odkazuje na článek, který v souboru není: "
                               f"{item['clanek']}.")
        sport = imp.sport(item["sport"]) if item.get("sport") else None
        ability = _ability(item.get("schopnost"), sport.organization if sport else None)
        values = {**_data_fields(item, "uid", "clanek", "sport", "schopnost", "metrika"),
                  "article": article, "sport": sport, "ability": ability}
        if "metrika" in item:              # starší soubory plán nemají
            values["metric"] = (imp.metric(item["metrika"], sport.organization if sport else None)
                                if item["metrika"] else None)
        imp.upsert("poznatky z článků", Insight, {"uid": item["uid"]}, values)


def _import_justifications(data: dict, imp) -> None:
    """Zdůvodnění metodiky podle stálého klíče (uid); článek a test musí být v souboru."""
    for item in data.get("zduvodneni", []):
        article = Article.objects.filter(**item["clanek"]).first()
        if article is None:
            raise ImportError_(f"Zdůvodnění odkazuje na článek, který v souboru není: "
                               f"{item['clanek']}.")
        protocol = Protocol.objects.filter(code=item["test"]).order_by("-version").first()
        if protocol is None:
            raise ImportError_(f"Zdůvodnění odkazuje na test „{item['test']}“, který v souboru "
                               "není.")
        metric = (MetricDef.objects.filter(code=item["metrika"]).first()
                  if item.get("metrika") else None)
        imp.upsert("zdůvodnění metodiky", Justification, {"uid": item["uid"]}, {
            **_data_fields(item, "uid", "clanek", "test", "metrika"),
            "article": article, "protocol": protocol, "metric": metric})


@transaction.atomic
def import_catalog(data: dict, *, default_org: Organization | None = None,
                   changes: dict | None = None) -> dict:
    """Načte balíček; ``changes`` = kam zapsat, co přesně se změnilo (náhled)."""
    if data.get("format") != FORMAT_VERSION:
        raise ImportError_(f"Neznámý formát souboru ({data.get('format')!r}).")

    imp = _Importer(default_org, changes)

    # Nastavení pracoviště: jen volby, ne název ani stav údržby. Pracoviště
    # se nezakládá – neznámá zkratka se převede na zadané (výchozí).
    for item in data.get("pracoviste", []):
        org = imp.org(item["organizace"])
        values = {k: item[k] for k in ORGANIZATION_SETTINGS if k in item}
        if "reference_min_subjects" in values:      # starší balíček mohl mít minimum pod 5
            values["reference_min_subjects"] = max(REFERENCE_MIN_FLOOR,
                                                   int(values["reference_min_subjects"] or 0))
        if org is not None and values:
            imp.upsert("nastavení pracoviště", Organization, {"pk": org.pk}, values)

    for item in data.get("sporty", []):
        org = imp.org(item["organizace"])
        imp.upsert("sporty", Sport, {"organization": org, "code": item["code"]},
                   _data_fields(item, "code"))

    for item in data.get("tymy", []):
        sport = imp.sport({"organizace": item["organizace"], "code": item["sport"],
                           "name": item["sport"]})
        imp.upsert("týmy", Team, {"organization": sport.organization, "sport": sport,
                                  "name": item["name"]}, {})

    kind_state = {}                 # jak dopadl produkt v prvním průchodu (vazby až po testech)
    for item in data.get("druhy_testu", []):
        values = {"name": item["name"], "order": item.get("order", 0)}
        # starší soubory popis produktu nemají – ten v databázi pak zůstane, jak je
        values.update({key: item[key] for key in ("description", "output") if key in item})
        imp.upsert("produkty", TestKind, {"code": item["code"]}, values)
        kind_state[item["code"]] = imp.last
    # starší soubory produkty nemají: kód produktu u testu nebo ukazatele, který tu chybí,
    # dostane produkt (název = kód; přejmenovat jde v Metodice testování → Produkty)
    for code in {item.get("family") for key in ("metriky", "protokoly")
                 for item in data.get(key, [])} - {None, ""}:
        if not TestKind.objects.filter(code=code).exists():
            TestKind.objects.create(code=code[:20], name=code, order=TestKind.objects.count() + 1)

    for item in data.get("metriky", []):
        org = imp.org(item["organizace"])
        imp.upsert("metriky", MetricDef, {"organization": org, "code": item["code"]},
                   _data_fields(item, "code"))

    for item in data.get("protokoly", []):
        org = imp.org(item["organizace"])
        values = _data_fields(item, "code", "version", "metriky")
        if values.get("zones") is not None:
            # nastavení zón z cizího souboru jen platné (neplatná část = výchozí hodnota)
            from apps.analytics import zones

            values["zones"] = zones.validate(values["zones"])[0]
        protocol = imp.upsert(
            "protokoly", Protocol,
            {"organization": org, "code": item["code"], "version": item["version"]}, values)
        for pm in item["metriky"]:
            imp.upsert("metriky protokolů", ProtocolMetric,
                       {"protocol": protocol, "metric": imp.metric(pm["metrika"], org)},
                       _data_fields(pm, "metrika"))

    _import_kind_links(imp, data, kind_state)

    for item in data.get("pristroje", []):
        org = imp.org(item["organizace"])
        protocol = _protocol(item, org)
        imp.upsert("přístroje", DeviceFormat, {"organization": org, "code": item["code"]},
                   {**_data_fields(item, "code", "protokol", "verze_protokolu"),
                    "protocol": protocol})

    for item in data.get("profily_importu", []):
        org = imp.org(item["organizace"])
        protocol = _protocol(item, org)
        profile = imp.upsert(
            "profily importu", ImportProfile,
            {"organization": org, "device": item["device"], "test_type": item["test_type"]},
            {**_data_fields(item, "device", "test_type", "protokol", "verze_protokolu",
                            "sloupce"), "protocol": protocol})
        for col in item["sloupce"]:
            imp.upsert("importované sloupce", ImportColumn,
                       {"profile": profile, "column": col["column"]},
                       {"metric": imp.metric(col["metrika"], org), "factor": col["factor"],
                        "with_sides": col.get("with_sides", True),
                        "side": col.get("side", ""), "segment": col.get("segment", "")})

    # Balíčky pro sport: chybějící testy se doplní a pořadí srovná podle souboru;
    # testy, které v souboru nejsou, zůstanou (import nic nemaže).
    for item in data.get("baterie", []):
        sport = imp.sport(item["sport"])
        values = {"organization": sport.organization, "name": item["name"],
                  "note": item.get("note", "")}
        if "retest_weeks" in item:     # starší soubory interval nemají – nepřepsat ho prázdným
            values["retest_weeks"] = item["retest_weeks"]
        battery = imp.upsert("balíčky pro sport", TestBattery,
                             {"sport": sport, "category": item["category"]}, values)
        tests = BatteryItem.objects.filter(battery=battery).values_list("protocol_id", "order")
        before = set(tests)
        for order, ref in enumerate(item["protokoly"], start=1):
            protocol = Protocol.objects.filter(code=ref["kod"], version=ref["verze"]).first()
            if protocol is None:
                raise ImportError_(f"Protokol „{ref['kod']}“ z balíčku v souboru chybí.")
            BatteryItem.objects.update_or_create(battery=battery, protocol=protocol,
                                                 defaults={"order": order})
        if set(tests.all()) != before:
            imp.changed_relations("balíčky pro sport")       # náhled řekne i přidaný test

    from apps.booking.models import Offer

    for item in data.get("nabidka", []):
        org = imp.org(item["organizace"])
        if org is None:
            continue
        values = _data_fields(item, "name", "testy", "zamereni")
        if "zamereni" in item:          # starší soubory zaměření nemají – vazbu nechat být
            values["focus"] = imp.sport(item["zamereni"])
        offer = imp.upsert("nabídka objednávek", Offer, {"organization": org, "name": item["name"]},
                           values)
        if "testy" in item:
            offer.protocols.set(Protocol.objects.filter(code__in=item["testy"]))

    from apps.reports.models import ReportStyle

    for item in data.get("styly_zprav", []):
        org = imp.org(item["organizace"])
        if org is not None:
            imp.upsert("styly zpráv", ReportStyle,
                       {"organization": org, "audience": item["audience"],
                        "kind": item.get("kind") or ReportStyle.Kind.SUMMARY},
                       {"instructions": item["instructions"]})

    from apps.reports import blocks as report_blocks
    from apps.reports.models import Audience, ReportTemplate

    for item in data.get("sablony_zprav", []):
        org = imp.org(item["organizace"])
        kind = item.get("kind") or report_blocks.TESTING
        if (org is None or kind not in report_blocks.TEMPLATE_KINDS
                or item.get("audience") not in Audience.values):
            continue
        sport = imp.sport(item["sport"]) if item.get("sport") else None
        product = (TestKind.objects.filter(code=item["produkt"]).first()
                   if item.get("produkt") else None)
        if item.get("produkt") and product is None:
            continue                           # produkt v databázi není – šablona nemá kam
        imp.upsert("podoby zpráv", ReportTemplate,
                   {"organization": org, "kind": kind, "audience": item["audience"],
                    "sport": sport, "product": product},
                   {"composition": report_blocks.normalize_template(item.get("composition"), kind),
                    "note": item.get("note", ""), "changed_by_name": item.get("changed_by_name", "")})

    from apps.reports.models import SavedText

    for item in data.get("ulozene_texty", []):
        org = imp.org(item["organizace"])
        if org is None or item.get("druh") not in SavedText.Kind.values or not item.get("text"):
            continue
        # tentýž text podruhé nepřibude, ani když ho tu někdo uložil sám
        if not SavedText.objects.filter(organization=org, kind=item["druh"],
                                        text=item["text"]).exists():
            imp.upsert("uložené texty", SavedText,
                       {"organization": org, "kind": item["druh"], "text": item["text"]},
                       {"title": item.get("nadpis", "")})

    for item in data.get("dotazniky", []):
        questionnaire = imp.upsert(
            "dotazníky", Questionnaire,
            {"organization": imp.org(item["organizace"]), "code": item["code"]},
            _data_fields(item, "code", "otazky"))
        for q in item["otazky"]:
            imp.upsert("otázky dotazníků", Question,
                       {"questionnaire": questionnaire, "code": q["code"]},
                       _data_fields(q, "code"))

    for item in data.get("clanky", []):
        key = _article_key(Article(**{k: item.get(k) for k in ("doi", "pmid", "title",
                                                                  "year")}))
        fields = _data_fields(item, *key, "metriky", "testy", "sporty")
        if not fields.get("ai_podklady"):
            # soubor bez podkladů (nebo ze starší verze) podklady článku nesmaže
            fields.pop("ai_podklady", None)
        article = imp.upsert("články", Article, key, fields)
        changed = False
        if "metriky" in item:
            changed |= _set_related(article.metrics,
                                    MetricDef.objects.filter(code__in=item["metriky"]))
        if "testy" in item:
            changed |= _set_related(article.protocols,
                                    Protocol.objects.filter(code__in=item["testy"]))
        if "sporty" in item:
            changed |= _set_related(article.sports, [imp.sport(sp) for sp in item["sporty"]])
        if changed:
            imp.changed_relations("články")

    _import_norms(data, imp)             # po článcích, aby norma ze stejného souboru svůj našla
    _import_thresholds(data, imp)
    _import_reference_rules(data, imp)
    _import_demands(data, imp)
    _import_insights(data, imp)          # po článcích a schopnostech
    _import_justifications(data, imp)    # po článcích a testech

    replaced, codes = [], set()
    for item in data.get("pravidla", []):
        org = imp.org(item["organizace"])
        values = _data_fields(item, "code", "version", "sport", "clanky", "nahrazena", "is_active")
        if "status" not in item:        # starší soubor: zapnuté / vypnuté (vzory = návrh)
            values["status"] = (Rule.Status.ACTIVE if item.get("is_active", True)
                                else Rule.Status.PROPOSED)
        rule = imp.upsert(
            "pravidla", Rule,
            {"organization": org, "code": item["code"], "version": item["version"]},
            {**values, "applies_to_sport": imp.sport(item["sport"])})
        codes.add((rule.organization_id, rule.code))
        if item.get("nahrazena"):
            replaced.append((rule, item["nahrazena"]))
        for link in item["clanky"]:
            article = Article.objects.filter(**link["clanek"]).first()
            if article is None:
                raise ImportError_(f"Pravidlo {rule.code} odkazuje na článek, "
                                   f"který v souboru není: {link['clanek']}.")
            imp.upsert("vazby pravidel na články", RuleArticle,
                       {"rule": rule, "article": article},
                       {"relevance_note": link["relevance_note"]})

    for rule, newer_version in replaced:
        newer = Rule.objects.filter(organization_id=rule.organization_id, code=rule.code,
                                    version=newer_version).first()
        Rule.objects.filter(pk=rule.pk).exclude(replaced_by=newer).update(replaced_by=newer)
    for organization_id, code in codes:      # aktuální je jen nejnovější verze kódu
        rule_versions.one_current(organization_id, code)

    if data.get("genetika"):
        from apps.genetics.transfer import import_genetics

        try:
            import_genetics(data["genetika"], imp)
        except ValueError as exc:
            raise ImportError_(str(exc)) from exc

    return imp.counts


def preview_catalog(data: dict, *, default_org: Organization | None = None,
                    changes: dict | None = None) -> dict:
    """Co by import udělal: proběhne celý a vrátí se zpět, databáze zůstane, jak byla."""
    with transaction.atomic():
        counts = import_catalog(data, default_org=default_org, changes=changes)
        transaction.set_rollback(True)
    return counts


def totals(counts: dict) -> dict:
    """Součet přes všechny části balíčku."""
    total = empty_counts()
    for entry in counts.values():
        for key in total:
            total[key] += entry.get(key, 0)
    return total


def describe(data: dict) -> dict:
    """Odkud a z kdy balíček je a kolik čeho obsahuje (pro náhled před načtením)."""
    meta = data.get("meta") or {}
    counts = {label: len(data.get(key) or []) for key, label in INVENTORY}
    genetics = data.get("genetika") or {}
    counts["genové karty"] = len(genetics.get("karty") or [])
    return {"instance": meta.get("instance", ""), "vytvoreno": meta.get("vytvoreno", ""),
            "organizace": meta.get("organizace", []), "obsah": meta.get("obsah", ""),
            "polozky": {k: v for k, v in counts.items() if v}}


INVENTORY = [
    ("sporty", "sporty"), ("tymy", "týmy"), ("druhy_testu", "produkty"),
    ("metriky", "ukazatele"), ("protokoly", "testy"),
    ("baterie", "balíčky pro sport"), ("normy", "normy"), ("mdc_skupiny", "MDC a SWC skupin"),
    ("interni_reference", "pravidla interních referencí"), ("pravidla", "pravidla"),
    ("clanky", "články"), ("naroky_sportu", "nároky sportu"), ("poznatky", "poznatky z článků"),
    ("dotazniky", "dotazníky"), ("pristroje", "přístroje"),
    ("profily_importu", "profily importu"), ("nabidka", "nabídka objednávek"),
    ("styly_zprav", "pokyny pro model"), ("sablony_zprav", "podoby zpráv"),
    ("ulozene_texty", "uložené texty"),
]

# Tvary pro „1 sport, 3 sporty, 5 sportů“ u částí balíčku.
FORMS = {
    "sporty": ("sport", "sporty", "sportů"),
    "týmy": ("tým", "týmy", "týmů"),
    "produkty": ("produkt", "produkty", "produktů"),
    "ukazatele": ("ukazatel", "ukazatele", "ukazatelů"),
    "testy": ("test", "testy", "testů"),
    "balíčky pro sport": ("balíček pro sport", "balíčky pro sport", "balíčků pro sport"),
    # historie přenosů z doby, kdy se balíčkům říkalo baterie
    "baterie testů": ("balíček pro sport", "balíčky pro sport", "balíčků pro sport"),
    "normy": ("norma", "normy", "norem"),
    "MDC a SWC skupin": ("hodnota MDC/SWC", "hodnoty MDC/SWC", "hodnot MDC/SWC"),
    "pravidla interních referencí": ("sada pravidel interních referencí",
                                     "sady pravidel interních referencí",
                                     "sad pravidel interních referencí"),
    "pravidla": ("pravidlo", "pravidla", "pravidel"),
    "články": ("článek", "články", "článků"),
    "schopnosti": ("schopnost", "schopnosti", "schopností"),
    "nároky sportu": ("nárok sportu", "nároky sportu", "nároků sportu"),
    "poznatky z článků": ("poznatek z článku", "poznatky z článků", "poznatků z článků"),
    "dotazníky": ("dotazník", "dotazníky", "dotazníků"),
    "přístroje": ("přístroj", "přístroje", "přístrojů"),
    "profily importu": ("profil importu", "profily importu", "profilů importu"),
    "nabídka objednávek": ("položka nabídky", "položky nabídky", "položek nabídky"),
    "pokyny pro model": ("pokyn pro model", "pokyny pro model", "pokynů pro model"),
    "podoby zpráv": ("vlastní podoba zprávy", "vlastní podoby zpráv", "vlastních podob zpráv"),
    "uložené texty": ("uložený text", "uložené texty", "uložených textů"),
    "genové karty": ("genová karta", "genové karty", "genových karet"),
    "klienti": ("klient", "klienti", "klientů"),
    "sportovci": ("klient", "klienti", "klientů"),        # balíčky vytvořené do 12/2026
    "účty": ("účet", "účty", "účtů"),
}


def with_count(label: str, n: int) -> str:
    """„1 sport“, „3 články“, „17 genových karet“."""
    one, few, many = FORMS.get(label, (label, label, label))
    return f"{n} {one if n == 1 else few if 2 <= n <= 4 else many}"


def inventory() -> dict:
    """Kolik čeho by balíček z této instance obsahoval (bez sestavování celého balíčku)."""
    from apps.booking.models import Offer
    from apps.genetics.models import GeneCard
    from apps.reports.models import ReportStyle, ReportTemplate, SavedText

    models = [
        ("sporty", Sport), ("týmy", Team), ("produkty", TestKind), ("ukazatele", MetricDef),
        ("testy", Protocol),
        ("balíčky pro sport", TestBattery), ("normy", Norm),
        ("MDC a SWC skupin", ChangeThreshold), ("pravidla", Rule), ("články", Article),
        ("nároky sportu", SportDemand), ("poznatky z článků", Insight),
        ("zdůvodnění metodiky", Justification),
        ("dotazníky", Questionnaire), ("přístroje", DeviceFormat),
        ("profily importu", ImportProfile), ("nabídka objednávek", Offer),
        ("pokyny pro model", ReportStyle), ("podoby zpráv", ReportTemplate),
        ("uložené texty", SavedText), ("genové karty", GeneCard),
    ]
    return {label: n for label, model in models if (n := model.objects.count())}
