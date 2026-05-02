"""Pure parser for ar5iv / LaTeXML HTML.

This module is intentionally I/O free: it converts an HTML string produced by
ar5iv (or arXiv's LaTeXML-rendered HTML pipeline) into the ``Document`` /
``Block`` / ``Inline`` types defined in :mod:`app.models`.

The parser walks the LaTeXML class taxonomy directly — ``ltx_title``,
``ltx_section``, ``ltx_para``, ``ltx_p``, ``ltx_abstract``, ``ltx_figure``,
``ltx_table``, ``ltx_equation``, ``ltx_bibliography``, ``ltx_cite``, etc. —
rather than guessing from generic HTML tags, which is brittle on these docs.

Downstream PRs will:
- PR 4: drop the bibliography from rendered output;
- PR 5: optionally strip citation inlines before TTS;
- PR 7: feed inline math MathML into Speech Rule Engine.

We therefore preserve both the TeX ``alttext`` and the raw MathML of every
math node so later stages have a choice.
"""

from __future__ import annotations

import re
from typing import Iterable

from lxml import etree, html as lxml_html

from .models import Block, Document, Inline


# Whitespace inside ar5iv paragraphs is mostly meaningful text plus stray
# pretty-print newlines from the LaTeXML output. We collapse runs of
# whitespace (including newlines) to single spaces inside paragraphs, but we
# never strip whitespace from math ``alttext`` — math source is byte-exact.
_WS_RUN = re.compile(r"\s+")


def _collapse_ws(s: str) -> str:
    return _WS_RUN.sub(" ", s)


def _has_class(node: etree._Element, cls: str) -> bool:
    """Return True if ``node`` has ``cls`` among its space-separated class names."""
    classes = node.get("class")
    if not classes:
        return False
    return cls in classes.split()


def _has_any_class(node: etree._Element, classes: Iterable[str]) -> bool:
    have = node.get("class")
    if not have:
        return False
    parts = set(have.split())
    return any(c in parts for c in classes)


def _mathml_to_string(math: etree._Element) -> str:
    """Serialise a ``<math>`` element back to a MathML string.

    We use lxml's serializer with ``method="xml"`` so namespace prefixes are
    preserved. The result is what PR 7's SRE pipeline will consume.
    """
    return etree.tostring(math, method="xml", encoding="unicode", with_tail=False)


def _strip_tag_span(heading: etree._Element) -> str:
    """Return the visible text of a heading with the ``ltx_tag`` span removed.

    LaTeXML renders ``<h2>... <span class="ltx_tag ltx_tag_section">3 </span>Title</h2>``.
    We want just ``"Title"`` — the numbering is reconstructable from the
    ``level`` field on the Block.
    """
    parts: list[str] = []
    if heading.text:
        parts.append(heading.text)
    for child in heading:
        if _has_any_class(
            child,
            (
                "ltx_tag_section",
                "ltx_tag_subsection",
                "ltx_tag_subsubsection",
                "ltx_tag_paragraph",
                "ltx_tag",
            ),
        ):
            # Skip the tag span itself but keep its tail (text after </span>).
            if child.tail:
                parts.append(child.tail)
            continue
        # For non-tag children, take their full inner text.
        text = "".join(child.itertext())
        if text:
            parts.append(text)
        if child.tail:
            parts.append(child.tail)
    return _collapse_ws("".join(parts)).strip()


def _heading_section_label(heading: etree._Element) -> str | None:
    """Extract the numbered label like ``"3.2"`` from the heading's tag span."""
    for child in heading:
        if _has_any_class(
            child,
            (
                "ltx_tag_section",
                "ltx_tag_subsection",
                "ltx_tag_subsubsection",
                "ltx_tag_paragraph",
            ),
        ):
            text = "".join(child.itertext())
            return text.strip() or None
    return None


# ---------------------------------------------------------------------------
# Inline (paragraph content) extraction
# ---------------------------------------------------------------------------


def _is_math(node: etree._Element) -> bool:
    tag = node.tag
    if not isinstance(tag, str):
        return False
    # MathML elements come through with their namespace stripped after our
    # cleanup, but lxml may also keep them as ``{http://www.w3.org/1998/Math/MathML}math``.
    return tag == "math" or tag.endswith("}math")


def _is_cite(node: etree._Element) -> bool:
    return node.tag == "cite" and _has_class(node, "ltx_cite")


