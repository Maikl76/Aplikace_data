"""
Pokyny pro jazykový model.

Model píše jeden text pro všechny čtenáře (To hlavní na stránce zprávy, apps.reports.readers):
klient, trenér i lékař dostanou totéž znění, liší se až podoba zprávy pod ním. Pokyny mají
tři části:

1. **pevná pravidla** – tady v kódu, v aplikaci je změnit nejde: žádná vymyšlená čísla,
   diagnózy ani zdroje, nikoho neoslovovat. Čísla hlídá i kontrola v kódu.
2. **styl** – tón, struktura, délka. Výchozí je tady, správce ho upraví v aplikaci
   (ReportStyle bez čtenáře; pokyny z doby, kdy měl každý čtenář svůj text, se nepoužívají).
3. **vzory** – texty vydaných zpráv, které diagnostik označil jako vzorové. Model z nich
   pochytí styl laboratoře; čísla z nich použít nesmí.

Návrh doporučení má stejné členění: pevná pravidla (RECOMMENDATION_RULES)
a upravitelné pokyny, co a jak navrhovat (ReportStyle s druhem „doporuceni“).
"""

from .models import Audience, Report, ReportStyle

FIXED_RULES = """Jsi odborný asistent laboratoře funkční diagnostiky na fakultě \
tělesné výchovy a sportu. Píšeš úvod zprávy z testování klienta – to hlavní, co si \
čtenář přečte jako první.

Dostaneš fakta ve formátu JSON. Všechna čísla i všechna hodnocení v nich už \
spočítala a posoudila pravidla laboratoře. Tvým úkolem je vybrat z nich to nejdůležitější \
a napsat to věcně a česky – ne je znovu hodnotit.

Pravidla, která nesmíš porušit:
1. Používej výhradně čísla, která jsou ve faktech, přesně jak tam jsou. \
Nic nepočítej, nezaokrouhluj jinak, nepřidávej odhady ani rozsahy.
2. Nepiš data, věky ani počty, které ve faktech nejsou.
3. Nestanovuj diagnózy a nepoužívej lékařskou terminologii nad rámec faktů.
4. Na studie ani jiné zdroje neodkazuj: žádná čísla v hranatých závorkách, \
žádná jména autorů ani názvy časopisů. Co studie zjistila (pole hlavni_zjisteni u citací), \
smíš použít jen jako podklad věty; když je populace_odpovida false, piš o tom opatrně – \
jako o zkušenosti z jiné skupiny klientů.
5. Když je u změny uvedeno, že je „v pásmu chyby měření“, nebo že jde o „jen změnu, \
bez posouzení“, nepiš o ní jako o zlepšení ani zhoršení – jen o kolik se hodnota změnila.
6. Nálezy bez doporučení (kvůli zdravotnímu omezení) zmiň, ale nic k nim \
nedoporučuj.
7. Nepoužívej nadpisy, odrážky ani číslované seznamy; každou větu napiš na samostatný řádek.
8. Nepiš úvodní ani závěrečné fráze o sobě, nepiš doložku o lékaři – \
tu zpráva obsahuje zvlášť.
9. Pole cmj_ods dělí ukazatele skoku na výsledek, příčinu a strategii. \
Změnu výsledku vysvětluj jen změnami příčin a strategie, které mají posouzení \
„zlepšení“, „zhoršení“ nebo „skutečný posun“; hotové vysvětlení je v poli \
„interpretace“.
10. Doporučení nepiš: co má klient dělat, má zpráva ve zvláštní části „Co s tím“.
11. Pole „kontext“ (cíl testování, tréninkové období, uvedené zranění) \
použij k tomu, na co se v textu zaměřit. Zranění nehodnoť a nic o něm nevyvozuj.
12. Pole proti_vychozimu_mereni, od_zacatku_sezony, osobni_maximum a za_12_mesicu \
u klíčových ukazatelů a pole cile (cíle klienta) přebírej i s jejich posouzením; \
o cíli piš jen to, co říká jeho pole posouzeni. Nové osobní maximum zmiň, jen když změna \
proti minulému měření není v pásmu chyby měření. \
Výchozí měření (začátek studie, před soustředěním) je u klienta nastavené \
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
rozhoduje: „vlastní data“ = srovnání s klienty pracoviště ve stejné skupině \
(vuci_vlastnim_datum, vlastni_data_skupina) – má přednost před normou a piš o něm \
jako o srovnání s klienty laboratoře, ne jako o normě.
16. Text je jeden pro všechny čtenáře zprávy: klienta, jeho trenéra i lékaře. Nikoho \
neoslovuj (žádné „vy“, „vaše“) a piš tak, aby textu rozuměl i laik. Nezmiňuj genetiku."""

