"""
Týmová zpráva pro trenéra: skupina (baterie testů) × trenér × období, jen
klienti, kteří s trenérem sdílejí. Zmrazená data s kódy, jména až při
zobrazení podle čtenáře; portál trenéra (živá verze, tisková podoba), konec
sdílení zprávu zavře; skladatel, šablony, vydání, stažení a smazání konceptu.
"""

from datetime import date

from django.test import Client
from django.urls import reverse

from apps.core import access
from apps.core.models import AuditLog, Role, User
from apps.measurements.models import Measurement
from apps.reports import blocks, team
from apps.reports.models import ReportTemplate, TeamReport
from apps.subjects.models import Sharing, Subject, SubjectIdentity
from tests.test_obdobi_a_doporuceni import _measure, _user, _world, org  # noqa: F401
from tests.zpravy import Stranka, neklikaci_texty

JAN, MAR = date(2026, 1, 10), date(2026, 3, 10)


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _athlete(org, sport, code, first, last):  # noqa: F811
    subject = Subject.objects.create(organization=org, code=code, sport=sport, sex="F")
    identity = SubjectIdentity.objects.create(subject=subject)
    identity.set_names(first, last)
    identity.save()
    return subject


def _setup(org):  # noqa: F811
    lab, lab_client = _user(org, Role.LAB, "laborant")
    sport, protocol, metric, first = _world(org)
    first.delete()
    people = {
        "A": _athlete(org, sport, "FTVS-0101", "Anna", "Rychlá"),
        "B": _athlete(org, sport, "FTVS-0102", "Bára", "Pomalá"),
        "C": _athlete(org, sport, "FTVS-0103", "Cecílie", "Stálá"),
        "D": _athlete(org, sport, "FTVS-0104", "Dana", "Chybí"),
        "E": _athlete(org, sport, "FTVS-0105", "Ema", "Nesdílí"),
    }
    values = {"A": (30.0, 33.0), "B": (30.0, 28.0), "C": (30.0, 30.5), "D": (31.0, None),
              "E": (30.0, 35.0)}
    for key, (jan, mar) in values.items():
        _measure(org, people[key], protocol, metric, JAN, jan)
        if mar is not None:
            _measure(org, people[key], protocol, metric, MAR, mar)
    coach = User.objects.create(username="trener", organization=org, role=Role.COACH,
                                first_name="Tomáš", last_name="Trenér", email="t@example.cz")
    for key in "ABCD":
        Sharing.objects.create(subject=people[key], coach=coach, status=Sharing.Status.ACTIVE)
    battery = sport.batteries.get()
    return {"lab": lab, "client": lab_client, "sport": sport, "metric": metric, "coach": coach,
            "people": people, "battery": battery, "protocol": protocol}


def _create(d, client=None):
    return (client or d["client"]).post(reverse("team_report_create"), {
        "baterie": d["battery"].pk, "trener": d["coach"].pk, "od": "2026-02-01",
        "do": "2026-03-31"})


