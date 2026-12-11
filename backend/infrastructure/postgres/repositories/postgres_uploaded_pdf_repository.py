import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from domain.entities.uploaded_pdf import UploadedPdf
from domain.repositories import IUploadedPdfRepository
from domain.value_objects import DocumentSourceType, PdfPaperId, UserId

from ..models import DocumentModel


class PostgresUploadedPdfRepository(IUploadedPdfRepository):
	"""Maps ``UploadedPdf`` to the ``documents`` rows whose source is an upload."""

	def __init__(self, session: AsyncSession):
		self._session = session

	def _to_entity(self, row: DocumentModel) -> UploadedPdf:
		# Upload rows always carry owner and file columns (ck_documents_upload_shape), so
		# validating the nullable columns into the entity's required fields cannot fail.
		return UploadedPdf.model_validate(
			{
				'id': row.id,
				'pdf_id': row.public_id,
				'owner_id': row.owner_id,
				'file_name': row.file_name,
				'object_key': row.object_key,
				'byte_size': row.byte_size,
				'visibility': row.visibility,
				'created_at': row.created_at,
				'updated_at': row.updated_at,
			}
		)

	def _owned_by(self, owner_id: UserId):
		return select(DocumentModel).where(
			col(DocumentModel.source_type) == DocumentSourceType.UPLOAD.value,
			col(DocumentModel.owner_id) == owner_id.root,
		)

	async def add(self, uploaded_pdf: UploadedPdf) -> None:
		self._session.add(
			DocumentModel(
				id=uploaded_pdf.id,
				public_id=str(uploaded_pdf.pdf_id),
				source_type=DocumentSourceType.UPLOAD.value,
				owner_id=uploaded_pdf.owner_id.root,
				visibility=uploaded_pdf.visibility.value,
				object_key=uploaded_pdf.object_key,
				file_name=uploaded_pdf.file_name,
				byte_size=uploaded_pdf.byte_size,
				created_at=uploaded_pdf.created_at,
				updated_at=uploaded_pdf.updated_at,
			)
		)
		await self._session.flush()

	async def find_by_id(self, document_id: uuid.UUID) -> UploadedPdf | None:
		stmt = select(DocumentModel).where(
			col(DocumentModel.id) == document_id,
			col(DocumentModel.source_type) == DocumentSourceType.UPLOAD.value,
		)
		result = await self._session.execute(stmt)
		row = result.scalars().one_or_none()
		return self._to_entity(row) if row is not None else None

	async def find_by_public_id(self, pdf_id: str) -> UploadedPdf | None:
		result = await self._session.execute(
			select(DocumentModel).where(
				col(DocumentModel.public_id) == pdf_id,
				col(DocumentModel.source_type) == DocumentSourceType.UPLOAD.value,
			)
		)
		row = result.scalars().one_or_none()
		return self._to_entity(row) if row is not None else None

	async def find_by_owner(self, pdf_id: PdfPaperId, owner_id: UserId) -> UploadedPdf | None:
		stmt = self._owned_by(owner_id).where(col(DocumentModel.public_id) == str(pdf_id))
		result = await self._session.execute(stmt)
		# public_id is unique, so there is at most one row.
		row = result.scalars().one_or_none()
		return self._to_entity(row) if row is not None else None

	async def find_all_by_owner(
		self, owner_id: UserId, page: int, page_size: int
	) -> list[UploadedPdf]:
		stmt = (
			self._owned_by(owner_id)
			.order_by(col(DocumentModel.created_at).desc())
			.offset((page - 1) * page_size)
			.limit(page_size)
		)
		result = await self._session.execute(stmt)
		return [self._to_entity(row) for row in result.scalars().all()]

	async def count_all_by_owner(self, owner_id: UserId) -> int:
		stmt = select(func.count()).select_from(self._owned_by(owner_id).subquery())
		result = await self._session.execute(stmt)
		return result.scalar_one()
