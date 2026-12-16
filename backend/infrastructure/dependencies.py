import secrets
import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from application.services import GenerationViewService, RunningGenerationAttemptService
from application.unit_of_works import (
	BlogPostUnitOfWork,
	ChatThreadUnitOfWork,
	DigestUnitOfWork,
	GenerationJobUnitOfWork,
	UploadedPdfUnitOfWork,
)
from application.services.private_pdf_blog_assets import PrivatePdfBlogAssets
from application.usecase import (
	ArxivRedirector,
	ChatWithPaperUseCase,
	DeleteChatThreadUseCase,
	DrainGenerationQueueUseCase,
	GenerateBlogPostFromPdfSSEUseCase,
	GenerateBlogPostFromPdfUseCase,
	GenerateBlogPostSSEUseCase,
	GenerateBlogPostUseCase,
	GetBlogPostUseCase,
	GetChatThreadUseCase,
	GetMyChatDailyCountUseCase,
	GetMyGenerationCountUseCase,
	GetMySubscriptionUseCase,
	GetMyTopicSubscriptionUseCase,
	GetMyUploadedPdfUseCase,
	HandleStripeWebhookUseCase,
	ListBlogPostsUseCase,
	ListChatThreadsUseCase,
	ListMyBlogPostsUseCase,
	ListMyUploadedPdfsUseCase,
	ProcessGenerationMessageUseCase,
	RagSearchImageUseCase,
	RagSearchTextUseCase,
	RegisterUploadedPdfUseCase,
	RequestGenerationUseCase,
	SaveTranslatedArxivUseCase,
	SendWeeklyDigestsUseCase,
	StartCheckoutUseCase,
	StartCustomerPortalUseCase,
	SuggestFiguresUseCase,
	TranslateArxivPaper,
	UpsertTopicSubscriptionUseCase,
)
from domain.entities.auth_user import AuthUser
from domain.value_objects import GenerationKind
from domain.gateways import (
	IArxivSourceFetcher,
	IBillingGateway,
	IBlogPostGenerator,
	IChatLLMGateway,
	IEmailGateway,
	IFigureQueryGenerator,
	IGenerationHandler,
	IImageEmbedder,
	IPdfBlogPostGenerator,
	IPdfChunkAnalyzer,
	IPdfFigureAnalyzer,
	IPdfFigureExtractor,
	IQueryEmbeddingGateway,
	ITexTranslationGateway,
	IUploadedPdfValidator,
)
from domain.repositories import (
	IBlogPostRepository,
	IChatThreadRepository,
	IFigureChunkRepository,
	IFigureStorageRepository,
	IFileStorageRepository,
	IGenerationJobRepository,
	ITextChunkRepository,
	ITopicSubscriptionRepository,
	ITranslatedArxivRepository,
	IUploadedPdfRepository,
	IUploadedPdfStorageRepository,
	IUsageRepository,
	IUserSubscriptionRepository,
)
from domain.value_objects.user_id import UserId
from domain.value_objects.user_role import UserRole
from infrastructure.arxiv_api import ArxivSourceFetcher
from infrastructure.auth import (
	AuthConfig,
	get_auth_config,
	get_user_id_from_payload,
	verify_supabase_jwt,
)
from infrastructure.build_info import get_build_config
from infrastructure.generation import get_generation_config
from infrastructure.generation.layout_translation import LayoutTranslationHandler
from infrastructure.generation.pdf_blog import PdfBlogHandler
from infrastructure.gemini import (
	GeminiBlogPostGenerator,
	GeminiChatLLM,
	GeminiFigureQueryGenerator,
)
from infrastructure.gemini.config import get_gemini_config
from infrastructure.layout_analysis import HttpQueryEmbeddingGateway
from infrastructure.pdf import (
	HttpImageEmbedder,
	HttpPdfChunkAnalyzer,
	HttpPdfFigureAnalyzer,
	HttpPdfFigureExtractor,
	PyMuPdfUploadedPdfValidator,
)
from infrastructure.postgres import (
	PostgresBlogPostUnitOfWork,
	PostgresChatThreadUnitOfWork,
	PostgresDigestUnitOfWork,
	PostgresGenerationJobUnitOfWork,
	PostgresUploadedPdfUnitOfWork,
	create_async_session_factory,
	get_async_session,
)
from infrastructure.postgres.repositories import (
	PostgresBlogPostRepository,
	PostgresChatThreadRepository,
	PostgresGenerationJobRepository,
	PostgresTopicSubscriptionRepository,
	PostgresTranslatedArxivRepository,
	PostgresUploadedPdfRepository,
	PostgresUserSubscriptionRepository,
)
from infrastructure.qdrant import QdrantFigureChunkRepository, QdrantTextChunkRepository
from infrastructure.resend import ResendEmailGateway
from infrastructure.s3 import (
	S3FigureStorageRepository,
	S3StorageRepository,
	S3UploadedPdfStorageRepository,
)
from infrastructure.s3.config import get_s3_storage_config
from infrastructure.stripe import StripeBillingGateway, StripeConfig, get_stripe_config
from infrastructure.tex_translation import HttpTexTranslationGateway
from infrastructure.usage.role_based_usage_repository import RoleBasedUsageRepository


