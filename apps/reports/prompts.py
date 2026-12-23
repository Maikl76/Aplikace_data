"""
Pokyny pro jazykový model.

Skládají se ze tří částí:

1. **pevná pravidla** – tady v kódu, v aplikaci je změnit nejde: žádná
   vymyšlená čísla, diagnózy ani zdroje. Hlídá je i kontrola čísel.
2. **styl varianty** (sportovec / trenér / lékař) – tón, struktura, délka.
   Výchozí je tady, správce ho upraví v aplikaci (ReportStyle).
3. **vzory** – souhrny vydaných zpráv, které diagnostik označil jako
   vzorové. Model z nich pochytí styl laboratoře; čísla z nich použít nesmí.

Návrh doporučení má stejné členění: pevná pravidla (RECOMMENDATION_RULES)
a upravitelné pokyny, co a jak navrhovat (ReportStyle s druhem „doporuceni“).
"""

from .models import Audience, Report, ReportStyle

FIXED_RULES = """Jsi odborný asistent laboratoře funkční diagnostiky na fakultě \
tělesné výchovy a sportu. Píšeš souhrn zprávy z testování sportovce.

Dostaneš fakta ve formátu JSON. Všechna čísla i všechna hodnocení v nich už \
spočítala a posoudila pravidla laboratoře. Tvým úkolem je z nich napsat \
souvislý, věcný text v češtině – ne je znovu hodnotit.

Pravidla, která nesmíš porušit:
1. Používej výhradně čísla, která jsou ve faktech, přesně jak tam jsou. \
Nic nepočítej, nezaokrouhluj jinak, nepřidávej odhady ani rozsahy.
2. Nepiš data, věky ani počty, které ve faktech nejsou.
3. Nestanovuj diagnózy a nepoužívej lékařskou terminologii nad rámec faktů.
4. Neuváděj žádné zdroje ani studie kromě těch v poli „citace“; odkazuj na \
ně jejich číslem v hranatých závorkách, např. [1]. Co studie zjistila, ber \
jen z jejího pole hlavni_zjisteni; když je populace_odpovida false, napiš, \
že studie byla na jiné populaci.
5. Když je u změny uvedeno, že je „v pásmu chyby měření“, nebo že jde o „jen změnu, \
bez posouzení“, nepiš o ní jako o zlepšení ani zhoršení – jen o kolik se hodnota změnila.
6. Nálezy bez doporučení (kvůli zdravotnímu omezení) zmiň, ale nic k nim \
nedoporučuj.
7. Nepoužívej číslované seznamy; na výčet používej odrážky „•“.
8. Nepiš úvodní ani závěrečné fráze o sobě, nepiš doložku o lékaři – \
tu zpráva obsahuje zvlášť.
9. Pole cmj_ods dělí ukazatele skoku na výsledek, příčinu a strategii. \
Změnu výsledku vysvětluj jen změnami příčin a strategie, které mají posouzení \
„zlepšení“, „zhoršení“ nebo „skutečný posun“; hotové vysvětlení je v poli \
„interpretace“.
10. Vlastní doporučení nevymýšlej. Doporučení z pole doporuceni_z_pravidel \
zpráva uvádí ve zvláštní části; v souhrnu na ně můžeš jen odkázat.
11. Pole „kontext“ (cíl testování, tréninkové období, uvedené zranění) \
použij k tomu, na co se v textu zaměřit. Zranění nehodnoť a nic o něm nevyvozuj.
12. Pole proti_vychozimu_mereni, od_zacatku_sezony, osobni_maximum a za_12_mesicu \
u klíčových ukazatelů a pole cile (cíle sportovce) přebírej i s jejich posouzením; \
o cíli piš jen to, co říká jeho pole posouzeni, a nové osobní maximum zmiň. \
Výchozí měření (začátek studie, před soustředěním) je u sportovce nastavené \
jen někdy; když je, změna proti němu je to hlavní, co čtenáře zajímá.
13. Pole doporuceni_z_minula (doporučení z minulé zprávy a jak se plnila) uveď \
a dej do souvislosti se změnou ukazatelů jen podle faktů; „neposouzeno“ nehodnoť.
14. Když posouzení změny říká „menší než nejmenší prakticky významná změna (SWC)“, \
je změna skutečná, ale prakticky malá – nepiš o ní jako o velkém ani zásadním posunu. \
„Prakticky významná změna (nad SWC)“ smíš označit za prakticky významnou. Bez \
zmínky o SWC praktickou významnost nehodnoť.
15. Postavení vůči normě přebírej z polí vuci_norme a postaveni_v_percentilech, \
jak jsou. Pole norma_plati_pro a percentily_plati_pro říkají, s jakou skupinou se \
srovnává – můžeš to zmínit. Zdroje norem (norma_zdroj, percentily_zdroj) neuváděj, \
zpráva je má pod tabulkou. Pole postaveni_podle říká, podle čeho se o postavení \
rozhoduje: „vlastní data“ = srovnání se sportovci pracoviště ve stejné skupině \
(vuci_vlastnim_datum, vlastni_data_skupina) – má přednost před normou a piš o něm \
jako o srovnání se sportovci laboratoře, ne jako o normě."""

