"""
Neobvyklé číslo se nepočítá, dokud ho někdo nepotvrdí (apps/measurements/unusual.py).

Dřív se výskok 330 cm uložil jen označený a klient by četl „zlepšení o 297 cm, nové osobní
maximum“. Pravidlo platí pro import, ruční zadání i hodnoty, které už v aplikaci jsou, a ve
všech výsledcích, přehledech a zprávách stejně.
"""

import re
from datetime import timedelta
from pathlib import Path

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.analytics import baseline, body_map, queries, reliability
from apps.analytics.services import asymmetries_for_run
from apps.catalog.models import MetricDef, Protocol
from apps.core.models import Access, AuditLog, Organization, Role, User
from apps.measurements import completeness, unusual
from apps.measurements.forms import build_grid, field_name
from apps.measurements.models import Measurement, ProtocolRun, TestSession, Trial
from apps.reports import results, waiting
from apps.subjects.models import Sport, Subject

Q = Measurement.Quality
KOREN = Path(__file__).resolve().parent.parent


@pytest.fixture
def lab(db):
    call_command("seed_catalog", verbosity=0)
    org = Organization.objects.create(name="FTVS", short_name="ftvs")
    user = User.objects.create(username="laborant", organization=org, role=Role.LAB)
    hokej = Sport.objects.create(organization=org, name="Lední hokej", code="hokej")
    subject = Subject.objects.create(organization=org, code="FTVS-0001", sport=hokej, sex="M",
                                     birth_year=2005)
    client = Client()
    client.force_login(user)
    return {"org": org, "user": user, "sport": hokej, "subject": subject, "client": client}


def den(lab, *, dnu=0, subject=None, protocol="cmj"):
    session, _ = TestSession.objects.get_or_create(
        organization=lab["org"], subject=subject or lab["subject"],
        date=timezone.localdate() - timedelta(days=dnu))
    return session, ProtocolRun.objects.create(
        session=session, protocol=Protocol.objects.get(code=protocol, organization=None))


def hodnota(run, code, value, *, quality=Q.OK, side="B", trial=1):
    pokus, _ = Trial.objects.get_or_create(protocol_run=run, number=trial)
    return Measurement.objects.create(trial=pokus, value=value, quality=quality, side=side,
                                      metric=MetricDef.objects.get(code=code, organization=None))


def pole(run, code, trial):
    pm = run.protocol.protocol_metrics.get(metric__code=code)
    return field_name(pm, pm.qualifier_combinations()[0], trial)


# --- co se počítá --------------------------------------------------------------------

def test_pocita_se_jen_obvykle_nebo_potvrzene_cislo(lab):
    _, run = den(lab)
    for number, quality in enumerate(Q.values, start=1):
        hodnota(run, "cmj_height", 30 + number, quality=quality, trial=number)
    counted = set(Measurement.objects.counted().values_list("quality", flat=True))
    assert counted == {Q.OK, Q.CONFIRMED, Q.MANUAL}
    assert set(Measurement.objects.unusual().values_list("quality", flat=True)) == {
        Q.OUT_OF_RANGE, Q.SUSPECT}
    # neplatný pokus se nepočítá celý a na jeho čísla se nikdo neptá
    Trial.objects.update(is_valid=False)
    assert not Measurement.objects.counted().exists()
    assert not Measurement.objects.unusual().exists()