# --------------------------------------
# Auth dependencies
# --------------------------------------
# System user for admin-triggered blog generation; bypasses per-user usage limits.
SYSTEM_USER_ID = UserId(uuid.UUID('00000000-0000-0000-0000-000000000000'))


def _verify_bearer_token(
	credentials: HTTPAuthorizationCredentials | None, expected: str, token_name: str
) -> None:
	"""Refuse the request unless it carries ``expected`` as its bearer token.

	An empty ``expected`` means the token was never configured: the endpoint stays closed
	(503) rather than accepting an empty token.
	"""
	if not expected:
		raise HTTPException(status_code=503, detail=f'{token_name} is not configured.')
	if credentials is None or not secrets.compare_digest(credentials.credentials, expected):
		raise HTTPException(status_code=401, detail=f'Invalid {token_name.lower()}.')


async def verify_job_admin_token(
	credentials: Annotated[
		HTTPAuthorizationCredentials | None, Security(HTTPBearer(auto_error=False))
	],
	auth_config: Annotated[AuthConfig, Depends(get_auth_config)],
) -> None:
	"""Guard admin-only job endpoints with the JOB_ADMIN_TOKEN bearer token."""
	_verify_bearer_token(credentials, auth_config.job_admin_token, 'Admin token')


async def verify_generation_worker_token(
	credentials: Annotated[
		HTTPAuthorizationCredentials | None, Security(HTTPBearer(auto_error=False))
	],
	auth_config: Annotated[AuthConfig, Depends(get_auth_config)],
) -> None:
	"""Guard the generation worker's run endpoint with the token pg_cron sends."""
	_verify_bearer_token(
		credentials, auth_config.generation_worker_token, 'Generation worker token'
	)


def get_system_auth_user() -> AuthUser:
	"""AuthUser used for system-triggered generation (unlimited usage)."""
	return AuthUser(user_id=SYSTEM_USER_ID, role=UserRole.SYSTEM)


async def get_optional_user_id(
	credentials: Annotated[
		HTTPAuthorizationCredentials | None, Security(HTTPBearer(auto_error=False))
	],
) -> uuid.UUID | None:
	"""Extract user_id from Bearer JWT if present; return None if missing."""
	if credentials is None:
		return None
	payload = verify_supabase_jwt(credentials.credentials)
	return get_user_id_from_payload(payload)


async def get_user_subscription_repository(
	session: Annotated[AsyncSession, Depends(get_async_session)],
) -> IUserSubscriptionRepository:
	return PostgresUserSubscriptionRepository(session=session)


async def _resolve_role_from_subscription(
	user_id: uuid.UUID,
	sub_repo: IUserSubscriptionRepository,
) -> UserRole:
	"""Resolve FREE vs PAID by looking up the user's subscription record."""
	subscription = await sub_repo.find_by_user_id(UserId(user_id))
	if subscription is not None and subscription.is_active_paid():
		return UserRole.PAID
	return UserRole.FREE


async def get_auth_user(
	credentials: Annotated[
		HTTPAuthorizationCredentials | None, Security(HTTPBearer(auto_error=False))
	],
	sub_repo: Annotated[IUserSubscriptionRepository, Depends(get_user_subscription_repository)],
) -> AuthUser:
	"""Build AuthUser from Bearer JWT; raise 401 if no token provided.

	Anonymous users are returned with ``UserRole.ANONYMOUS``. Authenticated
	users are upgraded to ``UserRole.PAID`` if they have an active paid
	subscription, otherwise ``UserRole.FREE``.
	"""
	if credentials is None:
		raise HTTPException(status_code=401, detail='Authentication required.')
	payload = verify_supabase_jwt(credentials.credentials)
	user_id = get_user_id_from_payload(payload)
	if payload.get('is_anonymous', False):
		return AuthUser(user_id=UserId(user_id), role=UserRole.ANONYMOUS)
	role = await _resolve_role_from_subscription(user_id, sub_repo)
	return AuthUser(user_id=UserId(user_id), role=role)


