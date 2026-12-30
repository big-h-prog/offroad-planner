resource "google_service_account" "agent_runtime" {
  account_id   = "trailforge-agent-${var.environment}"
  display_name = "TrailForge Offroad Planner ADK Runtime (${var.environment})"
  description  = "Least-privilege runtime identity for TrailForge multi-agent service."
  depends_on   = [google_project_service.enabled_apis]
}

locals {
  runtime_roles = toset([
    "roles/aiplatform.user",
    "roles/cloudsql.client",
    "roles/cloudtrace.agent",
    "roles/datastore.user",
    "roles/dlp.user",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
  ])
}

resource "google_project_iam_member" "agent_runtime_roles" {
  for_each = local.runtime_roles
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.agent_runtime.email}"
}
