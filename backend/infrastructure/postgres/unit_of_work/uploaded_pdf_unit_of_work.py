from application.unit_of_works import UploadedPdfUnitOfWork
from domain.repositories import IUploadedPdfRepository
from infrastructure.postgres.repositories import PostgresUploadedPdfRepository

from ._base import SqlAlchemyUnitOfWorkBase


class PostgresUploadedPdfUnitOfWork(SqlAlchemyUnitOfWorkBase, UploadedPdfUnitOfWork):
	@property
	def uploaded_pdf_repository(self) -> IUploadedPdfRepository:
		return PostgresUploadedPdfRepository(session=self._session)
