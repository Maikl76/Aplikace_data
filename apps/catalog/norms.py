"""
Sjednocení volně psaných hodnot normy (úroveň, strana, režim) na kódy.

Dřív byly tato pole volný text, takže v nich mohlo být „elite“, „Levá“
nebo „con“. Výběr normy je porovnával s kódy sportovce a měření a volný
text nikdy neseděl – norma pro elitní levou stranu se tak použila na
rekreačního sportovce vpravo. Tady se text převádí na kód; co nejde
převést, zůstane prázdné (= norma platí obecně) a původní text se
zapíše do poznámky, aby se nic neztratilo.
"""

LEVELS = {
    "rec": "rec", "rekreacni": "rec", "recreational": "rec", "amater": "rec",
    "amateur": "rec", "hobby": "rec",
    "trained": "trained", "trenovany": "trained", "trenovani": "trained",
    "vykonnostni": "trained", "competitive": "trained", "sub-elite": "trained",
    "subelite": "trained", "regional": "trained", "regionalni": "trained",
    "national": "national", "narodni": "national", "narodni uroven": "national",
    "intl": "intl", "international": "intl", "mezinarodni": "intl",
    "mezinarodni uroven": "intl", "elite": "intl", "elitni": "intl", "vrcholovy": "intl",
    "vrcholova": "intl", "olympic": "intl", "professional": "intl", "profesionalni": "intl",
}
SIDES = {
    "l": "L", "left": "L", "leva": "L", "levá": "L",
    "r": "R", "right": "R", "prava": "R", "pravá": "R",
    "b": "B", "bilateral": "B", "both": "B", "obe": "B", "oboustranne": "B",
    "d": "D", "dominant": "D", "dominantni": "D",
    "n": "N", "nondominant": "N", "non-dominant": "N", "nedominantni": "N",
}
MODES = {
    "con": "con", "concentric": "con", "koncentricky": "con", "koncentricka": "con",
    "ecc": "ecc", "eccentric": "ecc", "excentricky": "ecc", "excentricka": "ecc",
    "iso": "iso", "isometric": "iso", "izometricky": "iso", "izometricka": "iso",
}


def _fold(text: str) -> str:
    import unicodedata

    plain = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return " ".join(plain.lower().replace("_", " ").split())


def normalize(value, table: dict) -> str | None:
    """Kód pro zapsanou hodnotu; None, když nejde poznat (prázdná hodnota -> \"\")."""
    if value is None or not str(value).strip():
        return ""
    return table.get(_fold(value), table.get(str(value).strip().lower()))


def normalize_fields(data: dict) -> list[str]:
    """
    Upraví level/side/mode v ``data`` na kódy. Vrací, co se nepodařilo
    převést (a tedy se vymazalo), ve tvaru „úroveň: elite“.
    """
    lost = []
    for field, table, label in (("level", LEVELS, "úroveň"), ("side", SIDES, "strana"),
                                ("mode", MODES, "režim")):
        if field not in data:
            continue
        code = normalize(data[field], table)
        if code is None:
            lost.append(f"{label}: {data[field]}")
            code = ""
        data[field] = code
    return lost


# --- rozhodování: pro jednu skupinu platí jen jedna norma ------------------------------------
#
# Stejně jako u MDC a SWC (apps.catalog.thresholds): návrh (od kolegy, od AI z literatury)
# začne platit, až ho přijme ten, kdo za ukazatel odpovídá – metodik produktu, u normy pro
# sport i metodik toho sportu. Vedle normy z literatury může pro tutéž skupinu platit i jedna
# norma s vlastními hodnotami laboratoře (Norm.lab_value) – zpráva ukáže obě srovnání.
# Nahrazení a vyřazení platné normy chce odůvodnění; nahrazená, vyřazená a odmítnutá
# norma zůstává v historii. Změna čísel nebo skupiny = nová verze; citaci, DOI a poznámku
# jde opravit přímo (correct_text).

class NormError(Exception):
    """Rozhodnutí o normě nejde provést – uživatel se má dozvědět proč."""


def _norm_model():
    from .models import Norm

    return Norm


def _person(user) -> str:
    """Celé jméno do záznamu (přenáší se s katalogem – přihlašovací jméno ne)."""
    return user.get_full_name() if user is not None else ""


def may_decide(user, metric, sport=None) -> bool:
    """Kdo přijme, nahradí a vyřadí normu – stejné pravidlo jako u MDC a SWC."""
    from . import thresholds

    return thresholds.may_decide(user, metric, sport)


