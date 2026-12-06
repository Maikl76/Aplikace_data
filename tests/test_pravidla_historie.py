"""
Pravidla – pracoviště a historie verzí jako u MDC:

- zpráva bere jen platná pravidla pracoviště testovacího dne a sdílená,
- změna podmínky, textů, závažnosti, kontraindikace nebo sportu = nová verze
  (nový záznam); dosavadní zůstane „nahrazené“ i s nálezy a se svou podmínkou,
- zapnutí a vyřazení je rozhodnutí s datem, jménem a odůvodněním,
- smazat jde jen pravidlo, jehož žádná verze nedala nález,
- verze se přenášejí s katalogem i se vztahem nahrazení (i ze staršího souboru).
"""

from datetime import date

from django.core.management import call_command
from django.urls import reverse

from apps.catalog import transfer
from apps.core.models import Organization, Role
from apps.evidence.forms import ArticleForm
from apps.evidence.models import Article
from apps.reports import narrative
from apps.rules import engine, versions
from apps.rules.models import Rule, RuleArticle
from apps.subjects.models import Subject
from tests.test_pravidla_nastaveni import _catalog, _form, _measure, _user, org  # noqa: F401

Status = Rule.Status


def _rule(organization, **extra):
    data = {"organization": organization, "code": "pomer", "name": "Poměr IR/ER", "status": Status.ACTIVE,
            "condition": {"metric": "ir_er_pomer", "op": "<", "value": 1.0},
            "finding_template": "Poměr {value_txt} je pod {threshold_txt}.",
            "recommendation_template": "Posílit zevní rotátory (práh {threshold_txt})."}
    data.update(extra)
    return Rule.objects.create(**data)


def _session(organization, value=0.85, day=date(2026, 3, 1)):
    sport, protocol, ratio, _ = _catalog(organization)
    subject = Subject.objects.create(organization=organization, code="FTVS-0001", sport=sport,
                                     sex="M")
    return _measure(organization, subject, protocol, day, ratio, value)


def test_zprava_bere_jen_pravidla_sveho_pracoviste_a_sdilena(org):  # noqa: F811
    session = _session(org)
    other = Organization.objects.create(name="Jiné pracoviště", short_name="jine")
    _rule(other, code="cizi", name="Cizí")
    _rule(None, code="sdilene", name="Sdílené")
    _rule(org, code="vlastni", name="Vlastní")
    _rule(org, code="vypnute", name="Vypnuté", status=Status.PROPOSED)
    codes = {f.rule.code for f in engine.evaluate_session(session, persist=False)}
    assert codes == {"sdilene", "vlastni"}


def test_zmena_zalozi_verzi_stare_nalezy_zustanou_u_sve_verze(org):  # noqa: F811
    session = _session(org)
    eva, _ = _user(org, Role.ADMIN, "spravce")
    eva.first_name, eva.last_name = "Eva", "Ukázková"
    eva.save()
    article = Article.objects.create(title="Shoulder ratios", year=2021, doi="10.1/x",
                                     status=Article.Status.APPROVED)
    v1 = _rule(org)
    RuleArticle.objects.create(rule=v1, article=article, relevance_note="stejný test")
    old_finding = engine.evaluate_session(session)[0]
    assert old_finding.rule == v1 and old_finding.text == "Poměr 0,85 je pod 1,00."

    # jen název: bez nové verze
    same, bumped, _ = versions.change(v1, {"name": "Poměr rotací IR/ER"}, user=eva)
    assert same == v1 and not bumped and Rule.objects.count() == 1

    # platné pravidlo: změna prahu chce důvod, pak vznikne verze 2
    values = {"condition": {"metric": "ir_er_pomer", "op": "<", "value": 0.9}}
    try:
        versions.change(v1, values, user=eva)
        raise AssertionError("bez důvodu nesmí projít")
    except versions.VersionError as exc:
        assert "proč ho měníte" in str(exc)
    v2, bumped, links = versions.change(v1, values, user=eva, reason="práh podle studie")
    v1.refresh_from_db()
    assert bumped and v2.version == 2 and v2.status == Status.ACTIVE
    assert (v1.status, v1.replaced_by, v1.condition["value"]) == (Status.REPLACED, v2, 1.0)
    assert (v2.reason, v2.proposed_by_name, v2.decided_by_name) == (
        "práh podle studie", "Eva Ukázková", "Eva Ukázková")
    assert [(link.article, link.relevance_note) for link in v2.rule_articles.all()] == [
        (article, "stejný test")]
    assert set(links) == set(v1.rule_articles.values_list("pk", flat=True))

    # starý nález patří verzi 1 a doporučení bere z její šablony
    old_finding.refresh_from_db()
    assert old_finding.rule == v1 and old_finding.rule_version == 1
    assert narrative.recommendations([old_finding]) == ["Posílit zevní rotátory (práh 1,00)."]
    # nové vyhodnocení jde jen přes platnou verzi 2
    new = engine.evaluate_session(session)
    assert [(f.rule.version, f.text) for f in new] == [(2, "Poměr 0,85 je pod 0,90.")]
    assert versions.current(v1) == v2 and [r.version for r in versions.versions(v1)] == [2, 1]