async def get_required_auth_user(
	credentials: Annotated[
		HTTPAuthorizationCredentials | None, Security(HTTPBearer(auto_error=False))
	],
	sub_repo: Annotated[IUserSubscriptionRepository, Depends(get_user_subscription_repository)],
) -> AuthUser:
	"""Build AuthUser from Bearer JWT; raise 401 if missing, 403 if anonymous."""
	if credentials is None:
		raise HTTPException(status_code=401, detail='Authentication required.')
	payload = verify_supabase_jwt(credentials.credentials)
	if payload.get('is_anonymous', False):
		raise HTTPException(
			status_code=403,
			detail='Full authentication is required. Please sign in with Google.',
		)
	user_id = get_user_id_from_payload(payload)
	role = await _resolve_role_from_subscription(user_id, sub_repo)
	return AuthUser(user_id=UserId(user_id), role=role)


async def get_required_user_id(
	credentials: Annotated[
		HTTPAuthorizationCredentials | None, Security(HTTPBearer(auto_error=False))
	],
) -> uuid.UUID:
	"""Extract user_id from Bearer JWT; raise 401 if missing, 403 if anonymous."""
	if credentials is None:
		raise HTTPException(status_code=401, detail='Authentication required.')
	payload = verify_supabase_jwt(credentials.credentials)
	if payload.get('is_anonymous', False):
		raise HTTPException(
			status_code=403,
			detail='Full authentication is required. Please sign in with Google.',
		)
	return get_user_id_from_payload(payload)


# --------------------------------------
# Repository providers
# --------------------------------------
async def get_translated_arxiv_repository(
	session: Annotated[AsyncSession, Depends(get_async_session)],
) -> ITranslatedArxivRepository:
	return PostgresTranslatedArxivRepository(session=session)


def get_file_storage_repository() -> IFileStorageRepository:
	return S3StorageRepository()


async def get_blog_post_repository(
	session: Annotated[AsyncSession, Depends(get_async_session)],
) -> IBlogPostRepository:
	return PostgresBlogPostRepository(session=session)


async def get_chat_thread_repository(
	session: Annotated[AsyncSession, Depends(get_async_session)],
) -> IChatThreadRepository:
	return PostgresChatThreadRepository(session=session)


def get_sse_blog_post_unit_of_work() -> BlogPostUnitOfWork:
	return PostgresBlogPostUnitOfWork(session_factory=create_async_session_factory())


def get_figure_storage_repository() -> IFigureStorageRepository:
	return S3FigureStorageRepository()


def get_figure_chunk_repository() -> IFigureChunkRepository:
	return QdrantFigureChunkRepository()


def get_text_chunk_repository() -> ITextChunkRepository:
	return QdrantTextChunkRepository()


def get_usage_repository() -> IUsageRepository:
	return RoleBasedUsageRepository()


def get_query_embedding_gateway() -> IQueryEmbeddingGateway:
	return HttpQueryEmbeddingGateway()


def get_uploaded_pdf_storage_repository() -> IUploadedPdfStorageRepository:
	return S3UploadedPdfStorageRepository(config=get_s3_storage_config())


async def get_uploaded_pdf_repository(
	session: Annotated[AsyncSession, Depends(get_async_session)],
) -> IUploadedPdfRepository:
	return PostgresUploadedPdfRepository(session=session)


async def get_generation_job_repository(
	session: Annotated[AsyncSession, Depends(get_async_session)],
) -> IGenerationJobRepository:
	return PostgresGenerationJobRepository(session=session)


def get_private_pdf_blog_assets(
	storage: Annotated[IUploadedPdfStorageRepository, Depends(get_uploaded_pdf_storage_repository)],
	pdfs: Annotated[IUploadedPdfRepository, Depends(get_uploaded_pdf_repository)],
	jobs: Annotated[IGenerationJobRepository, Depends(get_generation_job_repository)],
) -> PrivatePdfBlogAssets:
	return PrivatePdfBlogAssets(storage, pdfs, jobs)


def get_rag_search_text_use_case(
	assets: Annotated[PrivatePdfBlogAssets, Depends(get_private_pdf_blog_assets)],
	query_embedding: Annotated[IQueryEmbeddingGateway, Depends(get_query_embedding_gateway)],
	text_chunk_repository: Annotated[ITextChunkRepository, Depends(get_text_chunk_repository)],
) -> RagSearchTextUseCase:
	return RagSearchTextUseCase(
		query_embedding=query_embedding,
		private_pdf_blog_assets=assets,
		text_chunk_repository=text_chunk_repository,
	)


