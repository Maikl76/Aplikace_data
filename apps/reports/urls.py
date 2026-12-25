from django.urls import path

from . import adjust_views, edit_views, team_views, views

urlpatterns = [
    # tři místa: K vydání, Vydané, Další nastavení
    path("", edit_views.waiting_list, name="report_list"),
    path("vydane/", edit_views.archive, name="report_archive"),
    path("dalsi/", edit_views.more, name="report_more"),
    path("odlozit/<int:session_pk>/", edit_views.postpone, name="report_postpone"),
    path("vratit/<int:session_pk>/", edit_views.bring_back, name="report_bring_back"),
    path("odlozit-starsi/", edit_views.postpone_older, name="report_postpone_older"),
    path("ai/", views.ai_settings, name="ai_settings"),
    path("<int:pk>/zkusit-model/", views.ai_try, name="ai_try"),
    path("<int:pk>/hodnoceni/", views.report_rate, name="report_rate"),
    path("<int:pk>/pise/", views.report_writing, name="report_writing"),
    path("<int:pk>/napsat-znovu/", views.report_rewrite, name="report_rewrite"),
    path("z-mereni/<int:session_pk>/", edit_views.report_create, name="report_create"),
    path("za-obdobi/<int:subject_pk>/", views.report_period_create, name="report_period_create"),
    path("<int:pk>/", views.report_detail, name="report_detail"),
    path("<int:pk>/navrh-doporuceni/", views.report_suggest, name="report_suggest"),
    path("<int:pk>/nahled/", views.report_preview, name="report_preview"),
    path("<int:pk>/skladba/", views.report_compose, name="report_compose"),
    path("<int:pk>/upravit-cast/", adjust_views.report_adjust, name="report_adjust"),
    path("<int:pk>/skladba/navrh/", views.report_proposal_status, name="report_proposal_status"),
    path("<int:pk>/vydat/", edit_views.report_release, name="report_release"),
    path("<int:pk>/predat/", views.report_deliver, name="report_deliver"),
    path("<int:pk>/upozornit/", views.report_notify, name="report_notify"),
    path("<int:pk>/nova-verze/", views.report_supersede, name="report_supersede"),
    path("<int:pk>/smazat/", views.report_delete, name="report_delete"),
    path("<int:pk>/stahnout-z-obehu/", views.report_withdraw, name="report_withdraw"),
    path("<int:pk>/pdf/", views.report_pdf, name="report_pdf"),
    # týmová zpráva pro trenéra
    path("tymove/nova/", team_views.team_report_create, name="team_report_create"),
    path("tymove/<int:pk>/", team_views.team_report_detail, name="team_report_detail"),
    path("tymove/<int:pk>/skladba/", team_views.team_report_compose, name="team_report_compose"),
    path("tymove/<int:pk>/nahled/", team_views.team_report_preview, name="team_report_preview"),
    path("tymove/<int:pk>/vydat/", team_views.team_report_release, name="team_report_release"),
    path("tymove/<int:pk>/stahnout-z-obehu/", team_views.team_report_withdraw,
         name="team_report_withdraw"),
]
