from datetime import timedelta
from typing import ClassVar

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from domain.gateways import GenerationMessage, IGenerationQueue, ReceivedGenerationMessage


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

	async def read(self, visibility_timeout: timedelta) -> ReceivedGenerationMessage | None:
		result = await self._session.execute(
			text(
				'SELECT msg_id, read_ct, message'
				' FROM pgmq.read(CAST(:queue_name AS text), CAST(:vt AS integer), 1)'
			),
			{'queue_name': self.QUEUE_NAME, 'vt': int(visibility_timeout.total_seconds())},
		)
		# qty = 1: at most one row.
		row = result.one_or_none()
		if row is None:
			return None
		return ReceivedGenerationMessage(
			msg_id=row.msg_id,
			read_ct=row.read_ct,
			message=GenerationMessage.model_validate(row.message),
		)

	async def hide(self, msg_id: int, visibility_timeout: timedelta) -> None:
		await self._session.execute(
			text(
				'SELECT pgmq.set_vt(CAST(:queue_name AS text), CAST(:msg_id AS bigint),'
				' CAST(:vt AS integer))'
			),
			{
				'queue_name': self.QUEUE_NAME,
				'msg_id': msg_id,
				'vt': int(visibility_timeout.total_seconds()),
			},
		)

	async def delete(self, msg_id: int) -> None:
		await self._session.execute(
			text('SELECT pgmq.delete(CAST(:queue_name AS text), CAST(:msg_id AS bigint))'),
			{'queue_name': self.QUEUE_NAME, 'msg_id': msg_id},
		)