def get_rag_search_image_use_case(
	assets: Annotated[PrivatePdfBlogAssets, Depends(get_private_pdf_blog_assets)],
	query_embedding: Annotated[IQueryEmbeddingGateway, Depends(get_query_embedding_gateway)],
	figure_chunk_repository: Annotated[
		IFigureChunkRepository, Depends(get_figure_chunk_repository)
	],
) -> RagSearchImageUseCase:
	return RagSearchImageUseCase(
		query_embedding=query_embedding,
		private_pdf_blog_assets=assets,
		figure_chunk_repository=figure_chunk_repository,
	)


def get_figure_query_generator() -> IFigureQueryGenerator:
	return GeminiFigureQueryGenerator()


def get_suggest_figures_use_case(
	query_generator: Annotated[IFigureQueryGenerator, Depends(get_figure_query_generator)],
	query_embedding: Annotated[IQueryEmbeddingGateway, Depends(get_query_embedding_gateway)],
	figure_chunk_repository: Annotated[
		IFigureChunkRepository, Depends(get_figure_chunk_repository)
	],
	blog_post_repository: Annotated[IBlogPostRepository, Depends(get_blog_post_repository)],
) -> SuggestFiguresUseCase:
	return SuggestFiguresUseCase(
		query_generator=query_generator,
		query_embedding=query_embedding,
		figure_chunk_repository=figure_chunk_repository,
		blog_post_repository=blog_post_repository,
	)


# --------------------------------------
# Gateway providers
# --------------------------------------
def get_arxiv_source_fetcher() -> IArxivSourceFetcher:
	return ArxivSourceFetcher()


def get_tex_translation_gateway() -> ITexTranslationGateway:
	return HttpTexTranslationGateway()


def get_blog_post_generator() -> IBlogPostGenerator:
	return GeminiBlogPostGenerator()


def get_pdf_blog_post_generator() -> IPdfBlogPostGenerator:
	return GeminiBlogPostGenerator()


def get_pdf_figure_extractor() -> IPdfFigureExtractor:
	return HttpPdfFigureExtractor()


def get_pdf_chunk_analyzer() -> IPdfChunkAnalyzer:
	return HttpPdfChunkAnalyzer()


def get_pdf_figure_analyzer() -> IPdfFigureAnalyzer:
	return HttpPdfFigureAnalyzer()


def get_image_embedder() -> IImageEmbedder:
	return HttpImageEmbedder()


# --------------------------------------
# Use case providers
# --------------------------------------
async def get_arxiv_redirector(
	translated_arxiv_repository: Annotated[
		ITranslatedArxivRepository, Depends(get_translated_arxiv_repository)
	],
) -> ArxivRedirector:
	return ArxivRedirector(
		translated_arxiv_repository=translated_arxiv_repository,
	)


def get_translate_arxiv_paper(
	tex_translation_gateway: Annotated[
		ITexTranslationGateway, Depends(get_tex_translation_gateway)
	],
) -> TranslateArxivPaper:
	return TranslateArxivPaper(tex_translation_gateway=tex_translation_gateway)


async def get_save_translated_arxiv(
	translated_arxiv_repository: Annotated[
		ITranslatedArxivRepository, Depends(get_translated_arxiv_repository)
	],
	file_storage_repository: Annotated[
		IFileStorageRepository, Depends(get_file_storage_repository)
	],
	arxiv_source_fetcher: Annotated[IArxivSourceFetcher, Depends(get_arxiv_source_fetcher)],
) -> SaveTranslatedArxivUseCase:
	return SaveTranslatedArxivUseCase(
		translated_arxiv_repository=translated_arxiv_repository,
		file_storage_repository=file_storage_repository,
		arxiv_source_fetcher=arxiv_source_fetcher,
	)


async def get_get_blog_post(
	assets: Annotated[PrivatePdfBlogAssets, Depends(get_private_pdf_blog_assets)],
	blog_post_repository: Annotated[IBlogPostRepository, Depends(get_blog_post_repository)],
) -> GetBlogPostUseCase:
	return GetBlogPostUseCase(blog_post_repository, assets)


async def get_list_blog_posts(
	blog_post_repository: Annotated[IBlogPostRepository, Depends(get_blog_post_repository)],
) -> ListBlogPostsUseCase:
	return ListBlogPostsUseCase(blog_post_repository=blog_post_repository)


async def get_list_my_blog_posts(
	blog_post_repository: Annotated[IBlogPostRepository, Depends(get_blog_post_repository)],
) -> ListMyBlogPostsUseCase:
	return ListMyBlogPostsUseCase(blog_post_repository=blog_post_repository)