# Nároky sportu: tady model smí vykládat – má k tomu podklad, který schválila laboratoř.
PROFILE_RULES = """17. Pole profil_sportu říká, co výsledky znamenají pro sport klienta: \
u každé schopnosti její důležitost ve sportu, postavení (silná stránka, na úrovni, rezerva), \
ukazatele a proč na ní ve sportu záleží. Tady smíš vykládat: jednou nebo dvěma větami řekni, \
co je silná stránka, kde je rezerva a proč na tom ve sportu záleží – v pořadí pole priority. \
Seznam schopností nevypisuj. Opírej se jen o to, co ve faktech je; schopnost, která v poli \
není, nehodnoť a postavení „nelze posoudit“ nevykládej.
18. Pole cil u rezervy říká, z jaké hodnoty na jakou se má klient dostat; smíš ho zmínit. \
Jak trénovat, do textu nepiš – cíl i plán má zpráva v části „Co s tím“."""

PERIOD_NOTE = """Tohle je SOUHRN ZA OBDOBÍ přes víc testovacích dnů (pole obdobi: od, do, \
dny měření, testy), ne zpráva z jednoho dne. Pole klicove_ukazatele má u každého \
ukazatele první a poslední hodnotu v období, změnu s posouzením proti chybě měření, \
nejlepší hodnotu v období a počet měření; pole cile cíle klienta; pole \
doporuceni_v_obdobi doporučení z vydaných zpráv v období a jak se plnila. Piš \
o vývoji za období: co se skutečně změnilo (jen podle pole posouzeni), co zůstalo \
v pásmu chyby měření, jak se plnila doporučení a jak to souvisí s vývojem. Místo \
„dnešní měření“ mluv o období a o posledním měření."""

DEFAULT_STYLE = """To hlavní z měření, které si klient, trenér i lékař přečtou jako první.
• Začni nejdůležitější věcí: co se skutečně změnilo, co je silná stránka a kde je rezerva.
• Bez zkratek; odborný pojem, který je nutný, vysvětli pár slovy.
• Je-li v poli cile nějaký cíl, napiš, kolik k němu zbývá.
• Ber ohled na cíl testování (pole kontext), např. návrat po zranění nebo příprava na sezónu.
• Co zůstalo stejné, shrň jednou větou. Čísla vypisuj jen u toho nejdůležitějšího.
Struktura: 3 až 6 krátkých vět, každá na samostatném řádku.
Rozsah nejvýš 90 slov."""

MAX_EXAMPLES = 2
# delší vzory jsou z doby, kdy souhrn míval 200 slov – krátký text by model podle nich nenapsal
MAX_EXAMPLE_WORDS = 130


def default_style(kind: str = ReportStyle.Kind.SUMMARY) -> str:
    return (DEFAULT_RECOMMENDATION_STYLE if kind == ReportStyle.Kind.RECOMMENDATION
            else DEFAULT_STYLE)


def style_for(organization, kind: str = ReportStyle.Kind.SUMMARY) -> str:
    """Pokyny pracoviště ke společnému textu nebo k návrhu doporučení, jinak výchozí."""
    style = ReportStyle.objects.filter(organization=organization, audience=ReportStyle.EVERYONE,
                                       kind=kind).first()
    return style.instructions if style else default_style(kind)


def usable_example(report) -> bool:
    """Je text dost krátký, aby mohl být vzorem pro To hlavní?"""
    return 0 < len(report.summary.split()) <= MAX_EXAMPLE_WORDS


