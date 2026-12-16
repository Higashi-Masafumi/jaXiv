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
import {
  BlogListPagination,
  parsePageParams,
} from '~/components/blog/blog-list-pagination'
import { BlogPostCard, PaperListCard } from '~/components/blog/blog-post-card'
import { PageHeader } from '~/components/page-header'
import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import { blogPostPath } from '~/lib/blog-path'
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
  if (data) return redirect(blogPostPath(data.pdf_id, 'pdf'))
  return {
    error:
      response?.status === 401
        ? 'PDFを登録するにはログインしてください。'
        : registrationError(error),
  }
}

export default function MyPdf({ loaderData }: Route.ComponentProps) {
  const upload = useFetcher<typeof clientAction>()
  const [selected, setSelected] = useState(false)
  const [showError, setShowError] = useState(false)
  const { data, status, pastBlogs } = loaderData
  const [searchParams] = useSearchParams()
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
                  aria-describedby="my-pdf-data-notice"
                  onChange={event => {
                    setSelected(Boolean(event.currentTarget.files?.length))
                    setShowError(false)
                  }}
                />
                <Button type="submit" disabled={!selected || uploading}>
                  {uploading ? '登録中…' : '登録する'}
                </Button>
              </div>
              <p
                id="my-pdf-data-notice"
                className="mt-2 text-xs text-muted-foreground"
              >
                登録したPDFは、後から日本語PDFやブログを作れるよう、あなただけが見られる場所に保存します。日本語PDFの作成では本文のテキストを、ブログの生成ではPDFを、外部のサービス（Google
                Cloud の Vertex AI、Hugging Face 上の PDF
                解析サービス）に送ります。詳しくは
                <Link
                  to="/terms"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-primary underline"
                >
                  利用規約
                </Link>
                と
                <Link
                  to="/privacy"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-primary underline"
                >
                  プライバシーポリシー
                </Link>
                をご覧ください。
              </p>
              <div role="status" className="sr-only">
                {uploading ? 'PDFを登録中です。' : ''}
              </div>
              {!uploading && showError && upload.data?.error && (
                <p role="alert" className="mt-3 text-sm text-destructive">
                  {upload.data.error}
                </p>
              )}
            </upload.Form>
            {!data && <p role="alert">論文一覧を読み込めませんでした。</p>}
            {pastBlogs && (
              <Suspense fallback={<p role="status">論文を読み込み中…</p>}>
                <Await resolve={pastBlogs}>
                  {blogs => (
                    <>
                      {!blogs && (
                        <p role="alert">過去のブログを読み込めませんでした。</p>
                      )}
                      {data?.items.length || blogs?.items.length ? (
                        <ul
                          id="past-blogs"
                          className="grid gap-3 sm:grid-cols-2"
                        >
                          {data?.items.map(pdf => (
                            <li key={pdf.pdf_id}>
                              <PaperListCard
                                to={blogPostPath(pdf.pdf_id, 'pdf')}
                                title={pdf.file_name}
                                date={pdf.created_at}
                                metadata={
                                  <span className="flex flex-wrap gap-x-3 gap-y-1">
                                    {pdf.generations.map(generation => (
                                      <span key={generation.kind}>
                                        {generation.kind === 'blog'
                                          ? 'ブログ'
                                          : '日本語PDF'}{' '}
                                        {
                                          generationStatusLabel[
                                            generation.status
                                          ]
                                        }
                                      </span>
                                    ))}
                                  </span>
                                }
                              />
                            </li>
                          ))}
                          {blogs?.items.map(post => (
                            <li key={post.paper_id}>
                              <BlogPostCard post={post} showPaperId={false} />
                            </li>
                          ))}
                        </ul>
                      ) : data && blogs ? (
                        <p className="rounded-lg border border-dashed p-6 text-muted-foreground">
                          登録した論文はありません。
                        </p>
                      ) : null}
                      {data && data.total_pages > 1 && (
                        <BlogListPagination
                          currentPage={data.page}
                          totalPages={data.total_pages}
                          pageSize={data.page_size}
                        />
                      )}
                      {blogs && blogs.total_pages > 1 && (
                        <nav
                          aria-label="過去のブログのページ"
                          className="flex gap-4 text-sm"
                        >
                          {[-1, 1].map(offset => {
                            const page = blogs.page + offset
                            if (page < 1 || page > blogs.total_pages)
                              return null
                            const params = new URLSearchParams(searchParams)
                            params.set('blog_page', String(page))
                            return (
                              <Link
                                key={offset}
                                className="text-primary underline"
                                to={`?${params}#past-blogs`}
                              >
                                {offset < 0
                                  ? '過去のブログの前のページ'
                                  : '過去のブログの次のページ'}
                              </Link>
                            )
                          })}
                        </nav>
                      )}
                    </>
                  )}
                </Await>
              </Suspense>
            )}
          </>
        )}
      </div>
    </main>
  )
}
