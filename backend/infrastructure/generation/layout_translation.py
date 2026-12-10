import asyncio
import logging
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import aclosing, suppress
from functools import lru_cache
from pathlib import Path
from typing import Any

import ijson
import pymupdf
from tenacity import stop_after_attempt

from domain.errors import PermanentGenerationError, RetryableGenerationError
from domain.gateways import IGenerationHandler
from domain.gateways.i_generation_handler import (
	GenerationRequest,
	ProgressReporter,
	TranslationOutput,
)
from domain.repositories import IUploadedPdfStorageRepository
from domain.value_objects import GenerationKind

logger = logging.getLogger(__name__)
MAX_PAGES = 30
# BabelDOC 0.8.1 defaults plus the PLOS Type 1C radical and bracket font.
FORMULA_FONT_PATTERN = (
	r'(CM[^RB]|(MS|XY|MT|BL|RM|EU|LA|RS)[A-Z]|LINE|LCIRCLE|TeX-|rsfs|txsy|wasy|'
	r'stmary|.*Mono|.*Code|.*Sym|.*Math|AdvP4C4E46|AdvP4C4E74|AdvPSSym|AdvP4C4E59)'
)


def inspect_source(path: Path) -> list[tuple[float, float]]:
	try:
		with pymupdf.open(path) as document:
			if not document.is_pdf or document.needs_pass or not document.page_count:
				raise PermanentGenerationError('invalid_pdf', 'The PDF cannot be opened.')
			if document.page_count > MAX_PAGES:
				raise PermanentGenerationError(
					'page_limit', 'PDF translation supports up to 30 pages.'
				)
			if not any(page.get_text().strip() for page in document):
				raise PermanentGenerationError('no_text_layer', 'The PDF has no selectable text.')
			return [(page.rect.width, page.rect.height) for page in document]
	except (RuntimeError, ValueError) as error:
		raise PermanentGenerationError('invalid_pdf', 'The PDF cannot be opened.') from error


class ProtectedLayoutModel:
	"""Keep text in table and figure boxes out of the translation callback."""

	def __init__(self, model: Any):
		self._model = model

	def handle_document(self, *args: Any) -> Iterator[tuple[Any, Any]]:
		from babeldoc.docvision.base_doclayout import YoloBox

		for page, result in self._model.handle_document(*args):
			protected_class = next(
				key for key, name in result.names.items() if name == 'isolate_formula'
			)
			# BabelDOC classifies generic table and figure glyphs as fallback prose.
			# An overlapping isolated region has higher priority and keeps those glyphs as-is.
			result.boxes.extend(
				[
					YoloBox(xyxy=box.xyxy, conf=box.conf, cls=protected_class)
					for box in result.boxes
					if result.names[box.cls] in ('table', 'figure')
				]
			)
			yield page, result


@lru_cache(maxsize=1)
def load_layout_model() -> ProtectedLayoutModel:
	from babeldoc.docvision.doclayout import DocLayoutModel
	from babeldoc.format.pdf import high_level

	high_level.init()
	return ProtectedLayoutModel(DocLayoutModel.load_onnx())


