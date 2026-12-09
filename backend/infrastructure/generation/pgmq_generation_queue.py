from typing import ClassVar

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from domain.gateways import GenerationMessage, IGenerationQueue


class PgmqGenerationQueue(IGenerationQueue):
	"""Supabase Queues (PGMQ) in the same Postgres session, so sending joins the transaction."""

	QUEUE_NAME: ClassVar[str] = 'generation'

	def __init__(self, session: AsyncSession):
		self._session = session

	async def send(self, message: GenerationMessage) -> int:
		result = await self._session.execute(
			text('SELECT pgmq.send(:queue_name, CAST(:message AS jsonb))'),
			{'queue_name': self.QUEUE_NAME, 'message': message.model_dump_json()},
		)
		return result.scalar_one()
