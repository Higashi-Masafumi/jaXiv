# jaXiv Cloud Run backend

Terraform manages the Tokyo Cloud Run backend, runtime permissions, Artifact Registry, and the Cloud Build trigger. Cloud Build deploys backend changes from `main` using `cloudbuild.yaml`. The frontend stays on Cloudflare and the PDF analysis and TeX services retain their configured URLs.

## Bootstrap

1. Populate the Secret Manager entries in `local.backend_secrets` before applying. Terraform binds the runtime account to those entries. Secret values belong in Secret Manager and are not Terraform variables. The default secret version is `1` (`2` for the existing Supabase URL); override versions with `backend_secret_versions` when rotating credentials.
2. If the image repository has not been created yet, apply `google_artifact_registry_repository.main` first. Build the initial image from a reviewed source checkout with `gcloud builds submit --config=cloudbuild.yaml --substitutions=COMMIT_SHA=<git-sha>,_DEPLOY=false`. Use an archive of tracked files if the checkout contains local credentials.
3. Pass the resulting image URI as `backend_image` and apply Terraform with `backend_public=false`. Verify the authenticated Cloud Run endpoint, PDF registration and retrieval, and Vertex AI blog generation before setting `backend_public=true`.
4. Connect the GitHub repository in Cloud Build and set `backend_auto_deploy=true`. Pushes to `main` that touch the backend or build configuration trigger a new image and update the service. Terraform ignores subsequent changes to the deployed image so future infrastructure applies preserve the deployed revision.

The public frontend and scheduled workflows can use the Cloud Run URL after verification. Until they are switched, the live application continues to use its existing backend.
