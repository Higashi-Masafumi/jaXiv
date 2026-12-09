from abc import ABC, abstractmethod
from pathlib import Path


class IUploadedPdfValidator(ABC):
	"""Gateway that checks an uploaded file is a PDF anyone can open."""

	@abstractmethod
	async def validate(self, file_path: Path) -> None:
		"""Raise ``NotAPdfError``, ``CorruptedPdfError`` or ``EncryptedPdfError`` if unusable.

		Scanned PDFs made only of images are valid.
		"""
		...
