"""
Nároky sportu a část zprávy „Co to znamená pro váš sport“.

Samotné výsledky říkají, co se naměřilo. Nároky sportu (které schopnosti rozhodují, jak
moc a čím se měří) z nich dělají závěr: silné stránky, rezervy, priority a co ověřit
příště. Tady se hlídá výpočet postavení, co jde do zprávy a k modelu, úprava závěru
diagnostikem a to, že směr tréninku je jen ze schválených poznatků z článků.
"""

from datetime import date

from django.test import Client
from django.urls import reverse

from apps.catalog.models import Ability, DemandIndicator, MetricDef, Norm, SportDemand
from apps.evidence.models import Article, Insight
from apps.reports import blocks, narrative, prompts, services, sport_profile, web
from apps.reports import facts as facts_module
from apps.reports.models import Audience
from apps.subjects.models import Consent, Sport
from tests.test_llm import model  # noqa: F401  (fixtura)
from tests.test_zpravy_nove_bloky import _two_days, lab  # noqa: F401  (fixtura)
from tests.zpravy import formular, podrobna

KEY, IMPORTANT, SUPPORTING = (SportDemand.Importance.KEY, SportDemand.Importance.IMPORTANT,
                              SportDemand.Importance.SUPPORTING)
ACTIVE = SportDemand.Status.ACTIVE


def _demand(data, ability, importance, metrics, *, status=ACTIVE, why="", targets=None,
            sport=None):
    demand = SportDemand.objects.create(
        sport=sport or data["sport"], ability=Ability.objects.get(code=ability),
        importance=importance, why=why, status=status)
    for order, code in enumerate(metrics):
        low, high = (targets or {}).get(code, (None, None))
        DemandIndicator.objects.create(demand=demand, metric=MetricDef.objects.get(code=code),
                                       target_low=low, target_high=high, order=order)
    return demand


def _profile(data):
    """
    Florbal: síla rozhoduje (pod normou), výbušnost důležitá (nad), stisk s cílovým pásmem.
    Stisk normu nemá – pásmo metodika rozhoduje až po vlastních datech a normě.
    """
    Norm.objects.filter(metric__code="grip_strength").delete()
    _demand(data, "max-sila", KEY, ["imtp_peak_force"],
            why="Síla nohou je základ pro souboje a rychlé změny směru.")
    _demand(data, "vybusna-sila", IMPORTANT, ["cmj_height"])
    _demand(data, "stisk", SUPPORTING, ["grip_strength"], targets={"grip_strength": (45, 55)})
    _demand(data, "vytrvalost", IMPORTANT, ["vo2max"])


def _insight(data, ability, text, *, kind=Insight.Kind.TRAINING,
             status=Insight.Status.APPROVED, sport="own", title="Silový trénink", **fields):
    article = Article.objects.create(title=title, authors="Novák J", year=2022,
                                     status=fields.pop("article_status",
                                                       Article.Status.APPROVED))
    return Insight.objects.create(
        article=article, kind=kind, status=status,
        sport=data["sport"] if sport == "own" else sport,
        ability=Ability.objects.get(code=ability), client_text=text,
        statement=fields.pop("statement", "Studie zjistila zlepšení o 12 %."), **fields)


def _report(data, audience=Audience.ATHLETE):
    """Koncept s podrobnou podobou – část Co to znamená pro váš sport má jen ona."""
    session = _two_days(data)
    return podrobna(services.build_draft(session, user=data["user"], audience=audience))


# --- výpočet --------------------------------------------------------------------------

def test_bez_platnych_naroku_zprava_cast_nema(lab):  # noqa: F811
    # navržený (neschválený) nárok se do zprávy nedostane
    _demand(lab, "max-sila", KEY, ["imtp_peak_force"], status=SportDemand.Status.PROPOSED)
    _demand(lab, "stisk", KEY, ["grip_strength"], status=SportDemand.Status.RETIRED)
    report = _report(lab)
    assert sport_profile.build(report.session) is None
    context = services.report_context(report)
    assert context["sport_profile"] is None
    assert "naroky" not in [b["blok"] for b in context["blocks"]]
    assert "Co to znamená pro" not in services.render_html(report)
    _, data = narrative.report_facts(report)
    assert "profil_sportu" not in data
    assert "profil_sportu" not in prompts.system_prompt(report.session)


