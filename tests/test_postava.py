"""
Postava klienta: postava (pohled zezadu) s vrstvami z měření.

- podklad podle pohlaví: ilustrace muže nebo ženy (WebP na stránkách, ve zprávě
  a v PDF vložený JPG), neuvedené pohlaví → neutrální kresba z tvarů;
- na postavu patří jen ukazatele s místem na těle (oblast u metriky nebo segment
  složení těla); celkové ukazatele (výška výskoku, VO2max) ne;
- vrstvy: změny proti minulému měření (MDC), rozdíl stran (práh jako ve zprávě),
  složení těla po segmentech, co se kde měřilo; dominantní strana se převede;
- omezení zátěže s oblastí vidí jen laboratoř s přístupem k vyšetřením – trenér
  ani zpráva ne;
- zpráva ukazuje postavu k datu měření (pozdější hodnoty ne);
- oblast jde nastavit u vyšetření a v průvodci testem; stávajícím metrikám ji
  doplní migrace.
"""

import importlib
import re
from datetime import date
from pathlib import Path

from django.conf import settings
from django.urls import reverse

from apps.analytics import body_map
from apps.catalog.models import MetricDef, Protocol
from apps.core.models import Role, User
from apps.external.models import ExternalExam
from apps.measurements.models import Measurement, ProtocolRun, TestSession, Trial
from apps.reports import body_svg
from apps.reports import services as report_services
from apps.reports.models import Audience
from apps.subjects import accounts
from tests.test_pristupy import _client, _user, lab  # noqa: F401  (fixtura)
from tests.test_tym import zmer
from tests.zpravy import podrobna

D1, D2 = date(2026, 3, 1), date(2026, 9, 1)


def _segment(subject, day, code, side, segment, value):
    session, _ = TestSession.objects.get_or_create(organization=subject.organization,
                                                   subject=subject, date=day)
    run, _ = ProtocolRun.objects.get_or_create(session=session,
                                               protocol=Protocol.objects.get(code="bodycomp"))
    trial, _ = Trial.objects.get_or_create(protocol_run=run, number=1)
    Measurement.objects.create(trial=trial, metric=MetricDef.objects.get(code=code), side=side,
                               segment=segment, value=value)


def _flora(lab):  # noqa: F811
    """Stisk po stranách dvakrát, IMTP a složení těla podruhé, výskok (celkový) a box lift."""
    flora = lab["FTVS-0001"]
    MetricDef.objects.filter(code="grip_strength").update(mdc=2.0)
    MetricDef.objects.filter(code="imtp_peak_force").update(mdc=150)
    zmer(flora, D1, "grip_strength", [40.0], protocol="grip", side="L")
    zmer(flora, D1, "grip_strength", [42.0], protocol="grip", side="R")
    zmer(flora, D2, "grip_strength", [45.0], protocol="grip", side="L")      # +5 > MDC
    zmer(flora, D2, "grip_strength", [38.0], protocol="grip", side="R")      # −4 > MDC
    zmer(flora, D2, "imtp_peak_force", [1000.0], protocol="imtp", side="L")
    zmer(flora, D2, "imtp_peak_force", [1250.0], protocol="imtp", side="R")  # levá o 20 % slabší
    zmer(flora, D2, "cmj_height", [33.0, 33.0])                              # celkový ukazatel
    _segment(flora, D2, "segment_lean_mass", "L", "paze", 3.2)
    _segment(flora, D2, "segment_lean_mass", "R", "paze", 3.4)
    _segment(flora, D2, "segment_lean_mass", "", "trup", 24.5)
    zmer(flora, D2, "boxlift_knee_flex_lift", [95.0], protocol="box_lift")
    return flora


def test_mista_na_postave_a_strany():
    assert body_map.place_keys("noha", "D", "R") == ["noha-R"]
    assert body_map.place_keys("noha", "N", "R") == ["noha-L"]
    assert body_map.place_keys("noha", "D", "") == ["noha-L", "noha-R"]   # nevíme, která
    assert body_map.place_keys("koleno", "B") == ["koleno-L", "koleno-R"]
    assert body_map.place_keys("zada", "L") == ["zada"]
    assert body_map.place_label("noha-L") == "dolní končetina (celá) – levá"


def test_oblast_metriky_a_segmentu(lab):  # noqa: F811
    grip = MetricDef.objects.get(code="grip_strength")
    assert grip.body_region == "predlokti" == body_map.region_of(grip)
    assert body_map.region_of(MetricDef.objects.get(code="vo2max")) == ""
    segment = MetricDef.objects.get(code="segment_mass")
    assert body_map.region_of(segment, "paze") == "paze"
    assert body_map.region_of(segment, "Stehno") == "stehno"     # vlastní segment jako oblast
    assert body_map.region_of(segment, "krk a lopatka") == ""


