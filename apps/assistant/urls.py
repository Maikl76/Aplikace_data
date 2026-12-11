from django.urls import path

from . import views

urlpatterns = [
    path("panel/", views.panel, name="assistant_panel"),
    path("dotaz/", views.ask, name="assistant_ask"),
    path("odpoved/<uuid:token>/", views.answer, name="assistant_answer"),
    path("hodnoceni/<uuid:token>/", views.rate, name="assistant_rate"),
    path("dotazy/", views.questions, name="assistant_questions"),
    path("priklad/<slug:kind>/", views.example, name="assistant_example"),
    path("hlas/", views.voice, name="assistant_voice"),
    path("hlas/cteni/", views.speak, name="assistant_speak"),
    path("hlas/stav/", views.voice_status, name="assistant_voice_status"),
]
