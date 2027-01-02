from django.urls import path
from django.views.generic import RedirectView

from . import battery_views as views
from . import product_views, protocol_views, result_views, sport_views, zone_views

urlpatterns = [
    # Sekce se dřív jmenovala Sporty a testy; adresy /sporty/ zůstaly (pravidla přístupu,
    # záložky v prohlížečích). Články byly dřív tady – staré odkazy dál fungují.
    path("clanky/", RedirectView.as_view(url="/clanky/", query_string=True)),
    path("clanky/<path:rest>", RedirectView.as_view(url="/clanky/%(rest)s", query_string=True)),
    path("", views.sport_list, name="sport_list"),
    path("testy/", protocol_views.test_list, name="test_list"),
    path("testy/novy/", protocol_views.test_new, name="test_new"),
    path("produkty/", product_views.products, name="products"),
    path("produkty/<slug:code>/", product_views.product_detail, name="product_detail"),
    # čtyři otázky u výsledku (docs/metodika.md)
    path("vysledky/<int:pk>/", result_views.result_setup_view, name="result_setup"),
    # dřív Testy → Druhy testů – staré odkazy vedou na Produkty
    path("testy/druhy/", RedirectView.as_view(pattern_name="products"), name="test_kinds"),
    path("testy/z-exportu/", protocol_views.test_from_export, name="test_from_export"),
    path("testy/<int:pk>/", protocol_views.test_edit, name="test_edit"),
    path("testy/<int:pk>/zony/", zone_views.test_zones, name="test_zones"),
    path("<int:pk>/", sport_views.sport_detail, name="sport_detail"),
    path("<int:sport_pk>/baterie/", views.battery_add, name="battery_add"),
    path("<int:sport_pk>/sezona/", views.sport_season, name="sport_season"),
    path("<int:pk>/smazat/", views.sport_delete, name="sport_delete"),
    path("baterie/<int:pk>/smazat/", views.battery_delete, name="battery_delete"),
    path("baterie/<int:pk>/opakovani/", views.battery_interval, name="battery_interval"),
    path("baterie/<int:pk>/pridat/", views.battery_item_add, name="battery_item_add"),
    path("polozka/<int:pk>/odebrat/", views.battery_item_remove, name="battery_item_remove"),
    path("polozka/<int:pk>/<str:direction>/", views.battery_item_move, name="battery_item_move"),
]
