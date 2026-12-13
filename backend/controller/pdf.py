import tempfile
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Path as PathParam, Query, Response, UploadFile

from application.usecase import (
	GetMyUploadedPdfUseCase,
	ListMyUploadedPdfsUseCase,
	RegisterUploadedPdfUseCase,
	RequestGenerationUseCase,
)
from controller.schemas.generation import (
	GenerationDetailSchema,
	GenerationRequestSchema,
	LayoutTranslationDownload,
)
from controller.schemas.uploaded_pdf import (
	PaginatedUploadedPdfResponseSchema,
	UploadedPdfDetailResponseSchema,
	UploadedPdfPathParams,
	UploadedPdfResponseSchema,
)
from domain.entities import AuthUser, UploadedPdf
from domain.value_objects import GenerationKind, UserId
from infrastructure.dependencies import (
	get_enabled_generation_kinds,
	get_get_my_uploaded_pdf,
	get_list_my_uploaded_pdfs,
	get_register_uploaded_pdf,
	get_request_generation,
	get_required_auth_user,
	get_required_user_id,
)
from libs import DOWNLOAD_CHUNK_SIZE

router = APIRouter(prefix='/api/v1/pdfs')


@router.post('', status_code=201, response_model=UploadedPdfResponseSchema)
async def register_pdf(
	file: Annotated[UploadFile, File(description='PDF file to register')],
	user_id: Annotated[uuid.UUID, Depends(get_required_user_id)],
	register_uploaded_pdf: Annotated[
		RegisterUploadedPdfUseCase, Depends(get_register_uploaded_pdf)
	],
) -> UploadedPdfResponseSchema:
	with tempfile.TemporaryDirectory() as tmp_dir:
		file_path = Path(tmp_dir) / UploadedPdf.DEFAULT_FILE_NAME
		byte_size = 0
		with file_path.open('wb') as dest:
			# Stop one chunk past the limit: the size check only needs to know it was exceeded.
			while byte_size <= UploadedPdf.MAX_BYTES and (
				chunk := await file.read(DOWNLOAD_CHUNK_SIZE)
			):
				dest.write(chunk)
				byte_size += len(chunk)
		uploaded_pdf = await register_uploaded_pdf.execute(
			owner_id=UserId(user_id),
			file_name=file.filename or UploadedPdf.DEFAULT_FILE_NAME,
			file_path=file_path,
			byte_size=byte_size,
		)
	return UploadedPdfResponseSchema.from_entity(uploaded_pdf)


@router.get('', response_model=PaginatedUploadedPdfResponseSchema)
async def list_my_pdfs(
	user_id: Annotated[uuid.UUID, Depends(get_required_user_id)],
	list_my_uploaded_pdfs: Annotated[ListMyUploadedPdfsUseCase, Depends(get_list_my_uploaded_pdfs)],
	page: Annotated[int, Query(ge=1, description='Page number (1-based)')] = 1,
	page_size: Annotated[int, Query(ge=1, le=100, description='Items per page')] = 20,
) -> PaginatedUploadedPdfResponseSchema:
	result = await list_my_uploaded_pdfs.execute(
		owner_id=UserId(user_id), page=page, page_size=page_size
	)
	return PaginatedUploadedPdfResponseSchema.from_result(result)


@router.get('/{pdf_id}', response_model=UploadedPdfDetailResponseSchema)
async def get_my_pdf(
	path_params: Annotated[UploadedPdfPathParams, PathParam()],
	user_id: Annotated[uuid.UUID, Depends(get_required_user_id)],
	get_my_uploaded_pdf: Annotated[GetMyUploadedPdfUseCase, Depends(get_get_my_uploaded_pdf)],
	enabled_kinds: Annotated[frozenset[GenerationKind], Depends(get_enabled_generation_kinds)],
) -> UploadedPdfDetailResponseSchema:
	result = await get_my_uploaded_pdf.execute(pdf_id=path_params.pdf_id, owner_id=UserId(user_id))
	return UploadedPdfDetailResponseSchema.from_result(result, enabled_kinds)


@router.get(
	'/{pdf_id}/artifacts/layout_translation/download',
	responses={404: {'description': 'PDF or completed translation not found'}},
)
async def download_layout_translation(
	path_params: Annotated[UploadedPdfPathParams, PathParam()],
	user_id: Annotated[uuid.UUID, Depends(get_required_user_id)],
	get_my_uploaded_pdf: Annotated[GetMyUploadedPdfUseCase, Depends(get_get_my_uploaded_pdf)],
) -> LayoutTranslationDownload:
	result = await get_my_uploaded_pdf.download_translation(
		pdf_id=path_params.pdf_id, owner_id=UserId(user_id)
	)
	return LayoutTranslationDownload(url=result.url)


@router.post(
	'/{pdf_id}/jobs',
	status_code=202,
	response_model=GenerationDetailSchema,
	responses={200: {'model': GenerationDetailSchema, 'description': 'Already finished'}},
)
async def request_generation(
	path_params: Annotated[UploadedPdfPathParams, PathParam()],
	body: GenerationRequestSchema,
	auth_user: Annotated[AuthUser, Depends(get_required_auth_user)],
	request_generation: Annotated[RequestGenerationUseCase, Depends(get_request_generation)],
	response: Response,
) -> GenerationDetailSchema:
	"""Request a generation: 202 while it waits or runs, 200 once it has succeeded or failed."""
	view = await request_generation.execute(
		auth_user=auth_user,
		pdf_id=path_params.pdf_id,
		kind=body.kind,
		retry_failed=body.retry_failed,
	)
	if not view.state.job.is_in_progress:
		response.status_code = 200
	return GenerationDetailSchema.from_view(view.state.job.kind, view)
