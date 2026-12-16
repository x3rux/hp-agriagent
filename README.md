# HP AgriAgent — Provenance-First Multi-Agent Agricultural Knowledge Base

**HP AgriAgent** is an open-source, multi-agent unstructured data engineering and agricultural intelligence pipeline for **Himachal Pradesh** (`LGD State Code = 2`, 12 districts `15–26`). It ingests **14 heterogeneous official data sources (41 documents)**—born-digital PDFs, 62-page scanned Devanagari Hindi PDFs, vector-outlined PDFs, multi-sheet Excel workbooks, CSVs, Hindi HTML tables, and dynamic portal snapshots—into a normalized, foreign-key-verified **15-table SQLite & MongoDB knowledge base** (`17,908` validated records, `100%` SHA-256 cell-level provenance, `0%` duplicates, `0` FK violations).

![System Architecture](diagram.png)

---

## Key Engineering Highlights

- **5-Agent `LangGraph StateGraph` Pipeline (`agents/supervisor.py`):** Deterministic typed routing (`classify → dispatch → retry → fallback → persist`), bounded transient fault recovery (`max_retries = 2`, `10/10` fault-injection recovery), honest `manual_required` escalation for interactive ASP.NET `__VIEWSTATE` form shells, and LangSmith JSONL tracing.
- **Hybrid Bilingual Document AI & OCR (`tools/table_extractor/`, `agents/advisory_registry/`):**
  - **2-Stage Scanned Hindi OCR:** 72-DPI ruling-line thumbnail screening isolates statistical table pages in the 62-page scanned `AAR-2024-25.pdf`, followed by 220-DPI GPU/CPU `EasyOCR(['hi', 'en'])` coordinate clustering.
  - **Vector-Outlined PDF Recovery:** Character-density detection triggers `RapidOCR` (ONNX `PP-OCRv3`) word bounding-box Y-center line clustering and X-band column slicing on vector-path spray schedules.
  - **Dynamic Table Repair:** Gazetteer-backed split-header recombination (`Hamirpu`/`rKangra` → `Hamirpur`, `Kangra`) and regex decomposition of composite Hindi seasonal cells (`10.13 (खरीफ 0.724 + रबी 9.404)`).
- **Entity Normalization & Provenance-First Dual DB (`agents/normalizer/`, `schema/`, `db/`):**
  - Canonical **68 bilingual HP crops**, **13 official LGD codes**, and **9 unit multipliers** validated via **Pydantic v2**.
  - Deterministic **SHA-256 `record_hash`** primary keys guarantee idempotent upserts (`0` duplicates); every fact links to its exact `source_id`, `document_id`, `run_id`, `page/sheet`, `row_index`, `raw_cell_text`, and file SHA-256.
  - Syncs `MongoDB`/`mongomock` JSON snapshots topologically into a portable **15-table SQLite database** (`db/dump/agriagent.db`, `PRAGMA foreign_keys = ON`).
- **Zero-Leakage PEFT LoRA Fine-Tuning (`experiments/qlora_adapter/`, `models/hp_agri_lora_adapter/`):**
  - Fine-tuned `HuggingFaceTB/SmolLM2-135M-Instruct` (Apache-2.0, `r=16, alpha=32`) on 56 strictly disjoint examples with programmatic zero-overlap checks (`0` file SHA-256, `0` snippet, `0` entity overlap), lifting held-out extraction from **`0.0000 → 0.9249` Macro F1** and **`41.7% → 100%` JSON validity**.
- **Analytical & Provenance SQL Suite (`db/run_queries.py`, `analysis/run_analysis.py`):**
  - 10 audited SQL queries (spatial, temporal, cross-domain, and cell-level provenance) executing in `<16 ms` each, plus 3 cross-source spatio-temporal studies (`1970–2025`).

---

## Multi-Agent Architecture

| Agent | Module | Responsibility | Target Tables |
| :--- | :--- | :--- | :--- |
| **Agent A** (`StatsTablesAgent`) | `agents/stats_tables/agent.py` | Digital/scanned PDFs, 16 Excel workbooks, CSVs, Hindi HTML, split-header repair & 2-stage EasyOCR | `crop_production` (`17,764`), `trade_exports` (`10`) |
| **Agent B** (`AdvisoryRegistryAgent`) | `agents/advisory_registry/agent.py` | Spray schedules (`RapidOCR`), package of practices, CPRI potato varieties, NSC seeds, IMD EN/HI weather + optional `--use-adapter` LoRA | `variety_registry` (`71`), `advisories` (`27`), `weather` (`14`), `seed_catalogue` (`12`) |
| **Agent C** (`DynamicPortalAgent`) | `agents/dynamic_portal/agent.py` | Dynamic portals (Agmarknet, eNAM, HPMC, zero-PII aggregate PMFBY) via reproducible offline snapshots + opt-in rate-limited `live_fetch` | `market_prices` (`6`), `storage_facilities` (`2`), `crop_insurance` (`2`) |
| **Agent D** (`SupervisorAgent`) | `agents/supervisor.py` | `LangGraph StateGraph` classification, unseen-file routing, retry/fallback escalation, LangSmith traces | `extraction_runs`, `logs/` |
| **Agent E** (`NormalizerAgent`) | `agents/normalizer/agent.py` | Bilingual crop/LGD/unit resolution, Pydantic v2 validation, SHA-256 deduplication, MongoDB + SQLite loading | All 15 tables (`17,908` facts) |

---

## Benchmark & Evaluation Summary

Evaluated live via [`eval/run_eval.py`](eval/run_eval.py) across **44 core benchmark cases (`276` verified fields)** + **3 unseen held-out files (`24` fields)** with `AgentEvals` strict trajectory matching and a human-calibrated groundedness judge (`12/12` agreement):

