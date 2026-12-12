import uuid
from datetime import UTC, datetime
from logging import getLogger

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from domain.value_objects.arxiv_paper_id import ArxivPaperId
from domain.entities.blog import BlogPost
from domain.repositories import IBlogPostRepository
from domain.repositories.i_blog_post_repository import AccessiblePaper
from domain.value_objects.blog_source_type import BlogSourceType
from domain.value_objects.user_id import UserId

from ..models import BlogPostContentModel, DocumentModel


class PostgresBlogPostRepository(IBlogPostRepository):
	"""Repository implementation for blog posts using PostgreSQL via SQLAlchemy AsyncSession."""

	def __init__(self, session: AsyncSession):
		self._session = session
		self._logger = getLogger(__name__)

	def _to_entity(self, row: BlogPostContentModel) -> BlogPost:
		return BlogPost(
			id=row.id,
			paper_id=row.paper_id,
			title=row.title or '',
			summary=row.summary or '',
			authors=row.authors or [],
			source_url=row.source_url,
			content=row.content,
			source_type=BlogSourceType(row.source_type),
			user_id=UserId(row.user_id) if row.user_id is not None else None,
			created_at=row.created_at,
			updated_at=row.updated_at,
		)

	def _keyword_condition(self, keyword: str | None) -> ColumnElement[bool] | None:
		"""Build a case-insensitive partial-match filter over title/summary/authors."""
		if keyword is None or not keyword.strip():
			return None
		# Escape LIKE metacharacters so the keyword is matched literally; otherwise
		# inputs like '%' or '_' would behave as wildcards. Escape the backslash
		# first to avoid double-escaping.
		escaped = keyword.strip().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
		pattern = f'%{escaped}%'
		return or_(
			col(BlogPostContentModel.title).ilike(pattern, escape='\\'),
			col(BlogPostContentModel.summary).ilike(pattern, escape='\\'),
			func.array_to_string(col(BlogPostContentModel.authors), ' ').ilike(
				pattern, escape='\\'
			),
		)

	async def find_all(
		self, page: int, page_size: int, keyword: str | None = None
	) -> list[BlogPost]:
		"""Return arXiv blog posts only (public), optionally filtered by keyword."""
		offset = (page - 1) * page_size
		statement = (
			select(BlogPostContentModel)
			.where(col(BlogPostContentModel.source_type) == 'arxiv')
			.order_by(col(BlogPostContentModel.created_at).desc())
			.offset(offset)
			.limit(page_size)
		)
		condition = self._keyword_condition(keyword)
		if condition is not None:
			statement = statement.where(condition)
		result = await self._session.execute(statement)
		rows = result.scalars().all()
		return [self._to_entity(row) for row in rows]

	async def count_all(self, keyword: str | None = None) -> int:
		"""Return the total number of arXiv blog posts, optionally filtered by keyword."""
		statement = (
			select(func.count())
			.select_from(BlogPostContentModel)
			.where(col(BlogPostContentModel.source_type) == 'arxiv')
		)
		condition = self._keyword_condition(keyword)
		if condition is not None:
			statement = statement.where(condition)
		result = await self._session.execute(statement)
		return result.scalar_one()

	def _unlinked_pdf_blog_condition(self, user_id: UserId) -> ColumnElement[bool]:
		registered_original = select(col(DocumentModel.id)).where(
			col(DocumentModel.public_id) == col(BlogPostContentModel.paper_id),
			col(DocumentModel.owner_id) == user_id.root,
			col(DocumentModel.source_type) == 'upload',
		)
		return (
			(col(BlogPostContentModel.user_id) == user_id.root)
			& (col(BlogPostContentModel.source_type) == 'pdf')
			& ~registered_original.exists()
		)

	async def find_all_by_user(self, user_id: UserId, page: int, page_size: int) -> list[BlogPost]:
		"""Return a user's PDF blog posts without a registered original."""
		offset = (page - 1) * page_size
		statement = (
			select(BlogPostContentModel)
			.where(self._unlinked_pdf_blog_condition(user_id))
			.order_by(col(BlogPostContentModel.created_at).desc())
			.offset(offset)
			.limit(page_size)
		)
		result = await self._session.execute(statement)
		rows = result.scalars().all()
		return [self._to_entity(row) for row in rows]

	async def count_all_by_user(self, user_id: UserId) -> int:
		"""Count PDF blog posts without a registered original."""
		statement = (
			select(func.count())
			.select_from(BlogPostContentModel)
			.where(self._unlinked_pdf_blog_condition(user_id))
		)
		result = await self._session.execute(statement)
		return result.scalar_one()

	async def count_generated_by_user(self, user_id: UserId, since: datetime | None = None) -> int:
		statement = (
			select(func.count())
			.select_from(BlogPostContentModel)
			.where(col(BlogPostContentModel.user_id) == user_id.root)
		)
		if since is not None:
			statement = statement.where(col(BlogPostContentModel.created_at) >= since)
		result = await self._session.execute(statement)
		return result.scalar_one()

	async def find_accessible_papers_by_paper_ids(
		self, paper_ids: list[str], user_id: UserId
	) -> dict[str, AccessiblePaper]:
		"""Return paper_id -> accessible paper info for papers the given user may access.

		Accessible papers are public arXiv posts or PDF posts owned by ``user_id``.
		Other users' private PDF posts and unknown paper IDs are omitted.
		"""
		if not paper_ids:
			return {}
		statement = select(
			col(BlogPostContentModel.paper_id),
			col(BlogPostContentModel.title),
			col(BlogPostContentModel.source_type),
		).where(
			col(BlogPostContentModel.paper_id).in_(paper_ids),
			or_(
				col(BlogPostContentModel.source_type) == 'arxiv',
				col(BlogPostContentModel.user_id) == user_id.root,
			),
		)
		result = await self._session.execute(statement)
		return {
			paper_id: AccessiblePaper(title=title or '', source_type=BlogSourceType(source_type))
			for paper_id, title, source_type in result.all()
		}

	async def find_by_paper_id(self, paper_id: str) -> BlogPost | None:
		statement = select(BlogPostContentModel).where(
			col(BlogPostContentModel.paper_id) == paper_id
		)
		result = await self._session.execute(statement)
		row = result.scalars().first()
		if row is None:
			return None
		return self._to_entity(row)

	async def find_matching_arxiv(
		self, keywords: list[str], exclude_ids: set[uuid.UUID], limit: int
	) -> list[BlogPost]:
		"""Return public arXiv posts matching any keyword, excluding given ids."""
		conditions = [
			condition
			for keyword in keywords
			if (condition := self._keyword_condition(keyword)) is not None
		]
		if not conditions:
			return []
		statement = (
			select(BlogPostContentModel)
			.where(col(BlogPostContentModel.source_type) == 'arxiv')
			.where(or_(*conditions))
			.order_by(col(BlogPostContentModel.created_at).desc())
			.limit(limit)
		)
		if exclude_ids:
			statement = statement.where(col(BlogPostContentModel.id).notin_(exclude_ids))
		result = await self._session.execute(statement)
		rows = result.scalars().all()
		return [self._to_entity(row) for row in rows]

	async def lock_arxiv_generation(self, paper_id: ArxivPaperId) -> None:
		await self._session.execute(
			select(func.pg_advisory_xact_lock(func.hashtextextended(paper_id.root, 1)))
		)

	async def save(self, blog_post: BlogPost) -> BlogPost:
		statement = select(BlogPostContentModel).where(
			col(BlogPostContentModel.paper_id) == blog_post.paper_id
		)
		result = await self._session.execute(statement)
		existing = result.scalars().first()
		now = datetime.now(UTC)
		if existing is not None:
			existing.title = blog_post.title
			existing.summary = blog_post.summary
			existing.authors = blog_post.authors
			existing.source_url = blog_post.source_url
			existing.content = blog_post.content
			existing.source_type = blog_post.source_type.root
			existing.user_id = blog_post.user_id.root if blog_post.user_id is not None else None
			existing.updated_at = now
			await self._session.flush()
			return self._to_entity(existing)
		model = BlogPostContentModel(
			paper_id=blog_post.paper_id,
			title=blog_post.title,
			summary=blog_post.summary,
			authors=blog_post.authors,
			source_url=blog_post.source_url,
			content=blog_post.content,
			source_type=blog_post.source_type.root,
			user_id=blog_post.user_id.root if blog_post.user_id is not None else None,
			created_at=blog_post.created_at,
			updated_at=now,
		)
		self._session.add(model)
		await self._session.flush()
		return self._to_entity(model)