def test_koncept_jen_se_sdilejicimi_sportovci_a_spravna_cisla(org):  # noqa: F811
    d = _setup(org)
    page = d["client"].get(reverse("team") + f"?baterie={d['battery'].pk}").content.decode()
    assert "Týmová zpráva pro trenéra" in page and "Tomáš Trenér – sdílí 4" in page
    response = _create(d)
    report = TeamReport.objects.get()
    assert response["Location"] == reverse("team_report_detail", args=[report.pk])
    assert report.report_number.startswith("TZ-") and report.coach == d["coach"]
    assert sorted(s.code for s in report.subjects.all()) == [
        "FTVS-0101", "FTVS-0102", "FTVS-0103", "FTVS-0104"]
    data = team.current_data(report)
    assert data["sportovcu"] == 4 and data["mereno"] == 3
    assert data["zmeny"] == [{"nazev": "Výška výskoku", "lepsi": 1, "horsi": 1, "posun": 0,
                              "n": 3}]
    headings = [i["nadpis"] for i in data["hlavni"]]
    assert headings == ["Zlepšení: Výška výskoku", "Zhoršení: Výška výskoku",
                        "V období neměřeno"]
    assert data["pozor"] == [{"pk": d["people"]["B"].pk, "kod": "FTVS-0102",
                              "zhorseni": ["Výška výskoku −2,0 cm"]}]
    assert [p["kod"] for p in data["chybi"]] == ["FTVS-0104"]
    assert ("výsledky s trenérem sdílí 4 klienti, měření v období má 3 z nich"
            in report.summary)
    assert "• Výška výskoku: zlepšení 1 z 3, zhoršení 1 z 3" in report.summary
    # laborant vidí jména (má oprávnění), sportovkyně, která nesdílí, ve zprávě není
    html = team.render_html(report, viewer=d["lab"])
    assert "Anna Rychlá" in html and "Bára Pomalá" in html
    assert "FTVS-0105" not in html and "Ema" not in html
    assert "Přehled týmu</h2>" in html and "Rozložení týmu</h2>" in html
    assert "Na koho se zaměřit</h2>" in html and "↓ −2,0" in html
    # metodik bez oprávnění ke jménům vidí jen kódy
    methodologist = User.objects.create(username="metodik", organization=org,
                                        role=Role.METHODOLOGIST)
    html = team.render_html(report, viewer=methodologist)
    assert "FTVS-0101" in html and "Anna" not in html
    assert AuditLog.objects.filter(object_type="TeamReport", action=AuditLog.Action.CREATE)\
        .exists()
    # v seznamu Zprávy i v Týmovém přehledu
    assert report.report_number in d["client"].get(reverse("report_list")).content.decode()
    assert report.report_number in d["client"].get(
        reverse("team") + f"?baterie={d['battery'].pk}").content.decode()


def test_vydani_zmrazi_data_a_portal_trenera(org):  # noqa: F811
    d = _setup(org)
    _create(d)
    report = TeamReport.objects.get()
    access.grant(d["lab"], reports_release=True)
    d["client"].post(reverse("team_report_release", args=[report.pk]))
    report.refresh_from_db()
    assert report.is_released and report.snapshot["mereno"] == 3
    frozen = team.render_html(report, viewer=d["coach"])
    # pozdější oprava hodnoty vydanou zprávu nezmění
    Measurement.objects.filter(trial__protocol_run__session__subject=d["people"]["A"],
                               trial__protocol_run__session__date=MAR).update(value=40.0)
    assert team.render_html(report, viewer=d["coach"]).split("Zpracováno")[0] == \
        frozen.split("Zpracováno")[0]

    coach = _client(d["coach"])
    home = coach.get(reverse("coach_home")).content.decode()
    assert "Týmové zprávy" in home and report.report_number in home
    page = coach.get(reverse("coach_team_report", args=[report.pk])).content.decode()
    assert "data-ziva-zprava" in page and "Anna Rychlá" in page and "Ema" not in page
    printed = coach.get(reverse("coach_team_report", args=[report.pk]) + "?tisk=1")
    assert "<!DOCTYPE html>" in printed.content.decode()
    assert "← Zpět na zprávu" in printed.content.decode()
    report.refresh_from_db()
    assert report.opened_at is not None
    # jiný trenér zprávu neotevře
    other = User.objects.create(username="jiny", organization=org, role=Role.COACH)
    assert _client(other).get(reverse("coach_team_report", args=[report.pk])).status_code == 404
    # konec sdílení jednoho klienta = trenér zprávu už neotevře ani neuvidí v seznamu
    Sharing.objects.filter(subject=d["people"]["A"]).update(status=Sharing.Status.REVOKED)
    assert coach.get(reverse("coach_team_report", args=[report.pk])).status_code == 404
    assert report.report_number not in coach.get(reverse("coach_home")).content.decode()


