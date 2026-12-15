# Secret Manager secrets for application configuration
resource "google_secret_manager_secret" "supabase_url" {
  secret_id = "${var.app_name}-supabase-url"

  replication {
    auto {}
  }

  depends_on = [google_project_service.required_apis]
}

removed {
  from = google_secret_manager_secret_version.supabase_url

  lifecycle {
    destroy = false
  }
}

resource "google_secret_manager_secret" "supabase_key" {
  secret_id = "${var.app_name}-supabase-key"

  replication {
    auto {}
  }

  depends_on = [google_project_service.required_apis]
}

removed {
  from = google_secret_manager_secret_version.supabase_key

  lifecycle {
    destroy = false
  }
}

resource "google_secret_manager_secret" "database_url" {
  secret_id = "${var.app_name}-database-url"

  replication {
    auto {}
  }

  depends_on = [google_project_service.required_apis]
}

removed {
  from = google_secret_manager_secret_version.database_url

  lifecycle {
    destroy = false
  }
}

resource "google_secret_manager_secret" "mistral_api_key" {
  secret_id = "${var.app_name}-mistral-api-key"

  replication {
    auto {}
  }

  depends_on = [google_project_service.required_apis]
}

removed {
  from = google_secret_manager_secret_version.mistral_api_key

  lifecycle {
    destroy = false
  }
}

# Shared token that Supabase pg_cron sends to start a generation worker run (#136). Its value is
# added outside Terraform, and the same value is registered in Supabase Vault as
# generation_worker_token (backend/README.md).
resource "google_secret_manager_secret" "generation_worker_token" {
  secret_id = "${var.app_name}-generation-worker-token"

  replication {
    auto {}
  }

  depends_on = [google_project_service.required_apis]
}
