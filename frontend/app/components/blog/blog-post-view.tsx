import { useEffect } from 'react'
import { Link, useSearchParams } from 'react-router'
import { BlogPaperChat } from '~/components/blog-paper-chat'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '~/components/ui/tabs'
import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup,
} from '~/components/ui/resizable'
import { useIsMobile } from '~/hooks/use-mobile'
import type { BlogPostResponseSchema } from '~/api/types.gen'
import { blogPostPath } from '~/lib/blog-path'
import { sourcePdfAtPage } from '~/lib/chat-citations'

export type BlogPostWithHtml = BlogPostResponseSchema & { contentHtml: string }

// arXiv記事（SSR）とPDF記事（clientLoader）で共通の表示コンポーネント。
export function BlogPostView({
  post,
  paperId,
  registeredPdf,
}: {
  post: BlogPostWithHtml
  paperId: string
  registeredPdf?: { originalUrl: string; translationUrl?: string | null }
}) {
  const isMobile = useIsMobile()
  const [searchParams] = useSearchParams()
  const sourcePage = Number(searchParams.get('sourcePage'))
  const originalPdf = sourcePdfAtPage(
    registeredPdf?.originalUrl ?? post.source_url,
    sourcePage,
  )
  const defaultTab =
    originalPdf && Number.isSafeInteger(sourcePage) && sourcePage > 0
      ? 'pdf'
      : 'blog'
  const articlePath = originalPdf
    ? blogPostPath(paperId, post.source_type)
    : undefined
  const sourceLink = post.source_type === 'arxiv' ? post.source_url : undefined

  useEffect(() => {
    import('zenn-embed-elements')
  }, [])

  const blogPanel = (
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
  )

  const pdfPanel = (
    <div className="mx-auto flex min-h-0 w-full max-w-3xl flex-1 flex-col">
      <iframe
        title="論文PDF"
        src={originalPdf}
        className="min-h-0 w-full flex-1 border-0"
      />
    </div>
  )

  const japanesePanel = registeredPdf && (
    <TabsContent
      value="japanese-pdf"
      className="mt-0 flex min-h-0 flex-1 flex-col gap-3 overflow-hidden data-[state=inactive]:hidden"
    >
      <Link
        to={`/my-pdf/${paperId}?tab=translation`}
        className="text-sm text-primary underline"
      >
        {registeredPdf.translationUrl
          ? '日本語PDFのダウンロードへ'
          : '日本語PDFの作成・進捗を確認'}
      </Link>
      {registeredPdf.translationUrl && (
        <iframe
          title="日本語PDF"
          src={registeredPdf.translationUrl}
          className="min-h-0 w-full flex-1 border-0"
        />
      )}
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
            <BlogPaperChat paperId={paperId} articlePath={articlePath} />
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
          <BlogPaperChat paperId={paperId} articlePath={articlePath} />
        </ResizablePanel>
      </ResizablePanelGroup>
    </div>
  )
}
