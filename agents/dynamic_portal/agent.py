"""Agent C: deterministic snapshot-backed dynamic portal ingestion.

Live fetching is deliberately opt-in.  Normal runs consume verified JSON/CSV
snapshots from the manifest, which makes clean rebuilds reproducible and keeps
the database auditable.  ``fetch_live`` uses requests only when explicitly
requested and always writes the response before parsing it.
"""

from __future__ import annotations

import csv
import hashlib
import json
import pathlib
import time
import urllib.parse
import urllib.robotparser
from datetime import datetime, timezone
from typing import Any

import requests

from config import DATA_DIR, PROJECT_ROOT
from agents.normalizer.agent import NormalizerValidatorLoaderAgent
from tools.mongodb.core import upsert_records
from schema.models import ExtractionRunRecord, RawDocumentRecord


class DynamicPortalAgent:
    agent_name = "dynamic_portal_agent"
    agent_version = "3.0.0"

    def __init__(self, live_fetch: bool = False, rate_limit_seconds: float = 1.5) -> None:
        self.live_fetch = live_fetch
        self.rate_limit_seconds = rate_limit_seconds
        self.normalizer = NormalizerValidatorLoaderAgent()

    def _manifest_row(self, source_id: str) -> dict[str, str]:
        with (DATA_DIR / "manifest.csv").open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if row["source_id"] == source_id:
                    return row
        raise KeyError(f"source_id is not present in manifest: {source_id}")

    def _load_payload(self, row: dict[str, str]) -> tuple[pathlib.Path, list[dict[str, Any]]]:
        path = PROJECT_ROOT / row["local_copy_path"] if row.get("local_copy_path") else None
        if self.live_fetch and row.get("url"):
            parsed = urllib.parse.urlparse(row["url"])
            robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
            robots = urllib.robotparser.RobotFileParser(robots_url)
            try:
                robots.read()
                if not robots.can_fetch("HP-AgriAgent/3.0", row["url"]):
                    raise PermissionError(f"robots.txt disallows fetching {row['url']}")
            except PermissionError:
                raise
            except Exception:
                # A robots endpoint outage does not authorize aggressive crawling;
                # retain the offline snapshot path as the safe default.
                raise RuntimeError(f"could not verify robots.txt for {row['url']}")
            time.sleep(self.rate_limit_seconds)
            response = requests.get(row["url"], timeout=30, headers={"User-Agent": "HP-AgriAgent/3.0 research"})
            response.raise_for_status()
            target = PROJECT_ROOT / "logs" / "http_cache" / f"{row['source_id']}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(response.content)
            path = target
        if path is None or not path.exists():
            raise FileNotFoundError(f"No offline snapshot for {row['source_id']}")
        if path.suffix.lower() == ".csv":
            with path.open(encoding="utf-8-sig", newline="") as fh:
                return path, list(csv.DictReader(fh))
        payload = json.loads(path.read_text(encoding="utf-8"))
        return path, payload if isinstance(payload, list) else payload.get("records", [])

    def process_source(self, source_id: str, document_id: str | None = None, url: str = "") -> dict[str, Any]:
        row = self._manifest_row(source_id)
        document_id = document_id or row["document_id"]
        source_url = url or row["url"]
        path, raw_records = self._load_payload(row)
        raw_bytes = path.read_bytes()
        sha = hashlib.sha256(raw_bytes).hexdigest()
        run_id = f"run_{document_id}"
        started = datetime.now(timezone.utc).isoformat()
        for record in raw_records:
            if record.get("facility_name"):
                record["_collection"] = "storage_facilities"
            elif record.get("scheme_name"):
                record["_collection"] = "crop_insurance"
            else:
                record["_collection"] = "market_prices"
        cfg = {"source_id": source_id, "language": row.get("language", "en"), "period": row.get("period_covered", "2024-25")}
        result = self.normalizer.normalize_and_load_portal_records(raw_records, cfg=cfg, document_id=document_id, run_id=run_id, extracted_by=self.agent_name, url=source_url, source_type="dynamic_portal")
        upsert_records("documents", [RawDocumentRecord(document_id=document_id, source_id=source_id, run_id=run_id, url=source_url, local_copy_path=str(path.relative_to(PROJECT_ROOT)), source_type="dynamic_portal_snapshot", language=row.get("language", "en"), raw_text=path.read_text(encoding="utf-8", errors="ignore")[:10000], sha256=sha, extraction_method="snapshot_json_or_csv").model_dump()], persist=True)
        ended = datetime.now(timezone.utc).isoformat()
        run = ExtractionRunRecord(run_id=run_id, source_id=source_id, document_id=document_id, extracted_by=self.agent_name, agent_version=self.agent_version, model_used="rule_pipeline", tool_chain=["load_portal_snapshot", "normalize_and_load_portal_records"], started_at=started, ended_at=ended, status="completed" if not result["errors"] else "partial", inputs_completed_automatically=1, records_extracted=result["records_extracted"], records_valid=result["records_valid"], records_rejected=result["records_rejected"]).model_dump()
        upsert_records("extraction_runs", [run], persist=True)
        return {"status": run["status"], "run_status": run["status"], "source_id": source_id, "document_id": document_id, "records_extracted": result["records_extracted"], "5_extracted_and_normalized_output": result}
