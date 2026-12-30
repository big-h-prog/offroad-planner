# Secret containers only — secret versions are populated out-of-band via CI/CD
# or `gcloud secrets versions add` so zero secret values ever live in Git or Terraform state.

locals {
  secret_ids = toset([
    "trailforge-gemini-api-key",
    "trailforge-session-db-url",
    "trailforge-permit-bureau-token",
  ])
}

resource "google_secret_manager_secret" "runtime_secrets" {
  for_each  = local.secret_ids
  secret_id = "${each.value}-${var.environment}"

  replication {
    auto {}
  }

  labels = {
    app         = "trailforge-offroad-planner"
    environment = var.environment
    managed_by  = "terraform"
  }

  depends_on = [google_project_service.enabled_apis]
}

resource "google_secret_manager_secret_iam_member" "runtime_secret_access" {
  for_each  = google_secret_manager_secret.runtime_secrets
  secret_id = each.value.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.agent_runtime.email}"
}
