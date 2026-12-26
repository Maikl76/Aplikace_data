"""
Stránka zprávy se ukládá sama (docs/zpravy.md). Jedna adresa pro všechno: co se píše
a zaškrtává vlevo i na co se klikne přímo ve zprávě – u zprávy klienta, souhrnu za období
i týmové zprávy.

POST udělá jednu úpravu (``akce``) a vrátí **stav stránky** po ní: kdy je uloženo, zda jde
o krok zpět a co je ve formuláři. Obě poloviny stránky se tak nerozejdou. GET vrátí okénko,
které potřebuje data ze serveru (číslo, část zprávy, přidání části).

Kdo, kdy a co změnil, zapíše aplikace sama. Psaní do pole je v auditu nejvýš jednou za
deset minut, každá jiná úprava zvlášť i s původním zněním.
"""

from __future__ import annotations

from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from apps.core import access
from apps.core.audit import record
from apps.core.models import AuditLog

from . import (
    adjust,
    advice,
    blocks,
    corrections,
    edits,
    llm,
    markup,
    narrative,
    proposal,
    readers,
    saved_texts,
    services,
)
from .models import AUDIENCE_FOR, Audience, Report, SavedText

KNOWN = (edits.EditError, corrections.CorrectionError, adjust.AdjustError, services.ReportError,
         saved_texts.SavedTextError)
TYPING_AUDIT = timedelta(minutes=10)


@login_required
def report_edit(request, pk):
    return _answer(request, get_object_or_404(Report.objects.for_user(request.user), pk=pk))


@login_required
def team_report_edit(request, pk):
    from .team_views import reports_for

    return _answer(request, get_object_or_404(reports_for(request.user), pk=pk))


def _answer(request, report):
    if not access.can(request.user, "reports_draft"):
        return HttpResponseForbidden("Zprávy smí upravovat jen ten, kdo je připravuje.")
    if request.method != "POST":
        return _window(request, report)
    function = ACTIONS.get(request.POST.get("akce", ""))
    if function is None:
        return JsonResponse({"chyba": "Takovou úpravu aplikace nezná."}, status=400)
    try:
        if not report.is_editable:
            raise edits.EditError(edits.RELEASED)
        extra = function(request, report) or {}
    except KNOWN as exc:
        return JsonResponse({"chyba": str(exc)}, status=409)
    report.refresh_from_db()
    if not extra.get("psani") and function is not _state_only:
        _follow(report)
    return JsonResponse({**state(report, typing=extra.pop("psani", False),
                                 names=team_names(request, report)), **extra})


def _follow(report) -> None:
    """Text To hlavní, který složila aplikace a nikdo ho neměnil, jde s tím, co ve zprávě je."""
    if _team(report):
        from . import team

        team.follow_results(report)
    elif not report.is_genetic:
        services.follow_results(report)


# --- stav stránky po uložení ----------------------------------------------------------------------

def state(report, *, typing: bool = False, names: dict | None = None) -> dict:
    """Co je ve formuláři a co k textu říct. Po psaní (``typing``) jen to, co se tím mění."""
    out = {"ulozeno": timezone.localtime().strftime("%H:%M"), "zpet": bool(report.edit_steps),
           "summary": markup.codes_to_names(report.summary, names),
           "custom_note": markup.codes_to_names(report.custom_note, names),
           "pise": bool(getattr(report, "is_writing", False))}
    if typing:
        return {**out, "upozorneni": notices(report)}
    if not _team(report):
        out["historie"] = render_to_string("reports/_historie.html", {"history": history(report)})
    if _team(report):
        return {**out, "upozorneni": notices(report),
                "zmeny": render_to_string("reports/_zmeny.html", changes(report))}
    if report.is_genetic:
        return {**out, "upozorneni": notices(report)}
    context = services.report_context(report)
    return {**out, "upozorneni": notices(report, context), "komu": readers.chosen(report),
            "podrobna": readers.is_detailed(report), "jmeno": report.show_name,
            "nabidka": render_to_string("reports/_nabidka.html", {
                "offers": advice.offers(report, context),
                "advice_removed": advice.removed_for(report)}),
            "zmeny": render_to_string("reports/_zmeny.html", changes(report)),
            "navrh": render_to_string("reports/_navrh_skladby.html",
                                      parts_proposal(report, context)),
            "navrh_bezi": proposal.is_running(report)}


