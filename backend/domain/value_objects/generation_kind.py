from enum import Enum


class GenerationKind(str, Enum):
	"""What a generation job produces."""

	BLOG = 'blog'
	TRANSLATION = 'translation'