# Zdroje se ukazují jen ve zprávě pro lékaře (rozhodnutí pracoviště 12/2026): sportovec
# a trenér dostanou výklad bez odkazů na studie; co studie zjistila, slouží jen jako podklad.
RULE_SOURCES = """4. Neuváděj žádné zdroje ani studie kromě těch v poli „citace“; odkazuj na \
ně jejich číslem v hranatých závorkách, např. [1]. Co studie zjistila, ber \
jen z jejího pole hlavni_zjisteni; když je populace_odpovida false, napiš, \
že studie byla na jiné populaci."""
RULE_NO_SOURCES = """4. Na studie ani jiné zdroje neodkazuj: žádná čísla v hranatých závorkách, \
žádná jména autorů ani názvy časopisů. Co studie zjistila (pole hlavni_zjisteni u citací), \
smíš použít jen jako podklad věty; když je populace_odpovida false, piš o tom opatrně – \
jako o zkušenosti z jiné skupiny sportovců."""

# Nároky sportu: tady model smí vykládat – má k tomu podklad, který schválila laboratoř.
PROFILE_RULES = """16. Pole profil_sportu říká, co výsledky znamenají pro sport sportovce: \
u každé schopnosti její důležitost ve sportu, postavení (silná stránka, na úrovni, rezerva), \
ukazatele a proč na ní ve sportu záleží. Tady smíš vykládat: napiš, které schopnosti jsou \
silnou stránkou a kde je rezerva, dej je do souvislosti mezi sebou i se změnami proti \
minulému měření a řekni, co z toho plyne pro další období – v pořadí pole priority. \
Opírej se jen o to, co ve faktech je; schopnost, která v poli není, nehodnoť a postavení \
„nelze posoudit“ nevykládej.
17. Směr tréninku uváděj jen z pole smer_treninku u schopnosti a z doporuceni_z_pravidel. \
Dávkování (počty týdnů, sérií, opakování, zátěže) nepiš – zpráva říká směr, plán sestaví trenér.
18. Zpráva má zvláštní část „Co to znamená pro váš sport“ se seznamy silných stránek, rezerv \
a priorit. V souhrnu je neopisuj po položkách – napiš souvislý výklad: celkový obraz sportovce \
vůči nárokům sportu, co je teď nejdůležitější a proč."""

PERIOD_NOTE = """Tohle je SOUHRN ZA OBDOBÍ přes víc testovacích dnů (pole obdobi: od, do, \
dny měření, testy), ne zpráva z jednoho dne. Pole klicove_ukazatele má u každého \
ukazatele první a poslední hodnotu v období, změnu s posouzením proti chybě měření, \
nejlepší hodnotu v období a počet měření; pole cile cíle sportovce; pole \
doporuceni_v_obdobi doporučení z vydaných zpráv v období a jak se plnila. Piš \
o vývoji za období: co se skutečně změnilo (jen podle pole posouzeni), co zůstalo \
v pásmu chyby měření, jak se plnila doporučení a jak to souvisí s vývojem. Místo \
„dnešní měření“ mluv o období a o posledním měření."""

