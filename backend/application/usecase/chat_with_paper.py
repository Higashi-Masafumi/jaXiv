"""Agentic chat use case: routes user messages to Gemini with RAG tool support.

Anthropic Messages API 互換の content-block モデルで messages を扱う。
- assistant ターンは text と tool_use ブロックを **順序付きで** 1 メッセージにまとめる
- tool_result は **role='user'** メッセージの content に置く（Anthropic 形式）
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from logging import getLogger
from typing import ClassVar

from application.chat_events import (
	BlockDeltaEvent,
	BlockStartEvent,
	BlockStopEvent,
	ChatStreamEvent,
	ErrorEvent,
	MessageStartEvent,
	MessageStopEvent,
	TextDelta,
	ThreadIdEvent,
)
from application.unit_of_works.chat_thread_unit_of_work import ChatThreadUnitOfWork
from domain.entities.auth_user import AuthUser
from domain.entities.chat import (
	ChatMessage,
	ContentBlock,
	TextBlock,
	ToolResultBlock,
	ToolUseBlock,
)
from domain.errors.domain_error import ChatLimitExceededError, ChatThreadNotFoundError
from domain.gateways.i_chat_llm_gateway import (
	IChatLLMGateway,
	LLMTextDelta,
	LLMToolUse,
	ToolDefinition,
)
from domain.repositories import IUsageRepository

from .rag_search_image import RagSearchImageUseCase
from .rag_search_text import RagSearchTextUseCase

SYSTEM_PROMPT = """\
あなたは論文の内容についての質問に答えるアシスタントです。
論文内容を検索するツールを使用して事実に基づいた正確な回答を行なってください。

検索ツールの使い方:
- 検索は埋め込みによる意味検索です。引用符・OR・ページ番号などの検索演算子は効かないので、探したい内容を英語の自然な文で書いてください。
- 回答に必要な観点を最初に洗い出し、観点ごとの検索を 1 回の応答でまとめて呼び出してください。
- 検索結果で答えられるなら、追加の検索をせずに回答してください。追加の検索は、結果に答えがないときに言い換えて 1 回だけ行ってください。
- それでも見つからない内容は、論文中に記載が見つからなかったと書いて回答してください。

