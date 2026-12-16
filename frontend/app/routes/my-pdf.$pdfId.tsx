import { useEffect, useRef, useState } from 'react'
import { Link, useRevalidator, useSearchParams } from 'react-router'

import { getMyPdfApiV1PdfsPdfIdGet } from '~/api/sdk.gen'
import type {
  GenerationDetailSchema,
  UploadedPdfDetailResponseSchema,
} from '~/api/types.gen'
import { PageHeader } from '~/components/page-header'
import {
  GenerationCard,
  requestGeneration,
} from '~/components/pdf-generation-card'
import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '~/components/ui/tabs'
import { isGenerationActive } from '~/lib/pdf-generation'
import type { Route } from './+types/my-pdf.$pdfId'

const POLL_INTERVAL_MS = 3000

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

export async function clientAction({
  params,
  request,
}: Route.ClientActionArgs) {
  return requestGeneration(params.pdfId, request)
}

function PdfPreview({
  pdf,
  generation,
}: {
  pdf: UploadedPdfDetailResponseSchema
  generation?: GenerationDetailSchema
}) {
  const [searchParams] = useSearchParams()
  const translatedUrl = generation?.translation_url
  const [sourceUrl, setSourceUrl] = useState(pdf.view_url)
  const [translation, setTranslation] = useState(translatedUrl)
  if (!translation && translatedUrl) setTranslation(translatedUrl)
  const [page, setPage] = useState(1)
  const [revision, setRevision] = useState(0)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState(false)

  async function refresh() {
    setRefreshing(true)
    setError(false)
    const { data } = await getMyPdfApiV1PdfsPdfIdGet({
      path: { pdf_id: pdf.pdf_id },
      cache: 'no-store',
    })
    if (data) {
      setSourceUrl(data.view_url)
      setTranslation(
        data.generations.find(generation => generation.kind === 'translation')
          ?.translation_url,
      )
      setRevision(value => value + 1)
    } else setError(true)
    setRefreshing(false)
  }

  function preview(title: string, url: string) {
    return (
      <iframe
        key={revision}
        title={title}
        src={`${url}#page=${page}`}
        className="h-[65vh] min-h-64 w-full rounded-lg border"
      />
    )
  }

  return (
    <Tabs
      defaultValue={
        searchParams.get('tab') === 'translation' ? 'translation' : 'original'
      }
    >
      <div className="flex flex-wrap items-center gap-2">
        <TabsList aria-label="PDFの種類">
          <TabsTrigger value="original">原文PDF</TabsTrigger>
          <TabsTrigger value="translation">日本語PDF</TabsTrigger>
        </TabsList>
        <label htmlFor="preview-page" className="text-sm">
          ページ
        </label>
        <Input
          id="preview-page"
          type="number"
          min={1}
          max={30}
          value={page}
          className="w-20"
          onChange={event => {
            const next = event.currentTarget.valueAsNumber
            if (Number.isInteger(next) && next >= 1 && next <= 30) setPage(next)
          }}
        />
        <Button
          variant="outline"
          className="sm:ml-auto"
          disabled={refreshing}
          onClick={() => void refresh()}
        >
          {refreshing ? '再取得中…' : 'プレビューを再取得'}
        </Button>
      </div>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          プレビューを再取得できませんでした。
        </p>
      )}
      <TabsContent value="original">
        {preview('原文PDF', sourceUrl)}
      </TabsContent>
      <TabsContent value="translation" className="space-y-3">
        {generation && (
          <GenerationCard
            pdfId={pdf.pdf_id}
            generation={generation}
            enabled={
              pdf.enabled_generation_kinds?.includes('translation') ?? false
            }
          />
        )}
        {translation && preview('日本語PDF', translation)}
      </TabsContent>
    </Tabs>
  )
}

export default function MyPdfDetail({
  loaderData,
  params,
}: Route.ComponentProps) {
  const { state, revalidate } = useRevalidator()
  const lastSuccessful = useRef<UploadedPdfDetailResponseSchema | undefined>(
    undefined,
  )
  const { status } = loaderData
  useEffect(() => {
    if (loaderData.data) lastSuccessful.current = loaderData.data
  }, [loaderData.data])
  const data =
    loaderData.data ??
    (status !== 401 &&
    status !== 403 &&
    status !== 404 &&
    lastSuccessful.current?.pdf_id === params.pdfId
      ? lastSuccessful.current
      : undefined)
  const active = data?.generations.some(isGenerationActive) ?? false
  const blog = data?.generations.find(generation => generation.kind === 'blog')
  const translation = data?.generations.find(
    generation => generation.kind === 'translation',
  )

  useEffect(() => {
    if (!active || state !== 'idle') return
    const timer = window.setTimeout(() => void revalidate(), POLL_INTERVAL_MS)
    return () => window.clearTimeout(timer)
  }, [active, state, revalidate])

  return (
    <main className="h-full overflow-y-auto px-4 pb-10 pt-14 sm:px-6 sm:py-10">
      <div className="mx-auto max-w-4xl space-y-5">
        <Link to="/my-pdf" className="text-sm text-primary underline">
          マイ論文へ
        </Link>
        {data ? (
          <>
            <div className="break-all">
              <PageHeader title={data.file_name} />
            </div>
            <p className="text-sm text-muted-foreground">
              登録日{' '}
              <time dateTime={data.created_at}>
                {new Intl.DateTimeFormat('ja-JP', { dateStyle: 'long' }).format(
                  new Date(data.created_at),
                )}
              </time>
            </p>
            {blog && (
              <GenerationCard
                key={`blog-${data.pdf_id}`}
                pdfId={data.pdf_id}
                generation={blog}
                enabled={
                  data.enabled_generation_kinds?.includes('blog') ?? false
                }
              />
            )}
            <PdfPreview key={data.pdf_id} pdf={data} generation={translation} />
          </>
        ) : (
          <p role="alert">
            {status === 404
              ? 'PDFが見つかりません。'
              : status === 401 || status === 403
                ? 'PDFを表示するにはログインしてください。'
                : 'PDFを読み込めませんでした。'}
          </p>
        )}
      </div>
    </main>
  )
}
