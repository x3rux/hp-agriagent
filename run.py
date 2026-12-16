#!/usr/bin/env python3
"""Unified Entry Point & CLI for HP AgriAgent.

Supports:
1. Full End-to-End Pipeline & Demo Showcase (All 37 Corpus Files across 10 Implemented Sources):
     python run.py
     python run.py --all --clean-rebuild
     python run.py --all --use-adapter
2. Unseen Document Inputs (single file, multiple files, directory, URL, source_id, or document_id):
     python run.py --input <file_or_directory_or_url>
3. Live Fault Injection Demo (Section 4 Orchestration):
     python run.py --input data/corpus/eudyan/area-2024-25.pdf --fault-inject timeout
     python run.py --input eudyan_apple_spray --fault-inject malformed_output
     python run.py --input eudyan_apple_spray --fault-inject permanent_failure
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import json
import pathlib
import sys
import time
from datetime import datetime, timezone
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

PROJECT_ROOT = pathlib.Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agents.supervisor import SupervisorAgent
from config import get_db, persist_snapshots
from db.export_sql_dump import export_all
from tools.mongodb.core import (
    init_knowledge_base,
    purge_non_manifest_records,
    reset_extraction_collections,
    trace_record_provenance,
)
from tools.translator.core import translate_hindi_to_english

SUPPORTED_EXTENSIONS = {".pdf", ".xlsx", ".xls", ".csv", ".html", ".htm"}


def _collect_inputs(raw_inputs: list[str]) -> list[str]:
    items: list[str] = []
    for raw in raw_inputs:
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            p = pathlib.Path(part)
            if not p.exists() and not part.startswith(("http://", "https://")) and (PROJECT_ROOT / part).exists():
                p = PROJECT_ROOT / part
            if p.exists() and p.is_dir():
                for child in sorted(p.rglob("*")):
                    if child.is_file() and child.suffix.lower() in SUPPORTED_EXTENSIONS:
                        items.append(str(child))
            elif p.exists() and p.is_file():
                items.append(str(p))
            else:
                items.append(part)
    return items


def _print_trace_summary(idx: int, item: str, state: dict[str, Any]) -> None:
    print(f"\n--- [Input #{idx}] `{item}` ---")
    print(f"  Run ID          : {state.get('run_id')}")
    print(
        f"  Classified Route: modality={state.get('modality')} | "
        f"domain={state.get('domain')} -> `{state.get('route')}`"
    )
    print(f"  Final Status    : {state.get('status')} (attempts={state.get('retry_count', 1)})")
    if state.get("fault_inject"):
        print(f"  Fault Injected  : `{state.get('fault_inject')}`")
    if state.get("errors"):
        print(f"  Errors / Events : {state.get('errors')}")
    traj = state.get("trajectory") or []
    if traj:
        steps_str = " -> ".join(f"{t['node']}({t['tool']})" for t in traj)
        print(f"  LangGraph Trace : {steps_str}")

    child = state.get("result") or {}
    if isinstance(child, dict):
        s5 = child.get("5_extracted_and_normalized_output", {})
        if s5:
            print(f"  Extracted Output: {json.dumps(s5, ensure_ascii=False)}")


def _write_automation_log() -> None:
    """Export per-document specialist automation log to `logs/automation_log.csv`."""
    db = get_db()
    runs = list(
        db["extraction_runs"].find(
            {"extracted_by": {"$in": ["stats_tables_agent", "advisory_registry_agent"]}},
            {"_id": 0},
        )
    )
    runs.sort(key=lambda r: (str(r.get("source_id", "")), str(r.get("document_id", ""))))
    log_path = PROJECT_ROOT / "logs" / "automation_log.csv"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "run_id",
        "source_id",
        "document_id",
        "extracted_by",
        "model_used",
        "status",
        "inputs_attempted",
        "inputs_completed_automatically",
        "records_extracted",
        "records_valid",
        "records_rejected",
        "retries",
    ]
    with log_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for r in runs:
            writer.writerow({k: r.get(k, "") for k in fieldnames})


def _run_full_demo_showcase(
    supervisor: SupervisorAgent,
    *,
    use_llm: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Route all 37 local corpus documents in `data/manifest.csv` through Supervisor -> Specialist -> Normalizer."""
    manifest_runs = supervisor.run_manifest(exclude_pending=True)
    agent_a_runs = [r for r in manifest_runs if r.get("route") == "stats_tables_agent"]
    agent_b_runs = [r for r in manifest_runs if r.get("route") == "advisory_registry_agent"]
    auto_ok = sum(1 for r in manifest_runs if r.get("status") in ("completed", "partial"))
    manual_req = sum(1 for r in manifest_runs if r.get("status") in ("escalated", "manual_required"))

    sample_hindi = (
        "सेब की फसल में स्कैब रोग का प्रकोप है। कॉपर ऑक्सीक्लोराइड 3 ग्राम प्रति लीटर पानी में मिलाकर छिड़काव करें।"
    )
    tr_sample = dataclasses.asdict(translate_hindi_to_english(sample_hindi, use_llm=use_llm))

    db = get_db()
    apple_2024 = list(
        db["crop_production"].find(
            {
                "crop_id": "CROP_APPLE",
                "time.year": "2024-25",
                "source_id": "eudyan_hp_stats",
                "metric_scope": "combined",
            },
            {"_id": 0},
        )
    )
    apple_districts = [r for r in apple_2024 if r["district_id"] != "HP_STATE"]
    apple_districts.sort(key=lambda r: r.get("production_mt") or 0.0, reverse=True)

    hindi_rows = list(
        db["crop_production"].find({"document_id": "doc_hpagri_prod_hi"}, {"_id": 0})
    )
    provenance_sample = (
        trace_record_provenance(
            crop_id="CROP_APPLE",
            district_id="HP_SHIMLA",
            year="2024-25",
            source_id="eudyan_hp_stats",
        )
        or {}
    )

    print(
        f"\n[1] Supervisor Orchestrated {len(manifest_runs)} Manifest Documents: "
        f"{len(agent_a_runs)} via Agent A (`stats_tables_agent`), "
        f"{len(agent_b_runs)} via Agent B (`advisory_registry_agent`)"
    )
    print(
        f"    - Automated End-to-End : {auto_ok}/{len(manifest_runs)} ({auto_ok / max(1, len(manifest_runs)):.1%}) "
        f"| Portal Shells Flagged `manual_required`: {manual_req}"
    )

    print("\n[2] Top 5 Apple Producing Districts in HP (2024-25, eUdyan PDFs merged w/ dual provenance by Agent E):")
    for r in apple_districts[:5]:
        print(
            f"    - {r['district_name']:<14} (LGD={r.get('district_lgd_code')}): "
            f"Area={r['area_ha']:>7.1f} ha | Prod={r['production_mt']:>8.1f} MT | Yield={r['yield_mt_per_ha']:>5.2f} MT/ha"
        )

    print("\n[3] Hindi Devanagari Unit-Scaling & Seasonal Decomposition (`agriculture.hp.gov.in/production`):")
    for r in hindi_rows[:4]:
        print(
            f"    - {r['crop_name']:<8} ({r['time']['year']}, {r['time']['season']}): "
            f"raw={r['raw_value']!r} ({r['raw_unit']}) -> area_ha={r['area_ha']}, prod_mt={r['production_mt']}"
        )

    print("\n[4] Hindi Advisory Translation & Dynamic Scanned Hindi PDF GPU OCR:")
    print(f"    - Input (HI)       : {sample_hindi}")
    print(f"    - Output (EN)      : {tr_sample.get('translated_text_en')} (method={tr_sample.get('method_used')})")
    aar_doc = db["documents"].find_one({"document_id": "doc_hpagri_aar_2024_25"}, {"_id": 0})
    aar_rows = list(
        db["crop_production"].find({"document_id": "doc_hpagri_aar_2024_25"}, {"_id": 0})
    )
    if aar_doc:
        raw_excerpt = (aar_doc.get("raw_text") or "").replace("\n", " ")[:220]
        print("    - Scanned PDF OCR  : `AAR-2024-25.pdf` (dynamic ruling-line page discovery + GPU EasyOCR `['hi','en']`)")
        print(f"    - OCR Excerpt      : {raw_excerpt}...")
        if aar_rows:
            print(
                f"    - DB Rows Extracted: {len(aar_rows)} crop-year records "
                f"(e.g. {aar_rows[0]['crop_name']} {aar_rows[0]['time']['year']}: "
                f"Area={aar_rows[0]['area_ha']} ha, Prod={aar_rows[0]['production_mt']} MT)"
            )

    if provenance_sample and provenance_sample.get("fact_record"):
        rec = provenance_sample["fact_record"]
        doc = provenance_sample.get("raw_document") or {}
        print("\n[5] Provenance Traceback (Shimla Apple 2024-25 -> PDF Page, Row & Dual SHA-256):")
        print(f"    - record_hash          : {rec['record_hash'][:24]}...")
        print(f"    - document_id          : {rec.get('document_id')} | secondary_document_id: {rec.get('secondary_document_id')}")
        print(f"    - source_location      : {rec['source_location']}")
        if doc:
            print(f"    - primary_doc_sha256   : {doc.get('sha256', '')[:24]}... ({doc.get('local_copy_path', '')})")

    showcase = {
        "manifest_documents_routed": len(manifest_runs),
        "agent_a_documents_processed": len(agent_a_runs),
        "agent_b_documents_processed": len(agent_b_runs),
        "automated_documents": auto_ok,
        "manual_required_documents": manual_req,
        "top_apple_districts_2024_25": apple_districts[:6],
        "hindi_scaling_audit": hindi_rows[:4],
        "translator_sample": tr_sample,
        "sample_provenance_trace": provenance_sample,
    }
    return showcase, manifest_runs


