import asyncio
from pathlib import Path
from typing import ClassVar

import fitz

from domain.errors import CorruptedPdfError, EncryptedPdfError, NotAPdfError
from domain.gateways import IUploadedPdfValidator


class PyMuPdfUploadedPdfValidator(IUploadedPdfValidator):
	"""Open the PDF with PyMuPDF and load every page to prove it is readable."""

	PDF_SIGNATURE: ClassVar[bytes] = b'%PDF-'
	# The PDF spec lets readers find the signature within the first 1024 bytes.
	SIGNATURE_SEARCH_BYTES: ClassVar[int] = 1024

	async def validate(self, file_path: Path) -> None:
		await asyncio.to_thread(self._validate, file_path)

	def _validate(self, file_path: Path) -> None:
		with file_path.open('rb') as f:
			if self.PDF_SIGNATURE not in f.read(self.SIGNATURE_SEARCH_BYTES):
				raise NotAPdfError()
		try:
			doc = fitz.open(file_path, filetype='pdf')
		except RuntimeError as e:
			raise CorruptedPdfError() from e
		with doc:
			if doc.needs_pass:
				raise EncryptedPdfError()
			if doc.page_count == 0:
				raise CorruptedPdfError()
			try:
				for page in doc:
					page.get_text()
			except RuntimeError as e:
				raise CorruptedPdfError() from e
