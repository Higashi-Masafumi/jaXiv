import uuid
from collections.abc import AsyncIterator
from logging import getLogger
from time import perf_counter
from typing import ClassVar

from google import genai
from google.genai import types

from domain.entities.chat import ChatMessage, TextBlock, ToolResultBlock, ToolUseBlock
from domain.gateways.i_chat_llm_gateway import (
	IChatLLMGateway,
	LLMStreamEvent,
	LLMTextDelta,
	LLMToolUse,
	ToolDefinition,
)
from infrastructure.gemini.config import get_gemini_config


class GeminiChatLLM(IChatLLMGateway):
	# 検索を何度か繰り返した後は、関数呼び出しを禁止しても Gemini 3 が検索を返し続ける。
	# 最後に回答だけを求める指示を足すと本文を返す。会話履歴には保存しない。
	FINAL_ANSWER_INSTRUCTION: ClassVar[str] = (
		'検索は完了しました。これ以上ツールは使わず、ここまでの検索結果だけを根拠に、'
		'システム指示の書式（引用の書き方を含む）に従って最初の質問へ回答してください。'
	)

	def __init__(self) -> None:
		config = get_gemini_config()
		self._config = config
		self._vertex = config.chat_gemini_backend == 'vertex' or (
			config.chat_gemini_backend is None and bool(config.google_cloud_project)
		)
		self._model = config.chat_gemini_model
		self._logger = getLogger(__name__)
		# FastAPI creates a gateway for each chat request. Keep SDK parts scoped to
		# that request so signatures never enter serialized chat messages.
		self._tool_turns: dict[str, list[types.Part]] = {}
		self._provider_call_ids: dict[str, str] = {}

	def _create_client(self) -> genai.Client:
		if self._vertex:
			if not self._config.google_cloud_project:
				raise ValueError('GOOGLE_CLOUD_PROJECT is required for Vertex AI chat')
			return genai.Client(
				vertexai=True,
				project=self._config.google_cloud_project,
				location=self._config.google_cloud_location,
				http_options=types.HttpOptions(api_version='v1'),
			)
		return genai.Client(vertexai=False, api_key=self._config.gemini_api_key.get_secret_value())

	def _to_contents(self, messages: list[ChatMessage]) -> list[types.Content]:
		contents: list[types.Content] = []
		live_tool_ids: set[str] = set()
		for msg in messages:
			if msg.role == 'assistant':
				first_tool = next(
					(block for block in msg.content if isinstance(block, ToolUseBlock)), None
				)
				original_parts = self._tool_turns.get(first_tool.id) if first_tool else None
				if original_parts is not None:
					live_tool_ids.update(
						block.id for block in msg.content if isinstance(block, ToolUseBlock)
					)
					contents.append(types.Content(role='model', parts=original_parts))
					continue

			# Older turns have no SDK parts. Preserve their visible conversation
			# without replaying unsigned calls or orphaned tool responses.
			parts = []
			for block in msg.content:
				if isinstance(block, TextBlock) and block.text:
					parts.append(types.Part.from_text(text=block.text))
				elif isinstance(block, ToolResultBlock) and block.tool_use_id in live_tool_ids:
					parts.append(
						types.Part(
							function_response=types.FunctionResponse(
								name=block.name,
								id=self._provider_call_ids.get(block.tool_use_id),
								response=block.content,
							)
						)
					)
			if parts:
				role = 'model' if msg.role == 'assistant' else 'user'
				contents.append(types.Content(role=role, parts=parts))
		return contents

	async def stream(
		self,
		messages: list[ChatMessage],
		tools: list[ToolDefinition],
		system_prompt: str,
		*,
		allow_function_calls: bool = True,
	) -> AsyncIterator[LLMStreamEvent]:
		contents = self._to_contents(messages)

		gemini_tools: list[types.Tool] | None = None
		if tools:
			gemini_tools = [
				types.Tool(
					function_declarations=[
						types.FunctionDeclaration(
							name=td.name,
							description=td.description,
							parameters=td.parameters,  # type: ignore[arg-type]
						)
						for td in tools
					]
				)
			]
		# Gemini 3 は、ツールを使ったターンの途中で宣言を外すと本文を返さない。
		# 宣言は残し、関数呼び出しだけ禁止する。
		tool_config = (
			types.ToolConfig(
				function_calling_config=types.FunctionCallingConfig(
					mode=types.FunctionCallingConfigMode.NONE
				)
			)
			if tools and not allow_function_calls
			else None
		)
		if tool_config is not None:
			contents.append(
				types.Content(
					role='user', parts=[types.Part.from_text(text=self.FINAL_ANSWER_INSTRUCTION)]
				)
			)

		started_at = perf_counter()
		usage = None
		first_text_ms = None
		pending_tool_uses: list[LLMToolUse] = []
		response_parts: list[types.Part] = []
		try:
			thinking_config = (
				types.ThinkingConfig(
					thinking_level=types.ThinkingLevel(self._config.chat_gemini_thinking_level)
				)
				if self._model.startswith('gemini-3')
				else None
			)
			config = types.GenerateContentConfig(
				system_instruction=system_prompt,
				tools=gemini_tools,  # type: ignore[arg-type]
				tool_config=tool_config,
				thinking_config=thinking_config,
			)
			with self._create_client() as client:
				async with client.aio as async_client:
					async for chunk in await async_client.models.generate_content_stream(
						model=self._model,
						contents=contents,  # type: ignore[arg-type]
						config=config,
					):
						if chunk.usage_metadata is not None:
							usage = chunk.usage_metadata
						candidate = chunk.candidates[0] if chunk.candidates else None
						if candidate is None or candidate.content is None:
							continue
						for part in candidate.content.parts or []:
							# ストリームの終了チャンクは中身のないパートになる。履歴には戻さない。
							if (
								part.function_call is None
								and not part.text
								and not part.thought
								and part.thought_signature is None
							):
								continue
							# NONE を指定しても Gemini 3 は関数呼び出しを返すことがある。
							# 呼び出しを禁止した生成では、本文だけを返す。
							if part.function_call is not None and not allow_function_calls:
								continue
							response_parts.append(part)
							if part.function_call is not None:
								call_id = part.function_call.id
								tool_id = call_id or str(uuid.uuid4())
								if call_id:
									self._provider_call_ids[tool_id] = call_id
								pending_tool_uses.append(
									LLMToolUse(
										id=tool_id,
										name=part.function_call.name or '',
										input=dict(part.function_call.args or {}),
									)
								)
							elif part.text and not part.thought:
								if first_text_ms is None:
									first_text_ms = round((perf_counter() - started_at) * 1000)
								yield LLMTextDelta(text=part.text)
		except Exception as error:
			self._logger.warning(
				'Gemini chat failed model=%s vertex=%s error_type=%s',
				self._model,
				self._vertex,
				type(error).__name__,
			)
			raise RuntimeError(
				'応答を生成できませんでした。時間をおいて再試行してください。'
			) from None

		if usage is not None:
			self._logger.info(
				'Gemini chat model=%s vertex=%s duration_ms=%s first_text_ms=%s '
				'input_tokens=%s cached_input_tokens=%s output_tokens=%s thinking_tokens=%s',
				self._model,
				self._vertex,
				round((perf_counter() - started_at) * 1000),
				first_text_ms,
				usage.prompt_token_count,
				usage.cached_content_token_count,
				usage.candidates_token_count,
				usage.thoughts_token_count,
			)
		if pending_tool_uses:
			self._tool_turns[pending_tool_uses[0].id] = response_parts
		for tool in pending_tool_uses:
			yield tool
