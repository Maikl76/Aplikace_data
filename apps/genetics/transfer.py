"""
Přenos katalogu genetiky (oblasti, varianty, panely, karty, interakce)
spolu s ostatním katalogem (Nastavení → Další nastavení → Přenos nastavení, ulozit-katalog /
nacist-katalog), nebo samostatně v balíčku „jen genetika a články“.

Co se páruje podle čeho: oblast podle kódu, varianta podle rsID, karta podle
varianty a verze, interakce podle názvu a předpokladu, článek podle DOI,
PMID, nebo názvu a roku, ukazatel podle kódu. Děti karty (texty, doporučení,
důkazy, zdroje, scénáře, revizní záznamy) se nahradí obsahem ze souboru –
jen když se liší; stejné zůstanou, jak jsou.

Genetika se připravuje na jednom místě a do ostatních instancí se zrcadlí:
interakce, obecné nepřípustné výroky a vlastní oblasti bez karet, které
v balíčku nejsou (ve zdrojové instanci smazané nebo přejmenované), se
smažou – náhled je ukáže jako „smazané“. Interakce varianty, o které balíček
nic neví, zůstane.

S kartou se přenese i to, na které ze čtyř otázek garant odpověděl (``GeneCard.answers``),
a u položky panelu potvrzený zápis laboratoře. Zápis potvrzený tady nepřepíše balíček, ve kterém
potvrzený není – jinak by po načtení nešly opisovat výsledky.

Účty se nepřenáší: garanty oblastí přiřadí správce znovu. Kdo kartu schválil
a kdo rozhodl revizní záznam, přijde jako jméno; s účtem se spáruje, jen
když tu je účet se stejným přihlašovacím i celým jménem. Soubor v repozitáři
(ulozit-katalog) nese jen jména, přihlašovací jména ne. Vzorky a genotypy
klientů do katalogu nepatří nikdy.
"""

import json

from django.contrib.auth import get_user_model
from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Q
from django.utils.dateparse import parse_datetime

from apps.catalog.transfer import _article_key, _set_related

from .models import (
    CardEvidence,
    CardRevision,
    CardSource,
    ContextScenario,
    Domain,
    ForbiddenStatement,
    GeneCard,
    GeneInteraction,
    GenePanel,
    GeneVariant,
    GenotypeText,
    PanelItem,
    Recommendation,
    ScenarioText,
    person_label,
)
from .topics import OPPOSITE_STRAND, WITHOUT_BACKGROUND, renamed

SKIP = {"id", "created_at", "updated_at", "organization"}
# Klíč úkolu revize obsahuje čísla řádků – platí jen v instanci, kde vznikl, nepřenáší se.
# Starší balíček nová pole revizního záznamu nemá – při porovnání platí výchozí hodnoty.
REVISION_LOCAL = ("decided_by_name", "task_key")
REVISION_DEFAULTS = {"text_before": None, "reverted": False}
RECOMMENDATION_DEFAULTS = {"is_active": True}
CHILDREN = ("texty", "doporuceni", "dukazy", "zdroje", "nepripustne", "scenare", "revize")
ARTICLE_KEYS = ("doi", "pmid", "title", "year")


def _plain(obj, *, skip=()) -> dict:
    return {f.name: getattr(obj, f.name) for f in obj._meta.concrete_fields
            if f.name not in SKIP and f.name not in skip and not f.is_relation}


def _org(obj):
    return obj.organization.short_name if obj.organization_id else None


def _card_ref(card):
    return None if card is None else {"varianta": card.variant.rsid, "verze": card.version}


def _person(user, name: str = "") -> dict | None:
    """Kdo schválil nebo rozhodl: účet (přihlašovací a celé jméno), jinak přenesené jméno."""
    if user is not None:
        return {"ucet": user.get_username(), "jmeno": person_label(user)}
    return {"jmeno": name} if name else None


def _article_ref(article) -> dict | None:
    """Odkaz na článek knihovny stejným klíčem, jakým se přenáší články (DOI, PMID, název a rok)."""
    return None if article is None else _article_key(article)


