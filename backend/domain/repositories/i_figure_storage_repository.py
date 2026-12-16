from abc import ABC, abstractmethod
from pathlib import Path


class IFigureStorageRepository(ABC):
	"""Repository for uploading and managing figure files in external storage."""

	@abstractmethod
	async def upload_figures(self, paper_id: str, source_dir: Path) -> dict[str, str]:
		"""Upload all figure files from source_dir to storage.

		Args:
		    paper_id: Identifier used as a path prefix.
		    source_dir: Path to the directory containing figure files.

		Returns:
		    A dict mapping each figure's filename to its public URL.
		"""
		...
