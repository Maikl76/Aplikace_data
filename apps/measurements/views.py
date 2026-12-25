from dataclasses import dataclass, field

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.core.audit import record
from apps.core.models import AuditLog
from apps.external.models import ExternalExam
from apps.subjects.models import Subject

from . import completeness, planning, questionnaires, removal
from .forms import AddProtocolForm, TestSessionForm, build_grid, parse_field_name, parse_value
from .models import Measurement, ProtocolRun, QuestionnaireResponse, TestSession, Trial
from .trials import apply_trial_states, trial_states


@login_required
def session_list(request):
    from apps.subjects.search import label, search

    sessions = (TestSession.objects.for_user(request.user)
                .select_related("subject", "subject__sport", "operator")
                .prefetch_related("protocol_runs__protocol")
                .order_by("-date", "-pk"))
    q = request.GET.get("q", "").strip()
    if q:
        sessions = sessions.filter(subject__in=[s.pk for s in search(request.user, q, limit=None)])
    sessions = completeness.annotate_sessions(label(sessions[:150], request.user))
    for s in sessions:
        s.protokoly = [run.protocol.name for run in s.protocol_runs.all()]
    template = ("measurements/_session_rows.html" if request.headers.get("HX-Request")
                else "measurements/session_list.html")
    return render(request, template, {"sessions": sessions, "q": q})


def _day(raw, default):
    from datetime import date as date_cls

    try:
        return date_cls.fromisoformat(raw) if raw else default
    except ValueError:
        return default


def _active_subject(user, raw):
    if not raw or not str(raw).isdigit():
        return None
    return Subject.objects.for_user(user).filter(pk=raw, is_active=True).first()


def _subject_options(form, user) -> list[dict]:
    """
    Klienti pro našeptávač ve formuláři (static/js/vyber_sportovce.js):
    „Příjmení Jméno (kód)“, kde sportuje, a slova k hledání bez diakritiky.
    Jména jen ta, která účet smí vidět – ostatní klienti jen pod kódem.
    """
    from apps.subjects.search import name_parts_for, plain

    def words(text):
        return plain(text).replace("-", " ").split()

    field = form.fields["subject"]
    subjects = list(field.queryset.select_related("sport", "team"))
    parts = name_parts_for(subjects, user)
    options = []
    for subject in subjects:
        first, last = parts.get(subject.pk, ("", ""))
        name = " ".join(x for x in (last, first) if x)
        where = [subject.sport.name if subject.sport_id else "bez sportu"]
        if subject.category:
            where.append(subject.category)
        if subject.team_id:
            where.append(subject.team.name)
        options.append({
            "id": subject.pk, "label": f"{name} ({subject.code})" if name else subject.code,
            "kde": " · ".join(where), "jmeno": words(f"{first} {last}"), "prijmeni": words(last),
            "kod": plain(subject.code), "ostatni": words(" ".join(where)),
        })
    return sorted(options, key=lambda o: plain(o["label"]))


def _products_param(params):
    """Vybrané produkty z formuláře; None = výběr ještě nepřišel (předvyplní se z minula)."""
    return params.getlist("produkty") if params.get("produkty_vybrano") else None


@login_required
def session_create(request):
    """
    Individuální testování: nový testovací den jednoho klienta. Co se bude měřit –
    produkt (i víc; den si je zapamatuje), nebo sada testů (baterie jeho sportu, jiná
    baterie, stejné testy jako minule) – testy předvyplní; jejich pořadí pak řídí
    zadávání.
    """
    from . import selection, session_setup

    post = request.method == "POST"
    params = request.POST if post else request.GET
    day = _day(params.get("date") or params.get("datum"), timezone.localdate())
    # „sportovec“ = starší odkazy (záložky) z doby před přejmenováním na klienta
    subject = _active_subject(request.user, params.get("subject") if post
                              else request.GET.get("klient") or request.GET.get("sportovec"))
    setup = session_setup.build(request.user, subject, day=day, sada=params.get("sada"),
                                checked=request.POST.getlist("protocols") if post else None,
                                co=params.get("co"), produkty=_products_param(params))
    products = setup["kinds"] if setup["co"] == selection.PRODUCT else []
    initial = {"date": day}
    if subject is not None:
        initial.update(subject=subject.pk, protocols=setup["checked_protocols"])
    form = TestSessionForm(request.POST or None, user=request.user, initial=initial)
    if post and form.is_valid():
        session = form.save(commit=False)
        session.organization = request.user.organization
        session.operator = request.user
        session.battery = setup["battery"]
        session.save()
        session.products.set(products)
        planning.ensure_runs(session, planning.in_order(form.cleaned_data["protocols"],
                                                        setup["order"]))
        record(request, AuditLog.Action.CREATE, session, subject_code=session.subject.code,
               produkty=[k.name for k in products])
        return redirect("session_detail", pk=session.pk)
    if post and form.existing is not None and len(form.errors) == 1:
        # Den už existuje: druhý se nezakládá, zvolené testy se přidají do něj.
        session = form.existing
        added = planning.ensure_runs(session, planning.in_order(
            form.cleaned_data.get("protocols") or [], setup["order"]))
        if session.battery_id is None and setup["battery"] is not None:
            session.battery = setup["battery"]
            session.save(update_fields=["battery", "updated_at"])
        session.products.add(*products)
        messages.info(request, f"Testovací den {session.date:%d.%m.%Y} pro "
                               f"{session.subject.code} už existoval – otevřen"
                               + (f", přidáno testů: {added}." if added else "."))
        return redirect("session_detail", pk=session.pk)
    from apps.subjects.services import may_create

    selected = form["subject"].value()
    return render(request, "measurements/session_form.html", {
        "form": form, "setup": setup, "subject_options": _subject_options(form, request.user),
        "selected_subject": "" if selected in (None, "") else str(selected),
        "may_add_subject": may_create(request.user)})


@login_required
def session_battery(request):
    """
    Po výběru klienta, sady testů nebo data (HTMX): překreslí údaje
    a upozornění ke klientovi, nabídku sad a testy.
    """
    from . import session_setup

    keep = bool(request.GET.get("zachovat"))
    setup = session_setup.build(
        request.user, _active_subject(request.user, request.GET.get("subject")),
        day=_day(request.GET.get("date"), timezone.localdate()), sada=request.GET.get("sada"),
        checked=request.GET.getlist("protocols") if keep else None,
        co=request.GET.get("co"), produkty=_products_param(request.GET))
    return render(request, "measurements/_session_setup.html", {"setup": setup})


def _pick_battery(request):
    """Baterie, ze kterých lze vybírat, a ta vybraná (?baterie=, jinak první)."""
    from apps.catalog.models import TestBattery
    from apps.subjects.models import Sport

    batteries = list(TestBattery.objects.filter(sport__in=Sport.objects.for_user(request.user))
                     .select_related("sport").prefetch_related("items__protocol"))
    battery_id = request.GET.get("baterie") or request.POST.get("baterie")
    battery = next((b for b in batteries if str(b.pk) == str(battery_id)), None)
    if battery is None and batteries:
        battery = batteries[0]
    return batteries, battery


def _battery_subjects(request, battery):
    subjects = Subject.objects.for_user(request.user).filter(sport=battery.sport, is_active=True)
    if battery.category:
        subjects = subjects.filter(category__iexact=battery.category)
    return list(subjects.order_by("code"))