def test_nesmyslne_cislo_neni_v_zadnem_vysledku(lab):
    subject = lab["subject"]
    _, minule = den(lab, dnu=60)
    hodnota(minule, "cmj_height", 33.0)
    session, run = den(lab)
    spatne = hodnota(run, "cmj_height", 330.0, quality=Q.OUT_OF_RANGE)
    for side, value in (("L", 900), ("R", 9000)):
        hodnota(run, "cmj_peak_force", value, side=side,
                quality=Q.OUT_OF_RANGE if side == "R" else Q.OK)

    def vyskoky():
        metric = MetricDef.objects.get(code="cmj_height", organization=None)
        return {
            "vysledky": [r["value"] for b in results.protocol_results(session)
                         for r in b["rows"] if r["metric"].code == "cmj_height"],
            "pravidla": [e["value"] for k, e in queries.session_metric_values(session).items()
                         if k[0] == "cmj_height"],
            "minule": [e["value"] for k, e in queries.previous_session_values(
                TestSession(subject=subject, date=session.date + timedelta(days=1),
                            organization=lab["org"])).items() if k[0] == "cmj_height"],
            "rada": [value for s in queries.primary_metric_series(subject)
                     if s["metric"].code == "cmj_height" for _, value in s["points"]],
            "spolehlivost": [v for days in reliability._day_values(
                metric, [subject], session.date, session.date).values() for v in days.values()],
        }

    before = vyskoky()
    assert before["vysledky"] == before["pravidla"] == before["spolehlivost"] == []
    assert before["minule"] == [33.0] and before["rada"] == [33.0]
    assert asymmetries_for_run(run) == []          # pravá strana nesedí, není co porovnat
    assert body_map.located_series(subject) is not None

    spatne.quality = Q.CONFIRMED
    spatne.save()
    after = vyskoky()
    assert after["vysledky"] == after["pravidla"] == after["spolehlivost"] == [330.0]
    assert after["minule"] == [330.0] and after["rada"] == [33.0, 330.0]


def test_den_jen_s_nesedicimi_cisly_neni_zmereny(lab):
    session, run = den(lab)
    hodnota(run, "cmj_height", 330.0, quality=Q.OUT_OF_RANGE)
    assert baseline.measured_days(lab["subject"]) == []
    assert not waiting.sessions(lab["user"]).exists()       # na zprávu nečeká, není o čem
    Measurement.objects.update(quality=Q.CONFIRMED)
    assert baseline.measured_days(lab["subject"]) == [session.date]
    assert list(waiting.sessions(lab["user"])) == [session]


def test_vysledky_se_ctou_na_jednom_miste():
    """Kdo čte platné hodnoty mimo ``counted()``, vrátil by do výsledků neověřená čísla."""
    found = [f"{path.relative_to(KOREN)}:{number}"
             for path in sorted((KOREN / "apps").rglob("*.py"))
             if "migrations" not in path.parts and path.name != "models.py"
             for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
             if re.search(r"trial(s)?__is_valid", line)]
    # planning.py: opakuje testy, které se opravdu měřily – hodnoty nečte
    assert found == [f for f in found if f.startswith("apps/measurements/planning.py")], found


# --- ruční zadání -----------------------------------------------------------------------

def test_rucni_zadani_se_zepta_a_rozhodnuti_plati(lab):
    session, run = den(lab)
    url, client = reverse("run_entry", args=[run.pk]), lab["client"]
    post = {pole(run, "cmj_height", 1): "330", pole(run, "cmj_height", 2): "33"}
    html = client.post(url, post, HTTP_HX_REQUEST="true").content.decode()
    assert "Pokus 1 nesedí (obvykle 5 až 80 cm), proto se nepočítá." in html
    assert "Je to správně" in html
    assert "Jedno číslo nesedí, proto se nepočítá." in client.get(url).content.decode()
    assert queries.session_metric_values(session)[("cmj_height", "B", "", None, "")]["value"] == 33

    # potvrzení: počítá se, další uložení mřížky na tom nic nezmění
    row = next(r for r in build_grid(run) if r["metric"].code == "cmj_height")
    html = client.post(url, {**post, "potvrdit": row["decide"]},
                       HTTP_HX_REQUEST="true").content.decode()
    assert "Je to správně" not in html
    client.post(url, post)
    assert Measurement.objects.get(value=330).quality == Q.CONFIRMED
    assert Measurement.objects.get(value=33).quality == Q.OK
    entry = queries.session_metric_values(session)[("cmj_height", "B", "", None, "")]
    assert entry["value"] > 100
    assert AuditLog.objects.filter(detail__potvrzeno_neobvyklych=1).exists()

    # jiné číslo = nové rozhodnutí
    client.post(url, {**post, pole(run, "cmj_height", 1): "300"})
    assert Measurement.objects.get(value=300).quality == Q.OUT_OF_RANGE


