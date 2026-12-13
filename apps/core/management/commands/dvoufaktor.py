"""
Kód z telefonu (druhý krok přihlášení) z příkazové řádky serveru.

    python manage.py dvoufaktor                  # kdo má kód nastavený
    python manage.py dvoufaktor --zrusit novak   # zruší kód účtu (ztracený telefon)

Pojistka pro případ, že o telefon přijde správce sám: v aplikaci kód ruší správce
(Kolegové), ale vlastní si tam zrušit nemůže. Kdo má přístup ke konzoli serveru, má
přístup i k datům, takže se tím nic neobchází.
"""

from django.core.management.base import BaseCommand, CommandError

from apps.core import two_factor
from apps.core.models import TwoFactor, User


class Command(BaseCommand):
    help = "Vypíše, kdo má kód z telefonu, nebo ho účtu zruší (--zrusit)."

    def add_arguments(self, parser):
        parser.add_argument("--zrusit", metavar="ÚČET", default="",
                            help="Přihlašovací jméno účtu, kterému se kód z telefonu zruší.")

    def handle(self, *args, **options):
        username = options["zrusit"].strip()
        if username:
            user = User.objects.filter(username=username).first()
            if user is None:
                raise CommandError(f"Účet „{username}“ neexistuje.")
            if two_factor.cancel(user):
                self.stdout.write(f"Kód z telefonu účtu {username} je zrušený. Nový si nastaví "
                                  "v laboratoři: Můj účet → Kód z telefonu.")
            else:
                self.stdout.write(f"Účet {username} kód z telefonu nastavený nemá.")
            return
        rows = list(TwoFactor.objects.select_related("user").order_by("user__username"))
        if not rows:
            self.stdout.write("Kód z telefonu zatím nemá nastavený žádný účet.")
        for row in rows:
            state = (f"nastaven {row.confirmed_at:%d.%m.%Y}" if row.confirmed_at
                     else "rozpracované nastavení")
            locked = two_factor.locked_minutes(row)
            self.stdout.write(f"{row.user.get_username():30s} {state}"
                              + (f", zamčeno ještě {locked} min" if locked else ""))