def _team_choice(request, params) -> dict:
    """
    Týmové testování: u koho (skupina – sport, kategorie, tým) a co se měří (produkty, nebo
    sada testů – baterie sportu skupiny se zapnutým Zaměřením a bateriemi, nebo vlastní
    výběr testů). Starší odkazy s ?baterie= vyberou skupinu i sadu podle baterie.
    """
    from urllib.parse import urlencode

    from apps.catalog.models import TestBattery
    from apps.core import modules
    from apps.subjects.models import Sport

    from . import selection

    user = request.user
    with_batteries = modules.enabled("sporty", user.organization)
    legacy = None
    if with_batteries and str(params.get("baterie") or "").isdigit():
        legacy = (TestBattery.objects.filter(pk=params.get("baterie"),
                                             sport__in=Sport.objects.for_user(user))
                  .select_related("sport").first())
    groups = selection.groups(user)
    group = params.get("skupina") or selection.group_value(legacy)
    if not group and groups:
        group = groups[0]["options"][0]["value"]
    subjects, group_label, sport = selection.group_subjects(user, group)
    offered = selection.products(user)
    co = params.get("co")
    if co not in (selection.PRODUCT, selection.SET):
        co = selection.SET if legacy is not None or not offered else selection.PRODUCT

    batteries = (list(TestBattery.objects.filter(sport=sport).select_related("sport")
                      .prefetch_related("items__protocol"))
                 if with_batteries and sport is not None else [])
    allowed = {p.pk: p for p in planning.protocol_choices(user.organization)}
    kinds, notes, battery, sada, chosen_tests = [], [], None, "", []
    if co == selection.PRODUCT:
        kinds, notes = selection.chosen_products(user, params.getlist("produkty"))
        protocols = selection.product_protocols(kinds, user.organization)
    else:
        sada = params.get("sada") or (str(legacy.pk) if legacy is not None else "")
        battery = next((b for b in batteries if str(b.pk) == sada), None)
        if battery is None and sada != "rucne" and batteries:
            kind_, _, rest = group.partition("-")
            category = rest.partition("-")[2] if kind_ == "kat" else ""
            battery = TestBattery.for_sport(sport, category) or batteries[0]
        if battery is not None:
            sada = str(battery.pk)
            protocols = [p for p in battery.protocols()
                         if p.code not in planning.DERIVED_PROTOCOLS]
        else:
            sada = "rucne"
            chosen_tests = [allowed[int(x)] for x in params.getlist("testy")
                            if str(x).isdigit() and int(x) in allowed]
            protocols = planning.in_order(chosen_tests, [])
    chosen_codes = {k.code for k in kinds}
    for row in offered:
        row["checked"] = row["code"] in chosen_codes
    chosen_pks = {p.pk for p in chosen_tests}
    tests_by_kind = {}
    from apps.catalog.membership import products_by_test

    in_products = products_by_test(allowed)          # test u prvního produktu, kde je
    for protocol in allowed.values():
        products = in_products.get(protocol.pk) or []
        tests_by_kind.setdefault(products[0].name if products else "Testy mimo produkty",
                                 []).append({"protocol": protocol,
                                             "checked": protocol.pk in chosen_pks})
    pairs = [("skupina", group), ("co", co)]
    pairs += [("produkty", k.code) for k in kinds]
    if co == selection.SET:
        pairs.append(("sada", sada))
        pairs += [("testy", p.pk) for p in chosen_tests]
    return {"groups": groups, "group": group, "group_label": group_label, "sport": sport,
            "subjects": subjects, "co": co, "products": offered, "kinds": kinds,
            "notes": notes, "batteries": batteries, "battery": battery, "sada": sada,
            "tests_by_kind": sorted(tests_by_kind.items(), key=lambda x: x[0].lower()),
            "protocols": protocols, "with_batteries": with_batteries,
            "query": urlencode(pairs)}


@login_required
def today(request):
    """
    Týmové testování: skupina klientů × testy toho, co se měří (produkty, nebo sada testů),
    co je hotové a co chybí. Vybraným se založí testovací den – se zapamatovanými produkty.
    """
    from datetime import date as date_cls

    from apps.subjects.search import names_for

    params = request.POST if request.method == "POST" else request.GET
    choice = _team_choice(request, params)
    try:
        day = date_cls.fromisoformat(params.get("datum") or "")
    except ValueError:
        day = timezone.localdate()

    subjects, protocols, battery = choice["subjects"], choice["protocols"], choice["battery"]
    rows = []
    if request.method == "POST" and protocols:
        chosen = [s for s in subjects if str(s.pk) in request.POST.getlist("sportovec")]
        created = runs = 0
        for subject in chosen:
            session, is_new = TestSession.objects.get_or_create(
                organization=subject.organization, subject=subject, date=day,
                defaults={"operator": request.user, "battery": battery})
            if not is_new and session.battery_id is None and battery is not None:
                session.battery = battery
                session.save(update_fields=["battery", "updated_at"])
            session.products.add(*choice["kinds"])
            created += int(is_new)
            runs += planning.ensure_runs(session, protocols)
        messages.success(request, f"Založeno {created} testovacích dnů a {runs} testů "
                                  f"pro {len(chosen)} klientů.")
        return redirect(f"{request.path}?datum={day.isoformat()}&{choice['query']}")

    if protocols and subjects:
        names = names_for(subjects, request.user)
        for s in subjects:
            s.zobrazeni = names.get(s.pk) or s.code
        subjects.sort(key=lambda s: s.zobrazeni.lower())
        rows = planning.day_overview(subjects, protocols, day)
        from apps.reports.models import Report

        reports = {r.session_id: r for r in Report.objects.filter(
            session__in=[row["session"] for row in rows if row["session"]])
            .order_by("created_at")}
        for row in rows:
            # vstup do režimu u přístroje: první založený nebo rozpracovaný test
            pending = [c["run"] for c in row["cells"] if c["stav"] in ("zalozeno", "rozpracovano")]
            row["pristroj"] = pending[0] if pending else None
            # den je hotový, když jsou všechny vybrané testy vyplněné
            row["kompletni"] = bool(protocols) and row["hotovo"] == len(protocols)
            row["zprava"] = reports.get(row["session"].pk) if row["session"] else None

    from apps.core import access

    done = sum(r["hotovo"] for r in rows)
    return render(request, "measurements/today.html", {
        **choice, "rows": rows, "day": day, "hotovo": done,
        "celkem": len(rows) * len(protocols),
        "bez_zpravy": [r for r in rows if r["kompletni"] and r["zprava"] is None],
        "may_draft": access.can(request.user, "reports_draft"),
        "may_measure": access.can(request.user, "measure"),
    })


