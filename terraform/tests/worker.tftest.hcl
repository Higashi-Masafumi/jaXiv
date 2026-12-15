# Checks the worker's deployment settings, the budget alert and the image cleanup (#137).
# The Google provider is mocked: `terraform test` here calls no Google API and creates nothing.

mock_provider "google" {
  mock_data "google_project" {
    defaults = {
      number          = "123456789012"
      billing_account = "000000-AAAAAA-BBBBBB"
    }
  }
  # Generated values would fail the provider's checks on service account names.
  mock_resource "google_service_account" {
    defaults = {
      name  = "projects/jaxiv-test/serviceAccounts/jaxiv-other@jaxiv-test.iam.gserviceaccount.com"
      email = "jaxiv-other@jaxiv-test.iam.gserviceaccount.com"
    }
  }
}

mock_provider "google" {
  alias = "billing"
}

override_resource {
  target = google_service_account.backend
  values = {
    name  = "projects/jaxiv-test/serviceAccounts/jaxiv-backend@jaxiv-test.iam.gserviceaccount.com"
    email = "jaxiv-backend@jaxiv-test.iam.gserviceaccount.com"
  }
}

variables {
  project_id          = "jaxiv-test"
  backend_image       = "asia-northeast1-docker.pkg.dev/jaxiv-test/jaxiv-images/backend:test"
  backend_public      = true
  backend_auto_deploy = true
}

run "worker_runs_on_request_billing_and_scales_to_zero" {
  command = apply

  assert {
    condition     = google_cloud_run_v2_service.worker.location == "asia-northeast1"
    error_message = "The worker must run in Tokyo."
  }
  assert {
    condition = (
      google_cloud_run_v2_service.worker.template[0].containers[0].resources[0].limits.cpu == "2"
      && google_cloud_run_v2_service.worker.template[0].containers[0].resources[0].limits.memory == "4Gi"
    )
    error_message = "The worker must have 2 vCPU and 4 GiB."
  }
  assert {
    condition     = google_cloud_run_v2_service.worker.template[0].containers[0].resources[0].cpu_idle == true
    error_message = "The worker must use request-based billing (CPU only while a request is in flight)."
  }
  assert {
    condition = (
      google_cloud_run_v2_service.worker.template[0].scaling[0].min_instance_count == 0
      && google_cloud_run_v2_service.worker.template[0].scaling[0].max_instance_count == 1
    )
    error_message = "The worker must scale between 0 and 1 instance."
  }
  assert {
    condition     = google_cloud_run_v2_service.worker.template[0].max_instance_request_concurrency == 1
    error_message = "The worker must handle one request at a time."
  }
  assert {
    condition     = google_cloud_run_v2_service.worker.template[0].timeout == "3600s"
    error_message = "The worker's requests must time out after 60 minutes."
  }
}

run "worker_shares_the_backend_image_account_and_settings" {
  command = apply

  assert {
    condition     = google_cloud_run_v2_service.worker.template[0].containers[0].image == var.backend_image
    error_message = "The worker must run the backend image."
  }
  assert {
    condition = (
      google_cloud_run_v2_service.worker.template[0].containers[0].command == tolist(["uv"])
      && google_cloud_run_v2_service.worker.template[0].containers[0].args == tolist([
        "run", "--extra", "layout-translation", "uvicorn", "worker:app", "--host", "0.0.0.0", "--port", "8080",
      ])
      && google_cloud_run_v2_service.worker.template[0].containers[0].ports[0].container_port == 8080
    )
    error_message = "The worker must start worker:app on port 8080 (#135)."
  }
  assert {
    condition     = google_cloud_run_v2_service.worker.template[0].service_account == google_service_account.backend.email
    error_message = "The worker must run as the backend's service account."
  }
  assert {
    condition = alltrue([
      for name, value in local.backend_environment : contains([
        for env in google_cloud_run_v2_service.worker.template[0].containers[0].env :
        "${env.name}=${env.value}" if length(env.value_source) == 0
      ], "${name}=${value}")
    ])
    error_message = "The worker must get the backend's plain environment variables."
  }
  assert {
    condition = alltrue([
      for name, secret in local.backend_secrets : contains([
        for env in google_cloud_run_v2_service.worker.template[0].containers[0].env :
        "${env.name}=${env.value_source[0].secret_key_ref[0].secret}" if length(env.value_source) > 0
      ], "${name}=${secret}")
    ])
    error_message = "The worker must read the backend's secrets."
  }
}

