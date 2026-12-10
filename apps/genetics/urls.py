from django.urls import path

from apps.rules.setup_views import rule_genetics

from . import card_wizard, domain_views, interaction_views, review_views, setup_views, views

urlpatterns = [
    path("", views.home, name="genetics_home"),
    path("vyzkum/export/", views.research_export, name="genetics_research_export"),
    path("navod/", setup_views.guide, name="genetics_guide"),
    path("navod/<slug:slug>/", setup_views.guide_chapter, name="genetics_guide_chapter"),
    path("nastaveni/garanti/", setup_views.setup_guarantors, name="genetics_setup_guarantors"),
    path("nastaveni/oblasti/nova/", domain_views.domain_edit, name="genetics_domain_new"),
    path("nastaveni/oblasti/<int:pk>/", domain_views.domain_edit, name="genetics_domain_edit"),
    path("nastaveni/karty/", setup_views.setup_cards, name="genetics_setup_cards"),
    path("nastaveni/panel/", setup_views.setup_panel, name="genetics_setup_panel"),
    path("nastaveni/mereni/", views.measurement_mode_set, name="genetics_measurement_mode"),
    path("revize/", review_views.overview, name="genetics_review"),
    path("revize/karta/<int:pk>/", review_views.task_view, name="genetics_review_task"),
    path("revize/karta/<int:pk>/souhrn/", review_views.summary, name="genetics_review_summary"),
    path("revize/karta/<int:pk>/vratit-rozhodnuti/", review_views.undo,
         name="genetics_review_undo"),
    path("interakce/", interaction_views.interaction_list, name="genetics_interactions"),
    path("interakce/nova/", interaction_views.interaction_edit, name="genetics_interaction_new"),
    path("interakce/<int:pk>/", interaction_views.interaction_edit,
         name="genetics_interaction_edit"),
    path("interakce/<int:pk>/smazat/", interaction_views.interaction_delete,
         name="genetics_interaction_delete"),
    path("karta/nova/", card_wizard.card_new, name="genetics_card_new"),
    path("karta/<int:pk>/upravit/", card_wizard.card_wizard, name="genetics_card_edit"),
    path("karta/<int:pk>/upravit/<slug:krok>/", card_wizard.card_step, name="genetics_card_step"),
    path("karta/<int:pk>/", views.card, name="genetics_card"),
    path("karta/<int:pk>/akce/", views.card_action, name="genetics_card_action"),
    path("sportovec/<int:pk>/", views.subject, name="genetics_subject"),
    path("sportovec/<int:pk>/akce/", views.subject_action, name="genetics_subject_action"),
    path("sportovec/<int:pk>/dotaznik/", views.questionnaire, name="genetics_questionnaire"),
    path("sportovec/<int:pk>/zprava/", views.report_create, name="genetics_report_create"),
    # pravidlo souvislosti s genotypem: schválení garantem dotčené oblasti
    path("pravidla/<int:pk>/", rule_genetics, name="rule_genetics"),
]