def _norm(value):
    """Stejná podoba jako v souboru (data jako text) – aby šlo porovnat databázi se souborem."""
    return json.loads(json.dumps(value, default=str))


# --- export -------------------------------------------------------------------------------

def export_genetics() -> dict:
    return {
        "oblasti": [
            {"organizace": _org(d), **_plain(d, skip={"metrics_seeded"}),
             "ukazatele": sorted(m.code for m in d.metrics.all())}
            for d in Domain.objects.prefetch_related("metrics").order_by("order", "code")
        ],
        "varianty": [
            {"organizace": _org(v), "oblast": v.domain.code, **_plain(v)}
            for v in GeneVariant.objects.select_related("domain").order_by("order", "rsid")
        ],
        "panely": [
            {"organizace": _org(p), **_plain(p),
             "polozky": [{"varianta": i.variant.rsid, **_plain(i)}
                         for i in p.items.select_related("variant").order_by("order", "pk")]}
            for p in GenePanel.objects.order_by("code", "version")
        ],
        "karty": [_card(c) for c in GeneCard.objects.select_related("variant", "supersedes",
                                                                    "approved_by")
                  .order_by("variant__rsid", "version")],
        "interakce": [
            {"organizace": _org(i), "karta": _card_ref(i.source_card), **_plain(i)}
            for i in GeneInteraction.objects.select_related("source_card__variant")
            .order_by("order", "pk")
        ],
        "nepripustne_vyroky": [_plain(f, skip={"card"})
                               for f in ForbiddenStatement.objects.filter(card__isnull=True)],
    }


def _card(card) -> dict:
    return {
        "organizace": _org(card), "varianta": card.variant.rsid,
        "nahrazuje": _card_ref(card.supersedes),
        **_plain(card, skip={"approved_by_name"}),
        "schvalil": _person(card.approved_by, card.approved_by_name),
        **_card_children(card),
    }


def _card_children(card, *, compare: bool = False) -> dict:
    """Části karty v podobě balíčku; pro porovnání (compare) je u rozhodnutí jen jméno."""
    return {
        "texty": [_plain(t) for t in card.genotype_texts.all()],
        "doporuceni": [{**_plain(r), "protokol": r.protocol.code if r.protocol_id else None}
                       for r in card.recommendations.select_related("protocol")],
        "dukazy": [{**_plain(e), "clanek": _article_ref(e.article)}
                   for e in card.evidence.select_related("article")],
        "zdroje": [{**_plain(s), "clanek": _article_ref(s.article)}
                   for s in card.sources.select_related("article")],
        "nepripustne": [_plain(f) for f in card.forbidden_statements.all()],
        "scenare": [{**_plain(s), "otazka": s.question.code if s.question_id else None,
                     "texty": [_plain(t) for t in s.texts.all()]}
                    for s in card.scenarios.select_related("question").prefetch_related("texts")],
        "revize": [{**_plain(r, skip=set(REVISION_LOCAL)),
                    "rozhodl": (r.decider_label if compare
                                else _person(r.decided_by, r.decided_by_name))}
                   for r in card.revisions.select_related("decided_by")],
    }


def without_logins(genetics: dict) -> dict:
    """Bez přihlašovacích jmen (soubor v repozitáři) – kdo schválil a rozhodl, zůstane jménem."""
    for card in genetics.get("karty", []):
        for ref in [card.get("schvalil"), *(r.get("rozhodl") for r in card.get("revize", []))]:
            if isinstance(ref, dict):
                ref.pop("ucet", None)
    return genetics


# --- import -------------------------------------------------------------------------------

def _fields(item: dict, *remove) -> dict:
    return {k: v for k, v in item.items() if k not in remove and k != "organizace"}


class _People:
    """
    Účty se nepřenáší. Kdo schválil nebo rozhodl, se spáruje s účtem, jen když
    tu je účet se stejným přihlašovacím i (vyplněným) celým jménem – jinak by se
    rozhodnutí připsalo jinému člověku se stejným přihlášením. Jinak zůstane jméno.
    """

    def __init__(self):
        self._cache = {}

    def resolve(self, ref) -> tuple:
        if not isinstance(ref, dict):
            return None, ""
        name = str(ref.get("jmeno") or "").strip()[:150]
        login = str(ref.get("ucet") or "").strip()
        if (login, name) not in self._cache:
            user = get_user_model().objects.filter(username=login).first() if login and name else None
            if user is not None and (not user.get_full_name() or user.get_full_name() != name):
                user = None
            self._cache[(login, name)] = (user, "" if user else name)
        return self._cache[(login, name)]


