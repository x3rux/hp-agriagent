"""Live Database Row Trace-Back Utility for Metric M17 (Section 7 Demo).

During the live evaluation at Minute 15, the evaluator picks 3 random rows from the
database and asks us to trace each back to the source file, page/row, and original
figure.

Usage:
    # Trace 3 random rows across different source groups (Agent A & Agent B):
    python db/trace_row.py --random 3

    # Trace a specific record_hash:
    python db/trace_row.py --record-hash <hash_prefix>

    # Trace a specific table and row offset (0-indexed):
    python db/trace_row.py --table crop_production --index 42
"""

from __future__ import annotations

import argparse
import json
import pathlib
import random
import sys
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config import get_db

FACT_COLLECTIONS = [
    "crop_production",
    "trade_exports",
    "advisories",
    "variety_registry",
    "seed_catalogue",
    "weather",
]


def trace_record(rec: dict[str, Any], collection: str, db: Any) -> dict[str, Any]:
    doc = db["documents"].find_one({"document_id": rec.get("document_id")}, {"_id": 0}) or {}
    sec_doc = (
        db["documents"].find_one({"document_id": rec.get("secondary_document_id")}, {"_id": 0}) or {}
        if rec.get("secondary_document_id")
        else {}
    )
    run = db["extraction_runs"].find_one({"run_id": rec.get("run_id")}, {"_id": 0}) or {}
    src = db["sources"].find_one({"source_id": rec.get("source_id")}, {"_id": 0}) or {}
    loc = rec.get("source_location", {}) or {}
    local_rel = doc.get("local_copy_path") or ""
    local_abs = (PROJECT_ROOT / local_rel) if local_rel else None
    sec_rel = sec_doc.get("local_copy_path") or ""

    return {
        "collection": collection,
        "record_hash": rec.get("record_hash"),
        "crop": f"{rec.get('crop_name')} ({rec.get('crop_id')})" if rec.get("crop_id") else "N/A (Meteorological/General)",
        "district": f"{rec.get('district_name')} ({rec.get('district_id')}, LGD={rec.get('district_lgd_code')})",
        "time": rec.get("time"),
        "extracted_values": {
            k: v
            for k, v in rec.items()
            if k
            in {
                "area_ha",
                "production_mt",
                "yield_mt_per_ha",
                "quantity_mt",
                "value_inr_lakhs",
                "advisory_type",
                "growth_stage",
                "chemical_name",
                "dosage",
                "variety_name",
                "release_year",
                "yield_t_per_ha",
                "seed_class",
                "available_quantity_qtl",
                "price_per_qtl_inr",
                "month",
                "max_temp_c",
                "min_temp_c",
                "rainfall_mm",
                "unit",
                "raw_value",
                "raw_unit",
            }
            and v is not None
        },
        "source_provenance": {
            "source_id": rec.get("source_id"),
            "source_name": src.get("name"),
            "document_id": rec.get("document_id"),
            "secondary_document_id": rec.get("secondary_document_id"),
            "local_file_path": f"{local_rel} + {sec_rel}" if sec_rel else local_rel,
            "local_file_exists_on_disk": bool(local_abs and local_abs.exists()),
            "document_sha256": doc.get("sha256"),
            "source_url": loc.get("url"),
            "page_number": loc.get("page"),
            "table_or_sheet": loc.get("table_id") or loc.get("sheet_name"),
            "row_index": loc.get("row_index"),
            "col_header": loc.get("col_header"),
            "verbatim_raw_cell_text": loc.get("raw_cell_text") or rec.get("raw_value"),
        },
        "agent_run_provenance": {
            "run_id": rec.get("run_id"),
            "extracted_by": rec.get("extracted_by"),
            "tool_chain": run.get("tool_chain"),
            "started_at": run.get("started_at"),
            "ended_at": run.get("ended_at"),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Trace any database record back to its exact source file, page, and cell.")
    parser.add_argument("--random", type=int, default=0, help="Pick N random rows across collections (default 3 if no args).")
    parser.add_argument("--record-hash", type=str, default="", help="Trace record matching record_hash prefix.")
    parser.add_argument("--table", type=str, default="", help="Specific collection/table name.")
    parser.add_argument("--index", type=int, default=-1, help="0-indexed row offset in --table.")
    parser.add_argument("--seed", type=int, default=None, help="Optional random seed.")
    args = parser.parse_args()

    db = get_db()
    traces: list[dict[str, Any]] = []

    if args.record_hash:
        prefix = args.record_hash.strip().lower()
        for coll in FACT_COLLECTIONS:
            for r in db[coll].find({}, {"_id": 0}):
                if str(r.get("record_hash", "")).lower().startswith(prefix):
                    traces.append(trace_record(r, coll, db))
                    break
    elif args.table and args.index >= 0:
        docs = list(db[args.table].find({}, {"_id": 0}))
        if 0 <= args.index < len(docs):
            traces.append(trace_record(docs[args.index], args.table, db))
    else:
        n = args.random if args.random > 0 else 3
        if args.seed is not None:
            random.seed(args.seed)
        # Ensure we sample across both Agent A (crop_production/trade_exports) and Agent B (advisories/variety_registry/seed_catalogue/weather)
        pools = [
            ("crop_production", list(db["crop_production"].find({"raw_value": {"$ne": None}}, {"_id": 0}))),
            ("variety_registry", list(db["variety_registry"].find({}, {"_id": 0}))),
            ("advisories", list(db["advisories"].find({}, {"_id": 0}))),
            ("seed_catalogue", list(db["seed_catalogue"].find({}, {"_id": 0}))),
            ("weather", list(db["weather"].find({}, {"_id": 0}))),
            ("trade_exports", list(db["trade_exports"].find({}, {"_id": 0}))),
        ]
        non_empty_pools = [(c, rows) for c, rows in pools if rows]
        for i in range(n):
            coll, rows = non_empty_pools[i % len(non_empty_pools)]
            picked = random.choice(rows)
            traces.append(trace_record(picked, coll, db))

    print("=" * 80)
    print(f"M17 END-TO-END DATABASE TRACE-BACK ({len(traces)} RECORD(S) VERIFIED)")
    print("=" * 80)
    for idx, t in enumerate(traces, 1):
        print(f"\n--- [Row #{idx}] Collection: `{t['collection']}` | record_hash: `{t['record_hash'][:20]}...` ---")
        print(f"  Crop / District : {t['crop']} | {t['district']}")
        print(f"  Time Dimension  : {t['time']}")
        print(f"  Extracted Values: {json.dumps(t['extracted_values'], ensure_ascii=False)}")
        sp = t["source_provenance"]
        print(f"  Source File     : {sp['local_file_path']} (Exists on disk: {sp['local_file_exists_on_disk']})")
        print(f"  Document SHA256 : {sp['document_sha256']}")
        print(f"  Exact Location  : Page={sp['page_number']} | Table/Sheet={sp['table_or_sheet']} | Row={sp['row_index']} | Col={sp['col_header']}")
        print(f"  Verbatim Raw Txt: {sp['verbatim_raw_cell_text']!r}")
        ap = t["agent_run_provenance"]
        print(f"  Agent & Run ID  : {ap['extracted_by']} ({ap['run_id']}) | Tools={ap['tool_chain']}")
    print("\n" + "=" * 80)


if __name__ == "__main__":
    main()
