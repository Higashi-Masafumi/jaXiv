from domain.entities.blog import BlogPost
from domain.value_objects.blog_reader import BlogReader
from domain.value_objects.user_id import UserId


class BlogReadPolicy:
	"""Public articles are open to everyone. PDF articles require their owner."""

	@staticmethod
	def can_read_article(article: BlogPost, reader: BlogReader) -> bool:
		if not article.source_type.is_pdf:
			return True
		return isinstance(reader, UserId) and article.user_id == reader

	@staticmethod
	def is_owner(reader: BlogReader, owner_id: UserId) -> bool:
		return reader == owner_id