@login_required
def today_drafts(request):
    """Koncepty zpráv pro všechny hotové testovací dny skupiny v jednom dni."""
    from datetime import date as date_cls

    from apps.reports import auto
    from apps.reports.models import Audience

    choice = _team_choice(request, request.POST)
    try:
        day = date_cls.fromisoformat(request.POST.get("datum") or "")
    except ValueError:
        day = timezone.localdate()
    back = f"{reverse('today')}?datum={day.isoformat()}&{choice['query']}"
    if request.method != "POST" or not choice["subjects"]:
        return redirect(back)
    audience = request.POST.get("pro") or None
    if audience not in Audience.values:
        audience = None   # podle sdílení, jako u konceptu, který vzniká sám
    sessions = list(TestSession.objects.for_user(request.user)
                    .filter(date=day, subject__in=choice["subjects"])
                    .select_related("subject"))
    result = auto.drafts_for(sessions, user=request.user, audience=audience)
    record(request, AuditLog.Action.CREATE, choice["battery"] or choice["sport"],
           skupina=choice["group_label"], datum=day.isoformat(), koncepty=result["vytvoreno"])
    from apps.reports.narrative import plural

    n = result["vytvoreno"]
    parts = [f"{plural(n, 'Vznikl', 'Vznikly', 'Vzniklo')} {n} "
             f"{plural(n, 'koncept zprávy', 'koncepty zpráv', 'konceptů zpráv')} ke kontrole."]
    if n := result["uz_ma"]:
        parts.append(f"{n} {plural(n, 'den už zprávu má', 'dny už zprávu mají', 'dnů už zprávu má')}.")
    if n := result["nekompletni"]:
        parts.append(f"{n} {plural(n, 'den ještě nemá', 'dny ještě nemají', 'dnů ještě nemá')} "
                     "všechny testy vyplněné.")
    if result["chyby"]:
        parts.append("Koncept nevznikl u: " + ", ".join(result["chyby"]) + " – otevřete den "
                     "a zkuste to ručně.")
    (messages.success if result["vytvoreno"] else messages.info)(request, " ".join(parts))
    return redirect(back)


@login_required
def week(request):
    """Přehled na týden: den po dni testovací dny, objednávky, kdo je na řadě, zprávy."""
    from apps.core import access

    from . import week as week_overview

    today = timezone.localdate()
    monday = week_overview.parse_monday(request.GET.get("od"), today)
    return render(request, "measurements/week.html", {
        **week_overview.overview(request.user, monday, today=today),
        "may_measure": access.can(request.user, "measure"),
    })


@login_required
def team(request):
    """Týmový přehled: klienti skupiny × klíčové ukazatele její baterie testů."""
    from apps.analytics import readiness
    from apps.analytics.reference import ReferenceIndex
    from apps.analytics.team import AGAINST, MIN_GROUP, STALE_DAYS, columns_for, team_table
    from apps.core import access
    from apps.subjects.search import label

    batteries, battery = _pick_battery(request)
    against = request.GET.get("srovnani") if request.GET.get("srovnani") in AGAINST else "minule"
    context = {"batteries": batteries, "battery": battery, "rows": [], "columns": [],
               "min_group": MIN_GROUP, "stale_days": STALE_DAYS, "reference": None,
               "against": against, "against_text": AGAINST[against],
               "against_choices": list(AGAINST.items()),
               "may_set_baseline": access.can(request.user, "subjects_edit"),
               "readiness_levels": readiness.LEVELS, "today": timezone.localdate()}
    if battery:
        subjects = label(_battery_subjects(request, battery), request.user, subject=lambda s: s)
        subjects.sort(key=lambda s: s.jmeno.lower())
        columns = columns_for(battery.protocols())
        reference = ReferenceIndex(request.user.organization)
        table = team_table(subjects, columns, today=timezone.localdate(), reference=reference,
                           against=against)
        summary = list(zip(columns, table["summary"], strict=True))
        bands = [s["ref"] for _, s in summary if s["ref"] is not None]
        lights = readiness.latest_for(subjects)
        for row in table["rows"]:
            row["readiness"] = lights.get(row["subject"].pk)
        context.update(columns=columns, rows=table["rows"], summary=summary,
                       reference=bands[0] if bands else None,
                       with_baseline=sum(1 for s in subjects if s.baseline_date),
                       with_readiness=any(lights.values()))
        # týmová zpráva pro trenéra: trenéři, se kterými skupina sdílí, a poslední zprávy
        from apps.reports import team as team_reports
        from apps.reports.team_views import default_period, reports_for

        period_from, period_to = default_period()
        context["team_report"] = {
            "coaches": team_reports.coaches_for(request.user, battery),
            "may_draft": access.can(request.user, "reports_draft"),
            "od": period_from, "do": period_to,
            "recent": list(reports_for(request.user).filter(battery=battery)[:6])}
        if request.GET.get("format") == "csv":
            from apps.core import access

            if not access.can(request.user, "exports"):
                return render(request, "core/odepreno.html", {"duvod": access.reason("exports")},
                              status=403)
            # Tabulka odchází z aplikace (se jmény, pokud je uživatel vidí) – do auditu.
            record(request, AuditLog.Action.EXPORT, battery, baterie=battery.label,
                   sportovci=[r["subject"].code for r in table["rows"]])
            return _team_csv(battery, columns, table["rows"], against=against)
    return render(request, "measurements/team.html", context)


@login_required
def team_baseline(request):
    """
    Výchozí měření celé skupině: každému jeho první měřený testovací den od data
    (ve studii s víc bloky má každý blok svá data), nebo zrušit všem.
    """
    from datetime import date as date_cls

    from apps.analytics import baseline
    from apps.core import access

    _, battery = _pick_battery(request)
    back = reverse("team") + (f"?baterie={battery.pk}&srovnani=vychozi" if battery else "")
    if request.method != "POST" or battery is None:
        return redirect(back)
    if not access.can(request.user, "subjects_edit"):
        return render(request, "core/odepreno.html", {"duvod": access.reason("subjects_edit")},
                      status=403)
    subjects = _battery_subjects(request, battery)
    if request.POST.get("akce") == "zrusit":
        count = baseline.clear_for_group(subjects)
        record(request, AuditLog.Action.UPDATE, battery, baterie=battery.label,
               vychozi_mereni=None, sportovcu=count)
        messages.success(request, f"Výchozí měření zrušeno u {count} klientů skupiny.")
        return redirect(back)
    try:
        since = date_cls.fromisoformat(request.POST.get("od", "").strip())
    except ValueError:
        messages.error(request, "Zadejte datum, od kterého se hledá první měření.")
        return redirect(back)
    result = baseline.set_for_group(subjects, since, request.POST.get("popis", ""))
    record(request, AuditLog.Action.UPDATE, battery, baterie=battery.label,
           vychozi_mereni_od=since.isoformat(),
           sportovci=[s.code for s in result["changed"]])
    parts = [f"Výchozí měření nastaveno {len(result['changed'])} klientům "
             f"(první měřený den od {since:%d.%m.%Y})."]
    if result["unchanged"]:
        parts.append(f"Beze změny: {len(result['unchanged'])}.")
    if result["missing"]:
        parts.append(f"Bez měření od toho dne (ponecháno, jak bylo): {len(result['missing'])}.")
    messages.success(request, " ".join(parts))
    return redirect(back)


def _team_csv(battery, columns, rows, *, against="minule"):
    """Tabulka pro Excel: středník a desetinná čárka, jak je v Česku zvykem."""
    import csv

    from django.utils.text import slugify

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (f'attachment; filename="tym-{slugify(battery.label)}-'
                                       f'{timezone.localdate():%Y-%m-%d}.csv"')
    response.write("\ufeff")  # ať Excel pozná UTF-8
    writer = csv.writer(response, delimiter=";")
    # Proti výchozímu měření i změna a posouzení – podklad pro vyhodnocení studie.
    with_change = against == "vychozi"
    header = ["Klient"]
    for c in columns:
        name = f"{c['metric'].name}{' – ' + c['label'] if c['label'] else ''}"
        header += [f"{name} [{c['unit']}]" if c["unit"] else name, f"{name} – datum"]
        if with_change:
            header += [f"{name} – změna proti výchozímu", f"{name} – posouzení"]
    writer.writerow(header)
    for row in rows:
        line = [row["subject"].jmeno]
        for cell in row["cells"]:
            line += ([cell["value_txt"], f"{cell['date']:%d.%m.%Y}"]
                     if cell else ["", ""])
            if with_change:
                verdict = cell["verdict"] if cell else None
                line += ([verdict["delta_txt"], verdict["text"]] if verdict
                         else ["", "výchozí měření" if cell and cell.get("is_baseline") else ""])
        writer.writerow(line)
    return response


