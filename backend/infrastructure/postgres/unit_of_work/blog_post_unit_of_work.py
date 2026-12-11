from application.unit_of_works import BlogPostUnitOfWork
from domain.repositories import IBlogPostRepository, IGenerationJobRepository
from infrastructure.postgres.repositories import (
	PostgresBlogPostRepository,
	PostgresGenerationJobRepository,
)

from ._base import SqlAlchemyUnitOfWorkBase


class PostgresBlogPostUnitOfWork(SqlAlchemyUnitOfWorkBase, BlogPostUnitOfWork):
	@property
	def blog_posts_repository(self) -> IBlogPostRepository:
		return PostgresBlogPostRepository(session=self._session)

	@property
	def generation_job_repository(self) -> IGenerationJobRepository:
		return PostgresGenerationJobRepository(session=self._session)
