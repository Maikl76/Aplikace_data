"""
Ukázkový stav pro průvodce genetikou – jen pro dočasnou databázi, kterou
založí demo/navod/vyrobit.sh (smyšlení sportovci, smyšlené účty).

Předpoklad: bootstrap_demo, nacist_navrhy_karet, nacist_clanky a
ukazkova_genetika už proběhly. Skript založí účty, které v průvodci
vystupují, připraví stav pro kapitolu $NAVOD_KAPITOLA a do souboru
$NAVOD_CILE zapíše cíle, na které se kapitoly (apps/genetics/navod/*.json)
odkazují v adresách, např. {"karta_cyp1a2": 8}.

Heslo účtů je náhodné pro každé spuštění ($NAVOD_HESLO) – databáze po
vyrobení snímků a videa zaniká.
"""

import json
import os

from django.core.management import call_command
from django.utils import timezone

from apps.core import access
from apps.core.models import Organization, Role, User
from apps.genetics import review, services
from apps.genetics.models import Domain, GeneCard, GeneticSample, ReviewProposal
from apps.subjects.models import Consent, Subject

PASSWORD = os.environ["NAVOD_HESLO"]
KAPITOLA = os.environ.get("NAVOD_KAPITOLA", "")
org = Organization.objects.order_by("pk").first()
targets = {}


def account(username, first, last, role, **grants):
    user, _ = User.objects.get_or_create(username=username, defaults={
        "organization": org, "role": role, "first_name": first, "last_name": last})
    user.set_password(PASSWORD)
    user.save()
    access.grant(user, configured=True, all_sports=True, names=True, genetics=True, **grants)
    return user


admin = account("spravce", "Eva", "Ukázková", Role.ADMIN, reports_release=True)
lab = account("laborantka", "Jana", "Příkladová", Role.LAB, reports_release=True)
guarantor = account("garant", "Karel", "Vzorový", Role.METHODOLOGIST)
# genové karty připravuje metodička, kterou správce pro oblasti určil (Kolegové → Přístup)
methodologist = account("metodicka", "Marta", "Smyšlená", Role.METHODOLOGIST)
for domain in Domain.objects.all():
    domain.guarantors.add(guarantor)
    domain.card_editors.add(methodologist)


def draft(rsid):
    return GeneCard.objects.get(variant__rsid=rsid, status=GeneCard.Status.DRAFT)


def task(card, key):
    found = review.find(review.tasks_for(card), key)
    if found is None:
        raise SystemExit(f"{card}: úkol {key} chybí – změnil se obsah karty v katalog/karty?")
    return found


# --- ACTN3: revizní záznamy rozhodnuté (texty v0.2 nic nevyvozují z genotypu) ------------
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
    review.act(actn3, first, decision, user=methodologist, note=note)
    actn3.refresh_from_db()
problems = services.checklist(actn3).blocking
if problems:
    raise SystemExit(f"ACTN3 nejde poslat garantovi: {[p.text for p in problems]}")
if KAPITOLA != "revize":
    # mimo kapitolu o revizi je karta schválená – z ní se píše do zpráv
    services.submit_for_review(actn3)
    services.approve(actn3, by=guarantor)

# --- CYP1A2: rozpracovaná revize (naposledy rozpracovaná – vede na ni Pokračovat) ------
# Text pro AA je vyřešený (postup karty), AC čeká na ruční řešení, k CC je návrh AI.
cyp = draft("rs762551")
review.act(cyp, task(cyp, "text:genotyp:22:client_text"), "overeno", user=methodologist,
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
targets.update({"karta_cyp1a2": cyp.pk, "karta_actn3": actn3.pk, "ukol_guest": guest.key,
                "oblast_vykon": actn3.variant.domain_id})

# --- sportovci ---------------------------------------------------------------------------
# Se vzorkem (ukazkova_genetika: souhlas a neověřený vzorek) a dospělý bez souhlasu.
sample = GeneticSample.objects.select_related("subject").order_by("subject__code").first()
subject = sample.subject
no_consent = next(s for s in Subject.objects.filter(organization=org, genetic_samples__isnull=True)
                  .order_by("code") if not services.consent_state(s).blocked_reason)
targets.update({"sportovec": subject.pk, "sportovec_bez_souhlasu": no_consent.pk})


def verified_with_questionnaire(sample):
    from apps.measurements import questionnaires

    if sample.status != GeneticSample.Status.VERIFIED:
        services.verify_sample(sample, by=lab)
    q = questionnaires.questionnaire("genetika")
    sport = sample.subject.sport.name.lower() if sample.subject.sport_id else "běh"
    values = questionnaires.parse_answers(q, {
        "q_hlavni_sport": sport, "q_zamereni": "vykonnostni", "q_cil": "vytrvalost",
        "q_cil_upresneni": "lépe zvládat dlouhou zátěž", "q_vykonovy_profil": "vytrvalost",
        "q_kofein_ucinek": "pozitivni", "q_unava": "5", "q_kofein_zdroje": ["kava"]})
    questionnaires.save_standalone(sample.subject, q, values, source="sportovec")


if KAPITOLA == "zprava":
    from apps.genetics import report as genetics_report
    from apps.reports.models import Audience

    verified_with_questionnaire(sample)
    report = genetics_report.build_draft(sample, user=lab, audience=Audience.ATHLETE)
    targets.update({"zprava": report.pk})

if KAPITOLA == "vyzkum":
    # šest smyšlených dospělých se souhlasem s genetikou i výzkumem a ověřeným vzorkem
    call_command("ukazkova_genetika", pocet=6, verbosity=0)
    for s in GeneticSample.objects.select_related("subject"):
        if s.status != GeneticSample.Status.VERIFIED:
            services.verify_sample(s, by=lab)
        Consent.objects.get_or_create(subject=s.subject, scope=Consent.Scope.RESEARCH, defaults={
            "granted_on": timezone.localdate(), "note": "ukázka – fiktivní souhlas pro průvodce"})

with open(os.environ["NAVOD_CILE"], "w", encoding="utf-8") as out:
    json.dump(targets, out)
print(f"Průvodce ({KAPITOLA or 'bez kapitoly'}): ukázkový stav připraven.")