def test_postaveni_schopnosti_priority_a_zaver(lab):  # noqa: F811
    _profile(lab)
    report = _report(lab)
    profile = sport_profile.build(report.session)
    rows = {r["ability"]: r for r in profile["abilities"]}
    # pořadí podle důležitosti ve sportu
    assert [r["importance_label"] for r in profile["abilities"]] == [
        "rozhodující", "důležitá", "důležitá", "doplňková"]
    sila, vybusnost = rows["Maximální síla"], rows["Výbušná síla nohou"]
    stisk, vytrvalost = rows["Síla stisku"], rows["Vytrvalost"]
    # 1700 N proti normě 2000 ± 300 → pod úrovní; 34,2 cm proti 30 ± 4 → nad úrovní
    assert sila["standing"] == "rezerva" and vybusnost["standing"] == "silna"
    assert sila["indicators"][0]["words"] == "pod úrovní srovnávací skupiny"
    assert "norma:" in sila["indicators"][0]["basis"]
    # stisk 41 kg: vlastní data ani norma nejsou – rozhoduje cílové pásmo nároku (45–55)
    assert stisk["standing"] == "rezerva" and stisk["indicators"][0]["kind"] == "pasmo"
    assert stisk["indicators"][0]["words"] == "pod cílovým pásmem (45,0–55,0 kg)"
    assert vytrvalost["standing"] == "nemereno" and vytrvalost["not_measured"]
    # priority: rezervy podle důležitosti (rozhodující síla před doplňkovým stiskem)
    assert profile["priorities"] == ["Maximální síla", "Síla stisku"]

    parts = profile["parts"]
    assert len(parts["silne"]) == 1 and parts["silne"][0].startswith(
        "Výbušná síla nohou (důležitá): ")
    assert "34,2 cm – nad úrovní srovnávací skupiny" in parts["silne"][0]
    assert parts["rezervy"][0].startswith("Maximální síla (rozhodující): ")
    assert "1700 N – pod úrovní srovnávací skupiny" in parts["rezervy"][0]
    assert parts["rezervy"][0].endswith("Síla nohou je základ pro souboje a rychlé změny směru.")
    # bez schváleného poznatku je priorita jen pojmenovaná – žádný vymyšlený trénink
    assert parts["priority"] == ["Maximální síla.", "Síla stisku."]
    assert parts["priste"][0].startswith("Maximální síla: zopakovat měření – ")
    assert parts["priste"][0].endswith(" – a ověřit, zda se rezerva zmenšuje.")
    assert "Vytrvalost (důležitá): tentokrát bez měření – doplnit test." in parts["priste"]


def test_ukazatel_s_nizsi_hodnotou_lepsi_a_pasmo_optima(lab):  # noqa: F811
    """Směr ukazatele: u „nižší je lepší“ je hodnota nad pásmem rezerva, pod pásmem síla."""
    fat = MetricDef.objects.get(code="body_fat_pct")
    assert fat.direction == "lower"

    def standing(value, metric, low, high):
        indicator = DemandIndicator(metric=metric, target_low=low, target_high=high)
        return sport_profile._against_target(value, metric, indicator)[:2]

    assert standing(25.0, fat, 12, 20) == ("pod", "horší než cílové pásmo (12,0–20,0 %)")
    assert standing(10.0, fat, 12, 20) == ("nad", "lepší než cílové pásmo (12,0–20,0 %)")
    assert standing(15.0, fat, 12, 20)[0] == "uroven"
    ratio = MetricDef.objects.get(code="ir_er_ratio")          # optimum: mimo pásmo na obě strany
    assert standing(2.0, ratio, 1.2, 1.6)[0] == standing(1.0, ratio, 1.2, 1.6)[0] == "mimo"
    # jen dolní mez: „aspoň 40“
    cmj = MetricDef.objects.get(code="cmj_height")
    assert standing(35.0, cmj, 40, None) == ("pod", "pod cílovým pásmem (od 40,0 cm)")
    assert standing(45.0, cmj, 40, None)[0] == "uroven"


