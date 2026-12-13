import katex from 'katex'
import markdownToHtml from 'zenn-markdown-html'

const literalBreak =
  /\\n(?=$|[\s\p{Lu}\p{N}\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}])/u
const figureLabel = /^(?:Figure|Fig\.?|図)\s*(\d+)(?=\s|[：:.、。]|$)/iu
const mathFallback = '原文の数式を参照してください。'

function normalizeMarkdown(markdown: string): string {
  const lines = markdown.split(/\r?\n/)
  const output: string[] = []

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    const fence = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line)
    if (fence) {
      const marker = fence[1]
      const close = new RegExp(`^ {0,3}${marker[0]}{${marker.length},}[ \\t]*$`)
      let end = i + 1
      while (end < lines.length && !close.test(lines[end])) end++
      if (fence[2].trim() === 'math' && end < lines.length) {
        output.push('', '$$', ...lines.slice(i + 1, end), '$$', '')
      } else {
        output.push(...lines.slice(i, end + 1))
      }
      i = end
      continue
    }

    if (literalBreak.exec(line)?.index === 0) {
      output.push('', line.slice(2).trimStart())
    } else if (/^ {0,3}#{1,6}[ \t]/.test(line)) {
      const spans = line.split(/(`+[^`]*`+)/g)
      const iBreak = spans.findIndex(
        (span, index) => index % 2 === 0 && literalBreak.test(span),
      )
      if (iBreak >= 0)
        spans[iBreak] = spans[iBreak].replace(literalBreak, '\n\n')
      output.push(spans.join(''))
    } else {
      output.push(line)
    }
  }
  return output.join('\n')
}

function isPdfFigure(url: string): boolean {
  try {
    const { hostname, pathname, protocol } = new URL(url)
    if (protocol === 'https:' && hostname === 'private-figure.invalid')
      return /^\/\d+\.png$/.test(pathname)
    if (
      protocol === 'https:' &&
      hostname === 'figures.jaxiv.utstudent-scienceblog.com'
    )
      return /^\/pdf-[a-f0-9]+\/fig_[\w.-]+\.png$/i.test(pathname)
    if (
      (protocol === 'https:' &&
        hostname === 'drahfegbijaczmxmhopc.supabase.co') ||
      ((protocol === 'http:' || protocol === 'https:') &&
        (hostname === 'localhost' || hostname === '127.0.0.1'))
    ) {
      if (
        /^\/storage\/v1\/object\/public\/blog-figures\/pdf-[a-f0-9]+\/fig_[\w.-]+\.png$/i.test(
          pathname,
        )
      )
        return true
    }
    return (
      (hostname.endsWith('.r2.cloudflarestorage.com') ||
        hostname === 'localhost' ||
        hostname === '127.0.0.1') &&
      /\/uploaded-pdfs\/blog-figures\/[a-f0-9-]+\/\d+\/\d+\.png$/i.test(
        pathname,
      )
    )
  } catch {
    return false
  }
}

function separateFigure(doc: Document, paragraph: HTMLParagraphElement) {
  const media = paragraph.firstElementChild
  if (!media || (media.tagName !== 'A' && media.tagName !== 'IMG')) return
  if (media.previousSibling?.textContent?.trim()) return
  const image = media instanceof HTMLImageElement ? media : null
  const url =
    (image ? media.getAttribute('src') : media.getAttribute('href')) ?? ''
  const label = (image ? image.alt : (media.textContent ?? '')).trim()
  const index = figureLabel.exec(label)?.[1]
  if (!index || (!image && !isPdfFigure(url))) return
  const caption = doc.createElement('figcaption')
  for (let node = media.nextSibling; node; node = node.nextSibling)
    caption.appendChild(node.cloneNode(true))
  if (figureLabel.exec(caption.textContent?.trim() ?? '')?.[1] !== index) return

  const figure = doc.createElement('figure')
  const picture = image ?? doc.createElement('img')
  if (!image) {
    picture.src = url
    picture.alt = label
    picture.loading = 'lazy'
    picture.className = 'md-img'
  }
  while (
    caption.firstChild &&
    (caption.firstChild.nodeName === 'BR' ||
      !caption.firstChild.textContent?.trim())
  )
    caption.firstChild.remove()
  figure.appendChild(picture)
  figure.appendChild(caption)
  paragraph.replaceWith(figure)
}

function renderMath(doc: Document, element: Element) {
  const source = element.textContent ?? ''
  try {
    // The H3 article escaped commands repeatedly inside a single formula.
    // A doubled slash in a matrix can be a valid row separator.
    if (
      !/\\begin\{/.test(source) &&
      (source.match(/\\\\[a-zA-Z]+/g)?.length ?? 0) > 1
    )
      throw new Error('Escaped commands')
    if (/[_^]\s*\{\s*\}/.test(source)) throw new Error('Missing script')
    const formula = doc.createElement('span')
    formula.innerHTML = katex.renderToString(source, {
      displayMode: element.hasAttribute('display-mode'),
      throwOnError: true,
      trust: false,
    })
    element.replaceWith(formula)
  } catch {
    const target = element.closest('section.zenn-katex') ?? element
    const fallback = doc.createElement(target === element ? 'span' : 'p')
    fallback.textContent = mathFallback
    target.replaceWith(fallback)
  }
}

export async function renderPdfBlogMarkdown(markdown: string): Promise<string> {
  const html = await markdownToHtml(normalizeMarkdown(markdown))
  const doc = new DOMParser().parseFromString(html, 'text/html')
  doc.querySelectorAll('p').forEach(paragraph => separateFigure(doc, paragraph))
  doc
    .querySelectorAll('embed-katex')
    .forEach(element => renderMath(doc, element))
  return doc.body.innerHTML
}