class LayoutTranslationHandler(IGenerationHandler):
	def __init__(
		self,
		storage: IUploadedPdfStorageRepository,
		model: str,
		base_url: str,
		api_key: str,
		requests_per_minute: int = 15,
	):
		self._storage = storage
		self._model = model
		self._base_url = base_url
		self._api_key = api_key
		self._requests_per_minute = requests_per_minute

	@property
	def kind(self) -> GenerationKind:
		return GenerationKind.TRANSLATION

	async def generate(
		self, request: GenerationRequest, report_progress: ProgressReporter
	) -> TranslationOutput:
		with tempfile.TemporaryDirectory(prefix='jaxiv-layout-') as directory:
			work = Path(directory)
			source = work / 'source.pdf'
			await self._storage.download(request.uploaded_pdf.object_key, source)
			await report_progress(5)
			page_sizes = await asyncio.to_thread(inspect_source, source)
			translated, warnings = await self.translate(source, work, report_progress)
			await asyncio.to_thread(validate_translation, translated, page_sizes)
			await report_progress(95)
			key = (
				f'layout-translation/{request.uploaded_pdf.id}/{request.job.id}/'
				f'{request.attempt}-{uuid.uuid4()}.pdf'
			)
			await self._storage.save(key, translated)
			return TranslationOutput(object_key=key, untranslated_pages=warnings)

	async def translate(
		self, source: Path, work: Path, report_progress: ProgressReporter
	) -> tuple[Path, list[int]]:
		from babeldoc.format.pdf.high_level import async_translate
		from babeldoc.format.pdf.translation_config import TranslationConfig, WatermarkOutputMode
		from babeldoc.translator.translator import OpenAITranslator, set_translate_rate_limiter

		layout_model = await asyncio.to_thread(load_layout_model)
		set_translate_rate_limiter(self._requests_per_minute / 60)
		translator = OpenAITranslator(
			'en',
			'ja',
			self._model,
			base_url=self._base_url,
			api_key=self._api_key,
			ignore_cache=True,
			send_temperature=False,
		)
		if self._model.startswith('gemini-3'):
			translator.extra_body['reasoning_effort'] = 'low'
		translator.client = translator.client.with_options(timeout=45, max_retries=1)
		# BabelDOC normally retries rate limits up to 100 times per request.
		# Long-lived failures are retried by the generation queue instead.
		retry_limit = stop_after_attempt(4)
		translator.do_translate = OpenAITranslator.do_translate.retry_with(
			stop=retry_limit, reraise=True
		).__get__(translator)
		translator.do_llm_translate = OpenAITranslator.do_llm_translate.retry_with(
			stop=retry_limit, reraise=True
		).__get__(translator)
		try:
			config = TranslationConfig(
				translator,
				source,
				'en',
				'ja',
				layout_model,
				output_dir=work,
				working_dir=work / 'working',
				capture_stages=True,
				capture_dir=work / 'capture',
				no_dual=True,
				auto_extract_glossary=False,
				formular_font_pattern=FORMULA_FONT_PATTERN,
				ocr_mode='off',
				use_rich_pbar=False,
				watermark_output_mode=WatermarkOutputMode.NoWatermark,
			)
			async with aclosing(async_translate(config)) as events:
				async for event in events:
					if event['type'] == 'error':
						raise RetryableGenerationError(
							'layout_translation_failed', 'The PDF translation engine failed.'
						)
					if event['type'] == 'progress_update':
						try:
							await report_progress(5 + int(event['overall_progress'] * 0.89))
						except (Exception, asyncio.CancelledError):
							# Tell BabelDOC to stop before closing its client and removing its files.
							with suppress(StopAsyncIteration):
								await events.athrow(asyncio.CancelledError)
							raise
					elif event['type'] == 'finish':
						result = event['translate_result']
						logger.info(
							'PDF translation took %.2fs, peak memory %.2f MB, tokens in/out %d/%d',
							result.total_seconds,
							result.peak_memory_usage,
							translator.prompt_token_count.value,
							translator.completion_token_count.value,
						)
						if result.mono_pdf_path is not None:
							warnings = await asyncio.to_thread(read_layout_result, work / 'capture')
							return result.mono_pdf_path, warnings
		finally:
			translator.client.close()
		raise PermanentGenerationError('missing_translation', 'No translated PDF was produced.')


def validate_translation(path: Path, page_sizes: list[tuple[float, float]]) -> None:
	try:
		with pymupdf.open(path) as document:
			sizes = [(page.rect.width, page.rect.height) for page in document]
			if sizes != page_sizes:
				raise PermanentGenerationError(
					'page_mismatch', 'The translated PDF changed page geometry.'
				)
			if not any(
				'\u3041' <= char <= '\u30fa' for page in document for char in page.get_text()
			):
				raise PermanentGenerationError(
					'missing_translation', 'No Japanese text was produced.'
				)
	except (RuntimeError, ValueError) as error:
		raise PermanentGenerationError(
			'invalid_translation', 'The translated PDF cannot be opened.'
		) from error


def read_layout_result(capture: Path) -> list[int]:
	from zstandard import ZstdDecompressor

	warnings: set[int] = set()
	translated_body = False
	for part in capture.glob('*/part-*/typesetting.json.zst'):
		with part.open('rb') as compressed, ZstdDecompressor().stream_reader(compressed) as stream:
			for page in ijson.items(stream, 'pages.item'):
				for paragraph in page['paragraphs']:
					outcome = paragraph.get('typesetting_outcome')
					if isinstance(outcome, dict):
						outcome = next(iter(outcome), None)
					translation = paragraph.get('translation_outcome') or {}
					passthrough = translation.get('Passthrough', {}).get('reason')
					translation_failed = isinstance(passthrough, dict) and 'Failed' in passthrough
					if translation_failed or outcome in ('ExhaustedNoFit', 'PartialRenderFailed'):
						warnings.add(page['page_number'] + 1)
					origin = paragraph['origin']
					text_role = (
						origin.get('DocumentText', {}).get('layout_role')
						if isinstance(origin, dict)
						else None
					)
					if (
						outcome == 'Fitted'
						and text_role == 'LlmBody'
						and any('\u3041' <= char <= '\u30fa' for char in paragraph['unicode'])
					):
						translated_body = True
	if not translated_body:
		raise PermanentGenerationError(
			'missing_body_translation', 'No Japanese body text was produced.'
		)
	return sorted(warnings)
