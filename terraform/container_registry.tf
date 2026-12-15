# Artifact Registry repository for storing Docker images
resource "google_artifact_registry_repository" "main" {
  location      = var.region
  repository_id = "${var.app_name}-images"
  description   = "Docker images for ${var.app_name} application"
  format        = "DOCKER"

  # Keep the three latest images (the deployed one and two to roll back to) and delete the
  # rest, so storage stays near the free 0.5 GB. Images share most of their layers.
  cleanup_policy_dry_run = false

  cleanup_policies {
    id     = "keep-latest-3"
    action = "KEEP"

    most_recent_versions {
      keep_count = 3
    }
  }

  cleanup_policies {
    id     = "delete-older"
    action = "DELETE"

    condition {
      tag_state = "ANY"
    }
  }

  depends_on = [google_project_service.required_apis]
} 