"""
Odkud to víme: zdroj karty s odkazem na článek a tím, co podle karty dokládá.

Zdroje z podkladů většinou nesou jen citaci. Aby šla věta porovnat se zdrojem jedním kliknutím,
sestaví se odkaz z ní: podle názvu článku v PubMedu, u databází NCBI rovnou na gen nebo variantu.
"""

import re
from urllib.parse import quote_plus

from . import wording

PUBMED = "https://pubmed.ncbi.nlm.nih.gov/?term="
# „Autoři (2018). Název. Časopis…“ a „Autoři et al. Název. Časopis. 2007;…“
_APA = re.compile(r"\(\d{4}\)\.\s+(.+?)[.?!](?=\s+[A-Z]|\s*$)")
_VANCOUVER = re.compile(r"^[^.]+?(?:\bet al)?\.\s+(.+?)[.?!](?=\s+[A-Z])")


def title_of(citation: str) -> str:
    """Název článku z citace (k hledání); prázdný, když ho nejde spolehlivě poznat."""
    text = " ".join((citation or "").split())
    found = _APA.search(text) or _VANCOUVER.match(text)
    title = found.group(1).strip() if found else ""
    if len(title.split()) >= 4:
        return title
    # krátký název („Exercise and interleukin-6“) sám nestačí – pomůže příjmení prvního autora
    author = re.match(r"[^\W\d_]+(?:[-’'][^\W\d_]+)*", text)
    return f"{title} {author.group(0)}" if author and len(title.split()) >= 2 else ""


def link(source, variant=None) -> tuple[str, str]:
    """(adresa, popisek odkazu); prázdné, když není kam vést."""
    if source.url:
        return source.url, "otevřít"
    article = source.article
    if article is not None and article.doi:
        return f"https://doi.org/{article.doi}", "otevřít"
    citation = source.citation or ""
    if "NCBI" in citation or "National Center for Biotechnology" in citation:
        if rsid := re.search(r"\brs\d+\b", citation):
            return f"https://www.ncbi.nlm.nih.gov/snp/{rsid.group(0)}", "otevřít v dbSNP"
        if variant is not None:
            gene = variant.gene.split("/")[0]
            return (f"https://www.ncbi.nlm.nih.gov/gene/?term={quote_plus(gene)}%5Bsym%5D+AND+"
                    "human%5Borgn%5D", "otevřít v NCBI Gene")
    if title := title_of(citation):
        return PUBMED + quote_plus(title), "najít v PubMedu"
    return "", ""


def shows(label: str, evidence) -> list[str]:
    """Věty z důkazů karty, které se o zdroj opírají („101 sportovců; u AA zlepšení…“)."""
    out = []
    for row in evidence:
        for paragraph in wording.paragraphs(row.basis_text):
            for sentence in paragraph:
                text = sentence.text
                if label in sentence.labels and not text.endswith(":") and text not in out:
                    out.append(text)
    return out


def cited(card, labels: list[str]) -> list[dict]:
    """Zdroje podle štítků v pořadí, v jakém je věty uvádějí."""
    if not labels:
        return []
    evidence = list(card.evidence.all())
    found = {s.label: s for s in card.sources.select_related("article")}
    out = []
    for label in dict.fromkeys(labels):
        source = found.get(label)
        if source is None:
            continue
        url, text = link(source, card.variant)
        out.append({"label": label, "citation": " ".join(source.citation.split()), "url": url,
                    "link": text, "article": source.article, "shows": shows(label, evidence)})
    return out
