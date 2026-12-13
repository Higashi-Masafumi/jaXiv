from abc import ABC, abstractmethod
from datetime import timedelta
from pathlib import Path


class IUploadedPdfStorageRepository(ABC):
	"""Private object storage for uploaded source PDFs."""

	@abstractmethod
	async def save(self, object_key: str, file_path: Path) -> None:
		"""Upload the file at ``file_path`` under ``object_key``."""
		...

	@abstractmethod
	async def download(self, object_key: str, file_path: Path) -> None:
		"""Download a private file directly to the worker."""
		...

	@abstractmethod
	async def create_signed_url(
		self, object_key: str, expires_in: timedelta, *, attachment: bool = False
	) -> str:
		"""Return a URL that opens the object until ``expires_in`` has passed."""
		...
