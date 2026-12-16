import { useState } from 'react'
import { useFetcher } from 'react-router'

import {
  downloadLayoutTranslationApiV1PdfsPdfIdArtifactsLayoutTranslationDownloadGet,
  requestGenerationApiV1PdfsPdfIdJobsPost,
} from '~/api/sdk.gen'
import type { GenerationDetailSchema } from '~/api/types.gen'
import { Button } from '~/components/ui/button'
import { Progress } from '~/components/ui/progress'
import { generationStatusLabel, isGenerationActive } from '~/lib/pdf-generation'

export type GenerationRequestResult = { error?: string }

/**
 * Requests the generation the card's form posts (kind, retry_failed) for an uploaded PDF.
 * Route actions that render a GenerationCard call this.
 */
export async function requestGeneration(
  pdfId: string,
  request: Request,
): Promise<GenerationRequestResult> {
  const form = await request.formData()
  const kind = form.get('kind')
  if (kind !== 'blog' && kind !== 'translation') {
    return { error: '生成種別を確認してください。' }
  }
  const { data, response } = await requestGenerationApiV1PdfsPdfIdJobsPost({
    path: { pdf_id: pdfId },
    body: { kind, retry_failed: form.get('retry_failed') === 'true' },
    signal: request.signal,
  })
  if (data) return {}
  if (response?.status === 429)
    return {
      error:
        '今月の生成回数の上限に達しました。ブログと日本語PDFは同じ回数枠（無料プランは月10回、有料プランは月100回）を使います。',
    }
  if (response?.status === 503)
    return { error: '現在、この生成機能は利用できません。' }
  return {
    error: '生成を依頼できませんでした。時間をおいて再試行してください。',
  }
}

export function GenerationCard({
  generation,
  enabled,
  pdfId,
}: {
  generation: GenerationDetailSchema
  enabled: boolean
  pdfId: string
}) {
  const fetcher = useFetcher<GenerationRequestResult>()
  const blog = generation.kind === 'blog'
  const name = blog ? 'ブログ' : '日本語PDF'
  const active = isGenerationActive(generation)
  const failed = generation.status === 'failed'
  const succeeded = generation.status === 'succeeded'
  const canRequest =
    enabled && (failed || generation.status === 'not_requested')
  const [downloading, setDownloading] = useState(false)
  const [downloadError, setDownloadError] = useState(false)

  async function downloadTranslation() {
    setDownloading(true)
    setDownloadError(false)
    const { data } =
      await downloadLayoutTranslationApiV1PdfsPdfIdArtifactsLayoutTranslationDownloadGet(
        {
          path: { pdf_id: pdfId },
          cache: 'no-store',
        },
      )
    if (data) window.location.assign(data.url)
    else setDownloadError(true)
    setDownloading(false)
  }

  return (
    <section aria-label={name} className="space-y-3 rounded-lg border p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold">{name}</h2>
        <span role="status" className="text-sm text-muted-foreground">
          {generationStatusLabel[generation.status]}
        </span>
      </div>
      {generation.status === 'running' && generation.progress != null && (
        <div className="flex items-center gap-3">
          <Progress value={generation.progress} aria-label={`${name}の進捗`} />
          <span className="text-sm tabular-nums text-muted-foreground">
            {generation.progress}%
          </span>
        </div>
      )}
      {active && (
        <p className="text-sm text-muted-foreground">
          画面を閉じても処理は続きます。
        </p>
      )}
      {failed && (
        <p className="break-words text-sm text-destructive">
          {generation.error_message || '生成できませんでした。'}
        </p>
      )}
      {!enabled && (failed || generation.status === 'not_requested') && (
        <p className="text-sm text-muted-foreground">
          この環境では{blog ? 'ブログ生成' : '日本語PDFの作成'}
          を利用できません。
        </p>
      )}
      {canRequest && (
        <fetcher.Form method="post">
          <input type="hidden" name="kind" value={generation.kind} />
          <input type="hidden" name="retry_failed" value={String(failed)} />
          <Button type="submit" disabled={fetcher.state !== 'idle'}>
            {failed
              ? blog
                ? 'ブログを再試行'
                : '日本語PDFを再試行'
              : blog
                ? 'ブログを生成'
                : '日本語PDFを作成'}
          </Button>
        </fetcher.Form>
      )}
      {fetcher.state === 'idle' && fetcher.data?.error && (
        <p role="alert" className="text-sm text-destructive">
          {fetcher.data.error}
        </p>
      )}
      {succeeded && !blog && (
        <Button
          variant="outline"
          disabled={downloading}
          onClick={() => void downloadTranslation()}
        >
          日本語PDFをダウンロード
        </Button>
      )}
      {downloadError && (
        <p role="alert" className="text-sm text-destructive">
          日本語PDFを取得できませんでした。
        </p>
      )}
    </section>
  )
}