def team_names(request, report) -> dict:
    """
    Jména klientů týmové zprávy podle kódu, jak je vidí účet. Zpráva ukládá jen kódy
    ([[FTVS-0001]]); jména doplní až stránka tomu, kdo je smí vidět. Jinde prázdné.
    """
    if not _team(report):
        return {}
    from . import team

    return edits.names_by_code(team.context(report, viewer=request.user))


def _team(report) -> bool:
    return bool(getattr(report, "is_team", False))


def history(report) -> list:
    """Posledních pár dřívějších znění textu."""
    return list(report.model_trials.order_by("-created_at")[:6])


def notices(report, context=None) -> str:
    """Co je dobré u textu vědět: starší než výsledky, číslo bez opory, vlastní znění čtenáře."""
    team, facts, numbers = _team(report), None, []
    if team:
        from . import team as team_reports

        numbers = narrative.verify_numbers(report.summary, [],
                                           team_reports.facts(team_reports.current_data(report)))
    elif report.is_period or (report.session_id and not report.is_genetic):
        findings, facts = narrative.report_facts(report)
        numbers = narrative.verify_numbers(report.summary, findings, facts)
    if not report.is_genetic:
        numbers += [n for n in edits.unsupported(report, edits.edited_texts(report))
                    if n not in numbers]
    return render_to_string("reports/_upozorneni.html", {
        "report": report, "numbers": numbers,
        "summary_state": "" if team else services.summary_state(report, facts),
        "mentions": blocks.mentions_hidden(report, context) if context else [],
        "forbidden": [] if team else services.forbidden_in(report),
        "note_removed": team and report.custom_note.strip() and advice.removed_for(report),
        "own_texts": [] if team or report.is_genetic else [
            (a, AUDIENCE_FOR[a]) for a in readers.own_texts(report)]})


def changes(report) -> dict:
    """Co je ve zprávě jinak, než jak ji připravila aplikace (Víc možností)."""
    rows = adjust.by_hand(report)
    if _team(report):                  # uložené jsou kódy klientů; jméno do seznamu nepatří
        rows = [{**row, **{k: markup.codes_to_names(row[k], {})
                           for k in ("nazev", "text", "puvodni")}} for row in rows]
    return {"changes": rows, "report": report,
            "own_conclusion": bool(getattr(report, "conclusion", None)),
            "parts_edited": (report.composition_source or "").startswith("návrh modelu")
            or edits.EDITED in (report.composition_source or "") or any(
                edits.EDITED in (own.get("podle") or "")
                for own in (getattr(report, "reader_compositions", None) or {}).values())}


def parts_proposal(report, context) -> dict:
    """Návrh částí zprávy od AI (Víc možností)."""
    return {"proposal": proposal.for_page(report, context),
            "proposal_allowed": llm.is_enabled() and not report.is_writing
            and (report.session_id is not None or report.is_period)}


# --- akce ----------------------------------------------------------------------------------------

def _reader(request, report) -> str:
    """Čí podoba zprávy je na stránce vidět."""
    chosen = request.POST.get("pro") or request.GET.get("pro") or ""
    return chosen if chosen in Audience.values and not _team(report) else report.audience


def _only(request, report) -> bool:
    return request.POST.get("jen") == "1" and not _team(report)


def _log(request, report, detail: dict, *, typing: bool = False) -> None:
    code = "" if _team(report) else report.subject.code
    if typing:
        since = timezone.now() - TYPING_AUDIT
        if AuditLog.objects.filter(user=request.user, object_type=report.__class__.__name__,
                                   object_id=str(report.pk), timestamp__gte=since,
                                   detail__psani=detail["psani"]).exists():
            return
    record(request, AuditLog.Action.UPDATE, report, subject_code=code, **detail)