def test_vydat_a_stahnout_jen_s_opravnenim(org):  # noqa: F811
    d = _setup(org)
    _create(d)
    report = TeamReport.objects.get()
    # laborant bez oprávnění vydávat zprávy
    assert d["client"].post(reverse("team_report_release", args=[report.pk])).status_code == 403
    report.refresh_from_db()
    assert report.is_editable
    access.grant(d["lab"], reports_release=True)
    d["client"].post(reverse("team_report_release", args=[report.pk]))
    page = d["client"].post(reverse("team_report_withdraw", args=[report.pk]), {"duvod": ""},
                            follow=True).content.decode()
    assert "Napište, proč" in page
    d["client"].post(reverse("team_report_withdraw", args=[report.pk]),
                     {"duvod": "Omylem jinému trenérovi."})
    report.refresh_from_db()
    assert report.is_withdrawn and report.withdrawn_reason == "Omylem jinému trenérovi."
    assert _client(d["coach"]).get(reverse("coach_team_report",
                                           args=[report.pk])).status_code == 404
    # výzkumník bez oprávnění koncept nezaloží
    researcher, researcher_client = _user(org, Role.RESEARCHER, "vyzkumnik")
    assert _create(d, researcher_client).status_code == 403


def test_smazani_konceptu_a_cislovani(org):  # noqa: F811
    d = _setup(org)
    _create(d)
    first = TeamReport.objects.get()
    number = first.report_number
    d["client"].post(reverse("team_report_detail", args=[first.pk]), {"akce": "smazat"})
    assert not TeamReport.objects.exists()
    _create(d)
    again = TeamReport.objects.get()
    assert again.report_number != number          # číslo smazaného konceptu se nepoužije


def test_skladatel_a_sablona_tymove_zpravy(org):  # noqa: F811
    d = _setup(org)
    admin = User.objects.create(username="spravce", organization=org, role=Role.ADMIN)
    admin_client = _client(admin)
    page = admin_client.get(reverse("report_templates")).content.decode()
    assert "Týmová zpráva pro trenéra" in page
    url = reverse("report_template_edit", args=[blocks.TEAM, "trener", d["sport"].pk])
    assert "Stručně" in admin_client.get(url).content.decode()
    assert admin_client.get(reverse("report_template_edit",
                                    args=[blocks.TEAM, "sportovec", "vse"])).status_code == 404
    admin_client.post(url, {"akce": "predvolba:strucne"})
    assert ReportTemplate.objects.filter(kind=blocks.TEAM, audience="trener").exists()
    preview = admin_client.get(reverse("report_template_preview",
                                       args=[blocks.TEAM, "trener", d["sport"].pk]))
    assert preview.status_code == 200 and "UKÁZKA" in preview.content.decode()

    _create(d)
    report = TeamReport.objects.get()
    assert report.composition_source == "podoba Florbal – pro trenéra"
    assert "tym_rozlozeni" not in [e["blok"] for e in report.composition]
    # rozložení týmu se přidá přímo ve zprávě, za přehled týmu
    page = Stranka(d["client"], report)
    page.uprav("pridat", blok="tym_rozlozeni", za=page.cast("Přehled týmu"))
    assert [n for _, n in page.casti()][2:4] == ["Přehled týmu", "Rozložení týmu"]
    assert d["client"].get(reverse("team_report_compose", args=[report.pk])).url == reverse(
        "team_report_detail", args=[report.pk])
    assert "Rozložení týmu</h2>" in team.render_html(report, viewer=d["lab"])
    live = d["client"].get(reverse("team_report_preview", args=[report.pk]) + "?zive=1")
    assert "data-ziva-zprava" in live.content.decode()


def test_tymova_zprava_jen_v_rozsahu_sportu_uctu(org):  # noqa: F811
    from apps.subjects.models import Sport

    d = _setup(org)
    _create(d)
    report = TeamReport.objects.get()
    other_sport = Sport.objects.create(organization=org, name="Hokej", code="hokej")
    scoped, scoped_client = _user(org, Role.LAB, "laborant_hokej")
    record = access.grant(scoped, all_sports=False)
    record.sports.set([other_sport])
    access.forget(scoped)
    assert scoped_client.get(reverse("team_report_detail", args=[report.pk])).status_code == 404
    assert scoped_client.get(reverse("team_report_preview", args=[report.pk])).status_code == 404


