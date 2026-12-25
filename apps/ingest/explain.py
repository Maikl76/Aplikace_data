"""
Soubor, kterému aplikace nerozumí: neznámý přístroj, nebo neznámý test známého přístroje.

Metodik ho jednou vysvětlí – z jakého je přístroje, který test měří a co je ve sloupcích –
a aplikace ho rovnou načte. Příště ho pozná sama. Laborant, který přístroje nenastavuje, soubor
jedním kliknutím předá metodikovi; soubor mezitím čeká a nemusí se nahrávat znovu.
"""

from dataclasses import dataclass, field

from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from apps.catalog.models import DeviceFormat, ImportColumn, ImportProfile, Protocol

from . import device_setup as setup
from . import review, services
from .adapters import detect_adapter, registry
from .adapters.vald import (
    HUMANTRAK_CONDITIONS,
    HUMANTRAK_IDENTITY,
    _cell,
    read_rows,
)
from .models import ImportBatch

SAMPLES = setup.SAMPLE_ROWS


# --- co čeká ---------------------------------------------------------------------------------

@dataclass
class Item:
    """Jeden řádek seznamu Čeká na vás."""

    batch: ImportBatch
    detail: str
    why: str
    url: str = ""
    button: str = ""
    hand_over: bool = False             # tlačítko „Předat metodikovi“
    handed: str = ""                    # komu a kdy už je předaný
    mine: bool = True                   # soubor vidí i ten, kdo ho nahrál


def unknown_text(tests: dict, *, saved: bool = False) -> str:
    """„Test Drop Jump aplikace nezná, jeho 3 řádky se neuloží.“ (po uložení neuložily)"""
    from apps.reports.narrative import plural

    if not tests:
        return ""
    rows = sum(tests.values())
    names = ", ".join(f"„{name}“" if name else "bez názvu" for name in tests)
    one = len(tests) == 1
    return (f"{'Test' if one else 'Testy'} {names} aplikace nezná, {'jeho' if one else 'jejich'} "
            f"{rows} {plural(rows, 'řádek', 'řádky', 'řádků')} se "
            + (plural(rows, "neuložil", "neuložily", "neuložilo") if saved else "neuloží") + ".")


def known_types() -> set[tuple[str, str]]:
    """Typy testů vestavěných přístrojů (VALD), které už aplikace zná."""
    return set(ImportProfile.objects.values_list("device", "test_type"))


def unknown_tests(batch, known: set | None = None) -> tuple[dict, list[str]]:
    """Neznámé testy ze souboru: (které aplikace pořád nezná, které už mezitím někdo vysvětlil)."""
    tests = (batch.summary or {}).get("nezname_testy") or {}
    known = known_types() if known is None else known
    return ({name: rows for name, rows in tests.items() if (batch.adapter, name) not in known},
            [name for name in tests if (batch.adapter, name) in known])


def already_known(batch) -> bool:
    """Poznala by teď aplikace soubor sama? (Přístroj nebo test mezitím vysvětlil někdo jiný.)"""
    if batch.adapter:
        return not unknown_tests(batch)[0]
    with batch.raw_file.file.open("rb") as fileobj:
        return detect_adapter(fileobj, batch.organization) is not None


def _why_unknown(batch, known: set) -> str:
    if not batch.adapter:
        return "přístroj neznám"
    tests = list(unknown_tests(batch, known)[0])
    return f"test {tests[0]} neznám" if len(tests) == 1 else "testy neznám"


def handed_over(user):
    """Soubory předané metodikovi – celého pracoviště, pro toho, kdo přístroje nastavuje."""
    if user.organization_id is None:
        return ImportBatch.objects.none()
    return ImportBatch.objects.filter(
        organization=user.organization_id, summary__has_key="predano",
        status__in=(*ImportBatch.WAITING, ImportBatch.Status.COMMITTED))


def to_explain(user) -> list[ImportBatch]:
    """
    Soubory, které čekají na metodika: z přístroje, který aplikace nezná, a předané s testem,
    který nezná (mezitím ho mohl vysvětlit někdo jiný).
    """
    known = known_types()
    unknown = ImportBatch.objects.for_user(user).filter(status=ImportBatch.Status.UNKNOWN)
    return [b for b in (unknown | handed_over(user)).select_related("raw_file", "uploaded_by")
            .defer("journal").order_by("-pk")
            if b.status == ImportBatch.Status.UNKNOWN or unknown_tests(b, known)[0]]


