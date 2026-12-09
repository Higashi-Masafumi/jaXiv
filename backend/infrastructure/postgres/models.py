import uuid
from datetime import datetime

from sqlalchemy import (
	BigInteger,
	Boolean,
	CheckConstraint,
	DateTime,
	ForeignKey,
	Index,
	Integer,
	SmallInteger,
	Text,
	UniqueConstraint,
	func,
	text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import ARRAY, Column, Field, SQLModel, String


class ArxivPaperMetadataWithTranslatedUrlModel(SQLModel, table=True):
	id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
	paper_id: str = Field(index=True, unique=True)
	title: str = Field(description='The title of the paper')
	summary: str = Field(description='The summary of the paper')
	published_date: datetime = Field(
		sa_column=Column(DateTime(timezone=True)),
		description='The date the paper was published',
	)
	authors: list[str] = Field(
		sa_column=Column(ARRAY(String)),
		description='The authors of the paper',
	)
	source_url: str = Field(description='The URL of the paper')
	translated_file_storage_path: str = Field(
		description='The path of the translated file in the storage'
	)
	translated_url: str = Field(description='The URL of the translated paper')


class BlogPostContentModel(SQLModel, table=True):
	id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
	paper_id: str = Field(index=True, unique=True, description='The paper ID')
	title: str = Field(
		sa_column=Column(Text, nullable=False, server_default=''), description='Title of the paper'
	)
	summary: str = Field(
		sa_column=Column(Text, nullable=False, server_default=''), description='Abstract or summary'
	)
	authors: list[str] = Field(
		sa_column=Column(ARRAY(String), nullable=False, server_default='{}'),
		description='Author names',
	)
	source_url: str | None = Field(
		sa_column=Column(Text, nullable=True),
		default=None,
		description='URL of the original paper',
	)
	content: str = Field(sa_column=Column(Text), description='Blog post content in Markdown')
	source_type: str = Field(
		sa_column=Column(String(10), nullable=False, server_default='arxiv'),
		default='arxiv',
		description="Source type: 'arxiv' or 'pdf'",
	)
	user_id: uuid.UUID | None = Field(
		sa_column=Column(PG_UUID(as_uuid=True), nullable=True),
		default=None,
		description='Supabase user ID (anon or real)',
	)
	created_at: datetime = Field(
		sa_column=Column(DateTime(timezone=True)),
		description='The creation time',
	)
	updated_at: datetime = Field(
		sa_column=Column(DateTime(timezone=True)),
		description='The last update time',
	)


class ChatThreadModel(SQLModel, table=True):
	__tablename__ = 'chat_thread'  # type: ignore[assignment]

	id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
	paper_id: str = Field(index=True, description='The paper ID this thread belongs to')
	user_id: uuid.UUID = Field(
		sa_column=Column(PG_UUID(as_uuid=True), nullable=False, index=True),
		description='Supabase user ID (login required)',
	)
	messages: list = Field(
		sa_column=Column(JSONB, nullable=False, server_default='[]'),
		description='JSON array of chat messages',
	)
	created_at: datetime = Field(sa_column=Column(DateTime(timezone=True)))
	updated_at: datetime = Field(sa_column=Column(DateTime(timezone=True)))


class UserSubscriptionModel(SQLModel, table=True):
	__tablename__ = 'user_subscription'  # type: ignore[assignment]

	user_id: uuid.UUID = Field(
		sa_column=Column(PG_UUID(as_uuid=True), primary_key=True),
		description='Supabase auth.users.id',
	)
	plan: str = Field(
		sa_column=Column(String(16), nullable=False, server_default='free'),
		default='free',
		description="Subscription plan: 'free' or 'paid'",
	)
	stripe_customer_id: str | None = Field(
		sa_column=Column(Text, nullable=True),
		default=None,
		description='Stripe customer ID',
	)
	stripe_subscription_id: str | None = Field(
		sa_column=Column(Text, nullable=True),
		default=None,
		description='Stripe subscription ID',
	)
	current_period_end: datetime | None = Field(
		sa_column=Column(DateTime(timezone=True), nullable=True),
		default=None,
		description='End of current Stripe billing period (UTC)',
	)
	cancel_at_period_end: bool = Field(
		sa_column=Column(Boolean, nullable=False, server_default='false'),
		default=False,
		description='Whether subscription is set to cancel at period end',
	)
	created_at: datetime = Field(sa_column=Column(DateTime(timezone=True)))
	updated_at: datetime = Field(sa_column=Column(DateTime(timezone=True)))


class UserTopicSubscriptionModel(SQLModel, table=True):
	__tablename__ = 'user_topic_subscription'  # type: ignore[assignment]

	id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
	user_id: uuid.UUID = Field(
		sa_column=Column(PG_UUID(as_uuid=True), nullable=False, unique=True, index=True),
		description='Supabase auth.users.id',
	)
	keywords: list[str] = Field(
		sa_column=Column(ARRAY(String), nullable=False, server_default='{}'),
		description='Keywords to match papers against',
	)
	is_active: bool = Field(
		sa_column=Column(Boolean, nullable=False, server_default='true'),
		default=True,
		description='Whether the weekly digest is enabled',
	)
	created_at: datetime = Field(sa_column=Column(DateTime(timezone=True)))
	updated_at: datetime = Field(sa_column=Column(DateTime(timezone=True)))


class DigestDeliveryLogModel(SQLModel, table=True):
	__tablename__ = 'digest_delivery_log'  # type: ignore[assignment]
	__table_args__ = (
		UniqueConstraint('user_id', 'blog_post_id', name='uq_digest_delivery_user_blog'),
	)

	id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
	user_id: uuid.UUID = Field(
		sa_column=Column(PG_UUID(as_uuid=True), nullable=False, index=True),
		description='Supabase auth.users.id',
	)
	blog_post_id: uuid.UUID = Field(
		sa_column=Column(PG_UUID(as_uuid=True), nullable=False),
		description='blogpostcontentmodel.id that was delivered',
	)
	sent_at: datetime = Field(sa_column=Column(DateTime(timezone=True)))


class DocumentModel(SQLModel, table=True):
	"""Source of a paper: an arXiv paper shared by every user, or a PDF uploaded by its owner.

	Server-only table: clients reach it through the backend API, never through the Data API.
	"""

	__tablename__ = 'documents'  # type: ignore[assignment]
	__table_args__ = (
		CheckConstraint("source_type IN ('arxiv', 'upload')", name='ck_documents_source_type'),
		CheckConstraint(
			"visibility IN ('private', 'link', 'public')", name='ck_documents_visibility'
		),
		CheckConstraint(
			"source_type <> 'arxiv' OR ("
			"public_id ~ '^[0-9]{4}\\.[0-9]{4,5}(v[0-9]+)?$'"
			' AND owner_id IS NULL AND object_key IS NULL AND file_name IS NULL'
			" AND byte_size IS NULL AND visibility = 'public')",
			name='ck_documents_arxiv_shape',
		),
		CheckConstraint(
			"source_type <> 'upload' OR ("
			"public_id ~ '^pdf-[0-9a-f]{32}$'"
			' AND owner_id IS NOT NULL AND object_key IS NOT NULL AND file_name IS NOT NULL'
			' AND byte_size > 0)',
			name='ck_documents_upload_shape',
		),
		Index('ix_documents_owner_id_created_at', 'owner_id', text('created_at DESC')),
	)

	id: uuid.UUID = Field(sa_column=Column(PG_UUID(as_uuid=True), primary_key=True))
	public_id: str = Field(
		sa_column=Column(Text, nullable=False, unique=True),
		description='BlogPaperId: arXiv ID or pdf-<uuid7 hex>',
	)
	source_type: str = Field(
		sa_column=Column(Text, nullable=False), description="'arxiv' or 'upload'"
	)
	owner_id: uuid.UUID | None = Field(
		sa_column=Column(PG_UUID(as_uuid=True), nullable=True, index=True),
		default=None,
		description='Owner of an upload (Supabase auth.users.id); NULL for arXiv',
	)
	visibility: str = Field(
		sa_column=Column(Text, nullable=False, server_default='private'),
		default='private',
		description="'private', 'link' or 'public' (arXiv is always public)",
	)
	title: str = Field(sa_column=Column(Text, nullable=False, server_default=''), default='')
	authors: list[str] = Field(
		sa_column=Column(ARRAY(Text), nullable=False, server_default='{}'), default_factory=list
	)
	summary: str = Field(sa_column=Column(Text, nullable=False, server_default=''), default='')
	published_at: datetime | None = Field(
		sa_column=Column(DateTime(timezone=True), nullable=True), default=None
	)
	object_key: str | None = Field(
		sa_column=Column(Text, nullable=True, unique=True),
		default=None,
		description='Key of the uploaded source PDF in the private object storage',
	)
	file_name: str | None = Field(
		sa_column=Column(Text, nullable=True),
		default=None,
		description='Display file name of the upload',
	)
	byte_size: int | None = Field(
		sa_column=Column(BigInteger, nullable=True),
		default=None,
		description='Size of the uploaded source PDF in bytes',
	)
	created_at: datetime = Field(
		sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now())
	)
	updated_at: datetime = Field(
		sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now())
	)


