"""
Nápověda a hledání asistentky (12/2026): sady zkušebních otázek s prahy.

Asistentka odpovídá jen z nápovědy – co hledání nenajde, to neví. Test proto hlídá, že
úprava nápovědy (stránka O aplikaci, docs/) nebo hledání nic nezhorší: na otázky položené
různými slovy musí správná pasáž vyjít první (nebo aspoň do tří). A hlídá samotné časté
otázky: každá má slova, kterými se na ni lidé ptají, a stránku, kterou asistentka nabídne
otevřít, jen ze seznamu stránek aplikace.
"""

import html
import io
import re
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command

from apps.assistant import answer, knowledge, targets, trial
from apps.assistant.trial_questions import SETS
from tests.test_llm import model  # noqa: F401  (fixtura: model na místním serveru)

ABOUT = Path(settings.BASE_DIR) / "templates" / "core" / "about.html"


@pytest.fixture
def napoveda(db, settings):
    settings.LLM_ENABLED = False
    return knowledge.index()


def _faq_source() -> str:
    source = ABOUT.read_text(encoding="utf-8")
    start = source.index('<section id="faq"')
    return source[start:source.index("</section>", start)]


# sada → (první aspoň %, do tří aspoň %, nejvýš tolikrát nic); dnes 100/100, 93/100, 98/98
PRAHY = {"ladici": (97, 99, 0), "kontrolni": (88, 97, 0), "cerstva": (93, 95, 1)}


@pytest.mark.parametrize("sada", sorted(PRAHY))
def test_hledani_na_zkusebnich_otazkach(napoveda, sada):
    first, top3, nothing = PRAHY[sada]
    result = trial.measure(SETS[sada])
    report = "\n".join(f"[{place or '–'}] {text} → {headings}"
                       for text, place, headings in result.misses)
    assert result.total == len(SETS[sada]) >= 50
    assert result.share(result.first) >= first, report
    assert result.share(result.top3) >= top3, report
    assert result.nothing <= nothing, report


def test_zkusebni_otazky_cekaji_pasaze_ktere_v_napovede_jsou(napoveda):
    """Očekávaný nadpis, který v nápovědě není (přejmenovaná otázka), by test potichu oslabil."""
    headings = [knowledge.normalize(p.heading) for p in napoveda.passages]
    for name, questions in SETS.items():
        assert len({text for text, _ in questions}) == len(questions), name
        for text, gold in questions:
            for part in gold:
                assert any(knowledge.normalize(part) in h for h in headings), (name, text, part)


def test_situacni_otazky_najde_az_vyber_modelem(napoveda, monkeypatch):
    """
    Popis situace jinými slovy hledání podle slov většinou nenajde – proto vybírá model.
    Tady ho zastoupí výběr, který vždy ukáže správnou častou otázku: hlídá se, že vybraná
    otázka jde první a že se model nevolá tam, kde si hledání je jisté.
    """
    questions = SETS["situacni"]
    alone = trial.measure(questions)
    assert alone.share(alone.first) < 60 and alone.nothing > 0      # samo to nestačí
    gold = dict(questions)
    asked = []

    def perfect(text):
        asked.append(text)
        wanted = [knowledge.normalize(part) for part in gold[text]]
        return [p for p in knowledge.faq()
                if any(part in knowledge.normalize(p.heading) for part in wanted)][:1], 0.5

    monkeypatch.setattr(answer, "pick", perfect)
    helped = trial.measure(questions, model=True)
    assert helped.first == helped.total and helped.nothing == 0
    assert 0 < helped.calls == len(asked) < helped.total            # jisté hledání se neptá
    assert helped.seconds == pytest.approx(0.5 * helped.calls)


def test_caste_otazky_maji_slova_a_cile(napoveda):
    source = _faq_source()
    entries = re.findall(r"<details([^>]*)>\s*<summary>(.*?)</summary>", source, re.S)
    questions = [html.unescape(re.sub(r"<[^>]+>", "", q)).strip() for _, q in entries]
    assert len(entries) >= 90 and len(set(questions)) == len(questions)
    known = {t.key for t in targets.TARGETS}
    with_target = 0
    for attrs, question in entries:
        words = re.search(r'data-slova="([^"]+)"', attrs)
        assert words and len(words.group(1).split()) >= 2, question   # jak se na to lidé ptají
        goal = re.search(r'data-cil="([^"]*)"', attrs)
        if goal:
            with_target += 1
            assert goal.group(1).split() and set(goal.group(1).split()) <= known, question
    assert with_target >= 80                                          # většina vede na stránku
    # skupiny jsou jen nadpisy – pasáží je přesně tolik, kolik otázek
    faq = knowledge.faq()
    assert [p.heading.split(" › ", 1)[1] for p in faq] == questions
    assert all(p.keywords and p.text and p.intro for p in faq)
    assert len(re.findall(r'<h3 class="faq-skupina">', source)) >= 8
    # častá otázka nabídne stránku, kterou má u sebe – ne stránku kapitoly
    by_question = {p.heading.split(" › ", 1)[1]: p for p in faq}
    assert by_question["Jak si změním heslo?"].targets == ("ucet",)
    assert by_question["Jak vytvořím pravidlo a proč nedává nález?"].targets == (
        "pravidla", "nove_pravidlo")
    assert by_question["Jak zapnu tmavý režim?"].targets == ()


def test_prikaz_zmeri_hledani(napoveda):
    out = io.StringIO()
    call_command("zkouska_asistentky", stdout=out)
    text = out.getvalue()
    assert "Hledání podle slov" in text and "S výběrem" not in text
    for name in ("ladicí", "kontrolní", "čerstvá", "situační"):
        assert re.search(rf"{name}\s+\d+ otázek · první\s+\d+ % · do tří\s+\d+ % · nic \d+", text)
    # s modelem jen tam, kde model běží – jinak řekne proč a nic nevolá
    out = io.StringIO()
    call_command("zkouska_asistentky", "--model", "--vypis", stdout=out)
    text = out.getvalue()
    assert "situační" in text and "ladicí" not in text
    assert "S modelem měřit nejde" in text


def test_prikaz_zmeri_i_vyber_modelem(db, model):  # noqa: F811
    """S --model se u nejistých otázek ptá modelu; ten tu vždy vybere první častou otázku."""
    model.reply = "1"
    out = io.StringIO()
    call_command("zkouska_asistentky", "--model", stdout=out)
    text = out.getvalue()
    assert "S výběrem časté otázky modelem (testovaci-model)" in text
    row = re.search(r"situační\s+30 otázek · první\s+(\d+) % · do tří\s+\d+ % · nic 0 · "
                    r"model vybíral (\d+)×", text.split("S výběrem")[1])
    assert row and 20 <= int(row.group(2)) < 30
    bodies = [r["body"] for r in model.requests if "body" in r]
    assert len(bodies) == int(row.group(2)) and all("max_tokens" not in b for b in bodies)
    assert all("Časté otázky:\n1. Jak založím účet kolegovi?" in b["messages"][1]["content"]
               for b in bodies)
