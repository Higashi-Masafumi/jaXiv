import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from google.genai import types

from application.usecase.chat_with_paper import RAG_TOOLS
from domain.entities.chat import ChatMessage, TextBlock, ToolResultBlock, ToolUseBlock
from domain.gateways import LLMTextDelta, LLMToolUse
from infrastructure.gemini.config import GeminiConfig
from infrastructure.gemini.gemini_chat_llm import GeminiChatLLM


def test_vertex_chat_replays_original_tool_parts(monkeypatch: pytest.MonkeyPatch) -> None:
	signature = b'opaque-test-signature'
	calls = [
		types.Part(
			function_call=types.FunctionCall(
				id='call-text', name='textSearch', args={'query': 'method'}
			),
			thought_signature=signature,
		),
		types.Part(
			function_call=types.FunctionCall(
				id='call-image', name='imageSearch', args={'query': 'figure'}
			)
		),
	]
	requests: list[tuple[str, list[types.Content], types.GenerateContentConfig]] = []

	async def generate(
		model: str, contents: list[types.Content], config: types.GenerateContentConfig
	) -> AsyncIterator[types.GenerateContentResponse]:
		requests.append((model, contents, config))

		async def chunks() -> AsyncIterator[types.GenerateContentResponse]:
			parts = (
				[types.Part(text='private reasoning', thought=True), *calls, types.Part()]
				if len(requests) == 1
				else [types.Part(text='Source-backed answer')]
			)
			yield types.GenerateContentResponse(
				candidates=[types.Candidate(content=types.Content(role='model', parts=parts))]
			)

		return chunks()

	@asynccontextmanager
	async def async_client():
		yield SimpleNamespace(models=SimpleNamespace(generate_content_stream=generate))

	client = MagicMock()
	client.return_value.__enter__.side_effect = lambda: SimpleNamespace(aio=async_client())
	monkeypatch.setattr('infrastructure.gemini.gemini_chat_llm.genai.Client', client)
	monkeypatch.setattr(
		'infrastructure.gemini.gemini_chat_llm.get_gemini_config',
		lambda: GeminiConfig(chat_gemini_backend='vertex', google_cloud_project='test-project'),
	)

	async def run() -> None:
		llm = GeminiChatLLM()
		history = [
			ChatMessage(role='user', content=[TextBlock(text='Previous question')]),
			ChatMessage(
				role='assistant', content=[ToolUseBlock(id='old', name='textSearch', input={})]
			),
			ChatMessage(
				role='user',
				content=[ToolResultBlock(tool_use_id='old', name='textSearch', content={})],
			),
			ChatMessage(role='assistant', content=[TextBlock(text='Previous answer')]),
			ChatMessage(role='user', content=[TextBlock(text='Follow-up')]),
		]
		events = [event async for event in llm.stream(history, RAG_TOOLS, 'system')]
		tools = [event for event in events if isinstance(event, LLMToolUse)]
		assert events == tools
		assert [tool.id for tool in tools] == ['call-text', 'call-image']
		assert signature.decode() not in ''.join(tool.model_dump_json() for tool in tools)
		history.append(
			ChatMessage(
				role='assistant',
				content=[ToolUseBlock(id=t.id, name=t.name, input=t.input) for t in tools],
			)
		)
		history.append(
			ChatMessage(
				role='user',
				content=[
					ToolResultBlock(tool_use_id=t.id, name=t.name, content={'result': t.name})
					for t in tools
				],
			)
		)
		assert [event async for event in llm.stream(history, RAG_TOOLS, 'system')] == [
			LLMTextDelta(text='Source-backed answer')
		]

	asyncio.run(run())
	assert [request[0] for request in requests] == ['gemini-3.8-flash'] * 2
	assert requests[0][2].thinking_config == types.ThinkingConfig(
		thinking_level=types.ThinkingLevel.LOW
	)
	assert requests[0][2].tool_config is None
	assert requests[1][2].tool_config is None
	assert [part.text for content in requests[0][1] for part in content.parts or []] == [
		'Previous question',
		'Previous answer',
		'Follow-up',
	]
	assert (requests[1][1][-2].parts or [])[1:] == calls
	assert [
		(part.function_response.name, part.function_response.id)
		for part in requests[1][1][-1].parts or []
		if part.function_response
	] == [('textSearch', 'call-text'), ('imageSearch', 'call-image')]
	assert client.call_count == 2
	assert all(call.kwargs['vertexai'] is True for call in client.call_args_list)
	assert all('api_key' not in call.kwargs for call in client.call_args_list)


