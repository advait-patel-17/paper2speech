from typing import Literal
from pydantic import BaseModel

BlockKind = Literal[
    "title",
    "authors",
    "abstract",
    "heading",
    "paragraph",
    "caption",
    "equation",
    "figure",
    "table",
    "bibitem",
]

InlineKind = Literal["text", "math", "citation"]


class Inline(BaseModel):
    """An inline run inside a paragraph: plain text, an inline math node,
    or a citation pointing at a bibitem id.
    """

    kind: InlineKind
    text: str | None = None
    # Math-only fields
    alttext: str | None = None
    mathml: str | None = None
    # Citation-only field: id of the referenced bibitem (e.g. "bib.bib2")
    target: str | None = None


class Block(BaseModel):
    kind: BlockKind
    text: str | None = None
    mathml: str | None = None
    level: int | None = None
    label: str | None = None
    # Inline runs that make up a paragraph (citations, inline math, text).
    # When present, ``text`` holds the flattened plain text of the paragraph.
    inlines: list[Inline] | None = None


class Document(BaseModel):
    title: str
    authors: list[str]
    blocks: list[Block]