async def get_get_my_generation_count(
	session: Annotated[AsyncSession, Depends(get_async_session)],
	blog_post_repository: Annotated[IBlogPostRepository, Depends(get_blog_post_repository)],
	usage_repository: Annotated[IUsageRepository, Depends(get_usage_repository)],
) -> GetMyGenerationCountUseCase:
	return GetMyGenerationCountUseCase(
		generation_jobs=PostgresGenerationJobRepository(session),
		blog_post_repository=blog_post_repository,
		usage_repository=usage_repository,
	)


async def get_generate_blog_post(
	blog_post_unit_of_work: Annotated[BlogPostUnitOfWork, Depends(get_sse_blog_post_unit_of_work)],
	blog_post_generator: Annotated[IBlogPostGenerator, Depends(get_blog_post_generator)],
	arxiv_source_fetcher: Annotated[IArxivSourceFetcher, Depends(get_arxiv_source_fetcher)],
	figure_storage_repository: Annotated[
		IFigureStorageRepository, Depends(get_figure_storage_repository)
	],
	chunk_analyzer: Annotated[IPdfChunkAnalyzer, Depends(get_pdf_chunk_analyzer)],
	image_embedder: Annotated[IImageEmbedder, Depends(get_image_embedder)],
	text_chunk_repository: Annotated[ITextChunkRepository, Depends(get_text_chunk_repository)],
	figure_chunk_repository: Annotated[
		IFigureChunkRepository, Depends(get_figure_chunk_repository)
	],
	usage_repository: Annotated[IUsageRepository, Depends(get_usage_repository)],
) -> GenerateBlogPostUseCase:
	return GenerateBlogPostUseCase(
		blog_post_unit_of_work=blog_post_unit_of_work,
		blog_post_generator=blog_post_generator,
		arxiv_source_fetcher=arxiv_source_fetcher,
		figure_storage_repository=figure_storage_repository,
		chunk_analyzer=chunk_analyzer,
		image_embedder=image_embedder,
		text_chunk_repository=text_chunk_repository,
		figure_chunk_repository=figure_chunk_repository,
		usage_repository=usage_repository,
	)


def get_sse_generate_blog_post(
	blog_post_unit_of_work: Annotated[BlogPostUnitOfWork, Depends(get_sse_blog_post_unit_of_work)],
	blog_post_generator: Annotated[IBlogPostGenerator, Depends(get_blog_post_generator)],
	arxiv_source_fetcher: Annotated[IArxivSourceFetcher, Depends(get_arxiv_source_fetcher)],
	figure_storage_repository: Annotated[
		IFigureStorageRepository, Depends(get_figure_storage_repository)
	],
	chunk_analyzer: Annotated[IPdfChunkAnalyzer, Depends(get_pdf_chunk_analyzer)],
	image_embedder: Annotated[IImageEmbedder, Depends(get_image_embedder)],
	text_chunk_repository: Annotated[ITextChunkRepository, Depends(get_text_chunk_repository)],
	figure_chunk_repository: Annotated[
		IFigureChunkRepository, Depends(get_figure_chunk_repository)
	],
	usage_repository: Annotated[IUsageRepository, Depends(get_usage_repository)],
) -> GenerateBlogPostSSEUseCase:
	return GenerateBlogPostSSEUseCase(
		blog_post_unit_of_work=blog_post_unit_of_work,
		blog_post_generator=blog_post_generator,
		arxiv_source_fetcher=arxiv_source_fetcher,
		figure_storage_repository=figure_storage_repository,
		chunk_analyzer=chunk_analyzer,
		image_embedder=image_embedder,
		text_chunk_repository=text_chunk_repository,
		figure_chunk_repository=figure_chunk_repository,
		usage_repository=usage_repository,
	)


async def get_generate_blog_post_from_pdf(
	blog_post_unit_of_work: Annotated[BlogPostUnitOfWork, Depends(get_sse_blog_post_unit_of_work)],
	blog_post_generator: Annotated[IPdfBlogPostGenerator, Depends(get_pdf_blog_post_generator)],
	figure_analyzer: Annotated[IPdfFigureAnalyzer, Depends(get_pdf_figure_analyzer)],
	figure_storage_repository: Annotated[
		IFigureStorageRepository, Depends(get_figure_storage_repository)
	],
	chunk_analyzer: Annotated[IPdfChunkAnalyzer, Depends(get_pdf_chunk_analyzer)],
	text_chunk_repository: Annotated[ITextChunkRepository, Depends(get_text_chunk_repository)],
	figure_chunk_repository: Annotated[
		IFigureChunkRepository, Depends(get_figure_chunk_repository)
	],
	usage_repository: Annotated[IUsageRepository, Depends(get_usage_repository)],
) -> GenerateBlogPostFromPdfUseCase:
	return GenerateBlogPostFromPdfUseCase(
		blog_post_unit_of_work=blog_post_unit_of_work,
		blog_post_generator=blog_post_generator,
		figure_analyzer=figure_analyzer,
		figure_storage_repository=figure_storage_repository,
		chunk_analyzer=chunk_analyzer,
		text_chunk_repository=text_chunk_repository,
		figure_chunk_repository=figure_chunk_repository,
		usage_repository=usage_repository,
	)


