import { redirect } from 'react-router'
import type { Route } from './+types/my-blogs'

export function loader({ request }: Route.LoaderArgs) {
  const previous = new URL(request.url).searchParams
  const query = new URLSearchParams()
  for (const key of ['page', 'page_size']) {
    const value = previous.get(key)
    if (value) query.set(`blog_${key}`, value)
  }
  const search = query.size ? `?${query}` : ''
  return redirect(`/my-pdf${search}#past-blogs`)
}
