from application.services.private_pdf_blog_assets import PrivatePdfBlogAssets
from domain.entities.blog import BlogPost
from domain.repositories import IBlogPostRepository
from domain.value_objects.user_id import UserId


class GetBlogPostUseCase:
	def __init__(
		self,
		blog_post_repository: IBlogPostRepository,
		private_pdf_blog_assets: PrivatePdfBlogAssets,
	):
		self._blog_post_repository = blog_post_repository
		self._private_pdf_blog_assets = private_pdf_blog_assets

	async def execute(self, paper_id: str, user_id: UserId | None = None) -> BlogPost | None:
		post = await self._blog_post_repository.find_by_paper_id(paper_id)
		if post is None or not post.source_type.is_pdf:
			return post
		if user_id is None or post.user_id != user_id:
			return None
		published = await self._private_pdf_blog_assets.find_published_blog_for_reader(
			paper_id, user_id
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
