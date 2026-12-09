import tempfile
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Path as PathParam, Query, UploadFile

from application.usecase import (
	GetMyUploadedPdfUseCase,
	ListMyUploadedPdfsUseCase,
	RegisterUploadedPdfUseCase,
)
from controller.schemas.uploaded_pdf import (
	PaginatedUploadedPdfResponseSchema,
	UploadedPdfDetailResponseSchema,
	UploadedPdfResponseSchema,
)
from domain.entities import UploadedPdf
from domain.errors import UploadedPdfNotFoundError
from domain.value_objects import PdfPaperId, UserId
from domain.value_objects.pdf_paper_id import InvalidPdfPaperIdError
from infrastructure.dependencies import (
	get_get_my_uploaded_pdf,
	get_list_my_uploaded_pdfs,
	get_register_uploaded_pdf,
	get_required_user_id,
)
from libs import DOWNLOAD_CHUNK_SIZE

router = APIRouter(prefix='/api/v1/pdfs')


# Spool name of the upload, and the display name when the client sends none.
DEFAULT_FILE_NAME = 'upload.pdf'


@router.post('', status_code=201, response_model=UploadedPdfResponseSchema)
async def register_pdf(
	file: Annotated[UploadFile, File(description='PDF file to register')],
	user_id: Annotated[uuid.UUID, Depends(get_required_user_id)],
	register_uploaded_pdf: Annotated[
		RegisterUploadedPdfUseCase, Depends(get_register_uploaded_pdf)
	],
) -> UploadedPdfResponseSchema:
	with tempfile.TemporaryDirectory() as tmp_dir:
		file_path = Path(tmp_dir) / DEFAULT_FILE_NAME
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
			file_name=file.filename or DEFAULT_FILE_NAME,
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
	pdf_id: Annotated[str, PathParam(description='PdfPaperId of the uploaded PDF')],
	user_id: Annotated[uuid.UUID, Depends(get_required_user_id)],
	get_my_uploaded_pdf: Annotated[GetMyUploadedPdfUseCase, Depends(get_get_my_uploaded_pdf)],
) -> UploadedPdfDetailResponseSchema:
	# A malformed ID cannot name anyone's PDF, so it is reported like a missing one.
	try:
		parsed_pdf_id = PdfPaperId(pdf_id)
	except InvalidPdfPaperIdError as e:
		raise UploadedPdfNotFoundError(pdf_id) from e
	result = await get_my_uploaded_pdf.execute(pdf_id=parsed_pdf_id, owner_id=UserId(user_id))
	return UploadedPdfDetailResponseSchema.from_result(result)
