import markdownToHtml from 'zenn-markdown-html'
import { BookOpenIcon } from 'lucide-react'
import { useEffect } from 'react'
import { useRevalidator } from 'react-router'
import {
  getBlogApiV1BlogPaperIdGet,
  getMyPdfApiV1PdfsPdfIdGet,
} from '~/api/sdk.gen'
import { BlogPostView } from '~/components/blog/blog-post-view'
import { requestGeneration } from '~/components/pdf-generation-card'
import { isGenerationActive } from '~/lib/pdf-generation'
import type { Route } from './+types/blog.pdf.$paperId'

const POLL_INTERVAL_MS = 3000

// The API answers these when the ID is not this user's (or does not exist): the
// same "not found" for both, so other users' PDFs cannot be told apart from
// missing ones. 422 is an ID the API cannot parse.
const NOT_FOUND_STATUSES = new Set([401, 403, 404, 422])

// PDF記事（非公開）用ルート。バックエンドはオーナーの Bearer トークン付き
// リクエストにのみ 200 を返すため、ブラウザ側でユーザーの Supabase セッションを
// 注入する既定クライアントを使って取得する（SEO は不要）。
// 登録した原本は、記事がまだなくても開ける。旧PDF記事は原本の登録がない。
export async function clientLoader({
  params,
  request,
}: Route.ClientLoaderArgs) {
  const [blog, original] = await Promise.all([
    getBlogApiV1BlogPaperIdGet({
      path: { paper_id: params.paperId },
      signal: request.signal,
    }),
    getMyPdfApiV1PdfsPdfIdGet({
      path: { pdf_id: params.paperId },
      signal: request.signal,
      cache: 'no-store',
    }),
  ])
  // Whether each request failed for a reason other than "not found": a server
  // error, or a network error that left no response at all. Such a failure must
  // not read as "no article yet" or "not found".
  const originalFailed =
    !original.data && !NOT_FOUND_STATUSES.has(original.response?.status ?? 0)
  const blogFailed =
    !blog.data && !NOT_FOUND_STATUSES.has(blog.response?.status ?? 0)
  // When only the article fails, the registered PDF's generation status still
  // tells whether it exists, and the page offers to fetch it again.
  if (originalFailed || (blogFailed && !original.data))
    throw new Response('PDF blog unavailable', { status: 503 })
  if (!blog.data && !original.data)
    throw new Response('Blog post not found', { status: 404 })
  const post = blog.data && {
    ...blog.data,
    contentHtml: await markdownToHtml(blog.data.content),
  }
  return { post, original: original.data, fetchedAt: Date.now() }
}

export async function clientAction({
  params,
  request,
}: Route.ClientActionArgs) {
  return requestGeneration(params.paperId, request)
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
  const { post, original } = loaderData
  return [
    { title: `${post?.title ?? original?.file_name} | jaXiv` },
    { name: 'description', content: post?.summary ?? '' },
    // 非公開記事のためクローラーには公開しない。
    { name: 'robots', content: 'noindex' },
  ]
}

export default function PdfBlogPage({
  loaderData,
  params,
}: Route.ComponentProps) {
  const { post, original, fetchedAt } = loaderData
  const { state, revalidate } = useRevalidator()
  const active = original?.generations.some(isGenerationActive) ?? false

  // While a generation runs, fetch the status (and the article once it is done)
  // again; the open tab stays as it is.
  useEffect(() => {
    if (!active || state !== 'idle') return
    const timer = window.setTimeout(() => void revalidate(), POLL_INTERVAL_MS)
    return () => window.clearTimeout(timer)
  }, [active, state, revalidate])

  // A new ID starts from scratch, so nothing from the previous paper (or chat) stays.
  return (
    <BlogPostView
      key={params.paperId}
      post={post}
      paperId={params.paperId}
      registeredPdf={original}
      registeredPdfFetchedAt={fetchedAt}
    />
  )
}
