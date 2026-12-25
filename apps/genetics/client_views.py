"""
Klienti genetiky: seznam a tři kroky – souhlas, výsledek z laboratoře, zpráva (clients.py).

Každý krok má jedno tlačítko a po něm se otevře další:

1. **Souhlas** – laboratoř zapíše podepsaný papír, nebo ho klient dal sám v portálu;
2. **Výsledek** – u každého genu se klikne na to, co laboratoř napsala (notation.py), a jedním
   zaškrtnutím se potvrdí, že výsledek patří klientovi. Oprava je nový opis, starý přestane platit;
3. **Zpráva** – jediná otázka na hlavní cíl, vedle je hned ukázka, a zpráva se vydá.

Údaje o genetickém vyšetření vidí jen účet s přístupem ke genetice a jen v laboratoři.
"""

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from apps.core import access, entrance
from apps.core.audit import record
from apps.core.models import AuditLog
from apps.measurements import questionnaires
from apps.reports.models import Audience, Report
from apps.subjects.models import Consent, Sex, Subject

from . import answers, clients, crypto, notation, seed, services
from . import report as genetics_report
from .clients import CONSENT, REPORT, RESULT, STEPS
from .models import GeneticSample, Genotype
from .views import _denied

DENIED = ("Genetická data klientů vidí jen účet s přístupem ke genetice (nastavuje správce "
          "v Nastavení → Kolegové).")
MISSING = "-"                 # „není na výsledku“


@login_required
def home(request):
    """Genetika z menu: klienti pro toho, kdo je vidí, jinak geny."""
    if services.may_view_genotypes(request.user) and not entrance.is_outer():
        return redirect("genetics_clients")
    return redirect("genetics_genes")


@login_required
def client_list(request):
    user = request.user
    if not services.may_view_genotypes(user):
        return _denied(request, DENIED)
    if request.method == "POST":
        subject = get_object_or_404(Subject.objects.for_user(user), pk=request.POST.get("klient") or 0)
        clients.add(user, subject)
        record(request, AuditLog.Action.CREATE, subject, subject_code=subject.code,
               genetika="klient")
        return redirect(clients.url(subject))
    rows = clients.clients(user)
    speaking = [g for g in answers.genes(user) if g.variant.is_active and g.in_report]
    return render(request, "genetics/clients.html", {
        "clients": rows, "first": next((c for c in rows if c.waiting), None),
        "candidates": clients.candidates(user), "silent": not speaking,
        "key_missing": not crypto.configured(),
    })


# --- jeden klient ---------------------------------------------------------------------------------

class SampleForm(forms.Form):
    """Nepovinné údaje o vzorku (sbalené pod výsledky)."""

    external_reference = forms.CharField(label="Číslo vzorku", max_length=120, required=False)
    sampled_on = forms.DateField(label="Datum odběru", required=False,
                                 widget=forms.DateInput(attrs={"type": "date"}))
    reported_on = forms.DateField(label="Datum výsledku", required=False,
                                  widget=forms.DateInput(attrs={"type": "date"}))
    note = forms.CharField(label="Poznámka", max_length=255, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "input mt-1")


def _subject(request, pk):
    return get_object_or_404(Subject.objects.for_user(request.user).select_related("sport"), pk=pk)


def words(subject) -> dict:
    """Oslovení klienta podle pohlaví v jeho kartě (jinak obecně)."""
    if subject.sex == Sex.FEMALE:
        return {"kdo": "klientka", "komu": "této klientce", "ji": "ji", "jeji": "její"}
    return {"kdo": "klient", "komu": "tomuto klientovi", "ji": "ho", "jeji": "jeho"}


