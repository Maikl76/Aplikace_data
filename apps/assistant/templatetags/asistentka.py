"""Značky šablon asistentky: nastavení hlasu pro prohlížeč."""

from django import template
from django.urls import reverse

from apps.assistant import voice

register = template.Library()


@register.simple_tag
def hlas() -> dict:
    """
    Jak je hlas nastavený (pro tlačítko asistentky a skript v prohlížeči). Prázdný slovník,
    když je hlas vypnutý – stránka pak o hlasu nic neobsahuje.
    """
    stt = voice.stt_mode()
    if stt == "off":
        return {}
    return {"prepis": stt, "cteni": voice.tts_mode(),
            "url": reverse("assistant_voice"), "cteni_url": reverse("assistant_speak"),
            "stav_url": reverse("assistant_voice_status")}