def test_uprava_v_tymove_zprave_uklada_kody_a_ukazuje_jmena(org):  # noqa: F811
    """Přepsaná věta se jménem: v databázi a v auditu kód, jméno jen tomu, kdo ho smí vidět."""
    d = _setup(org)
    _create(d)
    report = TeamReport.objects.get()
    page = Stranka(d["client"], report)
    assert neklikaci_texty(page.zprava()) == [] == neklikaci_texty(page.zprava(tisk=True))
    veta = page.jednotka("Dana Chybí", druh="veta")
    page.uprav("prepsat", druh="veta", klic=veta["klic"], puvodni=veta["puvodni"],
               text="Dana Chybí přijde v dubnu, Anna Rychlá v květnu.")
    (item,) = report.adjustments["veta"].values()
    assert item["text"] == "[[FTVS-0104]] přijde v dubnu, [[FTVS-0101]] v květnu."
    assert "Dana" not in str(report.adjustments) and "Dana" not in str(report.edit_steps)
    log = AuditLog.objects.filter(object_type="TeamReport", detail__akce="přepsáno").latest("pk")
    assert "Dana" not in str(log.detail) and "FTVS-0104" in log.detail["nove"]
    assert "Dana Chybí přijde v dubnu, Anna Rychlá v květnu." in page.zprava(upravy=False)
    # kdo jména nevidí, má ve stejné zprávě kódy – a číslo z kódu se nehlásí jako cizí
    methodologist = User.objects.create(username="metodik", organization=org,
                                        role=Role.METHODOLOGIST)
    html = team.render_html(report, viewer=methodologist)
    assert "FTVS-0104 přijde v dubnu, FTVS-0101 v květnu." in html and "Dana" not in html
    assert "ve výsledcích není" not in page.uprav("stav")["upozorneni"]
    # úprava, seznam změn i krok zpět fungují stejně jako u zprávy klienta
    assert "Co je ve zprávě upravené (1)" in page.uprav("stav")["zmeny"]
    page.uprav("zpet")
    assert report.adjustments == {} and "přijde v dubnu" not in page.zprava(upravy=False)
    # jméno a čísla v tabulce vedou na kartu klienta
    okenko = d["client"].get(page.adresa, {"okno": "cislo", "klic": "klient",
                                           "beh": d["people"]["A"].pk}).content.decode()
    assert reverse("subject_detail", args=[d["people"]["A"].pk]) in okenko
    # upravená zpráva se vydá a trenér v ní vidí jména svých klientů
    page.prepis("Dana Chybí", "Dana Chybí přijde v dubnu.", druh="veta")
    team.release(report, user=d["lab"])
    assert "Dana Chybí přijde v dubnu." in team.render_html(report, viewer=d["coach"])
    assert "Dana Chybí přijde v dubnu." in team.render_web(report, viewer=d["coach"])