def test_enter_v_mrizce_uklada_a_nepotvrzuje(lab):
    """První tlačítko formuláře spouští Enter v textovém poli (důvod, tep…)."""
    _, run = den(lab)
    hodnota(run, "cmj_height", 330.0, quality=Q.OUT_OF_RANGE)
    html = lab["client"].get(reverse("run_entry", args=[run.pk])).content.decode()
    form = html[html.index('id="mrizka"'):]
    first = re.search(r"<button type=\"submit\"[^>]*>", form).group(0)
    assert "potvrdit" not in first and form.index("potvrdit") > form.index(first)


def test_vyrazene_cislo_jde_zase_pocitat(lab):
    _, run = den(lab)
    hodnota(run, "cmj_height", 330.0, quality=Q.EXCLUDED)
    html = lab["client"].get(reverse("run_entry", args=[run.pk])).content.decode()
    assert "Pokus 1 se nepočítá." in html and ">Počítat</button>" in html
    row = next(r for r in build_grid(run) if r["metric"].code == "cmj_height")
    lab["client"].post(reverse("run_entry", args=[run.pk]),
                       {pole(run, "cmj_height", 1): "330", "potvrdit": row["decide"]})
    assert Measurement.objects.get().quality == Q.CONFIRMED


def test_stejna_slova_v_prohlizeci_jako_po_ulozeni():
    script = (KOREN / "static/js/zadavani.js").read_text(encoding="utf-8")
    assert '" nesedí (obvykle "' in script and "proto se" in script
    assert "Překlep, nebo chyba přístroje?" in script
    assert "(?<" not in script         # starší iPady tomu nerozumí a spadl by celý skript


# --- stránka Sedí hodnoty? ------------------------------------------------------------------

def test_rozhodnuti_na_strance_a_u_dne(lab):
    session, run = den(lab)
    spatne = hodnota(run, "cmj_height", 330.0, quality=Q.OUT_OF_RANGE)
    client = lab["client"]
    day = client.get(reverse("session_detail", args=[session.pk])).content.decode()
    assert "Sedí hodnoty?" in day and "330,0 cm" in day and "Obvykle bývá 5 až 80 cm" in day
    page = client.get(reverse("unusual_values")).content.decode()
    assert "FTVS-0001" in page and "Všechny jsou správně" not in page

    back = reverse("session_detail", args=[session.pk])
    response = client.post(reverse("unusual_values"),
                           {"hodnoty": str(spatne.pk), "rozhodnuti": "nepocitat", "zpet": back})
    assert response.url == back
    spatne.refresh_from_db()
    assert spatne.quality == Q.EXCLUDED and spatne.value == 330.0      # číslo se nemaže
    assert "Sedí hodnoty?" not in client.get(back).content.decode()
    assert "Žádné číslo nečeká" in client.get(reverse("unusual_values")).content.decode()
    client.post(reverse("unusual_values"), {"hodnoty": str(spatne.pk), "rozhodnuti": "spravne"})
    spatne.refresh_from_db()
    assert spatne.quality == Q.CONFIRMED
    assert AuditLog.objects.filter(subject_code="FTVS-0001",
                                   detail__neobvykla_cisla="nepočítají se").exists()


def test_cizi_adresa_navratu_se_nepouzije(lab):
    _, run = den(lab)
    spatne = hodnota(run, "cmj_height", 330.0, quality=Q.OUT_OF_RANGE)
    response = lab["client"].post(reverse("unusual_values"), {
        "hodnoty": str(spatne.pk), "rozhodnuti": "spravne", "zpet": "//cizi.example/"})
    assert response.url == reverse("unusual_values")


def test_hromadne_kdyz_nesedi_cely_ukazatel(lab):
    for number in range(4):
        subject = Subject.objects.create(organization=lab["org"], code=f"FTVS-01{number}",
                                         sport=lab["sport"])
        _, run = den(lab, subject=subject)
        hodnota(run, "body_mass", 71300 + number, quality=Q.OUT_OF_RANGE)
    page = lab["client"].get(reverse("unusual_values"))
    (group,) = page.context["groups"]
    assert group.bulk and "Všechny jsou správně (4)" in page.content.decode()
    lab["client"].post(reverse("unusual_values"), {"hodnoty": group.key, "rozhodnuti": "nepocitat"})
    assert set(Measurement.objects.values_list("quality", flat=True)) == {Q.EXCLUDED}