def _cite_target(cite: etree._Element) -> str | None:
    """First ``href`` of an ``<a class="ltx_ref">`` inside the cite, sans ``#``."""
    for a in cite.iter("a"):
        href = a.get("href")
        if href and href.startswith("#"):
            return href[1:]
    return None


def _math_inline(math: etree._Element) -> Inline:
    alttext = math.get("alttext")
    return Inline(
        kind="math",
        text=alttext or None,
        alttext=alttext,
        mathml=_mathml_to_string(math),
    )


def _walk_inlines(node: etree._Element) -> list[Inline]:
    """Walk a paragraph element and produce a flat list of Inline runs.

    The strategy is a manual DOM walk so we can short-circuit at math/cite
    boundaries (we don't want to descend into them and lose their structure).
    """
    runs: list[Inline] = []
    buf: list[str] = []

    def flush_text() -> None:
        if not buf:
            return
        text = _collapse_ws("".join(buf))
        if text:
            # Merge into previous text run if possible — keeps the inline
            # list compact for callers.
            if runs and runs[-1].kind == "text":
                merged = (runs[-1].text or "") + text
                runs[-1] = Inline(kind="text", text=merged)
            else:
                runs.append(Inline(kind="text", text=text))
        buf.clear()

    def visit(el: etree._Element, include_text: bool = True) -> None:
        if include_text and el.text:
            buf.append(el.text)
        for child in el:
            if _is_math(child):
                flush_text()
                runs.append(_math_inline(child))
            elif _is_cite(child):
                flush_text()
                target = _cite_target(child)
                # Capture the visible label, e.g. "[13]", as the citation's
                # text — useful for debugging and as a fallback if downstream
                # decides to render rather than strip.
                label = _collapse_ws("".join(child.itertext())).strip()
                runs.append(
                    Inline(
                        kind="citation",
                        text=label or None,
                        target=target,
                    )
                )
            else:
                # Recurse into ordinary inline elements (spans, <a>, etc.).
                visit(child, include_text=True)
            if child.tail:
                buf.append(child.tail)

    visit(node)
    flush_text()
    return runs


def _flatten_inlines(inlines: list[Inline]) -> str:
    """Reconstruct the plain-text form of a paragraph for the Block.text field."""
    parts: list[str] = []
    for inl in inlines:
        if inl.kind == "text" and inl.text:
            parts.append(inl.text)
        elif inl.kind == "math":
            # Use alttext as a textual stand-in. Downstream may replace this
            # with SRE output; for now it keeps the plain text complete.
            if inl.alttext:
                parts.append(inl.alttext)
        elif inl.kind == "citation":
            if inl.text:
                parts.append(inl.text)
    return _collapse_ws("".join(parts)).strip()


# ---------------------------------------------------------------------------
# Block extraction
# ---------------------------------------------------------------------------


def _paragraph_block(p: etree._Element) -> Block:
    inlines = _walk_inlines(p)
    text = _flatten_inlines(inlines)
    return Block(kind="paragraph", text=text, inlines=inlines)


def _equation_blocks(container: etree._Element) -> list[Block]:
    """Yield one ``equation`` block per ``<math display="block">`` found."""
    out: list[Block] = []
    for math in container.iter():
        if not _is_math(math):
            continue
        if math.get("display") != "block":
            continue
        alttext = math.get("alttext")
        out.append(
            Block(
                kind="equation",
                text=alttext or None,
                mathml=_mathml_to_string(math),
            )
        )
    return out


def _figure_caption(fig: etree._Element) -> tuple[str | None, str | None]:
    """Return ``(label, caption_text)`` for an ``ltx_figure`` / ``ltx_table``.

    ``label`` is the figure number text from ``<span class="ltx_tag ltx_tag_figure">``
    (e.g. ``"Figure 1"``). ``caption_text`` is the rest of the caption.
    """
    for cap in fig.iter():
        if cap.tag != "figcaption" or not _has_class(cap, "ltx_caption"):
            continue
        label: str | None = None
        text_parts: list[str] = []
        if cap.text:
            text_parts.append(cap.text)
        for child in cap:
            if _has_any_class(child, ("ltx_tag_figure", "ltx_tag_table")):
                tag_text = _collapse_ws("".join(child.itertext())).strip()
                # Trim trailing "Figure 1: " → "Figure 1".
                if tag_text.endswith(":"):
                    tag_text = tag_text[:-1].rstrip()
                label = tag_text or None
                if child.tail:
                    text_parts.append(child.tail)
            else:
                text_parts.append("".join(child.itertext()))
                if child.tail:
                    text_parts.append(child.tail)
        return label, _collapse_ws("".join(text_parts)).strip() or None
    return None, None


