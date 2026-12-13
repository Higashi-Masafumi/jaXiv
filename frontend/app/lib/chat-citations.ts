import type { ChatMessageResponse } from '~/api/types.gen'

export type ChatCitation = { page: number; figure?: string; excerpt?: string }

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

const citationId = /^[0-9a-f]{32}$/

export function chatCitationIndex(messages: ChatMessageResponse[]) {
  const index = new Map<string, ReadonlyMap<string, ChatCitation>>()
  let evidence = new Map<string, ChatCitation>()
  for (const message of messages) {
    if (message.role === 'assistant') {
      index.set(message.id, evidence)
      continue
    }
    if (message.content.some(block => block.type === 'text'))
      evidence = new Map()
    for (const block of message.content) {
      if (block.type !== 'tool_result' || block.is_error) continue
      const hits =
        block.name === 'textSearch'
          ? block.content.chunks
          : block.name === 'imageSearch'
            ? block.content.items
            : undefined
      if (!Array.isArray(hits)) continue
      evidence = new Map(evidence)
      for (const hit of hits) {
        if (!isRecord(hit)) continue
        const { citation_id: id, page_number: page, caption, text } = hit
        if (
          typeof id !== 'string' ||
          !citationId.test(id) ||
          !isSourcePage(page)
        )
          continue
        const figure =
          block.name === 'imageSearch' && typeof caption === 'string'
            ? /^\s*(?:Fig(?:ure)?\.?|図)\s*(\d+)(?=\s|[.:：、。]|$)/iu.exec(
                caption,
              )?.[1]
            : undefined
        const excerpt = block.name === 'imageSearch' ? caption : text
        evidence.set(id, {
          page,
          figure,
          excerpt:
            typeof excerpt === 'string' && excerpt.trim()
              ? excerpt.trim()
              : undefined,
        })
      }
    }
  }
  return index
}

export function resolveChatCitation(
  href: string | undefined,
  evidence: ReadonlyMap<string, ChatCitation> | undefined,
  articlePath?: string,
) {
  if (!href?.startsWith('#cite-')) return undefined
  const item = evidence?.get(href.slice('#cite-'.length))
  if (!item) return { label: '出典未確認' }
  const label = `原文 p.${item.page}${item.figure ? `・図${item.figure}` : ''}`
  return {
    label,
    excerpt: item.excerpt,
    href: articlePath ? `${articlePath}?sourcePage=${item.page}` : undefined,
  }
}

function isSourcePage(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0
}

export function sourcePdfAtPage(
  source: string | null | undefined,
  page?: number,
) {
  if (!source) return undefined
  try {
    const url = new URL(source)
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return undefined
    if (url.hostname === 'arxiv.org' || url.hostname === 'www.arxiv.org') {
      url.protocol = 'https:'
      if (url.pathname.startsWith('/abs/'))
        url.pathname = url.pathname.replace('/abs/', '/pdf/')
    }
    if (isSourcePage(page)) url.hash = `page=${page}`
    return url.href
  } catch {
    return undefined
  }
}
