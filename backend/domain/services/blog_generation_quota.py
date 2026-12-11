from datetime import UTC, datetime

from domain.errors import GenerationLimitExceededError
from domain.value_objects.usage_limit import UsageLimit


class BlogGenerationQuota:
	"""Apply the same UTC monthly limit to every generation entry point."""

	@staticmethod
	def month_start(admitted_at: datetime) -> datetime:
		return admitted_at.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)

	@staticmethod
	def ensure_slot_available(limit: UsageLimit, occupied_slots: int) -> None:
		if limit.value is not None and limit.is_exceeded(occupied_slots):
			raise GenerationLimitExceededError(monthly_count=occupied_slots, limit=limit.value)
