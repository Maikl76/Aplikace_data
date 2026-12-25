"""
Založí sdílený katalog metrik a protokolů.

Spouští se jednou při zakládání databáze. Dál se katalog spravuje
v administraci – tohle je jen startovní obsah, ne konfigurace aplikace.
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.catalog.models import (
    Ability,
    ImportColumn,
    ImportProfile,
    MetricDef,
    Protocol,
    ProtocolMetric,
    Question,
    Questionnaire,
)
from apps.catalog.seed_data import (
    ABILITIES,
    BODY_REGIONS,
    DSI_RULES,
    EXAMPLE_RULES,
    IMPORT_PROFILES,
    METRIC_EXTRAS,
    METRICS,
    PROTOCOLS,
    QUESTIONNAIRES,
    SEED_ARTICLES,
)


class Command(BaseCommand):
    help = "Založí sdílené metriky a protokoly (organization = NULL)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--jen-chybejici", action="store_true", dest="only_missing",
            help="Jen doplní, co v katalogu chybí (nové metriky, protokoly, pravidla). "
                 "Nic existujícího nepřepíše – úpravy z administrace zůstanou. "
                 "Takhle ho volá spustit.bat při každém startu.")

    @transaction.atomic
    def handle(self, *args, **options):
        only_missing = options.get("only_missing")
        from apps.genetics.seed import seed_genetics

        seed_genetics()
        # Při doplňování se existující záznamy nemění (get_or_create),
        # při zakládání databáze se srovnají s výchozí sadou (update_or_create).
        save = "get_or_create" if only_missing else "update_or_create"
        metrics, created = {}, set()
        for code, name, family, unit, direction, lo, hi, decimals in METRICS:
            metrics[code], is_new = getattr(MetricDef.objects, save)(
                organization=None, code=code,
                defaults={"name": name, "family": family, "unit": unit,
                          "direction": direction, "plausible_min": lo,
                          "plausible_max": hi, "decimals": decimals},
            )
            if is_new or not only_missing:
                created.add(code)

        # Schopnosti (nároky sportu): jen seznam – nároky sportů jsou know-how pracoviště.
        for order, (code, name, text, _metrics) in enumerate(ABILITIES, start=1):
            getattr(Ability.objects, save)(
                organization=None, code=code,
                defaults={"name": name, "client_text": text, "order": order * 10})

        # Oblast těla (postava) jen nové metrice – stávajícím ji doplnila migrace
        # a správce ji mohl vědomě změnit nebo smazat.
        for code, region in BODY_REGIONS.items():
            if code in created and code in metrics and metrics[code].body_region != region:
                metrics[code].body_region = region
                metrics[code].save(update_fields=["body_region"])

        for code, extras in METRIC_EXTRAS.items():
            metric = metrics[code]
            changed = []
            if extras.get("ods") and not metric.ods_role:
                metric.ods_role = extras["ods"]
                changed.append("ods_role")
            if extras.get("cv") and metric.trial_cv_limit is None:
                metric.trial_cv_limit = extras["cv"]
                changed.append("trial_cv_limit")
            # Pravidlo pokusů má výchozí hodnotu, takže nejde poznat, zda ho
            # někdo změnil – nastaví se jen nové metrice (a při zakládání).
            if extras.get("rule") and code in created:
                metric.trial_rule = extras["rule"]
                changed.append("trial_rule")
            if changed:
                metric.save(update_fields=changed)

        # nový test jde do svého výchozího produktu sám (Protocol.save); existující ne –
        # metodik ho mohl z produktu vědomě odebrat
        for code, spec in PROTOCOLS.items():
            protocol, _ = getattr(Protocol.objects, save)(
                organization=None, code=code, version=1,
                defaults={"name": spec["name"], "family": spec["family"],
                          "device": spec["device"],
                          "default_trials": spec.get("trials", 3),
                          "rest_seconds": spec.get("rest"),
                          "rpe_after": spec.get("rpe", False)},
            )
            for order, entry in enumerate(spec["metrics"]):
                getattr(ProtocolMetric.objects, save)(
                    protocol=protocol, metric=metrics[entry["code"]],
                    defaults={
                        "order": order,
                        "is_primary": entry.get("primary", False),
                        "sides": entry.get("sides", []),
                        "modes": entry.get("modes", []),
                        "speeds": entry.get("speeds", []),
                        "segments": entry.get("segments", []),
                    },
                )

        # Profily importu se jen zakládají, nepřepisují – úpravy
        # v administraci (další sloupce, jiné přiřazení) musí přežít.
        for device, test_type, protocol_code, columns in IMPORT_PROFILES:
            profile, _ = ImportProfile.objects.get_or_create(
                organization=None, device=device, test_type=test_type,
                defaults={"protocol": Protocol.objects.get(organization=None,
                                                           code=protocol_code, version=1)},
            )
            for column, metric_code, factor, *sides in columns:
                ImportColumn.objects.get_or_create(
                    profile=profile, column=column,
                    defaults={"metric": metrics[metric_code], "factor": factor,
                              "with_sides": sides[0] if sides else True},
                )

        for spec in QUESTIONNAIRES:
            questionnaire, _ = Questionnaire.objects.get_or_create(
                organization=None, code=spec["code"],
                defaults={"name": spec["name"], "description": spec["description"]})
            for order, q in enumerate(spec["questions"]):
                signal_op, signal_value, signal_label = q.get("signal", ("", None, ""))
                Question.objects.get_or_create(
                    questionnaire=questionnaire, code=q["code"],
                    defaults={"text": q["text"], "order": order,
                              "kind": q.get("kind", Question.Kind.SCALE),
                              "unit": q.get("unit", ""), "help_text": q.get("help", ""),
                              "scale_min": q.get("min", 0), "scale_max": q.get("max", 10),
                              "anchors": q.get("anchors", {}), "signal_op": signal_op,
                              "signal_value": signal_value, "signal_label": signal_label})

        from apps.evidence.models import Article
        from apps.rules.models import Rule, RuleArticle

        articles = {}
        for spec in SEED_ARTICLES:
            article, created = Article.objects.get_or_create(
                doi=spec["doi"], defaults={k: v for k, v in spec.items()
                                           if k not in ("doi", "metriky")})
            if created or not article.metrics.exists():
                article.metrics.add(*MetricDef.objects.filter(code__in=spec.get("metriky", []),
                                                              organization=None))
            articles[spec["doi"]] = article

        # Pravidla k DSI mají literaturu, ale prahy jsou orientační –
        # zakládají se neaktivní stejně jako ostatní příklady.
        for spec in DSI_RULES:
            rule, _ = Rule.objects.get_or_create(
                organization=None, code=spec["code"], version=1,
                defaults={
                    "name": spec["name"], "condition": spec["condition"],
                    "contraindication": spec.get("contraindication", {}),
                    "severity": spec["severity"],
                    "finding_template": spec["finding_template"],
                    "recommendation_template": spec.get("recommendation_template", ""),
                    "status": Rule.Status.PROPOSED,
                },
            )
            for doi in spec.get("articles", []):
                RuleArticle.objects.get_or_create(rule=rule, article=articles[doi])

        for spec in EXAMPLE_RULES:
            if Rule.objects.filter(organization=None, code=spec["code"], version__gt=1).exists():
                continue        # pravidlo už má novější verzi – vzor ho nepřepíše
            getattr(Rule.objects, save)(
                organization=None, code=spec["code"], version=1,
                defaults={
                    "name": spec["name"],
                    "condition": spec["condition"],
                    "contraindication": spec.get("contraindication", {}),
                    "severity": spec["severity"],
                    "finding_template": spec["finding_template"],
                    "recommendation_template": spec.get("recommendation_template", ""),
                    # Příklady se zakládají NEAKTIVNÍ. Prahy v nich nejsou
                    # ověřené a nemají citace – zapnout je smí až člověk,
                    # který za ně ručí (návrh = vypnuté, čeká na ověření).
                    "status": Rule.Status.PROPOSED,
                },
            )

        # čísla, která už v aplikaci jsou, podle (nových) obvyklých rozmezí ukazatelů
        from apps.measurements import unusual

        if found := unusual.refresh():
            self.stdout.write(f"Čísla mimo obvyklé rozmezí: změna u {found} hodnot "
                              "(Import → Čeká na vás).")

        if only_missing:
            return

        self.stdout.write(self.style.SUCCESS(
            f"Katalog: {len(metrics)} metrik, {len(PROTOCOLS)} protokolů, "
            f"{len(EXAMPLE_RULES)} ukázkových pravidel."
        ))
        self.stdout.write(self.style.WARNING(
            "Pravidla jsou založená NEAKTIVNÍ. Prahy v nich jsou ilustrativní "
            "a nemají citace – než je zapnete, ověřte je a připojte literaturu."
        ))

        bez_mdc = [m.code for m in metrics.values() if m.mdc is None]
        if bez_mdc:
            self.stdout.write(self.style.WARNING(
                f"\n{len(bez_mdc)} metrik nemá vyplněnou MDC. Dokud chybí, "
                f"analytika u opakovaného měření neřekne „zlepšení“, ale že "
                f"změnu nelze odlišit od chyby měření.\n"
                f"Doplňte v administraci z literatury nebo z vlastní "
                f"reliability studie: {', '.join(bez_mdc[:6])}"
                f"{' …' if len(bez_mdc) > 6 else ''}"
            ))