@login_required
def session_detail(request, pk):
    session = get_object_or_404(
        TestSession.objects.for_user(request.user).select_related("subject"), pk=pk)
    from apps.reports.results import protocol_results
    from apps.subjects.search import label

    from . import selection

    label([session], request.user)
    unstable = [(block, row) for block in protocol_results(session) for row in block["unstable"]]
    runs = completeness.annotate(_in_battery_order(
        session, session.protocol_runs.select_related("protocol").annotate(
            hodnot=Count("trials__measurements"), pokusu=Count("trials", distinct=True))))
    sources = import_sources([r.protocol for r in runs], session.organization)
    for run in runs:
        run.import_zdroje = sources.get(run.protocol_id, [])
    rpe = questionnaires.questionnaire(questionnaires.RPE, session.organization)
    from apps.core.steps import next_step
    from apps.reports import followup

    from .steps import session_steps

    reports = list(session.reports.order_by("-created_at"))
    previous = followup.state(session)
    steps = session_steps(session, runs, unstable, reports, followup=previous)
    from apps.analytics import baseline, readiness
    from apps.core import access

    measured = any(r.hodnot for r in runs)
    return render(request, "measurements/session_detail.html", {
        "session": session,
        "is_baseline": session.subject.baseline_date == session.date,
        "baseline_text": baseline.describe(session.subject, case="3"),
        "may_set_baseline": measured and access.can(request.user, "subjects_edit"),
        "readiness": readiness.for_session(session),
        "je_minuly": session.date < timezone.localdate(),
        "unstable": unstable,
        "runs": runs,
        "device_url": device_url(runs),
        "followup": previous,
        "followup_statuses": followup.RecommendationReview.Status.choices,
        "reports": reports,
        "steps": steps, "next_step": next_step(steps),
        "add_form": AddProtocolForm(organization=session.organization),
        # produkty dne (Co budete měřit) a ty, které jde ještě přidat
        "products": list(session.products.order_by("order", "name")),
        "products_to_add": [row for row in selection.products(request.user)
                            if row["kind"] not in set(session.products.all())],
        "restriction": ExternalExam.active_restriction_for(session.subject),
        "battery_note": _battery_note(session),
        "rpe": rpe,
        "rpe_question": rpe.questions.first() if rpe else None,
        "rpe_runs": [r for r in runs if r.protocol.code not in planning.DERIVED_PROTOCOLS],
        "responses": questionnaires.summary(session),
        "other_questionnaires": questionnaires.available(session.organization),
        # den založený omylem jde smazat, dokud je prázdný (bez hodnot, dotazníků a zpráv)
        "may_delete": (access.can(request.user, "measure") and not measured and not reports
                       and not removal.session_blockers(session)),
    })


@login_required
def session_repeat(request, pk):
    """Zopakovat testovací den: dnes (nebo zvolený den) se stejnými testy jako tenkrát."""
    from datetime import date as date_cls

    source = get_object_or_404(TestSession.objects.for_user(request.user)
                               .select_related("subject"), pk=pk)
    if request.method != "POST":
        return redirect("session_detail", pk=pk)
    try:
        day = date_cls.fromisoformat(request.POST.get("datum") or "")
    except ValueError:
        day = timezone.localdate()
    session, created, added = planning.repeat_session(source, day=day, user=request.user)
    record(request, AuditLog.Action.CREATE, session, subject_code=session.subject.code,
           podle=source.date.isoformat(), testu=added)
    if created:
        messages.success(request, f"Založen testovací den {day:%d.%m.%Y} s {added} testy podle "
                                  f"{source.date:%d.%m.%Y}. Hodnoty zadáte tady, nebo nahrajete "
                                  "export.")
    else:
        messages.info(request, f"Testovací den {day:%d.%m.%Y} už existoval – otevřen"
                               + (f", doplněno testů: {added}." if added else "."))
    return redirect("session_detail", pk=session.pk)


@login_required
def session_followup(request, pk):
    """Plnění doporučení z minulé zprávy – jedním klikem u každého doporučení."""
    from apps.reports import followup

    session = get_object_or_404(TestSession.objects.for_user(request.user), pk=pk)
    back = reverse("session_detail", args=[pk]) + "#doporuceni-minule"
    if request.method != "POST":
        return redirect(back)
    report = followup.previous_report(session)
    if report is None:
        messages.error(request, "Před tímto dnem není vydaná zpráva s doporučením.")
        return redirect(back)
    saved = followup.save(session, report, request.POST, user=request.user)
    record(request, AuditLog.Action.UPDATE, session, subject_code=session.subject.code,
           plneni_doporuceni=saved, zprava=report.report_number)
    state = followup.state(session, report=report)
    messages.success(request, f"Plnění doporučení z {report.report_number} uloženo "
                              f"({state['reviewed']} z {state['total']} posouzeno). "
                              "Nová zpráva na ně naváže.")
    return redirect(back)


@login_required
def session_conditions(request, pk):
    """Prostředí testovacího dne (teplota, vlhkost) – zadává se až na místě."""
    session = get_object_or_404(TestSession.objects.for_user(request.user), pk=pk)
    if request.method == "POST":
        for field in ("temperature_c", "humidity_pct"):
            setattr(session, field, parse_value(request.POST.get(field, "")))
        session.save(update_fields=["temperature_c", "humidity_pct"])
        messages.success(request, "Prostředí uloženo.")
    return redirect("session_detail", pk=pk)


def _session_questionnaire(request, session):
    """Dotazník a test z formuláře nebo parametrů (?beh=)."""
    questionnaire = questionnaires.questionnaire(
        request.POST.get("dotaznik") or request.GET.get("dotaznik") or questionnaires.RPE,
        session.organization)
    run_id = request.POST.get("beh") or request.GET.get("beh")
    run = session.protocol_runs.filter(pk=run_id).first() if run_id else None
    return questionnaire, run


@login_required
def session_questionnaire(request, pk):
    """Operátor zapíše odpověď za klienta (např. RPE nahlas)."""
    session = get_object_or_404(TestSession.objects.for_user(request.user), pk=pk)
    questionnaire, run = _session_questionnaire(request, session)
    if request.method == "POST" and questionnaire:
        answers = questionnaires.parse_answers(questionnaire, request.POST)
        if answers:
            questionnaires.save(session, questionnaire, answers, run=run,
                                source=QuestionnaireResponse.Source.OPERATOR)
            record(request, AuditLog.Action.UPDATE, session,
                   subject_code=session.subject.code, dotaznik=questionnaire.code)
            messages.success(request, f"{questionnaire.name}: uloženo.")
        else:
            messages.warning(request, "Vyberte hodnotu na škále.")
    return redirect(f"{reverse('session_detail', args=[pk])}#dotazniky")


@login_required
def session_questionnaire_qr(request, pk):
    """QR kód s odkazem, přes který dotazník vyplní klient na svém telefonu."""
    session = get_object_or_404(TestSession.objects.for_user(request.user), pk=pk)
    questionnaire, run = _session_questionnaire(request, session)
    if questionnaire is None:
        return HttpResponse(status=404)
    token = questionnaires.make_token(session, questionnaire, run)
    url = request.build_absolute_uri(reverse("questionnaire_fill", args=[token]))
    return render(request, "measurements/_questionnaire_qr.html", {
        "qr": questionnaires.qr_svg(url), "url": url, "run": run,
        "questionnaire": questionnaire,
        "reachable": questionnaires.reachable_from_phone(request),
        "hours": questionnaires.TOKEN_MAX_AGE // 3600,
    })


