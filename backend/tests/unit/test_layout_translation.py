import json
from pathlib import Path

import pymupdf
import pytest

from domain.errors import PermanentGenerationError
from infrastructure.generation.layout_translation import (
	inspect_source,
	require_translated_body,
	validate_translation,
)
from tests.pdf_samples import image_only_pdf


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
