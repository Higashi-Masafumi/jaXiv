import { expect, test } from 'vitest'
import type { ChatMessageResponse } from '../app/api/types.gen'
import {
  chatCitationIndex,
  resolveChatCitation,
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
    resolveChatCitation(
      '#cite-' + citation,
      index.get(answer.id),
      '/blog/pdf/pdf-owned',
    ),
  ).toEqual({
    label: '原文 p.4・図5',
    excerpt: 'Fig. 5: Results',
    href: '/blog/pdf/pdf-owned?sourcePage=4',
  })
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
    resolveChatCitation(
      '#cite-' + '0'.repeat(32),
      index.get(answer.id),
      '/blog/1',
    ),
  ).toEqual({ label: '出典未確認' })
  expect(
    resolveChatCitation('#cite-' + citation, index.get(answer.id)),
  ).toEqual({ label: '原文 p.4・図5', excerpt: 'Fig. 5: Results' })
  expect(index.get('next-answer')?.size).toBe(0)
  expect(
    chatCitationIndex([{ ...result, content: [] }, answer]).get(answer.id)
      ?.size,
  ).toBe(0)
  expect(sourcePdfAtPage('javascript:alert(1)', 4)).toBeUndefined()
})