@login_required
def session_questionnaire_form(request, pk, code):
    """Vlastní dotazník k testovacímu dni vyplněný v laboratoři (za klienta nebo s ním)."""
    session = get_object_or_404(TestSession.objects.for_user(request.user), pk=pk)
    questionnaire = next((q for q in questionnaires.available(session.organization)
                          if q.code == code), None)
    if questionnaire is None:
        messages.error(request, "Takový dotazník se v testovacím dni nenabízí.")
        return redirect("session_detail", pk=pk)
    previous = session.responses.filter(questionnaire=questionnaire, protocol_run=None).first()
    missing, values = [], None
    if request.method == "POST":
        values = questionnaires.parse_answers(questionnaire, request.POST)
        missing = questionnaires.missing_required(questionnaire, values)
        if not missing:
            source = (QuestionnaireResponse.Source.SUBJECT
                      if request.POST.get("vyplnil") == "sportovec"
                      else QuestionnaireResponse.Source.OPERATOR)
            questionnaires.save(session, questionnaire, values, run=None, source=source)
            record(request, AuditLog.Action.UPDATE, session,
                   subject_code=session.subject.code, dotaznik=questionnaire.code)
            messages.success(request, f"{questionnaire.name}: uloženo.")
            return redirect(f"{reverse('session_detail', args=[pk])}#dotazniky")
        messages.error(request, "Doplňte povinné otázky, nebo u nich zvolte „nevím“ / „netýká se“.")
    return render(request, "measurements/questionnaire_form.html", {
        "questionnaire": questionnaire, "previous": previous, "missing": missing,
        "sections": questionnaires.sections(questionnaire, previous, values=values,
                                            missing=missing), "overwrite": True,
        "back_url": f"{reverse('session_detail', args=[pk])}#dotazniky",
        "back_label": f"Testovací den {session.date:%d.%m.%Y}", "who": True,
    })


def questionnaire_fill(request, token):
    """
    Vyplnění dotazníku klientem – bez přihlášení, jen s podepsaným odkazem.
    Neukazuje jméno ani výsledky, jen otázku.
    """
    from apps.catalog.models import Question, Questionnaire

    data = questionnaires.read_token(token)
    session = TestSession.objects.filter(pk=(data or {}).get("s")).first()
    questionnaire = (Questionnaire.objects.filter(pk=data.get("q")).first()
                     if data and session else None)
    if questionnaire is None:
        return render(request, "measurements/questionnaire_fill.html",
                      {"invalid": True}, status=410)
    run = session.protocol_runs.filter(pk=data.get("r")).select_related("protocol").first()
    questions = list(questionnaire.questions.all())
    simple = all(q.kind == Question.Kind.SCALE for q in questions)   # RPE: jen škála
    done, missing, answers = False, [], None
    if request.method == "POST":
        answers = questionnaires.parse_answers(questionnaire, request.POST)
        missing = questionnaires.missing_required(questionnaire, answers)
        if answers and not missing:
            questionnaires.save(session, questionnaire, answers, run=run,
                                source=QuestionnaireResponse.Source.SUBJECT)
            done = True
    return render(request, "measurements/questionnaire_fill.html", {
        "questionnaire": questionnaire, "run": run, "session": session, "done": done,
        "questions": questions, "simple": simple, "missing": missing,
        "sections": ([] if simple else
                     questionnaires.sections(questionnaire, values=answers, missing=missing)),
    })


@login_required
def session_add_protocol(request, pk):
    session = get_object_or_404(TestSession.objects.for_user(request.user), pk=pk)
    form = AddProtocolForm(request.POST or None, organization=session.organization)
    if request.method == "POST" and form.is_valid():
        protocol = form.cleaned_data["protocol"]
        existing = session.protocol_runs.filter(protocol=protocol).order_by("pk").first()
        if existing is not None and form.cleaned_data["repeat"]:
            # Opakované měření (po zátěži): vlastní provedení s časem, hlavní zůstává.
            run = ProtocolRun.objects.create(session=session, protocol=protocol,
                                             is_primary=False, started_at=timezone.now())
            messages.info(request, f"{protocol.name}: založeno opakované měření. Do trendů "
                                   "a pravidel jde dál první měření dne.")
        elif existing is not None:
            run = existing
        else:
            run = ProtocolRun.objects.create(session=session, protocol=protocol)
        return redirect("run_entry", pk=run.pk)
    return redirect("session_detail", pk=pk)


@login_required
def session_add_product(request, pk):
    """Do testovacího dne přidat produkt: jeho testy (modul i se svým produktem) a zapamatovat."""
    from . import selection

    session = get_object_or_404(TestSession.objects.for_user(request.user), pk=pk)
    if request.method != "POST":
        return redirect("session_detail", pk=pk)
    kinds, notes = selection.chosen_products(request.user, [request.POST.get("produkt", "")])
    if not kinds:
        messages.error(request, "Vyberte produkt.")
        return redirect("session_detail", pk=pk)
    added = planning.ensure_runs(session, selection.product_protocols(kinds,
                                                                      session.organization))
    session.products.add(*kinds)
    names = ", ".join(k.name for k in kinds)
    record(request, AuditLog.Action.UPDATE, session, subject_code=session.subject.code,
           pridan_produkt=names, pridano_testu=added)
    for note in notes:
        messages.info(request, note)
    messages.success(request, f"Produkt {names} je v testovacím dni"
                              + (f" – přidáno testů: {added}." if added else "."))
    return redirect("session_detail", pk=pk)


def _date_text(date) -> str:
    return f"{date.day}. {date.month}. {date.year}"


@login_required
def session_delete(request, pk):
    """Smazat testovací den založený omylem – jen prázdný (apps.measurements.removal)."""
    session = get_object_or_404(TestSession.objects.for_user(request.user)
                                .select_related("subject"), pk=pk)
    if request.method != "POST":
        return redirect("session_detail", pk=pk)
    code, day, subject_pk = session.subject.code, session.date, session.subject_id
    try:
        with transaction.atomic():
            entry = record(request, AuditLog.Action.DELETE, session, subject_code=code)
            entry.detail = removal.delete_session(session)
            entry.save(update_fields=["detail"])
    except ValueError as exc:
        messages.error(request, f"{exc} Smazat jde jen prázdný testovací den; den, ve kterém "
                                "už něco je, odstraní správce v administraci.")
        return redirect("session_detail", pk=pk)
    messages.success(request, f"Testovací den {_date_text(day)} klienta {code} byl smazán.")
    return redirect("subject_detail", pk=subject_pk)


@login_required
def run_delete(request, pk):
    """Odebrat z testovacího dne test, který se neměřil – jen bez hodnot."""
    run = _scoped_run(request, pk, "protocol", "session__subject")
    session = run.session
    if request.method != "POST":
        return redirect("run_entry", pk=pk)
    name = run.protocol.name
    try:
        with transaction.atomic():
            entry = record(request, AuditLog.Action.DELETE, run,
                           subject_code=session.subject.code)
            entry.detail = removal.delete_run(run)
            entry.save(update_fields=["detail"])
    except ValueError as exc:
        messages.error(request, f"{exc} Odebrat jde jen test bez hodnot; zapsané hodnoty se "
                                "nemažou – chybný pokus označte jako neplatný.")
        return redirect("run_entry", pk=pk)
    messages.success(request, f"Test {name} byl z testovacího dne odebrán.")
    return redirect("session_detail", pk=session.pk)


