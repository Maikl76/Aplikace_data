"""Přihlášení ve dvou krocích: heslo, pak kód z telefonu (apps/core/two_factor.py)."""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render, resolve_url
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters

from . import entrance, two_factor
from .audit import record
from .forms import LoginForm
from .models import AuditLog


class LoginView(auth_views.LoginView):
    """
    Přihlášení heslem. Kde se chce kód z telefonu, heslo samo nestačí: účet s nastaveným
    kódem pokračuje na jeho zadání a přihlásí se až po něm. Účet bez kódu se přihlásí jen
    tam, kde si ho smí nastavit (laboratoř, zkušební provoz) – a dál než k nastavení
    ho nepustí EntranceMiddleware.
    """

    template_name = "registration/login.html"
    authentication_form = LoginForm

    def form_valid(self, form):
        user = form.get_user()
        if two_factor.enforced() and not two_factor.exempt(user):
            if two_factor.is_set(user):
                two_factor.remember_pending(self.request, user, user.backend,
                                            self.get_redirect_url())
                return redirect("two_factor_verify")
            if not two_factor.may_set_up_here():
                form.add_error(None, two_factor.NO_DEVICE_OUTSIDE)
                return self.form_invalid(form)
        return super().form_valid(form)


def _next(request, url: str) -> str:
    if url and url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()},
                                               require_https=request.is_secure()):
        return url
    return resolve_url(settings.LOGIN_REDIRECT_URL)


@never_cache
@sensitive_post_parameters("kod")
def verify(request):
    """Druhý krok: kód z telefonu. Teprve po něm se účet přihlásí."""
    waiting = two_factor.pending_login(request)
    if waiting is None:
        messages.warning(request, "Přihlášení vypršelo. Zadejte prosím heslo znovu.")
        return redirect("login")
    user, backend, next_url = waiting
    error = ""
    if request.method == "POST":
        ok, error = two_factor.check(user, request.POST.get("kod"))
        if ok:
            request.session.pop(two_factor.PENDING_KEY, None)
            login(request, user, backend=backend)
            two_factor.mark_verified(request)
            return redirect(_next(request, next_url))
    return render(request, "registration/overeni.html",
                  {"error": error, "account": user}, status=400 if error else 200)


@never_cache
@sensitive_post_parameters("kod", "heslo")
@login_required
def setup(request):
    """Můj účet → Kód z telefonu: nastavit (QR kód a potvrzení prvním kódem), zrušit."""
    user = request.user
    if not two_factor.offered() or two_factor.exempt(user):
        return redirect("my_account")
    here = two_factor.may_set_up_here()
    error = ""
    if request.method == "POST":
        action = request.POST.get("akce", "")
        if not here:
            error = ("Kód z telefonu se nastavuje a ruší z počítače v laboratoři "
                     "(Můj účet → Kód z telefonu).")
        elif action in ("zacit", "zrusit") and not user.check_password(
                request.POST.get("heslo", "")):
            error = "Heslo nesedí. Nastavení kódu je chráněné heslem k účtu."
        elif action == "zacit":
            two_factor.start(user)
            return redirect("two_factor_setup")
        elif action == "potvrdit":
            ok, error = two_factor.check(user, request.POST.get("kod"), confirming=True)
            if ok:
                two_factor.mark_verified(request)
                record(request, AuditLog.Action.UPDATE, user, kolega=user.get_username(),
                       akce="kód z telefonu nastaven")
                messages.success(request, "Kód z telefonu je nastavený. Při přihlášení "
                                          "z internetu ho teď aplikace bude chtít.")
                return redirect("two_factor_setup")
        elif action == "zahodit":
            if two_factor.pending(user) is not None:
                two_factor.cancel(user)
            return redirect("two_factor_setup")
        elif action == "zrusit":
            if two_factor.cancel(user):
                request.session.pop(two_factor.VERIFIED_KEY, None)
                record(request, AuditLog.Action.UPDATE, user, kolega=user.get_username(),
                       akce="kód z telefonu zrušen")
                messages.success(request, "Kód z telefonu je zrušený.")
            return redirect("two_factor_setup")
    waiting = two_factor.pending(user)
    secret = two_factor.secret_of(waiting) if waiting is not None else ""
    return render(request, "core/dvoufaktor.html", {
        "device": two_factor.device(user), "waiting": waiting, "here": here, "error": error,
        "secret": two_factor.spaced(secret),
        "qr": two_factor.qr_svg(two_factor.uri(user, secret)) if secret else "",
        "required": two_factor.enforced(), "outer": entrance.is_outer(),
        "must": two_factor.enforced() and not two_factor.verified(request),
        "lock_minutes": two_factor.LOCK_MINUTES, "max_failures": two_factor.MAX_FAILURES,
    }, status=400 if error else 200)
