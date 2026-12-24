"""Články: co čeká na člověka (rady asistentky) a stav jednoho článku na Podrobnostech článku."""


from apps.core.steps import step

from .models import Article


def waiting_articles() -> list:
    """Přečtené články, u kterých ještě nikdo neřekl, co z nich ve zprávách použít."""
    from django.db.models import Q

    from .findings import is_waiting

    return [a for a in Article.objects.exclude(status=Article.Status.REJECTED)
            .filter(Q(ai_draft__isnull=False) | Q(ai_podklady__isnull=False)) if is_waiting(a)]


def waiting_step() -> dict:
    from django.urls import reverse

    waiting = waiting_articles()
    url = reverse("article_findings", args=[waiting[0].pk]) if waiting else reverse("article_list")
    return step(0, "Články", not waiting,
                (f"{waiting[0].short_cite}: vyberte, co z článku zprávy použijí."
                 if waiting else "Žádný přečtený článek na vás nečeká."),
                url=url, button="Projít článek", optional=True, count=len(waiting) or None)


def article_steps(article) -> list[dict]:
    from .pdf_article import is_placeholder

    # Článek bez DOI (sborník, starší nebo český časopis) identifikují autoři a zdroj.
    titled = bool(article.title) and not is_placeholder(article.title)
    ident = (titled and bool(article.year)
             and bool(article.doi or article.pmid or (article.authors and article.journal)))
    if ident:
        ident_text = ("Název, rok a DOI nebo PMID." if article.doi or article.pmid
                      else "Název, autoři, zdroj a rok (článek bez DOI).")
    elif not titled:
        ident_text = "Chybí název – vypíše ho AI z PDF, nebo ho napište."
    else:
        ident_text = ("Doplňte rok a DOI nebo PMID; článek bez DOI potřebuje autory "
                      "a časopis či sborník.")
    model_missing = [label for label, value in (
        ("hlavní zjištění", article.key_finding), ("omezení", article.limitations),
        ("úroveň evidence", article.evidence_level)) if not value]
    population = bool(article.population_sex or article.population_age_min
                      or article.population_age_max or article.population_sport
                      or article.sports.exists())
    topics = (article.metrics.exists() or article.protocols.exists()
              or article.rule_articles.exists() or article.gene_sources.exists()
              or article.gene_evidence.exists())
    return [
        step(1, "Identifikace", ident, ident_text),
        step(2, "Co dostane model", not model_missing,
             ("Chybí: " + ", ".join(model_missing) + "." if model_missing else
              "Hlavní zjištění, omezení a úroveň evidence jsou vyplněné.")),
        step(3, "Populace a témata", population and topics,
             (" ".join(filter(None, [
                 "" if population else "Doplňte, na kom se studie dělala.",
                 "" if topics else "Vyberte ukazatel nebo test, kterého se článek týká."]))
              or "Populace i témata jsou vyplněné.")),
        step(4, "Zařazení", article.status == Article.Status.APPROVED,
             article.get_status_display() + ("" if article.status == Article.Status.APPROVED
                                             else " – zařazuje správce.")),
    ]
