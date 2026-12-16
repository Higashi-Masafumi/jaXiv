# Checks how the generation kinds reach the API and the worker at each stage of enabling and
# stopping My PDF generation (#170): the worker takes a kind on before the API accepts it, and
# the API stops accepting it before the worker drops it. The Google provider is mocked: nothing
# is created and no Google API is called.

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

variables {
  project_id    = "jaxiv-test"
  backend_image = "asia-northeast1-docker.pkg.dev/jaxiv-test/jaxiv-images/backend:test"
}

run "generation_is_off_until_enabled" {
  command = plan

  assert {
    condition = one([
      for env in google_cloud_run_v2_service.worker.template[0].containers[0].env :
      env.value if env.name == "GENERATION_ENABLED_KINDS"
    ]) == "[]"
    error_message = "The worker must process no kind by default."
  }
  assert {
    condition = one([
      for env in google_cloud_run_v2_service.backend.template[0].containers[0].env :
      env.value if env.name == "GENERATION_ENABLED_KINDS"
    ]) == "[]"
    error_message = "The API must accept no kind by default."
  }
}

# Enabling, step 1 (and stopping, step 2): the worker processes both kinds; the API accepts none.
run "worker_takes_kinds_on_before_the_api_accepts_them" {
  command = plan

  variables {
    worker_generation_kinds = ["translation", "blog"]
    api_generation_kinds    = []
  }

  assert {
    condition = one([
      for env in google_cloud_run_v2_service.worker.template[0].containers[0].env :
      env.value if env.name == "GENERATION_ENABLED_KINDS"
    ]) == jsonencode(["translation", "blog"])
    error_message = "The worker must process both kinds."
  }
  assert {
    condition = one([
      for env in google_cloud_run_v2_service.backend.template[0].containers[0].env :
      env.value if env.name == "GENERATION_ENABLED_KINDS"
    ]) == "[]"
    error_message = "The API must not accept anything yet."
  }
}

# Enabling, step 2: normal operation.
run "both_services_handle_both_kinds" {
  command = plan

  variables {
    worker_generation_kinds = ["translation", "blog"]
    api_generation_kinds    = ["translation", "blog"]
  }

  assert {
    condition = one([
      for env in google_cloud_run_v2_service.worker.template[0].containers[0].env :
      env.value if env.name == "GENERATION_ENABLED_KINDS"
    ]) == jsonencode(["translation", "blog"])
    error_message = "The worker must process both kinds."
  }
  assert {
    condition = one([
      for env in google_cloud_run_v2_service.backend.template[0].containers[0].env :
      env.value if env.name == "GENERATION_ENABLED_KINDS"
    ]) == jsonencode(["translation", "blog"])
    error_message = "The API must accept both kinds."
  }
}

# Stopping one kind: the API stops accepting translation while the worker still processes it.
run "api_stops_a_kind_while_the_worker_still_processes_it" {
  command = plan

  variables {
    worker_generation_kinds = ["translation", "blog"]
    api_generation_kinds    = ["blog"]
  }

  assert {
    condition = one([
      for env in google_cloud_run_v2_service.backend.template[0].containers[0].env :
      env.value if env.name == "GENERATION_ENABLED_KINDS"
    ]) == jsonencode(["blog"])
    error_message = "The API must accept blog only."
  }
}

run "api_cannot_accept_a_kind_the_worker_does_not_process" {
  command = plan

  variables {
    worker_generation_kinds = ["blog"]
    api_generation_kinds    = ["translation", "blog"]
  }

  expect_failures = [var.api_generation_kinds]
}

run "unknown_kinds_are_rejected" {
  command = plan

  variables {
    worker_generation_kinds = ["summary"]
  }

  expect_failures = [var.worker_generation_kinds]
}
