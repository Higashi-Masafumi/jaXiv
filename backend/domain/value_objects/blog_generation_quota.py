from datetime import UTC, datetime

from pydantic import AwareDatetime, BaseModel, ConfigDict

from domain.errors import GenerationLimitExceededError
from domain.value_objects.usage_limit import UsageLimit


class BlogGenerationQuota(BaseModel):
	"""Monthly admission rules anchored to the time the request is accepted."""

	model_config = ConfigDict(frozen=True)

	admitted_at: AwareDatetime
	limit: UsageLimit

	@property
	def month_start(self) -> datetime:
		return self.admitted_at.astimezone(UTC).replace(
			day=1, hour=0, minute=0, second=0, microsecond=0
		)

	def ensure_slot_available(self, occupied_slots: int) -> None:
		if self.limit.value is not None and self.limit.is_exceeded(occupied_slots):
			raise GenerationLimitExceededError(monthly_count=occupied_slots, limit=self.limit.value)
