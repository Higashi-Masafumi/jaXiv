from pathlib import Path

import httpx
from pydantic import ValidationError

from domain.entities.blog_document import BlogDocument
from domain.errors.domain_error import PdfProcessingError
from domain.gateways.i_pdf_blog_document_extractor import IPdfBlogDocumentExtractor
from infrastructure.pdf.config import get_pdf_config
from infrastructure.pdf.streaming import pdf_upload_file
from libs import AsyncClient


class HttpPdfBlogDocumentExtractor(IPdfBlogDocumentExtractor):
	def __init__(self) -> None:
		self._client = AsyncClient(base_url=get_pdf_config().layout_analysis_url, timeout=300.0)

	async def extract(self, pdf_path: Path) -> BlogDocument:
		try:
			with pdf_upload_file(pdf_path) as files:
				response = await self._client.post('/analyze/blog-document', files=files)
			response.raise_for_status()
			return BlogDocument.model_validate_json(response.content)
		except (httpx.HTTPError, ValidationError) as error:
			raise PdfProcessingError('Could not extract the PDF blog document') from error
