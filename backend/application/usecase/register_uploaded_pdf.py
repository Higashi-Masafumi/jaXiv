from pathlib import Path

from application.unit_of_works import UploadedPdfUnitOfWork
from domain.entities import UploadedPdf
from domain.gateways import IUploadedPdfValidator
from domain.repositories import IUploadedPdfStorageRepository
from domain.value_objects import UserId


class RegisterUploadedPdfUseCase:
	"""Register a user's PDF as a private source, independently of any generation.

	The file is stored before the row is committed, so a failed upload never leaves a row
	pointing at a missing file.
	"""

	def __init__(
		self,
		validator: IUploadedPdfValidator,
		storage: IUploadedPdfStorageRepository,
		uploaded_pdf_unit_of_work: UploadedPdfUnitOfWork,
	):
		self._validator = validator
		self._storage = storage
		self._uploaded_pdf_unit_of_work = uploaded_pdf_unit_of_work

	async def execute(
		self, owner_id: UserId, file_name: str, file_path: Path, byte_size: int
	) -> UploadedPdf:
		uploaded_pdf = UploadedPdf.register(
			owner_id=owner_id, file_name=file_name, byte_size=byte_size
		)
		await self._validator.validate(file_path)
		await self._storage.save(uploaded_pdf.object_key, file_path)
		async with self._uploaded_pdf_unit_of_work as uow:
			await uow.uploaded_pdf_repository.add(uploaded_pdf)
		return uploaded_pdf
