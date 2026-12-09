from logging import getLogger

from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import HTTPException
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp

from domain.errors import (
	DomainBadRequestError,
	DomainExhaustedError,
	DomainNotFoundError,
	DomainUnauthorizedError,
	DomainUnexpectedError,
	GenerationKindDisabledError,
	GenerationLimitExceededError,
	PdfProcessingError,
	PdfTooLargeError,
	UploadedPdfRejectedError,
)


class ExceptionHandler(BaseHTTPMiddleware):
	def __init__(self, app: ASGIApp) -> None:
		self.logger = getLogger(__name__)
		super().__init__(app)

	async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
		try:
			return await call_next(request)
		except GenerationLimitExceededError as e:
			self.logger.error(f'GenerationLimitExceededError: {e.detail}')
			exc = HTTPException(
				status_code=429,
				detail={'reason': 'limit_exceeded', 'monthly': e.monthly_count},
			)
		except GenerationKindDisabledError as e:
			self.logger.error(f'GenerationKindDisabledError: {e.kind}')
			exc = HTTPException(status_code=503, detail={'reason': 'kind_disabled', 'kind': e.kind})
		except PdfProcessingError as e:
			self.logger.error(f'PdfProcessingError: {e.detail}')
			exc = HTTPException(status_code=502, detail=e.detail)
		except PdfTooLargeError as e:
			self.logger.error(f'PdfTooLargeError: {e.detail}')
			exc = HTTPException(status_code=413, detail={'reason': e.reason})
		except UploadedPdfRejectedError as e:
			self.logger.error(f'UploadedPdfRejectedError: {e.detail}')
			exc = HTTPException(status_code=400, detail={'reason': e.reason})
		except DomainBadRequestError as e:
			self.logger.error(f'DomainBadRequestError: {e.detail}')
			exc = HTTPException(status_code=400, detail=e.detail)
		except DomainNotFoundError as e:
			self.logger.error(f'DomainNotFoundError: {e.detail}')
			exc = HTTPException(status_code=404, detail=e.detail)
		except DomainExhaustedError as e:
			self.logger.error(f'DomainExhaustedError: {e.detail}')
			exc = HTTPException(status_code=403, detail=e.detail)
		except DomainUnauthorizedError as e:
			self.logger.error(f'DomainUnauthorizedError: {e.detail}')
			exc = HTTPException(status_code=401, detail=e.detail)
		except DomainUnexpectedError as e:
			self.logger.error(f'DomainUnexpectedError: {e.detail}')
			exc = HTTPException(status_code=500, detail=e.detail)
		except Exception as e:
			self.logger.error(f'Unexpected error: {e}')
			exc = HTTPException(status_code=500, detail='Unexpected error')
		return await http_exception_handler(request, exc)