def test_rozhoduje_jen_kdo_smi_a_jen_o_svych_klientech(lab):
    _, run = den(lab)
    spatne = hodnota(run, "cmj_height", 330.0, quality=Q.OUT_OF_RANGE)
    tenis = Sport.objects.create(organization=lab["org"], name="Tenis", code="tenis")
    jiny = User.objects.create(username="jiny", organization=lab["org"], role=Role.LAB)
    access = Access.objects.create(user=jiny, all_sports=False, **{
        f.name: True for f in Access._meta.get_fields()
        if f.name in ("names", "measure", "subjects_edit", "reports_draft")})
    access.sports.add(tenis)
    vyzkumnik = User.objects.create(username="vyzkumnik", organization=lab["org"],
                                    role=Role.RESEARCHER)
    for user in (jiny, vyzkumnik):
        client = Client()
        client.force_login(user)
        assert "330" not in client.get(reverse("unusual_values")).content.decode() or \
            user is vyzkumnik
        client.post(reverse("unusual_values"),
                    {"hodnoty": str(spatne.pk), "rozhodnuti": "spravne"})
        spatne.refresh_from_db()
        assert spatne.quality == Q.OUT_OF_RANGE, user.username


def test_metodik_rozsiril_rozmezi(lab):
    _, run = den(lab)
    hodnota(run, "cmj_height", 82.0, quality=Q.OUT_OF_RANGE)
    hodnota(run, "cmj_height", 330.0, quality=Q.OUT_OF_RANGE, trial=2)
    MetricDef.objects.filter(code="cmj_height").update(plausible_max=95)
    page = lab["client"].get(reverse("unusual_values"))
    (group,) = page.context["groups"]
    assert [row.values for row in group.rows] == [["330,0 cm"]]
    assert Measurement.objects.get(value=82).quality == Q.OK


def test_rozmezi_doplnene_az_po_mereni_plati_i_pro_ulozena_cisla(lab):
    """Číslo uložené v době, kdy ukazatel rozmezí neměl, by jinak ve výsledcích zůstalo navždy."""
    MetricDef.objects.filter(code="cmj_height").update(plausible_min=None, plausible_max=None)
    session, run = den(lab)
    puvodni = hodnota(run, "cmj_height", 330.0)
    overene = hodnota(run, "cmj_height", 331.0, quality=Q.CONFIRMED, trial=2)
    rucne = hodnota(run, "cmj_height", 332.0, quality=Q.MANUAL, trial=3)
    dopocitane = hodnota(run, "dsi", 9.5, trial=4)
    assert unusual.refresh() == 0                       # bez rozmezí není podle čeho soudit
    MetricDef.objects.filter(code="cmj_height").update(plausible_min=5, plausible_max=80)
    call_command("seed_catalog", only_missing=True, verbosity=0)          # běží při aktualizaci
    kvalita = {m.pk: m.quality for m in Measurement.objects.all()}
    assert kvalita == {puvodni.pk: Q.OUT_OF_RANGE, overene.pk: Q.CONFIRMED, rucne.pk: Q.MANUAL,
                       dopocitane.pk: Q.OK}
    assert unusual.refresh() == 0                       # podruhé už není co měnit
    assert unusual.count(lab["user"]) == 1


