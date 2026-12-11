from datetime import UTC, datetime

from domain.entities import AuthUser
from domain.errors import GenerationLimitExceededError
from domain.repositories import IGenerationJobRepository, IUsageRepository


class GenerationQuota:
	"""Check admission against the slots shared by queued and immediate generation."""

	def __init__(self, usage: IUsageRepository):
		self._usage = usage

	async def reserve(self, jobs: IGenerationJobRepository, user: AuthUser) -> datetime:
		await jobs.lock_user_admission(user.user_id)
		admitted_at = datetime.now(UTC)
		await self.ensure_capacity(jobs, user, admitted_at)
		return admitted_at

	async def ensure_capacity(
		self, jobs: IGenerationJobRepository, user: AuthUser, admitted_at: datetime
	) -> None:
		"""Check capacity while the caller holds the user's admission lock."""
		month_start = admitted_at.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
		count = await jobs.count_monthly_slots_since(user.user_id, month_start)
		limit = await self._usage.get_blog_monthly_limit(user)
		if limit.is_exceeded(count):
			raise GenerationLimitExceededError(monthly_count=count, limit=limit.value or 0)
