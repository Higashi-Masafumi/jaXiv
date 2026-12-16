import { useEffect, useState } from 'react'
import { useRevalidator, useSearchParams } from 'react-router'
import { BlogPaperChat } from '~/components/blog-paper-chat'
import { GenerationCard } from '~/components/pdf-generation-card'
import { Button } from '~/components/ui/button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '~/components/ui/tabs'
import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup,
} from '~/components/ui/resizable'
import { useIsMobile } from '~/hooks/use-mobile'
import type {
  BlogPostResponseSchema,
  UploadedPdfDetailResponseSchema,
} from '~/api/types.gen'
import { blogPostPath } from '~/lib/blog-path'
import { sourcePdfAtPage } from '~/lib/chat-citations'

export type BlogPostWithHtml = BlogPostResponseSchema & { contentHtml: string }

const CHAT_NEEDS_BLOG = 'ブログを生成すると、論文について質問できます。'
// Signed PDF URLs last 10 minutes (UploadedPdf.VIEW_URL_TTL); take a newer one
// well before then.
const SIGNED_URL_FRESH_MS = 8 * 60 * 1000

/**
 * A registered PDF, opened at a page. It keeps the URL it opened with: the
 * status polls bring newly signed URLs, which must not reload what is being
 * read. It takes the latest URL when it opens, fetching a new one first if the
 * latest has nearly expired.
 */
function PdfFrame({
  title,
  url,
  fetchedAt,
  page,
}: {
  title: string
  url: string
  fetchedAt: number
  page: number
}) {
  const { state, revalidate } = useRevalidator()
  const [shownUrl, setShownUrl] = useState<string>()
  const fresh = Date.now() - fetchedAt < SIGNED_URL_FRESH_MS
  if (!shownUrl && fresh) setShownUrl(url)

  useEffect(() => {
    if (!shownUrl && !fresh && state === 'idle') void revalidate()
  }, [shownUrl, fresh, state, revalidate])

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <Button
        variant="ghost"
        size="sm"
        className="self-end"
        disabled={state !== 'idle'}
        onClick={() => {
          setShownUrl(undefined)
          void revalidate()
        }}
      >
        表示されないときは再読み込み
      </Button>
      {shownUrl ? (
        <iframe
          title={title}
          src={`${shownUrl}#page=${page}`}
          className="min-h-0 w-full flex-1 border-0"
        />
      ) : (
        <p role="status" className="text-sm text-muted-foreground">
          PDFを読み込み中…
        </p>
      )}
    </div>
  )
}