@login_required
def run_entry(request, pk):
    """
    Zadávání u přístroje. Mřížka vzniká z definice protokolu, takže
    pro nový protokol není potřeba psát nový formulář.
    """
    return _run_entry(request, pk, device=False)


@login_required
def run_device(request, pk):
    """
    Režim u přístroje: táž mřížka na jedné obrazovce bez menu, s postupem
    baterií a velkými tlačítky – test za testem až po shrnutí dne.
    """
    return _run_entry(request, pk, device=True)


def _scoped_run(request, pk, *related):
    """
    Provedení testu jen u klienta v rozsahu účtu (pracoviště, sporty, týmy) –
    stejně jako testovací den. Mimo rozsah stránka „neexistuje“ a nic se nezapíše.
    """
    sessions = TestSession.objects.for_user(request.user)
    return get_object_or_404(
        ProtocolRun.objects.select_related(*related).filter(session__in=sessions), pk=pk)


def _run_entry(request, pk, *, device: bool):
    run = _scoped_run(request, pk, "protocol", "session__subject")
    from apps.subjects.search import label

    label([run.session], request.user)
    try:
        columns = int(request.GET.get("pokusy") or 0)
    except ValueError:
        columns = 0

    correction = _correction_report(request, run)
    if request.method == "POST":
        reason = " ".join(request.POST.get("duvod_opravy", "").split())[:500]
        try:
            result = _save_grid(request, run, reason=reason, require_reason=correction is not None,
                                report=correction)
            stages = _save_stages(request, run)
        except ReasonMissing:
            error = ("Oprava se neuložila: uveďte důvod opravy – zapíše se do auditu "
                     "u změněných hodnot.")
            if request.headers.get("HX-Request"):
                return render(request, "measurements/_entry_grid.html",
                              {**_entry_context(run, device=device), "chyba": error})
            messages.error(request, error)
            return redirect(f"{reverse('run_entry', args=[run.pk])}?oprava={correction.pk}")
        saved, flagged, deleted, invalid = (result.saved, result.flagged, result.deleted,
                                            result.invalid)
        message = f"Uloženo {saved} hodnot."
        if stages and stages["count"]:
            message += f" Stupně testu: {stages['count']}."
        if stages and stages["errors"]:
            message += " Stupně testu se neuložily: " + " ".join(stages["errors"])
        if unstable := sum(1 for row in build_grid(run) if row["warnings"]):
            from apps.reports.narrative import plural

            message += (f" U {unstable} {plural(unstable, 'ukazatele', 'ukazatelů', 'ukazatelů')} "
                        "se pokusy liší víc než obvykle, nebo je hodnota mimo rozsah – viz "
                        "upozornění v mřížce.")
        if result.changed or (stages and stages["changed"]):
            # koncepty dne si přepočtou nálezy (živě je čtou); souhrn se označí jako starší
            from apps.reports import services as report_services

            if drafts := report_services.data_changed(run.session):
                message += (" Nálezy " + ", ".join(d.report_number for d in drafts)
                            + " se přepočítaly podle nových hodnot – zkontrolujte souhrn.")
        if result.changes:
            message += (f" Opraveno {len(result.changes)} "
                        + plural_cz(len(result.changes), "údaj", "údaje", "údajů")
                        + (f" (důvod: {reason})" if reason else "") + " – zapsáno do auditu.")
        if saved or (stages and stages["count"]):
            from apps.reports import auto as report_auto

            draft = report_auto.ensure_draft(run.session, user=request.user)
            if draft is not None:
                record(request, AuditLog.Action.CREATE, draft,
                       subject_code=run.session.subject.code, automaticky=True)
                message += (f" Koncept zprávy {draft.report_number} je připravený ke kontrole "
                            "(Zprávy).")
        if deleted:
            message += f" Smazáno {deleted} vymazaných hodnot."
        if invalid:
            message += (" Neplatný pokus: " + ", ".join(str(n) for n in invalid)
                        + " – do výsledků se nepočítá.")
        if flagged:
            message += (f" {flagged} mimo věrohodný rozsah – hodnoty jsou uložené "
                        f"a označené, zkontrolujte je.")
        if flagged or unstable or (stages and stages["errors"]):
            messages.warning(request, message)
        else:
            messages.success(request, message)
        if correction is not None and "zpet_na_zpravu" in request.POST:
            target = reverse("report_compose", args=[correction.pk])
            if request.headers.get("HX-Request"):
                response = HttpResponse(status=204)
                response["HX-Redirect"] = target
                return response
            return redirect(target)
        if "dalsi" in request.POST:
            target = _next_run_url(run, device=device)
            if request.headers.get("HX-Request"):
                response = HttpResponse(status=204)
                response["HX-Redirect"] = target
                return response
            return redirect(target)
        if request.headers.get("HX-Request"):
            return render(request, "measurements/_entry_grid.html",
                          {**_entry_context(run, device=device, stages=stages), "saved": saved})
        if device:
            return redirect("run_device", pk=run.pk)
        return redirect("session_detail", pk=run.session_id)

    from apps.analytics import zone_data

    if zone_data.recompute(run):        # metodik mezitím změnil metodu prahů
        from apps.reports import services as report_services

        report_services.data_changed(run.session)
    template = "measurements/device_entry.html" if device else "measurements/run_entry.html"
    context = _entry_context(run, columns=columns, device=device)
    context["oprava"] = correction
    context["oprava_ukazatel"] = request.GET.get("ukazatel", "")
    return render(request, template, context)


def _correction_report(request, run):
    """
    Zpráva, ze které diagnostik přišel opravit hodnotu (``?oprava=<pk>`` nebo pole
    ``oprava``) – jen zpráva téhož testovacího dne, kterou účet smí otevřít.
    """
    from apps.reports.models import Report

    pk = request.POST.get("oprava") or request.GET.get("oprava")
    if not str(pk or "").isdigit():
        return None
    return (Report.objects.for_user(request.user)
            .filter(pk=int(pk), session_id=run.session_id).first())


def plural_cz(count: int, one: str, few: str, many: str) -> str:
    from apps.reports.narrative import plural

    return plural(count, one, few, many)


@login_required
def session_device_done(request, pk):
    """Shrnutí dne po posledním testu v režimu u přístroje; nabídne dalšího klienta."""
    session = get_object_or_404(
        TestSession.objects.for_user(request.user).select_related("subject"), pk=pk)
    from apps.reports.results import protocol_results
    from apps.subjects.search import label

    label([session], request.user)
    runs = _session_runs(session)
    for run in runs:
        run.rpe_chybi = run.protocol.rpe_after and run.hodnot and not questionnaires.rpe_for_run(run)
    unstable = [(block, row) for block in protocol_results(session) for row in block["unstable"]]
    out_of_range = Measurement.objects.filter(
        trial__protocol_run__session=session).exclude(quality=Measurement.Quality.OK).count()
    pending = [r for r in runs if r.stav != completeness.DONE]
    following = _next_subject_run(session, request.user)
    from apps.reports.narrative import plural

    return render(request, "measurements/device_done.html", {
        "session": session, "runs": runs, "pending": pending, "unstable": unstable,
        "pending_text": (f"zbývá {len(pending)} {plural(len(pending), 'test', 'testy', 'testů')}"
                         if pending else ""),
        "out_of_range": out_of_range, "rpe_missing": [r for r in runs if r.rpe_chybi],
        "reports": list(session.reports.order_by("-created_at")),
        "next_session": following[0] if following else None,
        "next_run": following[1] if following else None,
    })


