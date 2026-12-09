from application.unit_of_works import GenerationJobUnitOfWork
from domain.gateways import IGenerationQueue
from domain.repositories import (
	IGenerationJobRepository,
	IGenerationOutputRepository,
	IUploadedPdfRepository,
)
from infrastructure.generation import PgmqGenerationQueue
from infrastructure.postgres.repositories import (
	PostgresGenerationJobRepository,
	PostgresGenerationOutputRepository,
	PostgresUploadedPdfRepository,
)

from ._base import SqlAlchemyUnitOfWorkBase


class PostgresGenerationJobUnitOfWork(SqlAlchemyUnitOfWorkBase, GenerationJobUnitOfWork):
	@property
	def uploaded_pdf_repository(self) -> IUploadedPdfRepository:
		return PostgresUploadedPdfRepository(session=self._session)

	@property
	def generation_job_repository(self) -> IGenerationJobRepository:
		return PostgresGenerationJobRepository(session=self._session)

	@property
	def generation_queue(self) -> IGenerationQueue:
		return PgmqGenerationQueue(session=self._session)

	@property
	def generation_output_repository(self) -> IGenerationOutputRepository:
		return PostgresGenerationOutputRepository(session=self._session)