def _form(request, report) -> dict:
    """Co se vlevo napsalo nebo zaškrtlo – uloží se jen pole, které se změnilo."""
    post, fields = request.POST, request.POST.get("pole", "").split(",")
    typing = [f for f in fields if f in ("summary", "custom_note")]
    merge = f"{request.user.pk}:{fields[0]}" if len(fields) == 1 and typing else ""
    context = (services.report_context(report)
               if "rada" in fields and not (_team(report) or report.is_genetic) else None)
    with edits.step(report, merge=merge):
        if typing:
            save_texts(report, **{f: post.get(f, "") for f in typing},
                       names=team_names(request, report))
        if context is not None:
            on = {o["klic"] for o in advice.offers(report, context) if o["on"]}
            advice.save(report, _ticked(post, "rada", on), context=context, user=request.user)
        if "komu" in fields and hasattr(report, "readers"):
            report.readers = readers.clean(_ticked(post, "komu", set(readers.chosen(report))))
            report.save(update_fields=["readers", "updated_at"])
        if "podrobna" in fields and hasattr(report, "reader_compositions"):
            readers.set_detailed(report, post.get("podrobna") == "1")
        if "show_name" in fields and hasattr(report, "show_name") and request.user.sees_identity:
            report.show_name = post.get("show_name") == "1"
            report.save(update_fields=["show_name", "updated_at"])
    names = {"summary": "To hlavní", "custom_note": "vlastní doporučení", "rada": "doporučení",
             "komu": "komu zpráva půjde", "podrobna": "podrobná podoba", "show_name": "jméno"}
    detail = {"upraveno": ", ".join(names[f] for f in fields if f in names)}
    if merge:
        detail["psani"] = fields[0]
    _log(request, report, detail, typing=bool(merge))
    return {"psani": bool(merge)}


def _ticked(post, name: str, on: set) -> set:
    """
    Zaškrtnutá políčka. Mění se jen ta, na která se kliklo (``zmena-…``) – ostatní mohl mezitím
    zaškrtnout kolega na své stránce.
    """
    ticked, changed = set(post.getlist(name)), set(post.getlist(f"zmena-{name}"))
    return (on - changed) | (ticked & changed) if changed else ticked


def save_texts(report, summary=None, custom_note=None, *, names: dict | None = None) -> None:
    """To hlavní a vlastní doporučení; None = beze změny. ``names`` = jména v týmové zprávě."""
    summary = report.summary if summary is None else summary
    note = report.custom_note if custom_note is None else custom_note
    if not _team(report):
        services.save_edits(report, summary=summary, custom_note=note)
        return
    summary, note = (markup.names_to_codes(text.replace("\r\n", "\n").strip(), names)
                     for text in (summary, note))
    report.summary, report.custom_note = summary, note
    report.summary_edited = (markup.codes_to_names(summary, {})
                             != markup.codes_to_names(report.summary_generated, {}).strip())
    report.save(update_fields=["summary", "summary_edited", "custom_note", "updated_at"])


def _unit(request, report) -> dict:
    """Na co se ve zprávě kliklo: druh, klíč, znění a pro koho."""
    post, text, original = request.POST, request.POST.get("text", ""), request.POST.get(
        "puvodni", "")
    if names := team_names(request, report):       # do úpravy patří kódy, jména až podle čtenáře
        text, original = (markup.names_to_codes(t, names) for t in (text, original))
    return {"kind": post.get("druh", ""), "key": post.get("klic", ""), "text": text,
            "original": original, "reader": _reader(request, report),
            "only": _only(request, report), "user": request.user}


def _rewrite(request, report) -> dict:
    unit = _unit(request, report)
    with edits.step(report):
        done = edits.rewrite(report, **unit)
    _log(request, report, done)
    if unit["kind"] in edits.ADVISED:
        return {}
    numbers = edits.unsupported(report, [(unit["original"] or done.get("puvodni", ""),
                                          unit["text"])])
    return {"hlaska": _numbers_note(numbers)} if numbers else {}