def test_final_answer_keeps_tool_declarations_and_disables_calls(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	requests: list[tuple[list[types.Content], types.GenerateContentConfig]] = []

	async def generate(
		model: str, contents: list[types.Content], config: types.GenerateContentConfig
	) -> AsyncIterator[types.GenerateContentResponse]:
		del model
		requests.append((contents, config))

		async def chunks() -> AsyncIterator[types.GenerateContentResponse]:
			# Gemini 3 は NONE を指定しても関数呼び出しを返すことがある。
			yield types.GenerateContentResponse(
				candidates=[
					types.Candidate(
						content=types.Content(
							role='model',
							parts=[
								types.Part(
									function_call=types.FunctionCall(
										id='ignored', name='textSearch', args={'queries': ['x']}
									)
								),
								types.Part(text='Source-backed answer'),
							],
						)
					)
				]
			)

		return chunks()

	@asynccontextmanager
	async def async_client():
		yield SimpleNamespace(models=SimpleNamespace(generate_content_stream=generate))

	client = MagicMock()
	client.return_value.__enter__.side_effect = lambda: SimpleNamespace(aio=async_client())
	monkeypatch.setattr('infrastructure.gemini.gemini_chat_llm.genai.Client', client)
	monkeypatch.setattr(
		'infrastructure.gemini.gemini_chat_llm.get_gemini_config',
		lambda: GeminiConfig(chat_gemini_backend='vertex', google_cloud_project='test-project'),
	)

	async def run() -> None:
		events = [
			event
			async for event in GeminiChatLLM().stream(
				[ChatMessage(role='user', content=[TextBlock(text='Question')])],
				RAG_TOOLS,
				'system',
				allow_function_calls=False,
			)
		]
		assert events == [LLMTextDelta(text='Source-backed answer')]

	asyncio.run(run())
	contents, config = requests[0]
	assert [
		(content.role, [part.text for part in content.parts or []]) for content in contents
	] == [
		('user', ['Question']),
		('user', [GeminiChatLLM.FINAL_ANSWER_INSTRUCTION]),
	]
	assert config.tool_config == types.ToolConfig(
		function_calling_config=types.FunctionCallingConfig(
			mode=types.FunctionCallingConfigMode.NONE
		)
	)
	declarations = [
		declaration.name
		for tool in config.tools or []
		if isinstance(tool, types.Tool)
		for declaration in tool.function_declarations or []
	]
	assert declarations == ['textSearch', 'imageSearch']


@pytest.mark.anyio
async def test_vertex_failure_is_sanitized_without_developer_fallback(
	monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
	client = MagicMock(side_effect=RuntimeError('provider error with internal payload'))
	monkeypatch.setattr('infrastructure.gemini.gemini_chat_llm.genai.Client', client)
	monkeypatch.setattr(
		'infrastructure.gemini.gemini_chat_llm.get_gemini_config',
		lambda: GeminiConfig(chat_gemini_backend='vertex', google_cloud_project='test-project'),
	)

	with pytest.raises(RuntimeError, match='応答を生成できませんでした'):
		_ = [event async for event in GeminiChatLLM().stream([], [], 'system')]

	assert client.call_count == 1
	assert client.call_args.kwargs['vertexai'] is True
	assert 'internal payload' not in caplog.text
