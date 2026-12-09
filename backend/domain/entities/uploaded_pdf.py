import uuid
from datetime import UTC, datetime, timedelta
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, field_validator

from domain.errors import PdfTooLargeError
from domain.value_objects.document_visibility import DocumentVisibility
from domain.value_objects.pdf_paper_id import PdfPaperId
from domain.value_objects.user_id import UserId


class UploadedPdf(BaseModel):
	"""A source PDF a user uploaded, shared by every generation kind.

	Only its owner may view it. The file itself lives in private object storage under
	``object_key``; viewers get a short-lived signed URL instead of a public one.
	"""

	MAX_BYTES: ClassVar[int] = 20 * 1024 * 1024
	VIEW_URL_TTL: ClassVar[timedelta] = timedelta(minutes=10)
	# Display name when the client sends none.
	DEFAULT_FILE_NAME: ClassVar[str] = 'upload.pdf'

	model_config = ConfigDict(frozen=True)

	id: uuid.UUID
	pdf_id: PdfPaperId
	owner_id: UserId
	file_name: str
	object_key: str
	byte_size: int
	visibility: DocumentVisibility = DocumentVisibility.PRIVATE
	created_at: datetime
	updated_at: datetime

	@field_validator('byte_size')
	@classmethod
	def validate_byte_size(cls, v: int) -> int:
		if v > cls.MAX_BYTES:
			raise PdfTooLargeError(f'PDF must be at most {cls.MAX_BYTES} bytes, got {v}')
		return v

	@classmethod
	def register(cls, owner_id: UserId, file_name: str, byte_size: int) -> 'UploadedPdf':
		"""Issue the IDs and private storage key for a newly uploaded PDF."""
		pdf_id = PdfPaperId.generate()
		now = datetime.now(UTC)
		return cls(
			id=uuid.uuid4(),
			pdf_id=pdf_id,
			owner_id=owner_id,
			file_name=file_name,
			object_key=f'uploads/{owner_id}/{pdf_id}.pdf',
			byte_size=byte_size,
			created_at=now,
			updated_at=now,
		)
