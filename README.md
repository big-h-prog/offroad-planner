# TrailForge — Multi-Agent 4WD & Overlanding Offroad Trip Planner

**TrailForge** is a production-grade, multi-agent Concierge system built with the **Google Agent Development Kit (`google-adk`)** that automates end-to-end backcountry 4WD and overlanding trip planning with full AgentOps engineering.

> **Synthetic Toy Dataset Notice:** All trails, weather advisories, vehicle profiles, permit references, and historical trip lessons in this repository are strictly synthetic data created for public demonstration and automated evaluation.

---

## Problem & Solution

### Problem
Planning a safe multi-day 4WD / overlanding expedition is manual and error-prone: travelers must cross-reference trail difficulty ratings, seasonal flood/fire closures, vehicle ground clearance and drivetrain capability, tire-pressure adjustments, off-road fuel consumption (with safety reserves), temperature-adjusted water budgets, backcountry permits, and emergency float plans. Missing a single detail — such as a washed-out crossing or insufficient fuel range — can lead to stranded vehicles or safety incidents.

### Solution
**TrailForge** coordinates a team of specialized Google ADK agents to transform natural-language trip goals into safety-audited, mechanically grounded itineraries:

- **Intake & Normalization (`trip_intake_agent`)**: Extracts strict `TripIntakeBrief` JSON parameters on **Gemini 2.5 Flash**.
- **Parallel Scouting Swarm (`parallel_scouting_swarm`)**: Concurrently runs trail/RAG discovery (`trail_scout_agent`), seasonal hazard & closure advisories (`hazard_weather_agent`), and vehicle readiness + 25%-reserve fuel/water engineering (`vehicle_logistics_agent`).
- **Generator–Critic Self-Evaluation Loop (`itinerary_refinement_loop`)**: Synthesizes a structured `OverlandItineraryPlan` on **Gemini 2.5 Pro** (`expedition_architect_agent`) and self-evaluates groundedness, closure compliance, and vehicle capability (`safety_self_eval_critic_agent`) before approving.
- **Human-in-the-Loop Backcountry Filing (`backcountry_filing_agent`)**: High-stakes actions (submitting paid backcountry permits and dispatching overdue-rescue emergency float plans) explicitly pause execution via ADK `ToolConfirmation` until a human reviews and approves.

---

## Architecture Overview

```mermaid
flowchart TD
    User["User / ADK Web UI / CLI"] --> Guard["TrailSafetyPolicyPlugin\n(Prompt Injection + Model Armor + Output PII Scrub)"]
    Guard --> Router["StrategicModelRoutingPlugin\n(Flash vs Pro Dynamic Routing)"]
    Router --> Obs["AgentOpsObservabilityPlugin\n(Structured JSON Intent/Outcome + OpenTelemetry Spans)"]
    Obs --> Coord["offroad_coordinator\n(Coordinator LlmAgent - Gemini Flash/Pro)"]

    Coord --> Pipeline["trip_planning_pipeline\n(SequentialAgent)"]
    Coord --> Filing["backcountry_filing_agent\n(HITL-Gated LlmAgent)"]

    Pipeline --> Intake["trip_intake_agent\n(Flash | output_schema=TripIntakeBrief)"]
    Intake --> Swarm["parallel_scouting_swarm\n(ParallelAgent)"]

    Swarm --> Scout["trail_scout_agent\n(Trail Catalog + Persistent Vector RAG)"]
    Swarm --> Hazard["hazard_weather_agent\n(Weather, Flooding & Closure Advisories)"]
    Swarm --> Vehicle["vehicle_logistics_agent\n(4WD Readiness + 25% Fuel/Water Math)"]

    Swarm --> Loop["itinerary_refinement_loop\n(LoopAgent, max_iterations=2)"]
    Loop --> Arch["expedition_architect_agent\n(Gemini 2.5 Pro | output_schema=OverlandItineraryPlan)"]
    Arch --> Critic["safety_self_eval_critic_agent\n(Gemini 2.5 Pro | Self-Eval + approve_expedition_plan)"]

    Filing --> HITL{"Human-in-the-Loop Gate\n(ADK ToolConfirmation)"}
    HITL -->|Approved| Execute["Issue Synthetic Permit /\nDispatch Float Plan"]
    HITL -->|Rejected| Cancel["Guided Cancellation\n(No Charge / No Dispatch)"]

    Coord -.->|"Non-blocking asyncio.Task"| AsyncMem["AsyncMemoryConsolidator\n(PII Redaction -> SQLite/Firestore Vector DB)"]
    Coord <--> SessionDB["DatabaseSessionService\n(SQLite Local / Cloud SQL Postgres Prod)"]
```