class GenerationJobModel(SQLModel, table=True):
	"""One request to generate a blog post or a translation; every request keeps its row.

	``attempt`` and ``msg_id`` identify the worker attempt and PGMQ message that currently own
	the job, so updates from stale attempts can be rejected. Server-only table.
	"""

	__tablename__ = 'generation_jobs'  # type: ignore[assignment]
	__table_args__ = (
		CheckConstraint("kind IN ('blog', 'translation')", name='ck_generation_jobs_kind'),
		CheckConstraint(
			"status IN ('queued', 'running', 'succeeded', 'failed')",
			name='ck_generation_jobs_status',
		),
		CheckConstraint("language <> ''", name='ck_generation_jobs_language_not_empty'),
		CheckConstraint('progress BETWEEN 0 AND 100', name='ck_generation_jobs_progress_range'),
		CheckConstraint('attempt >= 0', name='ck_generation_jobs_attempt_non_negative'),
		CheckConstraint(
			"(status = 'queued' AND started_at IS NULL AND finished_at IS NULL)"
			" OR (status = 'running' AND started_at IS NOT NULL AND finished_at IS NULL)"
			" OR (status IN ('succeeded', 'failed')"
			' AND started_at IS NOT NULL AND finished_at IS NOT NULL)',
			name='ck_generation_jobs_status_timestamps',
		),
		CheckConstraint(
			"status <> 'failed' OR error_message IS NOT NULL",
			name='ck_generation_jobs_failed_has_error',
		),
		# Only one queued/running job per document, kind and language; finished jobs pile up.
		Index(
			'uq_generation_jobs_active',
			'document_id',
			'kind',
			'language',
			unique=True,
			postgresql_where=text("status IN ('queued', 'running')"),
		),
		Index('ix_generation_jobs_requested_by_created_at', 'requested_by', 'created_at'),
		Index('ix_generation_jobs_document_id_created_at', 'document_id', text('created_at DESC')),
	)

	id: uuid.UUID = Field(sa_column=Column(PG_UUID(as_uuid=True), primary_key=True))
	document_id: uuid.UUID = Field(
		sa_column=Column(
			PG_UUID(as_uuid=True),
			ForeignKey('documents.id', ondelete='CASCADE'),
			nullable=False,
		)
	)
	kind: str = Field(sa_column=Column(Text, nullable=False), description="'blog' or 'translation'")
	language: str = Field(sa_column=Column(Text, nullable=False, server_default='ja'), default='ja')
	requested_by: uuid.UUID = Field(
		sa_column=Column(PG_UUID(as_uuid=True), nullable=False),
		description='Requesting user (Supabase auth.users.id); basis of usage counting',
	)
	status: str = Field(
		sa_column=Column(Text, nullable=False, server_default='queued'),
		default='queued',
		description="'queued', 'running', 'succeeded' or 'failed'",
	)
	progress: int = Field(
		sa_column=Column(SmallInteger, nullable=False, server_default='0'),
		default=0,
		description='Progress percentage (0-100)',
	)
	attempt: int = Field(
		sa_column=Column(Integer, nullable=False, server_default='0'),
		default=0,
		description='Number of the worker attempt that owns this job (0 = not started)',
	)
	msg_id: int | None = Field(
		sa_column=Column(BigInteger, nullable=True),
		default=None,
		description='PGMQ message ID currently carrying this job',
	)
	error_code: str | None = Field(sa_column=Column(Text, nullable=True), default=None)
	error_message: str | None = Field(
		sa_column=Column(Text, nullable=True), default=None, description='User-facing error message'
	)
	created_at: datetime = Field(
		sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now())
	)
	started_at: datetime | None = Field(
		sa_column=Column(DateTime(timezone=True), nullable=True), default=None
	)
	finished_at: datetime | None = Field(
		sa_column=Column(DateTime(timezone=True), nullable=True), default=None
	)


