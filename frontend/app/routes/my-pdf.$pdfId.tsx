import { Link, useRevalidator } from 'react-router'

import { getMyPdfApiV1PdfsPdfIdGet } from '~/api/sdk.gen'
import { PageHeader } from '~/components/page-header'
import { Button } from '~/components/ui/button'
import { blogPostPath } from '~/lib/blog-path'
import type { Route } from './+types/my-pdf.$pdfId'

export function meta() {
  return [{ title: 'PDFの詳細 | jaXiv' }]
}

export async function clientLoader({
  params,
  request,
}: Route.ClientLoaderArgs) {
  const { data, response } = await getMyPdfApiV1PdfsPdfIdGet({
    path: { pdf_id: params.pdfId },
    signal: request.signal,
    cache: 'no-store',
  })
  return { data, status: response?.status }
}

export default function MyPdfDetail({ loaderData }: Route.ComponentProps) {
  const { data, status } = loaderData
  const blog = data?.generations.find(
    generation =>
      generation.kind === 'blog' && generation.status === 'succeeded',
  )
  const revalidator = useRevalidator()
  const refreshing = revalidator.state !== 'idle'

  return (
    <main className="h-full overflow-y-auto px-4 pb-10 pt-14 sm:px-6 sm:py-10">
      <div className="mx-auto max-w-4xl space-y-5">
        <Link to="/my-pdf" className="text-sm text-primary underline">
          マイ論文へ
        </Link>
        {data && (
          <div className="break-all">
            <PageHeader title={data.file_name} />
          </div>
        )}
        {data && (
          <p className="text-sm text-muted-foreground">
            登録日{' '}
            <time dateTime={data.created_at}>
              {new Intl.DateTimeFormat('ja-JP', { dateStyle: 'long' }).format(
                new Date(data.created_at),
              )}
            </time>
          </p>
        )}
        {blog?.blog_post_id && data && (
          <Button asChild variant="outline">
            <Link to={blogPostPath(data.pdf_id, 'pdf')}>
              生成済みブログを開く
            </Link>
          </Button>
        )}
        <section aria-labelledby="original-pdf-heading" className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="original-pdf-heading" className="text-lg font-semibold">
              原本プレビュー
            </h2>
            <Button
              variant="outline"
              disabled={refreshing}
              onClick={() => void revalidator.revalidate()}
            >
              {refreshing ? '再取得中…' : 'プレビューを再取得'}
            </Button>
          </div>
          {data ? (
            <iframe
              title="原本PDF"
              src={data.view_url}
              className="h-[65vh] min-h-64 w-full rounded-lg border"
            />
          ) : (
            <p role="alert">
              {status === 404
                ? 'PDFが見つかりません。'
                : status === 401 || status === 403
                  ? 'PDFを表示するにはログインしてください。'
                  : 'PDFを読み込めませんでした。'}
            </p>
          )}
        </section>
      </div>
    </main>
  )
}
