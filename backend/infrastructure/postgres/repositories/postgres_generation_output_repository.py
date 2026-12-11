from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from domain.entities.blog import BlogPost
from domain.entities.generation_job import GenerationJob
from domain.repositories import IGenerationOutputRepository

from ..models import BlogPostModel, TranslatedDocumentModel
from .postgres_blog_post_repository import PostgresBlogPostRepository


class PostgresGenerationOutputRepository(IGenerationOutputRepository):
	"""Upserts the current output per document and language (``blog_posts`` /
	``translated_documents``), pointing it at the job that produced it."""

	def __init__(self, session: AsyncSession):
		self._session = session

	async def save_blog_post(self, job: GenerationJob, post: BlogPost) -> None:
		saved = await PostgresBlogPostRepository(self._session).save(post)
		stmt = pg_insert(BlogPostModel).values(
			id=saved.id,
			document_id=job.document_id,
			language=job.language.root,
			content=post.content,
			job_id=job.id,
		)
		await self._session.execute(
			stmt.on_conflict_do_update(
				constraint='uq_blog_posts_document_language',
				set_={'content': stmt.excluded.content, 'job_id': job.id, 'updated_at': func.now()},
			)
		)

	async def save_translation(self, job: GenerationJob, object_key: str) -> None:
		stmt = pg_insert(TranslatedDocumentModel).values(
			document_id=job.document_id,
			language=job.language.root,
			object_key=object_key,
			job_id=job.id,
		)
		await self._session.execute(
			stmt.on_conflict_do_update(
				index_elements=['document_id', 'language'],
				set_={
					'object_key': stmt.excluded.object_key,
					'job_id': stmt.excluded.job_id,
				},
			)
		)
