import { useState } from 'react'
import { Link, redirect, useFetcher } from 'react-router'

import { listMyPdfsApiV1PdfsGet, registerPdfApiV1PdfsPost } from '~/api/sdk.gen'
import {
  BlogListPagination,
  parsePageParams,
} from '~/components/blog/blog-list-pagination'
import { PageHeader } from '~/components/page-header'
import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import type { Route } from './+types/my-pdf'

export function meta() {
  return [{ title: 'マイPDF | jaXiv' }]
}

export async function clientLoader({ request }: Route.ClientLoaderArgs) {
  const { page, pageSize } = parsePageParams(new URL(request.url))
  const { data, response } = await listMyPdfsApiV1PdfsGet({
    query: { page: Number.isSafeInteger(page) ? page : 1, page_size: pageSize },
    signal: request.signal,
  })
  return { data, status: response?.status }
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

export default function MyPdf({ loaderData }: Route.ComponentProps) {
  const upload = useFetcher<typeof clientAction>()
  const [selected, setSelected] = useState(false)
  const [showError, setShowError] = useState(false)
  const { data, status } = loaderData
  const uploading = upload.state !== 'idle'

  return (
    <main className="h-full overflow-y-auto px-4 pb-10 pt-14 sm:px-6 sm:py-10">
      <div className="mx-auto max-w-4xl space-y-6">
        <PageHeader title="マイPDF" />
        {status === 401 || status === 403 ? (
          <p>
            マイPDFを使うには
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
          </>
        )}
      </div>
    </main>
  )
}
