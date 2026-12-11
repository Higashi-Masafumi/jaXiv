import re
import uuid
from typing import ClassVar

from pydantic import BaseModel, ConfigDict


class BlogGenerationAttempt(BaseModel):
	"""Identifies one attempt's search index and private figure files."""

	model_config = ConfigDict(frozen=True)

	FIGURE_REFERENCE: ClassVar[re.Pattern[str]] = re.compile(
		r'https://private-figure\.invalid/([0-9]+)\.png\b'
	)

	job_id: uuid.UUID
	attempt: int

	@property
	def index_revision(self) -> str:
		return f'{self.job_id}/{self.attempt}'

	def figure_object_key(self, position: int) -> str:
		return f'blog-figures/{self.job_id}/{self.attempt}/{position}.png'

	@staticmethod
	def figure_reference(position: int) -> str:
		return f'https://private-figure.invalid/{position}.png'
