import { useEffect, useState } from 'react'

import { getSourceApiV1SourceGet } from '~/api/sdk.gen'
import { LegalPage } from '~/components/legal-page'
import content from '../../../content/legal/licenses.md?raw'

const REPOSITORY_URL = 'https://github.com/Higashi-Masafumi/jaXiv'
const BACKEND_COMMIT_LOADING = '取得中…'
const BACKEND_COMMIT_UNAVAILABLE =
  '取得できませんでした。時間をおいて再読み込みしてください'

export function meta() {
  return [
    { title: 'ライセンス | jaXiv' },
    {
      name: 'description',
      content:
        'jaXiv のライセンス、稼働中の版のソースコード、第三者のライセンスです。',
    },
  ]
}

/** A Markdown link to the commit's source tree; a local build has no commit. */
function commitLink(commit: string | null | undefined) {
  if (!commit) return '不明（ローカルで構築した版）'
  return `[${commit.slice(0, 7)}](${REPOSITORY_URL}/tree/${commit})`
}

export default function Licenses() {
  // The API's commit is fetched after the page shows: a cold API start can take half a minute.
  const [backendCommit, setBackendCommit] = useState(BACKEND_COMMIT_LOADING)

  useEffect(() => {
    const controller = new AbortController()
    getSourceApiV1SourceGet({ signal: controller.signal })
      .then(({ data }) =>
        setBackendCommit(
          data ? commitLink(data.commit) : BACKEND_COMMIT_UNAVAILABLE,
        ),
      )
      .catch(() => {
        if (!controller.signal.aborted)
          setBackendCommit(BACKEND_COMMIT_UNAVAILABLE)
      })
    return () => controller.abort()
  }, [])

  return (
    <LegalPage
      content={content
        .replace(
          '{{frontend_commit}}',
          commitLink(import.meta.env.VITE_SOURCE_COMMIT),
        )
        .replace('{{backend_commit}}', backendCommit)}
    />
  )
}