---

## AgentOps Code Review Matrix (19 / 19 Criteria)

| Category | Criteria | Implementation & Code Evidence |
| :--- | :--- | :--- |
| **1. Tool & Interface Design** | **Comprehensive Tool Docstrings** | Google-style docstrings documenting purpose, units, constraints, every parameter, and return/error semantics across [`offroad_planner/tools/`](offroad_planner/tools/) (enforced by unit test). |
| | **Descriptive Naming** | Verb-noun domain-specific names: `search_offroad_trails_by_criteria`, `fetch_trail_hazards_and_weather_advisory`, `evaluate_4wd_vehicle_trail_readiness`, `calculate_overland_fuel_and_water_budget`, `retrieve_similar_past_trip_lessons`, `submit_backcountry_trail_permit_application`, `dispatch_emergency_float_plan_to_contact`. |
| | **Explicit JSON Schemas** | Strict Pydantic v2 models (`extra="forbid"`, numeric/enum bounds) for every tool input/output and ADK `output_schema` (`TripIntakeBrief`, `OverlandItineraryPlan`) in [`offroad_planner/schemas/models.py`](offroad_planner/schemas/models.py). |
| | **Guided Error Handling** | [`ToolErrorResponse`](offroad_planner/schemas/errors.py) returns `error_code`, `recovery_instructions`, `valid_alternatives`, and `retryable` back to the LLM instead of crashing; paired with ADK `ReflectAndRetryToolPlugin`. |
| **2. Context & Memory** | **Robust System Instructions** | Explicit `TRAILFORGE_CONSTITUTION` (persona, 4WD engineering standards, safety invariants, HITL mandate, error-recovery protocol) and role charters in [`offroad_planner/prompts/constitution.py`](offroad_planner/prompts/constitution.py). |
| | **History Compaction** | Native ADK `EventsCompactionConfig` + `LlmEventSummarizer` + `ContextCacheConfig` wired into [`offroad_planner/app.py`](offroad_planner/app.py), plus deterministic token-budget `SlidingWindowCompactor` in [`offroad_planner/memory/compaction.py`](offroad_planner/memory/compaction.py). |
| | **Persistent Session State** | ADK `DatabaseSessionService` (SQLite locally, Cloud SQL PostgreSQL in GCP) in [`offroad_planner/memory/session_store.py`](offroad_planner/memory/session_store.py) + persistent vector store (`SQLiteVectorStore`, `FirestoreVectorStore`, `VertexAISearchVectorStore`) in [`offroad_planner/memory/vector_store.py`](offroad_planner/memory/vector_store.py) & `VertexAiMemoryBankService` factory. |
| | **Async Memory Operations** | Non-blocking `AsyncMemoryConsolidator` (`asyncio.Queue` + background worker `asyncio.Task` + `AsyncMemoryPlugin`) in [`offroad_planner/memory/async_memory.py`](offroad_planner/memory/async_memory.py). |
| **3. Orchestration & Logic** | **Multi-Agent Patterns** | ADK Coordinator (`offroad_coordinator`) + `SequentialAgent` (`trip_planning_pipeline`) + `ParallelAgent` (`parallel_scouting_swarm`) + `LoopAgent` (`itinerary_refinement_loop`) in [`offroad_planner/agents/factory.py`](offroad_planner/agents/factory.py). |
| | **Strategic Model Routing** | Static role-tier routing (Gemini 2.5 Flash for intake/scouting/compaction, Gemini 2.5 Pro for expedition synthesis & critique) plus dynamic complexity upgrade plugin in [`offroad_planner/routing/model_router.py`](offroad_planner/routing/model_router.py). |
| | **Guardrails & Policy Plugins** | `TrailSafetyPolicyPlugin(BasePlugin)` screening prompt injection, illegal closure bypass, Google Cloud Model Armor templates, closed-trail tool blocks, and output PII scrubbing in [`offroad_planner/plugins/guardrails.py`](offroad_planner/plugins/guardrails.py), plus self-eval loop critic. |
| | **Human-in-the-Loop Hooks** | Explicit ADK `FunctionTool(..., require_confirmation=...)` + `tool_context.request_confirmation(...)` pause/resume gates for permit applications and emergency float plans in [`offroad_planner/hitl/confirmation.py`](offroad_planner/hitl/confirmation.py) and [`offroad_planner/tools/filing_tools.py`](offroad_planner/tools/filing_tools.py). |
| **4. Observability & Tracing** | **Structured JSON Logging** | `structlog` JSON logging with Cloud Logging severity & trace fields in [`offroad_planner/observability/logging.py`](offroad_planner/observability/logging.py); zero `print()` calls in agent modules (enforced by Ruff `T20` & unit test). |
| | **Intent vs. Outcome Capture** | `AgentOpsObservabilityPlugin(BasePlugin)` correlates pre-execution `agent.tool.intent` / `agent.model.intent` logs with post-execution `agent.tool.outcome` / `agent.model.outcome` logs via shared `call_id` in [`offroad_planner/plugins/observability_plugin.py`](offroad_planner/plugins/observability_plugin.py). |
| | **Distributed Tracing** | OpenTelemetry `TracerProvider` linking request -> agent -> LLM -> tool -> async memory spans, with OTLP & Google Cloud Trace (`CloudTraceSpanExporter`) support in [`offroad_planner/observability/tracing.py`](offroad_planner/observability/tracing.py). |
| | **PII Redaction** | `PIIRedactor` combining Google Cloud DLP (`google-cloud-dlp`) with deterministic regex/key scrubbing wired into **both** the logging processor pipeline and memory persistence in [`offroad_planner/observability/pii_redaction.py`](offroad_planner/observability/pii_redaction.py). |
| **5. Infrastructure & CI/CD** | **Automated Evaluation Suites** | ADK golden evaluation dataset ([`tests/eval/golden_dataset.evalset.json`](tests/eval/golden_dataset.evalset.json)), `eval_config.json`, `AgentEvaluator` (`adk eval`), offline deterministic golden regression harness, full unit tests, and GitHub Actions CI in [`.github/workflows/ci.yml`](.github/workflows/ci.yml). |
| | **Infrastructure as Code** | Modular Terraform stack in [`infra/terraform/`](infra/terraform/) provisioning Cloud Run v2, Cloud SQL Postgres, Firestore, Secret Manager, Artifact Registry, GCS staging bucket, APIs & least-privilege IAM, plus `Dockerfile`, `Makefile`, and `adk deploy` / Agent CLI deployment workflows in [`docs/deployment.md`](docs/deployment.md). |
| | **Secure Secret Management** | Zero hardcoded credentials; Google Cloud Secret Manager runtime loader with ADC & Pydantic `SecretStr` masking in [`offroad_planner/config/secrets.py`](offroad_planner/config/secrets.py), `.env.example` template, and CI secret hygiene checks. |