def may_propose(user) -> bool:
    """Navrhnout normu smí každý s nastavením testů nebo sportů."""
    from . import thresholds

    return thresholds.may_propose(user)


def active_for_scope(norm, *, exclude=None):
    """
    Platná norma téže skupiny a téhož druhu – z literatury, nebo vlastní hodnoty laboratoře
    (nebo None). Jako u MDC a jako při výběru normy pro sportovce se pracoviště nerozlišuje –
    sdílená norma je tatáž skupina.
    """
    Norm = _norm_model()
    exclude_pk = getattr(exclude, "pk", exclude)
    for other in (Norm.objects.filter(metric_id=norm.metric_id, status=Norm.Status.ACTIVE,
                                      lab_value=norm.lab_value)
                  .select_related("sport", "protocol")):
        if other.scope_key == norm.scope_key and other.pk != exclude_pk:
            return other
    return None


def activate(norm, *, user=None, reason: str = ""):
    """
    Norma začne platit pro svou skupinu. Dosavadní platná norma téže skupiny
    se nahradí – to chce odůvodnění.
    """
    from django.db import transaction
    from django.utils import timezone

    Norm = _norm_model()
    reason = (reason or "").strip()
    with transaction.atomic():
        current = active_for_scope(norm, exclude=norm)
        if current is not None and not reason:
            raise NormError(f"Pro skupinu „{norm.scope_label}“ už platí norma "
                            f"{current.values_text} ({current.short_source}) – napište, proč "
                            "ji nahrazujete.")
        norm.status = Norm.Status.ACTIVE
        norm.reason = reason
        norm.decided_by = user
        norm.decided_by_name = _person(user)
        norm.decided_at = timezone.now()
        norm.save()
        if current is not None:
            current.status = Norm.Status.REPLACED
            current.replaced_by = norm
            current.save(update_fields=["status", "replaced_by", "updated_at"])
    return norm


def replace(old, new, *, reason: str = ""):
    """
    Nová verze normy nahradí tu, ze které vznikla – i když se změnila skupina
    (např. z „ženy · národní úroveň“ na všechny). Stará zůstane v historii.
    """
    Norm = _norm_model()
    old.refresh_from_db()
    if old.status != Norm.Status.ACTIVE or old.pk == new.pk:
        return old
    old.status = Norm.Status.REPLACED
    old.replaced_by = new
    old.save(update_fields=["status", "replaced_by", "updated_at"])
    return old


def retire(norm, *, user=None, reason: str = ""):
    """Platná norma přestane platit (bez náhrady) – vždy s odůvodněním."""
    from django.utils import timezone

    Norm = _norm_model()
    reason = (reason or "").strip()
    if norm.status != Norm.Status.ACTIVE:
        raise NormError("Vyřadit jde jen platnou normu.")
    if not reason:
        raise NormError("Napište, proč normu vyřazujete.")
    norm.status = Norm.Status.RETIRED
    norm.reason = reason
    norm.decided_by = user
    norm.decided_by_name = _person(user)
    norm.decided_at = timezone.now()
    norm.save()
    return norm


def reject(norm, *, user=None, reason: str = ""):
    """Návrh se nepoužije; zůstane v historii (i s důvodem, je-li uveden)."""
    from django.utils import timezone

    Norm = _norm_model()
    if norm.status != Norm.Status.PROPOSED:
        raise NormError("Odmítnout jde jen návrh.")
    norm.status = Norm.Status.REJECTED
    norm.reason = (reason or "").strip()
    norm.decided_by = user
    norm.decided_by_name = _person(user)
    norm.decided_at = timezone.now()
    norm.save()
    return norm


def propose(metric, *, user=None, organization=None, **fields):
    """Nový návrh normy (nepoužívá se, dokud ho odpovědný metodik nepřijme)."""
    Norm = _norm_model()
    return Norm.objects.create(metric=metric, organization=organization,
                               status=Norm.Status.PROPOSED, proposed_by=user,
                               proposed_by_name=_person(user), **fields)


TEXT_FIELDS = ("source_citation", "source_doi", "note", "article")


def correct_text(norm, **values) -> list[str]:
    """
    Oprava citace, DOI, poznámky nebo článku bez nové verze (překlep, doplněné
    DOI). Čísla a skupina se tak měnit nedají – to je nová verze s odůvodněním.
    Vrací názvy změněných polí.
    """
    changed = []
    for name in TEXT_FIELDS:
        if name in values and getattr(norm, name) != values[name]:
            setattr(norm, name, values[name])
            changed.append(name)
    if changed:
        norm.save(update_fields=[*changed, "updated_at"])
    return changed