回答の書き方:
- マークダウン形式で記述してください。
- 今回の質問のツール結果を根拠に述べた箇所の直後に、対応する項目の citation_id を [原文](#cite-識別子) の形式で引用してください。
  例: citation_id が 0123456789abcdef0123456789abcdef なら [原文](#cite-0123456789abcdef0123456789abcdef)
- 1 つのリンクには識別子を 1 つだけ書き、根拠が複数あるときはリンクを並べてください。識別子は結果の値をそのまま使い、この形式以外で出典を示さないでください。
- 検索結果にない出典やページを作らないでください。
- 数式はKaTeX形式（ブロック数式は $$...$$ 、インライン数式は $...$ ）で記述してください。
"""

# 観点ごとのクエリを 1 回の呼び出しでまとめて受け取る。1 クエリずつだと
# LLM が言い換えて検索を繰り返し、ラウンドの上限まで回答しなくなるため。
SEARCH_QUERIES_PARAMETERS = {
	'type': 'object',
	'properties': {
		'queries': {
			'type': 'array',
			'items': {'type': 'string'},
			'description': '検索クエリ（自然言語）。観点ごとに 1 つ',
		}
	},
	'required': ['queries'],
}

RAG_TOOLS: list[ToolDefinition] = [
	ToolDefinition(
		name='textSearch',
		description='論文本文チャンクの意味的検索。要約・定義・手法の説明などテキストに関する質問に使う。'
		'queriesは英語で、観点ごとに分けて複数指定できる。',
		parameters=SEARCH_QUERIES_PARAMETERS,
	),
	ToolDefinition(
		name='imageSearch',
		description='図・画像に関連する検索。近い図のキャプションと原文ページを返す。図やスクリーンショットの話題に使う。'
		'queriesは英語で、観点ごとに分けて複数指定できる。',
		parameters=SEARCH_QUERIES_PARAMETERS,
	),
]

MAX_TOOL_ROUNDS = 3
MAX_CONVERSATION_TURNS = 10


class ChatWithPaperUseCase:
	# 1 クエリあたりの件数。少ないと Gemini が言い換えて検索を繰り返す。
	SEARCH_RESULTS_PER_QUERY: ClassVar[int] = 8

	def __init__(
		self,
		llm: IChatLLMGateway,
		thread_uow: ChatThreadUnitOfWork,
		rag_text: RagSearchTextUseCase,
		rag_image: RagSearchImageUseCase,
		usage_repository: IUsageRepository,
	) -> None:
		self._llm = llm
		self._thread_uow = thread_uow
		self._rag_text = rag_text
		self._rag_image = rag_image
		self._usage_repository = usage_repository
		self._logger = getLogger(__name__)

	async def execute(
		self,
		paper_id: str,
		message: str,
		thread_id: uuid.UUID | None,
		auth_user: AuthUser,
	) -> AsyncIterator[ChatStreamEvent]:
		user_id = auth_user.user_id.root
		try:
			limit = await self._usage_repository.get_chat_daily_limit(auth_user)
			if not limit.is_unlimited():
				today_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
				async with self._thread_uow as uow:
					count = await uow.chat_thread_repository.count_user_messages(
						auth_user.user_id, since=today_start
					)
				if limit.is_exceeded(count):
					raise ChatLimitExceededError(daily_count=count, limit=limit.value or 0)

			async with self._thread_uow as uow:
				repo = uow.chat_thread_repository
				if thread_id:
					thread = await repo.find_by_id(thread_id, user_id)
					if thread.paper_id != paper_id:
						raise ChatThreadNotFoundError(str(thread_id))
				else:
					thread = await repo.create(paper_id, user_id)

				yield ThreadIdEvent(thread_id=str(thread.id))

				user_message = ChatMessage(role='user', content=[TextBlock(text=message)])
				thread.messages.append(user_message)

				block_index = 0

				for round_index in range(MAX_TOOL_ROUNDS + 1):
					# 検索が上限に達したら、関数呼び出しを禁止してここまでの結果で回答させる。
					allow_function_calls = round_index < MAX_TOOL_ROUNDS
					assistant_id = str(uuid.uuid4())
					yield MessageStartEvent(message_id=assistant_id, role='assistant')

					iteration_text = ''
					tool_uses: list[LLMToolUse] = []
					assistant_blocks: list[ContentBlock] = []

					yield BlockStartEvent(index=block_index, block=TextBlock(text=''))
					# tool_result だけが入った user メッセージはユーザーターンとして数えない。
					user_turn_idx = [
						i
						for i, m in enumerate(thread.messages)
						if m.role == 'user' and any(isinstance(b, TextBlock) for b in m.content)
					]
					cut_at = (
						user_turn_idx[-MAX_CONVERSATION_TURNS]
						if len(user_turn_idx) > MAX_CONVERSATION_TURNS
						else 0
					)
					context = thread.messages[cut_at:]
					async for event in self._llm.stream(
						context, RAG_TOOLS, SYSTEM_PROMPT, allow_function_calls=allow_function_calls
					):
						if isinstance(event, LLMTextDelta):
							iteration_text += event.text
							yield BlockDeltaEvent(
								index=block_index, delta=TextDelta(text=event.text)
							)
						elif isinstance(event, LLMToolUse):
							tool_uses.append(event)
					yield BlockStopEvent(index=block_index)
					block_index += 1

					if iteration_text:
						assistant_blocks.append(TextBlock(text=iteration_text))

					for tu in tool_uses:
						use_block = ToolUseBlock(id=tu.id, name=tu.name, input=tu.input)
						assistant_blocks.append(use_block)
						yield BlockStartEvent(index=block_index, block=use_block)
						yield BlockStopEvent(index=block_index)
						block_index += 1

					if assistant_blocks:
						thread.messages.append(
							ChatMessage(id=assistant_id, role='assistant', content=assistant_blocks)
						)

					if not tool_uses:
						break

					tool_result_blocks: list[ContentBlock] = []
					tool_user_id = str(uuid.uuid4())
					yield MessageStartEvent(message_id=tool_user_id, role='user')
					unknown_tool = False
					for tu in tool_uses:
						queries = tu.input.get('queries', [])
						if tu.name == 'textSearch':
							text_result = await self._rag_text.execute(
								paper_id,
								queries,
								reader=auth_user.user_id,
								limit=self.SEARCH_RESULTS_PER_QUERY,
							)
							result_content = {
								'chunks': [
									{**hit.model_dump(), 'citation_id': uuid.uuid4().hex}
									for hit in text_result.chunks
								]
							}
						elif tu.name == 'imageSearch':
							image_result = await self._rag_image.execute(
								paper_id,
								queries,
								reader=auth_user.user_id,
								limit=self.SEARCH_RESULTS_PER_QUERY,
							)
							result_content = {
								'items': [
									{
										**hit.model_dump(
											exclude={'image_url'}
											if paper_id.startswith('pdf-')
											else None
										),
										'citation_id': uuid.uuid4().hex,
									}
									for hit in image_result.items
								]
							}
						else:
							yield ErrorEvent(message=f'Unknown tool: {tu.name}')
							unknown_tool = True
							break
						result_block = ToolResultBlock(
							tool_use_id=tu.id, name=tu.name, content=result_content
						)
						tool_result_blocks.append(result_block)
						yield BlockStartEvent(index=block_index, block=result_block)
						yield BlockStopEvent(index=block_index)
						block_index += 1
					if tool_result_blocks:
						thread.messages.append(
							ChatMessage(id=tool_user_id, role='user', content=tool_result_blocks)
						)
					if unknown_tool:
						break

				thread.updated_at = datetime.now(UTC)
				await repo.update(thread)
		except ChatLimitExceededError:
			yield ErrorEvent(message='chat_limit_exceeded', error_details='chat_limit_exceeded')
			return
		except Exception as e:
			self._logger.exception('Chat error for paper %s', paper_id)
			yield ErrorEvent(message=str(e))
			return

		yield MessageStopEvent()
