from abc import abstractmethod

from domain.gateways import IGenerationQueue
from domain.repositories import (
	IGenerationJobRepository,
	IGenerationOutputRepository,
	IUploadedPdfRepository,
)

from ._base import UnitOfWork


class GenerationJobUnitOfWork(UnitOfWork):
	"""生成の受付とワーカーの確定用 UoW。job・成果物・キューの操作を同じトランザクションで確定する。"""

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

	@property
	@abstractmethod
	def generation_output_repository(self) -> IGenerationOutputRepository:
		raise NotImplementedError