def test_zapnuti_vyrazeni_a_historie_na_strance(org):  # noqa: F811
    admin, client = _user(org, Role.ADMIN, "spravce")
    admin.first_name, admin.last_name = "Eva", "Ukázková"
    admin.save()
    _catalog(org)
    v1 = _rule(org, status=Status.PROPOSED)
    edit = reverse("rule_edit", args=[v1.pk])
    assert "Zapnout – bude platné" in client.get(edit).content.decode()
    client.post(edit, {"akce": "zapnout", "duvod": "práh ověřen"})
    v1.refresh_from_db()
    assert v1.status == Status.ACTIVE and v1.decision_reason == "práh ověřen"
    # vyřazení bez důvodu neprojde
    text = client.post(edit, {"akce": "vyradit", "duvod": " "}, follow=True).content.decode()
    v1.refresh_from_db()
    assert v1.status == Status.ACTIVE and "proč pravidlo vyřazujete" in text
    # nová verze přes formulář (důvod povinný), pak vyřazení s důvodem
    client.post(edit, _form(name="Poměr IR/ER", r0_metric="ir_er_pomer", r0_speed="",
                            finding_template="Poměr {value_txt} pod {threshold_txt}.",
                            recommendation_template="", duvod_zmeny="kratší text"))
    v2 = Rule.objects.get(version=2)
    client.post(reverse("rule_edit", args=[v2.pk]), {"akce": "vyradit", "duvod": "nepoužíváme"})
    v2.refresh_from_db()
    assert v2.status == Status.RETIRED and v2.decided_by_name == "Eva Ukázková"
    # stará verze se neotevře k úpravě – přesměruje na aktuální, historie ukáže obě
    response = client.get(edit)
    assert response.status_code == 302 and response.url.startswith(
        reverse("rule_edit", args=[v2.pk]))
    page = client.get(reverse("rule_edit", args=[v2.pk])).content.decode()
    assert "Historie verzí (2)" in page and "kratší text" in page and "nepoužíváme" in page
    assert "práh ověřen" in page and "→ v2" in page
    # vyřazené znovu zapnout jde
    client.post(reverse("rule_edit", args=[v2.pk]), {"akce": "zapnout", "duvod": "zase ano"})
    v2.refresh_from_db()
    assert v2.status == Status.ACTIVE
    # přehled ukazuje jen aktuální verzi s odkazem na historii
    listing = client.get(reverse("rules_settings"))
    assert [r.pk for r in listing.context["rules"]] == [v2.pk]
    assert "historie (2 verze)" in listing.content.decode()


def test_smazat_jde_jen_bez_nalezu_ve_vsech_verzich(org):  # noqa: F811
    session = _session(org)
    v1 = _rule(org)
    engine.evaluate_session(session)                      # nález verze 1
    v2, _, _ = versions.change(v1, {"severity": "high"}, reason="závažnější")
    try:
        versions.delete(v2)
        raise AssertionError("nález ve verzi 1 brání smazání")
    except versions.VersionError:
        pass
    session.findings.all().delete()
    assert versions.delete(v2) == 2 and not Rule.objects.exists()


def test_verze_se_prenaseji_s_katalogem(org):  # noqa: F811
    v1 = _rule(org, reason="vznik")
    v2, _, _ = versions.change(v1, {"severity": "high"}, reason="závažnější")
    versions.retire(v2, reason="nepoužíváme")
    data = transfer.export_catalog()
    items = sorted((i for i in data["pravidla"] if i["code"] == "pomer"),
                   key=lambda i: i["version"])
    assert [(i["version"], i["status"], i["nahrazena"]) for i in items] == [
        (1, "nahrazena", 2), (2, "vyrazena", None)]
    assert items[1]["reason"] == "závažnější" and items[1]["decision_reason"] == "nepoužíváme"

    # druhý počítač: nic z toho tam není
    Rule.objects.all().delete()
    transfer.import_catalog(data)
    v1, v2 = Rule.objects.get(version=1), Rule.objects.get(version=2)
    assert (v1.status, v1.replaced_by, v2.status) == (Status.REPLACED, v2, Status.RETIRED)
    assert transfer.import_catalog(data)["pravidla"]["beze_zmeny"] == 2

    # starší soubor bez stavů: zapnuté → platné, vypnuté → návrh; dvě aktuální verze
    # téhož kódu se srovnají (aktuální je jen nejnovější)
    Rule.objects.all().delete()
    old = [{k: v for k, v in item.items()
            if k not in ("status", "reason", "proposed_by_name", "decided_by_name",
                         "decided_at", "decision_reason", "nahrazena")} for item in items]
    old[0]["is_active"], old[1]["is_active"] = True, False
    transfer.import_catalog({**data, "pravidla": old})
    v1, v2 = Rule.objects.get(version=1), Rule.objects.get(version=2)
    assert (v1.status, v1.replaced_by, v2.status) == (Status.REPLACED, v2, Status.PROPOSED)


def test_clanek_neodpoji_starsi_verze_a_vzor_neprepise_novou_verzi(db):
    call_command("seed_catalog", verbosity=0)
    example = Rule.objects.get(code="asymetrie")
    assert example.status == Status.PROPOSED
    article = Article.objects.create(title="Asymmetry", year=2020, doi="10.2/y",
                                     status=Article.Status.APPROVED)
    RuleArticle.objects.create(rule=example, article=article)
    v2, _, _ = versions.change(example, {"severity": "high"}, reason="úprava vzoru")
    # formulář článku nabízí jen aktuální verzi a vazbu starší verze nesmaže
    form = ArticleForm(instance=article, organization=None)
    offered = set(form.fields["rules"].queryset.values_list("pk", flat=True))
    assert v2.pk in offered and example.pk not in offered
    form = ArticleForm({"title": article.title, "year": 2020, "doi": article.doi,
                        "status": Article.Status.APPROVED, "rules": []},
                       instance=article, organization=None)
    assert form.is_valid(), form.errors
    form.save()
    assert RuleArticle.objects.filter(rule=example, article=article).exists()
    # úplné založení katalogu vzor, který už má novější verzi, nepřepíše
    call_command("seed_catalog", verbosity=0)
    example.refresh_from_db()
    assert example.status == Status.REPLACED and example.replaced_by == v2
