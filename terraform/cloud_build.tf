# Connect the GitHub repository to Cloud Build before enabling this trigger.
resource "google_cloudbuild_trigger" "main_branch" {
  count = var.backend_auto_deploy ? 1 : 0

  name            = "${var.app_name}-main-trigger"
  description     = "Build and deploy backend changes on main"
  service_account = google_service_account.cloud_build.id
  included_files  = ["backend/**", "cloudbuild.yaml"]

  github {
    owner = "Higashi-Masafumi"
    name  = "jaXiv"
    push {
      branch = "^main$"
    }
  }

  filename = "cloudbuild.yaml"
  substitutions = {
    _REGION               = var.region
    _REPOSITORY           = google_artifact_registry_repository.main.repository_id
    _BACKEND_SERVICE_NAME = google_cloud_run_v2_service.backend.name
    _DEPLOY               = "true"
  }

  depends_on = [google_project_service.required_apis]
}
