"""
Analytická vrstva: srovnání s normou, změna v čase, asymetrie.

Všechno pracuje obecně nad MetricDef a kvalifikátory – proto tu není
nic specifického pro force plate nebo izokinetiku. Přidáním nového
protokolu do katalogu tyhle funkce začnou fungovat i pro něj.
"""

from collections import defaultdict
from dataclasses import dataclass

from apps.catalog.models import Direction, Norm
from apps.measurements.models import Measurement, Side


@dataclass
class ChangeResult:
    """Výsledek srovnání dvou měření téže metriky."""

    delta: float
    is_real: bool          # přesahuje MDC (chybu měření)?
    is_worthwhile: bool    # přesahuje SWC (praktickou významnost)?
    is_improvement: bool | None
    text: str


def compare_to_previous(metric, current: float, previous: float) -> ChangeResult:
    """
    Nahrazuje interpretuj_graf() z původní aplikace. Rozdíl: bez MDC
    neřekne "zlepšení", ale "v pásmu chyby měření" – což je poctivější.
    """
    from apps.catalog.thresholds import mdc_on

    delta = current - previous
    if not mdc_on():                # MDC vypnuté (Co aplikace ukazuje) – jen o kolik
        return ChangeResult(delta, False, False, None,
                            f"{metric.name}: změna {delta:+.{metric.decimals}f} {metric.unit}.")
    is_real = metric.change_is_real(delta)
    is_worthwhile = metric.change_is_worthwhile(delta)

    if metric.direction == Direction.HIGHER:
        improvement = delta > 0
    elif metric.direction == Direction.LOWER:
        improvement = delta < 0
    else:
        improvement = None

    if metric.mdc is None:
        text = (f"{metric.name}: změna {delta:+.{metric.decimals}f} {metric.unit}. "
                f"Pro metriku není stanovena MDC, změnu nelze odlišit od chyby měření.")
    elif not is_real:
        text = (f"{metric.name}: změna {delta:+.{metric.decimals}f} {metric.unit} "
                f"nepřesahuje nejmenší detekovatelnou změnu (MDC {metric.mdc:g}) – "
                f"bez prokazatelného posunu.")
    else:
        smer = "zlepšení" if improvement else "zhoršení" if improvement is False else "posun"
        text = (f"{metric.name}: {smer} o {abs(delta):.{metric.decimals}f} {metric.unit} "
                f"(přesahuje MDC {metric.mdc:g}).")

    return ChangeResult(delta, is_real, is_worthwhile, improvement, text)


NEED_SD = "sd"                  # průměr ± SD: z-skóre, pásmo v grafu, pravidla, genetika
NEED_PERCENTILES = "percentily"  # percentily: postavení „mezi P50 a P75“


class NormIndex:
    """
    Platné normy načtené jedním dotazem pro celou zprávu nebo kartu klienta.

    Hledání normy běželo pro každý řádek tabulky zvlášť – u zprávy přes
    sto dotazů. Tady se načtou jednou a dál se jen vybírá v paměti.
    Návrhy, nahrazené a vyřazené normy se nepoužívají.

    ``own_data`` = pracoviště, jehož vlastní data (interní reference) rozhodují
    o postavení dřív než norma (docs/postaveni.md) – jen ve zprávě a v laboratoři,
    nikdy na vnějším vchodu (čte měření klientů). ``own_metrics`` = jen tyto ukazatele
    (ukázka jednoho výsledku nečte měření všech).
    """

    def __init__(self, *, own_data=None, own_metrics=None):
        self._by_metric: dict[int, list] = defaultdict(list)
        for norm in (Norm.objects.filter(status=Norm.Status.ACTIVE)
                     .select_related("sport", "protocol")):
            self._by_metric[norm.metric_id].append(norm)
        self._thresholds = None
        self._own_org, self._own_metrics = own_data, own_metrics
        self._own = None
        self._mass: dict = {}

    def mass_on(self, subject, day):
        """Hmotnost klienta v den měření (jednou na klienta a den)."""
        key = (getattr(subject, "pk", None), day)
        if key not in self._mass:
            self._mass[key] = body_mass_on(subject, day)
        return self._mass[key]

    @property
    def own(self):
        """Vlastní data pracoviště (ReferenceIndex) – None, když je pracoviště nemá zapnutá."""
        if self._own_org is None or not getattr(self._own_org, "reference_enabled", False):
            return None
        if self._own is None:
            from .reference import ReferenceIndex

            self._own = ReferenceIndex(self._own_org, only=self._own_metrics)
        return self._own

    def for_metric(self, metric) -> list:
        return self._by_metric.get(metric.pk, [])

    @property
    def thresholds(self):
        """MDC a SWC pro skupiny klientů – načtou se, až je někdo potřebuje."""
        if self._thresholds is None:
            from apps.catalog.thresholds import ThresholdIndex

            self._thresholds = ThresholdIndex()
        return self._thresholds


UNSET = object()


def body_mass_on(subject, day):
    """
    Hmotnost klienta v den měření – hodnota dne ukazatele tělesná hmotnost (body_mass)
    z platných pokusů toho dne; None, když se ten den nevážil (nebo klient není uložený).
    """
    from django.utils import timezone

    from apps.catalog.models import MetricDef

    if getattr(subject, "pk", None) is None:
        return None
    day = day or timezone.localdate()
    values = list(Measurement.objects.counted().filter(
        metric__code="body_mass",
        trial__protocol_run__session__subject=subject,
        trial__protocol_run__session__date=day).order_by("trial__number")
        .values_list("value", flat=True))
    if not values:
        return None
    metric = MetricDef.objects.filter(code="body_mass").order_by("pk").first()
    return metric.day_value(values) if metric is not None else sum(values) / len(values)


