"""
Objednávky a zaměření z Metodiky testování.

- položka nabídky může ukazovat na zaměření: klient, který neuvede sport, ho po
  schválení dostane; položka bez vybraných testů se měří podle baterie zaměření
  (pro kategorii z objednávky) – testy se udržují na jednom místě;
- vybrané testy u položky a sport, který klient uvedl, mají přednost;
- vazba vede jen z objednávek: zaměření a baterie o objednávkách nevědí a bez
  nich fungují stejně (smazání zaměření nabídku nesmaže, jen ji odpojí);
- přenos katalogu nese zaměření položky nabídky.
"""

from datetime import date

from django.test import Client

from apps.booking.models import BookingRequest, Offer
from apps.catalog import transfer
from apps.catalog.models import BatteryItem, Protocol, TestBattery
from apps.ingest.adapters.vald import identity_ids
from apps.measurements.models import TestSession
from apps.subjects.models import Sport, Subject, SubjectExternalId
from tests.test_objednavky import jednotlivec, lab  # noqa: F401  (fixtura)


def _kondice(org):
    focus = Sport.objects.create(organization=org, code="kondice", name="Kondice a zdraví",
                                 kind=Sport.Kind.OTHER)
    battery = TestBattery.objects.create(organization=org, sport=focus)
    for order, code in enumerate(("bodycomp", "grip", "cmj"), start=1):
        BatteryItem.objects.create(battery=battery, protocol=Protocol.objects.get(code=code),
                                   order=order)
    offer = Offer.objects.create(organization=org, kind=Offer.Kind.PACKAGE,
                                 name="Kondice pro rekreanty", price=1200, focus=focus)
    return focus, battery, offer


def _approve(staff, booking):
    staff.post(f"/objednavky/{booking.pk}/vyridit/", {"akce": "schvalit", "zprava": ""})
    booking.refresh_from_db()
    assert booking.status == "schvalena"


def test_balicek_zamereni_meri_podle_baterie_a_klient_dostane_zamereni(lab):  # noqa: F811
    org, _, slot, _, staff = lab
    focus, battery, offer = _kondice(org)
    assert [p.code for p in offer.tests()] == ["bodycomp", "grip", "cmj"]

    # klient vidí, co balíček obsahuje; laboratoř vidí vazbu na zaměření
    assert "Síla stisku" in Client().get("/objednavka/").content.decode()
    offers_page = staff.get("/objednavky/nabidka/").content.decode()
    assert "zaměření Kondice a zdraví" in offers_page and "testy podle jeho baterie" in offers_page

    Client().post("/objednavka/", jednotlivec(slot, [offer], sport=""))
    booking = BookingRequest.objects.get()
    assert booking.focus() == focus
    detail = staff.get(f"/objednavky/{booking.pk}/").content.decode()
    assert "po schválení dostane zaměření Kondice a zdraví" in detail

    _approve(staff, booking)
    subject = Subject.objects.get()
    assert subject.sport == focus
    session = TestSession.objects.get(subject=subject)
    assert session.battery == battery
    assert sorted(r.protocol.code for r in session.protocol_runs.all()) == ["bodycomp", "cmj",
                                                                            "grip"]


def test_sport_klienta_a_vybrane_testy_maji_prednost(lab):  # noqa: F811
    org, offers, slot, _, staff = lab
    focus, battery, offer = _kondice(org)
    # vybrané testy u položky: baterie zaměření se nepoužije
    offers["silova"].focus = focus
    offers["silova"].save()
    assert [p.code for p in offers["silova"].tests()] == ["cmj", "imtp"]
    assert offers["silova"].battery() is None

    # klient uvedl sport: dostane ho on, testy jsou z baterie zaměření
    Client().post("/objednavka/", jednotlivec(slot, [offer], sport="Atletika"))
    booking = BookingRequest.objects.get()
    _approve(staff, booking)
    subject = Subject.objects.get()
    assert subject.sport.name == "Atletika" and subject.sport.is_sport
    session = TestSession.objects.get(subject=subject)
    assert sorted(r.protocol.code for r in session.protocol_runs.all()) == ["bodycomp", "cmj",
                                                                            "grip"]


def test_klient_bez_zamereni_ho_dostane_k_puvodni_karte(lab):  # noqa: F811
    org, _, slot, _, staff = lab
    focus, _, offer = _kondice(org)
    old = Subject.objects.create(organization=org, code="FTVS-0100")       # bez zaměření
    for system, value in identity_ids("Jana Nováková", date(1998, 3, 12)).items():
        SubjectExternalId.objects.create(subject=old, system=system, value=value)
    Client().post("/objednavka/", jednotlivec(slot, [offer], sport=""))
    _approve(staff, BookingRequest.objects.get())
    old.refresh_from_db()
    assert Subject.objects.count() == 1 and old.sport == focus


def test_zamereni_a_baterie_na_objednavkach_nezavisi(lab):  # noqa: F811
    org, offers, _, _, _ = lab
    focus, battery, offer = _kondice(org)
    # zaměření nemá k objednávkám žádnou vazbu (ani zpětnou)
    related = {f.related_model._meta.app_label for f in Sport._meta.get_fields()
               if f.is_relation and f.related_model is not None}
    assert "booking" not in related
    assert "booking" not in {f.related_model._meta.app_label
                             for f in TestBattery._meta.get_fields()
                             if f.is_relation and f.related_model is not None}
    # baterie se vybírá stejně bez jediné položky nabídky
    Offer.objects.all().delete()
    client = Subject.objects.create(organization=org, code="FTVS-0200", sport=focus)
    assert TestBattery.for_subject(client) == battery

    # smazání zaměření nabídku nesmaže, jen ji odpojí
    offer = Offer.objects.create(organization=org, name="Kondice", price=900, focus=focus)
    client.delete()
    focus.delete()
    offer.refresh_from_db()
    assert offer.focus is None and offer.tests() == []


def test_prenos_katalogu_nese_zamereni_nabidky(lab):  # noqa: F811
    org, _, _, _, _ = lab
    focus, _, offer = _kondice(org)
    data = transfer.export_catalog()
    item = next(o for o in data["nabidka"] if o["name"] == "Kondice pro rekreanty")
    assert item["zamereni"] == {"code": "kondice", "name": "Kondice a zdraví",
                                "organizace": "ftvs", "druh": "jine"}
    assert all("zamereni" not in o for o in data["nabidka"] if o["name"] != offer.name)
    Offer.objects.filter(pk=offer.pk).update(focus=None)
    transfer.import_catalog(data)
    offer.refresh_from_db()
    assert offer.focus == focus
    # starší soubor bez zaměření vazbu nesmaže
    del item["zamereni"]
    transfer.import_catalog(data)
    offer.refresh_from_db()
    assert offer.focus == focus
