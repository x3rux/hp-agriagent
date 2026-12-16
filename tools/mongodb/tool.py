"""LangChain @tool wrappers for MongoDB queries and provenance traceback."""

from __future__ import annotations

import json
from langchain_core.tools import tool

from config import get_db
from .core import trace_record_provenance


@tool
def query_crop_production(
    crop_id: str = "CROP_APPLE",
    district_id: str = "HP_SHIMLA",
    year: str = "2024-25",
) -> str:
    """Query the `crop_production` collection by canonical crop_id, district_id, and year."""
    db = get_db()
    q = {"crop_id": crop_id, "district_id": district_id, "time.year": year}
    rows = list(db["crop_production"].find(q, {"_id": 0}).limit(10))
    return json.dumps(rows, ensure_ascii=False, indent=2)


@tool
def trace_provenance_tool(
    crop_id: str = "CROP_APPLE",
    district_id: str = "HP_SHIMLA",
    year: str = "2024-25",
) -> str:
    """Trace a stored crop_production figure back to its source URL, PDF page, table, cell, and agent run."""
    res = trace_record_provenance(crop_id=crop_id, district_id=district_id, year=year)
    return json.dumps(res or {"error": "No matching record found"}, ensure_ascii=False, indent=2)
