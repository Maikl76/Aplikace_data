"""
Hrající paže a poměr svalů ve zprávě (ukázka na tenisu).

Studie udávají normy pro dominantní paži, přístroj měří levou a pravou. Silné svaly nesmí
přebít poměr mimo cílové pásmo, rozdíl stran, který se v daném sportu čeká, není problém,
a výsledek, o kterém zpráva mluví, v ní musí být vidět – i když ho test nemá jako klíčový.
"""

from django.test import Client

from apps.analytics.queries import session_asymmetries
from apps.analytics.services import find_norm
from apps.catalog.models import MetricDef, Norm, Protocol, SportDemand
from apps.measurements.models import Measurement, ProtocolRun, TestSession, Trial
from apps.reports import services
from apps.reports.models import Audience
from apps.rules import engine
from tests.test_naroky_sportu import _demand
from tests.test_zpravy_nove_bloky import DAY2, lab, zmer  # noqa: F401  (fixtura)
from tests.zpravy import Stranka


def _norma(code, **fields):
    return Norm.objects.create(metric=MetricDef.objects.get(code=code),
                               source_citation="Smyšlená norma 2026", **fields)


def test_norma_i_pravidlo_pro_dominantni_stranu(lab):  # noqa: F811
    Norm.objects.all().delete()
    norm, subject = _norma("grip_strength", side="D", mean=40, sd=5), lab["subject"]
    for hraje, druha in (("R", "L"), ("L", "R")):
        subject.dominant_side = hraje
        assert find_norm(norm.metric, subject, side=hraje) == norm
        assert find_norm(norm.metric, subject, side=druha) is None
        assert engine._matches_where({"side": hraje}, {"side": "D"}, subject)
        assert engine._matches_where({"side": druha}, {"side": "N"}, subject)
        assert not engine._matches_where({"side": druha}, {"side": "D"}, subject)
    subject.dominant_side = ""                       # nevíme, která to je – norma se nepoužije
    assert find_norm(norm.metric, subject, side="R") is None


def _rameno(data):
    """Pravačka, 16 let: vnitřní rotace vpravo nad normou, zevní za ní při 210 °/s zaostává."""
    subject = data["subject"]
    subject.dominant_side, subject.birth_year = "R", DAY2.year - 16
    subject.save()
    for speed, mean in ((210, 32.0), (300, 29.0)):
        _norma("shoulder_ir_torque", side="D", mode="con", speed=speed, mean=mean, sd=6.0,
               age_min=15, age_max=17, sex="F")
    _norma("serve_speed", mean=150, sd=8)
    _demand(data, "rameno", SportDemand.Importance.KEY, ["shoulder_ir_torque", "ir_er_ratio"],
            targets={"ir_er_ratio": (None, 1.5)})
    _demand(data, "specificky-vykon", SportDemand.Importance.IMPORTANT, ["serve_speed"])
    session = TestSession.objects.create(organization=data["org"], subject=subject, date=DAY2)
    run = ProtocolRun.objects.create(session=session,
                                     protocol=Protocol.objects.get(code="iso_shoulder"))
    trial = Trial.objects.create(protocol_run=run, number=1)
    for side, speed, torque, ratio in (("L", 210, 30.0, 1.43), ("R", 210, 38.0, 1.81),
                                       ("L", 300, 28.0, 1.40), ("R", 300, 35.0, 1.48)):
        for code, value in (("shoulder_ir_torque", torque), ("ir_er_ratio", ratio)):
            Measurement.objects.create(trial=trial, metric=MetricDef.objects.get(code=code),
                                       value=value, side=side, mode="con", speed=speed)
    zmer(subject, DAY2, "serve", "serve_speed", [140])
    return services.build_draft(session, user=data["user"], audience=Audience.ATHLETE)


def _karty(report) -> dict:
    block = next(b for b in services.report_context(report)["blocks"]
                 if b["blok"] == "vysledky_karty")
    return {k["code"]: k for ch in block["data"]["chapters"] for k in ch["items"]}


def test_pomer_mimo_pasmo_je_rezerva_a_je_videt(lab):  # noqa: F811
    report = _rameno(lab)
    profile = services.report_context(report)["sport_profile"]
    shoulder, serve = profile["abilities"]
    assert shoulder["standing"] == "rezerva"            # dvakrát „nad normou“ poměr nepřebije
    assert shoulder["indicators"][0]["metric"] == "ir_er_ratio"
    assert serve["ability"] == MetricDef.objects.get(code="serve_speed").name
    assert profile["parts"]["priste"][-1].endswith(": zopakovat měření a ověřit, zda se rezerva "
                                                   "zmenšuje.")
    # rozdíl stran se u hrající paže čeká (norma pro ni) a poměr hodnotí pásmo
    assert not any("stranový rozdíl" in t for t in profile["parts"]["rezervy"])
    assert "Rozdíl mezi stranami" not in report.summary

    cards = _karty(report)
    assert list(cards) == ["shoulder_ir_torque", "ir_er_ratio", "serve_speed"]
    assert cards["ir_er_ratio"]["label"] == "koncentricky · 210°/s"
    assert cards["ir_er_ratio"]["comparisons"] == ["Levá: v cílovém pásmu (do 1,50).",
                                                   "Pravá: nad cílovým pásmem (do 1,50)."]
    assert cards["shoulder_ir_torque"]["comparisons"] == [
        "Pravá: nad běžným rozmezím pro dívky 15–17 let, dominantní strana (28,0–36,0 Nm)."]


def test_slabsi_hrajici_paze_se_hlasi(lab):  # noqa: F811
    session, subject = _rameno(lab).session, lab["subject"]

    def nad_hranici():
        return {a["metric"].code for a in session_asymmetries(session) if a["exceeds_threshold"]}

    assert nad_hranici() == set()                       # vpravo víc a pravá je dominantní
    subject.dominant_side = "L"
    subject.save()
    session.refresh_from_db()
    assert nad_hranici() == {"shoulder_ir_torque"}


def test_vyrazena_karta_pomeru_se_nicim_nenahradi(lab):  # noqa: F811
    report = _rameno(lab)
    client = Client()
    client.force_login(lab["user"])
    Stranka(client, report).uprav("vyradit", druh="ukazatel", klic="ir_er_ratio|/con/210/")
    assert list(_karty(report)) == ["shoulder_ir_torque", "serve_speed"]
