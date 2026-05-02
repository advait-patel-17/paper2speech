from typing import Literal
from pydantic import BaseModel

BlockKind = Literal["title", "authors", "heading", "paragraph", "caption", "equation"]

class Block(BaseModel):
    kind: BlockKind
    text: str | None = None
    mathml: str | None = None
    level: int | None = None
    label: str | None = None

class Document(BaseModel):
    title: str
    authors: list[str]
    blocks: list[Block]
