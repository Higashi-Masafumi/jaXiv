import os
import tempfile
import uuid
from pathlib import Path as FilePath
from contextlib import aclosing
from typing import IO, Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Path, Query, Response, UploadFile
from sse_starlette import ServerSentEvent
from sse_starlette.sse import EventSourceResponse

from application.services.private_pdf_blog_assets import PrivatePdfBlogAssets
from domain.entities.auth_user import AuthUser
from domain.value_objects.user_id import UserId

from application.usecase import (
	GenerateBlogPostFromPdfSSEUseCase,
	GenerateBlogPostFromPdfUseCase,
	GenerateBlogPostSSEUseCase,
	GenerateBlogPostUseCase,
	GetBlogPostUseCase,
	GetMyGenerationCountUseCase,
	ListBlogPostsUseCase,
	ListMyBlogPostsUseCase,
	RagSearchImageUseCase,
	RagSearchTextUseCase,
)
from controller.schemas.blog_response import (
	BlogPostResponseSchema,
	GenerationCountResponseSchema,
	PaginatedBlogPostResponseSchema,
)
from controller.schemas.rag_response import (
	RagSearchImageResponseSchema,
	RagSearchRequestSchema,
	RagSearchTextResponseSchema,
)
from domain.value_objects.arxiv_paper_id import ArxivPaperId
from libs import DOWNLOAD_CHUNK_SIZE
from infrastructure.dependencies import (
	get_auth_user,
	get_generate_blog_post,
	get_generate_blog_post_from_pdf,
	get_get_blog_post,
	get_get_my_generation_count,
	get_list_blog_posts,
	get_list_my_blog_posts,
	get_optional_user_id,
	get_private_pdf_blog_assets,
	get_rag_search_image_use_case,
	get_rag_search_text_use_case,
	get_required_auth_user,
	get_required_user_id,
	get_sse_generate_blog_post,
	get_sse_generate_blog_post_from_pdf,
)

router = APIRouter(prefix='/api/v1/blog')


def _get_output_dir() -> str:
	output_dir = os.getenv('OUTPUT_DIR', './output')
	if not os.path.exists(output_dir):
		os.makedirs(output_dir)
	return output_dir


async def _spool_to_disk(upload: UploadFile, dest: IO[bytes]) -> None:
	"""Copy an upload into ``dest`` in chunks and close it.

	``await upload.read()`` would pull the entire PDF into memory, undoing the
	spooling Starlette already does for large uploads.
	"""
	while chunk := await upload.read(DOWNLOAD_CHUNK_SIZE):
		dest.write(chunk)
	dest.close()


@router.get('/', response_model=PaginatedBlogPostResponseSchema)
async def list_blogs(
	list_blog_posts: Annotated[ListBlogPostsUseCase, Depends(get_list_blog_posts)],
	page: Annotated[int, Query(ge=1, description='Page number')] = 1,
	page_size: Annotated[int, Query(ge=1, le=100, description='Items per page')] = 10,
	keyword: Annotated[
		str | None, Query(description='Keyword to filter by title/summary/authors')
	] = None,
) -> PaginatedBlogPostResponseSchema:
	paginated = await list_blog_posts.execute(page=page, page_size=page_size, keyword=keyword)
	return PaginatedBlogPostResponseSchema.from_paginated(paginated)


@router.get('/my', response_model=PaginatedBlogPostResponseSchema)
async def list_my_blogs(
	user_id: Annotated[uuid.UUID, Depends(get_required_user_id)],
	list_my_blog_posts: Annotated[ListMyBlogPostsUseCase, Depends(get_list_my_blog_posts)],
	page: Annotated[int, Query(ge=1, description='Page number')] = 1,
	page_size: Annotated[int, Query(ge=1, le=100, description='Items per page')] = 10,
) -> PaginatedBlogPostResponseSchema:
	paginated = await list_my_blog_posts.execute(
		user_id=UserId(user_id), page=page, page_size=page_size
	)
	return PaginatedBlogPostResponseSchema.from_paginated(paginated)