def get_sse_generate_blog_post_from_pdf(
	blog_post_unit_of_work: Annotated[BlogPostUnitOfWork, Depends(get_sse_blog_post_unit_of_work)],
	blog_post_generator: Annotated[IPdfBlogPostGenerator, Depends(get_pdf_blog_post_generator)],
	figure_analyzer: Annotated[IPdfFigureAnalyzer, Depends(get_pdf_figure_analyzer)],
	figure_storage_repository: Annotated[
		IFigureStorageRepository, Depends(get_figure_storage_repository)
	],
	chunk_analyzer: Annotated[IPdfChunkAnalyzer, Depends(get_pdf_chunk_analyzer)],
	text_chunk_repository: Annotated[ITextChunkRepository, Depends(get_text_chunk_repository)],
	figure_chunk_repository: Annotated[
		IFigureChunkRepository, Depends(get_figure_chunk_repository)
	],
	usage_repository: Annotated[IUsageRepository, Depends(get_usage_repository)],
) -> GenerateBlogPostFromPdfSSEUseCase:
	return GenerateBlogPostFromPdfSSEUseCase(
		blog_post_unit_of_work=blog_post_unit_of_work,
		blog_post_generator=blog_post_generator,
		figure_analyzer=figure_analyzer,
		figure_storage_repository=figure_storage_repository,
		chunk_analyzer=chunk_analyzer,
		text_chunk_repository=text_chunk_repository,
		figure_chunk_repository=figure_chunk_repository,
		usage_repository=usage_repository,
	)


# --------------------------------------
# Chat use case providers
# --------------------------------------
def get_gemini_chat_llm() -> IChatLLMGateway:
	return GeminiChatLLM()


def get_chat_thread_unit_of_work() -> ChatThreadUnitOfWork:
	return PostgresChatThreadUnitOfWork(session_factory=create_async_session_factory())


def get_chat_with_paper_use_case(
	llm: Annotated[IChatLLMGateway, Depends(get_gemini_chat_llm)],
	thread_uow: Annotated[ChatThreadUnitOfWork, Depends(get_chat_thread_unit_of_work)],
	rag_text: Annotated[RagSearchTextUseCase, Depends(get_rag_search_text_use_case)],
	rag_image: Annotated[RagSearchImageUseCase, Depends(get_rag_search_image_use_case)],
	usage_repository: Annotated[IUsageRepository, Depends(get_usage_repository)],
) -> ChatWithPaperUseCase:
	return ChatWithPaperUseCase(
		llm=llm,
		thread_uow=thread_uow,
		rag_text=rag_text,
		rag_image=rag_image,
		usage_repository=usage_repository,
	)


def get_list_chat_threads_use_case(
	chat_thread_repository: Annotated[IChatThreadRepository, Depends(get_chat_thread_repository)],
) -> ListChatThreadsUseCase:
	return ListChatThreadsUseCase(chat_thread_repository=chat_thread_repository)


def get_get_chat_thread_use_case(
	chat_thread_repository: Annotated[IChatThreadRepository, Depends(get_chat_thread_repository)],
) -> GetChatThreadUseCase:
	return GetChatThreadUseCase(chat_thread_repository=chat_thread_repository)


def get_delete_chat_thread_use_case(
	thread_uow: Annotated[ChatThreadUnitOfWork, Depends(get_chat_thread_unit_of_work)],
) -> DeleteChatThreadUseCase:
	return DeleteChatThreadUseCase(thread_uow=thread_uow)


def get_get_my_chat_daily_count_use_case(
	chat_thread_repository: Annotated[IChatThreadRepository, Depends(get_chat_thread_repository)],
	usage_repository: Annotated[IUsageRepository, Depends(get_usage_repository)],
) -> GetMyChatDailyCountUseCase:
	return GetMyChatDailyCountUseCase(
		chat_thread_repository=chat_thread_repository,
		usage_repository=usage_repository,
	)


