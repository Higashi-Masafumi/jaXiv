import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf

from infrastructure.pdf_parse.blog_document_extractor import extract_blog_document


@unittest.skipUnless(os.environ.get("JAXIV_PUBLIC_PDF"), "Set a public PDF path")
class BlogDocumentTest(unittest.TestCase):
    def test_public_pdf_references_are_stable(self) -> None:
        path = Path(os.environ["JAXIV_PUBLIC_PDF"])
        article = extract_blog_document(path)
        repeated = extract_blog_document(path)
        self.assertEqual(article.document_sha256, repeated.document_sha256)
        self.assertEqual(
            [(block.id, block.sources) for block in article.blocks],
            [(block.id, block.sources) for block in repeated.blocks],
        )
        self.assertTrue(article.sections)
        page_two = [
            block.text or ""
            for block in article.blocks
            if block.kind == "paragraph"
            and block.sources
            and block.sources[0].page == 2
        ]
        left_column = next(
            i for i, text in enumerate(page_two) if "We demonstrate" in text
        )
        right_column = next(
            i for i, text in enumerate(page_two) if "These approaches" in text
        )
        self.assertLess(left_column, right_column)
        for kind, label, page in (("figure", "Figure 1:", 3), ("table", "Table 1:", 6)):
            block = next(
                block
                for block in article.blocks
                if block.kind == kind and (block.caption or "").startswith(label)
            )
            self.assertEqual(block.sources[0].page, page)
            self.assertEqual(block.caption_sources[0].page, page)
            self.assertIsNotNone(block.sources[0].bbox)

    def test_ocr_and_unavailable_pages(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "scan.pdf"
            with (
                pymupdf.open(os.environ["JAXIV_PUBLIC_PDF"]) as original,
                pymupdf.open() as scan,
            ):
                first = original[0]
                image = first.get_pixmap(matrix=pymupdf.Matrix(1.6, 1.6), alpha=False)
                page = scan.new_page(width=first.rect.width, height=first.rect.height)
                page.insert_image(page.rect, pixmap=image)
                scan.new_page(width=first.rect.width, height=first.rect.height)
                scan.save(path)
            article = extract_blog_document(path)
        self.assertEqual(
            [page.status for page in article.pages], ["ocr", "unavailable"]
        )
        self.assertIn("no_text", article.pages[1].issues)
        self.assertTrue(any("BERT" in (block.text or "") for block in article.blocks))