def import_genetics(data: dict, imp) -> None:
    """``imp`` je _Importer z katalogu (org(), upsert(), changed_relations(), deleted())."""
    people = _People()
    covered = _covered_orgs(data, imp)
    older = not any("answers" in card for card in data.get("karty", []))

    domains = set()
    for item in data.get("oblasti", []):
        org = imp.org(item["organizace"])
        domain = imp.upsert("oblasti", Domain, {"organization": org, "code": item["code"]},
                            _fields(item, "code", "ukazatele", "metrics_seeded"))
        domains.add(domain.pk)
        if "ukazatele" in item:
            if _set_related(domain.metrics, _metrics(item, org)):
                imp.changed_relations("oblasti")
            if not domain.metrics_seeded:     # ukazatele určil balíček – výchozí se nedoplní
                Domain.objects.filter(pk=domain.pk).update(metrics_seeded=True)

    for item in data.get("varianty", []):
        org = imp.org(item["organizace"])
        domain = Domain.objects.filter(code=item["oblast"]).order_by("organization_id").first()
        if domain is None:
            raise ValueError(f"Oblast „{item['oblast']}“ pro variantu {item['rsid']} v souboru chybí.")
        values = {**_fields(item, "rsid", "oblast"), "domain": domain}
        values.setdefault("opposite_strand", item["rsid"] in OPPOSITE_STRAND)
        if older:                    # balíček z doby před čtyřmi otázkami: jen odborné podtituly
            values["subtitle"] = renamed(item["rsid"], values.get("subtitle", ""))
            if item["rsid"] in WITHOUT_BACKGROUND:
                values.pop("is_active", None)
        imp.upsert("genové varianty", GeneVariant, {"organization": org, "rsid": item["rsid"]},
                   values)

    for item in data.get("panely", []):
        org = imp.org(item["organizace"])
        panel = imp.upsert("panely variant", GenePanel,
                           {"organization": org, "code": item["code"], "version": item["version"]},
                           _fields(item, "code", "version", "polozky"))
        for row in item.get("polozky", []):
            variant = _variant(row["varianta"])
            imp.upsert("varianty v panelu", PanelItem, {"panel": panel, "variant": variant},
                       _panel_item(row, PanelItem.objects.filter(panel=panel,
                                                                 variant=variant).first()))

    cards = {}
    for item in data.get("karty", []):
        org = imp.org(item["organizace"])
        variant = _variant(item["varianta"])
        # karta bez záznamu odpovědí: schválená platí celá, návrh nemá odpovězeno nic
        values = {"answers": None,
                  **_fields(item, "varianta", "version", "nahrazuje", "schvalil",
                            "approved_by_name", *CHILDREN),
                  "organization": org}
        if "schvalil" in item:     # starší balíčky jméno nemají – pak se schvalovatel nemění
            user, name = people.resolve(item["schvalil"])
            current = (GeneCard.objects.filter(variant=variant, version=item["version"])
                       .select_related("approved_by").first())
            if user is None and name and current is not None and current.approver_label == name:
                user, name = current.approved_by, current.approved_by_name   # týž člověk
            values["approved_by"], values["approved_by_name"] = user, name
        card = imp.upsert("genové karty", GeneCard, {"variant": variant, "version": item["version"]},
                          values)
        cards[(variant.rsid, card.version)] = (card, item.get("nahrazuje"))
        if _sync_children(card, item, people):
            imp.changed_relations("genové karty")
    for card, ref in cards.values():
        if ref:
            previous = cards.get((ref["varianta"], ref["verze"]))
            card.supersedes = previous[0] if previous else GeneCard.objects.filter(
                variant__rsid=ref["varianta"], version=ref["verze"]).first()
            card.save(update_fields=["supersedes"])

    if "interakce" in data:
        seen = set()
        for item in data["interakce"]:
            org = imp.org(item["organizace"])
            source = None
            if item.get("karta"):
                source = GeneCard.objects.filter(variant__rsid=item["karta"]["varianta"],
                                                 version=item["karta"]["verze"]).first()
            interaction = imp.upsert(
                "interakce variant", GeneInteraction,
                {"organization": org, "title": item["title"], "assumption": item["assumption"]},
                {**_fields(item, "title", "assumption", "karta"), "source_card": source})
            seen.add(interaction.pk)
        # Smazané a přejmenované ve zdroji. Interakce varianty, kterou balíček nezná, zůstane.
        known = {v["rsid"] for v in data.get("varianty", [])}
        stale = (GeneInteraction.objects.filter(covered).exclude(pk__in=seen)
                 .filter(Q(source_card__isnull=True) | Q(source_card__variant__rsid__in=known)))
        for interaction in stale:
            interaction.delete()
            imp.deleted("interakce variant", interaction)

    if "nepripustne_vyroky" in data:
        keep = set()
        for item in data["nepripustne_vyroky"]:
            keep.add(imp.upsert("nepřípustné výroky", ForbiddenStatement,
                                {"card": None, "text": item["text"]}, _fields(item, "text")).pk)
        for statement in ForbiddenStatement.objects.filter(card__isnull=True).exclude(pk__in=keep):
            statement.delete()
            imp.deleted("nepřípustné výroky", statement)

    if "oblasti" in data:
        # Vlastní oblast smazaná ve zdroji (smazat jde jen oblast bez karet). Výchozí oblasti
        # a oblasti s kartami zůstanou vždy.
        from .seed import DOMAINS

        defaults = Q(organization__isnull=True, code__in=[code for code, _, _ in DOMAINS])
        stale = (Domain.objects.filter(covered).exclude(pk__in=domains).exclude(defaults)
                 .filter(variants__isnull=True))
        for domain in stale:
            domain.delete()
            imp.deleted("oblasti", domain)


