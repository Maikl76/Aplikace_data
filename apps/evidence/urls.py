from django.urls import path

from . import finding_views, insight_views, justification_views, norm_views, views

urlpatterns = [
    path("", views.article_list, name="article_list"),
    path("novy/", views.article_new, name="article_new"),
    path("z-pdf/", views.article_from_pdf, name="article_from_pdf"),
    path("z-doi/", views.article_from_doi, name="article_from_doi"),
    path("poznatky/", insight_views.insight_list, name="insight_list"),
    path("poznatky/navrhy-ai/<int:pk>/stav/", insight_views.insight_ai_state,
         name="insight_ai_state"),
    # co jsme v článku našli (Použít / Upravit / Nepoužít); <pk>/ jsou Podrobnosti článku
    path("<int:pk>/nalezy/", finding_views.article_findings, name="article_findings"),
    path("<int:pk>/", views.article_edit, name="article_edit"),
    path("<int:pk>/stav/", views.article_status, name="article_status"),
    path("<int:pk>/ai/", views.article_ai_state, name="article_ai_state"),
    path("<int:pk>/pdf/", views.article_pdf, name="article_pdf"),
    path("<int:pk>/pravidla-a-poznatky/", views.article_proposals, name="article_proposals"),
    path("<int:pk>/normy/", norm_views.article_norm, name="article_norm"),
    path("<int:pk>/normy/graf/", norm_views.article_graph, name="article_graph"),
    path("<int:pk>/zduvodneni/", justification_views.article_justification,
         name="article_justification"),
    path("zduvodneni/<int:pk>/rozhodnout/", justification_views.justification_decide,
         name="justification_decide"),
    path("<int:pk>/pravidla-a-poznatky/stav/", views.article_proposals_state,
         name="article_proposals_state"),
]
