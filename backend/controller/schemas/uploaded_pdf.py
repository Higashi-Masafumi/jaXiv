from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from application.usecase import PaginatedUploadedPdfs, UploadedPdfWithViewUrl
from controller.schemas.generation import GenerationDetailSchema, GenerationStatusSchema
from domain.entities import UploadedPdf
from domain.value_objects import GenerationKind, PdfPaperId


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


class UploadedPdfListItemSchema(UploadedPdfResponseSchema):
	generations: list[GenerationStatusSchema]


class UploadedPdfDetailResponseSchema(UploadedPdfResponseSchema):
	view_url: str
	generations: list[GenerationDetailSchema]
	enabled_generation_kinds: list[GenerationKind]

	@classmethod
	def from_result(
		cls, result: UploadedPdfWithViewUrl, enabled_kinds: frozenset[GenerationKind]
	) -> UploadedPdfDetailResponseSchema:
		return cls(
			**UploadedPdfResponseSchema.from_entity(result.uploaded_pdf).model_dump(),
			view_url=result.view_url,
			generations=GenerationDetailSchema.for_each_kind_views(result.generations),
			enabled_generation_kinds=[kind for kind in GenerationKind if kind in enabled_kinds],
		)


class PaginatedUploadedPdfResponseSchema(BaseModel):
	items: list[UploadedPdfListItemSchema]
	total: int
	page: int
	page_size: int
	total_pages: int

	@classmethod
	def from_result(cls, result: PaginatedUploadedPdfs) -> PaginatedUploadedPdfResponseSchema:
		return cls(
			items=[
				UploadedPdfListItemSchema(
					**UploadedPdfResponseSchema.from_entity(item).model_dump(),
					generations=GenerationStatusSchema.for_each_kind(
						[
							state
							for state in result.generation_states
							if state.job.document_id == item.id
						]
					),
				)
				for item in result.items
			],
			total=result.total,
			page=result.page,
			page_size=result.page_size,
			total_pages=result.total_pages,
		)