// arXiv記事（SSR）とPDF記事（clientLoader）で共通の表示コンポーネント。
// 登録したPDFは、記事がまだなくても原本（registeredPdf）だけで開ける。
export function BlogPostView({
  post,
  paperId,
  registeredPdf,
  registeredPdfFetchedAt = 0,
}: {
  post?: BlogPostWithHtml
  paperId: string
  registeredPdf?: UploadedPdfDetailResponseSchema
  /** When registeredPdf (and its signed URLs) was fetched, in ms since the epoch. */
  registeredPdfFetchedAt?: number
}) {
  const isMobile = useIsMobile()
  const revalidator = useRevalidator()
  const [searchParams] = useSearchParams()
  const sourcePage = Number(searchParams.get('sourcePage'))
  const originalPdf = sourcePdfAtPage(
    registeredPdf?.view_url ?? post?.source_url,
    sourcePage,
  )
  const citedPage = Number.isSafeInteger(sourcePage) && sourcePage > 0
  const defaultTab =
    registeredPdf && searchParams.get('tab') === 'translation'
      ? 'japanese-pdf'
      : originalPdf && citedPage
        ? 'pdf'
        : 'blog'
  // The original and the Japanese PDF open at the page a chat answer cited.
  const page = citedPage ? sourcePage : 1
  const articlePath = originalPdf
    ? blogPostPath(paperId, post?.source_type ?? 'pdf')
    : undefined
  const sourceLink = post?.source_type === 'arxiv' ? post.source_url : undefined
  const blogGeneration = registeredPdf?.generations.find(
    generation => generation.kind === 'blog',
  )
  const translationGeneration = registeredPdf?.generations.find(
    generation => generation.kind === 'translation',
  )

  useEffect(() => {
    import('zenn-embed-elements')
  }, [])

  const blogPanel = post ? (
    <div className="mx-auto max-w-3xl">
      {(post.authors.length > 0 || sourceLink) && (
        <header className="mb-8 space-y-2">
          {post.authors.length > 0 && (
            <p className="text-sm text-muted-foreground">
              {post.authors.join(', ')}
            </p>
          )}
          {sourceLink && (
            <a
              href={sourceLink}
              target="_blank"
              rel="noreferrer"
              className="text-sm text-primary hover:underline"
            >
              {sourceLink}
            </a>
          )}
        </header>
      )}

      <div
        className="znc"
        dangerouslySetInnerHTML={{ __html: post.contentHtml }}
      />
    </div>
  ) : (
    <div className="mx-auto max-w-3xl space-y-4">
      <h1 className="break-all text-2xl font-bold tracking-tight">
        {registeredPdf?.file_name}
      </h1>
      {blogGeneration?.status === 'succeeded' ? (
        // The blog exists but its article could not be fetched: fetch it again
        // rather than generating it anew.
        <div className="space-y-3 rounded-lg border p-4">
          <p role="alert" className="text-sm text-destructive">
            記事を取得できませんでした。
          </p>
          <Button
            variant="outline"
            disabled={revalidator.state !== 'idle'}
            onClick={() => void revalidator.revalidate()}
          >
            記事を再取得
          </Button>
        </div>
      ) : (
        blogGeneration &&
        registeredPdf && (
          <GenerationCard
            generation={blogGeneration}
            enabled={registeredPdf.enabled_generation_kinds.includes('blog')}
            pdfId={paperId}
          />
        )
      )}
    </div>
  )

  const pdfPanel = (
    <div className="mx-auto flex min-h-0 w-full max-w-3xl flex-1 flex-col">
      {registeredPdf ? (
        <PdfFrame
          title="論文PDF"
          url={registeredPdf.view_url}
          fetchedAt={registeredPdfFetchedAt}
          page={page}
        />
      ) : (
        <iframe
          title="論文PDF"
          src={originalPdf}
          className="min-h-0 w-full flex-1 border-0"
        />
      )}
    </div>
  )

  const japanesePanel = registeredPdf && (
    <TabsContent
      value="japanese-pdf"
      className="mt-0 flex min-h-0 flex-1 flex-col gap-3 overflow-hidden data-[state=inactive]:hidden"
    >
      <div className="mx-auto flex min-h-0 w-full max-w-3xl flex-1 flex-col gap-3">
        {translationGeneration && (
          <GenerationCard
            generation={translationGeneration}
            enabled={registeredPdf.enabled_generation_kinds.includes(
              'translation',
            )}
            pdfId={paperId}
          />
        )}
        {translationGeneration?.translation_url && (
          <PdfFrame
            title="日本語PDF"
            url={translationGeneration.translation_url}
            fetchedAt={registeredPdfFetchedAt}
            page={page}
          />
        )}
      </div>
    </TabsContent>
  )
  const pdfTabs = (
    <>
      <TabsTrigger value="pdf">{registeredPdf ? '原文PDF' : 'PDF'}</TabsTrigger>
      {registeredPdf && (
        <TabsTrigger value="japanese-pdf">日本語PDF</TabsTrigger>
      )}
    </>
  )

  // Mobile: a single column with the chat as a third tab. The side-by-side
  // resizable split is unusable below ~768px.
  if (isMobile) {
    return (
      <div className="h-svh overflow-hidden">
        <Tabs
          defaultValue={defaultTab}
          className="flex h-full min-h-0 flex-col gap-3 px-4 pb-2 pt-3"
        >
          <TabsList
            variant="line"
            className="h-9 w-full shrink-0 justify-start pl-10"
          >
            <TabsTrigger value="blog">ブログ</TabsTrigger>
            {pdfTabs}
            <TabsTrigger value="chat">アシスタント</TabsTrigger>
          </TabsList>

          <TabsContent
            value="blog"
            className="mt-0 min-h-0 flex-1 overflow-y-auto data-[state=inactive]:hidden"
          >
            {blogPanel}
          </TabsContent>

          <TabsContent
            value="pdf"
            className="mt-0 flex min-h-0 flex-1 flex-col overflow-hidden data-[state=inactive]:hidden"
          >
            {pdfPanel}
          </TabsContent>
          {japanesePanel}

          <TabsContent
            value="chat"
            className="mt-0 -mx-4 flex min-h-0 flex-1 flex-col overflow-hidden border-t border-border/40 data-[state=inactive]:hidden"
          >
            <BlogPaperChat
              paperId={paperId}
              articlePath={articlePath}
              unavailableNotice={post ? undefined : CHAT_NEEDS_BLOG}
            />
          </TabsContent>
        </Tabs>
      </div>
    )
  }

  return (
    <div className="h-screen overflow-hidden">
      <ResizablePanelGroup orientation="horizontal">
        <ResizablePanel defaultSize={62} minSize={30}>
          <div className="flex h-full min-h-0 flex-col px-4 py-8">
            <Tabs
              defaultValue={defaultTab}
              className="flex min-h-0 flex-1 flex-col gap-4"
            >
              <TabsList
                variant="line"
                className="h-9 w-full max-w-md shrink-0 justify-start"
              >
                <TabsTrigger value="blog">ブログ</TabsTrigger>
                {pdfTabs}
              </TabsList>

              <TabsContent
                value="blog"
                className="mt-0 min-h-0 flex-1 overflow-y-auto data-[state=inactive]:hidden"
              >
                {blogPanel}
              </TabsContent>

              <TabsContent
                value="pdf"
                className="mt-0 flex min-h-0 flex-1 flex-col overflow-hidden data-[state=inactive]:hidden"
              >
                {pdfPanel}
              </TabsContent>
              {japanesePanel}
            </Tabs>
          </div>
        </ResizablePanel>

        <ResizableHandle withHandle />

        <ResizablePanel
          defaultSize={38}
          minSize={20}
          className="min-h-0 overflow-hidden"
        >
          <BlogPaperChat
            paperId={paperId}
            articlePath={articlePath}
            unavailableNotice={post ? undefined : CHAT_NEEDS_BLOG}
          />
        </ResizablePanel>
      </ResizablePanelGroup>
    </div>
  )
}
