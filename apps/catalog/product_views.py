"""
Produkty – Metodika testování → Produkty (docs/produkty.md).

Produkt je diagnostika, kterou laboratoř klientovi nabízí: co klient absolvuje, co
dostane a které testy se měří. Testy jsou samostatné (Metodika testování → Další nastavení → Testy);
produkt je jen jejich výběr (``TestKind.protocols``) a jeden test může být ve více
produktech. Přidání ani odebrání testu z produktu test nemění, nemaže ani nebere
naměřená data. Produkt je zároveň oblastí odpovědnosti: test (ukazatele, MDC, popisy)
nastavuje správce a metodik, který odpovídá za některý produkt, ve kterém test je
(``Access.families`` = kódy produktů, totéž co v Nastavení → Kolegové).

Stránky:
- seznam ``/sporty/produkty/`` – u každého produktu, jak daleko je, a jedno tlačítko (Začít,
  Pokračovat, Otevřít), které vede přesně tam, kde se má pokračovat; dole Nový produkt;
- stránka produktu ``/sporty/produkty/<kód>/?krok=1|2|3`` – tři kroky za sebou: co klient
  absolvuje a dostane → které testy se měří → co zpráva o výsledcích řekne (čtyři otázky
  u každého hlavního výsledku, apps/catalog/result_views.py). Volitelný modul, kdo za produkt
  odpovídá, pořadí a smazání jsou sbalené v Dalších možnostech.

Co je u produktu hotové a co je na řadě, počítá apps/catalog/answers.py.

Kdo co smí:
- nový produkt založí účet s nastavením testů (metodik) a rovnou za něj odpovídá;
- upravit, seřadit, přidávat a odebírat testy, určit odpovědné a smazat smí správce
  a metodik, který za produkt odpovídá;
- smazat jde produkt vždy (s potvrzením): testy, ukazatele i naměřená data zůstanou,
  šablony zpráv produktu se smažou, jeho moduly se stanou samostatnými produkty,
  testovací dny si ho přestanou pamatovat a vydané zprávy se nemění;
- z vnějšího vchodu (internet) se přístupy kolegů nemění: odpovědné metodiky určit,
  produkt smazat a – metodikovi s výběrem produktů – nový produkt založit jde jen
  z laboratoře.

Ceny ani DPH tu nejsou: jde jen o diagnostiku a zprávu z ní.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Max
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.text import slugify

from apps.core import access, entrance
from apps.core.audit import record
from apps.core.models import Access, AuditLog, Role, User

from . import answers, result_preview
from . import protocol_setup as setup
from .models import MetricDef, Protocol, ProtocolMetric, TestKind

STEPS = {"1": "Pro klienta", "2": "Testy", "3": "Co zpráva řekne"}


def may_manage(user, kind: TestKind) -> bool:
    """Správce, nebo metodik s nastavením testů, který za produkt odpovídá."""
    return access.manage(user) or (setup.can_edit(user)
                                   and access.family_allowed(user, kind.code))


def _new_code(name: str) -> str:
    base = slugify(name)[:20].strip("-") or "produkt"
    code, n = base, 2
    while TestKind.objects.filter(code=code).exists():
        suffix = f"-{n}"
        code, n = base[:20 - len(suffix)] + suffix, n + 1
    return code


def _methodologists(organization):
    return list(User.objects.filter(organization=organization, role=Role.METHODOLOGIST,
                                    is_active=True)
                .select_related("access").order_by("last_name", "first_name", "username"))


def _name(user) -> str:
    return user.get_full_name() or user.get_username()


def _restricted(user) -> bool:
    """Metodik s výběrem produktů (ne „všechny produkty“) a s nastavením testů."""
    profile = getattr(user, "access", None)
    return (profile is not None and not profile.all_families
            and access.can(user, "settings_tests"))


def _gets_kind(user) -> bool:
    """Dostane účet nový produkt do svého rozsahu? (Metodik s výběrem produktů ano.)"""
    profile = access.profile(user)
    return profile is not None and not profile.all_families


def _set_kind(request, target, kind: TestKind, *, add: bool, why: str) -> bool:
    """Přidá nebo odebere produkt v rozsahu kolegy; zapíše do historie jeho přístupu."""
    profile = access.profile(target)
    if profile is None or profile.all_families:
        return False
    codes = list(profile.families or [])
    if add == (kind.code in codes):
        return False
    codes = codes + [kind.code] if add else [c for c in codes if c != kind.code]
    profile.families = codes
    profile.updated_by = request.user
    profile.save(update_fields=["families", "updated_by", "updated_at"])
    access.forget(target)
    labels = TestKind.labels()
    record(request, AuditLog.Action.UPDATE, target, kolega=target.get_username(),
           nastaveni="pristup", produkty=[labels.get(c, c) for c in codes], zmena=why)
    return True


def _anchor(kind: TestKind, step=None):
    """Zpět na stránku produktu (na krok, ze kterého se přišlo)."""
    url = reverse("product_detail", args=[kind.code])
    return redirect(f"{url}?krok={step}" if str(step or "") in STEPS else url)


def _in_display_order(kinds: list) -> list:
    """Samostatné produkty v pořadí a hned pod každým jeho moduly (modul bez rodiče samostatně)."""
    ids = {k.pk for k in kinds}
    top = [k for k in kinds if k.parent_id is None or k.parent_id not in ids]
    shown = []
    for kind in top:
        shown.append(kind)
        shown.extend(k for k in kinds if k.parent_id == kind.pk)
    return shown


def _siblings(kinds: list, kind: TestKind) -> list:
    """Produkty, mezi kterými se šipkami posouvá: samostatné mezi sebou, moduly u rodiče."""
    ids = {k.pk for k in kinds}
    parent = kind.parent_id if kind.parent_id in ids else None
    return [k for k in kinds if (k.parent_id if k.parent_id in ids else None) == parent]


def _parent_choices(kinds: list, kind: TestKind | None) -> list:
    """Ke kterému produktu může být modul: samostatné produkty mimo sebe (jedna úroveň)."""
    if kind is not None and any(k.parent_id == kind.pk for k in kinds):
        return []                     # produkt s moduly sám modulem být nemůže
    return [k for k in kinds if k.parent_id is None and (kind is None or k.pk != kind.pk)]


def _tests_for(kind: TestKind, organization, inside: set) -> list[dict]:
    """
    Testy k zaškrtnutí v kroku 2: v produktu první, u každého hlavní výsledek. Test bez
    hlavního výsledku nabídne jeho výběr – bez něj by zpráva neměla co vysvětlit.
    """
    from apps.measurements import planning

    choices = {p.pk: p for p in planning.protocol_choices(organization)}
    for protocol in kind.protocols.filter(is_active=True):
        choices.setdefault(protocol.pk, protocol)
    links: dict = {}
    for pm in (ProtocolMetric.objects.filter(protocol__in=choices).select_related("metric")
               .order_by("order")):
        links.setdefault(pm.protocol_id, []).append(pm)
    rows = []
    for protocol in choices.values():
        metrics = links.get(protocol.pk, [])
        rows.append({"protocol": protocol, "inside": protocol.pk in inside,
                     "key": ", ".join(pm.metric.name for pm in metrics if pm.is_primary),
                     "metrics": [pm.metric for pm in metrics]})
    rows.sort(key=lambda r: (not r["inside"], r["protocol"].name.lower()))
    return rows


def _usage(kinds) -> dict:
    """
    Čeho se smazání produktu dotkne: {pk: {sablon, dnu, klientu, ucty}} – šablony zpráv,
    testovací dny, karty klientů a kolegové, kteří podle produktu klienty vidí.
    """
    from apps.measurements.models import TestSession
    from apps.reports.models import ReportTemplate
    from apps.subjects.models import Subject

    templates = dict(ReportTemplate.objects.filter(product__in=kinds).values_list("product")
                     .annotate(n=Count("pk")))
    # testovací dny a karty jsou data klientů – z vnějšího vchodu se nepočítají (smazat jde
    # stejně jen z laboratoře)
    days, clients = (entrance.lab(lambda through=through: dict(
        through.objects.filter(testkind__in=kinds)
        .values_list("testkind").annotate(n=Count("pk"))), {})
        for through in (TestSession.products.through, Subject.products.through))
    return {k.pk: {"sablon": templates.get(k.pk, 0), "dnu": days.get(k.pk, 0),
                   "klientu": clients.get(k.pk, 0),
                   "ucty": list(Access.objects.filter(client_products=k).select_related("user"))}
            for k in kinds}


def _delete_warning(kind, usage: dict, modules: list) -> str:
    """Věta do potvrzení smazání: co zůstane a co zmizí."""
    text = (f"Smazat produkt {kind.name}? Testy, ukazatele i naměřená data zůstanou "
            "v Testech.")
    if usage["sablon"]:
        text += " Smaže se vlastní podoba zprávy pro produkt."
    if usage["dnu"]:
        text += (f" Testovací dny, kde se produkt měřil ({usage['dnu']}), si ho přestanou "
                 "pamatovat; vydané zprávy se nemění.")
    if usage["klientu"]:
        text += f" Zmizí i z karet klientů ({usage['klientu']})."
    if usage["ucty"]:
        text += (" Klienty podle něj vidí " + ", ".join(_name(a.user) for a in usage["ucty"])
                 + ", tenhle výběr jim zmizí.")
    if modules:
        text += " Jeho moduly (" + ", ".join(m.name for m in modules) + ") budou samostatné."
    return text


def _people(kind, methodologists):
    responsible = [u for u in methodologists if _restricted(u)
                   and kind.code in (u.access.families or [])]
    candidates = [u for u in methodologists if _restricted(u)
                  and kind.code not in (u.access.families or [])]
    return responsible, candidates


@login_required
def products(request):
    """Seznam produktů: jak daleko který je a jedno tlačítko; nový produkt."""
    if request.method == "POST":
        return _post(request)
    user = request.user
    can_edit, is_admin = setup.can_edit(user), access.manage(user)
    kinds = _in_display_order(list(TestKind.objects.select_related("parent")))
    states = answers.products(user, kinds=kinds)
    outer, first = entrance.is_outer(), None
    for state in states:
        state.may_manage = may_manage(user, state.kind)
        state.open_url = (state.next_url if state.may_manage and not state.ready
                          else reverse("product_detail", args=[state.kind.code]))
        if first is None and state.may_manage and not state.ready and (state.mine or is_admin):
            first = state
    # metodik s výběrem produktů má svoje nahoře, ostatní sbalené
    others = [] if is_admin or not any(s.mine for s in states) else \
        [s for s in states if not s.mine]
    return render(request, "catalog/products.html", {
        "states": [s for s in states if s not in others], "others": others, "first": first,
        "is_admin": is_admin, "can_edit": can_edit,
        "has_methodologists": access.Responsibility(user.organization).active,
        "may_create": can_edit and not (outer and _gets_kind(user)),
        "novy_jen_v_laboratori": can_edit and outer and _gets_kind(user)})


@login_required
def product_detail(request, code):
    """Stránka produktu ve třech krocích: pro klienta → testy → co zpráva řekne."""
    kind = TestKind.objects.select_related("parent").filter(code=code).first()
    if kind is None:
        raise Http404("Produkt nebyl nalezen.")
    if request.method == "POST":
        return _post(request, kind)
    user, org = request.user, request.user.organization
    state = answers.product(user, kind)
    step = request.GET.get("krok") or ""
    step = step if step in STEPS else str(state.step)
    kinds = list(TestKind.objects.all())
    siblings = _siblings(_in_display_order(kinds), kind)
    responsible, candidates = _people(kind, _methodologists(org))
    modules = [k for k in kinds if k.parent_id == kind.pk]
    context = {
        "kind": kind, "state": state, "step": step, "muze": may_manage(user, kind),
        "can_edit": setup.can_edit(user), "steps_nav": _steps_nav(state, step),
        "modules": modules, "parents": _parent_choices(kinds, kind),
        "responsible": responsible, "candidates": candidates,
        "everywhere": access.Responsibility(org).all_families,
        "is_admin": access.manage(user), "prvni": siblings[0] == kind,
        "posledni": siblings[-1] == kind,
        "smazat_text": _delete_warning(kind, _usage([kind])[kind.pk], modules),
        "pristupy_jen_v_laboratori": entrance.is_outer()}
    if step == "2":
        context["tests"] = _tests_for(kind, org, {t.pk for t in state.tests})
    if step == "3":
        shown = state.next_result or next(iter(state.results), None)
        context.update(done=bool(request.GET.get("hotovo")), result_rows=[
            {"state": r, "url": answers.result_url(r.metric, "", kind),
             "next_url": answers.result_url(r.metric, r.next, kind) if r.next else "",
             "questions": [{"q": q, "answered": r.answers[q.key]}
                           for q in answers.questions(org, r.metric)]} for r in state.results],
            navrhy=[{"state": r, "url": answers.result_url(r.metric, r.waiting[0], kind)}
                    for r in state.results + state.others if r.waiting],
            asks_change=any(answers.CHANGE in r.answers for r in state.results),
            preview=(result_preview.build(shown.metric, user, state=shown) if shown else None))
    return render(request, "catalog/product.html", context)


def _steps_nav(state, step: str) -> list[dict]:
    """Tři kroky nahoře na stránce: který je hotový a na kterém se stojí."""
    done = {"1": state.described, "2": bool(state.tests) and not state.without_key,
            "3": bool(state.results) and state.done == state.total}
    return [{"n": n, "title": title, "done": done[n], "current": n == step}
            for n, title in STEPS.items()]


def _texts(request) -> dict:
    post = request.POST
    return {"name": post.get("name", "").strip()[:80],
            "description": post.get("description", "").strip()[:2000],
            "output": post.get("output", "").strip()[:2000]}


def _parent(request, kind: TestKind | None):
    """(rodič nebo None, chyba) z formuláře – jen samostatný produkt, jedna úroveň."""
    code = request.POST.get("parent", "")
    if not code:
        return None, ""
    parent = TestKind.objects.filter(code=code).first()
    kinds = list(TestKind.objects.all())
    if parent is None or parent not in _parent_choices(kinds, kind):
        return None, ("Volitelný modul patří k samostatnému produktu; produkt, který sám "
                      "moduly má, modulem být nemůže.")
    return parent, ""


@transaction.atomic
def _post(request, kind: TestKind | None = None):
    back = redirect("products")
    action = request.POST.get("akce", "")
    if action == "novy":
        texts = _texts(request)
        name = texts["name"]
        if not setup.can_edit(request.user):
            messages.error(request, "Nový produkt zakládá metodik s nastavením testů nebo "
                                    "správce.")
            return back
        if not name:
            messages.error(request, "Napište název produktu.")
            return back
        if TestKind.objects.filter(name__iexact=name).exists():
            messages.info(request, f"Produkt „{name}“ už existuje.")
            return back
        if entrance.is_outer() and _gets_kind(request.user):
            messages.error(request, "Nový produkt založte z počítače v laboratoři: rovnou "
                                    "za něj odpovídáte a přístupy se z internetu nemění.")
            return back
        parent, error = _parent(request, None)
        if error:
            messages.error(request, error)
            return back
        order = (TestKind.objects.aggregate(m=Max("order"))["m"] or 0) + 1
        kind = TestKind.objects.create(code=_new_code(name), order=order, parent=parent,
                                       **texts)
        record(request, AuditLog.Action.CREATE, kind, produkt=name,
               modul_k=parent.name if parent else "")
        own = _set_kind(request, request.user, kind, add=True,
                        why=f"založil produkt {name} a odpovídá za něj")
        messages.success(request, f"Produkt „{name}“ založen."
                         + (" Odpovídáte za něj." if own else ""))
        return _anchor(kind, 2 if texts["description"] and texts["output"] else 1)

    if kind is None:
        kind = TestKind.objects.filter(code=request.POST.get("produkt", "")).first()
    if kind is None:
        messages.error(request, "Produkt nebyl nalezen.")
        return back
    if not may_manage(request.user, kind):
        messages.error(request, f"Produkt „{kind.name}“ upravuje správce nebo metodik, "
                                "který za něj odpovídá.")
        return back
    anchor = back if request.POST.get("zpet") == "prehled" else \
        _anchor(kind, request.POST.get("krok"))

    if action == "upravit":
        texts = _texts(request)
        if not texts["name"]:
            messages.error(request, "Napište název produktu.")
            return anchor
        if TestKind.objects.filter(name__iexact=texts["name"]).exclude(pk=kind.pk).exists():
            messages.error(request, f"Produkt „{texts['name']}“ už existuje.")
            return anchor
        # krok 1 volitelný modul neposílá (je v Dalších možnostech) – zůstává, jak je
        parent, error = (_parent(request, kind) if "parent" in request.POST
                         else (kind.parent, ""))
        if error:
            messages.error(request, error)
            return anchor
        changed = {key: value for key, value in {**texts, "parent": parent}.items()
                   if getattr(kind, key) != value}
        if changed:
            old_name = kind.name
            for key, value in changed.items():
                setattr(kind, key, value)
            kind.save(update_fields=[*changed, "updated_at"])
            labels = {"name": "název", "description": "co klient absolvuje",
                      "output": "co klient dostane", "parent": "volitelný modul"}
            record(request, AuditLog.Action.UPDATE, kind, produkt=kind.name,
                   drive=old_name if "name" in changed else "",
                   zmeneno=[labels[key] for key in changed])
            messages.success(request, f"Produkt „{kind.name}“ uložen.")
        return _anchor(kind, 2) if request.POST.get("dal") else anchor

    if action == "modul":
        parent, error = _parent(request, kind)
        if error:
            messages.error(request, error)
        elif parent != kind.parent:
            kind.parent = parent
            kind.save(update_fields=["parent", "updated_at"])
            record(request, AuditLog.Action.UPDATE, kind, produkt=kind.name,
                   zmeneno=["volitelný modul"])
            messages.success(request, f"{kind.name} je volitelný modul k produktu {parent.name}."
                             if parent else f"{kind.name} je samostatný produkt.")
        return anchor

    if action == "testy":
        return _save_tests(request, kind)

    if action == "hlavni":
        return _set_key_result(request, kind)

    if action in ("nahoru", "dolu"):
        kinds = list(TestKind.objects.all())
        siblings = _siblings(kinds, kind)
        i = siblings.index(kind)
        j = i - 1 if action == "nahoru" else i + 1
        if 0 <= j < len(siblings):
            a, b = siblings[i], siblings[j]
            ia, ib = kinds.index(a), kinds.index(b)
            kinds[ia], kinds[ib] = b, a
            # pořadí znovu od jedničky, jak se produkty ukazují (moduly pod svým produktem)
            for order, item in enumerate(_in_display_order(kinds), start=1):
                if item.order != order:
                    item.order = order
                    item.save(update_fields=["order", "updated_at"])
        return anchor

    if action in ("pridat_test", "odebrat_test"):
        from apps.measurements import planning

        protocol = Protocol.objects.filter(pk=request.POST.get("test") or 0).first()
        if protocol is None:
            messages.error(request, "Vyberte test.")
            return anchor
        if action == "pridat_test":
            offered = {p.pk for p in planning.protocol_choices(request.user.organization)}
            if protocol.pk not in offered:
                messages.error(request, f"Test „{protocol.name}“ pracoviště neměří (je "
                                        "vypnutý nebo patří jinému pracovišti).")
                return anchor
            kind.protocols.add(protocol)
            messages.success(request, f"Test „{protocol.name}“ je v produktu {kind.name}.")
        else:
            kind.protocols.remove(protocol)
            messages.success(request, f"Test „{protocol.name}“ už v produktu {kind.name} "
                                      "není. Test sám i naměřená data zůstávají v Testech.")
        record(request, AuditLog.Action.UPDATE, kind, produkt=kind.name,
               **{"pridan_test" if action == "pridat_test" else "odebran_test": protocol.name})
        return _anchor(kind, 2)

    if action in ("pridat", "odebrat", "smazat") and entrance.is_outer():
        messages.error(request, ("Smazat produkt " if action == "smazat"
                                 else "Určit odpovědného metodika ") + entrance.LAB_ONLY_ACCESS)
        return anchor

    if action in ("pridat", "odebrat"):
        target = User.objects.filter(pk=request.POST.get("kolega") or 0,
                                     organization=request.user.organization,
                                     role=Role.METHODOLOGIST, is_active=True).first()
        if target is None or not _restricted(target):
            messages.error(request, "Vyberte metodika s nastavením testů a výběrem produktů.")
            return anchor
        add = action == "pridat"
        who = request.user.get_full_name() or request.user.get_username()
        changed = _set_kind(request, target, kind, add=add,
                            why=(f"produkt {kind.name} " + ("přidal " if add else "odebral ")
                                 + who))
        if changed:
            messages.success(request, (f"{_name(target)} teď odpovídá za {kind.name}." if add
                                       else f"{_name(target)} už za {kind.name} neodpovídá."))
        return anchor

    if action == "smazat":
        return _delete(request, kind)

    messages.error(request, "Neznámá akce.")
    return back


def _save_tests(request, kind: TestKind):
    """Krok 2: zaškrtnuté testy jsou v produktu, odškrtnuté z něj odejdou (samy zůstanou)."""
    from apps.measurements import planning

    offered = {p.pk: p for p in planning.protocol_choices(request.user.organization)}
    inside = {p.pk: p for p in kind.protocols.filter(is_active=True)}
    known = {**offered, **inside}
    wanted = {int(pk) for pk in request.POST.getlist("testy") if pk.isdigit()} & set(known)
    added, removed = wanted - set(inside), set(inside) - wanted
    if not wanted:
        messages.error(request, "Vyberte aspoň jeden test, který se v produktu měří.")
        return _anchor(kind, 2)
    kind.protocols.add(*added)
    kind.protocols.remove(*removed)
    if added or removed:
        record(request, AuditLog.Action.UPDATE, kind, produkt=kind.name,
               pridane_testy=[known[pk].name for pk in added],
               odebrane_testy=[known[pk].name for pk in removed])
        messages.success(request, "Testy produktu jsou uložené."
                         + (" Odebrané testy zůstávají v Testech i s naměřenými daty."
                            if removed else ""))
    state = answers.product(request.user, kind)
    if state.without_key:
        messages.info(request, "Ještě vyberte hlavní výsledek: "
                      + ", ".join(t.name for t in state.without_key) + ".")
        return _anchor(kind, 2)
    return _anchor(kind, 3)


def _set_key_result(request, kind: TestKind):
    """Hlavní výsledek testu, který žádný nemá – ten pak zpráva vysvětlí čtyřmi větami."""
    protocol = kind.protocols.filter(pk=request.POST.get("test") or 0).first()
    if protocol is None or not access.test_allowed(request.user, protocol):
        messages.error(request, "Hlavní výsledek vybírá metodik, který za test odpovídá.")
        return _anchor(kind, 2)
    link = protocol.protocol_metrics.filter(metric=request.POST.get("ukazatel") or 0).first()
    if link is None:
        messages.error(request, "Vyberte, který výsledek testu je hlavní.")
        return _anchor(kind, 2)
    link.is_primary = True
    link.save(update_fields=["is_primary"])
    record(request, AuditLog.Action.UPDATE, protocol, test=protocol.name,
           hlavni_vysledek=link.metric.name)
    messages.success(request, f"Hlavní výsledek testu {protocol.name} je {link.metric.name}.")
    state = answers.product(request.user, kind)
    return _anchor(kind, 2 if state.without_key else 3)


def _delete(request, kind: TestKind):
    """
    Smazání produktu: testy, ukazatele i naměřená data zůstanou; šablony zpráv produktu
    se smažou, moduly osamostatní, testovací dny a karty klientů ho přestanou pamatovat. Kdo
    za produkt odpovídal nebo podle něj viděl klienty, ten ho ztratí z přístupu. Testy
    a ukazatele, které v produktu vznikly,
    dostanou za výchozí produkt jiný produkt, ve kterém jsou (metodika v Souvislostech).
    """
    from .membership import products_by_metric, products_by_test

    usage = _usage([kind])[kind.pk]
    tests = list(kind.protocols.all())
    for profile in Access.objects.all():
        if kind.code in (profile.families or []):
            profile.families = [c for c in profile.families if c != kind.code]
            profile.save(update_fields=["families", "updated_at"])
    name, code = kind.name, kind.code
    record(request, AuditLog.Action.DELETE, kind, produkt=name, testu=len(tests),
           sablon_zprav=usage["sablon"], testovacich_dnu=usage["dnu"])
    kind.delete()
    for user in access.left_without_clients(usage["ucty"]):
        messages.warning(request, f"{_name(user)} teď nevidí žádného klienta, vybraní byli jen "
                                  "podle tohohle produktu. Klienty určí správce v Nastavení → "
                                  "Kolegové.")
    # výchozí produkt testů a ukazatelů ze smazaného produktu: jiný produkt, kde jsou
    others = products_by_test(Protocol.objects.filter(family=code).values_list("pk", flat=True))
    for protocol in Protocol.objects.filter(family=code):
        if others.get(protocol.pk):
            protocol.family = others[protocol.pk][0].code
            protocol.save(update_fields=["family", "updated_at"])
    metric_ids = MetricDef.objects.filter(family=code).values_list("pk", flat=True)
    by_metric = products_by_metric(metric_ids)
    for metric in MetricDef.objects.filter(family=code):
        if by_metric.get(metric.pk):
            metric.family = by_metric[metric.pk][0].code
            metric.save(update_fields=["family", "updated_at"])
    messages.success(request, f"Produkt „{name}“ smazán. Testy z něj ({len(tests)}) zůstávají "
                              "v Testech.")
    return redirect("products")