---

## Quickstart (Local-First)

### 1. Install Dependencies
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```
*(For GCP integrations — Secret Manager, Cloud DLP, Cloud Trace, Cloud SQL Postgres, Firestore, Vertex AI — install `pip install -e ".[gcp,dev]"`.)*

### 2. Configure Environment
```bash
cp .env.example .env
# Edit .env and set GOOGLE_API_KEY (or GOOGLE_GENAI_USE_VERTEXAI=TRUE with gcloud ADC)
```

### 3. Run Locally
- **Google ADK Web UI (recommended for visual trace & HITL inspection):**
  ```bash
  adk web .
  ```
- **Interactive CLI (with persistent SQLite sessions & HITL approval prompts):**
  ```bash
  offroad-planner
  ```
- **Single-shot CLI demo:**
  ```bash
  offroad-planner --prompt "Plan a 2-day moderate canyon 4WD trip in redstone_basin for 2 travelers with a 4WD low-range rig, 225mm clearance, all-terrain tires, and an 85L tank."
  ```

### 4. Run Automated Tests & Evaluation Suites
```bash
# Lint & static type checking
ruff check offroad_planner tests
mypy offroad_planner

# Offline unit tests + deterministic golden dataset regression suite (no API key needed)
pytest -m "not live_eval"

