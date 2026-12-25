"""
Ukázkový stav pro průvodce genetikou – jen pro dočasnou databázi, kterou
založí demo/navod/vyrobit.sh (smyšlení sportovci, smyšlené účty).

Předpoklad: bootstrap_demo a nacist_navrhy_karet už proběhly. Skript založí
účty, které v průvodci vystupují, připraví stav pro kapitolu $NAVOD_KAPITOLA
a do souboru $NAVOD_CILE zapíše cíle, na které se kapitoly
(apps/genetics/navod/*.json) odkazují v adresách, např. {"gen_dalsi": 8}.

Heslo účtů je náhodné pro každé spuštění ($NAVOD_HESLO) – databáze po
vyrobení snímků a videa zaniká.
"""

import json
import os

from django.http import QueryDict
from django.utils import timezone

from apps.core import access
from apps.core.models import Organization, Role, User
from apps.genetics import answers, clients, gene_setup, notation, services
from apps.genetics.models import Domain, GeneVariant
from apps.subjects.models import Subject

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
# metodička smí texty navrhovat (Kolegové → Přístup), potvrzuje je garant
methodologist = account("metodicka", "Marta", "Smyšlená", Role.METHODOLOGIST)
for domain in Domain.objects.all():
    domain.guarantors.set([guarantor])
    domain.card_editors.set([methodologist])


def answer(variant, keys=answers.KEYS):
    """Garant potvrdí odpovědi tak, jak jsou připravené."""
    for key in keys:
        start = gene_setup.base(answers.live(variant), key)
        post = QueryDict(mutable=True)
        if key == answers.ADVICE:
            post.setlist("doporuceni", [str(n) for n, row in enumerate(start["doporuceni"])
                                        if row["pouzit"]])
        gene_setup.save(variant, guarantor, key, post)


genes = list(GeneVariant.objects.filter(is_active=True).order_by("order"))
panel = notation.panel_of(admin)
panel.provider = "Ukázková laboratoř"
panel.save()

if KAPITOLA != "priprava":
    for item in notation.items(panel):
        form = (notation.forms(item.variant)[0] if notation.is_ambiguous(item.variant)
                else notation.current(item))
        notation.confirm(item, form, by=guarantor)

if KAPITOLA == "geny":
    done, proposed, following, last_question, *_ = genes
    answer(done)
    answer(proposed)
    limits = gene_setup.base(answers.live(proposed), answers.LIMITS)["text"]
    gene_setup.propose(proposed, answers.LIMITS, {
        "text": limits + " Rozhoduje hlavně trénink."}, by=methodologist)
    answer(following, [answers.DOES])
    answer(last_question, [answers.DOES, answers.MEANS, answers.LIMITS])
    targets.update({"gen_hotovy": done.pk, "gen_navrh": proposed.pk, "gen_dalsi": following.pk,
                    "gen_doporuceni": last_question.pk})

if KAPITOLA == "klient":
    for gene in genes:
        answer(gene)
    adults = [s for s in Subject.objects.filter(organization=org).order_by("code")
              if not services.consent_state(s).blocked_reason]
    new, waiting, ready = adults[:3]
    clients.add(lab, new)
    today = timezone.localdate()
    for subject in (waiting, ready):
        services.grant_consent(subject, by=lab, note="ukázka – fiktivní souhlas pro průvodce")
    services.record_sample(
        ready, panel, by=lab, verified=True,
        data={"provider": panel.provider, "external_reference": "UKÁZKA 1",
              "reported_on": today},
        genotypes={item.variant_id: notation.writes(item)[n % 3][1]
                   for n, item in enumerate(notation.items(panel))})
    clients.set_goal(ready, "vytrvalost", by=lab)
    targets.update({"klient_novy": new.pk, "klient_vysledek": waiting.pk,
                    "klient_zprava": ready.pk})

with open(os.environ["NAVOD_CILE"], "w", encoding="utf-8") as out:
    json.dump(targets, out)
print(f"Průvodce ({KAPITOLA or 'bez kapitoly'}): ukázkový stav připraven.")
