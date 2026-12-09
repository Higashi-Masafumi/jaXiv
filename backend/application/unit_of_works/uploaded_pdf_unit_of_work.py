from abc import abstractmethod

from domain.repositories import IUploadedPdfRepository

from ._base import UnitOfWork


class UploadedPdfUnitOfWork(UnitOfWork):
	"""アップロード原本の永続化用 UoW。抜けるときにコミットする。"""

	@property
	@abstractmethod
	def uploaded_pdf_repository(self) -> IUploadedPdfRepository:
		raise NotImplementedError