| Metric | Result | Notes |
| :--- | :---: | :--- |
| **Overall Field-Level Macro F1** | **0.9836** (`270/276`) | ±1% numeric tolerance, exact unit & LGD match |
| **Devanagari Hindi Sources F1** | **0.9798** (`74/76`) | Hindi HTML, scanned OCR & IMD Hindi PDF |
| **Unseen Held-Out Files F1** | **0.8750** (`21/24`) | 3 unseen layouts routed live without code edits |
| **Strict Trajectory Match (`AgentEvals`)** | **1.0000** (`44/44`) | Zero redundant tool calls (`0/114`) |
| **Provenance Completeness & FK Audit** | **1.0000** (`0` FK errors) | `17,908` rows, `0` duplicates, `3/3` live SHA-256 trace-back |
| **PEFT LoRA Fine-Tuning Lift** | **+0.9249** (`0.000 → 0.925`) | `SmolLM2-135M`, `100%` JSON validity, `0` leakage |
| **Analytical & Provenance SQL Suite** | **10 / 10 PASS** | `<16 ms` per query on `db/dump/agriagent.db` |

---

## Quick Start

> **Zero external services or API keys required.** `config.py` runs fully offline using `mongomock`, local JSON snapshots, and SQLite (`db/dump/agriagent.db`).

### 1. Environment Setup
```bash
git clone https://github.com/x3rux/hp-agriagent.git
cd hp-agriagent
python -m venv .venv

# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Run the Multi-Agent Pipeline (`run.py`)
```bash
# Process a single file (PDF, XLSX, CSV, HTML) or unseen directory:
python run.py --input data/corpus/eudyan/area-2024-25.pdf
python run.py --input data/corpus/hp_agri/production_hi.html

# Run Agent B with the fine-tuned PEFT LoRA adapter or optional local Ollama (qwen2.5:3b):
python run.py --input eudyan_apple_spray --use-adapter
python run.py --input <path/to/unseen_file.pdf> --use-llm

# Demonstrate Supervisor fault-injection recovery (auto-retry on Attempt 2 & escalation):
python run.py --input data/corpus/eudyan/area-2024-25.pdf --fault-inject timeout
python run.py --input data/corpus/eudyan/area-2024-25.pdf --fault-inject permanent_failure

# Full corpus ingestion & clean SQLite/MongoDB rebuild:
python run.py --all --clean-rebuild
```

### 3. Run Analytical Queries, Provenance Trace-Back & Evaluation
```bash
# Execute and verify all 10 analytical & provenance SQL queries:
python db/run_queries.py --all --verify

# Trace a specific fact back to its exact source document, page, row, and SHA-256:
python db/run_queries.py --provenance --crop Apple --district Kinnaur --year 2024-25
python db/trace_row.py --random 3 --seed 42

# Run the live evaluation suite (44 core cases + 3 unseen files):
python eval/run_eval.py

# Regenerate spatio-temporal study tables & figures:
python analysis/run_analysis.py
```

---

## Repository Structure

```text
hp-agriagent/
├── run.py                          # Unified CLI entry point (single file, batch, fault injection, LoRA/LLM)
├── config.py                       # Offline-first MongoDB/mongomock, SQLite & Ollama configuration
├── agents/
│   ├── supervisor.py               # Agent D: LangGraph StateGraph router & fault-recovery orchestrator
│   ├── stats_tables/agent.py       # Agent A: Tabular PDF/XLSX/CSV/HTML & scanned Hindi OCR extraction
│   ├── advisory_registry/agent.py  # Agent B: Advisory/registry extraction, RapidOCR & PEFT LoRA hook
│   ├── dynamic_portal/agent.py     # Agent C: Dynamic portal snapshot & rate-limited live ingestion
│   └── normalizer/agent.py         # Agent E: Bilingual gazetteer, LGD/unit normalization & DB loader
├── tools/
│   ├── table_extractor/            # Split-header repair, Hindi composite parser & 2-stage EasyOCR
│   ├── translator/                 # Hindi-to-English translator (Ollama + deterministic glossary fallback)
│   └── mongodb/                    # Dual MongoDB / mongomock snapshot persistence layer
├── schema/                         # Pydantic v2 models & HP 68-crop / 13-LGD / 9-unit gazetteer
├── db/                             # 15-table DDL, SQLite dump, 10 SQL queries & SHA-256 trace_row.py
├── eval/                           # 44 live test cases, 3 unseen surprise files, AgentEvals & judge calibration
├── experiments/                    # Disjoint PEFT LoRA training pipeline & 5-tool OCR/PDF benchmarks
├── models/hp_agri_lora_adapter/    # Fine-tuned SmolLM2-135M LoRA adapter weights
├── analysis/                       # Cross-source spatio-temporal studies & generated figures
└── docs/                           # Agent architecture cards, source map & technical challenge note
```

---

## Contributors

- **Ayush Chauhan** — Source & Data Engineering Lead (`StatsTablesAgent`, `NormalizerAgent`, bilingual gazetteer, 15-table SQLite/MongoDB schema, 2-stage scanned OCR, 5-tool benchmark)
- **Bhavya Singh** — Model & Orchestration Lead (`LangGraph` `SupervisorAgent`, `AdvisoryRegistryAgent`, `RapidOCR` column slicing, bilingual translator, PEFT LoRA fine-tuning)
- **Aryan Sharma** — Dynamic Portal & Evaluation Lead (`DynamicPortalAgent`, 44-case live evaluation harness, `AgentEvals` & judge calibration, 10 analytical SQL queries, spatio-temporal studies)