@login_required
def client_page(request, pk):
    user = request.user
    if not services.may_view_genotypes(user):
        return _denied(request, DENIED)
    subject = _subject(request, pk)
    client = clients.for_subject(user, subject)
    step = request.GET.get("krok") or client.step
    step = step if step in dict(STEPS) else client.step
    if request.method == "POST":
        if request.POST.get("nahled"):
            return _preview(request, client)
        done = _act(request, client, step)
        if done is not None:
            return done
        client = clients.for_subject(user, subject)
    else:
        record(request, AuditLog.Action.VIEW, subject, subject_code=subject.code, genetika=True)
    if step != CONSENT and client.consent is None:
        step = CONSENT                        # bez souhlasu se dál nejde
    if step == REPORT and client.usable is None:
        step = RESULT
    done = client.done
    context = {
        "client": client, "subject": subject, "state": services.consent_state(subject),
        "krok": step, "slova": words(subject), "key_missing": not crypto.configured(),
        "steps": [{"n": n, "key": key, "title": title, "done": done[key], "current": key == step,
                   "url": clients.url(subject, key) if _reachable(client, key) else ""}
                  for n, (key, title) in enumerate(STEPS, start=1)],
    }
    context.update({CONSENT: _consent_context, RESULT: _result_context,
                    REPORT: _report_context}[step](request, client))
    return render(request, "genetics/client.html", context)


def _reachable(client, key: str) -> bool:
    return (key == CONSENT or (key == RESULT and client.consent is not None)
            or (key == REPORT and client.consent is not None and client.usable is not None))


def _consent_context(request, client) -> dict:
    subject = client.subject
    return {"removable": not (client.samples or client.reports or client.consent or client.revoked),
            "by_client": bool(client.consent and "uděleno v účtu" in client.consent.note),
            "edit_url": subject.pk}


# --- 2. výsledek ------------------------------------------------------------------------------------

def _entries(client, items, post=None) -> list[dict]:
    """Geny k opsání: co laboratoř píše a co je vybrané (z dřívějšího opisu, nebo po chybě)."""
    known = {}
    source = client.usable or client.received
    if source is not None:
        known = {g.variant_id: g for g in source.genotypes.all()}
    out = []
    for item in items:
        name = f"g_{item.variant_id}"
        options = notation.writes(item)
        previous = known.get(item.variant_id)
        chosen = ""
        if post is not None:
            chosen = post.get(name, "")
        elif previous is not None:
            chosen = (next((lab for lab, g in options if g == previous.value), "")
                      if previous.quality == Genotype.Quality.OK else MISSING)
        out.append({"item": item, "variant": item.variant, "name": name, "chosen": chosen,
                    "options": [lab for lab, _ in options],
                    "new": source is not None and previous is None})
    return out


def _result_context(request, client) -> dict:
    post = request.POST if request.method == "POST" and request.POST.get("akce") == "vysledek" else None
    sample = client.usable or client.received
    editing = bool(post or request.GET.get("oprava") or sample is None)
    # opisuje se vždy do panelu, se kterým laboratoř pracuje teď (jeho zápis je potvrzený)
    current = notation.panel_of(request.user)
    panel = current if editing else sample.panel
    items = notation.items(panel)
    ready = [i for i in items if i.confirmed_at is not None]
    entries = _entries(client, ready, post)
    initial = {}
    if sample is not None:
        initial = {"external_reference": sample.external_reference, "note": sample.note,
                   "sampled_on": sample.sampled_on, "reported_on": sample.reported_on}
    return {
        "panel": panel, "sample": sample, "editing": editing, "entries": entries,
        "rows": _rows(sample) if sample is not None else [],
        "missing_genes": [e["variant"].topic for e in entries if e["new"]] if sample else [],
        "unconfirmed": [i for i in items if i.confirmed_at is None],
        "old_panel": panel is not None and panel != current,
        "may_confirm_lab": _may_confirm_lab(request.user),
        "form": SampleForm(post) if post is not None else SampleForm(initial=initial),
        "belongs": bool(post and post.get("patri")),
    }


def _may_confirm_lab(user) -> bool:
    from .lab_views import may_confirm

    return may_confirm(user)


def _rows(sample) -> list[dict]:
    """Zapsaný výsledek k přečtení: téma, co stálo na papíře a čemu to v kartě odpovídá."""
    out = []
    for genotype in sample.genotypes.select_related("variant").order_by("variant__order", "pk"):
        if not genotype.variant.is_active:
            continue
        try:
            value, raw = genotype.value, genotype.raw
        except Exception:                     # jiný nebo chybějící klíč
            value, raw = "", "nejde přečíst"
        out.append({"variant": genotype.variant, "raw": raw, "value": value,
                    "label": genotype.variant.genotype_label(value) if value else "",
                    "same": raw.upper() == value.upper(), "ok": genotype.quality == "ok",
                    "quality": genotype.get_quality_display()})
    return out