def waiting(user, *, only_explain: bool = False) -> list[Item]:
    """
    Co čeká na odpověď: soubory s otázkami, neznámé přístroje a soubory předané metodikovi.
    ``only_explain`` = jen to, co má vysvětlit metodik (kdo neměří, na otázky neodpovídá).
    """
    from .device_views import can_edit

    explains, known = can_edit(user), known_types()
    own = [] if only_explain else list(
        ImportBatch.objects.for_user(user).filter(status__in=ImportBatch.WAITING)
        .select_related("raw_file", "uploaded_by").defer("journal").order_by("-pk"))
    seen = {b.pk for b in own}
    if explains:
        own += [b for b in to_explain(user) if b.pk not in seen]
    items = []
    for batch in own:
        summary = batch.summary or {}
        if batch.status == ImportBatch.Status.PARSED and batch.pk in seen:
            items.append(Item(batch=batch, detail=_detail(batch),
                              why=summary.get("ceka") or "zkontrolovat a uložit",
                              url=reverse("import_detail", args=[batch.pk]), button="Odpovědět"))
            continue
        item = Item(batch=batch, detail=_detail(batch), why=_why_unknown(batch, known),
                    mine=batch.pk in seen)
        if explains:
            item.url, item.button = reverse("import_explain", args=[batch.pk]), "Vysvětlit"
        elif summary.get("predano"):
            item.handed = "předáno metodikovi"
        else:
            item.hand_over = True
        items.append(item)
    return items


def _detail(batch) -> str:
    """„VALD ForceDecks · 6 klientů · Countermovement jump · 24. 12. 2026“"""
    from datetime import date

    from apps.core.cestina import datum
    from apps.reports.narrative import plural

    summary, parts = batch.summary or {}, []
    if batch.adapter:
        parts.append(batch.adapter_label)
    if n := summary.get("sportovcu"):
        parts.append(f"{n} {plural(n, 'klient', 'klienti', 'klientů')}")
    if tests := summary.get("testy"):
        parts.append(", ".join(tests[:3]) + (" a další" if len(tests) > 3 else ""))
    first, last = summary.get("datum_od"), summary.get("datum_do")
    if first:
        parts.append(datum(date.fromisoformat(first))
                     + (f" až {datum(date.fromisoformat(last))}" if last != first else ""))
    if not parts and (n := summary.get("sloupcu")):
        parts.append(f"{n} {plural(n, 'sloupec', 'sloupce', 'sloupců')}")
    return " · ".join(parts)


def hand_over(batch, user) -> None:
    """Laborant soubor předá: ukáže se každému, kdo na pracovišti nastavuje přístroje."""
    batch.summary = {**(batch.summary or {}), "predano": {
        "kdy": timezone.now().isoformat(), "kdo": user.pk}}
    batch.save(update_fields=["summary", "updated_at"])


def explainers(organization) -> int:
    """Kolik účtů pracoviště umí přístroje nastavit (kromě toho není komu předat)."""
    from apps.core import access
    from apps.core.models import User

    return sum(1 for user in User.objects.filter(organization=organization, is_active=True)
               if access.can(user, "settings_tests"))


# --- co je v souboru ------------------------------------------------------------------------------

@dataclass
class Layout:
    """Sloupce k vysvětlení a pár řádků ukázky."""

    header: list[str]
    rows: list[list[str]] = field(default_factory=list)
    header_row: int = 1
    device: str = ""                    # vestavěný přístroj (VALD), jinak prázdné
    device_name: str = ""
    test_type: str = ""                 # neznámý typ testu vestavěného přístroje

    @property
    def builtin(self) -> bool:
        return bool(self.device)

    def sample(self) -> setup.Sample:
        return setup.Sample(header_row=self.header_row, header=self.header, rows=self.rows)


def layout_of(batch, test_type: str = "") -> Layout:
    """Přečte ze souboru, co je potřeba vysvětlit; ``test_type`` = který z neznámých testů."""
    with batch.raw_file.file.open("rb") as fileobj:
        if not batch.adapter:
            sample = setup.read_sample(fileobj)
            return Layout(header=sample.header, rows=sample.rows, header_row=sample.header_row)
        rows = read_rows(fileobj)
    tests = list(unknown_tests(batch)[0])
    wanted = test_type if test_type in tests else (tests[0] if tests else "")
    return _builtin_layout(batch.adapter, rows, wanted)


def _builtin_layout(adapter: str, rows: list[list], test_type: str) -> Layout:
    """Neznámý test z VALD: jen sloupce s hodnotami; kdo a kdy aplikace u VALD ví."""
    if adapter == ImportProfile.Device.VALD_FORCEDECKS:
        at = next(i for i, row in enumerate(rows) if row and _cell(row[0]) == "Athlete")
        header = [_cell(c) for c in rows[at]]
        type_at, first = header.index("Test Type"), header.index("Trial") + 1
        keep = [i for i, name in enumerate(header) if i >= first and name
                and "(Left)" not in name and "(Right)" not in name]
    else:
        at = 0
        header = [_cell(c) for c in rows[at]]
        type_at = header.index("Test")
        keep = [i for i, name in enumerate(header)
                if name and name not in HUMANTRAK_IDENTITY and name not in HUMANTRAK_CONDITIONS]
    body = [row for row in rows[at + 1:]
            if len(row) > type_at and _cell(row[type_at]) == test_type][:SAMPLES]
    return Layout(
        header=[header[i] for i in keep], header_row=at + 1, device=adapter,
        rows=[[setup._display(row[i]) if i < len(row) else "" for i in keep] for row in body],
        device_name=registry[adapter].label.split(" (")[0], test_type=test_type)