class BlogPostModel(SQLModel, table=True):
	"""Current blog post of a document in one language (server-only table)."""

	__tablename__ = 'blog_posts'  # type: ignore[assignment]
	__table_args__ = (
		UniqueConstraint('document_id', 'language', name='uq_blog_posts_document_language'),
		CheckConstraint("language <> ''", name='ck_blog_posts_language_not_empty'),
	)

	id: uuid.UUID = Field(sa_column=Column(PG_UUID(as_uuid=True), primary_key=True))
	document_id: uuid.UUID = Field(
		sa_column=Column(
			PG_UUID(as_uuid=True),
			ForeignKey('documents.id', ondelete='CASCADE'),
			nullable=False,
		)
	)
	language: str = Field(sa_column=Column(Text, nullable=False))
	content: str = Field(sa_column=Column(Text, nullable=False), description='Markdown body')
	job_id: uuid.UUID = Field(
		sa_column=Column(
			PG_UUID(as_uuid=True),
			ForeignKey('generation_jobs.id', ondelete='CASCADE'),
			nullable=False,
		),
		description='Succeeded blog job that produced this post',
	)
	created_at: datetime = Field(
		sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now())
	)
	updated_at: datetime = Field(
		sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now())
	)


class TranslatedDocumentModel(SQLModel, table=True):
	"""Current translated PDF of a document in one language (server-only table)."""

	__tablename__ = 'translated_documents'  # type: ignore[assignment]
	__table_args__ = (
		CheckConstraint("language <> ''", name='ck_translated_documents_language_not_empty'),
	)

	document_id: uuid.UUID = Field(
		sa_column=Column(
			PG_UUID(as_uuid=True),
			ForeignKey('documents.id', ondelete='CASCADE'),
			primary_key=True,
		)
	)
	language: str = Field(sa_column=Column(Text, primary_key=True))
	object_key: str = Field(
		sa_column=Column(Text, nullable=False, unique=True),
		description='Key of the translated PDF in the private object storage',
	)
	job_id: uuid.UUID = Field(
		sa_column=Column(
			PG_UUID(as_uuid=True),
			ForeignKey('generation_jobs.id', ondelete='CASCADE'),
			nullable=False,
		),
		description='Succeeded translation job that produced this PDF',
	)
	created_at: datetime = Field(
		sa_column=Column(DateTime(timezone=True), nullable=False, server_default=func.now())
	)