def test_bez_normy_a_pasma_postaveni_posoudit_nejde(lab):  # noqa: F811
    Norm.objects.all().delete()
    lab["org"].reference_enabled = False
    lab["org"].save()
    _demand(lab, "max-sila", KEY, ["imtp_peak_force"])
    report = _report(lab)
    profile = services.report_context(report)["sport_profile"]
    assert profile["abilities"][0]["standing"] == "nelze"
    assert profile["empty"] and "zatím nejde posoudit" in profile["empty_note"]
    assert profile["gaps"] == [{"ability": "Maximální síla",
                                "indicators": [MetricDef.objects.get(code="imtp_peak_force").name]}]
    html = services.render_html(report)
    assert "Co to znamená pro váš sport (Florbal)" in html and "zatím nejde posoudit" in html
    assert "Silné stránky" not in html


def test_vlastni_data_rozhoduji_prvni(lab):  # noqa: F811
    """
    Pořadí rozhodování (docs/postaveni.md): vlastní data pracoviště → norma → cílové pásmo.
    Vlastní data rozhodnou sama, bez volby ve skladbě zprávy – když je pracoviště má zapnutá
    a skupina má aspoň minimum klientů.
    """
    from apps.catalog.models import BatteryItem, Protocol, TestBattery
    from apps.subjects.models import Sex, Subject
    from tests.test_zpravy_nove_bloky import DAY2, zmer

    battery = TestBattery.objects.create(organization=lab["org"], sport=lab["sport"])
    BatteryItem.objects.create(battery=battery, protocol=Protocol.objects.get(code="cmj"), order=1)
    for i in range(8):                                  # skupina: výskok 36 … 43 cm
        other = Subject.objects.create(organization=lab["org"], code=f"S-{i}", sport=lab["sport"],
                                       sex=Sex.FEMALE, birth_year=2006)
        zmer(other, DAY2, "cmj", "cmj_height", [36.0 + i])
        Consent.objects.create(subject=other, scope=Consent.Scope.RESEARCH,
                               granted_on=date(2026, 1, 1))
    _demand(lab, "vybusna-sila", KEY, ["cmj_height"], targets={"cmj_height": (30, 34)})
    report = _report(lab)                               # sportovkyně: 34,2 cm
    # norma (30 ± 4) by řekla „nad“, pásmo metodika „nad“ – vlastní data rozhodnou první
    row = services.report_context(report)["sport_profile"]["abilities"][0]
    assert row["standing"] == "rezerva"
    indicator = row["indicators"][0]
    assert (indicator["kind"], indicator["words"]) == ("vlastni_data",
                                                       "pod úrovní skupiny pracoviště")
    assert indicator["basis"].startswith("klienti pracoviště: Florbal · ženy")
    # skupina: osm sportovkyň se souhlasem (měřená sportovkyně souhlas s výzkumem nemá)
    assert "n = 8" in indicator["basis"]
    html = services.render_html(report)
    assert "pod úrovní skupiny pracoviště" in html and "data-vlastni-data" in html
    # tabulka výsledků ukáže obě zvolená srovnání, vlastní data první; norma je i ve zdrojích
    cmj = next(r for b in services.report_context(report)["results"] for r in b["rows"]
               if r["metric"].code == "cmj_height")
    assert cmj["own"].n == 8 and cmj["own_pos"] == "pod P25" and cmj["norm_ref"] == 1
    assert [c["kind"] for c in cmj["comparisons"]] == ["nasi", "norma"]
    # model dostane totéž co zpráva – i to, podle čeho se rozhodlo
    _, data = narrative.report_facts(report)
    assert data["profil_sportu"]["schopnosti"][0]["postaveni"] == "rezerva"
    fact = next(m for m in data["klicove_metriky"] if m["metrika"] == "Výška výskoku (CMJ)")
    assert fact["postaveni_podle"] == "vlastní data"
    assert fact["vuci_vlastnim_datum"] == "pod P25 skupiny klientů pracoviště"
    assert "postaveni_podle" in prompts.system_prompt(report.session)

    # bez vlastních dat rozhoduje norma (30 ± 4 → nad), bez normy pásmo metodika
    lab["org"].reference_enabled = False
    lab["org"].save()

    def judged():
        fresh = type(report).objects.get(pk=report.pk)
        return services.report_context(fresh)["sport_profile"]["abilities"][0]["indicators"][0]

    assert (judged()["kind"], judged()["standing"]) == ("norma", "nad")
    Norm.objects.filter(metric__code="cmj_height").delete()
    assert (judged()["kind"], judged()["standing"]) == ("pasmo", "nad")
    DemandIndicator.objects.filter(metric__code="cmj_height").update(target_low=None,
                                                                     target_high=None)
    indicator = judged()
    assert indicator["standing"] == "nelze" and indicator["kind"] == ""
    assert "chybí vlastní data, norma i cílové pásmo" in indicator["words"]