def _numbers_note(numbers) -> str:
    if len(numbers) == 1:
        return f"Uloženo. Číslo {numbers[0]} ve výsledcích není, zkontrolujte ho."
    return f"Uloženo. Čísla {', '.join(numbers)} ve výsledcích nejsou, zkontrolujte je."


def _remove(request, report) -> dict:
    """
    Vyřadit ze zprávy: část, výsledek, test, graf, řádek nebo větu. Vrací, co to bylo a jestli
    to měl ve zprávě i jiný čtenář – stránka pak nabídne vyřadit to jen tomu na obrazovce.
    """
    unit = _unit(request, report)
    unit.pop("text")
    kind, key, reader, only = unit["kind"], unit["key"], unit["reader"], unit["only"]
    if kind == adjust.HLAVNI:                     # celý text = část, ve které je
        kind, key = "cast", _main_part(request, report, reader)
    shared = not only and edits.has_other_readers(report, kind=kind, key=key, reader=reader)
    with edits.step(report):
        if kind == "cast":
            done = edits.show_part(report, key, False, reader=reader, only=only)
        else:
            done = edits.hide(report, **unit)
    _log(request, report, done)
    name = request.POST.get("nazev") or done.get("polozka") or done.get("cast") or ""
    return {"vyrazeno": {"druh": kind, "klic": key, "nazev": markup.codes_to_names(
        name, team_names(request, report)), "jen": FOR_ONE.get(reader, "") if shared else ""}}


# „Vyřadit jen …“ – nabídka u toho, co se vyřadilo všem čtenářům
FOR_ONE = {Audience.ATHLETE: "klientovi", Audience.COACH: "trenérovi",
           Audience.CLINICIAN: "lékaři"}


def _main_part(request, report, reader: str) -> str:
    """Id části s textem To hlavní (v podrobné zprávě Souhrn)."""
    shown = _context(request, report, reader)["blocks"]
    part = next((b["id"] for b in shown if b["blok"] in ("hlavni", "souhrn")), "")
    if not part:
        raise edits.EditError("Tahle část ve zprávě už není. Obnovte prosím stránku.")
    return part


def _remove_only(request, report) -> dict:
    """Co se vyřadilo všem, vyřadit jen čtenáři na stránce."""
    with edits.step(report):
        done = edits.only_here(report, kind=request.POST.get("druh", ""),
                               key=request.POST.get("klic", ""), user=request.user,
                               reader=_reader(request, report))
    _log(request, report, done)
    return {"hlaska": f"Vyřazeno jen {FOR_ONE[_reader(request, report)]}, ostatním to zůstalo."}


def _restore(request, report) -> dict:
    kind, key = request.POST.get("druh", ""), request.POST.get("klic", "")
    with edits.step(report):
        if kind == "cast":
            done = edits.show_part(report, key, True, reader=_reader(request, report))
        elif kind == "rady":
            done = edits.show_advice(report)
        else:
            done = edits.restore(report, kind=kind, key=key, reader=_reader(request, report),
                                 user=request.user)
    _log(request, report, done)
    return {}


def _part(request, report) -> dict:
    """Nadpis části a co v ní ukázat."""
    reader, part = _reader(request, report), request.POST.get("klic", "")
    items = edits.composition(report, reader)
    entry = next((e for e in items if e["id"] == part), None)
    if entry is None:
        raise edits.EditError("Tahle část ve zprávě už není. Obnovte prosím stránku.")
    only = _only(request, report)
    with edits.step(report):
        done = {}
        if "nadpis" in request.POST:
            title = markup.names_to_codes(_title(request, entry), team_names(request, report))
            done = edits.rename(report, part, title, reader=reader, only=only)
        if "volby" in request.POST:
            values = _values(request, report, entry["blok"], skip=("nadpis",))
            done |= edits.set_options(report, part, values, reader=reader, only=only)
    _log(request, report, done)
    return {"ukaz": part}


def _values(request, report, block: str, *, skip=()) -> dict:
    """Nastavení části z okénka; v textech týmové zprávy se místo jmen uloží kódy."""
    values, names = blocks.options_from_post(request.POST, block, skip=skip), team_names(
        request, report)
    return {k: markup.names_to_codes(v, names) if names and isinstance(v, str) else v
            for k, v in values.items()}


