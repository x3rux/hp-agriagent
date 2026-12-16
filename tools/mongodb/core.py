"""MongoDB helper core for seeding gazetteers, idempotent bulk upserts, and provenance traceback."""

from __future__ import annotations

import csv
from typing import Any, Optional

from pymongo import ReplaceOne

from config import DATA_DIR, MANAGED_COLLECTIONS, get_db, is_using_mongomock, persist_snapshots
from schema.gazetteer import CROPS, DISTRICTS, UNITS

FACT_COLLECTIONS = [
    "crop_production",
    "trade_exports",
    "advisories",
    "variety_registry",
    "seed_catalogue",
    "weather",
    "market_prices",
    "storage_facilities",
    "crop_insurance",
]


def init_knowledge_base() -> dict[str, int]:
    """Seed reference collections (`districts`, `crops`, `units`, `sources`) and unique indexes."""
    db = get_db()

    # 1. Unique indexes on ALL reference, provenance, telemetry, and 6 domain fact collections
    if not is_using_mongomock():
        db["districts"].create_index("district_id", unique=True)
        db["crops"].create_index("crop_id", unique=True)
        db["units"].create_index("unit_id", unique=True)
        db["sources"].create_index("source_id", unique=True)
        db["extraction_runs"].create_index("run_id", unique=True)
        db["documents"].create_index("document_id", unique=True)
        for fact_coll in FACT_COLLECTIONS:
            db[fact_coll].create_index("record_hash", unique=True)

    # 2. Seed districts, crops, units (remove stale crop entries if any)
    valid_crop_ids = {c["crop_id"] for c in CROPS}
    for d in DISTRICTS:
        db["districts"].replace_one({"district_id": d["district_id"]}, dict(d), upsert=True)
    for c in CROPS:
        db["crops"].replace_one({"crop_id": c["crop_id"]}, dict(c), upsert=True)
    db["crops"].delete_many({"crop_id": {"$nin": list(valid_crop_ids)}})
    for u in UNITS:
        db["units"].replace_one({"unit_id": u["unit_id"]}, dict(u), upsert=True)

    # 3. Seed 14 verified sources from manifest.csv
    manifest_path = DATA_DIR / "manifest.csv"
    seen_sources: dict[str, dict[str, Any]] = {}
    if manifest_path.exists():
        with manifest_path.open("r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                sid = row["source_id"]
                if sid not in seen_sources:
                    seen_sources[sid] = {
                        "source_id": sid,
                        "name": row["source_name"],
                        "url": row["url"],
                        "source_type": row["source_type"],
                        "modality": row["modality"],
                        "category": row["target_collection"],
                        "assigned_agent": row["assigned_agent"],
                        "language": row["language"],
                        "license": row["license"],
                        "period_covered": row["period_covered"],
                        "collection_date": row["collection_date"],
                        "implementation_status": row["implementation_status"],
                    }
    for sid, sdoc in seen_sources.items():
        db["sources"].replace_one({"source_id": sid}, sdoc, upsert=True)
    if seen_sources:
        db["sources"].delete_many({"source_id": {"$nin": list(seen_sources.keys())}})

    return {
        "districts": db["districts"].count_documents({}),
        "crops": db["crops"].count_documents({}),
        "units": db["units"].count_documents({}),
        "sources": db["sources"].count_documents({}),
    }


def _merge_provenance_strings(existing_val: Optional[str], new_val: Optional[str]) -> Optional[str]:
    if not existing_val:
        return new_val
    if not new_val or new_val == existing_val:
        return existing_val
    if new_val in existing_val:
        return existing_val
    if existing_val in new_val:
        return new_val
    return f"{existing_val} | {new_val}"


def upsert_records(
    collection_name: str, records: list[dict[str, Any]], persist: bool = False
) -> dict[str, int]:
    """Idempotently upsert validated records into `collection_name` via `ReplaceOne(..., upsert=True)`.

    - Uses `bulk_write([ReplaceOne({key_field: key}, doc, upsert=True), ...], ordered=False)`
      instead of destructive `delete_many({})`.
    - For `crop_production`, merges companion `area_ha` and `production_mt` rows sharing a
      deterministic `record_hash`, computes `yield_mt_per_ha`, and preserves dual-document
      provenance (`document_id`, `secondary_document_id`, `raw_value`, `raw_unit`, and
      `source_location.raw_cell_text`).
    """
    if not records:
        return {"inserted": 0, "updated": 0, "total_in_collection": get_db()[collection_name].count_documents({})}
    db = get_db()
    coll = db[collection_name]

    key_field = (
        "document_id"
        if collection_name == "documents"
        else ("run_id" if collection_name == "extraction_runs" else "record_hash")
    )

    batch_keys = list({r[key_field] for r in records if key_field in r})
    existing_map: dict[str, dict[str, Any]] = {
        d[key_field]: d
        for d in coll.find({key_field: {"$in": batch_keys}}, {"_id": 0})
        if key_field in d
    }

    inserted = 0
    updated = 0
    staged_map: dict[str, dict[str, Any]] = {}

    for rec in records:
        doc = dict(rec)
        doc.pop("_id", None)
        r_hash = doc[key_field]
        existing = staged_map.get(r_hash) or existing_map.get(r_hash)
        if existing is not None:
            if r_hash not in staged_map:
                updated += 1
            if collection_name == "crop_production":
                # Preserve companion document provenance when Area & Production merge
                ex_doc_id = existing.get("document_id")
                new_doc_id = doc.get("document_id")
                if ex_doc_id and new_doc_id and ex_doc_id != new_doc_id:
                    doc["document_id"] = ex_doc_id
                    doc["secondary_document_id"] = new_doc_id
                elif existing.get("secondary_document_id") and not doc.get("secondary_document_id"):
                    doc["secondary_document_id"] = existing.get("secondary_document_id")

                if doc.get("area_ha") is None and existing.get("area_ha") is not None:
                    doc["area_ha"] = existing["area_ha"]
                if doc.get("production_mt") is None and existing.get("production_mt") is not None:
                    doc["production_mt"] = existing["production_mt"]

                doc["raw_value"] = _merge_provenance_strings(existing.get("raw_value"), doc.get("raw_value"))
                doc["raw_unit"] = _merge_provenance_strings(existing.get("raw_unit"), doc.get("raw_unit"))

                ex_loc = dict(existing.get("source_location") or {})
                new_loc = dict(doc.get("source_location") or {})
                if ex_loc and new_loc:
                    new_loc["raw_cell_text"] = _merge_provenance_strings(
                        ex_loc.get("raw_cell_text"), new_loc.get("raw_cell_text")
                    )
                    new_loc["table_id"] = _merge_provenance_strings(
                        ex_loc.get("table_id"), new_loc.get("table_id")
                    )
                    doc["source_location"] = new_loc

                if doc.get("area_ha") is not None and doc.get("production_mt") is not None:
                    doc["metric_scope"] = "combined"
                    doc["unit"] = "ha & MT"
                    doc["missing_reason"] = None
                    if doc["area_ha"] > 0:
                        doc["yield_mt_per_ha"] = round(
                            doc["production_mt"] / doc["area_ha"], 4
                        )
                        doc["derived_yield"] = True
        else:
            inserted += 1
        staged_map[r_hash] = doc

    if staged_map:
        if not is_using_mongomock():
            ops = [
                ReplaceOne({key_field: r_hash}, doc, upsert=True)
                for r_hash, doc in staged_map.items()
            ]
            coll.bulk_write(ops, ordered=False)
        else:
            # mongomock's BulkOperationBuilder lacks pymongo>=4.11's `sort` kwarg on ReplaceOne;
            # replace only the matching keys in this batch (never wipes unrelated collection docs).
            coll.delete_many({key_field: {"$in": list(staged_map.keys())}})
            coll.insert_many(list(staged_map.values()))

    total = coll.count_documents({})
    if persist:
        persist_snapshots(db, collections=[collection_name])
    return {"inserted": inserted, "updated": updated, "total_in_collection": total}


def reset_extraction_collections(persist: bool = False) -> None:
    """Clear extracted fact, document, and run collections for a clean reproducible corpus rebuild."""
    db = get_db()
    for cname in MANAGED_COLLECTIONS:
        if cname not in ("districts", "crops", "units", "sources"):
            db[cname].delete_many({})
    init_knowledge_base()
    if persist:
        persist_snapshots(db)


def purge_non_manifest_records(persist: bool = True) -> dict[str, int]:
    """Delete any synthetic/demo/unseen test records whose `source_id` is not in `data/manifest.csv`."""
    db = get_db()
    manifest_path = DATA_DIR / "manifest.csv"
    valid_sources: set[str] = set()
    if manifest_path.exists():
        with manifest_path.open("r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                valid_sources.add(row["source_id"])
    removed: dict[str, int] = {}
    if not valid_sources:
        return removed
    for cname in ["sources", "documents", "extraction_runs"] + FACT_COLLECTIONS:
        res = db[cname].delete_many({"source_id": {"$nin": list(valid_sources)}})
        removed[cname] = int(res.deleted_count)
    if persist:
        persist_snapshots(db)
    return removed


def trace_record_provenance(
    crop_id: str = "CROP_APPLE",
    district_id: str = "HP_SHIMLA",
    year: str = "2024-25",
    source_id: Optional[str] = "eudyan_hp_stats",
) -> Optional[dict[str, Any]]:
    """Trace an extracted database record all the way back to its raw document, page, table, cell, and agent run."""
    db = get_db()
    query: dict[str, Any] = {
        "crop_id": crop_id,
        "district_id": district_id,
        "time.year": year,
    }
    if source_id:
        query["source_id"] = source_id

    fact = db["crop_production"].find_one(query, {"_id": 0})
    if not fact:
        return None

    doc = db["documents"].find_one({"document_id": fact["document_id"]}, {"_id": 0})
    sec_doc = (
        db["documents"].find_one({"document_id": fact["secondary_document_id"]}, {"_id": 0})
        if fact.get("secondary_document_id")
        else None
    )
    run = db["extraction_runs"].find_one({"run_id": fact["run_id"]}, {"_id": 0})
    src = db["sources"].find_one({"source_id": fact["source_id"]}, {"_id": 0})

    out: dict[str, Any] = {
        "fact_record": fact,
        "raw_document": doc,
        "extraction_run": run,
        "source_catalog_entry": src,
    }
    if sec_doc:
        out["companion_raw_document"] = sec_doc
    return out
