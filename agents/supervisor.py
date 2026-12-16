"""Agent D: LangGraph Hybrid Supervisor / Router (Owner: Bhavya Singh — Model Lead).

Implements Phase 2 Section 4 — Hybrid Supervisor/Router orchestration with LangSmith tracing.

Responsibilities
----------------
- Reads `data/manifest.csv` (with exact `document_id`-first lookup so multi-document sources
  like `hp_agri_production` and `imd_shimla_weather` never collide) or accepts an unseen
  document URL / local file path.
- Routes each document to the correct specialist agent:
    ┌─────────────────────────────────────────────────────────────────┐
    │  Modality / domain tag      →  Specialist Agent routed          │
    ├─────────────────────────────────────────────────────────────────┤
    │  stats_tables_agent         →  StatisticalTablesAgent (Agent A) │
    │  advisory_registry_agent    →  AdvisoryRegistryAgent (Agent B)  │
    │  dynamic_portal_agent       →  DynamicPortalAgent (Agent C)*   │
    └─────────────────────────────────────────────────────────────────┘
- Honest remote fetching & error escalation: unseen `http(s)://` URLs are genuinely fetched
  via HTTP into `logs/http_cache/` (never substituted with local corpus files). Missing local
  files or failed HTTP requests trigger real LangGraph retry (`_should_retry`) and fallback
  escalation (`_fallback_node` -> `status="escalated"` / `manual_required`).
- Observability: instrumented with `@traceable` (`langsmith`) plus offline structured trace
  persistence in `logs/langsmith_traces/supervisor_traces.jsonl`.
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import pathlib
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Optional, TypedDict, TypeVar

import requests

from config import CORPUS_DIR, DATA_DIR, PROJECT_ROOT, get_db, get_llm
from schema.models import ExtractionRunRecord
from tools.mongodb.core import upsert_records

logger = logging.getLogger(__name__)

_F = TypeVar("_F", bound=Callable[..., Any])

try:
    from langgraph.graph import END, START, StateGraph  # type: ignore[import]

    _LANGGRAPH_AVAILABLE = True
except ImportError:
    _LANGGRAPH_AVAILABLE = False
    logger.warning("langgraph not installed — SupervisorAgent will run in sequential fallback mode.")

try:
    from langsmith import traceable as _ls_traceable  # type: ignore[import]

    _LANGSMITH_INSTALLED = True
except ImportError:
    _LANGSMITH_INSTALLED = False

    def _ls_traceable(*_args: Any, **_kwargs: Any) -> Callable[[_F], _F]:
        def _decorator(fn: _F) -> _F:
            return fn

        return _decorator


class AgentState(TypedDict, total=False):
    """Shared LangGraph state passed between supervisor nodes."""

    run_id: str
    source_id: str
    document_id: str
    url: str
    local_path: Optional[str]
    modality: str
    domain: str
    route: str
    status: str
    retry_count: int
    errors: list[str]
    trajectory: list[dict[str, Any]]
    fault_inject: Optional[str]
    result: Optional[dict[str, Any]]
    started_at: str
    ended_at: Optional[str]


_CLASSIFY_PROMPT = """You are a routing agent for a Himachal Pradesh agricultural data pipeline.

Given the following document metadata, output a JSON object with exactly two keys:
- "modality": one of ["pdf_table", "pdf_advisory", "pdf_registry", "html_table",
                      "html_advisory", "xlsx_table", "csv_table", "dynamic_portal",
                      "api_json", "pdf_scanned_ocr", "unknown"]
- "domain":   one of ["stats_tables", "advisory_registry", "market_prices", "unknown"]

Document metadata:
  URL/Path: {url}
  Source name hint: {name_hint}
  Language: {language}