def _title(request, entry) -> str:
    """Nadpis stejný jako původní = žádný vlastní nadpis."""
    title = request.POST.get("nadpis", "")
    return "" if adjust.same(title, request.POST.get("puvodni", "")) else title


def _move(request, report) -> dict:
    reader, part = _reader(request, report), request.POST.get("klic", "")
    visible = [b["id"] for b in _context(request, report, reader)["blocks"]]
    with edits.step(report):
        done = edits.move(report, part, -1 if request.POST.get("smer") == "-1" else 1, visible,
                          reader=reader)
    _log(request, report, done)
    return {"ukaz": part}


def _add(request, report) -> dict:
    block = request.POST.get("blok", "")
    if block == "text" and not request.POST.get("v-text", "").strip():
        raise edits.EditError("Napište text, který se má do zprávy přidat.")
    note = {}
    if block == "text" and request.POST.get("ulozit") == "1":        # napřed, ať jde text opravit
        note = {"hlaska": _keep(request, report, SavedText.Kind.TEXT, request.POST["v-text"],
                                request.POST.get("v-nadpis", ""))}
    with edits.step(report):
        part = edits.add(report, block, request.POST.get("za", ""),
                         reader=_reader(request, report),
                         options=_values(request, report, block))
    _log(request, report, {"pridana_cast": blocks.BLOCKS[block].label})
    return {"ukaz": part, **note}


def _keep(request, report, kind: str, text: str, title: str = "") -> str:
    """Uloží text pro další zprávy; vrací, co k tomu říct."""
    saved, note = saved_texts.save(request.user, kind, text, title, report=report)
    if saved is not None:
        record(request, AuditLog.Action.CREATE, saved, nadpis=saved.label)
    return note


def _keep_text(request, report) -> dict:
    """Odkaz „Uložit pro další zprávy“ u pole vlevo a v okénku vlastního textu."""
    kind = request.POST.get("druh", "")
    note = _keep(request, report, kind, request.POST.get("text", ""),
                 request.POST.get("nadpis", ""))
    return {"hlaska": note, "ulozene": render_to_string("reports/_ulozene_volby.html", {
        "saved": saved_texts.offer(request.user, kind)}, request=request)}


def _default_parts(request, report) -> dict:
    """Části zprávy tak, jak je připravila aplikace; texty upravené po jednom zůstanou."""
    with edits.step(report):
        if _team(report):
            sport = report.battery.sport if report.battery else None
            report.composition, report.composition_source = blocks.composition_for(
                report.organization, blocks.TEAM, report.audience, sport)
        else:
            report.composition, report.composition_source = readers.template_composition(
                report, report.audience)
            report.reader_compositions = {}
            report.save(update_fields=["reader_compositions"])
        report.save(update_fields=["composition", "composition_source", "updated_at"])
    _log(request, report, {"casti": "vráceny původní"})
    return {}


def _default_conclusion(request, report) -> dict:
    """Závěr pro sport zase z výsledků (dřív se psal celý do čtyř polí)."""
    with edits.step(report):
        report.conclusion = {}
        report.save(update_fields=["conclusion", "updated_at"])
    _log(request, report, {"zaver": "znovu z výsledků"})
    return {}


def _undo(request, report) -> dict:
    if not edits.undo(report, user=request.user, request=request):
        return {"hlaska": "Tady už není co vracet."}
    _log(request, report, {"krok_zpet": True})
    return {}


def _number(request, report) -> dict:
    """Oprava naměřeného čísla. Nesedí-li nové číslo, okénko zůstane a řekne proč."""
    done = corrections.save(request, report)
    if done["nesedi"]:
        done["okenko"] = _number_window(request, report, request.POST.get("metrika", ""),
                                        request.POST.get("beh", ""), done["zprava"])
    return {"hlaska": done["zprava"], **({"okenko": done["okenko"]} if done["nesedi"] else {})}


