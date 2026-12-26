"""
Stav katalogu: testy, které pracoviště používá (v produktech nebo v balíčcích sportů),
jejich klíčové ukazatele, MDC a popisy. Co u kterého produktu chybí, počítají čtyři otázky
u výsledku (apps/catalog/answers.py).
"""

from django.db.models import Q


def _with_group_mdc() -> set:
    from .models import ChangeThreshold

    return set(ChangeThreshold.objects.filter(kind=ChangeThreshold.Kind.MDC,
                                              status=ChangeThreshold.Status.ACTIVE)
               .values_list("metric_id", flat=True))


def tests_in_use(user) -> dict:
    """
    Testy, které jdou do zpráv: v některém produktu, nebo v balíčku pro sport. Testuje se podle
    produktů, takže test nemusí být v žádném balíčku.
    """
    from .models import Protocol, TestBattery, TestKind

    shared = Q(organization__isnull=True) | Q(organization=user.organization)
    ids = set(TestKind.protocols.through.objects.values_list("protocol_id", flat=True))
    ids |= set(TestBattery.objects.for_user(user).values_list("items__protocol_id", flat=True))
    return {p.pk: p for p in Protocol.objects.filter(shared, pk__in=ids - {None}, is_active=True)
            .prefetch_related("protocol_metrics__metric").order_by("name", "version")}


def battery_tests(user) -> set:
    """Testy (pk) v balíčcích sportů, které má účet v rozsahu – ty popisuje i metodik sportu."""
    from .models import TestBattery

    return set(TestBattery.objects.for_user(user).values_list("items__protocol_id", flat=True)) \
        - {None}


def catalog_status(user) -> dict:
    """Čísla, ze kterých se skládají kroky tady i na stránkách metodiky."""
    from apps.rules.models import Rule
    from apps.subjects.models import Sport

    from .models import Norm, TestBattery

    shared = Q(organization__isnull=True) | Q(organization=user.organization)
    sports = list(Sport.objects.for_user(user))
    batteries = list(TestBattery.objects.for_user(user).prefetch_related("items"))
    with_battery = {b.sport_id for b in batteries if b.items.all()}
    protocols = tests_in_use(user)
    no_metrics = [p for p in protocols.values() if not p.protocol_metrics.all()]
    no_key = [p for p in protocols.values() if p.protocol_metrics.all()
              and not any(pm.is_primary for pm in p.protocol_metrics.all())]
    key_metrics = {pm.metric.pk: pm.metric for p in protocols.values()
                   for pm in p.protocol_metrics.all() if pm.is_primary}
    group_mdc = _with_group_mdc()
    return {
        "sports": sports, "sports_without": [s for s in sports if s.pk not in with_battery],
        "protocols": protocols, "no_metrics": no_metrics, "no_key": no_key,
        "key_metrics": key_metrics,
        # bez MDC = ani obecná, ani pro jednu skupinu klientů
        "no_mdc": [m for m in key_metrics.values()
                   if m.mdc is None and m.pk not in group_mdc],
        "no_text": [m for m in key_metrics.values() if not m.athlete_text],
        "norms": Norm.objects.filter(shared, status=Norm.Status.ACTIVE).count(),
        "rules": Rule.objects.filter(shared, status=Rule.Status.ACTIVE).count(),
    }


def sports_count(sports) -> str:
    """„5 sportů, 1 jiné zaměření“ – jiná zaměření jen, když nějaká jsou."""
    from apps.reports.narrative import plural

    other = sum(1 for sport in sports if not sport.is_sport)
    n = len(sports) - other
    text = f"{n} {plural(n, 'sport', 'sporty', 'sportů')}"
    if other:
        text += f", {other} {plural(other, 'jiné zaměření', 'jiná zaměření', 'jiných zaměření')}"
    return text


def question_problems(question) -> list[str]:
    """Co otázce chybí, aby šla vyplnit: dvě možnosti u výběru, správná škála."""
    Kind = question.Kind
    out = []
    if question.kind in (Kind.CHOICE, Kind.MULTI) and len(question.option_codes()) < 2:
        out.append("méně než dvě možnosti")
    if question.kind == Kind.SCALE and question.scale_min >= question.scale_max:
        out.append("škála „od“ není menší než „do“")
    return out


def questionnaire_problems(questionnaire) -> list[str]:
    questions = list(questionnaire.questions.all())
    if not questions:
        return ["bez otázek"]
    return [f"otázka „{q.text}“: {', '.join(p)}" for q in questions
            if (p := question_problems(q))]


def questionnaire_status(user) -> dict:
    from django.db.models import Count

    from apps.measurements.questionnaires import RPE, STANDALONE

    from .models import Questionnaire

    shared = Q(organization__isnull=True) | Q(organization=user.organization)
    from apps.core import entrance

    rows = Questionnaire.objects.filter(shared).prefetch_related("questions")
    if not entrance.is_outer():            # vyplněné dotazníky jsou data klientů
        rows = rows.annotate(vyplneni=Count(
            "responses", distinct=True,
            filter=Q(responses__subject__organization=user.organization)))
    rows = list(rows.order_by("-is_active", "name"))
    for q in rows:
        if entrance.is_outer():
            q.vyplneni = 0
        q.problems = questionnaire_problems(q)
        q.question_count = len(q.questions.all())
    active = [q for q in rows if q.is_active]
    return {
        "questionnaires": rows, "active": active,
        "invalid": [q for q in rows if q.is_active and q.problems],
        "custom": [q for q in rows if q.code not in (RPE, *STANDALONE)],
        "responses": sum(q.vyplneni for q in rows),
        "responses_hidden": entrance.is_outer(),
    }
