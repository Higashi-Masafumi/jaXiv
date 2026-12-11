from application.services.private_pdf_blog_assets import PrivatePdfBlogAssets
from domain.entities.blog import BlogPost
from domain.services.blog_read_policy import BlogReadPolicy
from domain.repositories import IBlogPostRepository
from domain.value_objects.blog_reader import BlogReader


class GetBlogPostUseCase:
	def __init__(
		self,
		blog_post_repository: IBlogPostRepository,
		private_pdf_blog_assets: PrivatePdfBlogAssets,
	):
		self._blog_post_repository = blog_post_repository
		self._private_pdf_blog_assets = private_pdf_blog_assets

	async def execute(self, paper_id: str, reader: BlogReader) -> BlogPost | None:
		post = await self._blog_post_repository.find_by_paper_id(paper_id)
		if post is None or not BlogReadPolicy.can_read_article(post, reader):
			return None
		if not post.source_type.is_pdf:
			return post
		published = await self._private_pdf_blog_assets.find_published_blog_for_reader(
			paper_id, reader
		)
		if published is None:
			return post
		post.source_url = await self._private_pdf_blog_assets.sign_original(published.pdf)
		post.content = (
			await self._private_pdf_blog_assets.replace_figure_references_with_signed_urls(
				post.content, published.attempt
			)
		)
		return post
