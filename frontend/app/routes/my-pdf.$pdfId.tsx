import { redirect } from 'react-router'
import { blogPostPath } from '~/lib/blog-path'
import type { Route } from './+types/my-pdf.$pdfId'

// The PDF's page is now its blog page; old links (and ?tab=translation) go there.
export function loader({ params, request }: Route.LoaderArgs) {
  const tab = new URL(request.url).searchParams.get('tab')
  const search = tab === 'translation' ? '?tab=translation' : ''
  return redirect(`${blogPostPath(params.pdfId, 'pdf')}${search}`)
}
