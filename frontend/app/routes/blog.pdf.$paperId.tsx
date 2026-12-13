import { BookOpenIcon } from 'lucide-react'
import {
  getBlogApiV1BlogPaperIdGet,
  getMyPdfApiV1PdfsPdfIdGet,
} from '~/api/sdk.gen'
import { BlogPostView } from '~/components/blog/blog-post-view'
import { renderPdfBlogMarkdown } from '~/lib/pdf-blog-markdown'
import type { Route } from './+types/blog.pdf.$paperId'

// PDF記事（非公開）用ルート。バックエンドはオーナーの Bearer トークン付き
// リクエストにのみ 200 を返すため、ブラウザ側でユーザーの Supabase セッションを
// 注入する既定クライアントを使って取得する（SEO は不要）。
export async function clientLoader({
  params,
  request,
}: Route.ClientLoaderArgs) {
  const { data, error } = await getBlogApiV1BlogPaperIdGet({
    path: { paper_id: params.paperId },
    throwOnError: false,
    signal: request.signal,
  })
  if (!data)
    throw new Response('Blog post not found', {
      status: error ? 404 : 500,
    })
  const [contentHtml, { data: original }] = await Promise.all([
    renderPdfBlogMarkdown(data.content),
    getMyPdfApiV1PdfsPdfIdGet({
      path: { pdf_id: params.paperId },
      signal: request.signal,
      cache: 'no-store',
    }),
  ])
  return { post: { ...data, contentHtml }, original }
}

export function HydrateFallback() {
  return (
    <main
      className="mx-auto flex min-h-[50vh] max-w-3xl items-center justify-center px-4 py-8"
      aria-busy="true"
    >
      <p className="sr-only">読み込み中</p>
      <BookOpenIcon
        className="size-14 shrink-0 text-muted-foreground animate-pulse"
        aria-hidden
      />
    </main>
  )
}

export function meta({ loaderData }: Route.MetaArgs) {
  if (!loaderData) return [{ title: 'Blog Post | jaXiv' }]
  return [
    { title: `${loaderData.post.title} | jaXiv` },
    { name: 'description', content: loaderData.post.summary },
    // 非公開記事のためクローラーには公開しない。
    { name: 'robots', content: 'noindex' },
  ]
}

export default function PdfBlogPage({
  loaderData,
  params,
}: Route.ComponentProps) {
  const { post, original } = loaderData
  return (
    <BlogPostView
      post={post}
      paperId={params.paperId}
      registeredPdf={
        original && {
          originalUrl: original.view_url,
          translationUrl: original.generations?.find(
            item => item.kind === 'translation',
          )?.translation_url,
        }
      }
    />
  )
}
