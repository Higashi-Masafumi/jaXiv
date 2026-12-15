data "google_project" "current" {
  project_id = var.project_id
}

# Emails the billing account's admins and users when this month's cost of the whole project
# (API, worker, Vertex AI and the rest) reaches 500 yen and again at 1,000 yen. It only
# notifies: nothing is stopped, scaled down or created.
resource "google_billing_budget" "monthly" {
  provider        = google.billing
  billing_account = data.google_project.current.billing_account
  display_name    = "${var.app_name} monthly cost"

  budget_filter {
    projects        = ["projects/${data.google_project.current.number}"]
    calendar_period = "MONTH"
  }

  amount {
    specified_amount {
      currency_code = "JPY"
      units         = "1000"
    }
  }

  threshold_rules {
    threshold_percent = 0.5
  }

  threshold_rules {
    threshold_percent = 1.0
  }

  depends_on = [google_project_service.required_apis]
}
