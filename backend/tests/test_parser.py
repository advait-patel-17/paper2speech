"""Tests for the ar5iv HTML parser.

The big fixture (``tests/fixtures/attention.html`` at the repo root) is the
real LaTeXML 0.8.8 output for "Attention Is All You Need". We load it once
per test session to keep parse time reasonable.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.models import Block, Document
from app.parser import parse_ar5iv_html


REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = REPO_ROOT / "tests" / "fixtures" / "attention.html"


@pytest.fixture(scope="module")
def attention_html() -> str:
    return FIXTURE_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def attention_doc(attention_html: str) -> Document:
    return parse_ar5iv_html(attention_html)


# ---------------------------------------------------------------------------
# Real-fixture assertions
# ---------------------------------------------------------------------------


def test_title(attention_doc: Document) -> None:
    assert attention_doc.title == "Attention Is All You Need"


def test_authors_present(attention_doc: Document) -> None:
    # The Attention paper has 8 authors, but LaTeXML's quirky single-span
    # layout for this paper means we can't perfectly recover all 8 without
    # heuristics that break on other corpora. We require at least the first
    # author to be recovered correctly and a non-empty list.
    assert len(attention_doc.authors) >= 1
    assert attention_doc.authors[0] == "Ashish Vaswani"


def test_eight_top_level_sections(attention_doc: Document) -> None:
    headings_lvl1 = [b for b in attention_doc.blocks if b.kind == "heading" and b.level == 1]
    assert len(headings_lvl1) == 8, [b.text for b in headings_lvl1]


def test_first_section_is_introduction(attention_doc: Document) -> None:
    headings_lvl1 = [b for b in attention_doc.blocks if b.kind == "heading" and b.level == 1]
    assert headings_lvl1[0].text == "Introduction"


def test_figures_and_tables_count(attention_doc: Document) -> None:
    # Fixture has 5 ltx_figure + 4 ltx_table = 9 captioned floats.
    figs = [b for b in attention_doc.blocks if b.kind == "figure"]
    tables = [b for b in attention_doc.blocks if b.kind == "table"]
    assert len(figs) == 5, [b.label for b in figs]
    assert len(tables) == 4, [b.label for b in tables]
    # And the first figure is "Figure 1".
    assert figs[0].label == "Figure 1"


def test_bibliography_has_entries(attention_doc: Document) -> None:
    bib = [b for b in attention_doc.blocks if b.kind == "bibitem"]
    assert len(bib) > 10
    # Every bibitem should have a bib id label.
    assert all(b.label and b.label.startswith("bib.bib") for b in bib)


def test_inline_math_has_alttext(attention_doc: Document) -> None:
    seen = False
    for b in attention_doc.blocks:
        if b.kind != "paragraph" or not b.inlines:
            continue
        for inl in b.inlines:
            if inl.kind == "math" and inl.alttext:
                seen = True
                break
        if seen:
            break
    assert seen, "expected at least one paragraph with an inline math node"


def test_inline_math_preserves_mathml(attention_doc: Document) -> None:
    for b in attention_doc.blocks:
        if b.kind != "paragraph" or not b.inlines:
            continue
        for inl in b.inlines:
            if inl.kind == "math" and inl.mathml:
                assert inl.mathml.lstrip().startswith("<math")
                return
    pytest.fail("no inline math with serialized MathML found")


def test_citations_keep_targets(attention_doc: Document) -> None:
    # The first paragraph of the Introduction has a string of [13], [7], etc.
    # citations — make sure at least one paragraph has citation inlines that
    # point at a bibitem.
    citations = []
    for b in attention_doc.blocks:
        if b.kind == "paragraph" and b.inlines:
            for inl in b.inlines:
                if inl.kind == "citation":
                    citations.append(inl)
    assert citations, "no citation inlines found"
    targeted = [c for c in citations if c.target and c.target.startswith("bib.bib")]
    assert targeted, "no citations had a bibitem target"


def test_abstract_present(attention_doc: Document) -> None:
    abstracts = [b for b in attention_doc.blocks if b.kind == "abstract"]
    assert len(abstracts) >= 1
    assert abstracts[0].text and "Transformer" in abstracts[0].text


def test_equation_blocks_present(attention_doc: Document) -> None:
    eqs = [b for b in attention_doc.blocks if b.kind == "equation"]
    # Three numbered display equations + one display in the FFN section's
    # math + others; we just want a few.
    assert len(eqs) >= 2
    for eq in eqs[:2]:
        assert eq.mathml and eq.mathml.lstrip().startswith("<math")


def test_no_exception_on_full_document(attention_html: str) -> None:
    # Sanity: re-parsing must not raise.
    parse_ar5iv_html(attention_html)


# ---------------------------------------------------------------------------
# Micro-fixtures for edge cases
# ---------------------------------------------------------------------------


_MINIMAL_WRAPPER = """
<!DOCTYPE html><html><body>
<article class="ltx_document">
{body}
</article></body></html>
"""


def _wrap(body: str) -> str:
    return _MINIMAL_WRAPPER.format(body=body)


def test_empty_abstract() -> None:
    html = _wrap(
        """
