import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { FileTextIcon } from 'lucide-react'

import type { BlogPostResponseSchema } from '~/api/types.gen'
import { blogPostPath } from '~/lib/blog-path'

export function BlogPostCard({
  post,
  showPaperId = true,
}: {
  post: BlogPostResponseSchema
  showPaperId?: boolean
}) {
  return (
    <PaperListCard
      to={blogPostPath(post.paper_id, post.source_type)}
      title={post.title}
      paperId={showPaperId ? post.paper_id : undefined}
      summary={post.summary}
      date={post.created_at}
      metadata={
        post.authors.length > 0 && (
          <span className="min-w-0 truncate">
            {post.authors.slice(0, 2).join(', ')}
            {post.authors.length > 2 ? ' ほか' : ''}
          </span>
        )
      }
    />
  )
}

export function PaperListCard({
  to,
  title,
  paperId,
  summary,
  date,
  metadata,
}: {
  to: string
  title: string
  paperId?: string
  summary?: string
  date: string
  metadata?: ReactNode
}) {
  return (
    <Link
      to={to}
      className="group flex h-full flex-col rounded-xl border border-border bg-card p-5 shadow-sm transition-all duration-200 hover:-translate-y-0.5 hover:border-primary/30 hover:shadow-md"
    >
      {paperId && (
        <div className="mb-3 flex items-center gap-1.5">
          <FileTextIcon className="size-3 shrink-0 text-muted-foreground/70" />
          <span className="font-mono text-[10px] tracking-wide text-muted-foreground/70">
            {paperId}
          </span>
        </div>
      )}
      <h2 className="mb-2 flex-1 text-sm font-semibold leading-snug text-card-foreground line-clamp-3 group-hover:text-primary transition-colors duration-200">
        {title}
      </h2>
      {summary && (
        <p className="mb-4 text-xs leading-relaxed text-muted-foreground line-clamp-2">
          {summary}
        </p>
      )}
      <div className="mt-auto flex items-center justify-between gap-2 border-t border-border/60 pt-3 text-xs text-muted-foreground">
        {metadata}
        <span className="shrink-0 tabular-nums">
          {new Date(date).toLocaleDateString('ja-JP')}
        </span>
      </div>
    </Link>
  )
}