def _panel_item(row: dict, current) -> dict:
    """Položka panelu ze souboru; zápis laboratoře potvrzený tady nepřepíše nepotvrzený."""
    values = _fields(row, "varianta")
    if not row.get("confirmed_at"):
        if current is not None and current.confirmed_at:
            for name in ("genotype_map", "confirmed_at", "confirmed_by_name"):
                values.pop(name, None)
        return values
    confirmed = parse_datetime(str(row["confirmed_at"]))
    if current is None or current.confirmed_at != confirmed:
        values["confirmed_by"] = None          # účet se nepřenáší, zůstane jméno
    return {**values, "confirmed_at": confirmed}


def _covered_orgs(data: dict, imp) -> Q:
    """Záznamy, za které balíček mluví: sdílené a pracovišť, na která se načítá."""
    names = {item.get("organizace") for key in ("oblasti", "varianty", "panely", "karty", "interakce")
             for item in data.get(key, [])} - {None}
    orgs = {imp.org(name).pk for name in names}
    if imp.default_org is not None:
        orgs.add(imp.default_org.pk)
    return Q(organization__isnull=True) | Q(organization_id__in=orgs)


def _metrics(item: dict, org) -> list:
    """Ukazatele oblasti podle kódů; chybějící zastaví načtení se srozumitelnou zprávou."""
    from apps.catalog.models import MetricDef

    found = []
    for code in item["ukazatele"]:
        metric = (MetricDef.objects.filter(code=code, organization=org).first()
                  or MetricDef.objects.filter(code=code, organization__isnull=True).first()
                  or MetricDef.objects.filter(code=code).order_by("pk").first())
        if metric is None:
            raise ValueError(f"Oblast „{item.get('name', item['code'])}“ má ukazatel „{code}“, "
                             "který v této databázi není. Načtěte celý balíček (s katalogem "
                             "testů), nebo ukazatel založte.")
        found.append(metric)
    return found


def _variant(rsid: str) -> GeneVariant:
    try:
        return GeneVariant.objects.filter(rsid=rsid).order_by("organization_id").first() or \
            GeneVariant.objects.get(rsid=rsid)
    except ObjectDoesNotExist as exc:
        raise ValueError(f"Varianta {rsid} v souboru chybí.") from exc


