from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from application.usecase import PaginatedUploadedPdfs, UploadedPdfWithViewUrl
from domain.entities import UploadedPdf
from domain.value_objects import PdfPaperId


class UploadedPdfPathParams(BaseModel):
	"""Path parameters naming one uploaded PDF; a malformed ID is rejected as bad input."""

	pdf_id: PdfPaperId


class UploadedPdfResponseSchema(BaseModel):
	pdf_id: str
	file_name: str
	byte_size: int
	created_at: datetime

	@classmethod
	def from_entity(cls, uploaded_pdf: UploadedPdf) -> UploadedPdfResponseSchema:
		return cls(
			pdf_id=str(uploaded_pdf.pdf_id),
			file_name=uploaded_pdf.file_name,
			byte_size=uploaded_pdf.byte_size,
			created_at=uploaded_pdf.created_at,
		)


class UploadedPdfDetailResponseSchema(UploadedPdfResponseSchema):
	view_url: str

	@classmethod
	def from_result(cls, result: UploadedPdfWithViewUrl) -> UploadedPdfDetailResponseSchema:
		return cls(
			**UploadedPdfResponseSchema.from_entity(result.uploaded_pdf).model_dump(),
			view_url=result.view_url,
		)


class PaginatedUploadedPdfResponseSchema(BaseModel):
	items: list[UploadedPdfResponseSchema]
	total: int
	page: int
	page_size: int
	total_pages: int

	@classmethod
	def from_result(cls, result: PaginatedUploadedPdfs) -> PaginatedUploadedPdfResponseSchema:
		return cls(
			items=[UploadedPdfResponseSchema.from_entity(item) for item in result.items],
			total=result.total,
			page=result.page,
			page_size=result.page_size,
			total_pages=result.total_pages,
		)
