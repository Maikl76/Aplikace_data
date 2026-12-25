from django.urls import path

from . import device_views, views

urlpatterns = [
    path("", views.import_list, name="import_list"),
    path("nahrat/", views.import_upload, name="import_upload"),
    path("ulozene/", views.import_saved, name="import_saved"),
    path("dalsi/", views.import_more, name="import_more"),
    path("<int:pk>/", views.import_detail, name="import_detail"),
    path("<int:pk>/ulozit/", views.import_commit, name="import_commit"),
    path("<int:pk>/vratit/", views.import_undo, name="import_undo"),
    path("<int:pk>/znovu/", views.import_restage, name="import_restage"),
    path("<int:pk>/zrusit/", views.import_cancel, name="import_cancel"),
    path("<int:pk>/predat/", views.import_hand_over, name="import_hand_over"),
    # přístroje a soubory k vysvětlení: nastavení testů, i bez oprávnění importovat (middleware)
    path("pristroje/", device_views.device_list, name="device_list"),
    path("pristroje/novy/", device_views.device_new, name="device_new"),
    path("pristroje/novy/sloupce/", device_views.device_columns, name="device_columns"),
    path("pristroje/soubor/<int:pk>/", device_views.import_explain, name="import_explain"),
    path("pristroje/<int:pk>/", device_views.device_edit, name="device_edit"),
    path("pristroje/<int:pk>/ukazka/", device_views.device_sample, name="device_sample"),
    path("pristroje/<int:pk>/smazat/", device_views.device_delete, name="device_delete"),
]