def _save_result(request, client):
    """Uloží opsaný výsledek; None = něco chybí (vyplněné hodnoty zůstanou)."""
    user, post = request.user, request.POST
    panel = notation.panel_of(user)
    items = [i for i in notation.items(panel) if i.confirmed_at is not None]
    if not items:
        messages.error(request, "Nejdřív je potřeba potvrdit, jak laboratoř výsledky píše.")
        return None
    chosen, left = {}, []
    for item in items:
        value = post.get(f"g_{item.variant_id}", "")
        options = [lab for lab, _ in notation.writes(item)]
        if value == MISSING:
            chosen[item.variant_id] = ""
        elif value in options:
            chosen[item.variant_id] = value
        else:
            left.append(item.variant.topic)
    if left:
        messages.error(request, "Vyberte výsledek ještě u: " + ", ".join(left)
                       + ". Když na výsledku gen není, zvolte „není na výsledku“.")
        return None
    if not any(chosen.values()):
        messages.error(request, "Na výsledku musí být aspoň jeden gen.")
        return None
    if not post.get("patri"):
        messages.error(request, "Potvrďte, že výsledek patří "
                       + words(client.subject)["komu"] + ".")
        return None
    form = SampleForm(post)
    if not form.is_valid():
        messages.error(request, "Zkontrolujte data u vzorku.")
        return None
    sample = services.record_sample(client.subject, panel, by=user, data=form.cleaned_data,
                                    genotypes=chosen, verified=True,
                                    replaces=client.usable or client.received)
    record(request, AuditLog.Action.CREATE, sample, subject_code=client.subject.code,
           panel=str(panel), overeno=True)
    messages.success(request, "Výsledek je uložený.")
    return redirect(clients.url(client.subject, REPORT))


# --- 3. zpráva --------------------------------------------------------------------------------------

def _content(client, goal: str | None = None) -> dict:
    response = questionnaires.latest(client.subject, seed.QUESTIONNAIRE_CODE)
    return genetics_report.compose(client.usable, response, audience=Audience.ATHLETE,
                                   goal_code=goal)


def _goal(client) -> str:
    """Cíl k předvybrání: naposledy zapsaný, jinak z vyplněného dotazníku."""
    if client.marker is not None and client.marker.goal:
        return client.marker.goal
    response = questionnaires.latest(client.subject, seed.QUESTIONNAIRE_CODE)
    answer = response.answers_by_code().get("cil") if response is not None else None
    return answer.choices[0] if answer is not None and answer.is_answered and answer.choices else ""


def _report_context(request, client) -> dict:
    subject, released = client.subject, client.released
    again = released is None or bool(request.GET.get("znovu"))
    if again:
        try:
            content = _content(client, _goal(client) or None)
        except genetics_report.GeneticsReportError as exc:
            messages.error(request, str(exc))
            content = None
    else:                        # vydaná zpráva: to, co klient opravdu dostal, ne dnešní texty
        content = (released.snapshot.get("genetika")
                   if genetics_report.is_brief(released) else None)
    doctor = (Report.objects.filter(subject=subject, kind=Report.Kind.GENETICS,
                                    audience=Audience.CLINICIAN)
              .exclude(status__in=(Report.Status.SUPERSEDED, Report.Status.WITHDRAWN))
              .order_by("-created_at").first())
    return {
        "content": content, "goals": clients.goal_options(), "goal": _goal(client),
        "released": released, "draft": client.draft, "doctor": doctor,
        "may_release": access.can(request.user, "reports_release"),
        "again": again, "note": "" if again else released.custom_note,
        "long_report": not again and not genetics_report.is_brief(released),
        "old_result": bool(released and client.usable
                           and released.genetic_sample_id != client.usable.pk),
        "handover": Consent.has(subject, Consent.Scope.REPORT_HANDOVER),
        "response": questionnaires.latest(subject, seed.QUESTIONNAIRE_CODE),
        "empty": content is not None and not content["oblasti"],
    }


