from abc import ABC
from types import TracebackType
from typing import Self

from anyio import CancelScope
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class SqlAlchemyUnitOfWorkBase(ABC):
	def __init__(
		self,
		session_factory: async_sessionmaker[AsyncSession],
	):
		self._session_factory = session_factory
		self._session: AsyncSession

	async def __aenter__(self) -> Self:
		self._session = self._session_factory()
		return self

	async def __aexit__(
		self,
		exc_type: type[BaseException] | None,
		exc_value: BaseException | None,
		traceback: TracebackType | None,
	) -> None:
		try:
			if exc_type is None:
				await self._session.commit()
		finally:
			# Closing rolls back any open transaction, including on SSE disconnect.
			with CancelScope(shield=True):
				await self._session.close()
