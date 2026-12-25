from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path, re_path

from apps.core import two_factor_views
from apps.core import views as core_views
from apps.measurements import views as measurement_views
from apps.portal import views as portal_views

urlpatterns = [
    path("admin/", admin.site.urls),
    # Přihlášení heslem; kde se chce kód z telefonu (vnější vchod), následuje druhý krok.
    path("ucet/prihlaseni/", two_factor_views.LoginView.as_view(), name="login"),
    path("ucet/overeni/", two_factor_views.verify, name="two_factor_verify"),
    path("ucet/dvoufaktor/", two_factor_views.setup, name="two_factor_setup"),
    path("ucet/odhlaseni/", auth_views.LogoutView.as_view(), name="logout"),
    # Můj účet: změna vlastního hesla (laboratoř; klient a trenér mají Účet v portálu).
    path("ucet/", core_views.my_account, name="my_account"),
    # Založení účtu klienta nebo zákonného zástupce z pozvánky laboratoře.
    path("ucet/pozvanka/<str:token>/", portal_views.register, name="portal_register"),
    path("ucet/odkaz/", portal_views.email_link_request, name="email_link_request"),
    path("ucet/odkaz/<str:token>/", portal_views.email_link, name="email_link"),
    # Nastavení hesla kolegy z jednorázového odkazu od správce (bez e‑mailu).
    path("ucet/nastavit-heslo/<str:token>/", core_views.password_setup, name="password_setup"),
    path("muj/", include("apps.portal.urls")),
    path("trener/", include("apps.portal.coach_urls")),
    path("", include("apps.core.urls")),
    path("klienti/", include("apps.subjects.urls")),
    path("klienti/<int:pk>/vysetreni/", include("apps.external.urls")),
    # adresy z doby, kdy se klient jmenoval sportovec: záložky, e‑maily a vytištěné QR karty
    re_path(r"^sportovci/(?P<rest>.*)$", core_views.old_address, {"new": "/klienti/"}),
    re_path(r"^genetika/sportovec/(?P<rest>.*)$", core_views.old_address,
            {"new": "/genetika/klient/"}),
    path("sporty/", include("apps.catalog.urls")),
    path("testovani/", measurement_views.today, name="today"),
    path("testovani/tyden/", measurement_views.week, name="week"),
    path("testovani/koncepty/", measurement_views.today_drafts, name="today_drafts"),
    path("tym/", measurement_views.team, name="team"),
    path("tym/vychozi/", measurement_views.team_baseline, name="team_baseline"),
    # Dotazník pro klienta na jeho telefonu – bez přihlášení, s podepsaným odkazem.
    path("d/<str:token>/", measurement_views.questionnaire_fill, name="questionnaire_fill"),
    path("mereni/", include("apps.measurements.urls")),
    path("zpravy/", include("apps.reports.urls")),
    path("clanky/", include("apps.evidence.urls")),
    path("genetika/", include("apps.genetics.urls")),
    path("import/", include("apps.ingest.urls")),
    path("objednavky/", include("apps.booking.urls")),
    # Asistentka: panel (co teď, průvodci), dotazy k aplikaci a jejich přehled pro správce.
    path("asistentka/", include("apps.assistant.urls")),
    # Veřejný objednávkový formulář pro klienty – bez přihlášení.
    path("objednavka/", include("apps.booking.public_urls")),
]