def test_rozmezi_upravi_metodik_primo_u_testu(lab):
    """Rozmezí rozhoduje, co se počítá – jde změnit v aplikaci a hned platí i pro uložená čísla."""
    metodik = User.objects.create(username="metodik", organization=lab["org"],
                                  role=Role.ADMIN)
    web = Client()
    web.force_login(metodik)
    _, run = den(lab)
    hodnota(run, "cmj_height", 85.0, quality=Q.OUT_OF_RANGE)
    page = web.get(reverse("unusual_values"))
    (group,) = page.context["groups"]
    assert group.edit_url == reverse("test_edit", args=[run.protocol_id])
    assert "Upravit rozmezí" in page.content.decode()
    assert "Upravit rozmezí" not in lab["client"].get(reverse("unusual_values")).content.decode()

    def uloz(**zmeny):
        page = web.get(group.edit_url)
        data = {"name": run.protocol.name, "family": run.protocol.family, "trials": 3,
                "active": "on", "radek": []}
        for r in page.context["rows"]:
            k = f"m{r['key']}_"
            data["radek"].append(r["key"])
            data.update({k + "metric": r["metric"], k + "sides": r["sides"], k + "region": r["region"],
                         k + "od": r["od"], k + "do": r["do"]})
            if r["primary"]:
                data[k + "primary"] = "on"
            if r["metric"] == str(MetricDef.objects.get(code="cmj_height").pk):
                data.update({k + pole: value for pole, value in zmeny.items()})
        return web.post(group.edit_url, data, follow=True)

    puvodni = {m.pk: (m.plausible_min, m.plausible_max) for m in MetricDef.objects.all()}
    assert "Obvyklé rozmezí se změnilo" not in uloz().content.decode()
    assert {m.pk: (m.plausible_min, m.plausible_max) for m in MetricDef.objects.all()} == puvodni
    assert "první číslo musí být menší" in uloz(od="90").content.decode()
    text = uloz(do="95,5").content.decode()
    assert "Podle něj se změnilo 1 uložené číslo" in text
    vyska = MetricDef.objects.get(code="cmj_height")
    assert (vyska.plausible_min, vyska.plausible_max) == (5, 95.5)
    assert Measurement.objects.get().quality == Q.OK


def test_nocni_udrzba_srovna_cisla_s_rozmezim(lab, tmp_path, monkeypatch, settings):
    from apps.core import backup, maintenance

    monkeypatch.setattr(backup, "default_root", lambda: tmp_path / "zalohy")
    _, run = den(lab)
    hodnota(run, "cmj_height", 330.0)
    out = maintenance.daily(lab["org"], force=True)
    assert out.log["neobvykla_cisla"] == 1 and Measurement.objects.get().quality == Q.OUT_OF_RANGE


def test_rozhodnuti_o_vic_nez_tisici_cislech(lab):
    """Starší SQLite dovolí v jednom dotazu jen 999 hodnot – export v jiných jednotkách jich má víc."""
    _, run = den(lab)
    metric = MetricDef.objects.get(code="cmj_height", organization=None)
    trials = Trial.objects.bulk_create(
        [Trial(protocol_run=run, number=n) for n in range(1, 1202)])
    Measurement.objects.bulk_create([Measurement(trial=t, metric=metric, side="B", value=3400,
                                                 quality=Q.OUT_OF_RANGE) for t in trials])
    (group,) = unusual.pending(lab["user"])
    lab["client"].post(reverse("unusual_values"), {"hodnoty": group.key,
                                                   "rozhodnuti": "spravne"})
    assert Measurement.objects.filter(quality=Q.CONFIRMED).count() == 1201


# --- vyplněnost a zprávy -----------------------------------------------------------------------

def test_vyplnenost_rekne_ze_cislo_nesedi(lab):
    session, run = den(lab)
    hodnota(run, "cmj_height", 330.0, quality=Q.OUT_OF_RANGE)
    (annotated,) = completeness.annotate([run])
    assert annotated.stav == completeness.PARTIAL and annotated.nesedi == 1
    assert "Výška výskoku (CMJ) (číslo nesedí, čeká na ověření)" in annotated.chybi_text
    assert "1 číslo nesedí" in waiting.missing_text([annotated])
    Measurement.objects.update(quality=Q.EXCLUDED)
    (annotated,) = completeness.annotate([run])
    assert annotated.nesedi == 0 and annotated.stav == completeness.EMPTY


def test_rozmezi_a_cisla_cesky():
    metric = MetricDef(unit="cm", plausible_min=5, plausible_max=80)
    assert unusual.span_text(metric) == "5 až 80 cm"
    assert unusual.span_text(MetricDef(unit="-", plausible_min=0.5)) == "od 0,5"
    assert unusual.span_text(MetricDef(unit="N", plausible_max=12000)) == "do 12\u00a0000 N"
    assert unusual.number(1780.0, 0) == "1\u00a0780" and unusual.number(34.27, 1) == "34,3"
