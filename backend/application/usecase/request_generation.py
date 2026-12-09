from datetime import UTC, datetime

from application.unit_of_works import GenerationJobUnitOfWork
from application.services import GenerationView, GenerationViewService
from domain.entities import AuthUser, GenerationJob
from domain.errors import (
	GenerationKindDisabledError,
	GenerationLimitExceededError,
	UploadedPdfNotFoundError,
)
from domain.gateways import GenerationMessage
from domain.repositories import IUsageRepository
from domain.value_objects import GenerationKind, LanguageCode, PdfPaperId


class RequestGenerationUseCase:
	"""Accept a blog or translation request for an uploaded PDF.

	The job row and its queue message are committed together, so a request is either fully
	accepted or leaves nothing behind.
	"""

	def __init__(
		self,
		generation_job_unit_of_work: GenerationJobUnitOfWork,
		usage_repository: IUsageRepository,
		generation_view_service: GenerationViewService,
		enabled_kinds: frozenset[GenerationKind],
	):
		self._generation_job_unit_of_work = generation_job_unit_of_work
		self._usage_repository = usage_repository
		self._generation_view_service = generation_view_service
		self._enabled_kinds = enabled_kinds

	async def execute(
		self, auth_user: AuthUser, pdf_id: PdfPaperId, kind: GenerationKind, retry_failed: bool
	) -> GenerationView:
		if kind not in self._enabled_kinds:
			raise GenerationKindDisabledError(kind.value)
		async with self._generation_job_unit_of_work as uow:
			uploaded_pdf = await uow.uploaded_pdf_repository.find_by_owner(
				pdf_id=pdf_id, owner_id=auth_user.user_id
			)
			if uploaded_pdf is None:
				raise UploadedPdfNotFoundError(str(pdf_id))
			latest = await uow.generation_job_repository.find_latest_state(
				uploaded_pdf.id, kind, LanguageCode(LanguageCode.JAPANESE)
			)
			# Waiting, running, succeeded, or failed without an explicit retry: answer as is.
			if latest is not None and not GenerationJob.should_request_new(
				latest.job, retry_failed
			):
				(view,) = await self._generation_view_service.to_views([latest])
				return view

			limit = await self._usage_repository.get_blog_monthly_limit(auth_user)
			month_start = datetime.now(UTC).replace(
				day=1, hour=0, minute=0, second=0, microsecond=0
			)
			count = await uow.generation_job_repository.count_requested_since(
				auth_user.user_id, since=month_start
			)
			if limit.is_exceeded(count):
				raise GenerationLimitExceededError(monthly_count=count, limit=limit.value or 0)

			requested = GenerationJob.request(uploaded_pdf.id, kind, auth_user.user_id)
			state = await uow.generation_job_repository.add_unless_active(requested)
			# A concurrent request got there first: share its job, which sent the message.
			if state.job.id != requested.id:
				(view,) = await self._generation_view_service.to_views([state])
				return view

			msg_id = await uow.generation_queue.send(
				GenerationMessage(pdf_id=pdf_id, kind=kind, generation_id=requested.id)
			)
			await uow.generation_job_repository.set_msg_id(requested.id, msg_id)
			return GenerationView(state=state)
