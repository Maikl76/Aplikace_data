"""
Metodika testování → Kdo za co odpovídá: souhrnný seznam – druhy testů a sporty
(a genetické oblasti a knihovna článků, kdo je vidí), kdo za ně odpovídá a co chybí,
v pořadí postupů metodika testu a metodika sportu (apps/catalog/responsibility.py,
docs/odpovednosti.md). Jen čtení – nic se tu nemění.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from apps.core import access, entrance

from . import responsibility


@login_required
def responsibilities(request):
    user = request.user
    if user.organization is None:
        messages.error(request, "Účet nemá pracoviště – přiřadí ho superuživatel v administraci.")
        return redirect("workplace")
    data = responsibility.overview(user, outer=entrance.is_outer())
    mine = request.GET.get("moje") == "1"
    shown = responsibility.only_mine(data) if mine else data
    return render(request, "catalog/responsibilities.html", {
        "tab": "odpovednosti", "data": shown, "mine": mine,
        "todo": data["todo"], "nobody": data["nobody"],
        "test_steps": responsibility.test_lane(user, data["kinds"]),
        "sport_steps": responsibility.sport_lane(user, data["sports"]),
        "is_admin": access.manage(user),
        "may_colleagues": access.manage(user) and entrance.url_visible("/kolegove/"),
    })