# --- umělá inteligence -------------------------------------------------------------------------------

def _model(request) -> str | None:
    from .ai_models import is_offered

    model = request.POST.get("model", "").strip()
    return model if model and is_offered(model) else None


def _write(request, report) -> dict:
    services.rewrite_summary(report, model=_model(request))
    _log(request, report, {"prepsat_modelem": report.writing_model})
    report.refresh_from_db()
    if report.is_writing:                 # píše na pozadí, stránka se doptává (akce „stav“)
        return {}
    if "nepovedlo" in report.generation_note:
        return {"hlaska": report.generation_note}
    return {"hlaska": "Text napsala AI. Přečtěte ho a opravte, co nesedí."}


def _compose_text(request, report) -> dict:
    services.rebuild_summary(report)
    _log(request, report, {"souhrn_sablonou": True})
    return {"hlaska": "Text je znovu sestavený z výsledků."}


def _suggest(request, report) -> dict:
    draft = services.suggest_recommendations(report)
    _log(request, report, {"navrh_od": draft.model})
    note = "Návrhy jsou v seznamu. Zaškrtněte, které do zprávy patří."
    if draft.unverified_numbers:
        note += (f" Zkontrolujte čísla, která AI navrhla sama: "
                 f"{', '.join(draft.unverified_numbers)}.")
    return {"hlaska": note}


def _suggest_parts(request, report) -> dict:
    proposal.start(report, user=request.user, model=_model(request))
    _log(request, report, {"navrh_skladby": (report.composition_proposal or {}).get("model", "")})
    return {}


def _accept_parts(request, report) -> dict:
    with edits.step(report):
        new = proposal.accept(report, user=request.user)
    _log(request, report, {"skladba": blocks.summary_text(new), "prijat_navrh":
                           (report.composition_proposal or {}).get("model", "")})
    return {"hlaska": "Zpráva má části podle návrhu. Další úpravy udělejte přímo ve zprávě."}


def _discard_parts(request, report) -> dict:
    proposal.discard(report, user=request.user)
    _log(request, report, {"zahozen_navrh": (report.composition_proposal or {}).get("model", "")})
    return {}


def _state_only(request, report) -> dict:
    return {}


ACTIONS = {"formular": _form, "prepsat": _rewrite, "vyradit": _remove,
           "vyradit-jen": _remove_only, "vratit": _restore,
           "cast": _part, "posunout": _move, "pridat": _add,
           "casti-puvodni": _default_parts, "zaver-znovu": _default_conclusion, "zpet": _undo, "cislo": _number, "napsat": _write,
           "sestavit": _compose_text, "navrhnout": _suggest, "stav": _state_only,
           "casti-navrhnout": _suggest_parts, "casti-prijmout": _accept_parts,
           "casti-zahodit": _discard_parts, "ulozit-text": _keep_text}


# --- okénka --------------------------------------------------------------------------------------------

def _context(request, report, reader: str) -> dict:
    if _team(report):
        from . import team

        return team.context(report, viewer=request.user)
    return services.report_context(readers.variant(report, reader))


def _window(request, report):
    what, key = request.GET.get("okno", ""), request.GET.get("klic", "")
    if not report.is_editable or not (_team(report) or services.may_open(report, request.user)):
        return HttpResponseForbidden("Tuhle zprávu upravit nejde.")
    if what == "cislo":
        return HttpResponse(_number_window(request, report, key, request.GET.get("beh", "")))
    reader = _reader(request, report)
    shown = report if _team(report) else readers.variant(report, reader)
    if what == "cast":
        entry = next((e for e in blocks.composition_of(shown) if e["id"] == key), None)
        if entry is None:
            return HttpResponse("Tahle část ve zprávě už není. Obnovte prosím stránku.",
                                status=404)
        block, names = blocks.BLOCKS[entry["blok"]], team_names(request, report)
        return render(request, "reports/_okenko_cast.html", {
            "entry": entry, "block": block, "movable": not block.fixed,
            "titled": request.GET.get("nadpis") != "0",
            "options": _options(block, {
                k: markup.codes_to_names(v, names) if names and isinstance(v, str) else v
                for k, v in entry["volby"].items()}, shown),
            "only_label": _only_label(report, reader, entry["blok"])})
    if what == "pridat":
        return render(request, "reports/_okenko_pridat.html", _additions(request, report, shown))
    return HttpResponse("Takové okénko aplikace nezná.", status=400)


