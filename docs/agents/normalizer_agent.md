# Agent Card: `normalizer_agent` (Agent E — Normalizer, Validator & Database Loader Agent)

## 1. Overview & Owner
- **Agent Identifier:** `normalizer_agent` (`NormalizerValidatorLoaderAgent`)
- **Implementation File:** [`agents/normalizer/agent.py`](../../agents/normalizer/agent.py)
- **Supporting Modules:** [`schema/gazetteer.py`](../../schema/gazetteer.py), [`schema/models.py`](../../schema/models.py), [`tools/mongodb/core.py`](../../tools/mongodb/core.py)
- **Primary Owner:** Ayush Chauhan (Data & Schema Lead)

## 2. Responsibilities
1. **Bilingual Entity Resolution Across 13 Districts & 68 Canonical HP Crops:**
   - Resolves raw English, Devanagari Hindi, abbreviated, and split-header district strings (`"Kinnour"`, `"Sirmour"`, `"L/Spiti"`, `"Hamirpu"`, `"कांगड़ा"`, `"लाहौल और स्पीति"`) to canonical `district_id` (`HP_BILASPUR`–`HP_UNA`, `HP_STATE`) and official **Local Government Directory (`district_lgd_code`)** codes (`15`–`26`, `2`).
   - Resolves raw crop labels across **68 canonical HP crops** (`12` focus crops + `56` horticulture fruits, nuts, citrus species, vegetables, spices, and foodgrain/oilseed/pulse aggregates) with footnote-digit stripping (`"Papaya1"` -> `"Papaya"`), achieving `0` unresolved valid HP crops across the entire 37-file corpus.
2. **Unit Standardization:**
   - Converts `'000 Ha` / `हजार हेक्टेयर` (`x 1,000` -> `ha`), `'000 MT` / `हजार मीट्रिक टन` (`x 1,000` -> `MT`), `Lakh Ha` (`x 100,000` -> `ha`), `Lakh MT` (`x 100,000` -> `MT`), `Quintal` (`x 0.1` -> `MT`), and `kg/ha` (`x 0.001` -> `MT/ha`) while preserving `raw_value` and `raw_unit`.
3. **Companion Table Merging, Yield Derivation & Dual Provenance:**
   - Merges companion Area and Production tables (e.g., `area-2024-25.pdf` + `production-2024-25-1.pdf` and `group-wise-data.xlsx` sheets) sharing a deterministic SHA-256 `record_hash`, derives `yield_mt_per_ha = round(production_mt / area_ha, 4)` (`derived_yield = True`), and preserves **both** source document IDs (`document_id` + `secondary_document_id`) and merged `raw_cell_text` locators.
4. **Shared Validation Across All 6 Fact Tables (`Agent A` + `Agent B`):**
   - Exposes `normalize_and_load()` for statistical/trade observations (`crop_production`, `trade_exports`) and `normalize_and_load_advisory_records()` for advisory/registry/seed/weather observations (`advisories`, `variety_registry`, `seed_catalogue`, `weather`).
   - Enforces `null + missing_reason` (never replacing missing values with `0`), preserves `crop_id = None` with `missing_reason = "not_applicable_meteorological_observation"` on pure meteorological `weather` records, and performs non-destructive `ReplaceOne(..., upsert=True)` writes keyed by unique `record_hash` indexes across all 6 fact collections.

## 3. Inputs & Outputs
- **Inputs:** Raw statistical cell observations from `stats_tables_agent` or candidate advisory/variety/seed/weather dicts from `advisory_registry_agent`.
- **Outputs:** Validation/upsert summary (`records_valid`, `records_rejected`, per-collection `inserted` / `merged_companion` / `updated`) and persisted rows in MongoDB snapshots and SQLite (`db/dump/agriagent.db` & `db/dump/agriagent_dump.sql`).

## 4. Model vs. Fixed Code Boundary
- **Fixed Deterministic Code:** Exact alias dictionary lookup, footnote/numbering cleanup, unit multiplier arithmetic, SHA-256 `record_hash` computation, Pydantic v2 range/type validators, and idempotent `ReplaceOne` DB upserts.
- **Fuzzy Matching Layer:** `RapidFuzz` (`fuzz.WRatio` threshold `>= 80` for districts, `>= 82` for crops) for misspelled or OCR-degraded entity labels.

## 5. Known Limitations
- Aggregate category rows (e.g., `"Total Temperate Fruits"`, `"All Fruits"`, `"Total Foodgrains"`) are mapped to dedicated group IDs (`CROP_ALL_FRUITS`, `CROP_FOODGRAINS`, etc., with `is_focus_crop=False`) so downstream SQL queries can filter strictly on `is_focus_crop = 1` without double-counting.
