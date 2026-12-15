# jaXiv Cloud Run backend

Terraform manages the Tokyo Cloud Run backend, runtime permissions, Artifact Registry, and the Cloud Build trigger. Cloud Build deploys backend changes from `main` using `cloudbuild.yaml`. The frontend stays on Cloudflare and the PDF analysis and TeX services retain their configured URLs.

## Bootstrap

1. Populate the Secret Manager entries in `local.backend_secrets` before applying. Terraform binds the runtime account to those entries. Secret values belong in Secret Manager and are not Terraform variables. The default secret version is `1` (`2` for the existing Supabase URL); override versions with `backend_secret_versions` when rotating credentials.
2. If the image repository has not been created yet, apply `google_artifact_registry_repository.main` first. Build the initial image from a reviewed source checkout with `gcloud builds submit --config=cloudbuild.yaml --substitutions=COMMIT_SHA=<git-sha>,_DEPLOY=false`. Use an archive of tracked files if the checkout contains local credentials.
3. Pass the resulting image URI as `backend_image` and apply Terraform with `backend_public=false`. Verify the authenticated Cloud Run endpoint, PDF registration and retrieval, and Vertex AI blog generation before setting `backend_public=true`.
4. Connect the GitHub repository in Cloud Build and set `backend_auto_deploy=true`. Pushes to `main` that touch the backend or build configuration trigger a new image and update the service. Terraform ignores subsequent changes to the deployed image so future infrastructure applies preserve the deployed revision.

The public frontend and scheduled workflows can use the Cloud Run URL after verification. Until they are switched, the live application continues to use its existing backend.

## Generation worker

Terraform also manages the generation worker, `jaxiv-worker`: the backend image started as `worker:app` (#135) on 2 vCPU and 4 GiB, scaling from zero to one instance, one request at a time, with a 60-minute request timeout and request-based billing. Supabase pg_cron wakes it over pg_net (#136), so it allows unauthenticated invocation and checks a shared token instead. Cloud Build updates it with the same image as the backend.

1. Create a token (`openssl rand -hex 32`) and, once `google_secret_manager_secret.generation_worker_token` exists, add it as the first version of `jaxiv-generation-worker-token`: `printf %s "$TOKEN" | gcloud secrets versions add jaxiv-generation-worker-token --data-file=-`. The value never goes through Terraform.
2. Apply Terraform to create the worker before merging the `cloudbuild.yaml` change that updates it. Until the service exists, the deploy step fails at the worker after updating the backend.
3. In Supabase Vault, register `terraform output -raw worker_url` as `generation_worker_base_url` and the same token as `generation_worker_token` (see `backend/README.md`).

## Cost guards

- `google_billing_budget.monthly` emails the billing account's admins and users when the project's monthly cost reaches 500 and 1,000 yen. It only notifies. Applying it needs the Billing Budget API (enabled by this configuration) and permission to manage budgets on the billing account. It is created through the `google.billing` provider, which sends this project as the quota project the Budget API requires for user credentials.
- The `jaxiv-images` repository keeps the three latest images and deletes the rest.
