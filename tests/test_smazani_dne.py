"""
Testovací den nebo test založený omylem jde odstranit, dokud je prázdný. Naměřená data
se nemažou: den s hodnotou, dotazníkem nebo zprávou a test s hodnotami zůstávají.
"""

import pytest
from django.urls import reverse

from apps.core import access
from apps.core.models import AuditLog, Role
from apps.measurements import removal
from apps.measurements.models import ProtocolRun, TestSession
from apps.reports import services
from tests.test_koncept_a_doruceni import _day, _measure, _user, org  # noqa: F401


def test_prazdny_den_jde_smazat_a_zapise_se_do_auditu(org):  # noqa: F811
    lab, client = _user(org, Role.LAB, "laborant")
    d = _day(org)
    session = d["session"]
    page = client.get(reverse("session_detail", args=[session.pk])).content.decode()
    assert "Smazat testovací den" in page and reverse("session_delete", args=[session.pk]) in page
    # GET nic nesmaže
    assert client.get(reverse("session_delete", args=[session.pk])).status_code == 302
    assert TestSession.objects.filter(pk=session.pk).exists()

    response = client.post(reverse("session_delete", args=[session.pk]), follow=True)
    assert response.redirect_chain[-1][0] == reverse("subject_detail", args=[d["subject"].pk])
    assert "byl smazán" in response.content.decode()
    assert not TestSession.objects.filter(pk=session.pk).exists()
    assert not ProtocolRun.objects.filter(session_id=session.pk).exists()
    entry = AuditLog.objects.get(action=AuditLog.Action.DELETE, object_type="TestSession")
    assert entry.user == lab and entry.subject_code == "FTVS-0001"
    assert entry.object_id == str(session.pk) and entry.detail["testy"] == ["CMJ", "IMTP"]


def test_den_s_hodnotou_dotaznikem_nebo_zpravou_smazat_nejde(org):  # noqa: F811
    lab, client = _user(org, Role.LAB, "laborant")
    d = _day(org)
    session = d["session"]
    _measure(d["run_cmj"], d["cmj_m"], 30)
    assert removal.session_blockers(session) == ["má zapsané hodnoty"]
    page = client.get(reverse("session_detail", args=[session.pk])).content.decode()
    assert "Smazat testovací den" not in page
    response = client.post(reverse("session_delete", args=[session.pk]), follow=True)
    assert "Smazat jde jen prázdný testovací den" in response.content.decode()
    assert TestSession.objects.filter(pk=session.pk).exists()
    assert not AuditLog.objects.filter(action=AuditLog.Action.DELETE).exists()
    # zpráva ke dni (i koncept) den drží také
    services.build_draft(session, user=lab)
    assert "má zprávu" in removal.session_blockers(session)
    with pytest.raises(ValueError):
        removal.delete_session(session)


def test_den_a_test_s_rpe_nejsou_prazdne(org):  # noqa: F811
    """Vyplněné RPE je záznam o měření – den ani test s ním smazat nejde."""
    from apps.catalog.management.commands.seed_catalog import Command
    from apps.measurements import questionnaires

    Command().handle(only_missing=True)
    d = _day(org)
    rpe = questionnaires.questionnaire(questionnaires.RPE, org)
    questionnaires.save(d["session"], rpe, {rpe.questions.first(): 7}, run=d["run_imtp"],
                        source="operator")
    assert removal.session_blockers(d["session"]) == ["má vyplněný dotazník nebo RPE"]
    assert removal.run_blockers(d["run_imtp"]) == ["má zapsané RPE"]
    assert removal.run_blockers(d["run_cmj"]) == []


def test_prazdny_test_jde_z_dne_odebrat_test_s_hodnotami_ne(org):  # noqa: F811
    lab, client = _user(org, Role.LAB, "laborant")
    d = _day(org)
    _measure(d["run_cmj"], d["cmj_m"], 30)
    empty, measured = d["run_imtp"], d["run_cmj"]
    page = client.get(reverse("run_entry", args=[empty.pk])).content.decode()
    assert "Odebrat test z dne" in page
    assert "Odebrat test z dne" not in client.get(reverse("run_entry", args=[measured.pk])).content.decode()

    kept = client.post(reverse("run_delete", args=[measured.pk]), follow=True)
    assert "Odebrat jde jen test bez hodnot" in kept.content.decode()
    assert ProtocolRun.objects.filter(pk=measured.pk).exists()

    gone = client.post(reverse("run_delete", args=[empty.pk]), follow=True)
    assert gone.redirect_chain[-1][0] == reverse("session_detail", args=[d["session"].pk])
    assert "byl z testovacího dne odebrán" in gone.content.decode()
    assert not ProtocolRun.objects.filter(pk=empty.pk).exists()
    entry = AuditLog.objects.get(action=AuditLog.Action.DELETE, object_type="ProtocolRun")
    assert entry.detail["test"] == "IMTP" and entry.subject_code == "FTVS-0001"


def test_bez_opravneni_k_mereni_a_mimo_rozsah_nic(org):  # noqa: F811
    """Mazat smí jen účet, který smí měřit; cizí den „neexistuje“."""
    d = _day(org)
    session = d["session"]
    metodik, client = _user(org, Role.METHODOLOGIST, "metodik")
    profile = access.initial_for(metodik)
    access.apply_preset(profile, Role.METHODOLOGIST)
    profile.configured, profile.all_sports = True, True
    profile.save()
    access.forget(metodik)
    assert not access.can(metodik, "measure")
    page = client.get(reverse("session_detail", args=[session.pk])).content.decode()
    assert "Smazat testovací den" not in page
    assert client.post(reverse("session_delete", args=[session.pk])).status_code == 403
    assert client.post(reverse("run_delete", args=[d["run_imtp"].pk])).status_code == 403
    assert TestSession.objects.filter(pk=session.pk).exists()

    # laborant bez přiděleného sportu den nevidí – a nesmaže
    cizi, cizi_client = _user(org, Role.LAB, "bez-sportu")
    profile = access.initial_for(cizi)
    access.apply_preset(profile, Role.LAB)
    profile.configured, profile.all_sports = True, False
    profile.save()
    access.forget(cizi)
    assert cizi_client.post(reverse("session_delete", args=[session.pk])).status_code == 404
    assert TestSession.objects.filter(pk=session.pk).exists()
