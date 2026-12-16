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

## Turning My PDF generation on and off

`worker_generation_kinds` and `api_generation_kinds` set `GENERATION_ENABLED_KINDS` (a JSON array of `"translation"` and `"blog"`) on `jaxiv-worker` and `jaxiv-backend`. Both default to `[]`: nothing is accepted. In normal operation both are `["translation", "blog"]`. The API may only accept kinds the worker already processes; `terraform plan` refuses anything else. A job the worker has no handler for fails, so the worker always takes a kind on first and drops it last.

Translation runs on Vertex AI in this project (`global`, `gemini-3.5-flash-lite`, 15 requests per minute per worker) with the backend service account's Application Default Credentials: `google_project_iam_member.backend_vertex_ai` already grants it `roles/aiplatform.user`. It needs no API key or new secret.

### Enable

Do not move to the next step while a check fails.

1. Confirm the deployed worker runs a build that includes the Vertex AI translation (#168): `gcloud run services describe jaxiv-worker --region asia-northeast1 --format='value(spec.template.spec.containers[0].image)'` shows an image built from a `main` commit at or after it.
2. Set `worker_generation_kinds = ["translation", "blog"]` and leave `api_generation_kinds = []`. `terraform plan` must change only `GENERATION_ENABLED_KINDS` on the two services (the worker's becomes both kinds; the API's stays `[]`, which the first apply writes out) and the `client` / `client_version` fields that Cloud Build's `gcloud` deploys leave behind. Apply.
3. Check the worker:
   - The new revision is ready and serves all traffic: `gcloud run services describe jaxiv-worker --region asia-northeast1 --format='value(status.latestReadyRevisionName,status.traffic)'`.
   - It has the kinds: `gcloud run services describe jaxiv-worker --region asia-northeast1 --format=json | jq -r '.spec.template.spec.containers[0].env[] | select(.name == "GENERATION_ENABLED_KINDS").value'` prints `["translation","blog"]`.
   - The wake-up still runs: in the Supabase SQL editor, `SELECT status, return_message, start_time FROM cron.job_run_details WHERE jobid = (SELECT jobid FROM cron.job WHERE jobname = 'request-generation-worker-run') ORDER BY start_time DESC LIMIT 5;` shows `succeeded`.
   - Nothing was accepted yet, so no earlier revision can be holding a job: `SELECT count(*) FROM generation_jobs WHERE status IN ('queued', 'running');` is `0`.
4. Set `api_generation_kinds = ["translation", "blog"]`. Apart from those `client` fields, `terraform plan` must change only the API's `GENERATION_ENABLED_KINDS`. Apply.
5. Open an uploaded PDF under マイ論文: both 「ブログを生成」 and 「日本語PDFを作成」 are offered, and `GET /api/v1/pdfs/{pdf_id}` returns `"enabled_generation_kinds": ["blog", "translation"]`.

### Check in production

On one uploaded paper (two-column, with equations and figures), request the Japanese PDF, close the tab, come back later and open it, then generate the blog from the same PDF. Check that Japanese text can be selected and that pages, figures and equations are kept. Record:

- Time and memory: the worker log line `PDF translation took …s, peak memory … MB, tokens in/out …/…`, and the worker's memory utilization in Cloud Run metrics.
- Cost: Vertex AI and Cloud Run in the billing report of the following days.

Compare these with the local evidence (#169) to decide whether #125 is done.

### Stop

Stop the API first, then the worker once nothing accepted is left.

1. Set `api_generation_kinds = []` (or drop only one kind). Apply. The detail API no longer lists the kind, and new requests get 503.
2. Wait until the accepted work is finished. Jobs waiting to retry stay `running` with their message hidden, so check both:
   - `SELECT kind, status, count(*) FROM generation_jobs WHERE status IN ('queued', 'running') GROUP BY 1, 2;` returns no row for the kinds being stopped.
   - `SELECT queue_length FROM pgmq.metrics('generation');` is `0`.
3. Set `worker_generation_kinds` to match the API. Apply.

### Roll back

- The worker misbehaves after Enable step 2: set `worker_generation_kinds = []` and apply. The API accepts nothing yet, so no job is affected.
- Generation misbehaves after Enable step 4: run Stop. Jobs already accepted finish with the current worker, or fail after their retries with the reason shown on the PDF's page.
- A bad build: run the Cloud Build trigger on the previous `main` commit (the trigger sets `_DEPLOY=true`); Terraform does not manage the image.

### Cost

The budget alert (above) is only an email, not a cap. At 500 yen in a month, review whether to keep both kinds enabled. At 1,000 yen, run Stop for both kinds by hand.