def _preview(request, client):
    """Ukázka zprávy s cílem, který ještě není uložený."""
    code = request.POST.get("cil", "")
    code = code if code in dict(clients.goal_options()) else ""
    content = _content(client, code) if client.usable is not None else None
    return render(request, "genetics/_client_preview.html", {"content": content})


def _release(request, client, *, only_draft: bool):
    """Uloží cíl a vydá zprávu; bez práva vydávat (nebo „Upravit před vydáním“) jen koncept."""
    from apps.reports import notify
    from apps.reports import services as report_services

    user, subject = request.user, client.subject
    if client.released is not None and request.POST.get("znovu") != str(client.released.pk):
        # dvojí kliknutí nebo znovu odeslaná stránka nesmí vydat druhou zprávu
        messages.info(request, "Zpráva už je vydaná.")
        return redirect(clients.url(subject, REPORT))
    try:
        clients.set_goal(subject, request.POST.get("cil", ""), by=user)
        draft = client.draft or genetics_report.build_draft(
            client.usable, user=user, audience=Audience.ATHLETE, supersedes=client.released)
        may = access.can(user, "reports_release")
        if only_draft:
            return redirect("report_detail", pk=draft.pk)
        if not may:
            messages.info(request, "Zpráva je připravená. Vydá ji kolega, který smí zprávy "
                                   "vydávat – uvidí ji v Genetice i ve Zprávách.")
            return redirect(clients.url(subject, REPORT))
        report_services.release(draft, user=user)
    except (ValueError, genetics_report.GeneticsReportError, report_services.ReportError) as exc:
        messages.error(request, str(exc))
        return None
    record(request, AuditLog.Action.RELEASE, draft, subject_code=subject.code)
    sent = notify.notify_released(draft, base_url=request.build_absolute_uri("/"))
    messages.success(request, "Zpráva je vydaná. "
                     + ("Upozornění odešlo e-mailem." if sent else notify.notice(draft)))
    return redirect(clients.url(subject, REPORT))


# --- tlačítka ---------------------------------------------------------------------------------------

def _act(request, client, step: str):
    """Akce kroku; None = zůstat na stránce s vyplněnými hodnotami (chyba)."""
    subject, action, user = client.subject, request.POST.get("akce", ""), request.user
    if action == "souhlas":
        try:
            services.grant_consent(subject, by=user, note="podepsaný souhlas převzala laboratoř")
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect(clients.url(subject, CONSENT))
        record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code,
               genetika="souhlas_udelit")
        messages.success(request, "Souhlas je zapsaný.")
        return redirect(clients.url(subject, RESULT))
    if action == "odvolat":
        services.revoke_consent(subject, by=user)
        record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code,
               genetika="souhlas_odvolat")
        messages.info(request, "Souhlas je odvolaný a výsledky jsou smazané.")
        return redirect(clients.url(subject, CONSENT))
    if action == "odebrat":
        if clients.remove(subject):
            record(request, AuditLog.Action.UPDATE, subject, subject_code=subject.code,
                   genetika="odebrat")
            messages.info(request, f"{client.name}: odebráno ze seznamu.")
            return redirect("genetics_clients")
        messages.error(request, "Klient už má v genetice záznam, ze seznamu odebrat nejde.")
        return redirect(clients.url(subject))
    if client.consent is None:
        messages.error(request, "Klient nemá platný souhlas s genetickým vyšetřením.")
        return redirect(clients.url(subject, CONSENT))
    if action == "vysledek":
        return _save_result(request, client)
    if action in ("potvrdit", "nepatri"):
        sample = get_object_or_404(subject.genetic_samples, pk=request.POST.get("vzorek") or 0,
                                   status=GeneticSample.Status.RECEIVED)
        if action == "potvrdit":
            services.verify_sample(sample, by=user)
            messages.success(request, "Potvrzeno, výsledek patří klientovi.")
        else:
            services.invalidate_sample(sample, reason="výsledek nepatří klientovi")
            messages.info(request, "Výsledek se nepoužije.")
        record(request, AuditLog.Action.UPDATE, sample, subject_code=subject.code, genetika=action)
        return redirect(clients.url(subject))
    if action in ("vydat", "koncept") and client.usable is not None:
        return _release(request, client, only_draft=action == "koncept")
    messages.error(request, "Neznámá akce.")
    return redirect(clients.url(subject, step))