# --- směr tréninku jen ze schválených poznatků ---------------------------------------

def test_smer_treninku_jen_ze_schvalenych_poznatku(lab):  # noqa: F811
    _profile(lab)
    other = Sport.objects.create(organization=lab["org"], code="tenis", name="Tenis")
    _insight(lab, "max-sila", "Zařadit těžký silový trénink dolních končetin.")
    _insight(lab, "max-sila", "Obecně pomáhá postupné zvyšování zátěže.", sport=None,
             title="Obecná studie")
    _insight(lab, "max-sila", "Navržený, neschválený směr.", status=Insight.Status.PROPOSED)
    _insight(lab, "max-sila", "Směr pro tenisty.", sport=other)
    _insight(lab, "max-sila", "Ze zamítnutého článku.", article_status=Article.Status.REJECTED)
    _insight(lab, "vybusna-sila", "Plyometrie.")        # silná stránka – směr se nevypisuje
    report = _report(lab)
    profile = services.report_context(report)["sport_profile"]
    # poznatek pro sport první, obecný za ním; nic neschváleného ani z jiného sportu
    assert profile["parts"]["priority"][0] == (
        "Maximální síla: Zařadit těžký silový trénink dolních končetin; "
        "Obecně pomáhá postupné zvyšování zátěže.")
    text = sport_profile.parts_text(profile["parts"])
    for wrong in ("Navržený", "tenisty", "zamítnutého", "Plyometrie"):
        assert wrong not in text
    # zdroje poznatků (a odkud je cílové pásmo) vidí jen lékař
    assert profile["sources"] == []
    DemandIndicator.objects.filter(metric__code="grip_strength").update(
        target_source="Novák 2020, dohoda trenérů")
    stisk = next(r for r in services.report_context(report)["sport_profile"]["abilities"]
                 if r["ability"] == "Síla stisku")
    assert stisk["indicators"][0]["basis"] == ""
    assert "Novák 2020" not in services.render_html(report)
    html = services.render_html(report)
    assert "Zařadit těžký silový trénink" in html and "Novák J" not in html
    clinician = services.build_draft(report.session, user=lab["user"],
                                     audience=Audience.CLINICIAN)
    profile = services.report_context(clinician)["sport_profile"]
    assert profile["sources"] == ["Novák J (2022): Obecná studie",
                                  "Novák J (2022): Silový trénink"]
    html = services.render_html(clinician)
    assert "Podklady pro důležitost schopností a směr tréninku" in html
    assert "zdroj pásma: Novák 2020, dohoda trenérů" in html


def test_poznatek_co_ve_sportu_rozhoduje_doplni_proc(lab):  # noqa: F811
    _demand(lab, "max-sila", KEY, ["imtp_peak_force"])           # bez vlastního „proč“
    _insight(lab, "max-sila", "Silnější hráči vyhrávají více soubojů.",
             kind=Insight.Kind.DEMAND)
    report = _report(lab)
    profile = sport_profile.build(report.session)
    assert profile["abilities"][0]["why"] == "Silnější hráči vyhrávají více soubojů."
    assert profile["parts"]["rezervy"][0].endswith("Silnější hráči vyhrávají více soubojů.")


# --- zpráva: tisk, živá verze, zmrazení při vydání -----------------------------------