def _next_subject_run(session, user):
    """Další klient téhož dne s testem bez hodnot: (jeho den, první takový test)."""
    from apps.subjects.search import label

    others = list(TestSession.objects.for_user(user).filter(date=session.date)
                  .exclude(pk=session.pk).select_related("subject"))
    label(others, user)
    for other in sorted(others, key=lambda s: str(getattr(s, "jmeno", s.subject.code)).lower()):
        for run in _session_runs(other):
            if run.stav != completeness.DONE:
                return other, run
    return None


@login_required
def run_conditions(request, pk):
    """
    Podmínky provedení testu (kofein před testem, poznámka). Dávka kofeinu
    se ukládá do podmínek provedení jako ``kofein_mg_kg`` – genetická zpráva
    z ní pozná pokus s kofeinem a porovná ho s provedením bez kofeinu.
    """
    run = _scoped_run(request, pk, "session")
    if request.method == "POST":
        conditions = dict(run.conditions or {})
        dose = parse_value(request.POST.get("kofein_mg_kg", ""))
        if dose:
            conditions["kofein_mg_kg"] = dose
        else:
            conditions.pop("kofein_mg_kg", None)
        run.conditions = conditions
        run.note = request.POST.get("poznamka", "").strip()[:1000]
        run.save(update_fields=["conditions", "note"])
        record(request, AuditLog.Action.UPDATE, run, subject_code=run.session.subject.code,
               podminky=conditions)
        messages.success(request, "Podmínky provedení uloženy.")
    return redirect("run_entry", pk=pk)


def import_sources(protocols, organization):
    from apps.ingest.capabilities import import_sources as sources

    return sources(protocols, organization)


def _save_stages(request, run) -> dict | None:
    """
    Stupně stupňovaného testu z mřížky (test se zónami, apps/analytics/zone_data.py).
    None = test stupně nemá, nebo je formulář neposlal. Chybné stupně se neuloží a vrátí se
    tak, jak je laborant zapsal; hodnoty v mřížce se uloží i tak.
    """
    from apps.analytics import zone_data

    setup = zone_data.setup_of(run.protocol)
    if setup is None or not request.POST.get("stupne_stav"):
        return None
    post = request.POST
    columns = [post.getlist(name) for name in ("stupen_zatizeni", "stupen_tep", "stupen_laktat",
                                               "stupen_smo2")]
    rows = [{"load": load, "heart_rate": hr, "lactate": lactate, "smo2": smo2}
            for load, hr, lactate, smo2 in zip(*columns, strict=False)]
    stages, errors = zone_data.parse_stages(rows, setup["zatizeni"])
    if errors:
        return {"errors": errors, "rows": rows, "changed": False, "count": 0}
    before = _stage_texts(run.stages.all(), setup)
    changed = zone_data.save_stages(run, stages)
    if changed:
        after = _stage_texts(run.stages.all(), setup)
        if before != after:
            record(request, AuditLog.Action.UPDATE, run, subject_code=run.session.subject.code,
                   stupne={"puvodne": before[:40], "nove": after[:40]})
    return {"errors": [], "rows": None, "changed": changed, "count": len(stages)}


def _stage_texts(stages, setup) -> list[str]:
    """Stupně do auditu: „150 W · tep 135 · laktát 1,4“."""
    from apps.analytics import zones

    out = []
    for s in stages:
        parts = [zones.load_text(s.load, setup["zatizeni"])]
        if s.heart_rate is not None:
            parts.append(f"tep {zones.hr_text(s.heart_rate)}")
        if s.lactate is not None:
            parts.append(f"laktát {_num(s.lactate)}")
        if s.smo2 is not None:
            parts.append(f"SmO2 {_num(s.smo2)}")
        out.append(" · ".join(parts))
    return out


def _stage_rows(run, setup, posted=None) -> list[dict]:
    """Řádky tabulky stupňů: uložené stupně (nebo zapsané s chybou) a pár prázdných navíc."""
    from apps.analytics import zones

    if posted is not None:
        rows = [{key: str(value or "") for key, value in row.items()} for row in posted]
    else:
        decimals = zones.LOADS[setup["zatizeni"]]["decimals"]
        rows = [{"load": zones.cz(s.load, decimals) if decimals else f"{s.load:g}",
                 "heart_rate": "" if s.heart_rate is None else f"{s.heart_rate:g}",
                 "lactate": "" if s.lactate is None else _num(s.lactate),
                 "smo2": "" if s.smo2 is None else _num(s.smo2)}
                for s in run.stages.all()]
    blank = {"load": "", "heart_rate": "", "lactate": "", "smo2": ""}
    return rows + [dict(blank) for _ in range(max(3, 8 - len(rows)))]


def _entry_context(run, *, columns: int | None = None, device: bool = False,
                   stages: dict | None = None) -> dict:
    from apps.analytics import zone_data

    rpe = (questionnaires.questionnaire(questionnaires.RPE, run.session.organization)
           if run.protocol.rpe_after else None)
    answer = questionnaires.rpe_for_run(run) if rpe else None
    context = {
        "run": run,
        "import_zdroje": import_sources([run.protocol], run.session.organization)
        .get(run.protocol_id, []),
        # export k testu jen dokud je prázdný – jinak by vedle ručních hodnot vzniklo druhé provedení
        "ma_hodnoty": Measurement.objects.filter(trial__protocol_run=run).exists(),
        # test, který se neměřil, jde z dne odebrat, dokud je prázdný
        "lze_odebrat": not removal.run_blockers(run),
        "rows": build_grid(run, columns=columns),
        "trials": trial_states(run, columns),
        "rpe_question": rpe.questions.first() if rpe else None,
        "rpe_value": int(answer.value) if answer and answer.value is not None else None,
        "next_run": _next_run(run),
        "device": device,
        # zprávy dne: u oprav hodnot pole „Důvod opravy“ (zapíše se do auditu)
        "zpravy_dne": list(run.session.reports.order_by("-created_at")
                           .values_list("report_number", "status")),
    }
    # stupňovaný test s tréninkovými zónami: stupně, prahy a zóny (apps/analytics/zone_data.py)
    if (setup := zone_data.setup_of(run.protocol)) is not None:
        context["zony_test"] = setup
        context["zony"] = zone_data.run_zones(run)
        context["stupne_radky"] = _stage_rows(run, setup, (stages or {}).get("rows"))
        context["stupne_chyby"] = (stages or {}).get("errors") or []
        context["stupne_ulozeno"] = (stages or {}).get("count") or 0
    if device:
        runs = _session_runs(run.session)
        context["progress"] = [
            {"run": r, "state": ("current" if r.pk == run.pk else
                                 "done" if r.stav == completeness.DONE else
                                 "partial" if r.stav == completeness.PARTIAL else "todo")}
            for r in runs]
        context["position"] = next((i for i, r in enumerate(runs, start=1) if r.pk == run.pk), 0)
    return context


def _in_battery_order(session, runs) -> list:
    """
    Testy v pořadí, v jakém se měří: baterie, se kterou byl den založen; den podle produktů
    v pořadí produktů; jinak baterie sportu a kategorie klienta. Ostatní testy za nimi
    podle názvu.
    """
    from . import selection

    if session.battery_id:
        order = {item.protocol_id: item.order for item in session.battery.items.all()}
    elif order := selection.session_order(session):
        pass
    else:
        battery = planning.battery_for(session.subject)
        order = ({item.protocol_id: item.order for item in battery.items.all()}
                 if battery else {})
    return sorted(runs, key=lambda r: (order.get(r.protocol_id, 10_000), r.protocol.name,
                                       r.started_at or r.created_at, r.pk))