# --------------------------------------
# Billing (Stripe) providers
# --------------------------------------
def get_billing_gateway(
	config: Annotated[StripeConfig, Depends(get_stripe_config)],
) -> IBillingGateway:
	return StripeBillingGateway(config=config)


def get_get_my_subscription_use_case(
	repo: Annotated[IUserSubscriptionRepository, Depends(get_user_subscription_repository)],
) -> GetMySubscriptionUseCase:
	return GetMySubscriptionUseCase(repo=repo)


def get_start_checkout_use_case(
	billing: Annotated[IBillingGateway, Depends(get_billing_gateway)],
	repo: Annotated[IUserSubscriptionRepository, Depends(get_user_subscription_repository)],
) -> StartCheckoutUseCase:
	return StartCheckoutUseCase(billing=billing, repo=repo)


def get_start_customer_portal_use_case(
	billing: Annotated[IBillingGateway, Depends(get_billing_gateway)],
	repo: Annotated[IUserSubscriptionRepository, Depends(get_user_subscription_repository)],
) -> StartCustomerPortalUseCase:
	return StartCustomerPortalUseCase(billing=billing, repo=repo)


def get_handle_stripe_webhook_use_case(
	billing: Annotated[IBillingGateway, Depends(get_billing_gateway)],
	repo: Annotated[IUserSubscriptionRepository, Depends(get_user_subscription_repository)],
) -> HandleStripeWebhookUseCase:
	return HandleStripeWebhookUseCase(billing=billing, repo=repo)


# --------------------------------------
# Topic subscription providers
# --------------------------------------
async def get_topic_subscription_repository(
	session: Annotated[AsyncSession, Depends(get_async_session)],
) -> ITopicSubscriptionRepository:
	return PostgresTopicSubscriptionRepository(session=session)


def get_get_my_topic_subscription_use_case(
	repo: Annotated[ITopicSubscriptionRepository, Depends(get_topic_subscription_repository)],
) -> GetMyTopicSubscriptionUseCase:
	return GetMyTopicSubscriptionUseCase(repo=repo)


def get_upsert_topic_subscription_use_case(
	repo: Annotated[ITopicSubscriptionRepository, Depends(get_topic_subscription_repository)],
) -> UpsertTopicSubscriptionUseCase:
	return UpsertTopicSubscriptionUseCase(repo=repo)


# --------------------------------------
# Weekly digest providers
# --------------------------------------
def get_digest_unit_of_work() -> DigestUnitOfWork:
	return PostgresDigestUnitOfWork(session_factory=create_async_session_factory())


def get_email_gateway() -> IEmailGateway:
	return ResendEmailGateway()


def get_send_weekly_digests_use_case(
	topic_subscription_repository: Annotated[
		ITopicSubscriptionRepository, Depends(get_topic_subscription_repository)
	],
	digest_unit_of_work: Annotated[DigestUnitOfWork, Depends(get_digest_unit_of_work)],
	email_gateway: Annotated[IEmailGateway, Depends(get_email_gateway)],
) -> SendWeeklyDigestsUseCase:
	return SendWeeklyDigestsUseCase(
		topic_subscription_repository=topic_subscription_repository,
		digest_unit_of_work=digest_unit_of_work,
		email_gateway=email_gateway,
	)


# --------------------------------------
# Uploaded PDFs
# --------------------------------------
def get_uploaded_pdf_unit_of_work() -> UploadedPdfUnitOfWork:
	return PostgresUploadedPdfUnitOfWork(session_factory=create_async_session_factory())


def get_uploaded_pdf_validator() -> IUploadedPdfValidator:
	return PyMuPdfUploadedPdfValidator()


def get_register_uploaded_pdf(
	validator: Annotated[IUploadedPdfValidator, Depends(get_uploaded_pdf_validator)],
	storage: Annotated[IUploadedPdfStorageRepository, Depends(get_uploaded_pdf_storage_repository)],
	uploaded_pdf_unit_of_work: Annotated[
		UploadedPdfUnitOfWork, Depends(get_uploaded_pdf_unit_of_work)
	],
) -> RegisterUploadedPdfUseCase:
	return RegisterUploadedPdfUseCase(
		validator=validator, storage=storage, uploaded_pdf_unit_of_work=uploaded_pdf_unit_of_work
	)


def get_list_my_uploaded_pdfs(
	uploaded_pdf_repository: Annotated[
		IUploadedPdfRepository, Depends(get_uploaded_pdf_repository)
	],
	generation_job_repository: Annotated[
		IGenerationJobRepository, Depends(get_generation_job_repository)
	],
) -> ListMyUploadedPdfsUseCase:
	return ListMyUploadedPdfsUseCase(
		uploaded_pdf_repository=uploaded_pdf_repository,
		generation_job_repository=generation_job_repository,
	)