def main() -> None:
    parser = argparse.ArgumentParser(
        description="HP AgriAgent — Unified Multi-Agent Pipeline CLI"
    )
    parser.add_argument(
        "--input",
        "-i",
        nargs="+",
        default=[],
        help="File path(s), directory of surprise files, URL(s), known source_id(s), or document_id(s).",
    )
    parser.add_argument(
        "--fault-inject",
        choices=["timeout", "malformed_output", "missing_field", "permanent_failure"],
        default=None,
        help="Inject a simulated fault on Attempt 1 to demonstrate Supervisor retry/fallback recovery.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Run all 37 implemented manifest documents across the full pipeline and output demo summary.",
    )
    parser.add_argument(
        "--clean-rebuild",
        action="store_true",
        help="Wipe previous extracted collections/traces before rebuilding from the corpus manifest.",
    )
    parser.add_argument(
        "--use-llm",
        action="store_true",
        help="Enable local Ollama LLM (`qwen2.5:3b`) for classification, translation, and extraction.",
    )
    parser.add_argument(
        "--use-adapter",
        action="store_true",
        help="Enable fine-tuned PEFT LoRA adapter (`models/hp_agri_lora_adapter`) in Agent B.",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=str,
        default="data/demo_output.json",
        help="Path to write JSON execution trace (default: data/demo_output.json).",
    )
    args = parser.parse_args()

    t0 = time.perf_counter()
    print("=" * 80)
    print("HP AgriAgent — Unified Multi-Agent Pipeline (`run.py`)")
    print("=" * 80)

    if args.clean_rebuild:
        print("[Clean Rebuild] Resetting extracted fact/run collections and rebuilding reference tables...")
        reset_extraction_collections(persist=False)
        trace_jsonl = PROJECT_ROOT / "logs" / "langsmith_traces" / "supervisor_traces.jsonl"
        if trace_jsonl.exists():
            trace_jsonl.unlink()

    init_knowledge_base()
    supervisor = SupervisorAgent(use_llm=args.use_llm, use_adapter=args.use_adapter)
    results: list[dict[str, Any]] = []
    showcase: dict[str, Any] = {}

    if args.all or not args.input:
        if not args.clean_rebuild:
            purge_non_manifest_records(persist=False)
        print(
            f"[Mode] Running full end-to-end pipeline across all 37 implemented corpus documents "
            f"(use_llm={args.use_llm}, use_adapter={args.use_adapter})..."
        )
        showcase, results = _run_full_demo_showcase(supervisor, use_llm=args.use_llm)
    else:
        targets = _collect_inputs(args.input)
        print(
            f"[Mode] Processing {len(targets)} input item(s) | "
            f"fault_inject={args.fault_inject!r} | use_llm={args.use_llm} | use_adapter={args.use_adapter}"
        )
        for idx, target in enumerate(targets, 1):
            p = pathlib.Path(target)
            if not p.exists() and not target.startswith(("http://", "https://")) and (PROJECT_ROOT / target).exists():
                p = PROJECT_ROOT / target

            if p.exists() and p.is_file():
                st = supervisor.route_file(p, fault_inject=args.fault_inject)
            else:
                mrow = supervisor._get_manifest_row(target, document_id=target)
                if mrow is not None:
                    st = supervisor.route_source(
                        mrow["source_id"],
                        document_id=mrow["document_id"],
                        url=mrow.get("url", ""),
                        fault_inject=args.fault_inject,
                    )
                elif supervisor._lookup_manifest(target):
                    st = supervisor.route_source(target, fault_inject=args.fault_inject)
                else:
                    st = supervisor.route_unseen(
                        url=target,
                        source_name_hint=p.stem or target,
                        fault_inject=args.fault_inject,
                    )
            _print_trace_summary(idx, target, st)
            results.append(st)

    # Persist MongoDB snapshots, automation log & SQLite/NoSQL dumps in db/dump/
    _write_automation_log()
    db = get_db()
    snap_counts = persist_snapshots(db)
    sql_counts = export_all()

    elapsed = round(time.perf_counter() - t0, 3)
    out_path = PROJECT_ROOT / args.output
    out_path.parent.mkdir(parents=True, exist_ok=True)
    summary_runs = [
        {
            "run_id": r.get("run_id"),
            "source_id": r.get("source_id"),
            "document_id": r.get("document_id"),
            "route": r.get("route"),
            "modality": r.get("modality"),
            "domain": r.get("domain"),
            "status": r.get("status"),
            "retry_count": r.get("retry_count"),
            "errors": r.get("errors"),
            "trajectory": r.get("trajectory"),
        }
        for r in results
    ]
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": elapsed,
        "mode": "full_pipeline" if (args.all or not args.input) else "targeted_input",
        "inputs_processed": len(results),
        "fault_inject": args.fault_inject,
        "use_llm": args.use_llm,
        "use_adapter": args.use_adapter,
        "collection_counts": sql_counts,
        "showcase": showcase,
        "runs": summary_runs,
    }
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    last_log = PROJECT_ROOT / "logs" / "last_run_output.json"
    last_log.parent.mkdir(parents=True, exist_ok=True)
    last_log.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n" + "=" * 80)
    print(f"Pipeline Completed in {elapsed:.2f}s | Output saved to: {args.output}")
    print("Database Collection Counts (MongoDB Snapshots & `db/dump/`):")
    for k in [
        "crop_production",
        "trade_exports",
        "advisories",
        "variety_registry",
        "seed_catalogue",
        "weather",
        "documents",
        "extraction_runs",
    ]:
        print(f"  - {k:20s}: {sql_counts.get(k, snap_counts.get(k, 0)):5d} records")
    print("=" * 80)


if __name__ == "__main__":
    main()
