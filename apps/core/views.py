from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import connection
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.measurements.models import Measurement, TestSession
from apps.subjects.models import Subject


@login_required
def dashboard(request):
    """Přehled laboratoře: co je nového a co čeká na mě."""
    from datetime import timedelta

    from django.shortcuts import redirect

    from apps.core.models import Role

    if not request.user.is_superuser:
        if request.user.role == Role.ATHLETE:
            return redirect("portal_home")
        if request.user.role == Role.COACH:
            return redirect("coach_home")

    from apps.ingest.models import ImportBatch
    from apps.subjects.search import names_for

    today = timezone.localdate()
    sessions = TestSession.objects.for_user(request.user)
    recent = list(sessions.select_related("subject", "subject__sport")
                  .prefetch_related("protocol_runs__protocol").order_by("-date", "-pk")[:8])
    names = names_for([s.subject for s in recent], request.user)
    for s in recent:
        s.jmeno = names.get(s.subject_id) or s.subject.code
        s.protokoly = sorted({run.protocol.name for run in s.protocol_runs.all()})

    from apps.reports import waiting

    waits = waiting.count(request.user)      # kdo čeká na zprávu – jako Zprávy → K vydání

    from apps.core import access

    objednavky = []
    if access.can(request.user, "bookings"):
        from apps.booking.models import BookingRequest

        objednavky = list(BookingRequest.objects.for_user(request.user)
                          .filter(status=BookingRequest.Status.NEW)
                          .select_related("slot").order_by("slot__start")[:5])

    from apps.core.daily import daily_steps
    from apps.core.middleware import READ_ONLY
    from apps.subjects import retest

    pripominky = None
    if access.can(request.user, "measure"):
        # Jednou denně (pojistka za příkaz udrzba): záloha, úklid, připomínky, stav správci.
        from apps.core import maintenance

        udrzba = maintenance.ensure_today(
            request.user.organization,
            booking_url=retest.booking_link(request.build_absolute_uri("/")))
        pripominky = udrzba.reminders if udrzba is not None else None
    na_rade = retest.due_plans(request.user)
    na_rade_names = names_for([p.subject for p in na_rade[:8]], request.user)
    for p in na_rade[:8]:
        p.jmeno = na_rade_names.get(p.subject.pk) or p.subject.code

    from apps.core import attention
    from apps.measurements import week

    context = {
        "dnes": daily_steps(request.user, waits=waits),
        "tyden": week.overview(request.user, week.monday_of(today), today=today)["days"],
        "may_act": request.user.is_superuser or request.user.role not in READ_ONLY,
        "ceka_na_spravce": attention.items(request.user),
        "rozsah": access.scope_text(request.user),
        "ceka_na_pristup": access.waiting(request.user),
        "objednavky": objednavky,
        "tiles": [
            ("Aktivní klienti", Subject.objects.for_user(request.user)
             .filter(is_active=True).count(), "users"),
            ("Testovací dny za 30 dní", sessions.filter(
                date__gte=today - timedelta(days=30)).count(), "calendar"),
            ("Čeká na zprávu", waits["all"], "file"),
            ("Soubory čekají", ImportBatch.objects.for_user(request.user)
             .filter(status__in=ImportBatch.WAITING).count(), "upload"),
        ],
        "pocet_mereni": Measurement.objects.filter(
            trial__protocol_run__session__in=sessions).count(),
        "posledni_session": recent,
        "na_zpravu": waits["items"][:6],
        "dnes_datum": today,
        "na_rade": na_rade[:8], "na_rade_celkem": len(na_rade), "pripominky_dnes": pripominky,
        "email_enabled": bool(settings.EMAIL_HOST),
    }
    return render(request, "core/dashboard.html", context)


@login_required
def about(request):
    """O aplikaci: co umí, role a návody k ovládání."""
    from django.conf import settings

    from apps.core import access
    from apps.core.models import Role
    from apps.genetics import services as genetics
    from apps.reports import llm

    if request.user.role in (Role.ATHLETE, Role.COACH) and not request.user.is_superuser:
        # klient má vlastní krátkou nápovědu k portálu – návod laboratoře by mu nabízel
        # stránky, které nemůže otevřít
        from apps.booking import services as booking

        return render(request, "portal/napoveda.html", {
            "coach": request.user.role == Role.COACH,
            "booking_url": reverse("booking_form") if booking.enabled() else "",
            "email_enabled": bool(settings.EMAIL_HOST),
        })
    return render(request, "core/about.html", {
        "roles": Role,
        # odkazy na stránky jen pro správce (nebo pro ty, kdo upravují genové karty)
        # se ostatním ukážou jako text – ať nevedou na „nemáte oprávnění“
        "is_admin": access.manage(request.user),
        "may_manage_cards": genetics.may_manage_cards(request.user),
        "llm_enabled": llm.is_enabled(),
        "llm_model": getattr(settings, "LLM_MODEL", ""),
        "llm_info": llm.describe(),
    })


