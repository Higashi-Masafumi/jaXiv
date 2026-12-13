from abc import ABC, abstractmethod
from pathlib import Path

from domain.entities.blog_document import BlogDocument


class IPdfBlogDocumentExtractor(ABC):
	@abstractmethod
	async def extract(self, pdf_path: Path) -> BlogDocument:
		"""Read source-backed blocks in document order."""