def test_cast_ve_zprave_v_zive_verzi_a_po_vydani_se_nemeni(lab):  # noqa: F811
    _profile(lab)
    _insight(lab, "max-sila", "Zařadit těžký silový trénink dolních končetin.")
    report = _report(lab)
    context = services.report_context(report)
    keys = [b["blok"] for b in context["blocks"]]
    assert keys.index("souhrn") < keys.index("naroky") < keys.index("vysledky")
    html = services.render_html(report)
    part = html.split("Co to znamená pro váš sport (Florbal)</h2>")[1].split("<h2>")[0]
    for heading in ("Silné stránky", "Kde je rezerva", "Priority na další období",
                    "Co ověřit příště"):
        assert heading in part
    assert "Maximální síla: Zařadit těžký silový trénink dolních končetin." in part
    assert "v tomto testování se neměřila" in part              # vytrvalost v tabulce
    live = web.render(report, context)
    assert "Co to znamená pro váš sport (Florbal)" in live
    assert "Schopnosti podle nároků sportu" in live and "zz-chip rezerva" in live
    # text To hlavní řekne jednou větou silné stránky a jednou rezervy
    assert "Silné stránky: výbušná síla nohou." in report.summary
    assert "Rezervy: maximální síla" in report.summary

    Consent.objects.create(subject=lab["subject"], scope=Consent.Scope.REPORT_HANDOVER,
                           granted_on=date(2026, 1, 1))
    services.release(report, user=lab["user"])
    frozen = report.snapshot["profil_sportu"]
    assert frozen["priorities"] == ["Maximální síla", "Síla stisku"]
    # strojově čitelná příloha nese totéž co zpráva
    import json

    attached = json.loads(report.data_json.read().decode())["profil_sportu"]
    assert attached["priority"] == ["Maximální síla", "Síla stisku"]
    assert attached["schopnosti"][0]["postaveni"] == "rezerva"
    assert attached["zaver"]["priority"][0].startswith("Maximální síla: Zařadit")
    assert attached["zaver_upravil_diagnostik"] is False
    # změna nároků ani poznatků vydanou zprávu nezmění
    SportDemand.objects.all().delete()
    Insight.objects.all().delete()
    report.refresh_from_db()
    assert services.report_context(report)["sport_profile"] == frozen
    assert "Zařadit těžký silový trénink dolních končetin." in report.rendered_html
    assert "Co to znamená pro váš sport (Florbal)" in report.rendered_web
    # nový koncept už profil nemá
    assert sport_profile.build(report.session) is None


def test_vypnuta_cast_neni_ve_zprave_ani_ve_faktech(lab):  # noqa: F811
    _profile(lab)
    report = _report(lab)
    assert "profil_sportu" in narrative.report_facts(report)[1]
    before = blocks.facts_signature(blocks.composition_of(report), blocks.report_kind(report))
    report.composition = [{**e, "zap": e["blok"] != "naroky",
                           "duvod": "klient je v rekonvalescenci" if e["blok"] == "naroky"
                           else e["duvod"]} for e in blocks.composition_of(report)]
    report.save()
    assert "Co to znamená pro" not in services.render_html(report)
    assert "profil_sportu" not in narrative.report_facts(report)[1]
    # souhrn psaný s profilem je po vypnutí části „ze starší skladby“
    assert before != blocks.facts_signature(blocks.composition_of(report),
                                            blocks.report_kind(report))
    assert blocks.hidden_with_reason(report)[0]["blok"] == "naroky"


# --- úprava závěru diagnostikem -------------------------------------------------------

def _post(client, report, **fields):
    data = formular(report, zaver="1")
    profile = services.report_context(report)["sport_profile"]
    for key, _ in sport_profile.PARTS:
        data[f"zaver_{key}"] = "\n".join(profile["parts"][key])
    data.update(fields)
    return client.post(reverse("report_detail", args=[report.pk]), data, follow=True)