@router.get('/my/generation-count', response_model=GenerationCountResponseSchema)
async def get_my_generation_count(
	auth_user: Annotated[AuthUser, Depends(get_required_auth_user)],
	use_case: Annotated[GetMyGenerationCountUseCase, Depends(get_get_my_generation_count)],
) -> GenerationCountResponseSchema:
	count = await use_case.execute(auth_user=auth_user)
	return GenerationCountResponseSchema.from_entity(count)


@router.post('/arxiv/{arxiv_paper_id}', response_model=BlogPostResponseSchema)
async def generate_blog(
	arxiv_paper_id: Annotated[str, Path(description='The arXiv paper ID')],
	generate_blog_post: Annotated[GenerateBlogPostUseCase, Depends(get_generate_blog_post)],
	auth_user: Annotated[AuthUser, Depends(get_auth_user)],
) -> BlogPostResponseSchema:
	output_dir = _get_output_dir()
	paper_id = ArxivPaperId(arxiv_paper_id)
	blog_post = await generate_blog_post.execute(
		arxiv_paper_id=paper_id,
		output_dir=output_dir,
		auth_user=auth_user,
	)
	return BlogPostResponseSchema.from_entity(blog_post)


@router.get('/arxiv/{arxiv_paper_id}/stream', response_class=EventSourceResponse)
async def generate_blog_stream(
	arxiv_paper_id: Annotated[str, Path(description='The arXiv paper ID')],
	generate_blog_post: Annotated[GenerateBlogPostSSEUseCase, Depends(get_sse_generate_blog_post)],
	auth_user: Annotated[AuthUser, Depends(get_auth_user)],
) -> EventSourceResponse:
	output_dir = _get_output_dir()
	paper_id = ArxivPaperId(arxiv_paper_id)

	async def run_workflow():
		async with aclosing(
			generate_blog_post.execute(
				arxiv_paper_id=paper_id,
				output_dir=output_dir,
				auth_user=auth_user,
			)
		) as iterator:
			async for chunk in iterator:
				if chunk.type == 'intermediate':
					yield ServerSentEvent(data=chunk.to_json_string())
				elif chunk.type == 'complete':
					yield ServerSentEvent(data=chunk.to_json_string())
					return
				elif chunk.type == 'error':
					yield ServerSentEvent(data=chunk.to_json_string())
					return

	return EventSourceResponse(run_workflow(), ping=10)


@router.post('/{paper_id}/rag/text', response_model=RagSearchTextResponseSchema)
async def rag_search_text(
	response: Response,
	paper_id: Annotated[str, Path(description='The paper ID')],
	body: RagSearchRequestSchema,
	use_case: Annotated[RagSearchTextUseCase, Depends(get_rag_search_text_use_case)],
	assets: Annotated[PrivatePdfBlogAssets, Depends(get_private_pdf_blog_assets)],
	user_id: Annotated[uuid.UUID | None, Depends(get_optional_user_id)] = None,
) -> RagSearchTextResponseSchema:
	owned = await assets.find_owned_result(paper_id, UserId(user_id) if user_id else None)
	if owned:
		response.headers['Cache-Control'] = 'private, no-store'
	result = await use_case.execute(
		paper_id=paper_id,
		query=body.query,
		limit=body.limit,
		revision=assets.revision(owned[1]) if owned else None,
	)
	return RagSearchTextResponseSchema.from_result(result)


@router.post('/{paper_id}/rag/image', response_model=RagSearchImageResponseSchema)
async def rag_search_image(
	response: Response,
	paper_id: Annotated[str, Path(description='The paper ID')],
	body: RagSearchRequestSchema,
	use_case: Annotated[RagSearchImageUseCase, Depends(get_rag_search_image_use_case)],
	assets: Annotated[PrivatePdfBlogAssets, Depends(get_private_pdf_blog_assets)],
	user_id: Annotated[uuid.UUID | None, Depends(get_optional_user_id)] = None,
) -> RagSearchImageResponseSchema:
	owned = await assets.find_owned_result(paper_id, UserId(user_id) if user_id else None)
	if owned:
		response.headers['Cache-Control'] = 'private, no-store'
	result = await use_case.execute(
		paper_id=paper_id,
		query=body.query,
		limit=body.limit,
		revision=assets.revision(owned[1]) if owned else None,
	)
	if owned:
		result = result.model_copy(
			update={
				'items': [
					item.model_copy(
						update={'image_url': await assets.sign_figures(item.image_url, owned[1])}
					)
					for item in result.items
				]
			}
		)
	return RagSearchImageResponseSchema.from_result(result)