Return ONLY the JSON object, no explanation."""


def _classify_by_rules(url_or_path: str, name_hint: str = "") -> dict[str, str]:
    """Deterministic keyword + extension + structural content classifier for unseen documents."""
    combined = f"{url_or_path} {name_hint}".lower()

    # Check if local file exists so we can inspect its header/first bytes
    p = pathlib.Path(url_or_path)
    if not p.exists() and not url_or_path.startswith(("http://", "https://")):
        cand = PROJECT_ROOT / url_or_path
        if cand.exists():
            p = cand

    content_sample = ""
    suffix = p.suffix.lower()
    is_local_file = p.exists() and p.is_file()
    pdf_low_digital_text = False
    pdf_has_ruling_grid = False

    if is_local_file:
        if suffix in {".html", ".htm", ".csv", ".txt", ".json"}:
            try:
                content_sample = p.read_text(encoding="utf-8", errors="ignore")[:2500].lower()
            except Exception:
                pass
        elif suffix == ".pdf":
            try:
                import pymupdf

                doc = pymupdf.open(str(p))
                pages_txt = [(doc[i].get_text("text") or "") for i in range(min(2, len(doc)))]
                content_sample = " ".join(pages_txt)[:2500].lower()
                doc.close()
                if len(content_sample.strip()) < 60:
                    pdf_low_digital_text = True
                    from tools.table_extractor.core import discover_scanned_table_pages

                    grid_pages = discover_scanned_table_pages(p, max_candidates=1)
                    pdf_has_ruling_grid = len(grid_pages) > 0
            except Exception:
                pass

    combined_full = f"{combined} {content_sample}"

    if any(k in combined_full for k in ["agmarknet", "enam", "hpmc", "pmfby", "mandi price"]):
        return {"modality": "dynamic_portal", "domain": "market_prices"}

    # Spreadsheet extensions are unambiguously tabular statistical files unless advisory-tagged
    if suffix in {".xlsx", ".xls"} or any(ext in combined for ext in [".xlsx", ".xls"]):
        return {"modality": "xlsx_table", "domain": "stats_tables"}
    if suffix == ".csv" or ".csv" in combined:
        return {"modality": "csv_table", "domain": "stats_tables"}

    # Explicit advisory / variety / seed / weather domain signals
    if any(
        k in combined_full
        for k in [
            "spray",
            "advisory",
            "package of practices",
            "package_of_practices",
            "cskhpkv",
            "variety",
            "varieties",
            "kufri",
            "year of release",
            "cpri",
            "seed catalogue",
            "seed class",
            "indiaseeds",
            "nsc",
            "weather",
            "climatolog",
            "rainfall over",
            "temperatures over",
            "maximum temperature",
            "mausam",
            "imd",
            "fungicide",
            "pesticide",
            "dosage",
            "growth stage",
            "पूर्वानुमान",
            "सलाह",
        ]
    ):
        if suffix in {".html", ".htm"} or ".htm" in combined:
            return {"modality": "html_advisory", "domain": "advisory_registry"}
        if "variety" in combined_full or "varieties" in combined_full or "kufri" in combined_full:
            return {"modality": "pdf_registry", "domain": "advisory_registry"}
        return {"modality": "pdf_advisory", "domain": "advisory_registry"}

    # Explicit statistical / area / production / trade table signals
    if any(
        k in combined_full
        for k in [
            "area",
            "production",
            "district wise",
            "districtwise",
            "horticulture",
            "hectare",
            "metric ton",
            "'000 mt",
            "000 ha",
            "apeda",
            "export",
            "nhb",
            "upag",
            "फसल",
            "क्षेत्र",
            "उत्पादन",
        ]
    ):
        if suffix in {".html", ".htm"} or ".htm" in combined:
            return {"modality": "html_table", "domain": "stats_tables"}
        if pdf_low_digital_text:
            return {"modality": "pdf_scanned_ocr", "domain": "stats_tables"}
        return {"modality": "pdf_table", "domain": "stats_tables"}

    # Structural fallback based on actual file format & layout inspection
    if suffix in {".html", ".htm"}:
        if "<table" in content_sample:
            return {"modality": "html_table", "domain": "stats_tables"}
        return {"modality": "html_advisory", "domain": "advisory_registry"}

    if suffix == ".pdf":
        if pdf_low_digital_text:
            if pdf_has_ruling_grid:
                return {"modality": "pdf_scanned_ocr", "domain": "stats_tables"}
            return {"modality": "pdf_advisory", "domain": "advisory_registry"}
        digits = sum(1 for c in content_sample if c.isdigit())
        if digits >= 40:
            return {"modality": "pdf_table", "domain": "stats_tables"}
        return {"modality": "pdf_advisory", "domain": "advisory_registry"}

    return {"modality": "unknown", "domain": "unknown"}


def _classify_with_llm(
    url: str,
    name_hint: str = "",
    language: str = "en",
    llm: Optional[object] = None,
    use_llm: bool = False,
) -> dict[str, str]:
    """Classify an unseen document using deterministic rules/structure first, then optional LLM."""
    rule_cls = _classify_by_rules(url, name_hint)
    if rule_cls["domain"] != "unknown":
        return rule_cls

    if not use_llm:
        low = url.lower()
        if low.endswith((".html", ".htm")):
            return {"modality": "html_table", "domain": "stats_tables"}
        if low.endswith(".pdf"):
            return {"modality": "pdf_table", "domain": "stats_tables"}
        return {"modality": "unknown", "domain": "stats_tables"}

    from langchain_core.messages import HumanMessage

    if llm is None:
        llm = get_llm()
    prompt = _CLASSIFY_PROMPT.format(url=url, name_hint=name_hint, language=language)
    try:
        resp = llm.invoke([HumanMessage(content=prompt)])
        raw = re.sub(r"```(?:json)?\n?", "", resp.content.strip()).strip("`").strip()
        result = json.loads(raw)
        return {
            "modality": str(result.get("modality", "unknown")),
            "domain": str(result.get("domain", "stats_tables")),
        }
    except Exception as exc:
        logger.debug("LLM classification skipped/failed for %s: %s", url, exc)
        return {"modality": "unknown", "domain": "stats_tables"}


def _infer_route_from_domain(domain: str, modality: str) -> str:
    if domain == "stats_tables":
        return "stats_tables_agent"
    if domain == "advisory_registry":
        return "advisory_registry_agent"
    if domain == "market_prices" or "dynamic" in modality:
        return "dynamic_portal_agent"
    if any(k in modality for k in ["advisory", "registry"]):
        return "advisory_registry_agent"
    return "stats_tables_agent"


def _call_agent_c(source_id: str, document_id: str, url: str) -> dict[str, Any]:
    """Stub for Agent C (Dynamic Portal Agent — deferred to Phase 3)."""
    try:
        from agents.dynamic_portal.agent import DynamicPortalAgent  # type: ignore[import]

        agent = DynamicPortalAgent()
        return agent.process_source(source_id)
    except ImportError:
        return {
            "status": "manual_required",
            "source_id": source_id,
            "document_id": document_id,
            "error": "dynamic_portal_agent deferred to Phase 3 (Playwright/API portal ingestion).",
        }


class SupervisorAgent:
    """Hybrid LangGraph Supervisor / Router — Agent D."""

    agent_name = "supervisor_agent"
    agent_version = "2.2.0"

    def __init__(self, use_llm: bool = False, use_adapter: bool = False) -> None:
        self.db = get_db()
        self.use_llm = use_llm
        self.use_adapter = use_adapter
        self._llm: Optional[object] = None
        self._graph = self._build_graph() if _LANGGRAPH_AVAILABLE else None

    @property
    def llm(self) -> object:
        if self._llm is None:
            self._llm = get_llm()
        return self._llm

    def _build_graph(self):  # noqa: ANN201
        graph = StateGraph(AgentState)
        graph.add_node("classify_node", self._classify_node)
        graph.add_node("dispatch_node", self._dispatch_node)
        graph.add_node("fallback_node", self._fallback_node)
        graph.add_node("persist_node", self._persist_node)

        graph.add_edge(START, "classify_node")
        graph.add_edge("classify_node", "dispatch_node")
        graph.add_conditional_edges(
            "dispatch_node",
            self._should_retry,
            {
                "retry": "dispatch_node",
                "escalate": "fallback_node",
                "done": "persist_node",
            },
        )
        graph.add_edge("fallback_node", "persist_node")
        graph.add_edge("persist_node", END)
        return graph.compile()

    @_ls_traceable(name="supervisor.classify_node", run_type="chain")
    def _classify_node(self, state: AgentState) -> AgentState:
        source_id = state.get("source_id", "")
        document_id = state.get("document_id", "")
        url = state.get("url", "")
        local_path = state.get("local_path") or ""
        trajectory = list(state.get("trajectory") or [])

        manifest_route = self._lookup_manifest(source_id, document_id=document_id or None)
        if manifest_route:
            state["route"] = manifest_route
            state["modality"] = "manifest_known"
            state["domain"] = manifest_route.replace("_agent", "")
        else:
            classification = _classify_with_llm(
                url=local_path or url,
                name_hint=source_id,
                llm=(self.llm if self.use_llm else None),
                use_llm=self.use_llm,
            )
            state["modality"] = classification["modality"]
            state["domain"] = classification["domain"]
            state["route"] = _infer_route_from_domain(
                classification["domain"], classification["modality"]
            )

        trajectory.append(
            {
                "node": "classify_node",
                "tool": "route_classifier",
                "args": {
                    "source_id": source_id,
                    "document_id": document_id,
                    "url": url,
                    "local_path": local_path,
                },
                "output": {
                    "modality": state["modality"],
                    "domain": state["domain"],
                    "route": state["route"],
                },
            }
        )
        state["trajectory"] = trajectory
        state["status"] = "running"
        return state

    @_ls_traceable(name="supervisor.dispatch_node", run_type="tool")
    def _dispatch_node(self, state: AgentState) -> AgentState:
        route = state.get("route", "stats_tables_agent")
        source_id = state.get("source_id", "")
        document_id = state.get("document_id", "")
        url = state.get("url", "")
        local_path = state.get("local_path")
        retry_count = state.get("retry_count", 0)
        fault_inject = state.get("fault_inject")
        trajectory = list(state.get("trajectory") or [])

        try:
            # Handle live fault injection on first attempt (retry_count == 0)
            if fault_inject and (retry_count == 0 or fault_inject == "permanent_failure"):
                if fault_inject == "timeout":
                    raise TimeoutError(
                        f"[FAULT_INJECTION:timeout] Simulated network/tool timeout on attempt {retry_count + 1} for {source_id}."
                    )
                elif fault_inject == "malformed_output":
                    raise ValueError(
                        f"[FAULT_INJECTION:malformed_output] Simulated malformed JSON / broken table structure on attempt {retry_count + 1}."
                    )
                elif fault_inject == "missing_field":
                    raise KeyError(
                        f"[FAULT_INJECTION:missing_field] Simulated missing mandatory schema field 'district_id' on attempt {retry_count + 1}."
                    )
                elif fault_inject == "permanent_failure":
                    raise RuntimeError(
                        f"[FAULT_INJECTION:permanent_failure] Unrecoverable upstream portal outage on attempt {retry_count + 1}."
                    )

            if route == "stats_tables_agent":
                result = self._call_agent_a(source_id, document_id, url, local_path=local_path)
            elif route == "advisory_registry_agent":
                result = self._call_agent_b(source_id, document_id, url, local_path=local_path)
            elif route == "dynamic_portal_agent":
                result = _call_agent_c(source_id, document_id, url)
            else:
                raise ValueError(f"Unknown route: {route!r}")

            state["result"] = result
            if isinstance(result, dict):
                step5 = result.get("5_extracted_and_normalized_output", {})
                run_st = (
                    result.get("run_status")
                    or step5.get("status")
                    or result.get("status")
                    or "completed"
                )
                state["status"] = run_st
            else:
                state["status"] = "completed"

            trajectory.append(
                {
                    "node": "dispatch_node",
                    "tool": route,
                    "args": {
                        "source_id": source_id,
                        "document_id": document_id,
                        "attempt": retry_count + 1,
                    },
                    "output": {"status": state["status"]},
                }
            )

        except Exception as exc:
            error_msg = f"Dispatch error (attempt {retry_count + 1}): {exc}"
            if fault_inject:
                print(
                    f"[Supervisor Fault-Injection Demo] Intercepted simulated fault (Attempt {retry_count + 1}): {exc} -> Triggering automatic retry/recovery..."
                )
            else:
                logger.warning("[Supervisor] %s", error_msg)
            errors = list(state.get("errors") or [])
            errors.append(error_msg)
            state["errors"] = errors
            state["status"] = "failed"
            trajectory.append(
                {
                    "node": "dispatch_node",
                    "tool": route,
                    "args": {
                        "source_id": source_id,
                        "document_id": document_id,
                        "attempt": retry_count + 1,
                        "fault_inject": fault_inject,
                    },
                    "output": {"status": "failed", "error": error_msg},
                }
            )

        state["trajectory"] = trajectory
        state["retry_count"] = retry_count + 1
        return state

    def _should_retry(self, state: AgentState) -> str:
        status = state.get("status", "failed")
        retry_count = state.get("retry_count", 1)

        if status in ("completed", "partial"):
            return "done"
        if status == "manual_required":
            return "escalate"
        if retry_count < 2:
            logger.info(
                "[Supervisor] Retry %d/2 for '%s' (%s) using fallback/repaired parameters.",
                retry_count,
                state.get("source_id"),
                state.get("document_id"),
            )
            return "retry"
        logger.warning(
            "[Supervisor] Max retries reached for '%s' (%s); escalating to fallback.",
            state.get("source_id"),
            state.get("document_id"),
        )
        return "escalate"

    @_ls_traceable(name="supervisor.fallback_node", run_type="chain")
    def _fallback_node(self, state: AgentState) -> AgentState:
        source_id = state.get("source_id", "")
        document_id = state.get("document_id", "")
        trajectory = list(state.get("trajectory") or [])
        state["status"] = "escalated"
        errors = list(state.get("errors") or [])
        errors.append(
            f"Max retries exhausted or manual intervention required for {source_id} ({document_id}). "
            "Gracefully degraded and logged to extraction_runs.manual_interventions."
        )
        state["errors"] = errors
        state["result"] = {
            "status": "manual_required",
            "source_id": source_id,
            "document_id": document_id,
            "errors": errors,
        }
        trajectory.append(
            {
                "node": "fallback_node",
                "tool": "escalate_manual_intervention",
                "args": {"source_id": source_id, "document_id": document_id},
                "output": {"status": "manual_required"},
            }
        )
        state["trajectory"] = trajectory
        return state

    @_ls_traceable(name="supervisor.persist_node", run_type="chain")
    def _persist_node(self, state: AgentState) -> AgentState:
        ended_at = datetime.now(timezone.utc).isoformat()
        state["ended_at"] = ended_at
        trajectory = list(state.get("trajectory") or [])

        status_map = {
            "completed": "completed",
            "partial": "partial",
            "failed": "failed",
            "escalated": "manual_required",
            "running": "partial",
            "pending": "partial",
            "manual_required": "manual_required",
        }
        run_status = status_map.get(state.get("status", "failed"), "partial")

        rec_extracted = 0
        rec_valid = 0
        res = state.get("result")
        if isinstance(res, dict):
            s5 = res.get("5_extracted_and_normalized_output", {})
            rec_extracted = int(
                s5.get("records_extracted") or s5.get("total_raw_observations") or 0
            )
            rec_valid = int(
                s5.get("records_valid")
                or (
                    s5.get("valid_crop_production_records", 0)
                    + s5.get("valid_trade_export_records", 0)
                )
                or 0
            )

        # Only reference document_id in extraction_runs if that document_id exists in `documents`
        doc_id_val = state.get("document_id") or None
        if doc_id_val and self.db["documents"].find_one({"document_id": doc_id_val}) is None:
            doc_id_val = None

        # Only reference a known `source_id` in SQLite FK if registered in `sources`
        sid_val = state.get("source_id", "unknown")
        if self.db["sources"].find_one({"source_id": sid_val}) is None:
            # Ensure ad-hoc / unseen sources have a source metadata record so SQLite FK integrity holds
            self.db["sources"].replace_one(
                {"source_id": sid_val},
                {
                    "source_id": sid_val,
                    "name": f"Unseen / Ad-hoc Input ({sid_val})",
                    "url": state.get("url", ""),
                    "source_type": state.get("modality", "unknown"),
                    "modality": state.get("modality", "unknown"),
                    "category": state.get("domain", "unknown"),
                    "assigned_agent": state.get("route", "supervisor_agent"),
                    "language": "en",
                    "license": "Ad-hoc Evaluation Input",
                    "period_covered": "2024-25",
                    "collection_date": ended_at[:10],
                    "implementation_status": "ad_hoc",
                },
                upsert=True,
            )

        model_used_str = (
            "langgraph_supervisor+qwen2.5:3b"
            if self.use_llm
            else "langgraph_supervisor+rule_classifier"
        )
        run_record = ExtractionRunRecord(
            run_id=state.get("run_id", f"supervisor_run_{uuid.uuid4().hex[:8]}"),
            source_id=sid_val,
            document_id=doc_id_val,
            extracted_by=self.agent_name,
            agent_version=self.agent_version,
            model_used=model_used_str,
            tool_chain=[t["tool"] for t in trajectory],
            started_at=state.get("started_at", ended_at),
            ended_at=ended_at,
            status=run_status,  # type: ignore[arg-type]
            inputs_attempted=1,
            inputs_completed_automatically=1 if run_status in ("completed", "partial") else 0,
            records_extracted=rec_extracted,
            records_valid=rec_valid,
            retries=max(0, state.get("retry_count", 1) - 1),
            errors=state.get("errors") or [],
            manual_interventions=(
                [
                    {
                        "source_id": state.get("source_id"),
                        "document_id": state.get("document_id"),
                        "reason": "escalated_to_fallback",
                    }
                ]
                if run_status == "manual_required"
                else []
            ),
        )
        upsert_records("extraction_runs", [run_record.model_dump()], persist=True)

        # Persist structured LangSmith-compatible trace tree locally (Fix #24)
        self._append_local_langsmith_trace(state, run_record.model_dump())
        return state

    def _append_local_langsmith_trace(
        self, state: AgentState, run_dump: dict[str, Any]
    ) -> None:
        try:
            trace_dir = PROJECT_ROOT / "logs" / "langsmith_traces"
            trace_dir.mkdir(parents=True, exist_ok=True)
            trace_file = trace_dir / "supervisor_traces.jsonl"
            ls_cloud_active = bool(
                _LANGSMITH_INSTALLED
                and os.environ.get("LANGCHAIN_TRACING_V2", "").lower() == "true"
                and os.environ.get("LANGCHAIN_API_KEY")
            )
            entry = {
                "trace_id": hashlib.md5(
                    f"{run_dump.get('run_id')}_{run_dump.get('started_at')}".encode("utf-8")
                ).hexdigest(),
                "run_id": run_dump.get("run_id"),
                "name": "SupervisorAgent.LangGraph",
                "run_type": "chain",
                "langsmith_sdk_installed": _LANGSMITH_INSTALLED,
                "langsmith_cloud_active": ls_cloud_active,
                "project_name": os.environ.get("LANGCHAIN_PROJECT", "hp-agriagent-phase2"),
                "inputs": {
                    "source_id": state.get("source_id"),
                    "document_id": state.get("document_id"),
                    "url": state.get("url"),
                    "local_path": state.get("local_path"),
                    "fault_inject": state.get("fault_inject"),
                },
                "outputs": {
                    "route": state.get("route"),
                    "modality": state.get("modality"),
                    "domain": state.get("domain"),
                    "status": state.get("status"),
                    "persisted_run_status": run_dump.get("status"),
                    "records_extracted": run_dump.get("records_extracted"),
                    "records_valid": run_dump.get("records_valid"),
                    "retries": run_dump.get("retries"),
                },
                "child_runs": state.get("trajectory") or [],
                "errors": state.get("errors") or [],
                "started_at": state.get("started_at"),
                "ended_at": state.get("ended_at"),
            }
            with trace_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as exc:
            logger.debug("Failed to write local LangSmith trace JSONL: %s", exc)

    def _download_remote_url(self, url: str, timeout: int = 12) -> str:
        """Download an unseen `http(s)://` URL honestly to `logs/http_cache/` (never substitutes corpus files)."""
        cache_dir = PROJECT_ROOT / "logs" / "http_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (compatible; HP-AgriAgent/2.2; "
                "+https://github.com/team21/CS-F407-Project)"
            )
        }
        try:
            resp = requests.get(url, timeout=timeout, headers=headers)
            resp.raise_for_status()
        except Exception as exc:
            raise ConnectionError(f"HTTP download failed for unseen URL {url!r}: {exc}") from exc

        ct = resp.headers.get("Content-Type", "").lower()
        url_path = url.split("?", 1)[0]
        ext = pathlib.Path(url_path).suffix.lower()
        if ext not in {".pdf", ".html", ".htm", ".xlsx", ".xls", ".csv"}:
            if "pdf" in ct:
                ext = ".pdf"
            elif "spreadsheet" in ct or "excel" in ct:
                ext = ".xlsx"
            elif "csv" in ct:
                ext = ".csv"
            else:
                ext = ".html"

        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
        stem = re.sub(r"[^a-zA-Z0-9_-]", "_", pathlib.Path(url_path).stem)[:32] or "remote_doc"
        out_file = cache_dir / f"{stem}_{digest}{ext}"
        out_file.write_bytes(resp.content)
        return str(out_file)

    def _resolve_input_file_honestly(
        self,
        source_id: str,
        document_id: str,
        url: str,
        local_path: Optional[str] = None,
    ) -> str:
        """Resolve local file path or fetch remote URL honestly without corpus substitution (Fix #2)."""
        if local_path:
            p = pathlib.Path(local_path)
            if not p.is_absolute():
                cand = PROJECT_ROOT / p
                if cand.exists():
                    p = cand
            if not p.exists() or not p.is_file():
                raise FileNotFoundError(f"Local input file does not exist: {local_path!r}")
            return str(p.resolve())

        manifest_local = self._resolve_local_path(source_id, document_id)
        if manifest_local is not None:
            return manifest_local

        if url and not url.startswith(("http://", "https://")):
            p_url = pathlib.Path(url)
            if not p_url.is_absolute():
                cand = PROJECT_ROOT / p_url
                if cand.exists():
                    p_url = cand
            if p_url.exists() and p_url.is_file():
                return str(p_url.resolve())
            raise FileNotFoundError(f"Unseen local input path does not exist: {url!r}")

        if url.startswith(("http://", "https://")):
            return self._download_remote_url(url)

        raise FileNotFoundError(
            f"Cannot resolve input file for source_id={source_id!r}, document_id={document_id!r}, url={url!r}."
        )

    def _call_agent_a(
        self,
        source_id: str,
        document_id: str,
        url: str,
        local_path: Optional[str] = None,
    ) -> dict[str, Any]:
        from agents.stats_tables.agent import StatisticalTablesAgent

        agent = StatisticalTablesAgent()
        resolved_path = self._resolve_input_file_honestly(
            source_id=source_id,
            document_id=document_id,
            url=url,
            local_path=local_path,
        )
        return agent.process_document(
            document_id=document_id or f"doc_{pathlib.Path(resolved_path).stem}",
            source_id=source_id,
            url=url or resolved_path,
            local_path=resolved_path,
        )

    def _call_agent_b(
        self,
        source_id: str,
        document_id: str = "",
        url: str = "",
        local_path: Optional[str] = None,
    ) -> dict[str, Any]:
        from agents.advisory_registry.agent import AdvisoryRegistryAgent, _BHAVYA_DOCUMENTS

        agent = AdvisoryRegistryAgent(use_llm=self.use_llm, use_adapter=self.use_adapter)

        # 1. Exact manifest document_id match (e.g., `doc_imd_shimla` vs `doc_imd_shimla_hi`)
        if document_id and not local_path:
            known_doc = next((d for d in _BHAVYA_DOCUMENTS if d["document_id"] == document_id), None)
            if known_doc is not None:
                return agent.process_document(
                    document_id=document_id,
                    source_id=known_doc["source_id"],
                    url=url or known_doc["url"],
                    local_path=known_doc["local_path"],
                )

        # 2. Known Agent B source_id without explicit local_path
        known_sids = {s["source_id"] for s in _BHAVYA_DOCUMENTS}
        if source_id in known_sids and not local_path and not document_id:
            return agent.process_source(source_id)

        # 3. Unseen file or remote URL — resolve honestly (zero silent corpus substitution!)
        resolved_path = self._resolve_input_file_honestly(
            source_id=source_id,
            document_id=document_id,
            url=url,
            local_path=local_path,
        )
        return agent.process_file(
            resolved_path,
            source_id=source_id,
            url=url or resolved_path,
            document_id=document_id or None,
        )

    # ------------------------------------------------------------------
    # Public entry points
    # ------------------------------------------------------------------

    @_ls_traceable(name="SupervisorAgent.route_source", run_type="chain")
    def route_source(
        self,
        source_id: str,
        *,
        document_id: Optional[str] = None,
        url: Optional[str] = None,
        fault_inject: Optional[str] = None,
    ) -> dict[str, Any]:
        manifest_row = self._get_manifest_row(source_id, document_id=document_id)
        resolved_sid = manifest_row["source_id"] if manifest_row else source_id
        resolved_doc_id = document_id or (manifest_row.get("document_id", "") if manifest_row else "")
        run_tag = resolved_doc_id or resolved_sid
        suffix = f"_{fault_inject}" if fault_inject else ""
        run_id = f"supervisor_run_{run_tag}{suffix}"
        initial_state: AgentState = {
            "run_id": run_id,
            "source_id": resolved_sid,
            "document_id": resolved_doc_id,
            "url": url or (manifest_row.get("url", "") if manifest_row else ""),
            "local_path": None,
            "modality": "",
            "domain": "",
            "route": "",
            "status": "pending",
            "retry_count": 0,
            "errors": [],
            "trajectory": [],
            "fault_inject": fault_inject,
            "result": None,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "ended_at": None,
        }
        return self._execute(initial_state)

    @_ls_traceable(name="SupervisorAgent.route_unseen", run_type="chain")
    def route_unseen(
        self,
        url: str,
        *,
        document_id: str = "",
        source_name_hint: str = "",
        language: str = "en",
        local_path: Optional[str] = None,
        fault_inject: Optional[str] = None,
    ) -> dict[str, Any]:
        if not document_id:
            p = pathlib.Path(local_path or url.split("?", 1)[0])
            stem = re.sub(r"[^a-zA-Z0-9_]", "_", p.stem)[:24] if p.stem else uuid.uuid4().hex[:8]
            document_id = f"doc_unseen_{stem}"
        source_id = source_name_hint or f"unseen_{document_id}"
        run_id = f"supervisor_run_{source_id}_{uuid.uuid4().hex[:6]}"
        initial_state: AgentState = {
            "run_id": run_id,
            "source_id": source_id,
            "document_id": document_id,
            "url": url,
            "local_path": local_path,
            "modality": "",
            "domain": "",
            "route": "",
            "status": "pending",
            "retry_count": 0,
            "errors": [],
            "trajectory": [],
            "fault_inject": fault_inject,
            "result": None,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "ended_at": None,
        }
        return self._execute(initial_state)

    @_ls_traceable(name="SupervisorAgent.route_file", run_type="chain")
    def route_file(
        self,
        file_path: pathlib.Path | str,
        *,
        fault_inject: Optional[str] = None,
    ) -> dict[str, Any]:
        """Route a local file path (used by `python run.py --input <file>`)."""
        p = pathlib.Path(file_path)
        if not p.is_absolute() and (PROJECT_ROOT / p).exists():
            p = PROJECT_ROOT / p
        p_resolved = p.resolve()

        # Check if this file matches a known manifest row
        for row in self._load_manifest():
            rel = row.get("local_copy_path", "")
            if rel and (DATA_DIR.parent / rel).resolve() == p_resolved:
                return self.route_source(
                    row["source_id"],
                    document_id=row["document_id"],
                    url=row["url"],
                    fault_inject=fault_inject,
                )
        return self.route_unseen(
            url=str(p_resolved),
            document_id=f"doc_{p.stem}",
            source_name_hint=f"surprise_{p.stem}",
            local_path=str(p_resolved),
            fault_inject=fault_inject,
        )

    def run_manifest(
        self,
        filter_status: Optional[str] = None,
        *,
        exclude_pending: bool = False,
    ) -> list[dict[str, Any]]:
        """Route every matching document row in `data/manifest.csv` individually."""
        manifest_rows = self._load_manifest()
        results: list[dict[str, Any]] = []

        for row in manifest_rows:
            st_val = row.get("implementation_status", "")
            if exclude_pending and st_val == "pending":
                continue
            if filter_status and st_val != filter_status:
                continue
            sid = row["source_id"]
            doc_id = row.get("document_id", "")
            try:
                result = self.route_source(sid, document_id=doc_id, url=row.get("url", ""))
                results.append(result)
            except Exception as exc:
                logger.error("[Supervisor] Failed to route %s (%s): %s", sid, doc_id, exc)
                results.append(
                    {
                        "source_id": sid,
                        "document_id": doc_id,
                        "status": "failed",
                        "error": str(exc),
                    }
                )

        return results

    def _execute(self, state: AgentState) -> dict[str, Any]:
        if self._graph is not None:
            final_state = self._graph.invoke(state)
            return dict(final_state)
        return self._sequential_execute(state)

    def _sequential_execute(self, state: AgentState) -> dict[str, Any]:
        state = self._classify_node(state)
        while True:
            state = self._dispatch_node(state)
            decision = self._should_retry(state)
            if decision == "retry":
                continue
            elif decision == "escalate":
                state = self._fallback_node(state)
            break
        state = self._persist_node(state)
        return dict(state)

    def _load_manifest(self) -> list[dict[str, str]]:
        manifest_path = DATA_DIR / "manifest.csv"
        rows: list[dict[str, str]] = []
        if manifest_path.exists():
            with manifest_path.open("r", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
        return rows

    def _lookup_manifest(
        self, source_id: str, document_id: Optional[str] = None
    ) -> Optional[str]:
        rows = self._load_manifest()
        # Pass 1: exact document_id match across entire manifest
        if document_id:
            for row in rows:
                if row.get("document_id") == document_id:
                    return row.get("assigned_agent", "")
        # Also allow caller to pass a `document_id` directly as the first positional identifier
        for row in rows:
            if row.get("document_id") == source_id:
                return row.get("assigned_agent", "")
        # Pass 2: source_id match
        for row in rows:
            if row["source_id"] == source_id:
                return row.get("assigned_agent", "")
        return None

    def _get_manifest_row(
        self, source_id: str, document_id: Optional[str] = None
    ) -> Optional[dict[str, str]]:
        """Two-pass manifest lookup (Fix #1):
        Pass 1 searches the entire manifest for an exact `document_id` match FIRST.
        Pass 2 falls back to `source_id` only if `document_id` was not specified.
        """
        rows = self._load_manifest()
        if document_id:
            for row in rows:
                if row.get("document_id") == document_id:
                    return row
            return None
        for row in rows:
            if row.get("document_id") == source_id:
                return row
        for row in rows:
            if row["source_id"] == source_id:
                return row
        return None

    def _resolve_local_path(
        self, source_id: str, document_id: str
    ) -> Optional[str]:
        row = self._get_manifest_row(source_id, document_id=document_id or None)
        if row and row.get("local_copy_path"):
            path = DATA_DIR.parent / row["local_copy_path"]
            if path.exists():
                return str(path.resolve())
        return None
