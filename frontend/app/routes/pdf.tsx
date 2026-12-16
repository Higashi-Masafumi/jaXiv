import { redirect } from 'react-router'

// Uploading a PDF now registers it in My PDF (stored privately); the old page that
// generated a blog straight from an upload is gone.
export function loader() {
  return redirect('/my-pdf')
}
