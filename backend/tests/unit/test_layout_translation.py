import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import google.auth
import httpx
import pymupdf
import pytest
from google.auth.exceptions import DefaultCredentialsError, RefreshError

from domain.errors import PermanentGenerationError, RetryableGenerationError
from infrastructure.generation.layout_translation import (
	LayoutTranslationHandler,
	inspect_source,
	require_translated_body,
	validate_translation,
)
from tests.pdf_samples import image_only_pdf

VERTEX_CHAT_URL = (
	'https://aiplatform.googleapis.com/v1/projects/jaxiv-test/locations/global'
	'/endpoints/openapi/chat/completions'
)
COMPLETION = {
	'id': 'completion',
	'object': 'chat.completion',
	'created': 0,
	'model': 'google/gemini-3.5-flash-lite',
	'choices': [
		{'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': '訳文'}}
	],
	'usage': {'prompt_tokens': 1, 'completion_tokens': 1, 'total_tokens': 2},
}


class FakeAdcCredentials:
	"""Application Default Credentials that hand out the given tokens, one per refresh."""

	def __init__(self, tokens: list[str], refresh_error: Exception | None = None):
		self.valid = False
		self.token: str | None = None
		self._tokens = iter(tokens)
		self._refresh_error = refresh_error

	def refresh(self, request: Any) -> None:
		if self._refresh_error is not None:
			raise self._refresh_error
		self.token = next(self._tokens)
		self.valid = True


def _handler() -> LayoutTranslationHandler:
	return LayoutTranslationHandler(
		MagicMock(), model='gemini-3.5-flash-lite', project='jaxiv-test', location='global'
	)


def _use_adc(monkeypatch: pytest.MonkeyPatch, credentials: FakeAdcCredentials) -> list[Any]:
	requested_scopes: list[Any] = []

	def default(scopes: Any = None, **_: Any) -> tuple[FakeAdcCredentials, str]:
		requested_scopes.append(scopes)
		return credentials, 'adc-project'

	monkeypatch.setattr(google.auth, 'default', default)
	return requested_scopes


def _record_requests(translator: Any) -> list[httpx.Request]:
	requests: list[httpx.Request] = []

	def respond(request: httpx.Request) -> httpx.Response:
		requests.append(request)
		return httpx.Response(200, json=COMPLETION)

	translator.client = translator.client.with_options(
		http_client=httpx.Client(transport=httpx.MockTransport(respond))
	)
	return requests


def test_translator_sends_to_vertex_with_a_refreshed_adc_token(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	pytest.importorskip('babeldoc')
	monkeypatch.delenv('GEMINI_API_KEY', raising=False)
	credentials = FakeAdcCredentials(['token-1', 'token-2'])
	requested_scopes = _use_adc(monkeypatch, credentials)
	translator = _handler().create_vertex_translator()
	requests = _record_requests(translator)

	translator.do_translate('Hello')
	# The token expires while a long translation is still running.
	credentials.valid = False
	translator.do_translate('World')

	assert requested_scopes == [['https://www.googleapis.com/auth/cloud-platform']]
	assert [str(request.url) for request in requests] == [VERTEX_CHAT_URL] * 2
	assert [json.loads(request.content)['model'] for request in requests] == [
		'google/gemini-3.5-flash-lite'
	] * 2
	assert [request.headers['authorization'] for request in requests] == [
		'Bearer token-1',
		'Bearer token-2',
	]


def test_translator_fails_without_adc(monkeypatch: pytest.MonkeyPatch) -> None:
	pytest.importorskip('babeldoc')

	def default(**_: Any) -> None:
		raise DefaultCredentialsError('no credentials')

	monkeypatch.setattr(google.auth, 'default', default)

	with pytest.raises(RetryableGenerationError) as failure:
		_handler().create_vertex_translator()

	assert failure.value.code == 'vertex_auth_failed'


def test_translator_sends_nothing_when_the_adc_token_cannot_be_refreshed(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	pytest.importorskip('babeldoc')
	_use_adc(monkeypatch, FakeAdcCredentials([], refresh_error=RefreshError('revoked')))
	translator = _handler().create_vertex_translator()
	requests = _record_requests(translator)

	with pytest.raises(RetryableGenerationError) as failure:
		translator.do_translate('Hello')

	assert failure.value.code == 'vertex_auth_failed'
	assert requests == []


@pytest.mark.parametrize(('pages', 'error_code'), [(1, 'no_text_layer'), (31, 'page_limit')])
def test_translation_rejects_unsupported_input(tmp_path: Path, pages: int, error_code: str) -> None:
	path = tmp_path / 'source.pdf'
	if pages == 1:
		path.write_bytes(image_only_pdf())
	else:
		with pymupdf.open() as document:
			for _ in range(pages):
				document.new_page()
			document.save(path)
	with pytest.raises(PermanentGenerationError) as failure:
		inspect_source(path)
	assert failure.value.code == error_code


def test_translation_rejects_missing_pages(tmp_path: Path) -> None:
	path = tmp_path / 'translated.pdf'
	with pymupdf.open() as document:
		document.new_page()
		document.save(path)
	with pytest.raises(PermanentGenerationError) as failure:
		validate_translation(path, [(595, 842), (595, 842)])
	assert failure.value.code == 'page_mismatch'


def test_layout_result_accepts_partial_translation(tmp_path: Path) -> None:
	zstandard = pytest.importorskip('zstandard')
	part = tmp_path / 'source' / 'part-0000'
	part.mkdir(parents=True)
	body = {'DocumentText': {'layout_role': 'LlmBody'}}
	outcomes = {
		'pages': [
			{
				'page_number': 0,
				'paragraphs': [
					{'typesetting_outcome': 'PassthroughPreserved', 'origin': body},
					{
						'typesetting_outcome': {'Fitted': {'scale': 1}},
						'origin': body,
						'unicode': '本文の翻訳です。',
					},
				],
			},
			{
				'page_number': 1,
				'paragraphs': [
					{
						'typesetting_outcome': {'ExhaustedNoFit': {'fallback_scale': 0.1}},
						'origin': body,
					},
				],
			},
		]
	}
	(part / 'typesetting.json.zst').write_bytes(
		zstandard.ZstdCompressor().compress(json.dumps(outcomes).encode())
	)

	require_translated_body(tmp_path)


def test_layout_result_rejects_missing_body_translation(tmp_path: Path) -> None:
	pytest.importorskip('zstandard')

	with pytest.raises(PermanentGenerationError) as failure:
		require_translated_body(tmp_path)

	assert failure.value.code == 'missing_body_translation'
