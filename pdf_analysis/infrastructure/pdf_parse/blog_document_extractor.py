import hashlib
import math
from functools import lru_cache
from pathlib import Path
from threading import Lock

import pymupdf
from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import (
    ContentLayer,
    DocItem,
    DocItemLabel,
    DoclingDocument,
    PictureItem,
    SectionHeaderItem,
    TableItem,
    TextItem,
)

from domain.entities.blog_document import (
    BlogBlock,
    BlogDocument,
    BlogSection,
    SourcePage,
    SourceRegion,
)

# The converter caches CPU models. Serialize calls to keep model memory bounded.
_conversion_lock = Lock()


@lru_cache(maxsize=1)
def _converter() -> DocumentConverter:
    return DocumentConverter(
        format_options={
            InputFormat.PDF: PdfFormatOption(
                pipeline_options=PdfPipelineOptions(
                    enable_remote_services=False,
                    generate_parsed_pages=True,
                    ocr_options=RapidOcrOptions(replace_broken_text_layer=True),
                ),
            ),
        },
    )


def _regions(item: DocItem, doc: DoclingDocument) -> list[SourceRegion]:
    regions = []
    for source in item.prov:
        page = doc.pages.get(source.page_no)
        if page is None:
            regions.append(SourceRegion(page=source.page_no))
            continue
        box = source.bbox.to_top_left_origin(page.size.height)
        regions.append(
            SourceRegion(page=source.page_no, bbox=(box.l, box.t, box.r, box.b))
        )
    return regions


def _block(item: DocItem, doc: DoclingDocument) -> BlogBlock:
    sources = _regions(item, doc)
    text = item.text.strip() if isinstance(item, TextItem) else None
    block = BlogBlock(
        id=item.self_ref, kind="paragraph", sources=sources, text=text or None
    )
    if isinstance(item, (PictureItem, TableItem)):
        block.kind = "table" if isinstance(item, TableItem) else "figure"
        block.caption = item.caption_text(doc).strip() or None
        block.caption_sources = [
            region
            for ref in item.captions
            if isinstance(caption := ref.resolve(doc), DocItem)
            for region in _regions(caption, doc)
        ]
        if isinstance(item, TableItem):
            block.text = item.export_to_markdown(doc).strip() or None
    elif item.label in (DocItemLabel.SECTION_HEADER, DocItemLabel.TITLE):
        block.kind = "heading"
    elif item.label == DocItemLabel.FORMULA:
        block.kind = "formula"
    elif item.label == DocItemLabel.CAPTION:
        block.kind = "caption"
    elif item.label == DocItemLabel.PAGE_HEADER:
        block.kind = "header"
    elif item.label == DocItemLabel.PAGE_FOOTER:
        block.kind = "footer"
    block.uncertain = (
        not sources
        or (block.kind == "formula" and block.text is None)
        or (
            block.kind in ("figure", "table")
            and not any(source.bbox for source in sources)
        )
    )
    return block


def extract_blog_document(path: Path) -> BlogDocument:
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    with pymupdf.open(path) as pdf:
        if not pdf.is_pdf or pdf.needs_pass or not pdf.page_count:
            raise ValueError("A readable PDF is required")
        page_count = pdf.page_count
        metadata = pdf.metadata or {}

    with _conversion_lock:
        result = _converter().convert(path, raises_on_error=False)
    doc = result.document
    converted_pages = {page.page_no: page for page in result.pages}
    pages = []
    for number in range(1, page_count + 1):
        page = converted_pages.get(number)
        issues = []
        if (
            page is None
            or page.size is None
            or result.status == ConversionStatus.FAILURE
        ):
            issues.append("conversion_failed")
        cells = [cell for cell in page.cells if cell.text.strip()] if page else []
        ocr_cells = [cell for cell in cells if cell.from_ocr]
        if not cells:
            status = "unavailable"
            issues.append("no_text")
        elif not ocr_cells:
            status = "native"
        else:
            status = "ocr" if len(ocr_cells) == len(cells) else "mixed"
        confidence = result.confidence.pages.get(number)
        if confidence is not None:
            if math.isfinite(confidence.parse_score) and confidence.parse_score < 0.5:
                issues.append("broken_text_layer")
            if (
                ocr_cells
                and math.isfinite(confidence.ocr_score)
                and confidence.ocr_score < 0.8
            ):
                issues.append("low_ocr_confidence")
        pages.append(
            SourcePage.model_validate(
                {"number": number, "status": status, "issues": issues}
            )
        )

    uncertain_pages = {
        page.number
        for page in pages
        if page.status == "unavailable"
        or "conversion_failed" in page.issues
        or "low_ocr_confidence" in page.issues
        or (page.status == "native" and "broken_text_layer" in page.issues)
    }
    blocks = []
    sections: list[BlogSection] = []
    parents: list[BlogSection] = []
    extracted_title: str | None = None
    for item, _ in doc.iterate_items(
        included_content_layers={ContentLayer.BODY, ContentLayer.FURNITURE},
    ):
        if not isinstance(item, DocItem):
            continue
        block = _block(item, doc)
        block.uncertain |= any(
            source.page in uncertain_pages for source in block.sources
        )
        if item.content_layer == ContentLayer.BODY:
            if item.label == DocItemLabel.TITLE and extracted_title is None:
                extracted_title = block.text
            if isinstance(item, SectionHeaderItem) and block.text:
                while parents and parents[-1].level >= item.level:
                    parents.pop()
                section = BlogSection(
                    id=f"section:{block.id}",
                    heading_id=block.id,
                    level=item.level,
                    parent_id=parents[-1].id if parents else None,
                )
                parents.append(section)
                sections.append(section)
            block.section_id = parents[-1].id if parents else None
        blocks.append(block)

    return BlogDocument(
        document_sha256=digest,
        title=metadata.get("title") or extracted_title,
        author=metadata.get("author") or None,
        subject=metadata.get("subject") or None,
        pages=pages,
        sections=sections,
        blocks=blocks,
    )
