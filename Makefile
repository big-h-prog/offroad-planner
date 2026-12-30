.PHONY: install dev-web run-cli lint typecheck test eval-offline eval-adk tf-validate deploy-cloud-run deploy-agent-engine

PYTHON ?= python3

install:
	$(PYTHON) -m pip install -e ".[dev]"

install-gcp:
	$(PYTHON) -m pip install -e ".[gcp,dev]"

# Local Google ADK Web UI with trace & session inspection
dev-web:
	adk web .

# Interactive CLI runner with persistent SQLite sessions and HITL confirmation prompts
run-cli:
	offroad-planner

lint:
	ruff check offroad_planner tests

typecheck:
	mypy offroad_planner

# Fast offline unit + deterministic golden regression suite (runs in CI without LLM spend)
test:
	pytest -m "not live_eval"

eval-offline:
	pytest tests/eval/test_golden_regression.py tests/eval/test_adk_eval.py -m "not live_eval"

# Live Google ADK CLI evaluation against the golden dataset (requires GOOGLE_API_KEY or Vertex ADC)
eval-adk:
	adk eval offroad_planner tests/eval/golden_dataset.evalset.json --config_file_path tests/eval/eval_config.json

# Validate Terraform IaC formatting and configuration syntax
tf-validate:
	terraform -chdir=infra/terraform fmt -check -recursive
	terraform -chdir=infra/terraform init -backend=false
	terraform -chdir=infra/terraform validate

# Deploy directly via Google ADK CLI to Cloud Run
deploy-cloud-run:
	@test -n "$(GCP_PROJECT_ID)" || (echo "Set GCP_PROJECT_ID first" && exit 1)
	adk deploy cloud_run \
		--project="$(GCP_PROJECT_ID)" \
		--region="$${GCP_LOCATION:-us-central1}" \
		--service_name="trailforge-offroad-planner" \
		--with_ui \
		offroad_planner

# Deploy directly via Google ADK CLI to Vertex AI Agent Engine
deploy-agent-engine:
	@test -n "$(GCP_PROJECT_ID)" || (echo "Set GCP_PROJECT_ID first" && exit 1)
	@test -n "$(STAGING_BUCKET)" || (echo "Set STAGING_BUCKET=gs://... first" && exit 1)
	adk deploy agent_engine \
		--project="$(GCP_PROJECT_ID)" \
		--region="$${GCP_LOCATION:-us-central1}" \
		--staging_bucket="$(STAGING_BUCKET)" \
		--display_name="TrailForge Offroad Planner" \
		offroad_planner
