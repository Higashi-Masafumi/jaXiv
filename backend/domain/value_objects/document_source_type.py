from enum import Enum


class DocumentSourceType(str, Enum):
	"""Where a document's source comes from."""

	ARXIV = 'arxiv'
	UPLOAD = 'upload'