@router.get('/{paper_id}', response_model=BlogPostResponseSchema)
async def get_blog(
	response: Response,
	paper_id: Annotated[str, Path(description='The paper ID')],
	get_blog_post: Annotated[GetBlogPostUseCase, Depends(get_get_blog_post)],
	assets: Annotated[PrivatePdfBlogAssets, Depends(get_private_pdf_blog_assets)],
	user_id: Annotated[uuid.UUID | None, Depends(get_optional_user_id)] = None,
) -> BlogPostResponseSchema:
	blog_post = await get_blog_post.execute(paper_id=paper_id)
	if blog_post is None:
		raise HTTPException(status_code=404, detail=f'Blog post for {paper_id} not found.')
	# PDF posts are private: only the owner can view them.
	# Return 404 (not 403) to avoid leaking the existence of private posts.
	if blog_post.source_type.is_pdf and blog_post.user_id != (UserId(user_id) if user_id else None):
		raise HTTPException(status_code=404, detail=f'Blog post for {paper_id} not found.')
	if blog_post.source_type.is_pdf:
		response.headers['Cache-Control'] = 'private, no-store'
		owned = await assets.find_owned_result(paper_id, UserId(user_id) if user_id else None)
		if owned:
			pdf, job = owned
			blog_post.source_url = await assets.sign_original(pdf)
			blog_post.content = await assets.sign_figures(blog_post.content, job)
	return BlogPostResponseSchema.from_entity(blog_post)


@router.post('/pdf', response_model=BlogPostResponseSchema)
async def generate_blog_from_pdf(
	file: Annotated[UploadFile, File(description='PDF file of the paper')],
	generate_blog_post_from_pdf: Annotated[
		GenerateBlogPostFromPdfUseCase, Depends(get_generate_blog_post_from_pdf)
	],
	auth_user: Annotated[AuthUser, Depends(get_required_auth_user)],
) -> BlogPostResponseSchema:
	if not file.filename or not file.filename.lower().endswith('.pdf'):
		raise HTTPException(status_code=400, detail='Uploaded file must be a PDF.')

	tmp = tempfile.NamedTemporaryFile(suffix='.pdf', delete=False)
	pdf_path = FilePath(tmp.name)
	try:
		await _spool_to_disk(file, tmp)

		blog_post = await generate_blog_post_from_pdf.execute(
			pdf_path=pdf_path, auth_user=auth_user
		)
		return BlogPostResponseSchema.from_entity(blog_post)
	finally:
		pdf_path.unlink(missing_ok=True)


@router.post('/pdf/stream', response_class=EventSourceResponse)
async def generate_blog_from_pdf_stream(
	file: Annotated[UploadFile, File(description='PDF file of the paper')],
	generate_blog_post_from_pdf: Annotated[
		GenerateBlogPostFromPdfSSEUseCase, Depends(get_sse_generate_blog_post_from_pdf)
	],
	auth_user: Annotated[AuthUser, Depends(get_required_auth_user)],
) -> EventSourceResponse:
	if not file.filename or not file.filename.lower().endswith('.pdf'):
		raise HTTPException(status_code=400, detail='Uploaded file must be a PDF.')

	tmp = tempfile.NamedTemporaryFile(suffix='.pdf', delete=False)
	pdf_path = FilePath(tmp.name)
	await _spool_to_disk(file, tmp)

	async def run_workflow():
		try:
			async with aclosing(
				generate_blog_post_from_pdf.execute(pdf_path=pdf_path, auth_user=auth_user)
			) as iterator:
				async for chunk in iterator:
					if chunk.type == 'intermediate':
						yield ServerSentEvent(data=chunk.to_json_string())
					elif chunk.type == 'complete':
						yield ServerSentEvent(data=chunk.to_json_string())
						return
					elif chunk.type == 'error':
						yield ServerSentEvent(data=chunk.to_json_string())
						return
		finally:
			pdf_path.unlink(missing_ok=True)

	return EventSourceResponse(run_workflow(), ping=10)