def _figure_block(fig: etree._Element, *, kind: str) -> Block:
    label, text = _figure_caption(fig)
    return Block(kind=kind, text=text, label=label)


def _section_blocks(
    section: etree._Element, *, level: int, out: list[Block]
) -> None:
    """Recursively walk a section element and append its blocks to ``out``."""
    # Heading.
    heading = None
    for child in section:
        if isinstance(child.tag, str) and child.tag.startswith("h") and (
            _has_class(child, "ltx_title")
        ):
            heading = child
            break
    if heading is not None:
        text = _strip_tag_span(heading)
        label = _heading_section_label(heading)
        out.append(Block(kind="heading", text=text, level=level, label=label))

    # Body — each direct child is either a div.ltx_para, a figure, an
    # equation container, or a nested subsection.
    for child in section:
        if child is heading:
            continue
        if not isinstance(child.tag, str):
            continue
        cls = child.get("class") or ""
        cls_set = set(cls.split())

        if child.tag == "div" and "ltx_para" in cls_set:
            # Each ltx_para can hold one or more <p class="ltx_p"> children
            # plus possibly equation containers, figures, etc.
            _para_div_blocks(child, out)
        elif child.tag == "figure" and "ltx_figure" in cls_set:
            out.append(_figure_block(child, kind="figure"))
        elif child.tag == "figure" and "ltx_table" in cls_set:
            out.append(_figure_block(child, kind="table"))
        elif child.tag == "section" and (
            "ltx_subsection" in cls_set
            or "ltx_subsubsection" in cls_set
            or "ltx_section" in cls_set
            or "ltx_paragraph" in cls_set
        ):
            _section_blocks(child, level=level + 1, out=out)
        elif "ltx_equation" in cls_set or "ltx_equationgroup" in cls_set:
            out.extend(_equation_blocks(child))
        # else: ignore decorative elements (br, etc.).


def _para_div_blocks(div: etree._Element, out: list[Block]) -> None:
    """Process a ``<div class="ltx_para">`` container.

    These wrap the actual ``<p class="ltx_p">`` plus possibly inline figures
    or equation tables, so we walk the children and dispatch.
    """
    for child in div:
        if not isinstance(child.tag, str):
            continue
        cls = child.get("class") or ""
        cls_set = set(cls.split())

        if child.tag == "p" and "ltx_p" in cls_set:
            out.append(_paragraph_block(child))
        elif child.tag == "figure" and "ltx_figure" in cls_set:
            out.append(_figure_block(child, kind="figure"))
        elif child.tag == "figure" and "ltx_table" in cls_set:
            out.append(_figure_block(child, kind="table"))
        elif "ltx_equation" in cls_set or "ltx_equationgroup" in cls_set:
            out.extend(_equation_blocks(child))


# ---------------------------------------------------------------------------
# Top-level extractors
# ---------------------------------------------------------------------------


def _find_first(root: etree._Element, *, tag: str, cls: str) -> etree._Element | None:
    for el in root.iter(tag):
        if _has_class(el, cls):
            return el
    return None


def _extract_title(root: etree._Element) -> str:
    h = _find_first(root, tag="h1", cls="ltx_title_document")
    if h is None:
        return ""
    return _collapse_ws("".join(h.itertext())).strip()