def old_address(request, rest="", new="/"):
    """
    Starší adresa stránky vede na dnešní (Sportovci → Klienti, 12/2026): záložky, odkazy
    v odeslaných e‑mailech a hlavně vytištěné QR karty. Práva hlídá až nová adresa.
    """
    query = request.META.get("QUERY_STRING", "")
    return redirect(new + rest + (f"?{query}" if query else ""),
                    preserve_request=request.method not in ("GET", "HEAD"))


def health(request):
    """
    Kontrola běhu pro hosting. Nekontroluje jen to, že aplikace odpovídá,
    ale i že se dostane k databázi – bez ní je nastartovaná k ničemu.
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return JsonResponse({"stav": "ok", "databaze": "ok"})
    except Exception as exc:
        return JsonResponse(
            {"stav": "chyba", "databaze": f"{type(exc).__name__}"}, status=503,
        )


# --- vlastní účet ----------------------------------------------------------------

@login_required
def my_account(request):
    """
    Můj účet: kdo jsem (jméno, přihlašovací jméno, role) a změna hesla – staré heslo
    a nové dvakrát, stejná pravidla jako při nastavení z odkazu. Po změně zůstane
    tohle přihlášení, ostatní přihlášení účtu (jiný počítač, telefon) se odhlásí.
    Klient a trenér mají totéž v portálu (Účet).
    """
    from django.contrib import messages
    from django.contrib.auth import update_session_auth_hash
    from django.contrib.auth.forms import PasswordChangeForm
    from django.shortcuts import redirect

    from apps.core.audit import record
    from apps.core.forms import FIELD_CSS
    from apps.core.models import AuditLog, Role

    if request.user.role in (Role.ATHLETE, Role.COACH):
        return redirect("portal_account")
    from apps.core import entrance, two_factor

    if entrance.is_outer():
        # Vnější vchod účty neupravuje (ani vlastní heslo) – heslo se mění v laboratoři.
        return render(request, "core/my_account.html", {
            "form": None, "kod_nastaven": two_factor.is_set(request.user)})
    form = PasswordChangeForm(request.user, request.POST or None)
    for name, field in form.fields.items():
        field.widget.attrs.update({"class": FIELD_CSS, "autocomplete": (
            "current-password" if name == "old_password" else "new-password")})
    if request.method == "POST" and form.is_valid():
        form.save()
        update_session_auth_hash(request, form.user)    # tohle přihlášení zůstane
        record(request, AuditLog.Action.UPDATE, request.user,
               kolega=request.user.get_username(), akce="heslo změněno v Můj účet")
        messages.success(request, "Heslo je změněné. Ostatní přihlášení tohoto účtu se "
                                  "odhlásila.")
        return redirect("my_account")
    from django.contrib.auth import password_validation

    min_length = next((getattr(v, "min_length", 0) for v in
                       password_validation.get_default_password_validators()
                       if hasattr(v, "min_length")), 8)
    return render(request, "core/my_account.html", {
        "form": form, "min_length": min_length, "kod_nastaven": two_factor.is_set(request.user)})


def password_setup(request, token):
    """Nastavení hesla z jednorázového odkazu od správce (účty kolegů)."""
    from django.contrib import messages
    from django.contrib.auth import login, logout
    from django.shortcuts import redirect

    from apps.core import colleagues as service
    from apps.core.audit import record
    from apps.core.forms import PasswordSetForm
    from apps.core.models import AuditLog

    account = service.user_from_password_link(token)
    if account is None:
        return render(request, "registration/nastavit_heslo.html", {"invalid": True}, status=410)
    if request.user.is_authenticated and request.user.pk != account.pk:
        logout(request)
    form = PasswordSetForm(account, request.POST or None)
    if request.method == "POST" and form.is_valid():
        service.set_password(account, form.cleaned_data["password1"])
        login(request, account, backend="django.contrib.auth.backends.ModelBackend")
        record(request, AuditLog.Action.UPDATE, account, kolega=account.get_username(),
               akce="heslo nastaveno odkazem")
        messages.success(request, "Heslo je nastavené. Vítejte.")
        return redirect("dashboard")
    return render(request, "registration/nastavit_heslo.html", {"form": form, "account": account})
