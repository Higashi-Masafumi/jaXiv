import uuid
from collections.abc import AsyncIterator
from types import TracebackType
from typing import Self
from unittest.mock import ANY, AsyncMock, create_autospec

import pytest

from application.chat_events import ChatStreamEvent, MessageStopEvent
from application.services.private_pdf_blog_assets import PrivatePdfBlogAssets
from application.unit_of_works.chat_thread_unit_of_work import ChatThreadUnitOfWork
from application.usecase.chat_with_paper import MAX_TOOL_ROUNDS, ChatWithPaperUseCase
from application.usecase.rag_search_image import RagSearchImageUseCase
from application.usecase.rag_search_text import (
	RagSearchTextResult,
	RagSearchTextUseCase,
	RagTextHit,
)
from domain.entities.auth_user import AuthUser
from domain.entities.chat import ChatMessage, ChatThread, TextBlock, ToolResultBlock
from domain.entities.document_chunk import DocumentTextChunk
from domain.gateways import IQueryEmbeddingGateway
from domain.gateways.i_chat_llm_gateway import (
	IChatLLMGateway,
	LLMStreamEvent,
	LLMTextDelta,
	LLMToolUse,
	ToolDefinition,
)
from domain.repositories import IChatThreadRepository, IUsageRepository
from domain.repositories.i_text_chunk_repository import ITextChunkRepository
from domain.value_objects.arxiv_paper_id import ArxivPaperId
from domain.value_objects.embedding import Embedding
from domain.value_objects.usage_limit import UsageLimit
from domain.value_objects.user_id import UserId

PAPER_ID = '2602.15922'


class ScriptedLLM(IChatLLMGateway):
	"""検索が許されている間は検索を返し、禁止されたら本文を返す LLM。"""

	def __init__(self, searches: list[list[str]]) -> None:
		self.searches = searches
		self.allowed: list[bool] = []

	async def stream(
		self,
		messages: list[ChatMessage],
		tools: list[ToolDefinition],
		system_prompt: str,
		*,
		allow_function_calls: bool = True,
	) -> AsyncIterator[LLMStreamEvent]:
		self.allowed.append(allow_function_calls)
		round_index = len(self.allowed) - 1
		if allow_function_calls and round_index < len(self.searches):
			yield LLMToolUse(
				id=f'call-{round_index}',
				name='textSearch',
				input={'queries': self.searches[round_index]},
			)
			return
		yield LLMTextDelta(text='回答')


class InMemoryChatThreadUnitOfWork(ChatThreadUnitOfWork):
	def __init__(self) -> None:
		self.repository = create_autospec(IChatThreadRepository, instance=True)
		self.repository.create.side_effect = lambda paper_id, user_id: ChatThread(
			paper_id=paper_id, user_id=user_id
		)

	@property
	def chat_thread_repository(self) -> IChatThreadRepository:
		return self.repository

	async def __aenter__(self) -> Self:
		return self

	async def __aexit__(
		self,
		exc_type: type[BaseException] | None,
		exc_value: BaseException | None,
		traceback: TracebackType | None,
	) -> None:
		return None


async def run_chat(
	llm: ScriptedLLM,
) -> tuple[list[ChatStreamEvent], ChatThread, AsyncMock]:
	uow = InMemoryChatThreadUnitOfWork()
	rag_text = create_autospec(RagSearchTextUseCase, instance=True)
	rag_text.execute.return_value = RagSearchTextResult(
		chunks=[RagTextHit(text='evidence', page_number=3)]
	)
	usage = create_autospec(IUsageRepository, instance=True)
	usage.get_chat_daily_limit.return_value = UsageLimit.unlimited()
	use_case = ChatWithPaperUseCase(
		llm=llm,
		thread_uow=uow,
		rag_text=rag_text,
		rag_image=create_autospec(RagSearchImageUseCase, instance=True),
		usage_repository=usage,
	)
	user = AuthUser.model_validate({'user_id': str(uuid.uuid4()), 'role': 'paid'})
	events = [event async for event in use_case.execute(PAPER_ID, '質問', None, user)]
	(saved,) = uow.repository.update.await_args.args
	return events, saved, rag_text.execute


@pytest.mark.anyio
async def test_batched_search_answers_without_final_call() -> None:
	llm = ScriptedLLM(searches=[['method overview', 'main results']])

	events, thread, search = await run_chat(llm)

	assert llm.allowed == [True, True]
	search.assert_awaited_once_with(
		PAPER_ID,
		['method overview', 'main results'],
		reader=ANY,
		limit=ChatWithPaperUseCase.SEARCH_RESULTS_PER_QUERY,
	)
	# messages[1] は検索、messages[2] はその結果、messages[3] が回答。
	(result,) = thread.messages[2].content
	assert isinstance(result, ToolResultBlock)
	assert result.content['chunks'][0]['text'] == 'evidence'
	assert thread.messages[3].content == [TextBlock(text='回答')]
	assert events[-1] == MessageStopEvent()


@pytest.mark.anyio
async def test_search_limit_ends_with_function_calls_disabled() -> None:
	llm = ScriptedLLM(searches=[['q']] * (MAX_TOOL_ROUNDS + 1))

	events, thread, search = await run_chat(llm)

	assert llm.allowed == [True] * MAX_TOOL_ROUNDS + [False]
	assert search.await_count == MAX_TOOL_ROUNDS
	assert thread.messages[-1].content == [TextBlock(text='回答')]
	assert events[-1] == MessageStopEvent()


@pytest.mark.anyio
async def test_text_search_merges_queries_without_duplicates() -> None:
	paper_id = ArxivPaperId(root=PAPER_ID)
	shared = DocumentTextChunk(
		chunk_type='text',
		paper_id=paper_id,
		text='shared',
		page_number=1,
		embeddings=Embedding([0.0]),
	)
	only_second = shared.model_copy(update={'text': 'second', 'page_number': 2})
	embedding = create_autospec(IQueryEmbeddingGateway, instance=True)
	embedding.embed_query.side_effect = lambda query, kind: Embedding([float(len(query))])
	repository = create_autospec(ITextChunkRepository, instance=True)
	repository.query.side_effect = lambda paper_id, emb, limit, revision: (
		[shared] if emb.root == [1.0] else [shared, only_second]
	)
	assets = create_autospec(PrivatePdfBlogAssets, instance=True)
	assets.find_published_blog_for_reader.return_value = None

	result = await RagSearchTextUseCase(embedding, repository, assets).execute(
		PAPER_ID, ['a', 'bb'], reader=UserId(uuid.uuid4()), limit=8
	)

	assert result.chunks == [
		RagTextHit(text='shared', page_number=1),
		RagTextHit(text='second', page_number=2),
	]
	assert assets.find_published_blog_for_reader.await_count == 1
	assert all(call.kwargs['limit'] == 8 for call in repository.query.await_args_list)
