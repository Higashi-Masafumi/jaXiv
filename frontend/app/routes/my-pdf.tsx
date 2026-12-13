import { Suspense, useState } from 'react'
import {
  Await,
  Link,
  redirect,
  useFetcher,
  useSearchParams,
} from 'react-router'

import {
  listMyBlogsApiV1BlogMyGet,
  listMyPdfsApiV1PdfsGet,
  registerPdfApiV1PdfsPost,
} from '~/api/sdk.gen'
import type { PaginatedBlogPostResponseSchema } from '~/api/types.gen'
import {
  BlogListPagination,
  parsePageParams,
} from '~/components/blog/blog-list-pagination'
import { BlogPostCard } from '~/components/blog/blog-post-card'
import { BlogListSkeleton } from '~/components/blog/blog-card-skeleton'
import { PageHeader } from '~/components/page-header'
import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import { generationStatusLabel } from '~/lib/pdf-generation'
import type { Route } from './+types/my-pdf'

export function meta() {
  return [{ title: 'マイ論文 | jaXiv' }]
}

export async function clientLoader({ request }: Route.ClientLoaderArgs) {
  const url = new URL(request.url)
  const { page, pageSize } = parsePageParams(url)
  const { data, response } = await listMyPdfsApiV1PdfsGet({
    query: { page: Number.isSafeInteger(page) ? page : 1, page_size: pageSize },
    signal: request.signal,
  })
  const status = response?.status
  const blogPage = Number(url.searchParams.get('blog_page') ?? 1)
  const blogPageSize = Number(url.searchParams.get('blog_page_size') ?? 10)
  const pastBlogs =
    status === 401 || status === 403
      ? undefined
      : listMyBlogsApiV1BlogMyGet({
          query: {
            page: Number.isSafeInteger(blogPage) && blogPage > 0 ? blogPage : 1,
            page_size:
              Number.isInteger(blogPageSize) &&
              blogPageSize > 0 &&
              blogPageSize <= 100
                ? blogPageSize
                : 10,
          },
          signal: request.signal,
        }).then(result => result.data)
  return { data, status, pastBlogs }
}

function registrationError(error: unknown) {
  const detail =
    error && typeof error === 'object' && 'detail' in error
      ? error.detail
      : null
  const reason =
    detail && typeof detail === 'object' && 'reason' in detail
      ? detail.reason
      : null
  switch (reason) {
    case 'not_pdf':
      return 'PDFファイルを選択してください。'
    case 'corrupted':
      return 'PDFが破損しているため登録できません。'
    case 'encrypted':
      return '暗号化されたPDFは登録できません。'
    case 'too_large':
      return 'PDFのファイルサイズが上限を超えています。'
    default:
      return 'PDFを登録できませんでした。時間をおいて再試行してください。'
  }
}

export async function clientAction({ request }: Route.ClientActionArgs) {
  const file = (await request.formData()).get('file')
  if (!(file instanceof File) || !file.name) {
    return { error: 'PDFファイルを選択してください。' }
  }

  const { data, error, response } = await registerPdfApiV1PdfsPost({
    body: { file },
    signal: request.signal,
  })
  if (data) return redirect(`/my-pdf/${data.pdf_id}`)
  return {
    error:
      response?.status === 401
        ? 'PDFを登録するにはログインしてください。'
        : registrationError(error),
  }
}

