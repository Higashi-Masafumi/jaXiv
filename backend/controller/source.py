from typing import Annotated

from fastapi import APIRouter, Depends

from controller.schemas.source import SourceResponseSchema
from infrastructure.dependencies import get_source_commit

router = APIRouter(prefix='/api/v1/source', tags=['source'])


@router.get('', response_model=SourceResponseSchema)
async def get_source(
	commit: Annotated[str | None, Depends(get_source_commit)],
) -> SourceResponseSchema:
	"""The commit the running backend was built from, so anyone can get its source (AGPL-3.0)."""
	return SourceResponseSchema(commit=commit)