def get_generation_view_service(
	storage: Annotated[IUploadedPdfStorageRepository, Depends(get_uploaded_pdf_storage_repository)],
) -> GenerationViewService:
	return GenerationViewService(storage=storage)


def get_get_my_uploaded_pdf(
	storage: Annotated[IUploadedPdfStorageRepository, Depends(get_uploaded_pdf_storage_repository)],
	uploaded_pdf_repository: Annotated[
		IUploadedPdfRepository, Depends(get_uploaded_pdf_repository)
	],
	generation_job_repository: Annotated[
		IGenerationJobRepository, Depends(get_generation_job_repository)
	],
	generation_view_service: Annotated[GenerationViewService, Depends(get_generation_view_service)],
) -> GetMyUploadedPdfUseCase:
	return GetMyUploadedPdfUseCase(
		storage=storage,
		uploaded_pdf_repository=uploaded_pdf_repository,
		generation_job_repository=generation_job_repository,
		generation_view_service=generation_view_service,
	)


# --------------------------------------
# Source of the running build
# --------------------------------------
def get_source_commit() -> str | None:
	"""The commit the running image was built from; ``None`` for a build outside Cloud Build."""
	return get_build_config().source_commit or None


# --------------------------------------
# Generation requests
# --------------------------------------
def get_generation_job_unit_of_work() -> GenerationJobUnitOfWork:
	return PostgresGenerationJobUnitOfWork(session_factory=create_async_session_factory())


def get_enabled_generation_kinds() -> frozenset[GenerationKind]:
	return frozenset(get_generation_config().generation_enabled_kinds)


# --------------------------------------
# Generation worker
# --------------------------------------
def get_drain_generation_queue_use_case() -> DrainGenerationQueueUseCase:
	"""One worker run with a handler for each generation kind this worker has enabled."""
	config = get_generation_config()
	handlers: list[IGenerationHandler] = []
	if GenerationKind.TRANSLATION in config.generation_enabled_kinds:
		gemini_config = get_gemini_config()
		if not gemini_config.google_cloud_project:
			raise RuntimeError('GOOGLE_CLOUD_PROJECT is required when PDF translation is enabled')
		handlers.append(
			LayoutTranslationHandler(
				storage=get_uploaded_pdf_storage_repository(),
				model=config.layout_translation_model,
				project=gemini_config.google_cloud_project,
				location=gemini_config.google_cloud_location,
				requests_per_minute=config.layout_translation_requests_per_minute,
			)
		)
	if GenerationKind.BLOG in config.generation_enabled_kinds:
		handlers.append(
			PdfBlogHandler(
				storage=get_uploaded_pdf_storage_repository(),
				generator=get_pdf_blog_post_generator(),
				chunk_analyzer=get_pdf_chunk_analyzer(),
				figure_analyzer=get_pdf_figure_analyzer(),
				text_index=get_text_chunk_repository(),
				figure_index=get_figure_chunk_repository(),
			)
		)
	visibility_timeout = timedelta(seconds=config.worker_visibility_timeout_seconds)
	return DrainGenerationQueueUseCase(
		generation_job_unit_of_work=get_generation_job_unit_of_work,
		process_message=ProcessGenerationMessageUseCase(
			generation_job_unit_of_work=get_generation_job_unit_of_work,
			handlers=handlers,
			running_attempt_service=RunningGenerationAttemptService(
				generation_job_unit_of_work=get_generation_job_unit_of_work,
				visibility_timeout=visibility_timeout,
				visibility_extension_interval=timedelta(
					seconds=config.worker_visibility_extension_interval_seconds
				),
			),
			retry_delay=timedelta(seconds=config.worker_retry_delay_seconds),
		),
		visibility_timeout=visibility_timeout,
		time_budget=timedelta(seconds=config.worker_run_time_budget_seconds),
	)


def get_request_generation(
	generation_job_unit_of_work: Annotated[
		GenerationJobUnitOfWork, Depends(get_generation_job_unit_of_work)
	],
	usage_repository: Annotated[IUsageRepository, Depends(get_usage_repository)],
	generation_view_service: Annotated[GenerationViewService, Depends(get_generation_view_service)],
	enabled_kinds: Annotated[frozenset[GenerationKind], Depends(get_enabled_generation_kinds)],
) -> RequestGenerationUseCase:
	return RequestGenerationUseCase(
		generation_job_unit_of_work=generation_job_unit_of_work,
		usage_repository=usage_repository,
		generation_view_service=generation_view_service,
		enabled_kinds=enabled_kinds,
	)