function PastBlogs({
  blogs,
}: {
  blogs: Promise<PaginatedBlogPostResponseSchema | undefined>
}) {
  const [searchParams] = useSearchParams()

  function pageLink(page: number) {
    const params = new URLSearchParams(searchParams)
    params.set('blog_page', String(page))
    return `?${params}#past-blogs`
  }

  return (
    <section aria-labelledby="past-blogs" className="space-y-3 border-t pt-6">
      <h2 id="past-blogs" className="text-lg font-semibold">
        過去に作成したブログ
      </h2>
      <Suspense fallback={<BlogListSkeleton />}>
        <Await resolve={blogs}>
          {data => {
            if (!data)
              return <p role="alert">過去のブログを読み込めませんでした。</p>
            if (!data.total)
              return (
                <p className="text-sm text-muted-foreground">
                  過去に作成したブログはありません。
                </p>
              )
            return (
              <>
                <ul className="grid gap-3 sm:grid-cols-2">
                  {data.items.map(post => (
                    <li key={post.paper_id}>
                      <BlogPostCard post={post} showPaperId={false} />
                    </li>
                  ))}
                </ul>
                {data.total_pages > 1 && (
                  <nav
                    aria-label="過去のブログのページ"
                    className="flex flex-wrap gap-4 text-sm"
                  >
                    {data.page > 1 && (
                      <Link
                        className="text-primary underline"
                        to={pageLink(data.page - 1)}
                      >
                        前のページ
                      </Link>
                    )}
                    <span>
                      {data.page} / {data.total_pages}
                    </span>
                    {data.page < data.total_pages && (
                      <Link
                        className="text-primary underline"
                        to={pageLink(data.page + 1)}
                      >
                        次のページ
                      </Link>
                    )}
                  </nav>
                )}
              </>
            )
          }}
        </Await>
      </Suspense>
    </section>
  )
}

export default function MyPdf({ loaderData }: Route.ComponentProps) {
  const upload = useFetcher<typeof clientAction>()
  const [selected, setSelected] = useState(false)
  const [showError, setShowError] = useState(false)
  const { data, status, pastBlogs } = loaderData
  const uploading = upload.state !== 'idle'

  return (
    <main className="h-full overflow-y-auto px-4 pb-10 pt-14 sm:px-6 sm:py-10">
      <div className="mx-auto max-w-4xl space-y-6">
        <PageHeader title="マイ論文" />
        {status === 401 || status === 403 ? (
          <p>
            マイ論文を使うには
            <Link className="text-primary underline" to="/login">
              ログイン
            </Link>
            してください。
          </p>
        ) : (
          <>
            <h2 className="text-lg font-semibold">登録済みPDF</h2>
            <upload.Form
              method="post"
              encType="multipart/form-data"
              onSubmit={() => setShowError(true)}
            >
              <label
                htmlFor="my-pdf-file"
                className="mb-2 block text-sm font-medium"
              >
                PDFファイル
              </label>
              <div className="flex flex-col gap-3 sm:flex-row">
                <Input
                  id="my-pdf-file"
                  name="file"
                  type="file"
                  accept=".pdf,application/pdf"
                  disabled={uploading}
                  required
                  onChange={event => {
                    setSelected(Boolean(event.currentTarget.files?.length))
                    setShowError(false)
                  }}
                />
                <Button type="submit" disabled={!selected || uploading}>
                  {uploading ? '登録中…' : '登録する'}
                </Button>
              </div>
              <div role="status" className="sr-only">
                {uploading ? 'PDFを登録中です。' : ''}
              </div>
              {!uploading && showError && upload.data?.error && (
                <p role="alert" className="mt-3 text-sm text-destructive">
                  {upload.data.error}
                </p>
              )}
            </upload.Form>
            {!data ? (
              <p role="alert">
                PDF一覧を読み込めませんでした。ページを開き直してください。
              </p>
            ) : data.total === 0 ? (
              <p className="rounded-lg border border-dashed p-6 text-muted-foreground">
                登録済みのPDFはありません。
              </p>
            ) : (
              <>
                <ul className="divide-y rounded-lg border">
                  {data.items.map(pdf => (
                    <li key={pdf.pdf_id}>
                      <Link
                        className="block break-all p-4 font-medium hover:bg-muted"
                        to={`/my-pdf/${pdf.pdf_id}`}
                      >
                        {pdf.file_name}
                        <span className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                          {pdf.generations.map(generation => (
                            <span key={generation.kind}>
                              {generation.kind === 'blog'
                                ? 'ブログ'
                                : '日本語PDF'}{' '}
                              {generationStatusLabel[generation.status]}
                            </span>
                          ))}
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
                <BlogListPagination
                  currentPage={data.page}
                  totalPages={data.total_pages}
                  pageSize={data.page_size}
                />
              </>
            )}
            {pastBlogs && <PastBlogs blogs={pastBlogs} />}
          </>
        )}
      </div>
    </main>
  )
}
