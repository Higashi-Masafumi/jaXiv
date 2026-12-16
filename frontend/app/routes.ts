import {
  type RouteConfig,
  index,
  layout,
  route,
} from '@react-router/dev/routes'

export default [
  layout('layouts/app-layout.tsx', [
    index('routes/arxiv.tsx'),
    route('pdf', 'routes/pdf.tsx'),
    route('blog', 'routes/blog.tsx'),
    route('blog/pdf/:paperId', 'routes/blog.pdf.$paperId.tsx'),
    route('blog/:paperId', 'routes/blog.$paperId.tsx'),
    route('figures', 'routes/figures.tsx'),
    route('my-pdf', 'routes/my-pdf.tsx'),
    route('my-pdf/:pdfId', 'routes/my-pdf.$pdfId.tsx'),
    route('my-blogs', 'routes/my-blogs.tsx'),
    route('settings/topics', 'routes/settings.topics.tsx'),
    route('pricing', 'routes/pricing.tsx'),
    route('billing/success', 'routes/billing.success.tsx'),
    route('billing/cancel', 'routes/billing.cancel.tsx'),
    route('terms', 'routes/legal/terms.tsx'),
    route('privacy', 'routes/legal/privacy.tsx'),
    route('commercial', 'routes/legal/commercial.tsx'),
    route('licenses', 'routes/legal/licenses.tsx'),
  ]),
  route('login', 'routes/login.tsx'),
  route('auth/callback', 'routes/auth.callback.tsx'),
  route('sitemap.xml', 'routes/sitemap.xml.ts'),
  route('feed.xml', 'routes/feed.xml.ts'),
] satisfies RouteConfig