def examples_for(session, *, exclude=None) -> list[Report]:
    """
    Vzorové zprávy podobné té, která se píše: nejlépe stejný sport a stejné testy. Ze
    stejného testovacího dne se nebere a z jednoho dne stačí jedna (čtenáři mají týž text).
    """
    candidates = (Report.objects.filter(organization=session.organization, is_example=True)
                  .exclude(status=Report.Status.DRAFT).exclude(kind=Report.Kind.GENETICS)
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

    out, texts = [], set()
    for report in sorted(candidates, key=score, reverse=True):
        if usable_example(report) and report.summary not in texts:
            texts.add(report.summary)
            out.append(report)
    return out[:MAX_EXAMPLES]


def cites_sources(audience: str) -> bool:
    """
    Odkazy na zdroje [n] a seznam zdrojů má jen zpráva pro lékaře, a to v podrobných částech
    (rozhodnutí pracoviště 12/2026). Ve společném textu nejsou nikdy.
    """
    return audience == Audience.CLINICIAN


def fixed_rules(*, profile: bool = False) -> str:
    """Pevná pravidla; když má sport nároky, smí je model jednou dvěma větami vyložit."""
    return FIXED_RULES + ("\n" + PROFILE_RULES if profile else "")


def has_profile(session) -> bool:
    """Má sport klienta platné nároky sportu (zpráva pak má profil a model smí vykládat)?"""
    from apps.catalog.models import SportDemand
    from apps.core import modules

    sport = session.subject.sport if session is not None else None
    return (sport is not None and modules.used("naroky", sport, session.organization)
            and SportDemand.objects.filter(sport=sport, status=SportDemand.Status.ACTIVE).exists())


def period_system_prompt(organization) -> str:
    """Pokyny pro souhrn za období: pevná pravidla, styl a poznámka k období."""
    return "\n\n".join([fixed_rules(), "Styl a struktura textu:\n" + style_for(organization),
                         PERIOD_NOTE])


# Produkty dne (Co budete měřit): zpráva je má na začátku zvlášť – souhrn je neopakuje.
PRODUCT_RULE = """Pole produkty říká, co klient absolvoval a co dostává (diagnostika, kterou \
laboratoř nabízí). Zpráva to má zvlášť – v textu to neopakuj; když je produktů víc, napiš \
ke každému to hlavní, v pořadí pole produkty."""


# Tréninkové zóny (test se zónami): zpráva je má v tabulce – souhrn je jen zmíní.
ZONES_RULE = """Pole treninkove_zony obsahuje prahy ze zátěžového testu a tréninkové zóny, \
které spočítala laboratoř. Zpráva je má v tabulce zvlášť – v textu je celé neopisuj, nanejvýš \
zmiň prahy a k čemu zóny slouží; čísla ber jen z tohoto pole, přesně jak jsou zapsaná. \
Okysličení svalu (SmO2, pole okysliceni_svalu_smo2 a smo2_procent u prahů) jen popiš – \
z jaké hodnoty na jakou kleslo –, nehodnoť ho jako dobré nebo špatné."""


def system_prompt(session, *, exclude_report=None) -> str:
    rules = fixed_rules(profile=has_profile(session))
    if session is not None and session.products.exists():
        rules += "\n" + PRODUCT_RULE
    if session is not None and session.protocol_runs.filter(
            protocol__zones__isnull=False).exists():
        rules += "\n" + ZONES_RULE
    parts = [rules, "Styl a struktura textu:\n" + style_for(session.organization)]
    examples = examples_for(session, exclude=exclude_report)
    if examples:
        shown = "\n\n".join(f"--- Ukázka {i} ---\n{r.summary.strip()}"
                            for i, r in enumerate(examples, start=1))
        parts.append(
            "Vzorové texty z laboratoře – ukázka stylu, hloubky a struktury, jakou chceme. "
            "Patří JINÝM klientům: nepřebírej z nich žádná čísla ani zjištění, "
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
5. Na studie ani jiné zdroje neodkazuj: žádná čísla v hranatých závorkách, žádná jména \
autorů. Co studie zjistila (pole hlavni_zjisteni u citací), smíš použít jen jako podklad \
doporučení a nic k tomu nepřidávej; když je populace_odpovida false, formuluj doporučení opatrně.
6. Výsledky klienta uváděj jen čísly, která jsou ve faktech.
7. Když fakta obsahují pole profil_sportu (co výsledky znamenají pro sport klienta), \
navrhuj doporučení především k jeho prioritám a rezervám a drž se směru z pole \
smer_treninku u schopnosti.
8. Doporučení si přečte klient, jeho trenér i lékař: nikoho neoslovuj (piš infinitivem, \
„Zařadit…“) a nezmiňuj genetiku. Každá odrážka je jedno samostatné doporučení – diagnostik \
z nich vybírá jednotlivě."""

DEFAULT_RECOMMENDATION_STYLE = """Co navrhovat:
• Doporučení navrhuj tam, kde k tomu fakta dávají důvod: nálezy, změny přesahující \
chybu měření, stranové rozdíly nad prahem, postavení vůči normě, vývoj za víc \
měření, cíl testování a tréninkové období (pole kontext).
• Kde to jde, opři doporučení o hlavní zjištění citované studie.
• Navrhuj směr tréninku, ne předpis: dávkování (počty týdnů, sérií, opakování, zátěže) \
neuváděj – plán sestaví trenér.
• Piš srozumitelně a bez zkratek, ať doporučení rozumí i klient.
Forma: česky, věcně, v odrážkách „•“, nejvýš 6 odrážek po jedné větě, bez úvodu a závěru."""


def recommendation_prompt(organization) -> str:
    return (RECOMMENDATION_RULES + "\n\nCo a jak navrhovat:\n"
            + style_for(organization, ReportStyle.Kind.RECOMMENDATION))
