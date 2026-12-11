import uuid
from abc import ABC, abstractmethod

from domain.entities.uploaded_pdf import UploadedPdf
from domain.value_objects.pdf_paper_id import PdfPaperId
from domain.value_objects.user_id import UserId


class IUploadedPdfRepository(ABC):
	"""Repository for uploaded source PDFs."""

	@abstractmethod
	async def add(self, uploaded_pdf: UploadedPdf) -> None: ...

	@abstractmethod
	async def find_by_id(self, document_id: uuid.UUID) -> UploadedPdf | None:
		"""Find by document ID, for server-side work that already knows the owner."""
		...

	@abstractmethod
	async def find_by_public_id(self, pdf_id: str) -> UploadedPdf | None: ...

	@abstractmethod
	async def find_by_owner(self, pdf_id: PdfPaperId, owner_id: UserId) -> UploadedPdf | None:
		"""Return the PDF only when ``owner_id`` owns it."""
		...

	@abstractmethod
	async def find_all_by_owner(
		self, owner_id: UserId, page: int, page_size: int
	) -> list[UploadedPdf]:
		"""Return the owner's PDFs, newest first."""
		...

	@abstractmethod
	async def count_all_by_owner(self, owner_id: UserId) -> int: ...
