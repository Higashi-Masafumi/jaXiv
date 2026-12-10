import uuid
from datetime import datetime

from sqlalchemy import and_, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from domain.entities.generation_job import GenerationJob
from domain.repositories import GenerationState, IGenerationJobRepository
from domain.value_objects import GenerationJobStatus, GenerationKind, LanguageCode, UserId

from ..models import BlogPostModel, GenerationJobModel, TranslatedDocumentModel


class PostgresGenerationJobRepository(IGenerationJobRepository):
	"""Maps generation jobs to ``generation_jobs``, joined with their current outputs."""

	def __init__(self, session: AsyncSession):
		self._session = session

	def _to_job(self, row: GenerationJobModel) -> GenerationJob:
		return GenerationJob.model_validate(
			{
				'id': row.id,
				'document_id': row.document_id,
				'kind': row.kind,
				'language': row.language,
				'requested_by': row.requested_by,
				'status': row.status,
				'progress': row.progress,
				'attempt': row.attempt,
				'msg_id': row.msg_id,
				'error_code': row.error_code,
				'error_message': row.error_message,
				'created_at': row.created_at,
				'started_at': row.started_at,
				'finished_at': row.finished_at,
			}
		)

	async def _latest_states(self, *conditions) -> list[GenerationState]:
		"""Newest job per document and kind, with the output of a succeeded one."""
		succeeded = col(GenerationJobModel.status) == GenerationJobStatus.SUCCEEDED.value
		stmt = (
			select(
				GenerationJobModel,
				col(BlogPostModel.id),
				col(TranslatedDocumentModel.object_key),
				col(TranslatedDocumentModel.untranslated_pages),
			)
			.outerjoin(
				BlogPostModel,
				and_(
					succeeded,
					col(GenerationJobModel.kind) == GenerationKind.BLOG.value,
					col(BlogPostModel.document_id) == col(GenerationJobModel.document_id),
					col(BlogPostModel.language) == col(GenerationJobModel.language),
				),
			)
			.outerjoin(
				TranslatedDocumentModel,
				and_(
					succeeded,
					col(GenerationJobModel.kind) == GenerationKind.TRANSLATION.value,
					col(TranslatedDocumentModel.document_id) == col(GenerationJobModel.document_id),
					col(TranslatedDocumentModel.language) == col(GenerationJobModel.language),
					col(TranslatedDocumentModel.job_id) == col(GenerationJobModel.id),
				),
			)
			.where(*conditions)
			.distinct(col(GenerationJobModel.document_id), col(GenerationJobModel.kind))
			.order_by(
				col(GenerationJobModel.document_id),
				col(GenerationJobModel.kind),
				col(GenerationJobModel.created_at).desc(),
			)
		)
		result = await self._session.execute(stmt)
		return [
			GenerationState(
				job=self._to_job(job),
				blog_post_id=blog_post_id,
				translation_object_key=object_key,
				untranslated_pages=untranslated_pages or [],
			)
			for job, blog_post_id, object_key, untranslated_pages in result.all()
		]

	async def find_latest_state(
		self, document_id: uuid.UUID, kind: GenerationKind, language: LanguageCode
	) -> GenerationState | None:
		states = await self._latest_states(
			col(GenerationJobModel.document_id) == document_id,
			col(GenerationJobModel.kind) == kind.value,
			col(GenerationJobModel.language) == language.root,
		)
		# DISTINCT ON (document_id, kind) leaves at most one row for one document and kind.
		return states[0] if states else None

	async def find_latest_states(self, document_ids: list[uuid.UUID]) -> list[GenerationState]:
		if not document_ids:
			return []
		return await self._latest_states(
			col(GenerationJobModel.document_id).in_(document_ids),
			col(GenerationJobModel.language) == LanguageCode.JAPANESE,
		)

	async def add_unless_active(self, job: GenerationJob) -> GenerationState:
		inserted = await self._session.execute(
			pg_insert(GenerationJobModel)
			.values(
				id=job.id,
				document_id=job.document_id,
				kind=job.kind.value,
				language=job.language.root,
				requested_by=job.requested_by.root,
				status=job.status.value,
				progress=job.progress,
				attempt=job.attempt,
				created_at=job.created_at,
			)
			# uq_generation_jobs_active: one waiting or running job per document, kind, language.
			# A concurrent insert waits for the other transaction, then lands here.
			.on_conflict_do_nothing(
				index_elements=['document_id', 'kind', 'language'],
				index_where=text("status IN ('queued', 'running')"),
			)
			.returning(col(GenerationJobModel.id))
		)
		if inserted.scalar_one_or_none() is not None:
			return GenerationState(job=job)
		# The blocking job may have finished since the conflict, so read its latest state in
		# any status instead of looking for a waiting or running one.
		states = await self._latest_states(
			col(GenerationJobModel.document_id) == job.document_id,
			col(GenerationJobModel.kind) == job.kind.value,
			col(GenerationJobModel.language) == job.language.root,
		)
		# The conflict proves a job exists for this document and kind; DISTINCT ON keeps one.
		return states[0]

	async def set_msg_id(self, job_id: uuid.UUID, msg_id: int) -> None:
		await self._session.execute(
			update(GenerationJobModel)
			.where(col(GenerationJobModel.id) == job_id)
			.values(msg_id=msg_id)
		)

	async def count_requested_since(self, user_id: UserId, since: datetime) -> int:
		result = await self._session.execute(
			select(func.count()).where(
				col(GenerationJobModel.requested_by) == user_id.root,
				col(GenerationJobModel.created_at) >= since,
			)
		)
		return result.scalar_one()

	async def find_by_id(self, job_id: uuid.UUID) -> GenerationJob | None:
		result = await self._session.execute(
			select(GenerationJobModel).where(col(GenerationJobModel.id) == job_id)
		)
		row = result.scalars().one_or_none()
		return self._to_job(row) if row is not None else None

	async def lock(self, job_id: uuid.UUID) -> GenerationJob | None:
		result = await self._session.execute(
			select(GenerationJobModel).where(col(GenerationJobModel.id) == job_id).with_for_update()
		)
		row = result.scalars().one_or_none()
		return self._to_job(row) if row is not None else None

	async def save(self, job: GenerationJob) -> None:
		await self._session.execute(
			update(GenerationJobModel)
			.where(col(GenerationJobModel.id) == job.id)
			.values(
				status=job.status.value,
				progress=job.progress,
				attempt=job.attempt,
				msg_id=job.msg_id,
				error_code=job.error_code,
				error_message=job.error_message,
				started_at=job.started_at,
				finished_at=job.finished_at,
			)
		)
