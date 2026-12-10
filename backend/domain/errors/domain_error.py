from domain.errors._base import (
	DomainBadRequestError,
	DomainError,
	DomainExhaustedError,
	DomainNotFoundError,
	DomainUnexpectedError,
)


class ArxivPaperNotFoundError(DomainNotFoundError):
	"""Raised when an arXiv paper cannot be found."""

	def __init__(self, paper_id: str):
		super().__init__(f'ArXiv paper not found: {paper_id}')
		self.paper_id = paper_id


class TexFileNotFoundError(DomainNotFoundError):
	"""Raised when no tex file is found in the source directory."""

	def __init__(self, source_directory: str, detail: str = ''):
		message = f'No tex file found in: {source_directory}'
		if detail:
			message += f' ({detail})'
		super().__init__(message)
		self.source_directory = source_directory


class TranslationFailedError(DomainUnexpectedError):
	"""Raised when the remote tex_translation service fails to translate."""

	def __init__(self, detail: str = ''):
		super().__init__(f'Translation failed: {detail}')
		self.detail = detail


class LatexCompilationTimeoutError(DomainUnexpectedError):
	"""Raised when LaTeX compilation in the remote tex_translation service times out."""

	def __init__(self, target_file: str):
		super().__init__(f'Timeout compiling {target_file}')
		self.target_file = target_file


class PdfProcessingError(DomainUnexpectedError):
	"""Raised when PDF figure extraction or processing fails."""

	def __init__(self, detail: str = ''):
		super().__init__(f'PDF processing failed: {detail}')
		self.detail = detail


class GenerationLimitExceededError(DomainExhaustedError):
	"""Raised when a user exceeds their monthly blog generation limit."""

	def __init__(self, monthly_count: int, limit: int):
		super().__init__(f'Monthly generation limit exceeded: {monthly_count}/{limit}')
		self.monthly_count = monthly_count
		self.limit = limit


class ChatLimitExceededError(DomainExhaustedError):
	"""Raised when a user exceeds their daily chat message limit."""

	def __init__(self, daily_count: int, limit: int):
		super().__init__(f'Daily chat limit exceeded: {daily_count}/{limit}')
		self.daily_count = daily_count
		self.limit = limit


class ChatThreadNotFoundError(DomainNotFoundError):
	def __init__(self, thread_id: str):
		super().__init__(f'Chat thread not found: {thread_id}')
		self.thread_id = thread_id


class InvalidStripeSignatureError(DomainBadRequestError):
	"""Raised when Stripe webhook signature verification fails."""

	def __init__(self, detail: str = ''):
		super().__init__(f'Invalid Stripe signature: {detail}')


class EmailDeliveryError(DomainUnexpectedError):
	"""Raised when an email provider rejects or fails a send."""

	def __init__(self, detail: str = ''):
		super().__init__(f'Email delivery failed: {detail}')


class UploadedPdfRejectedError(DomainBadRequestError):
	"""Raised when an uploaded file cannot be registered as a source PDF.

	``reason`` tells the client which rule the file broke.
	"""

	reason: str = 'rejected'

	def __init__(self, detail: str = ''):
		super().__init__(detail or f'Uploaded PDF rejected: {self.reason}')


class NotAPdfError(UploadedPdfRejectedError):
	"""Raised when the uploaded file is not a PDF."""

	reason = 'not_pdf'


class CorruptedPdfError(UploadedPdfRejectedError):
	"""Raised when the uploaded PDF cannot be read."""

	reason = 'corrupted'


class EncryptedPdfError(UploadedPdfRejectedError):
	"""Raised when the uploaded PDF needs a password to open."""

	reason = 'encrypted'


class PdfTooLargeError(UploadedPdfRejectedError):
	"""Raised when the uploaded PDF exceeds the size limit."""

	reason = 'too_large'


class UploadedPdfNotFoundError(DomainNotFoundError):
	"""Raised when an uploaded PDF does not exist or belongs to another user."""

	def __init__(self, pdf_id: str):
		super().__init__(f'Uploaded PDF not found: {pdf_id}')
		self.pdf_id = pdf_id


class GenerationKindDisabledError(DomainError):
	"""Raised when no worker handles the requested generation kind yet."""

	def __init__(self, kind: str):
		super().__init__(f'Generation kind is not available: {kind}')
		self.kind = kind


class GenerationFailedError(DomainError):
	"""A generation attempt failed; ``code`` classifies it and ``user_message`` explains it."""

	def __init__(self, code: str, user_message: str):
		super().__init__(f'Generation failed ({code}): {user_message}')
		self.code = code
		self.user_message = user_message


class RetryableGenerationError(GenerationFailedError):
	"""A transient failure: the same generation may succeed on another attempt."""


class PermanentGenerationError(GenerationFailedError):
	"""A failure another attempt cannot fix, such as unusable input."""


class GenerationAttemptSupersededError(DomainError):
	"""Raised when an attempt no longer owns its generation: a later delivery took it over, or
	it already finished. The attempt must stop without changing anything."""

	def __init__(self, generation_id: str, attempt: int):
		super().__init__(f'Attempt {attempt} of generation {generation_id} was superseded')
		self.generation_id = generation_id
		self.attempt = attempt
