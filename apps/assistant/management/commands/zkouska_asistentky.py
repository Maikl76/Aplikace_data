"""
Změří, jak asistentka hledá v nápovědě – na zkušebních otázkách (apps.assistant.trial_questions).

    python manage.py zkouska_asistentky              hledání podle slov, všechny sady
    python manage.py zkouska_asistentky --model      situační sada i s výběrem jazykovým modelem
    python manage.py zkouska_asistentky --vypis      vypíše i otázky, kde správná pasáž není první

Nic neukládá. S ``--model`` se modelu posílají jen zkušební otázky a znění častých otázek
z nápovědy (u každé otázky, kde si hledání podle slov není jisté, jedno krátké volání).
"""

from django.core.management.base import BaseCommand

from apps.assistant import trial
from apps.assistant.trial_questions import SETS

NAMES = {"ladici": "ladicí", "kontrolni": "kontrolní", "cerstva": "čerstvá",
         "situacni": "situační"}


class Command(BaseCommand):
    help = "Změří hledání asistentky v nápovědě na zkušebních otázkách (volitelně i s modelem)."

    def add_arguments(self, parser):
        parser.add_argument("--sada", choices=[*SETS, "vse"], default=None,
                            help="Která sada (výchozí: všechny; s --model jen situační).")
        parser.add_argument("--model", action="store_true",
                            help="Kde si hledání není jisté, nechat vybrat jazykový model.")
        parser.add_argument("--vypis", action="store_true",
                            help="Vypsat otázky, u kterých správná pasáž není první.")

    def handle(self, *args, **options):
        from apps.reports import llm
        from apps.reports.ai_models import default_model

        chosen = options["sada"] or ("situacni" if options["model"] else "vse")
        names = list(SETS) if chosen == "vse" else [chosen]
        self.stdout.write("Hledání podle slov (tak odpovídá asistentka bez jazykového modelu):")
        for name in names:
            self._row(name, trial.measure(SETS[name]), options["vypis"] and not options["model"])
        if not options["model"]:
            return
        if not llm.is_enabled():
            self.stdout.write("\nS modelem měřit nejde: "
                              + (llm.blocked_reason() or "jazykový model není zapnutý."))
            return
        self.stdout.write(f"\nS výběrem časté otázky modelem ({default_model()}):")
        for name in names:
            self._row(name, trial.measure(SETS[name], model=True), options["vypis"])

    def _row(self, name: str, result, listing: bool) -> None:
        line = (f"  {NAMES[name]:<10} {result.total:>3} otázek · první {result.share(result.first):>3} % "
                f"· do tří {result.share(result.top3):>3} % · nic {result.nothing}")
        if result.calls:
            line += (f" · model vybíral {result.calls}× "
                     f"(průměrně {result.seconds / result.calls:.1f} s)")
        self.stdout.write(line)
        if listing:
            for text, place, headings in result.misses:
                self.stdout.write(f"    [{place or '–'}] {text}")
                for heading in headings:
                    self.stdout.write(f"          {heading[:90]}")
