"""
Ukázkový stav pro průvodce genetikou – jen pro dočasnou databázi, kterou
založí demo/navod/vyrobit.sh (smyšlení sportovci, smyšlené účty).

Předpoklad: bootstrap_demo, nacist_navrhy_karet, nacist_clanky a
ukazkova_genetika už proběhly. Skript založí účty, které v průvodci
vystupují, rozpracuje revizi karet a do souboru $NAVOD_CILE zapíše cíle,
na které se odkazují kapitoly (apps/genetics/navod/*.json), např.
{"karta_cyp1a2": 8}.

Heslo účtů je náhodné pro každé spuštění ($NAVOD_HESLO) – databáze po
vyrobení snímků a videa zaniká.
"""

import json
import os

from apps.core import access
from apps.core.models import Organization, Role, User
from apps.genetics import review, services
from apps.genetics.models import Domain, GeneCard, ReviewProposal

PASSWORD = os.environ["NAVOD_HESLO"]
org = Organization.objects.order_by("pk").first()


def account(username, first, last, role, **grants):
    user, _ = User.objects.get_or_create(username=username, defaults={
        "organization": org, "role": role, "first_name": first, "last_name": last})
    user.set_password(PASSWORD)
    user.save()
    access.grant(user, configured=True, all_sports=True, names=True, genetics=True, **grants)
    return user


admin = account("spravce", "Eva", "Ukázková", Role.ADMIN)
lab = account("laborantka", "Jana", "Příkladová", Role.LAB)
guarantor = account("garant", "Karel", "Vzorový", Role.METHODOLOGIST)
for domain in Domain.objects.all():
    domain.guarantors.add(guarantor)


def draft(rsid):
    return GeneCard.objects.get(variant__rsid=rsid, status=GeneCard.Status.DRAFT)


def task(card, key):
    found = review.find(review.tasks_for(card), key)
    if found is None:
        raise SystemExit(f"{card}: úkol {key} chybí – změnil se obsah karty v katalog/karty?")
    return found


# --- ACTN3: revizní záznamy rozhodnuté, karta připravená k odeslání garantovi ------------
# Texty v0.2 (nic nevyvozují z genotypu) se přijmou, ostatní záznamy podle zadání.
ACTN3_DECISIONS = {
    "Biologická funkce – pro klienta": (
        "accepted", "Text v0.2 nevyvozuje výkon z genotypu – odpovídá omezení interpretace."),
    "Interpretace genotypu CC": (
        "accepted", "Text v0.2 odpovídá zdrojům karty [S3, S4] a nic neslibuje."),
    "Interpretace genotypu CT": (
        "accepted", "Text v0.2 neprokazuje vyvážený profil – posouzení nechává na měření."),
    "Interpretace genotypu TT": (
        "accepted", "Text v0.2 odpovídá zdrojům karty [S1, S2, S4] a nic neslibuje."),
    "Revizní záznamy z podkladů": (
        "accepted", "Čtyři záznamy rozhodnuty – přijaty texty v0.2."),
    "Frekvence genotypů": (
        "rejected", "Frekvence bez souboru a zdroje nepřebíráme – pole zůstává prázdné."),
    "Scénáře z dotazníku": (
        "rejected", "Scénáře zůstávají vypnuté – texty jsou pro všechny genotypy stejné."),
    "Interakce ACE a AMPD1": (
        "accepted", "Potvrzeno: interakce zůstává hypotézou mimo pravidla, ve zprávě se nepoužije."),
}
actn3 = draft("rs1815739")
for _ in range(30):
    pending = [t for t in review.tasks_for(actn3) if t.blocking]
    if not pending:
        break
    first = pending[0]
    if first.title not in ACTN3_DECISIONS:
        raise SystemExit(f"ACTN3: neznámý úkol „{first.title}“ – doplňte rozhodnutí v priprava.py.")
    decision, note = ACTN3_DECISIONS[first.title]
    review.act(actn3, first, decision, user=lab, note=note)
    actn3.refresh_from_db()
problems = services.checklist(actn3).blocking
if problems:
    raise SystemExit(f"ACTN3 nejde poslat garantovi: {[p.text for p in problems]}")

# --- CYP1A2: rozpracovaná revize (naposledy rozpracovaná – vede na ni Pokračovat) ------
# Text pro AA je vyřešený (postup karty), AC čeká na ruční řešení, k CC je návrh AI.
cyp = draft("rs762551")
review.act(cyp, task(cyp, "text:genotyp:22:client_text"), "overeno", user=lab,
           note="S3 (Guest 2018): u AA zlepšil kofein čas 10km časovky při 2 i 4 mg/kg.")

cc = task(cyp, "text:genotyp:24:client_text")
ReviewProposal.objects.update_or_create(card=cyp, task_key=cc.key, defaults={
    "base": cc.base, "status": ReviewProposal.Status.READY, "decision": "upravit",
    "text": ("Byl zjištěn genotyp CC varianty CYP1A2 rs762551. Ve studiích bývá spojován "
             "s pomalejším odbouráváním kofeinu; v jedné studii u vytrvalostních sportovců "
             "(10km cyklistická časovka) vyšší dávka kofeinu (4 mg/kg) u této skupiny výkon "
             "zhoršila [S3]. Neznamená to, že kofein nesmíte. Je to důvod být opatrný "
             "s vyššími dávkami a sledovat, jak na ně reagujete."),
    "justification": ("S3 (Guest 2018, 101 sportovců): u CC prodloužila dávka 4 mg/kg čas "
                      "10km časovky o 13,7 % proti placebu. Nežádoucí účinky (nervozita, "
                      "spánek) S3 neuvádí – věta je proto zúžená na výkon."),
    "labels": ["S3"], "confidence": "vysoka",
    "verify": ("Nežádoucí účinky doplňte jen s jiným zdrojem, který je u genotypu CC "
               "skutečně sledoval."),
    "new_source": {}, "issues": [], "model": "ukázka pro průvodce", "error": ""})

guest = next((t for t in review.tasks_for(cyp) if t.title == "Důkaz E03 – Guest 2018"), None)
if guest is None:
    raise SystemExit("CYP1A2: revizní záznam „Důkaz E03 – Guest 2018“ chybí.")

with open(os.environ["NAVOD_CILE"], "w", encoding="utf-8") as out:
    json.dump({"karta_cyp1a2": cyp.pk, "karta_actn3": actn3.pk, "ukol_guest": guest.key}, out)
print("Průvodce: ukázkový stav připraven.")