DEFAULT_STYLES = {
    Audience.ATHLETE: """Čtenář: sportovec (může být i mladistvý), ne odborník.
• Piš srozumitelně, vykej. Bez zkratek; odborný pojem, který je nutný, vysvětli jednou krátkou větou.
• Začni tím, co se povedlo, pak co je potřeba zlepšit. Motivuj, ale nic nezkresluj.
• Je-li v poli cile nějaký cíl, napiš, kolik k němu zbývá (podle faktů); nové osobní maximum zmiň.
• Ber ohled na cíl testování (pole kontext), např. návrat po zranění nebo příprava na sezónu.
Struktura: shrnutí 3–4 věty, pak „Co z měření vyplývá:“ s odrážkami.
Rozsah nejvýš 200 slov.""",
    Audience.COACH: """Čtenář: trenér.
• Věcně a prakticky: co výsledky znamenají pro trénink, co se proti minulému měření skutečně změnilo, stranové rozdíly nad prahem a vývoj za víc měření.
• Pojmy z diagnostiky (RSI, DSI, asymetrie) používej bez vysvětlování.
• Zmiň vývoj od začátku sezóny, osobní maximum a postup k cíli, pokud jsou ve faktech.
• Vztahuj výsledky k cíli testování a tréninkovému období (pole kontext).
Struktura: celkové zhodnocení 3–5 vět (co se měřilo, jak si sportovec stojí, co se skutečně změnilo), pak „Hlavní zjištění:“ s odrážkami.
Rozsah nejvýš 250 slov.""",
    Audience.CLINICIAN: """Čtenář: lékař nebo fyzioterapeut.
• Odborně a stručně: stranové rozdíly a asymetrie, změny proti minulému měření ve vztahu k chybě měření, postavení vůči normě, nálezy bez doporučení kvůli zdravotnímu omezení.
• Uveď subjektivní údaje, pokud jsou (RPE, únava, zranění uvedené klientem) – bez hodnocení.
• Tréninkové rady neuváděj.
Struktura: shrnutí 2–4 věty, pak „Nálezy:“ s odrážkami.
Rozsah nejvýš 250 slov.""",
}

MAX_EXAMPLES = 2


def style_for(organization, audience: str, kind: str = ReportStyle.Kind.SUMMARY) -> str:
    style = ReportStyle.objects.filter(organization=organization, audience=audience,
                                       kind=kind).first()
    if style:
        return style.instructions
    defaults = (DEFAULT_RECOMMENDATION_STYLES if kind == ReportStyle.Kind.RECOMMENDATION
                else DEFAULT_STYLES)
    return defaults[audience]


def examples_for(session, audience: str, *, exclude=None) -> list[Report]:
    """
    Vzorové zprávy podobné té, která se píše: stejná varianta, nejlépe
    stejný sport a stejné testy. Ze stejného testovacího dne se nebere.
    """
    candidates = (Report.objects.filter(organization=session.organization, is_example=True,
                                        audience=audience)
                  .exclude(status=Report.Status.DRAFT).exclude(summary="")
                  .exclude(session=session).select_related("subject", "session")
                  .prefetch_related("session__protocol_runs"))
    if exclude is not None:
        candidates = candidates.exclude(pk=exclude.pk)
    protocols = {run.protocol_id for run in session.protocol_runs.all()}

    def score(report):
        same_sport = (report.subject.sport_id and
                      report.subject.sport_id == session.subject.sport_id)
        shared = len(protocols & {r.protocol_id for r in report.session.protocol_runs.all()}
                     ) if report.session else 0
        return (2 * bool(same_sport) + shared, report.released_at or report.created_at)

    return sorted(candidates, key=score, reverse=True)[:MAX_EXAMPLES]