def _number_window(request, report, metric: str, run: str, note: str = "") -> str:
    return render_to_string("reports/_oprava_cisla.html", {
        "p": corrections.panel(report, request.user, metric=metric, run=run), "zprava": note},
        request=request)


def _only_label(report, reader: str, block: str = "") -> str:
    """„pro trenéra“ u políčka Jen ve zprávě…; vlastní text a graf má každý svoje."""
    return "" if _team(report) or block in edits.MULTIPLE else AUDIENCE_FOR.get(reader, "")


def _options(block, values: dict, report) -> list[dict]:
    """Nastavení části pro okénko (nadpis vlastního textu a grafu je nahoře zvlášť)."""
    from . import block_data

    out = []
    for option in block.options:
        if option.key == "nadpis" or (option.kind == "longtext" and block.key != "text"
                                      and option.key != "popis"):
            continue
        out.append({"o": option, "value": values.get(option.key, option.default),
                    "choices": block_data.metric_choices(report) if option.kind == "metrics"
                    else option.choices})
    return out


# krátká a podrobná podoba téhož – druhá se k první nenabízí
SAME_CONTENT = ((("hlavni",), ("souhrn",)), (("co_s_tim",), ("nalezy", "doporuceni")))


def _additions(request, report, shown) -> dict:
    """Co jde na místo přidat: vlastní text, graf a další části, které mají co ukázat."""
    kind, context = blocks.report_kind(report), _context(request, report, shown.audience)
    present = {b["blok"] for b in context["blocks"]}
    said = {k for a, b in SAME_CONTENT for x, y in ((a, b), (b, a)) if present & set(x) for k in y}
    others, empty = [], []
    for _, items in blocks.library(kind):
        for block in items:
            if block.key in present | said or block.multiple or block.fixed:
                continue
            if blocks.emptied(block.key, context):
                empty.append((block, "Všechno, co v ní bylo, někdo vyřadil. Dejte u toho Vrátit."))
            elif blocks.block_content(blocks.item(block.key), shown, context):
                others.append(block)
            elif why := blocks.EMPTY_NOTES.get(block.key):
                empty.append((block, why))
    return {"za": request.GET.get("za", ""), "others": others, "empty": empty,
            "saved": saved_texts.offer(request.user, SavedText.Kind.TEXT),
            "text": blocks.BLOCKS["text"], "graph": blocks.BLOCKS["vlastni_graf"]
            if kind in blocks.BLOCKS["vlastni_graf"].kinds else None,
            "graph_options": _options(blocks.BLOCKS["vlastni_graf"],
                                      blocks.BLOCKS["vlastni_graf"].defaults(), shown)
            if kind in blocks.BLOCKS["vlastni_graf"].kinds else []}


# --- podklad pro stránku -----------------------------------------------------------------------------------

def page_context(request, report, context=None) -> dict:
    """Co stránka zprávy potřebuje k úpravám: adresy a texty, které se mohou změnit."""
    team = _team(report)
    may = report.is_editable and access.can(request.user, "reports_draft")
    return {
        "edit_url": reverse("team_report_edit" if team else "report_edit", args=[report.pk])
        if may else "",
        "may_click": may and not (False if team else report.is_genetic),
        "notices": notices(report, None if report.is_genetic else context)
        if report.is_editable else "",
        "undo": bool(report.edit_steps), "llm_enabled": llm.is_enabled(),
        **({"saved_kind": (kind := saved_texts.kind_for(report)),
            "saved": saved_texts.offer(request.user, kind)} if may else {}),
        **(changes(report) if may and not report.is_genetic else {}),
        **(parts_proposal(report, context) if may and not (team or report.is_genetic) else {}),
    }
