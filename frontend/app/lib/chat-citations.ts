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

// The chat model is told to cite as [原文](#cite-<id>), one id per link, but it
// also leaves out "cite-", puts several ids in one link, or closes with "]".
const citationToken = String.raw`#?(?:cite-)?[0-9a-f]{32}`
const citationLink = String.raw`\[[^\]\n]*\]\(\s*${citationToken}(?:[\s,、]+${citationToken})*\s*[)\]]`
// Citation links side by side, parted by nothing but spaces.
const citationRun = new RegExp(
  String.raw`${citationLink}(?:[^\S\n]*${citationLink})*`,
  'g',
)

/** Rewrites each run of citation links as one well-formed link listing its ids. */
export function normalizeChatCitations(text: string) {
  return text.replace(citationRun, run => {
    const ids = Array.from(
      run.replace(/\[[^\]\n]*\]/g, '').matchAll(/[0-9a-f]{32}/g),
      ([id]) => id,
    )
    return `[原文](#cite-${ids.join(',')})`
  })
}

type ChatCitationChip = {
  label: string
  excerpts: string[]
  href?: string
}

/** One chip per cited page and figure; ids that match no evidence share one. */
export function resolveChatCitations(
  href: string | undefined,
  evidence: ReadonlyMap<string, ChatCitation> | undefined,
  articlePath?: string,
) {
  if (!href?.startsWith('#cite-')) return undefined
  const chips = new Map<string, ChatCitationChip>()
  for (const id of new Set(href.slice('#cite-'.length).split(','))) {
    const item = evidence?.get(id)
    const label = item
      ? `原文 p.${item.page}${item.figure ? `・図${item.figure}` : ''}`
      : '出典未確認'
    const chip = chips.get(label) ?? {
      label,
      excerpts: [],
      href:
        item && articlePath
          ? `${articlePath}?sourcePage=${item.page}`
          : undefined,
    }
    if (item?.excerpt) chip.excerpts.push(item.excerpt)
    chips.set(label, chip)
  }
  return [...chips.values()]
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
