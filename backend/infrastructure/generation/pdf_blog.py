import asyncio
import tempfile
from pathlib import Path

from application.services.private_pdf_blog_assets import PrivatePdfBlogAssets
from domain.entities.document_chunk import DocumentFigureChunk, DocumentTextChunk
from domain.entities.figure import UploadedFigure
from domain.gateways import (
	BlogOutput,
	GenerationRequest,
	IGenerationHandler,
	IPdfBlogPostGenerator,
	IPdfChunkAnalyzer,
	IPdfFigureAnalyzer,
	ProgressReporter,
)
from domain.repositories import (
	IFigureChunkRepository,
	ITextChunkRepository,
	IUploadedPdfStorageRepository,
)
from domain.value_objects import GenerationKind
from domain.value_objects.image_url import ImageUrl


class PdfBlogHandler(IGenerationHandler):
	def __init__(
		self,
		storage: IUploadedPdfStorageRepository,
		generator: IPdfBlogPostGenerator,
		chunk_analyzer: IPdfChunkAnalyzer,
		figure_analyzer: IPdfFigureAnalyzer,
		text_index: ITextChunkRepository,
		figure_index: IFigureChunkRepository,
	):
		self._storage = storage
		self._generator = generator
		self._chunk_analyzer = chunk_analyzer
		self._figure_analyzer = figure_analyzer
		self._text_index = text_index
		self._figure_index = figure_index

	@property
	def kind(self) -> GenerationKind:
		return GenerationKind.BLOG

	async def generate(
		self, request: GenerationRequest, report_progress: ProgressReporter
	) -> BlogOutput:
		pdf = request.uploaded_pdf
		revision = PrivatePdfBlogAssets.revision(request.job)
		with tempfile.TemporaryDirectory(prefix='pdf-blog-') as directory:
			pdf_path = Path(directory) / 'source.pdf'
			images = Path(directory) / 'figures'
			images.mkdir()
			await self._storage.download(pdf.object_key, pdf_path)
			await report_progress(15)
			figures, text_chunks = await asyncio.gather(
				self._figure_analyzer.analyze_figures(pdf_path, images),
				self._chunk_analyzer.analyze_chunks(pdf_path),
			)
			await report_progress(45)
			uploaded = []
			for i, figure in enumerate(figures):
				url = f'https://private-figure.invalid/{i}.png'
				await self._storage.save(
					PrivatePdfBlogAssets.figure_key(request.job, i), figure.image_path
				)
				uploaded.append(
					UploadedFigure(
						url=url,
						caption=figure.caption,
						page_number=figure.page_number,
						figure_number=figure.figure_number,
					)
				)
				await self._figure_index.save(
					DocumentFigureChunk(
						chunk_type='figure',
						paper_id=pdf.pdf_id,
						image_url=ImageUrl(url),
						caption=figure.caption,
						page_number=figure.page_number,
						image_embeddings=figure.image_embeddings,
						caption_embeddings=figure.caption_embeddings,
					),
					revision=revision,
				)
			for chunk in text_chunks:
				await self._text_index.save(
					DocumentTextChunk(
						chunk_type='text',
						paper_id=pdf.pdf_id,
						text=chunk.text,
						page_number=chunk.page_number,
						embeddings=chunk.embeddings,
					),
					revision=revision,
				)
			await report_progress(75)
			metadata, content = await self._generator.generate_from_pdf(pdf_path, uploaded)
			return BlogOutput(
				title=metadata.title,
				authors=metadata.authors,
				summary=metadata.summary,
				content=content,
			)
