# Deploying TrailForge to Google Cloud

This guide covers reproducible deployment of **TrailForge** using **Terraform Infrastructure as Code**, **Google Cloud Secret Manager**, the **Google ADK CLI (`adk deploy`)**, and **Agent Starter Pack / Agents CLI**.

---

## 1. Provision GCP Infrastructure with Terraform

```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars
# Update project_id, region, and container_image in terraform.tfvars (gitignored)

terraform init
terraform fmt -check -recursive
terraform validate
terraform plan -out=tfplan
terraform apply tfplan
```

Terraform provisions:
- Required Google Cloud APIs (Vertex AI, Cloud Run, Cloud SQL, Firestore, Secret Manager, Cloud DLP, Cloud Trace, Cloud Logging, Artifact Registry)
- Dedicated least-privilege runtime service account (`trailforge-agent-<env>`)
- Secret Manager secret containers (`trailforge-gemini-api-key-<env>`, `trailforge-session-db-url-<env>`, `trailforge-permit-bureau-token-<env>`) with IAM bindings (no secret values stored in Git or state)
- Cloud SQL PostgreSQL 16 instance & database (`offroad_sessions`) for ADK `DatabaseSessionService`
- Firestore Native database for persistent vector trip memories
- Artifact Registry Docker repository & GCS staging bucket for Vertex AI Agent Engine
- Cloud Run v2 service with Secret Manager env injection and Cloud Trace enabled

---

## 2. Populate Secrets Securely (Never Commit Keys)

Add secret versions out-of-band after Terraform creates the secret containers:

```bash
# Example: Cloud SQL asyncpg connection URL
printf '%s' "postgresql+asyncpg://USER:PASSWORD@/offroad_sessions?host=/cloudsql/PROJECT:REGION:trailforge-sessions-staging" \
  | gcloud secrets versions add trailforge-session-db-url-staging --data-file=-

# Optional (only if not using Vertex AI ADC)
printf '%s' "YOUR_API_KEY" \
  | gcloud secrets versions add trailforge-gemini-api-key-staging --data-file=-
```

---

## 3. Deploy Using Google ADK CLI (`adk deploy`)

### Option A — Deploy to Cloud Run with ADK UI
```bash
export GCP_PROJECT_ID="your-gcp-project-id"
export GCP_LOCATION="us-central1"

adk deploy cloud_run \
  --project="${GCP_PROJECT_ID}" \
  --region="${GCP_LOCATION}" \
  --service_name="trailforge-offroad-planner" \
  --with_ui \
  offroad_planner
```

### Option B — Deploy to Vertex AI Agent Engine
```bash
export GCP_PROJECT_ID="your-gcp-project-id"
export GCP_LOCATION="us-central1"
export STAGING_BUCKET="gs://${GCP_PROJECT_ID}-trailforge-staging-staging"

adk deploy agent_engine \
  --project="${GCP_PROJECT_ID}" \
  --region="${GCP_LOCATION}" \
  --staging_bucket="${STAGING_BUCKET}" \
  --display_name="TrailForge Offroad Planner" \
  offroad_planner
```

### Option C — Agent Starter Pack / Agents CLI Workflow
TrailForge follows standard `google-adk` root-package conventions (`offroad_planner/agent.py` exporting `app` and `root_agent`), making it directly compatible with the official Agent Starter Pack / Agents CLI lifecycle:

```bash
# Enhance with additional deployment templates or CI/CD hooks via Agent Starter Pack
uvx agent-starter-pack enhance . --adk

# Or build and push the included production Dockerfile with Cloud Trace enabled
docker build -t "${GCP_LOCATION}-docker.pkg.dev/${GCP_PROJECT_ID}/trailforge-staging/offroad-planner:v1" .
docker push "${GCP_LOCATION}-docker.pkg.dev/${GCP_PROJECT_ID}/trailforge-staging/offroad-planner:v1"
```

---

## 4. Verifying Observability & Evaluations in Production

- **Structured JSON Logs**: Inspect Cloud Logging filtered by `jsonPayload.event="agent.tool.intent"` and `jsonPayload.event="agent.tool.outcome"` joined by `jsonPayload.call_id`. Verify zero PII appears in any log entry.
- **Distributed Tracing**: Open **Cloud Trace** to view linked end-to-end spans (`cli.handle_turn` / HTTP request -> `agent.offroad_coordinator` -> `tool.*` -> `llm.generate.*` -> `memory.async_consolidate`).
- **Automated Regression Gate**: Run `adk eval` in GitHub Actions (`workflow_dispatch` with `run_live_eval=true`) against `tests/eval/golden_dataset.evalset.json`.