# --- uložení vysvětlení a načtení souboru -------------------------------------------------------------

def save_builtin(layout: Layout, *, protocol: Protocol, mappings, organization) -> dict:
    """Nový typ testu vestavěného přístroje: který je to test a které sloupce se načítají."""
    profile = ImportProfile.objects.create(
        organization=organization, device=layout.device, test_type=layout.test_type,
        protocol=protocol)
    created = setup.fill_metrics(mappings, protocol, organization)
    for item in mappings:
        ImportColumn.objects.update_or_create(
            profile=profile, column=item.column,
            defaults={"metric": item.metric, "factor": item.factor or 1.0, "with_sides": True})
        setup._add_to_protocol(protocol, item.metric, "B", "")
    return {"sloupcu": len(mappings), "novych_metrik": created}


def load_waiting(organization, *, skip=None) -> list[tuple[ImportBatch, dict | None]]:
    """
    Soubory, které čekaly na vysvětlení přístroje nebo testu, který už aplikace zná: načte je
    a jasné uloží. Vrací jen ty, které přestaly být neznámé.
    """
    loaded = []
    for batch in ImportBatch.objects.filter(
            organization=organization, status=ImportBatch.Status.UNKNOWN).exclude(
            pk=skip).select_related("raw_file", "uploaded_by").order_by("pk"):
        try:
            batch, result = load_explained(batch)
        except services.ImportError_:
            continue                      # soubor na disku chybí: nahraje se znovu, nebo zahodí
        if batch.status != ImportBatch.Status.UNKNOWN:
            loaded.append((batch, result))
    return loaded


def load_explained(batch) -> tuple[ImportBatch, dict | None]:
    """
    Vysvětlený soubor rovnou načte – pod účtem toho, kdo ho nahrál. Vrací (soubor, výsledek
    uložení nebo None, když se aplikace ještě na něco ptá).
    """
    user = batch.uploaded_by
    if batch.status == ImportBatch.Status.COMMITTED:
        try:                       # známé testy už uložené jsou, doplní se jen ten vysvětlený
            batch = services.load_again(batch.raw_file, user=user,
                                        organization=batch.organization)
        except services.NothingNew:
            batch.refresh_from_db()
            return batch, None
    else:
        code = batch.adapter
        if not code:
            with batch.raw_file.file.open("rb") as fileobj:
                code = detect_adapter(fileobj, batch.organization)
        if not code:
            return batch, None
        services.read_again(batch, user=user, adapter_code=code)
    if batch.status != ImportBatch.Status.PARSED:
        return batch, None
    _, result = review.process(batch, user)
    return batch, result


def guess_protocol(metric_ids: set, protocols, test_type: str = ""):
    """
    Který test to asi je: podle názvu (typ testu z VALD), jinak ten, jehož ukazatele soubor
    nejvíc připomíná. Když nic nevychází jasně, nic se nepředvolí.
    """
    from .matching import similarity, tokens

    protocols = list(protocols)
    if test_type:
        scored = [(similarity(tokens(test_type), tokens(p.name)), p) for p in protocols]
    else:
        # shoda u klíčového ukazatele testu rozhodne, když by jich vyšlo víc stejně
        points: dict[int, float] = {}
        for protocol, metric, primary in Protocol.objects.filter(
                pk__in=[p.pk for p in protocols]).exclude(protocol_metrics=None).values_list(
                "pk", "protocol_metrics__metric", "protocol_metrics__is_primary"):
            if metric in metric_ids:
                points[protocol] = points.get(protocol, 0) + (1.5 if primary else 1)
        scored = [(points.get(p.pk, 0), p) for p in protocols]
    scored.sort(key=lambda pair: -pair[0])
    if not scored or not scored[0][0] or (test_type and scored[0][0] < 0.8):
        return None
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return None
    return scored[0][1]


def device_of(user, sample: setup.Sample) -> DeviceFormat | None:
    """Přístroj, který tuhle tabulku už zná (ať se nezakládá podruhé)."""
    from .adapters.table import match_score

    rows = [[]] * (sample.header_row - 1) + [sample.header, *sample.rows]
    best = None
    for device in DeviceFormat.objects.filter(is_active=True).filter(
            Q(organization=user.organization) | Q(organization=None)):
        profile = device.profile()
        columns = [c.column for c in profile.columns.all()] if profile else []
        score = match_score(rows, device, columns)
        if score and (best is None or score > best[0]):
            best = (score, device)
    return best[1] if best else None
