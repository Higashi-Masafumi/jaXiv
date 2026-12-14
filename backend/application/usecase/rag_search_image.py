import asyncio

from pydantic import BaseModel, ConfigDict

from application.services.private_pdf_blog_assets import PrivatePdfBlogAssets
from domain.value_objects.blog_reader import BlogReader
from domain.gateways.i_query_embedding_gateway import IQueryEmbeddingGateway
from domain.repositories.i_figure_chunk_repository import IFigureChunkRepository
from domain.value_objects.blog_paper_id import BlogPaperId


class RagImageHit(BaseModel):
	model_config = ConfigDict(frozen=True)

	image_url: str
	caption: str | None
	page_number: int


class RagSearchImageResult(BaseModel):
	model_config = ConfigDict(frozen=True)

	items: list[RagImageHit]


class RagSearchImageUseCase:
	def __init__(
		self,
		query_embedding: IQueryEmbeddingGateway,
		figure_chunk_repository: IFigureChunkRepository,
		private_pdf_blog_assets: PrivatePdfBlogAssets,
	):
		self._query_embedding = query_embedding
		self._private_pdf_blog_assets = private_pdf_blog_assets
		self._figure_chunk_repository = figure_chunk_repository

	async def execute(
		self,
		paper_id: str,
		queries: list[str],
		*,
		reader: BlogReader,
		limit: int = 5,
	) -> RagSearchImageResult:
		"""クエリごとに上位 limit 件を検索し、重複を除いてクエリ順に返す。"""
		blog_paper_id = BlogPaperId.from_raw(paper_id)
		published = await self._private_pdf_blog_assets.find_published_blog_for_reader(
			paper_id, reader
		)
		embeddings = await asyncio.gather(
			*(self._query_embedding.embed_query(query, 'nomic') for query in queries)
		)
		results = await asyncio.gather(
			*(
				self._figure_chunk_repository.query(
					blog_paper_id.root,
					emb,
					mode='hybrid',
					limit=limit,
					revision=published.attempt.index_revision if published else None,
				)
				for emb in embeddings
			)
		)
		# 観点の近いクエリは同じ図に当たる。署名付き URL は毎回変わるので、署名前の URL で重複を除く。
		chunks = {str(c.image_url.root): c for hits in results for c in hits}.values()
		return RagSearchImageResult(
			items=[
				RagImageHit(
					image_url=(
						await self._private_pdf_blog_assets.replace_figure_references_with_signed_urls(
							str(c.image_url.root), published.attempt
						)
						if published
						else str(c.image_url.root)
					),
					caption=c.caption,
					page_number=c.page_number,
				)
				for c in chunks
			]
		)
