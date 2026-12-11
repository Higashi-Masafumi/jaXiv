from datetime import UTC, datetime

from pydantic import BaseModel

from domain.entities.auth_user import AuthUser
from domain.services.blog_generation_quota import BlogGenerationQuota
from domain.repositories import IBlogPostRepository, IGenerationJobRepository, IUsageRepository


class GenerationCount(BaseModel):
	monthly: int
	total: int
	limit: int | None  # None means unlimited


class GetMyGenerationCountUseCase:
	def __init__(
		self,
		blog_post_repository: IBlogPostRepository,
		usage_repository: IUsageRepository,
		generation_jobs: IGenerationJobRepository,
	):
		self._repo = blog_post_repository
		self._usage_repo = usage_repository
		self._generation_jobs = generation_jobs

	async def execute(self, auth_user: AuthUser) -> GenerationCount:
		month_start = BlogGenerationQuota.month_start(datetime.now(UTC))
		limit = await self._usage_repo.get_blog_monthly_limit(auth_user)
		monthly = await self._generation_jobs.count_monthly_slots_since(
			auth_user.user_id, since=month_start
		)
		total = await self._repo.count_generated_by_user(auth_user.user_id)
		return GenerationCount(monthly=monthly, total=total, limit=limit.value)
