from abc import abstractmethod

from domain.gateways import IGenerationQueue
from domain.repositories import IGenerationJobRepository, IUploadedPdfRepository

from ._base import UnitOfWork


class GenerationJobUnitOfWork(UnitOfWork):
	"""生成依頼の受付用 UoW。job の登録とキュー投入を同じトランザクションで確定する。"""

	@property
	@abstractmethod
	def uploaded_pdf_repository(self) -> IUploadedPdfRepository:
		raise NotImplementedError

	@property
	@abstractmethod
	def generation_job_repository(self) -> IGenerationJobRepository:
		raise NotImplementedError

	@property
	@abstractmethod
	def generation_queue(self) -> IGenerationQueue:
		raise NotImplementedError
