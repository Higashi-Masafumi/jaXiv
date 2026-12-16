locals {
  backend_environment = {
    BLOG_GEMINI_BACKEND              = "vertex"
    CHAT_GEMINI_BACKEND              = "vertex"
    GOOGLE_CLOUD_PROJECT             = var.project_id
    GOOGLE_CLOUD_LOCATION            = "global"
    JWKS_URL                         = "https://drahfegbijaczmxmhopc.supabase.co/auth/v1/.well-known/jwks.json"
    LAYOUT_ANALYSIS_URL              = "https://masamasa4-jaxiv-pdf-analysis.hf.space"
    TEX_TRANSLATION_URL              = "https://jaxiv-tex-translation.onrender.com"
    FRONTEND_BASE_URL                = "https://jaxiv.utstudent-scienceblog.com"
    S3_ENDPOINT_URL                  = "https://90cd97eda705f818e703a3af3d869d80.r2.cloudflarestorage.com"
    S3_REGION                        = "auto"
    TRANSLATED_ARXIV_BUCKET_NAME     = "translated-arxiv-bucket"
    TRANSLATED_ARXIV_PUBLIC_BASE_URL = "https://pdf.jaxiv.utstudent-scienceblog.com"
    BLOG_FIGURES_BUCKET_NAME         = "blog-figures"
    BLOG_FIGURES_PUBLIC_BASE_URL     = "https://figures.jaxiv.utstudent-scienceblog.com"
    UPLOADED_PDFS_BUCKET_NAME        = "uploaded-pdfs"
    RESEND_FROM_ADDRESS              = "jaXiv <noreply@mail.utstudent-scienceblog.com>"
  }
  backend_secret_versions = merge({ SUPABASE_URL = "2" }, var.backend_secret_versions)
  backend_secrets = {
    POSTGRES_URL          = "jaxiv-backend-postgres-url"
    QDRANT_URL            = "jaxiv-qdrant-url"
    QDRANT_API_KEY        = "jaxiv-qdrant-api-key"
    S3_ACCESS_KEY_ID      = "jaxiv-r2-access-key-id"
    S3_SECRET_ACCESS_KEY  = "jaxiv-r2-secret-access-key"
    SUPABASE_API_KEY      = "jaxiv-backend-supabase-api-key"
    SUPABASE_URL          = "jaxiv-supabase-url"
    MISTRAL_API_KEY       = "jaxiv-backend-mistral-api-key"
    GEMINI_API_KEY        = "jaxiv-backend-gemini-api-key"
    JOB_ADMIN_TOKEN       = "jaxiv-backend-job-admin-token"
    STRIPE_API_KEY        = "jaxiv-backend-stripe-api-key"
    STRIPE_PRICE_ID_PAID  = "jaxiv-backend-stripe-price-id-paid"
    STRIPE_WEBHOOK_SECRET = "jaxiv-backend-stripe-webhook-secret"
    RESEND_API_KEY        = "jaxiv-backend-resend-api-key"
  }
  worker_secrets = merge(local.backend_secrets, {
    GENERATION_WORKER_TOKEN = google_secret_manager_secret.generation_worker_token.secret_id
  })
}

resource "google_secret_manager_secret_iam_member" "backend" {
  for_each = toset(values(local.backend_secrets))

  secret_id = each.value
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.backend.email}"
}

resource "google_cloud_run_v2_service" "backend" {
  name     = "${var.app_name}-backend"
  location = var.region

  template {
    service_account = google_service_account.backend.email
    timeout         = "600s"

    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }

    containers {
      image = var.backend_image

      ports {
        container_port = 8000
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
      }

      dynamic "env" {
        for_each = merge(local.backend_environment, {
          GENERATION_ENABLED_KINDS = jsonencode(var.api_generation_kinds)
        })
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = local.backend_secrets
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = env.value
              version = lookup(local.backend_secret_versions, env.key, "1")
            }
          }
        }
      }
    }
  }

  # Cloud Build updates the image. Terraform owns runtime configuration and IAM.
  lifecycle {
    # Scaling is configured per revision above. Ignore the service-level defaults.
    ignore_changes = [template[0].containers[0].image, scaling]
  }

  depends_on = [
    google_project_service.required_apis,
    google_secret_manager_secret_iam_member.backend,
    google_project_iam_member.backend_vertex_ai,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "backend_invoker" {
  count = var.backend_public ? 1 : 0

  name     = google_cloud_run_v2_service.backend.name
  location = google_cloud_run_v2_service.backend.location
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_secret_manager_secret_iam_member" "generation_worker_token" {
  secret_id = google_secret_manager_secret.generation_worker_token.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.backend.email}"
}

# The generation worker (#135): the backend image started as `worker:app`. Supabase pg_cron
# wakes it over HTTP with the shared token (#136); each run lasts until the queue is empty or its
# time budget, a minute short of the request timeout, ends. With request-based billing and no
# minimum instance it costs nothing while idle.
resource "google_cloud_run_v2_service" "worker" {
  name     = "${var.app_name}-worker"
  location = var.region

  template {
    service_account                  = google_service_account.backend.email
    timeout                          = "3600s"
    max_instance_request_concurrency = 1

    scaling {
      min_instance_count = 0
      max_instance_count = 1
    }

    containers {
      image   = var.backend_image
      command = ["uv"]
      args    = ["run", "--extra", "layout-translation", "uvicorn", "worker:app", "--host", "0.0.0.0", "--port", "8080"]

      ports {
        container_port = 8080
      }

      resources {
        limits = {
          cpu    = "2"
          memory = "4Gi"
        }
        # Request-based billing: CPU is allocated only while a request is being processed.
        cpu_idle = true
      }

      dynamic "env" {
        for_each = merge(local.backend_environment, {
          GENERATION_ENABLED_KINDS = jsonencode(var.worker_generation_kinds)
        })
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = local.worker_secrets
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = env.value
              version = lookup(local.backend_secret_versions, env.key, "1")
            }
          }
        }
      }
    }
  }

  # Cloud Build updates the image, as for the backend.
  lifecycle {
    ignore_changes = [template[0].containers[0].image, scaling]
  }

  depends_on = [
    google_project_service.required_apis,
    google_secret_manager_secret_iam_member.backend,
    google_secret_manager_secret_iam_member.generation_worker_token,
    google_project_iam_member.backend_vertex_ai,
  ]
}

# pg_net calls the worker without Google credentials; the worker checks the shared token.
resource "google_cloud_run_v2_service_iam_member" "worker_invoker" {
  name     = google_cloud_run_v2_service.worker.name
  location = google_cloud_run_v2_service.worker.location
  role     = "roles/run.invoker"
  member   = "allUsers"
}