run "worker_is_public_and_guarded_by_its_shared_token" {
  command = apply

  assert {
    condition = (
      google_cloud_run_v2_service_iam_member.worker_invoker.name == google_cloud_run_v2_service.worker.name
      && google_cloud_run_v2_service_iam_member.worker_invoker.role == "roles/run.invoker"
      && google_cloud_run_v2_service_iam_member.worker_invoker.member == "allUsers"
    )
    error_message = "pg_net must be able to call the worker without Google credentials."
  }
  assert {
    condition = contains([
      for env in google_cloud_run_v2_service.worker.template[0].containers[0].env :
      env.value_source[0].secret_key_ref[0].secret if env.name == "GENERATION_WORKER_TOKEN"
    ], google_secret_manager_secret.generation_worker_token.secret_id)
    error_message = "The worker must read GENERATION_WORKER_TOKEN from its Secret Manager secret."
  }
  assert {
    condition = (
      google_secret_manager_secret_iam_member.generation_worker_token.secret_id == google_secret_manager_secret.generation_worker_token.secret_id
      && google_secret_manager_secret_iam_member.generation_worker_token.role == "roles/secretmanager.secretAccessor"
      && google_secret_manager_secret_iam_member.generation_worker_token.member == "serviceAccount:${google_service_account.backend.email}"
    )
    error_message = "The worker's service account must be able to read the token."
  }
  assert {
    condition = !contains([
      for env in google_cloud_run_v2_service.backend.template[0].containers[0].env : env.name
    ], "GENERATION_WORKER_TOKEN")
    error_message = "The API must not get the worker token."
  }
}

run "budget_notifies_at_500_and_1000_yen_for_the_whole_project" {
  command = apply

  assert {
    condition = (
      google_billing_budget.monthly.billing_account == "000000-AAAAAA-BBBBBB"
      && google_billing_budget.monthly.budget_filter[0].projects == toset(["projects/123456789012"])
      && google_billing_budget.monthly.budget_filter[0].calendar_period == "MONTH"
      && length(google_billing_budget.monthly.budget_filter[0].services) == 0
    )
    error_message = "The budget must cover every service of the project, month by month."
  }
  assert {
    condition = (
      google_billing_budget.monthly.amount[0].specified_amount[0].currency_code == "JPY"
      && google_billing_budget.monthly.amount[0].specified_amount[0].units == "1000"
      && toset([for rule in google_billing_budget.monthly.threshold_rules : rule.threshold_percent]) == toset([0.5, 1.0])
    )
    error_message = "The budget must alert at 500 and 1,000 yen."
  }
  assert {
    condition     = length(google_billing_budget.monthly.all_updates_rule) == 0
    error_message = "The budget must only email the billing account's users: no Pub/Sub topic or other action."
  }
}

run "registry_keeps_the_three_latest_images" {
  command = apply

  assert {
    condition = (
      google_artifact_registry_repository.main.cleanup_policy_dry_run == false
      && contains([
        for policy in google_artifact_registry_repository.main.cleanup_policies :
        policy.most_recent_versions[0].keep_count if policy.action == "KEEP"
      ], 3)
      && contains([
        for policy in google_artifact_registry_repository.main.cleanup_policies :
        policy.condition[0].tag_state if policy.action == "DELETE"
      ], "ANY")
    )
    error_message = "The registry must delete every image but the three latest."
  }
}
