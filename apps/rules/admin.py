from django.contrib import admin

from .models import Finding, Rule, RuleArticle


class RuleArticleInline(admin.TabularInline):
    model = RuleArticle
    extra = 1
    autocomplete_fields = ["article"]


@admin.register(Rule)
class RuleAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "version", "severity", "applies_to_sport", "status")
    list_filter = ("severity", "status", "applies_to_sport")
    search_fields = ("code", "name")
    inlines = [RuleArticleInline]
    fieldsets = (
        (None, {"fields": ("organization", "code", "name", "version", "applies_to_sport",
                           "severity", "status")}),
        ("Verze a rozhodnutí", {
            "fields": ("reason", "proposed_by_name", "decided_by_name", "decided_at",
                       "decision_reason", "replaced_by"),
            "description": "Verze a stavy se mění v aplikaci (Metodika testování → Další nastavení → Složitější upozornění), "
                           "kde se zapíše i kdo a proč.",
        }),
        ("Podmínka", {
            "fields": ("condition", "contraindication"),
            "description": (
                'Podmínka, např. {"metric": "ir_er_ratio", "op": "&lt;", "value": 1.0, '
                '"where": {"speed": 210}} – strana, režim, rychlost a segment patří do '
                '"where". Druhy: metric (hodnota), asymmetry (rozdíl stran v %, kód nebo '
                '"*"), change (změna proti minule, jen nad MDC), z (z-skóre proti normě); '
                'skládání {"all": [...]} / {"any": [...]}. Kontraindikace '
                '{"load_restriction": true} pravidlo potlačí, když má klient platné '
                'omezení zátěže od lékaře. Tvar se při uložení kontroluje.'),
        }),
        ("Texty", {"fields": ("finding_template", "recommendation_template")}),
    )


@admin.register(Finding)
class FindingAdmin(admin.ModelAdmin):
    list_display = ("session", "rule", "severity", "suppressed")
    list_filter = ("severity", "suppressed", "rule")
    readonly_fields = ("values", "text", "rule_version")