def test_vrstvy_postavy_z_mereni(lab):  # noqa: F811
    flora = _flora(lab)
    data = body_map.build(flora)
    layers = {layer["code"]: layer for layer in data["layers"]}
    assert list(layers) == ["zmeny", "strany", "slozeni", "mereno"]     # bez výchozího a omezení
    # změny proti minule posouzené proti MDC; popisek jen u podstatné změny
    zmeny = layers["zmeny"]
    assert zmeny["states"]["predlokti-L"]["kind"] == "better"
    assert zmeny["states"]["predlokti-L"]["label"] == "↑ zlepšení"
    assert zmeny["states"]["predlokti-R"]["label"] == "↓ zhoršení"
    assert zmeny["summary"] == "1 zlepšení, 1 zhoršení (z 2 ukazatelů)"
    # celkový ukazatel na postavě není (v žádné vrstvě)
    assert all("Výška výskoku" not in row["what"] for layer in data["layers"]
               for row in layer["rows"])
    # strany: stejný výpočet a práh jako tabulka asymetrií ve zprávě (10 %)
    strany = layers["strany"]["states"]
    assert (strany["noha-L"]["kind"], strany["noha-L"]["label"]) == ("warn", "slabší o 20 %")
    assert strany["noha-R"]["kind"] == "pair" and not strany["noha-R"]["label"]
    assert strany["predlokti-R"]["label"] == "slabší o 16 %"        # 38 proti 45
    assert (strany["paze-L"]["kind"], strany["paze-L"]["label"]) == ("pair", "rozdíl 6 %")
    # složení těla po segmentech; trup bez strany
    slozeni = layers["slozeni"]["states"]
    assert slozeni["paze-L"]["label"] == "3,20 kg" and slozeni["trup"]["label"] == "24,50 kg"
    # co se měřilo: box lift (oboustranně) na obou kolenech, datum jen u staršího místa
    mereno = layers["mereno"]["states"]
    assert mereno["koleno-L"]["kind"] == mereno["koleno-R"]["kind"] == "recent"
    assert not mereno["koleno-L"]["label"]
    assert ("recent", "měřeno v posledním měření (1. 9. 2026)") in layers["mereno"]["legend"]


def test_postava_k_datu_mereni_bez_pozdejsich_hodnot(lab):  # noqa: F811
    flora = _flora(lab)
    data = body_map.build(flora, session_date=D1)
    layers = {layer["code"]: layer for layer in data["layers"]}
    assert "zmeny" not in layers and "slozeni" not in layers      # D1 je první měření
    assert layers["strany"]["states"]["predlokti-L"]["label"] == "rozdíl 5 %"    # 40 proti 42
    assert "noha-L" not in layers["strany"]["states"]             # IMTP až později


def test_svg_postavy_a_popisky(lab):  # noqa: F811
    flora = _flora(lab)
    layer = next(layer for layer in body_map.build(flora)["layers"] if layer["code"] == "strany")
    svg = str(body_svg.body_svg(layer))
    assert svg.startswith("<svg") and 'role="img"' in svg and "pohled zezadu" in svg
    assert 'class="pm pm-warn"' in svg and 'data-oblast="noha-L"' in svg
    assert "slabší o 20 %" in svg and "<title>" in svg
    # popisky ve sloupci se nepřekrývají
    labels = [{"anchor": (0, y)} for y in (90, 92, 95, 100, 400, 405, 410)]
    body_svg._layout(labels)
    ys = [item["y"] for item in labels]
    assert all(b - a >= body_svg.LABEL_H + body_svg.LABEL_GAP for a, b in zip(ys, ys[1:], strict=False))
    assert max(ys) <= body_svg.HEIGHT - 34


