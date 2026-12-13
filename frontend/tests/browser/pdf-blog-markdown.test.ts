import { expect, test } from 'vitest'
import fixture from './fixtures/pdf-blog-layout.md.txt?raw'
import { renderPdfBlogMarkdown } from '../../app/lib/pdf-blog-markdown'

test('renders PDF blog headings, figures and formulas without corrupting normal Markdown', async () => {
  const html = await renderPdfBlogMarkdown(fixture)
  const doc = new DOMParser().parseFromString(html, 'text/html')

  expect(doc.querySelector('h3')?.textContent?.trim()).toBe(
    '1. ハイブリッド接続',
  )
  expect(doc.querySelector('h3 + p')?.textContent).toBe(
    'アクセラレータで二種類のメモリを使います。',
  )
  expect(doc.querySelector('h2 + p')?.textContent).toBe(
    '接続方式ごとの結果を比較します。',
  )
  expect(doc.querySelector('figure img')?.getAttribute('src')).toBe(
    'https://private-figure.invalid/3.png',
  )
  expect(doc.querySelector('figcaption')?.textContent).toBe(
    'Figure 3: 二種類のメモリの接続を示す図。',
  )
  expect(doc.querySelector('img[alt="Figure 4: 比較図"]')).not.toBeNull()
  expect(doc.querySelectorAll('.katex')).toHaveLength(2)
  expect(doc.querySelector('.katex-display annotation')?.textContent).toContain(
    'x_{1}',
  )
  expect(doc.body.textContent).toContain('原文の数式を参照してください')
  expect(doc.querySelector('p .katex annotation')?.textContent).toBe(
    String.raw`\nabla f \neq 0`,
  )
  expect(
    doc.querySelector('a[href="https://example.com/reference"]'),
  ).not.toBeNull()
  expect(
    doc.querySelector('a[href="https://example.org/picture.png"]'),
  ).not.toBeNull()
  expect(doc.querySelector('pre')?.textContent).toContain(
    String.raw`### example\nnot a heading`,
  )
})

test('keeps Zenn macros and valid row separators in substack formulas', async () => {
  const html = await renderPdfBlogMarkdown(
    String.raw`$\RR$ と $\sum_{\substack{i>0\\j>0\\k>0}} a_{ijk}$`,
  )
  const doc = new DOMParser().parseFromString(html, 'text/html')

  expect(doc.querySelectorAll('.katex')).toHaveLength(2)
  expect(doc.body.textContent).not.toContain('原文の数式を参照してください')
})