def _extract_authors(root: etree._Element) -> list[str]:
    r"""Extract author names from ``<div class="ltx_authors">``.

    LaTeXML usually wraps each author in its own ``<span class="ltx_personname">``,
    but some papers (notably the Attention Is All You Need fixture) cram all
    authors into a single ``ltx_personname`` separated by ``\AND`` / ``&``
    LaTeX macros and ``<br>`` tags. We handle both shapes:

    * If multiple ``ltx_personname`` spans exist, take the first non-empty
      line of each (that line is the author's name; subsequent lines are
      affiliation / email).
    * If only one ``ltx_personname`` exists, split its rendered text on the
      ``&`` separator (LaTeXML's literal output of ``\AND``) and again take
      the first line of each chunk.
    """
    container = _find_first(root, tag="div", cls="ltx_authors")
    if container is None:
        return []

    spans = [s for s in container.iter("span") if _has_class(s, "ltx_personname")]

    def render_with_breaks(span: etree._Element) -> str:
        """Serialise a span's text content with ``<br>`` rendered as ``\n``,
        ignoring footnote markers (``ltx_note`` spans) which carry no name
        content.
        """
        chunks: list[str] = []
        if span.text:
            chunks.append(span.text)
        for child in span:
            if not isinstance(child.tag, str):
                continue
            if child.tag == "br":
                chunks.append("\n")
            elif _has_class(child, "ltx_note"):
                # Footnote marker — skip the marker but keep tail text.
                pass
            else:
                chunks.append("".join(child.itertext()))
            if child.tail:
                chunks.append(child.tail)
        return "".join(chunks)

    def first_name_line(block: str) -> str | None:
        """Return the first line that looks like a person's name."""
        for raw_line in block.splitlines():
            line = raw_line.strip()
            # Drop a leading "&" used by LaTeXML as an author separator.
            if line.startswith("&"):
                line = line[1:].strip()
            if not line:
                continue
            # Strip out residual LaTeX-source markers like "\AND".
            line = line.replace("\\AND", "").strip()
            if not line:
                continue
            # Skip emails and obvious URLs.
            if "@" in line or line.startswith("http"):
                continue
            return line
        return None

    out: list[str] = []
    if len(spans) >= 2:
        for span in spans:
            name = first_name_line(render_with_breaks(span))
            if name:
                out.append(name)
    elif spans:
        rendered = render_with_breaks(spans[0])
        # Split on the literal "&" separator that LaTeXML emits between
        # authors when ``\AND`` was used.
        for chunk in rendered.split("&"):
            name = first_name_line(chunk)
            if name:
                out.append(name)
    return out


def _extract_abstract(root: etree._Element) -> list[Block]:
    container = _find_first(root, tag="div", cls="ltx_abstract")
    if container is None:
        return []
    blocks: list[Block] = []
    for p in container.iter("p"):
        if not _has_class(p, "ltx_p"):
            continue
        para = _paragraph_block(p)
        # Re-tag as abstract so downstream can distinguish it.
        blocks.append(
            Block(
                kind="abstract",
                text=para.text,
                inlines=para.inlines,
            )
        )
    return blocks


def _extract_bibliography(root: etree._Element) -> list[Block]:
    container = _find_first(root, tag="section", cls="ltx_bibliography")
    if container is None:
        return []
    blocks: list[Block] = []
    for li in container.iter("li"):
        if not _has_class(li, "ltx_bibitem"):
            continue
        text = _collapse_ws("".join(li.itertext())).strip()
        blocks.append(
            Block(
                kind="bibitem",
                text=text,
                label=li.get("id"),
            )
        )
    return blocks


def _extract_body_sections(root: etree._Element) -> list[Block]:
    """Walk the article element and emit blocks for every top-level section.

    We treat every ``<section class="ltx_section">`` directly under the article
    as a top-level section (level=1). Bibliography sections are handled
    separately by :func:`_extract_bibliography`.
    """
    article = root
    for el in root.iter():
        if isinstance(el.tag, str) and el.tag == "article":
            article = el
            break

    blocks: list[Block] = []
    for child in article:
        if not isinstance(child.tag, str):
            continue
        if child.tag != "section":
            continue
        if not _has_class(child, "ltx_section"):
            continue
        if _has_class(child, "ltx_bibliography"):
            continue
        _section_blocks(child, level=1, out=blocks)
    return blocks


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def parse_ar5iv_html(html: str) -> Document:
    """Parse ar5iv / LaTeXML HTML into a structured :class:`Document`.

    Pure function — no I/O, no network. Whitespace inside paragraphs is
    collapsed to single spaces; math ``alttext`` is preserved verbatim.
    """
    if not isinstance(html, str):
        raise TypeError("parse_ar5iv_html expects a str of HTML")

    # ``html.fromstring`` is the lenient HTML5 parser; it handles ar5iv's
    # output (which is XHTML-ish but not strict). ``recover=True`` is on by
    # default for HTML.
    root = lxml_html.fromstring(html)

    title = _extract_title(root)
    authors = _extract_authors(root)
    abstract_blocks = _extract_abstract(root)
    body_blocks = _extract_body_sections(root)
    bib_blocks = _extract_bibliography(root)

    blocks: list[Block] = []
    if title:
        blocks.append(Block(kind="title", text=title))
    if authors:
        blocks.append(Block(kind="authors", text="; ".join(authors)))
    blocks.extend(abstract_blocks)
    blocks.extend(body_blocks)
    blocks.extend(bib_blocks)

    return Document(title=title, authors=authors, blocks=blocks)
