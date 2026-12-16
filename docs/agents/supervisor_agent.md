# Agent Card: `supervisor_agent` (Agent D — Hybrid LangGraph Supervisor / Router)

## 1. Overview & Owner
- **Agent Identifier:** `supervisor_agent` (`SupervisorAgent`)
- **Implementation File:** [`agents/supervisor.py`](../../agents/supervisor.py)
- **CLI Entry Point:** [`run.py`](../../run.py)
- **Primary Owner:** Bhavya Singh (Model & Orchestration Lead)

## 2. Responsibilities
1. **Multi-Agent Routing (`classify_node`):**
   - Resolves registered corpus inputs via a **two-pass manifest lookup** (`_get_manifest_row` / `_lookup_manifest` in `data/manifest.csv`): exact `document_id` match across all 37 manifest entries first, falling back to `source_id` only when `document_id` is omitted.
   - Classifies **unseen/surprise inputs** (`route_unseen`, `route_file`) using structural file/table/prose inspection (`_classify_by_rules` — checking extension, HTML table cell density, PDF scan density, and header vocabulary) + optional `qwen2.5:3b` LLM classification (`--use-llm`) into:
     - `stats_tables_agent` (Agent A) for statistical PDFs, scanned statistical reports, Excel workbooks, CSVs, and Hindi/English HTML tables.
     - `advisory_registry_agent` (Agent B) for spray schedules, package of practices, variety bulletins, seed catalogues, and weather/agro-advisory PDFs.
     - `dynamic_portal_agent` (Agent C) for interactive JS/API market and crop insurance portals.
2. **Honest Input Resolution & Remote URL Fetching (`dispatch_node`):**
   - Resolves local files strictly on disk and fetches remote `http(s)://` URLs via `requests.get` into `logs/http_cache/` (`_download_remote_url`) with zero silent substitution to local corpus files. Missing files or unreachable URLs raise `FileNotFoundError` / `ConnectionError` so `_should_retry` and `fallback_node` handle failures transparently.
3. **Stateful Execution, Retry Loop & Fault Injection (`dispatch_node` -> `_should_retry` -> `fallback_node`):**
   - Executes specialist agents inside a compiled `LangGraph` `StateGraph` (`START` -> `classify_node` -> `dispatch_node` -> conditional `_should_retry` -> `fallback_node` -> `persist_node` -> `END`).
   - Retries transient or recoverable dispatch errors up to `max_retries = 2` (`attempts = 2`) before escalating to `fallback_node` (`status = "escalated"` / `"manual_required"`).
   - Supports live fault injection (`--fault-inject timeout | malformed_output | missing_field | permanent_failure`).
4. **LangSmith Observability & Automation Telemetry (`persist_node`):**
   - Instrumented with `@traceable` (`langsmith`) when `LANGCHAIN_TRACING_V2=true` / `LANGSMITH_API_KEY` is configured, and always writes offline LangSmith-compatible run trace records to `logs/langsmith_traces/supervisor_traces.jsonl` alongside `extraction_runs` and `logs/automation_log.csv`.

## 3. Inputs & Outputs
- **Inputs:** `source_id`, `document_id`, remote `url`, or local `file_path` (`python run.py --input <path>`), plus optional `--fault-inject`, `--use-llm`, and `--use-adapter` flags.
- **Outputs:** Final `AgentState` containing `route`, `modality`, `domain`, `status`, `retry_count`, `trajectory`, `errors`, and child agent extraction summary.

## 4. Model vs. Fixed Code Boundary
- **Fixed Deterministic Code:** Two-pass manifest lookup, file extension & table/prose density structural rules, HTTP cache download, LangGraph state transitions, retry counters, and DB/trace persistence.
- **Model Layer:** Optional `qwen2.5:3b` zero-shot document modality/domain classification (`--use-llm`) for ambiguous unseen inputs, plus downstream PEFT LoRA adapter (`--use-adapter`) in Agent B.

## 5. Known Limitations
- ASP.NET `__VIEWSTATE` query shells without static data rows are escalated cleanly to `manual_required`, while dynamic portals (Agmarknet, eNAM, HPMC, PMFBY) are routed to `dynamic_portal_agent`.