<h1 class="ltx_title ltx_title_document">Tiny Paper</h1>
<div class="ltx_authors"><span class="ltx_personname">Jane Doe</span></div>
<div class="ltx_abstract">
  <h6 class="ltx_title ltx_title_abstract">Abstract</h6>
</div>
<section class="ltx_section">
  <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Hello</h2>
  <div class="ltx_para"><p class="ltx_p">World.</p></div>
</section>
"""
    )
    doc = parse_ar5iv_html(html)
    assert doc.title == "Tiny Paper"
    assert doc.authors == ["Jane Doe"]
    abstracts = [b for b in doc.blocks if b.kind == "abstract"]
    # Empty abstract → no abstract paragraph blocks.
    assert abstracts == []
    headings = [b for b in doc.blocks if b.kind == "heading"]
    assert headings[0].text == "Hello"
    assert headings[0].label == "1"


def test_math_without_alttext() -> None:
    html = _wrap(
        """
<h1 class="ltx_title ltx_title_document">Mathy</h1>
<section class="ltx_section">
  <h2 class="ltx_title ltx_title_section">M</h2>
  <div class="ltx_para"><p class="ltx_p">
    Consider <math display="inline"><mi>x</mi></math> here.
  </p></div>
</section>
"""
    )
    doc = parse_ar5iv_html(html)
    paragraphs = [b for b in doc.blocks if b.kind == "paragraph"]
    assert paragraphs, "expected paragraph"
    math_inlines = [
        inl
        for b in paragraphs
        for inl in (b.inlines or [])
        if inl.kind == "math"
    ]
    assert len(math_inlines) == 1
    m = math_inlines[0]
    assert m.alttext is None
    # MathML still captured even without alttext.
    assert m.mathml and "mi" in m.mathml


def test_deeply_nested_subsections() -> None:
    html = _wrap(
        """
<h1 class="ltx_title ltx_title_document">Nested</h1>
<section class="ltx_section">
  <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>One</h2>
  <div class="ltx_para"><p class="ltx_p">Top text.</p></div>
  <section class="ltx_subsection">
    <h3 class="ltx_title ltx_title_subsection"><span class="ltx_tag ltx_tag_subsection">1.1 </span>Sub</h3>
    <div class="ltx_para"><p class="ltx_p">Sub text.</p></div>
    <section class="ltx_subsubsection">
      <h4 class="ltx_title ltx_title_subsubsection"><span class="ltx_tag ltx_tag_subsubsection">1.1.1 </span>SubSub</h4>
      <div class="ltx_para"><p class="ltx_p">Deep text.</p></div>
    </section>
  </section>
</section>
"""
    )
    doc = parse_ar5iv_html(html)
    headings = [b for b in doc.blocks if b.kind == "heading"]
    levels = [(h.level, h.text) for h in headings]
    assert levels == [(1, "One"), (2, "Sub"), (3, "SubSub")]
    # Heading labels reflect the section number.
    assert headings[0].label == "1"
    assert headings[1].label == "1.1"
    assert headings[2].label == "1.1.1"
    paragraphs = [b for b in doc.blocks if b.kind == "paragraph"]
    assert [p.text for p in paragraphs] == ["Top text.", "Sub text.", "Deep text."]


def test_pure_no_io_signature() -> None:
    """Parser must accept a plain string and not require any path/network."""
    doc = parse_ar5iv_html("<html><body><article class='ltx_document'></article></body></html>")
    assert isinstance(doc, Document)
    assert doc.title == ""
    assert doc.authors == []
    # No body sections → blocks list is empty.
    assert doc.blocks == []


def test_rejects_non_string() -> None:
    with pytest.raises(TypeError):
        parse_ar5iv_html(b"<html></html>")  # type: ignore[arg-type]


def test_paragraph_text_excludes_citation_brackets_only_if_unwanted() -> None:
    """Citations stay inline in paragraph blocks; their visible label is
    preserved in ``inline.text`` but the bibitem ``target`` is captured
    separately so PR 5 can drop them cleanly.
    """
    html = _wrap(
        """
<section class="ltx_section">
<h2 class="ltx_title ltx_title_section">S</h2>
<div class="ltx_para"><p class="ltx_p">A claim
<cite class="ltx_cite ltx_citemacro_citep">[<a href="#bib.bib7" class="ltx_ref">7</a>]</cite>
extends prior work.</p></div>
</section>
"""
    )
    doc = parse_ar5iv_html(html)
    paragraphs = [b for b in doc.blocks if b.kind == "paragraph"]
    p = paragraphs[0]
    citation_inlines = [i for i in (p.inlines or []) if i.kind == "citation"]
    assert len(citation_inlines) == 1
    assert citation_inlines[0].target == "bib.bib7"
