import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
from fastapi import APIRouter, HTTPException, UploadFile

from domain.entities.blog_document import BlogDocument

router = APIRouter()


@router.post("/analyze/blog-document", response_model=BlogDocument)
def analyze_blog_document(file: UploadFile) -> BlogDocument:
    from infrastructure.pdf_parse.blog_document_extractor import extract_blog_document

    with TemporaryDirectory() as directory:
        path = Path(directory) / "document.pdf"
        with path.open("wb") as target:
            shutil.copyfileobj(file.file, target)
        try:
            return extract_blog_document(path)
        except (ValueError, pymupdf.FileDataError) as error:
            raise HTTPException(
                status_code=422, detail="A readable PDF is required"
            ) from error