# Live Google ADK CLI evaluation against Gemini / Vertex AI
adk eval offroad_planner tests/eval/golden_dataset.evalset.json \
  --config_file_path tests/eval/eval_config.json
```

---

## Production Deployment on Google Cloud

See [`docs/deployment.md`](docs/deployment.md) for complete instructions covering:
1. Provisioning Cloud Run v2, Cloud SQL PostgreSQL, Firestore, Secret Manager, and IAM via **Terraform** (`infra/terraform/`).
2. Deploying via **Google ADK CLI** (`adk deploy cloud_run` / `adk deploy agent_engine`) or **Agent Starter Pack / Agents CLI** (`uvx agent-starter-pack enhance`).
3. Populating secrets securely in **Google Cloud Secret Manager** and viewing linked traces/logs in **Cloud Observability**.

---

## Project Layout

```text
offroad-planner/
├── offroad_planner/
│   ├── agent.py                 # Standard ADK discovery entrypoint (app, root_agent)
│   ├── app.py                   # ADK App container (compaction, caching, plugins)
│   ├── cli.py                   # Interactive CLI with persistent sessions & HITL prompts
│   ├── agents/factory.py        # Coordinator + Sequential + Parallel + Loop multi-agent graph
│   ├── config/
│   │   ├── settings.py          # Typed Pydantic Settings (zero hardcoded secrets)
│   │   └── secrets.py           # Google Cloud Secret Manager provider + SecretStr
│   ├── data/synthetic_trails.py # Strictly synthetic 4WD trail & hazard dataset
│   ├── hitl/confirmation.py     # ADK ToolConfirmation & declarative HITL predicates
│   ├── memory/
│   │   ├── session_store.py     # DatabaseSessionService & VertexAiMemoryBankService
│   │   ├── vector_store.py      # Persistent SQLite / Firestore / Vertex AI Search stores
│   │   ├── compaction.py        # ADK EventsCompactionConfig + SlidingWindowCompactor
│   │   └── async_memory.py      # Non-blocking asyncio memory consolidation worker
│   ├── observability/
│   │   ├── logging.py           # Structured JSON logging (Cloud Logging + trace correlation)
│   │   ├── tracing.py           # OpenTelemetry SDK + OTLP / Cloud Trace exporter
│   │   └── pii_redaction.py     # Cloud DLP + deterministic regex/key PII scrubber
│   ├── plugins/
│   │   ├── observability_plugin.py # Pre-execution Intent vs Post-execution Outcome plugin
│   │   └── guardrails.py        # Prompt injection, Model Armor, closure & PII policy plugin
│   ├── prompts/constitution.py  # TrailForge Agent Constitution & sub-agent charters
│   ├── routing/model_router.py  # Strategic Gemini Flash / Pro static & dynamic routing
│   ├── schemas/
│   │   ├── models.py            # Strict Pydantic v2 input/output & agent JSON schemas
│   │   └── errors.py            # Guided ToolErrorResponse contracts
│   └── tools/                   # Domain-specific 4WD tools with HITL & error recovery
├── infra/terraform/             # Modular GCP Terraform IaC (Cloud Run, Cloud SQL, Secret Manager, IAM)
├── tests/
│   ├── eval/                    # ADK golden_dataset.evalset.json, eval_config.json, regression harness
│   └── unit/                    # Comprehensive unit tests across all 5 AgentOps categories
├── .github/workflows/ci.yml     # Automated CI/CD (lint, mypy, secret scan, pytest, terraform, adk eval)
├── Dockerfile                   # Production container running `adk api_server --otel_to_cloud`
├── Makefile                     # Developer & deployment shortcuts
└── docs/deployment.md           # Terraform, ADK CLI & Agent Starter Pack deployment guide
```

## License
Apache-2.0 — see [`LICENSE`](LICENSE).