def _jpeg_size(data: bytes) -> tuple[int, int]:
    """Šířka a výška JPEG ze záhlaví SOF (bez Pillow)."""
    i = 2
    while i + 9 < len(data):
        marker, length = data[i + 1], int.from_bytes(data[i + 2:i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2):
            return (int.from_bytes(data[i + 7:i + 9], "big"),
                    int.from_bytes(data[i + 5:i + 7], "big"))
        i += 2 + length
    raise AssertionError("není JPEG")


def _webp_size(data: bytes) -> tuple[int, int]:
    """Šířka a výška WebP z hlavičky (VP8X s průhledností, nebo bezeztrátový VP8L)."""
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if data[12:16] == b"VP8X":
        return (int.from_bytes(data[24:27], "little") + 1,
                int.from_bytes(data[27:30], "little") + 1)
    if data[12:16] == b"VP8L":
        bits = int.from_bytes(data[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    raise AssertionError(f"neočekávaný WebP: {data[12:16]!r}")


def test_podklady_postavy_v_repozitari():
    """Obrázky postav sedí na rozměry, ke kterým jsou nakalibrované značky."""
    folder = Path(settings.BASE_DIR) / "static" / "img" / "postava"
    for fig in body_svg.FIGURES.values():
        jpg = (folder / f"{fig['file']}.jpg").read_bytes()
        webp = (folder / f"{fig['file']}.webp").read_bytes()
        assert _jpeg_size(jpg) == _webp_size(webp) == (fig["width"], 1000)
        assert len(jpg) < 80_000 and len(webp) < 80_000        # zpráva zůstane lehká
        assert set(fig["anchors"]) >= set(fig["parts"]) - {"nadlokti"}


def test_postava_z_obrazku_podle_pohlavi(lab):  # noqa: F811
    flora = _flora(lab)                                         # žena
    layers = {layer["code"]: layer for layer in body_svg.figure(flora)["layers"]}
    svg = str(layers["strany"]["svg"])
    assert 'data-postava="zena-zezadu"' in svg
    assert '<image href="/static/img/postava/zena-zezadu.webp"' in svg
    assert 'class="pmo pmo-warn"' in svg and 'data-oblast="noha-L"' in svg
    assert "slabší o 20 %" in svg and "pohled zezadu" in svg
    assert 'data-oblast="hlava"' not in svg                     # místo bez dat se nekreslí
    # pravá strana je zrcadlo levé podle osy obrázku
    kolena = {"title": "Kolena", "states": {
        "koleno-L": {"kind": "warn", "label": "", "title": "levé"},
        "koleno-R": {"kind": "better", "label": "", "title": "pravé"}}}
    svg = str(body_svg.body_svg(kolena, figure=body_svg.FIGURES["F"], href="podklad.webp"))
    cx = {side: float(re.search(rf'data-oblast="koleno-{side}"><title>[^<]*</title>'
                                r'<ellipse cx="([\d.]+)"', svg).group(1)) for side in "LR"}
    assert cx["L"] < body_svg.IMG_WIDTH / 2 < cx["R"]
    assert abs(cx["L"] + cx["R"] - body_svg.IMG_WIDTH) < 0.3

    flora.sex = "M"
    svg = str(body_svg.figure(flora)["layers"][1]["svg"])
    assert 'data-postava="muz-zezadu"' in svg and "muz-zezadu.webp" in svg
    flora.sex = "X"                                             # neuvedeno → neutrální kresba
    assert body_svg.figure_for(flora) is None
    svg = str(body_svg.figure(flora)["layers"][1]["svg"])
    assert 'data-postava="kresba"' in svg and "<image" not in svg
    assert 'class="pm pm-warn"' in svg and 'data-oblast="hlava"' in svg


def test_zprava_ma_podklad_postavy_vlozeny(lab):  # noqa: F811
    """Zpráva (i PDF bez přístupu na server) nese obrázek postavy přímo v sobě."""
    flora = _flora(lab)
    session = TestSession.objects.get(subject=flora, date=D2)
    report = podrobna(report_services.build_draft(session, user=lab["admin"],
                                                  audience=Audience.COACH))
    html = report_services.render_html(report)
    assert html.count('data-postava="zena-zezadu"') == 3        # změny, strany, složení
    assert html.count("data:image/jpeg;base64,/9j/") == 3
    assert "zena-zezadu.webp" not in html and "/static/img/postava" not in html


def test_omezeni_jen_v_laboratori_trener_a_zprava_postavu_bez_nej(lab):  # noqa: F811
    flora = _flora(lab)
    ExternalExam.objects.create(subject=flora, exam_type="medical", date=D2,
                                load_restriction="partial", body_region="koleno",
                                body_side="L", note="kontrola za 4 týdny")
    data = body_map.build(flora, restriction=True)
    assert data["layers"][0]["code"] == "omezeni"
    assert list(data["layers"][0]["states"]) == ["koleno-L"]

    url = reverse("subject_detail", args=[flora.pk])
    page = _client(lab["admin"]).get(url).content.decode()
    assert 'id="postava"' in page and 'data-vrstva="omezeni"' in page
    assert 'class="pmo pmo-restriction"' in page                # značka na postavě z obrázku
    bez = _user(lab["org"], Role.LAB, "bez_vysetreni", configured=True, exams=False)
    page = _client(bez).get(url).content.decode()
    assert 'data-vrstva="zmeny"' in page and 'data-vrstva="omezeni"' not in page
    assert "pm-restriction" not in page and "pmo-restriction" not in page

    coach = User.objects.create(username="trener", organization=lab["org"], role=Role.COACH)
    accounts.start_sharing(flora, coach, by=lab["admin"])
    page = _client(coach).get(reverse("coach_subject", args=[flora.pk])).content.decode()
    assert 'id="postava"' in page and 'data-vrstva="strany"' in page
    assert 'data-vrstva="omezeni"' not in page and "pm-restriction" not in page
    assert "pmo-restriction" not in page

    session = TestSession.objects.get(subject=flora, date=D2)
    report = podrobna(report_services.build_draft(session, user=lab["admin"],
                                                  audience=Audience.COACH))
    html = report_services.render_html(report)
    assert "4. Postava a stranové rozdíly" in html
    assert html.count('class="postava-zprava"') == 3          # změny, strany, složení
    assert "pm-restriction" not in html and "pmo-restriction" not in html
    assert "slabší o 20 %" in html


def test_vysetreni_s_oblasti_omezeni(lab):  # noqa: F811
    flora = lab["FTVS-0001"]
    client = _client(lab["admin"])
    url = reverse("exam_new", args=[flora.pk])
    base = {"exam_type": "medical", "date": "2026-11-20", "provider": "AKESO",
            "load_restriction": "partial", "restriction_valid_until": "", "note": ""}
    page = client.get(url).content.decode()
    assert 'name="body_region"' in page and 'name="body_side"' in page
    client.post(url, {**base, "body_region": "koleno", "body_side": "L"})
    exam = ExternalExam.objects.get(subject=flora)
    assert (exam.body_region, exam.body_side, exam.place) == ("koleno", "L", "koleno – levá")
    # u zad strana není; bez strany u končetiny = obě strany; bez omezení žádná oblast
    client.post(reverse("exam_edit", args=[flora.pk, exam.pk]),
                {**base, "body_region": "zada", "body_side": "L"})
    exam.refresh_from_db()
    assert (exam.body_region, exam.body_side, exam.place) == ("zada", "", "záda a páteř")
    client.post(reverse("exam_edit", args=[flora.pk, exam.pk]),
                {**base, "body_region": "rameno", "body_side": ""})
    exam.refresh_from_db()
    assert exam.place == "rameno – obě strany"
    client.post(reverse("exam_edit", args=[flora.pk, exam.pk]),
                {**base, "load_restriction": "none", "body_region": "koleno", "body_side": "L"})
    exam.refresh_from_db()
    assert (exam.body_region, exam.body_side) == ("", "")


def test_oblast_v_pruvodci_testem(lab):  # noqa: F811
    client = _client(lab["admin"])
    grip = MetricDef.objects.get(code="grip_strength")
    page = client.get("/sporty/testy/novy/").content.decode()
    assert '"region": "predlokti"' in page                     # nabídka zná oblast metriky
    response = client.post("/sporty/testy/novy/", {
        "name": "Dlaň a prsty", "family": "dynamometry", "trials": "3", "active": "on",
        "radek": ["0", "1"],
        "m0_metric": str(grip.pk), "m0_sides": ["L", "R"], "m0_region": "paze",
        "m1_metric": "nova", "m1_new_name": "Síla štipce", "m1_new_unit": "kg",
        "m1_new_dir": "higher", "m1_new_rule": "nejlepsi", "m1_new_decimals": "1",
        "m1_sides": ["L", "R"], "m1_region": "predlokti", "m1_primary": "on"})
    assert response.status_code == 302
    grip.refresh_from_db()
    assert grip.body_region == "paze"                           # oblast patří metrice
    assert MetricDef.objects.get(name="Síla štipce").body_region == "predlokti"
    # formulář bez pole oblasti (starší stránka) oblast nemění
    protocol = Protocol.objects.get(name="Dlaň a prsty")
    client.post(f"/sporty/testy/{protocol.pk}/", {
        "name": "Dlaň a prsty", "family": "dynamometry", "trials": "3", "active": "on",
        "radek": ["0"], "m0_metric": str(grip.pk), "m0_sides": ["L", "R"]})
    grip.refresh_from_db()
    assert grip.body_region == "paze"


def test_migrace_doplni_oblasti_stavajicim_metrikam(lab):  # noqa: F811
    from django.apps import apps

    MetricDef.objects.update(body_region="")
    MetricDef.objects.filter(code="vo2max").update(body_region="")
    migration = importlib.import_module("apps.catalog.migrations.0017_oblast_tela")
    migration.oblasti(apps, None)
    regions = dict(MetricDef.objects.values_list("code", "body_region"))
    assert regions["grip_strength"] == "predlokti" and regions["imtp_peak_force"] == "noha"
    assert regions["boxlift_spine_flex_lift"] == "zada" and regions["vo2max"] == ""
    assert regions["segment_mass"] == ""                       # rozhoduje segment
    assert {code for code, region in regions.items() if region} == set(migration.REGIONS) & set(
        regions)
