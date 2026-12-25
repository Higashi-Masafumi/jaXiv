import { expect, test } from 'vitest'
import type { ChatMessageResponse } from '../app/api/types.gen'
import {
  chatCitationIndex,
  normalizeChatCitations,
  resolveChatCitations,
  sourcePdfAtPage,
} from '../app/lib/chat-citations'

const citation = '1234567890abcdef1234567890abcdef'
const result: ChatMessageResponse = {
  id: 'result',
  role: 'user',
  timestamp: '',
  content: [
    {
      type: 'tool_result',
      name: 'imageSearch',
      tool_use_id: 'tool',
      content: {
        items: [
          { citation_id: citation, page_number: 4, caption: 'Fig. 5: Results' },
        ],
      },
    },
  ],
}
const answer: ChatMessageResponse = {
  id: 'answer',
  role: 'assistant',
  timestamp: '',
  content: [{ type: 'text', text: '結果' }],
}
const next: ChatMessageResponse = {
  id: 'user',
  role: 'user',
  timestamp: '',
  content: [{ type: 'text', text: '続けて' }],
}

test('links matched evidence and keeps the stored reference valid after reopening', () => {
  const index = chatCitationIndex([result, answer])
  expect(
    resolveChatCitations(
      '#cite-' + citation,
      index.get(answer.id),
      '/blog/pdf/pdf-owned',
    ),
  ).toEqual([
    {
      label: '原文 p.4・図5',
      excerpts: ['Fig. 5: Results'],
      href: '/blog/pdf/pdf-owned?sourcePage=4',
    },
  ])
  expect(
    sourcePdfAtPage('https://example.com/source.pdf?signature=opaque#old', 4),
  ).toBe('https://example.com/source.pdf?signature=opaque#page=4')
})

test('keeps unmatched and unavailable evidence as plain text, and isolates turns and old history', () => {
  const index = chatCitationIndex([
    result,
    answer,
    next,
    { ...answer, id: 'next-answer' },
  ])
  expect(
    resolveChatCitations(
      '#cite-' + '0'.repeat(32),
      index.get(answer.id),
      '/blog/1',
    ),
  ).toEqual([{ label: '出典未確認', excerpts: [] }])
  expect(
    resolveChatCitations('#cite-' + citation, index.get(answer.id)),
  ).toEqual([{ label: '原文 p.4・図5', excerpts: ['Fig. 5: Results'] }])
  expect(index.get('next-answer')?.size).toBe(0)
  expect(
    chatCitationIndex([{ ...result, content: [] }, answer]).get(answer.id)
      ?.size,
  ).toBe(0)
  expect(sourcePdfAtPage('javascript:alert(1)', 4)).toBeUndefined()
})

const [a, b, c, unknown] = ['a', 'b', 'c', '0'].map(digit => digit.repeat(32))

test('rewrites broken citation links and adjacent citation links into one citation link', () => {
  expect(normalizeChatCitations(`結果 [原文](#cite-${a}, #cite-${b})。`)).toBe(
    `結果 [原文](#cite-${a},${b})。`,
  )
  expect(normalizeChatCitations(`[原文](#cite-${a} #cite-${b})`)).toBe(
    `[原文](#cite-${a},${b})`,
  )
  expect(normalizeChatCitations(`[原文](#cite-${a},#cite-${b})`)).toBe(
    `[原文](#cite-${a},${b})`,
  )
  expect(normalizeChatCitations(`[原文](#${a})`)).toBe(`[原文](#cite-${a})`)
  expect(normalizeChatCitations(`[原文](#cite-${a}]です`)).toBe(
    `[原文](#cite-${a})です`,
  )
  expect(
    normalizeChatCitations(
      `[原文](#cite-${a}) [原文](#cite-${b})[原文](#cite-${c})`,
    ),
  ).toBe(`[原文](#cite-${a},${b},${c})`)
  // Citations parted by text or a line break stay where the answer put them.
  const parted = `[原文](#cite-${a})と[原文](#cite-${b})\n[原文](#cite-${c})`
  expect(normalizeChatCitations(parted)).toBe(parted)
  const plain = `[論文](https://arxiv.org/abs/1706.03762) $W_{[1]}(x)$ [原文](#cite-${a})`
  expect(normalizeChatCitations(plain)).toBe(plain)
})

test('shows one chip per cited page and figure, listing every excerpt behind it', () => {
  const evidence = chatCitationIndex([
    {
      ...result,
      content: [
        ...result.content,
        {
          type: 'tool_result',
          name: 'textSearch',
          tool_use_id: 'text',
          content: {
            chunks: [
              { citation_id: a, page_number: 4, text: 'A' },
              { citation_id: b, page_number: 11, text: 'B' },
              { citation_id: c, page_number: 4, text: 'C' },
            ],
          },
        },
      ],
    },
    answer,
  ]).get(answer.id)
  expect(
    resolveChatCitations(
      `#cite-${a},${b},${a},${citation},${c},${unknown}`,
      evidence,
      '/blog/1',
    ),
  ).toEqual([
    { label: '原文 p.4', excerpts: ['A', 'C'], href: '/blog/1?sourcePage=4' },
    { label: '原文 p.11', excerpts: ['B'], href: '/blog/1?sourcePage=11' },
    {
      label: '原文 p.4・図5',
      excerpts: ['Fig. 5: Results'],
      href: '/blog/1?sourcePage=4',
    },
    { label: '出典未確認', excerpts: [] },
  ])
})
