# Persistent session state database (Cloud SQL PostgreSQL for ADK DatabaseSessionService)
resource "google_sql_database_instance" "sessions" {
  name                = "trailforge-sessions-${var.environment}"
  database_version    = "POSTGRES_16"
  region              = var.region
  deletion_protection = var.environment == "production"

  settings {
    tier              = var.cloud_sql_tier
    availability_type = var.environment == "production" ? "REGIONAL" : "ZONAL"

    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = var.environment == "production"
    }

    ip_configuration {
      ipv4_enabled = true
      ssl_mode     = "ENCRYPTED_ONLY"
    }
  }

  depends_on = [google_project_service.enabled_apis]
}

resource "google_sql_database" "adk_sessions_db" {
  name     = "offroad_sessions"
  instance = google_sql_database_instance.sessions.name
}

# Persistent Firestore Native database for cross-session vector trip memory store
resource "google_firestore_database" "vector_memory" {
  project     = var.project_id
  name        = "trailforge-memory-${var.environment}"
  location_id = var.region
  type        = "FIRESTORE_NATIVE"
  depends_on  = [google_project_service.enabled_apis]
}
