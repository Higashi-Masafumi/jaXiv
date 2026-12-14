import asyncio

from pydantic import BaseModel, ConfigDict

from application.services.private_pdf_blog_assets import PrivatePdfBlogAssets
from domain.value_objects.blog_reader import BlogReader
from domain.gateways.i_query_embedding_gateway import IQueryEmbeddingGateway
from domain.repositories.i_text_chunk_repository import ITextChunkRepository
from domain.value_objects.blog_paper_id import BlogPaperId


class RagTextHit(BaseModel):
	model_config = ConfigDict(frozen=True)

	text: str
	page_number: int


class RagSearchTextResult(BaseModel):
	model_config = ConfigDict(frozen=True)

	chunks: list[RagTextHit]


class RagSearchTextUseCase:
	def __init__(
		self,
		query_embedding: IQueryEmbeddingGateway,
		text_chunk_repository: ITextChunkRepository,
		private_pdf_blog_assets: PrivatePdfBlogAssets,
	):
		self._query_embedding = query_embedding
		self._private_pdf_blog_assets = private_pdf_blog_assets
		self._text_chunk_repository = text_chunk_repository

	async def execute(
		self,
		paper_id: str,
		queries: list[str],
		*,
		reader: BlogReader,
		limit: int = 5,
	) -> RagSearchTextResult:
		"""クエリごとに上位 limit 件を検索し、重複を除いてクエリ順に返す。"""
		blog_paper_id = BlogPaperId.from_raw(paper_id)
		published = await self._private_pdf_blog_assets.find_published_blog_for_reader(
			paper_id, reader
		)
		embeddings = await asyncio.gather(
			*(self._query_embedding.embed_query(query, 'bge') for query in queries)
		)
		results = await asyncio.gather(
			*(
				self._text_chunk_repository.query(
					blog_paper_id.root,
					emb,
					limit=limit,
					revision=published.attempt.index_revision if published else None,
				)
				for emb in embeddings
			)
		)
		# 観点の近いクエリは同じチャンクに当たる。最初に当たった位置だけ残す。
		hits = dict.fromkeys(
			RagTextHit(text=c.text, page_number=c.page_number) for chunks in results for c in chunks
		)
		return RagSearchTextResult(chunks=list(hits))
