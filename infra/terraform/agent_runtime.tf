# Artifact Registry repository for TrailForge container images
resource "google_artifact_registry_repository" "trailforge" {
  location      = var.region
  repository_id = "trailforge-${var.environment}"
  description   = "Container images for TrailForge ADK multi-agent planner."
  format        = "DOCKER"
  depends_on    = [google_project_service.enabled_apis]
}

# Staging bucket used by `adk deploy agent_engine` / Vertex AI Agent Engine
resource "google_storage_bucket" "agent_engine_staging" {
  name                        = "${var.project_id}-trailforge-staging-${var.environment}"
  location                    = var.region
  uniform_bucket_level_access = true
  force_destroy               = var.environment != "production"

  versioning {
    enabled = true
  }

  depends_on = [google_project_service.enabled_apis]
}

resource "google_storage_bucket_iam_member" "staging_bucket_access" {
  bucket = google_storage_bucket.agent_engine_staging.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.agent_runtime.email}"
}

# Managed Cloud Run v2 runtime serving the TrailForge ADK application
resource "google_cloud_run_v2_service" "trailforge_agent" {
  name     = "trailforge-offroad-planner-${var.environment}"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.agent_runtime.email

    scaling {
      min_instance_count = var.environment == "production" ? 1 : 0
      max_instance_count = 10
    }

    volumes {
      name = "cloudsql"
      cloud_sql_instance {
        instances = [google_sql_database_instance.sessions.connection_name]
      }
    }

    containers {
      image = var.container_image

      ports {
        container_port = 8080
      }

      volume_mounts {
        name       = "cloudsql"
        mount_path = "/cloudsql"
      }

      env {
        name  = "OFFROAD_ENV"
        value = var.environment
      }
      env {
        name  = "GCP_PROJECT_ID"
        value = var.project_id
      }
      env {
        name  = "GCP_LOCATION"
        value = var.region
      }
      env {
        name  = "GOOGLE_GENAI_USE_VERTEXAI"
        value = "TRUE"
      }
      env {
        name  = "USE_SECRET_MANAGER"
        value = "true"
      }
      env {
        name  = "VECTOR_STORE_BACKEND"
        value = "firestore"
      }
      env {
        name  = "ENABLE_CLOUD_DLP"
        value = tostring(var.enable_cloud_dlp)
      }
      env {
        name  = "MODEL_ARMOR_TEMPLATE_ID"
        value = var.model_armor_template_id
      }
      env {
        name  = "LOG_FORMAT"
        value = "json"
      }
      env {
        name  = "OTEL_EXPORTER_MODE"
        value = "gcp_trace"
      }
      env {
        name = "SESSION_DB_URL"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.runtime_secrets["trailforge-session-db-url"].secret_id
            version = "latest"
          }
        }
      }

      resources {
        limits = {
          cpu    = "2"
          memory = "2Gi"
        }
      }
    }
  }

  depends_on = [
    google_project_service.enabled_apis,
    google_secret_manager_secret_iam_member.runtime_secret_access,
  ]
}
