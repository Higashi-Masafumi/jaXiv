from typing import ClassVar

from pydantic import ConfigDict, RootModel, StrictStr, field_validator

from domain.errors import DomainError


class InvalidLanguageCodeError(DomainError):
	"""Raised when a language code is empty."""

	def __init__(self, value: str):
		super().__init__(f'Invalid language code: {value!r}')
		self.value = value


class LanguageCode(RootModel[StrictStr]):
	"""Language of a generated output, e.g. ``ja``."""

	JAPANESE: ClassVar[str] = 'ja'

	model_config = ConfigDict(frozen=True)

	@field_validator('root')
	@classmethod
	def validate_language_code(cls, v: str) -> str:
		if not v.strip():
			raise InvalidLanguageCodeError(v)
		return v

	def __str__(self) -> str:
		return self.root
