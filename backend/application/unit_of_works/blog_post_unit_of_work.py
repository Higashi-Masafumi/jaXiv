from abc import abstractmethod

from domain.repositories import IBlogPostRepository, IGenerationJobRepository

from ._base import UnitOfWork


class BlogPostUnitOfWork(UnitOfWork):
	"""ブログ投稿の永続化用 UoW。"""

	@property
	@abstractmethod
	def blog_posts_repository(self) -> IBlogPostRepository:
		raise NotImplementedError

	@property
	@abstractmethod
	def generation_job_repository(self) -> IGenerationJobRepository:
		raise NotImplementedError
