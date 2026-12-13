from typing import Literal

from pydantic import BaseModel, Field


class SourceRegion(BaseModel):
    page: int = Field(ge=1)
    # PDF points, top-left origin, (left, top, right, bottom).
    bbox: tuple[float, float, float, float] | None = None


class SourcePage(BaseModel):
    number: int = Field(ge=1)
    status: Literal["native", "ocr", "mixed", "unavailable"]
    issues: list[
        Literal[
            "conversion_failed", "no_text", "low_ocr_confidence", "broken_text_layer"
        ]
    ]


class BlogBlock(BaseModel):
    id: str
    section_id: str | None = None
    kind: Literal[
        "heading",
        "paragraph",
        "figure",
        "table",
        "formula",
        "caption",
        "header",
        "footer",
    ]
    sources: list[SourceRegion]
    text: str | None = None
    caption: str | None = None
    caption_sources: list[SourceRegion] = Field(default_factory=list)
    uncertain: bool = False


class BlogSection(BaseModel):
    id: str
    heading_id: str
    parent_id: str | None = None
    level: int = Field(ge=1)


class BlogDocument(BaseModel):
    document_sha256: str
    title: str | None = None
    author: str | None = None
    subject: str | None = None
    pages: list[SourcePage]
    sections: list[BlogSection]
    blocks: list[BlogBlock]