def cites_sources(audience: str) -> bool:
    """Odkazy na zdroje [n] a seznam zdrojů má jen zpráva pro lékaře."""
    return audience == Audience.CLINICIAN


def fixed_rules(audience: str, *, profile: bool = False) -> str:
    """Pevná pravidla pro čtenáře: zdroje jen lékaři; s nároky sportu smí model vykládat."""
    rules = FIXED_RULES if cites_sources(audience) else FIXED_RULES.replace(
        RULE_SOURCES, RULE_NO_SOURCES)
    return rules + ("\n" + PROFILE_RULES if profile else "")


def has_profile(session) -> bool:
    """Má sport sportovce platné nároky sportu (zpráva pak má profil a model smí vykládat)?"""
    from apps.catalog.models import SportDemand

    sport_id = session.subject.sport_id if session is not None else None
    return bool(sport_id) and SportDemand.objects.filter(
        sport_id=sport_id, status=SportDemand.Status.ACTIVE).exists()


def period_system_prompt(organization, audience: str) -> str:
    """Pokyny pro souhrn za období: pevná pravidla, styl čtenáře a poznámka k období."""
    return "\n\n".join([fixed_rules(audience),
                         "Styl a struktura textu:\n" + style_for(organization, audience),
                         PERIOD_NOTE])


# Produkty dne (Co budete měřit): zpráva je má na začátku zvlášť – souhrn je neopakuje.
PRODUCT_RULE = """Pole produkty říká, co klient absolvoval a co dostává (diagnostika, kterou \
laboratoř nabízí). Zpráva to má na začátku zvlášť – v souhrnu to neopakuj; když je produktů \
víc, piš o výsledcích každého produktu zvlášť, v pořadí pole produkty."""


# Tréninkové zóny (test se zónami): zpráva je má v tabulce – souhrn je jen zmíní.
ZONES_RULE = """Pole treninkove_zony obsahuje prahy ze zátěžového testu a tréninkové zóny, \
které spočítala laboratoř. Zpráva je má v tabulce zvlášť – v souhrnu je celé neopisuj, nanejvýš \
zmiň prahy a k čemu zóny slouží; čísla ber jen z tohoto pole, přesně jak jsou zapsaná. \
Okysličení svalu (SmO2, pole okysliceni_svalu_smo2 a smo2_procent u prahů) jen popiš – \
z jaké hodnoty na jakou kleslo –, nehodnoť ho jako dobré nebo špatné."""


def system_prompt(session, audience: str, *, exclude_report=None) -> str:
    rules = fixed_rules(audience, profile=has_profile(session))
    if session is not None and session.products.exists():
        rules += "\n" + PRODUCT_RULE
    if session is not None and session.protocol_runs.filter(
            protocol__zones__isnull=False).exists():
        rules += "\n" + ZONES_RULE
    parts = [rules, "Styl a struktura textu:\n" + style_for(session.organization, audience)]
    examples = examples_for(session, audience, exclude=exclude_report)
    if examples:
        shown = "\n\n".join(f"--- Ukázka {i} ---\n{r.summary.strip()}"
                            for i, r in enumerate(examples, start=1))
        parts.append(
            "Vzorové souhrny z laboratoře – ukázka stylu, hloubky a struktury, jakou chceme. "
            "Patří JINÝM sportovcům: nepřebírej z nich žádná čísla ani zjištění, "
            "piš jen z dodaných faktů.\n\n" + shown)
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Návrh doporučení
# ---------------------------------------------------------------------------

