"""Shared configuration for HP AgriAgent (Phase 2).

Provides:
- Ollama LLM client (`qwen2.5:3b` sized for 4 GB RTX 3050 Laptop GPU)
- MongoDB client & database (`hp_agri_kb`) with automatic persistent fallback
  (`mongomock` + JSON collection snapshots in `data/db_snapshots/`) when a local
  `mongod` service is not running, so all queries and demos work out-of-the-box.
"""

from __future__ import annotations

import json
import os
import pathlib
from typing import Any

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv()

PROJECT_ROOT = pathlib.Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
CORPUS_DIR = DATA_DIR / "corpus"
SNAPSHOT_DIR = DATA_DIR / "db_snapshots"
SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Ollama LLM setup (RTX 3050 4 GB VRAM -> qwen2.5:3b default)
# ---------------------------------------------------------------------------
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")


def get_llm():
    """Return a configured ChatOllama instance."""
    from langchain_ollama import ChatOllama

    return ChatOllama(
        model=OLLAMA_MODEL,
        base_url=OLLAMA_BASE_URL,
        temperature=0,
    )


# ---------------------------------------------------------------------------
# MongoDB connection (Live mongod preferred; persistent mongomock fallback)
# ---------------------------------------------------------------------------
MONGODB_URI = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
MONGODB_DB_NAME = os.getenv("MONGODB_DB_NAME", "hp_agri_kb")

_mongo_client: Any = None
_using_mongomock: bool = False

MANAGED_COLLECTIONS = [
    "sources",
    "extraction_runs",
    "documents",
    "districts",
    "crops",
    "units",
    "crop_production",
    "trade_exports",
    "market_prices",
    "advisories",
    "variety_registry",
    "seed_catalogue",
    "weather",
    "storage_facilities",
    "crop_insurance",
]


def get_db():
    """Return the MongoDB database handle (`hp_agri_kb`), loading snapshots if using mongomock."""
    global _mongo_client, _using_mongomock
    if _mongo_client is None:
        try:
            client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=1200)
            client.admin.command("ping")
            _mongo_client = client
            _using_mongomock = False
        except Exception:
            import mongomock

            _mongo_client = mongomock.MongoClient()
            _using_mongomock = True
            _load_snapshots(_mongo_client[MONGODB_DB_NAME])

    return _mongo_client[MONGODB_DB_NAME]


def is_using_mongomock() -> bool:
    """Return True if backed by persistent mongomock instead of a live mongod daemon."""
    get_db()
    return _using_mongomock


def _load_snapshots(db: Any) -> None:
    """Hydrate in-memory mongomock collections from JSON snapshots on disk."""
    for coll_name in MANAGED_COLLECTIONS:
        snap_file = SNAPSHOT_DIR / f"{coll_name}.json"
        if snap_file.exists():
            try:
                rows = json.loads(snap_file.read_text(encoding="utf-8"))
                if isinstance(rows, list) and rows:
                    for r in rows:
                        r.pop("_id", None)
                    db[coll_name].insert_many(rows)
            except Exception:
                pass


def reset_db_cache() -> None:
    """Reset cached MongoDB/mongomock client so fresh state is reloaded."""
    global _mongo_client
    _mongo_client = None


def persist_snapshots(db: Any = None, collections: list[str] | None = None) -> dict[str, int]:
    """Export managed collections to `data/db_snapshots/<collection>.json`."""
    if db is None:
        db = get_db()
    target_collections = collections or MANAGED_COLLECTIONS
    counts: dict[str, int] = {}
    for coll_name in target_collections:
        docs = list(db[coll_name].find({}, {"_id": 0}))
        counts[coll_name] = len(docs)
        snap_file = SNAPSHOT_DIR / f"{coll_name}.json"
        if docs:
            snap_file.write_text(
                json.dumps(docs, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        elif snap_file.exists():
            snap_file.unlink()
    return counts