def test_zaver_upravi_diagnostik_a_vrati_ho_k_datum(lab):  # noqa: F811
    _profile(lab)
    report = _report(lab)
    client = Client()
    client.force_login(lab["user"])
    page = client.get(reverse("report_detail", args=[report.pk])).content.decode()
    card = page.split("Závěr pro sport v podrobné zprávě")[1].split("</details>")[0]
    assert 'name="zaver_priority"' in card and "(upravený)" not in card
    assert "Maximální síla (rozhodující)" in card

    # uložení beze změny závěr neuloží – zůstává živý
    _post(client, report)
    report.refresh_from_db()
    assert report.conclusion == {}

    response = _post(client, report, zaver_priority="– Síla nohou: dvakrát týdně silový trénink\n\n"
                                                    "Stisk nechat být",
                     zaver_silne="")
    report.refresh_from_db()
    assert report.conclusion["priority"] == ["Síla nohou: dvakrát týdně silový trénink",
                                             "Stisk nechat být"]
    assert report.conclusion["silne"] == [] and report.conclusion["rezervy"]
    page = response.content.decode()
    card = page.split("Závěr pro sport v podrobné zprávě")[1].split("</details>")[0]
    assert card.startswith(" (upravený)") and "Sestavit znovu z výsledků" in card
    assert "Stisk nechat být" in card
    html = services.render_html(report)
    part = html.split("Co to znamená pro váš sport (Florbal)</h2>")[1].split("<h2>")[0]
    assert "Stisk nechat být" in part and "Silné stránky" not in part
    # upravený závěr se s daty nemění (nový nárok se do něj nepromítne), tabulka ano
    _demand(lab, "rychlost", KEY, ["sprint_10m"])
    profile = services.report_context(report)["sport_profile"]
    assert profile["edited"] and "Zrychlení a rychlost" not in sport_profile.parts_text(
        profile["parts"])
    assert "Zrychlení a rychlost" in sport_profile.parts_text(profile["computed"])

    # „Sestavit znovu z výsledků“ úpravu zahodí
    _post(client, report, zaver_znovu="1")
    report.refresh_from_db()
    assert report.conclusion == {}
    profile = services.report_context(report)["sport_profile"]
    assert not profile["edited"]
    assert "Zrychlení a rychlost (rozhodující): tentokrát bez měření" in sport_profile.parts_text(
        profile["parts"])


def test_nova_verze_prevezme_upraveny_zaver(lab):  # noqa: F811
    _profile(lab)
    report = _report(lab)
    services.save_edits(report, summary=report.summary, custom_note="",
                        conclusion={"silne": "", "rezervy": "Síla nohou je hlavní rezerva.",
                                    "priority": "Síla nohou", "priste": ""})
    services.release(report, user=lab["user"])
    newer = services.supersede(report, user=lab["user"])
    assert newer.conclusion == report.conclusion
    profile = services.report_context(newer)["sport_profile"]
    assert profile["edited"] and profile["parts"]["priority"] == ["Síla nohou"]
    # neupravený závěr se do nové verze nepřenáší – počítá se znovu
    other = services.build_draft(report.session, user=lab["user"], audience=Audience.COACH)
    services.release(other, user=lab["user"])
    assert services.supersede(other, user=lab["user"]).conclusion == {}


def test_cisla_v_upravenem_zaveru_se_hlasi(lab):  # noqa: F811
    _profile(lab)
    report = _report(lab)
    client = Client()
    client.force_login(lab["user"])
    page = _post(client, report, zaver_rezervy="Síla 1700 N je nízká; cílem je 2350 N.")
    warning = " ".join(str(m) for m in page.context["messages"])
    assert "čísla, která ve výsledcích nejsou: 2350." in warning and "1700" not in warning


def test_smazany_zaver_zustane_prazdny(lab):  # noqa: F811
    _profile(lab)
    report = _report(lab)
    client = Client()
    client.force_login(lab["user"])
    _post(client, report, zaver_silne="", zaver_rezervy="", zaver_priority="", zaver_priste="")
    report.refresh_from_db()
    assert report.conclusion == {"silne": [], "rezervy": [], "priority": [], "priste": []}
    html = services.render_html(report)
    part = html.split("Co to znamená pro váš sport (Florbal)</h2>")[1].split("<h2>")[0]
    assert "Kde je rezerva" not in part and "neukázala" not in part
    assert "Maximální síla" in part                     # přehled schopností zůstává