def _usable(norm, need) -> bool:
    if need == NEED_SD:
        return norm.has_sd
    if need == NEED_PERCENTILES:
        return norm.has_percentiles
    return norm.is_usable


def find_norm(metric, subject, *, side="", mode="", speed=None, protocol=None, day=None,
              norms=None, need=None, mass=UNSET, lab=None):
    """
    Nejkonkrétnější platná norma, která na klienta a měření sedí (věk v den
    ``day``, jinak dnes) a má hodnoty pro daný účel: ``need="sd"`` průměr ± SD
    (z-skóre, pásmo v grafu, pravidla), ``need="percentily"`` percentily
    (postavení), bez ``need`` jakékoli použitelné hodnoty. Norma bez hodnot
    pro daný účel tak nezastíní obecnější normu, která je má.

    Norma s vyplněným kritériem platí jen tam, kde kritérium sedí: norma
    pro mezinárodní úroveň se nepoužije na rekreační úroveň (ani na
    klienta bez vyplněné úrovně), norma pro levou stranu ne na pravou
    a norma pro juniory ne na klienta, jehož věk neznáme. Prázdné
    kritérium = norma platí obecně. Ze stejně konkrétních platí novější
    (models.GroupScope – stejně jako u MDC a SWC).

    Podmínka hmotnosti (Norm.mass_min/mass_max) se porovná s hmotností klienta
    v den měření – zjistí se, až když ji některá norma potřebuje; ``mass`` ji může
    zadat přímo (smyšlený klient ve Zkoušce na hodnotě).

    ``lab``: None = kterákoli norma, False = jen z literatury, True = jen vlastní hodnoty
    laboratoře (Norm.lab_value) – zpráva ukazuje obojí vedle sebe.
    """
    if norms is not None:
        candidates = norms.for_metric(metric)
    else:
        candidates = (Norm.objects.filter(metric=metric, status=Norm.Status.ACTIVE)
                      .select_related("sport", "protocol"))
    age = subject.age_on(day)
    best = None
    for norm in candidates:
        if not _usable(norm, need):
            continue
        if lab is not None and bool(getattr(norm, "lab_value", False)) != lab:
            continue
        weight = None
        if getattr(norm, "has_mass", False):
            if mass is UNSET:
                mass = (norms.mass_on(subject, day) if norms is not None
                        else body_mass_on(subject, day))
            weight = mass
        if not norm.matches(subject, age=age, side=side, mode=mode, speed=speed,
                            protocol=protocol, mass=weight):
            continue
        # stejně konkrétní: norma z literatury před vlastními hodnotami laboratoře, pak novější
        rank = (norm.specificity, not getattr(norm, "lab_value", False), norm.pk)
        if best is None or rank > best[0]:
            best = (rank, norm)
    return best[1] if best else None


def asymmetry_index(left: float, right: float) -> float:
    """
    Rozdíl stran v procentech vztažený k silnější straně.

    Tohle je ta funkce, kvůli které jsou kvalifikátory poli a ne součástí
    názvu metriky: jedno pravidlo "rozdíl > 10 %" pak platí pro force
    plate, izokinetiku, sílu úchopu i segmentální složení těla.
    """
    stronger = max(abs(left), abs(right))
    if stronger == 0:
        return 0.0
    return (left - right) / stronger * 100.0


def asymmetries_for_run(protocol_run, *, threshold_pct: float = 10.0) -> list[dict]:
    """Projde všechny metriky provedení a spáruje levou a pravou stranu."""
    measurements = (
        Measurement.objects.counted()
        .filter(trial__protocol_run=protocol_run)
        .select_related("metric").order_by("trial__number")
    )

    by_key: dict[tuple, dict[str, list[float]]] = {}
    for m in measurements:
        if m.side not in (Side.LEFT, Side.RIGHT):
            continue
        by_key.setdefault(m.qualifier_key, {}).setdefault(m.side, []).append(m.value)

    results, norms = [], None
    for key, sides in by_key.items():
        if Side.LEFT not in sides or Side.RIGHT not in sides:
            continue
        metric = next(m.metric for m in measurements if m.qualifier_key == key)
        left, right = metric.day_value(sides[Side.LEFT]), metric.day_value(sides[Side.RIGHT])
        index = asymmetry_index(left, right)
        exceeds = abs(index) > threshold_pct
        if exceeds:
            norms = norms or NormIndex()
            exceeds = not _sides_differ_normally(protocol_run, metric, key, index, norms)
        results.append({
            "metric": metric,
            "qualifiers": {"mode": key[1], "speed": key[2], "segment": key[3]},
            "left": left,
            "right": right,
            "index_pct": index,
            "exceeds_threshold": exceeds,
        })
    return sorted(results, key=lambda r: abs(r["index_pct"]), reverse=True)


def _sides_differ_normally(protocol_run, metric, key, index, norms) -> bool:
    """
    Obecná hranice rozdílu stran neplatí, když je po ruce něco přesnějšího: u poměru cílové
    pásmo a u klienta s normou zvlášť pro dominantní stranu ta norma (v tenisu je hrající paže
    silnější běžně). Slabší dominantní strana běžná není a hlásí se dál.
    """
    if metric.direction == Direction.OPTIMAL:
        return True
    session = protocol_run.session
    dominant = session.subject.dominant_side
    if (Side.LEFT if index > 0 else Side.RIGHT) != dominant:
        return False
    norm = find_norm(metric, session.subject, side=dominant, mode=key[1], speed=key[2],
                     protocol=protocol_run.protocol, day=session.date, norms=norms)
    return norm is not None and norm.side == Side.DOMINANT