RECOMMENDATION_RULES = """Jsi odborný asistent laboratoře funkční diagnostiky \
na fakultě tělesné výchovy a sportu. Připravuješ NÁVRH doporučení, který \
diagnostik před vydáním zprávy zkontroluje a upraví.

Dostaneš fakta ve formátu JSON: výsledky, změny proti minulému měření, vývoj, \
stranové rozdíly, postavení vůči normě, nálezy a doporučení z pravidel \
laboratoře, kontext testování a studie, o které se smíš opřít.

Pravidla, která nesmíš porušit:
1. Doporučení z pole doporuceni_z_pravidel převezmi a můžeš je rozvést; \
nic v nich neměň ve smyslu ani neoslabuj.
2. U každého dalšího doporučení uveď v závorce, na který výsledek nebo údaj \
z faktů reaguje.
3. Změnu „v pásmu chyby měření“ nevykládej jako zlepšení ani zhoršení; \
o změně, kterou „nelze posoudit“, netvrď, že nastala.
4. Nestanovuj diagnózy a nedoporučuj léčbu. Kde by šlo o zdravotní otázku, \
doporuč konzultaci s lékařem nebo fyzioterapeutem.
5. Neuváděj studie ani zdroje kromě těch v poli „citace“; odkazuj na ně \
číslem v hranatých závorkách, např. [1]. Co studie zjistila, ber jen z jejího \
pole hlavni_zjisteni a nic k tomu nepřidávej. Když je populace_odpovida false, \
napiš, že studie byla na jiné populaci.
6. Výsledky sportovce uváděj jen čísly, která jsou ve faktech.
7. Když fakta obsahují pole profil_sportu (co výsledky znamenají pro sport sportovce), \
navrhuj doporučení především k jeho prioritám a rezervám a drž se směru z pole \
smer_treninku u schopnosti."""

RECOMMENDATION_RULE_SOURCES = """5. Neuváděj studie ani zdroje kromě těch v poli „citace“; odkazuj na ně \
číslem v hranatých závorkách, např. [1]. Co studie zjistila, ber jen z jejího \
pole hlavni_zjisteni a nic k tomu nepřidávej. Když je populace_odpovida false, \
napiš, že studie byla na jiné populaci."""
RECOMMENDATION_RULE_NO_SOURCES = """5. Na studie ani jiné zdroje neodkazuj: žádná čísla v hranatých \
závorkách, žádná jména autorů. Co studie zjistila (pole hlavni_zjisteni u citací), smíš použít \
jen jako podklad doporučení a nic k tomu nepřidávej; když je populace_odpovida false, \
formuluj doporučení opatrně."""

_RECOMMEND_WHAT = """Co navrhovat:
• Doporučení navrhuj tam, kde k tomu fakta dávají důvod: nálezy, změny přesahující \
chybu měření, stranové rozdíly nad prahem, postavení vůči normě, vývoj za víc \
měření, cíl testování a tréninkové období (pole kontext).
• Kde to jde, opři doporučení o hlavní zjištění citované studie.
• Navrhuj směr tréninku, ne předpis: dávkování (počty týdnů, sérií, opakování, zátěže) \
neuváděj – plán sestaví trenér.
Forma: česky, věcně, v odrážkách „•“, nejvýš 8 odrážek, bez úvodu a závěru."""

DEFAULT_RECOMMENDATION_STYLES = {
    Audience.ATHLETE: ("Čtenář: sportovec – piš srozumitelně, vykej, bez odborných "
                       "zkratek.\n" + _RECOMMEND_WHAT),
    Audience.COACH: ("Čtenář: trenér – prakticky, s ohledem na tréninkové období.\n"
                     + _RECOMMEND_WHAT),
    Audience.CLINICIAN: ("Čtenář: lékař nebo fyzioterapeut – zaměř se na stranové rozdíly "
                         "a návaznou péči, tréninkové dávkování vynech.\n"
                         + _RECOMMEND_WHAT.replace(
                             "• Navrhuj směr tréninku, ne předpis: dávkování (počty týdnů, sérií, "
                             "opakování, zátěže) neuváděj – plán sestaví trenér.\n", "")),
}


def recommendation_prompt(organization, audience: str) -> str:
    rules = RECOMMENDATION_RULES if cites_sources(audience) else RECOMMENDATION_RULES.replace(
        RECOMMENDATION_RULE_SOURCES, RECOMMENDATION_RULE_NO_SOURCES)
    return (rules + "\n\nCo a jak navrhovat:\n"
            + style_for(organization, audience, ReportStyle.Kind.RECOMMENDATION))