# --- podklady a pokyny pro jazykový model --------------------------------------------

def test_fakta_a_pokyny_pro_model(lab, model, settings):  # noqa: F811
    _profile(lab)
    _insight(lab, "max-sila", "Zařadit těžký silový trénink dolních končetin.")
    session = _two_days(lab)
    model.reply = "Síla nohou 1700 N je pod úrovní srovnávací skupiny."
    report = services.build_draft(session, user=lab["user"], audience=Audience.COACH)
    system, sent = (m["content"] for m in model.requests[0]["body"]["messages"][:2])
    # model dostal profil a smí z něj vykládat – jen z něj
    assert "profil_sportu" in system and "kde je rezerva" in system
    assert "Jak trénovat, do textu nepiš" in system          # směr má část Co s tím
    assert '"profil_sportu"' in sent and '"postaveni": "rezerva"' in sent
    assert "Zařadit těžký silový trénink dolních končetin." in sent
    assert '"priority": [' in sent and "Síla nohou je základ pro souboje" in sent
    _, data = narrative.report_facts(report)
    profile = data["profil_sportu"]
    assert profile["sport"] == "Florbal" and profile["priority"] == ["Maximální síla",
                                                                    "Síla stisku"]
    strength = profile["schopnosti"][0]
    assert strength["smer_treninku"] == ["Zařadit těžký silový trénink dolních končetin."]
    assert strength["ukazatele"][0]["hodnota"] == "1700 N"
    # silná stránka směr tréninku nedostává; neměřená schopnost říká, co chybí
    by_name = {s["schopnost"]: s for s in profile["schopnosti"]}
    assert "smer_treninku" not in by_name["Výbušná síla nohou"]
    assert by_name["Vytrvalost"]["nemerene_ukazatele"]
    # čísla sestaveného závěru projdou kontrolou čísel (mají oporu ve faktech)
    built = sport_profile.build(session)
    findings = list(session.findings.all())
    assert narrative.verify_numbers(sport_profile.parts_text(built["parts"]),
                                    findings, data) == []
    # doporučení: priorita z profilu, jen směr
    model.reply = "• Rozvíjet maximální sílu nohou."
    services.suggest_recommendations(report)
    system = model.requests[-1]["body"]["messages"][0]["content"]
    assert "profil_sportu" in system and "dávkování" in system


def test_bez_profilu_se_pokyny_modelu_nemeni(lab):  # noqa: F811
    session = _two_days(lab)
    plain = prompts.system_prompt(session)
    _profile(lab)
    with_profile = prompts.system_prompt(session)
    assert "profil_sportu" not in plain and "profil_sportu" in with_profile
    assert with_profile.startswith(plain[:200])
    data = facts_module.build(session, [], [])
    assert data["profil_sportu"]["schopnosti"]


def test_priority_sportu_jsou_v_nabidce_doporuceni(lab):  # noqa: F811
    """Krátká zpráva: priorita se směrem tréninku je předvybraná v „Co má dělat?“."""
    _profile(lab)
    _insight(lab, "max-sila", "Zařadit těžký silový trénink dolních končetin.")
    report = services.build_draft(_two_days(lab), user=lab["user"])
    client = Client()
    client.force_login(lab["user"])
    page = client.get(reverse("report_detail", args=[report.pk])).content.decode()
    offer = page.split('id="co-ma-delat"')[1].split('id="komu"')[0]
    rows = offer.split("data-rada")[1:]
    strength = next(r for r in rows if "Zařadit těžký silový trénink" in r)
    assert "checked" in strength and "podle nároků sportu" in strength
    # priorita bez schváleného směru se jen nabízí
    grip = next(r for r in rows if "Síla stisku" in r)
    assert "checked" not in grip
    html = services.render_html(report)
    assert html.index("Co s tím") < html.index("Zařadit těžký silový trénink dolních končetin.")
    assert "Schopnosti podle nároků sportu" not in html     # tabulka je jen v podrobné zprávě
    # odškrtnutá ve zprávě není
    client.post(reverse("report_detail", args=[report.pk]), formular(report, rada=[]))
    report.refresh_from_db()
    assert "Zařadit těžký silový" not in services.render_html(report)