def test_vzkaz_trenerovi_je_ve_zprave_i_v_portalu(org):  # noqa: F811
    """Co má tým dělat? – napíše se vlevo nebo klikem a trenér to po vydání čte, se jmény."""
    d = _setup(org)
    _create(d)
    report = TeamReport.objects.get()
    # koncept z doby, kdy část ještě nebyla
    report.composition = [e for e in report.composition if e["blok"] != "tym_vzkaz"]
    report.save()
    page = Stranka(d["client"], report)
    assert "Co má tým dělat" not in page.zprava(upravy=False)            # bez vzkazu není
    stav = page.uprav("formular", pole="custom_note",
                      custom_note="Anna Rychlá ať přidá sílu.\nOstatní beze změny.")
    assert stav["custom_note"].startswith("Anna Rychlá ať")              # vlevo jméno
    assert report.custom_note.startswith("[[FTVS-0101]] ať")             # uložený jen kód
    for tisk in (False, True):
        html = page.zprava(tisk=tisk, upravy=False)
        assert "Co má tým dělat" in html and "Anna Rychlá ať přidá sílu." in html, tisk
        assert "[[" not in html.split("<body")[1].split("<script")[0]
    vlevo = d["client"].get(reverse("team_report_detail", args=[report.pk])).content.decode()
    assert "Anna Rychlá ať přidá sílu." in vlevo and "[[FTVS" not in vlevo

    page.prepis("Ostatní beze změny.", "Dana Chybí přijde v dubnu.", druh="vzkaz")
    assert report.custom_note == "[[FTVS-0104]] přijde v dubnu."
    assert neklikaci_texty(page.zprava()) == []
    page.uprav("zpet")
    assert report.custom_note.startswith("[[FTVS-0101]] ať")

    team.release(report, user=d["lab"])
    adresa = reverse("coach_team_report", args=[report.pk])
    portal = _client(d["coach"]).get(adresa).content.decode()
    assert "Co má tým dělat" in portal and "Anna Rychlá ať přidá sílu." in portal


def test_jmeno_v_prepsanem_souhrnu_a_vlastni_casti(org):  # noqa: F811
    d = _setup(org)
    _create(d)
    report = TeamReport.objects.get()
    page = Stranka(d["client"], report)
    puvodni = report.summary_generated
    page.prepis(page.jednotka("", druh="hlavni")["text"][:20], "Dana Chybí a Anna Rychlá se zlepšily.",
                druh="hlavni")
    assert report.summary == "[[FTVS-0104]] a [[FTVS-0101]] se zlepšily." and report.summary_edited
    page.uprav("pridat", blok="text", za=page.cast("Souhrn"),
               **{"v-nadpis": "Poznámka", "v-text": "Bára Pomalá má [[1, 2]] opakování."})
    page.uprav("cast", klic=page.cast("Souhrn"), nadpis="Jak je na tom Anna Rychlá")
    cast = next(e for e in report.composition if e["blok"] == "text")
    assert cast["volby"]["text"] == "[[FTVS-0102]] má [[1, 2]] opakování."
    assert "Rychlá" not in str(report.composition) and "Pomalá" not in str(report.composition)
    okenko = d["client"].get(page.adresa, {"okno": "cast", "klic": cast["id"]}).content.decode()
    assert "Bára Pomalá má [[1, 2]] opakování." in okenko
    for tisk in (False, True):
        html = page.zprava(upravy=False, tisk=tisk)
        assert "Dana Chybí a Anna Rychlá se zlepšily." in html
        assert "Jak je na tom Anna Rychlá" in html
        assert "Bára Pomalá má [[1, 2]] opakování" in html               # není to kód klienta
    # beze změny znění není upravené, i když jsou v něm kódy
    report.summary_generated = "Zlepšila se FTVS-0101."
    report.save()
    page.uprav("formular", pole="summary", summary="Zlepšila se Anna Rychlá.")
    assert not report.summary_edited and puvodni != report.summary


def test_vydana_zprava_z_drivejska_se_vzkazem_nezmeni(org):  # noqa: F811
    """Vydaná se nemění: vzkaz, který v ní při vydání nebyl vidět, dodatečně nepřibude."""
    d = _setup(org)
    _create(d)
    report = TeamReport.objects.get()
    report.custom_note = "Přidat sílu."
    report.save()
    team.release(report, user=d["lab"])
    assert "Přidat sílu." in team.render_html(report, viewer=d["coach"])
    TeamReport.objects.filter(pk=report.pk).update(
        composition=[e for e in report.composition if e["blok"] != "tym_vzkaz"])
    report = TeamReport.objects.get()
    assert "Přidat sílu." not in team.render_html(report, viewer=d["coach"])