def _protocol(code):
    """Test z katalogu podle kódu; neznámý kód doporučení nezastaví, jen bez testu."""
    if not code:
        return None
    from apps.catalog.models import Protocol

    return Protocol.objects.filter(code=code).order_by("-version", "organization_id").first()


def _question(code):
    """Otázka dotazníku genetiky podle kódu; bez ní scénář zůstane nenapojený (a vypnutý)."""
    if not code:
        return None
    from apps.catalog.models import Question

    from .seed import QUESTIONNAIRE_CODE

    return Question.objects.filter(questionnaire__code=QUESTIONNAIRE_CODE, code=code).first()


def _article(ref):
    """Článek knihovny podle odkazu ze souboru; neznámý nechá zdroj bez článku."""
    if not isinstance(ref, dict):
        return None
    lookup = {k: ref[k] for k in ARTICLE_KEYS if k in ref}
    if not lookup:
        return None
    from apps.evidence.models import Article

    return Article.objects.filter(**lookup).order_by("pk").first()


def _code(obj):
    return obj.code if obj is not None else None


def _wanted_children(item: dict, people) -> dict:
    """Děti karty ze souboru tak, jak by po načtení vypadaly tady (s napárovanými odkazy)."""
    def linked(row):
        return {**row, "clanek": _article_ref(_article(row.get("clanek")))}

    return _norm({
        "texty": item.get("texty", []),
        "doporuceni": [{**RECOMMENDATION_DEFAULTS, **row,
                        "protokol": _code(_protocol(row.get("protokol")))}
                       for row in item.get("doporuceni", [])],
        "dukazy": [linked(row) for row in item.get("dukazy", [])],
        "zdroje": [linked(row) for row in item.get("zdroje", [])],
        "nepripustne": item.get("nepripustne", []),
        "scenare": [{**row, "otazka": _code(_question(row.get("otazka")))}
                    for row in item.get("scenare", [])],
        "revize": [{**REVISION_DEFAULTS, **_fields(row, *REVISION_LOCAL),
                    "rozhodl": _label(*people.resolve(row.get("rozhodl")))}
                   for row in item.get("revize", [])],
    })


def _label(user, name: str) -> str:
    return person_label(user) or name


def _sync_children(card, item: dict, people) -> bool:
    """Nahradí děti karty, jen když se ze souboru liší; vrací, zda se změnily."""
    if _norm(_card_children(card, compare=True)) == _wanted_children(item, people):
        return False
    _children(card, item, people)
    return True


def _children(card, item: dict, people=None) -> None:
    """Děti karty podle souboru (i pro návrhy karet z katalog/karty)."""
    people = people or _People()
    for related in (card.genotype_texts, card.recommendations, card.evidence, card.sources,
                    card.forbidden_statements, card.scenarios, card.revisions):
        related.all().delete()
    for row in item.get("texty", []):
        GenotypeText.objects.create(card=card, **row)
    for row in item.get("doporuceni", []):
        Recommendation.objects.create(card=card, protocol=_protocol(row.get("protokol")),
                                      **_fields(row, "protokol"))
    for row in item.get("dukazy", []):
        CardEvidence.objects.create(card=card, article=_article(row.get("clanek")),
                                    **_fields(row, "clanek"))
    for row in item.get("zdroje", []):
        CardSource.objects.create(card=card, article=_article(row.get("clanek")),
                                  **_fields(row, "clanek"))
    for row in item.get("nepripustne", []):
        ForbiddenStatement.objects.create(card=card, **row)
    for row in item.get("scenare", []):
        scenario = ContextScenario.objects.create(card=card, question=_question(row.get("otazka")),
                                                  **_fields(row, "texty", "otazka"))
        for text in row.get("texty", []):
            ScenarioText.objects.create(scenario=scenario, **text)
    for row in item.get("revize", []):
        user, name = people.resolve(row.get("rozhodl"))
        CardRevision.objects.create(card=card, decided_by=user, decided_by_name=name,
                                    **_fields(row, "rozhodl", *REVISION_LOCAL))