def _battery_note(session) -> str:
    """Baterie dne, když není ta, která klientovi podle sportu a kategorie patří."""
    if not session.battery_id:
        return ""
    default = planning.battery_for(session.subject)
    if default is not None and default.pk == session.battery_id:
        return ""
    battery = session.battery
    if (battery.sport_id != session.subject.sport_id
            and battery.sport.name.lower() not in battery.label.lower()):
        return f"{battery.sport.name}: {battery.label}"
    return battery.label


def _session_runs(session):
    """Měřené testy dne v pořadí, v jakém se zobrazují (a měří), s počtem hodnot a vyplněností."""
    return completeness.annotate(_in_battery_order(
        session, session.protocol_runs.select_related("protocol")
        .exclude(protocol__code__in=planning.DERIVED_PROTOCOLS)
        .annotate(hodnot=Count("trials__measurements"))))


def _next_run(run):
    runs = _session_runs(run.session)
    ids = [r.pk for r in runs]
    if run.pk in ids and ids.index(run.pk) + 1 < len(runs):
        return runs[ids.index(run.pk) + 1]
    return None


def _next_run_url(run, *, device: bool = False) -> str:
    following = _next_run(run)
    if following:
        return reverse("run_device" if device else "run_entry", args=[following.pk])
    return reverse("session_device_done" if device else "session_detail", args=[run.session_id])


def device_url(runs) -> str:
    """Vstup do režimu u přístroje: první nevyplněný test, jinak první test dne."""
    runs = [r for r in runs if r.protocol.code not in planning.DERIVED_PROTOCOLS]
    if not runs:
        return ""
    first = next((r for r in runs if getattr(r, "stav", None) != completeness.DONE), runs[0])
    return reverse("run_device", args=[first.pk])


class ReasonMissing(Exception):
    """Oprava hodnot ze zprávy bez důvodu – nic se neuloží."""


@dataclass
class GridSave:
    saved: int = 0                 # zapsané hodnoty (i beze změny)
    flagged: int = 0               # mimo věrohodný rozsah
    deleted: int = 0
    invalid: list = field(default_factory=list)    # čísla neplatných pokusů
    added: int = 0                 # nové hodnoty
    # opravy už zapsaných dat: změněná a smazaná hodnota, změna platnosti pokusu
    changes: list = field(default_factory=list)
    answers: bool = False          # RPE po testu (pravidla mohou číst odpovědi)

    @property
    def changed(self) -> bool:
        return bool(self.added or self.changes or self.answers)


def _cell_text(metric, trial_number, side, mode, speed, segment) -> str:
    from apps.reports.results import qualifier_label

    label = qualifier_label({"side": side, "mode": mode, "speed": speed, "segment": segment})
    return f"{metric.name}{f' ({label})' if label else ''}, {trial_number}. pokus"


def _num(value) -> str:
    return f"{value:g}".replace(".", ",")


@transaction.atomic
def _save_grid(request, run, *, reason: str = "", require_reason: bool = False,
               report=None) -> GridSave:
    """
    Zapíše mřížku. Opravy už zapsaných hodnot (změna, smazání, platnost pokusu)
    jdou do auditu jako „původně → nově“ i s důvodem opravy. Oprava otevřená
    ze zprávy (``require_reason``) se bez důvodu neuloží (ReasonMissing).
    """
    metrics = {pm.pk: pm.metric
               for pm in run.protocol.protocol_metrics.select_related("metric")}
    before = {(m.trial.number, m.metric_id, m.side, m.mode, m.speed, m.segment): m.value
              for m in Measurement.objects.filter(trial__protocol_run=run).select_related("trial")}
    validity = dict(run.trials.values_list("number", "is_valid"))
    trials: dict[int, Trial] = {}
    result = GridSave()

    for name, raw in request.POST.items():
        parsed = parse_field_name(name)
        if parsed is None:
            continue
        metric = metrics.get(parsed["protocol_metric_id"])
        if metric is None:
            continue
        where = (parsed["side"], parsed["mode"], parsed["speed"], parsed["segment"])
        old = before.get((parsed["trial_number"], metric.pk, *where))
        if not str(raw).strip():
            # Vymazané pole = hodnota pryč. Špatně zapsané číslo tak jde
            # opravit smazáním, ne jen přepsáním.
            removed = Measurement.objects.filter(
                trial__protocol_run=run, trial__number=parsed["trial_number"], metric=metric,
                side=parsed["side"], mode=parsed["mode"], speed=parsed["speed"],
                segment=parsed["segment"]).delete()[0]
            result.deleted += removed
            if removed and old is not None:
                result.changes.append({"co": _cell_text(metric, parsed["trial_number"], *where),
                                       "puvodne": _num(old), "nove": "smazáno"})
            continue
        value = parse_value(raw)
        if value is None:
            continue

        number = parsed["trial_number"]
        if number not in trials:
            trials[number], _ = Trial.objects.get_or_create(protocol_run=run, number=number)

        quality = (Measurement.Quality.OK if metric.is_plausible(value)
                   else Measurement.Quality.OUT_OF_RANGE)
        result.flagged += int(quality != Measurement.Quality.OK)
        result.saved += 1
        if old is not None and value == round(old, metric.decimals):
            # mřížka ukazuje hodnotu zaokrouhlenou; nezměněná se nepřepisuje – hodnota
            # z přístroje si nechá plnou přesnost a do auditu nejde jako oprava
            continue

        Measurement.objects.update_or_create(
            trial=trials[number], metric=metric, side=parsed["side"],
            mode=parsed["mode"], speed=parsed["speed"], segment=parsed["segment"],
            defaults={"value": value, "quality": quality},
        )
        if old is None:
            result.added += 1
        elif old != value:
            result.changes.append({"co": _cell_text(metric, number, *where),
                                   "puvodne": _num(old), "nove": _num(value)})

    if run.protocol.rpe_after and (rpe := questionnaires.questionnaire(
            questionnaires.RPE, run.session.organization)):
        if answers := questionnaires.parse_answers(rpe, request.POST):
            questionnaires.save(run.session, rpe, answers, run=run,
                                source=QuestionnaireResponse.Source.OPERATOR)
            result.answers = True

    result.invalid = apply_trial_states(run, request.POST)
    for number, is_valid in run.trials.values_list("number", "is_valid"):
        if number in validity and validity[number] != is_valid:
            result.changes.append({"co": f"{number}. pokus",
                                   "puvodne": "platný" if validity[number] else "neplatný",
                                   "nove": "platný" if is_valid else "neplatný"})
    if require_reason and result.changes and not reason:
        raise ReasonMissing   # transakce se vrátí – nic se nezapíše
    detail = {"hodnot": result.saved, "smazano": result.deleted,
              "neplatne_pokusy": result.invalid}
    if result.changes:
        detail["zmeny"] = result.changes[:100]
        if reason:
            detail["duvod_opravy"] = reason
        if report is not None:
            detail["oprava_ze_zpravy"] = report.report_number
    record(request, AuditLog.Action.UPDATE, run, subject_code=run.session.subject.code, **detail)
    # Nové hodnoty CMJ nebo IMTP mění i odvozené ukazatele (DSI).
    from apps.analytics.derived import recompute

    recompute(run.session)
    return result
