import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from google.genai import types

from infrastructure.gemini.config import GeminiConfig
from infrastructure.gemini.gemini_blog_post_generator import GeminiBlogPostGenerator

MODULE = 'infrastructure.gemini.gemini_blog_post_generator'


@pytest.mark.parametrize('backend', ['vertex', 'developer'])
def test_generate_pdf_blog_uses_backend_specific_attachment(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
	monkeypatch.setenv('BLOG_GEMINI_BACKEND', backend)
	monkeypatch.setenv('GOOGLE_CLOUD_PROJECT', 'test-project')
	monkeypatch.setenv('GOOGLE_CLOUD_LOCATION', 'global')
	monkeypatch.setenv('BLOG_GEMINI_MODEL', 'test-model')
	monkeypatch.setenv('GEMINI_API_KEY', 'developer-test-key')
	pdf = tmp_path / 'source.pdf'
	pdf.write_bytes(b'%PDF-test')
	with (
		patch(f'{MODULE}.get_gemini_config', return_value=GeminiConfig()),
		patch(f'{MODULE}.genai.Client') as client_factory,
	):
		client = client_factory.return_value
		client.files.upload.return_value = types.File(
			name='files/source', uri='https://example.test/source'
		)
		client.aio.models.generate_content = AsyncMock(
			return_value=types.GenerateContentResponse(
				candidates=[
					types.Candidate(
						content=types.Content(
							role='model',
							parts=[
								types.Part.from_text(
									text='{"title":"Paper","authors":[],"summary":"Summary","content":"本文"}'
								)
							],
						)
					)
				]
			)
		)

		metadata, content = asyncio.run(GeminiBlogPostGenerator().generate_from_pdf(pdf, []))

		assert metadata.title == 'Paper'
		assert content == '本文'
		call = client.aio.models.generate_content.call_args.kwargs
		assert call['model'] == 'test-model'
		assert call['config'].response_mime_type == 'application/json'
		part = call['contents'][0]

		if backend == 'vertex':
			client_factory.assert_called_once_with(
				vertexai=True,
				project='test-project',
				location='global',
				http_options=types.HttpOptions(api_version='v1'),
			)
			assert part.inline_data.data == b'%PDF-test'
			assert part.inline_data.mime_type == 'application/pdf'
			client.files.upload.assert_not_called()
			client.files.delete.assert_not_called()
		else:
			client_factory.assert_called_once_with(api_key='developer-test-key')
			assert part.file_data.file_uri == 'https://example.test/source'
			client.files.upload.assert_called_once()
			client.files.delete.assert_called_once_with(name='files/source')
