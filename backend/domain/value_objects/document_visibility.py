from enum import Enum


class DocumentVisibility(str, Enum):
	"""Who may view a document and its outputs. arXiv documents are always public."""

	PRIVATE = 'private'
	LINK = 'link'
	PUBLIC = 'public'
