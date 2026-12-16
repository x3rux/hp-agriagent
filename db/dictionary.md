# Database Data Dictionary, Validation Rules & Provenance Schema (`db/dictionary.md`)

## 1. Provenance Envelope & Core Fact Fields (Shared Across All 6 Fact Tables)

Every domain fact table (`crop_production`, `trade_exports`, `advisories`, `variety_registry`, `seed_catalogue`, `weather` — **17,898 total validated rows**) inherits from `ProvenanceFactBase` ([`schema/models.py`](../schema/models.py)):

| Field Name | SQL / BSON Type | Nullable | Validation Rule & Description |
|---|---|---|---|
| `record_hash` | `TEXT` / `string` | **No** (`PK`) | Deterministic SHA-256 hex digest over `(source_id, collection, crop_id, district_id, time, key_attributes)`. Unique index across all 6 fact collections (`M16 = 0.00`). |
| `source_id` | `TEXT` / `string` | **No** (`FK`) | Foreign key to `sources.source_id` (14 cataloged official sources). |
| `source_type` | `TEXT` / `string` | **No** | Modality tag: `pdf_table`, `pdf_scanned_ocr`, `xlsx_table`, `html_table`, `csv_table`, `pdf_advisory`, `pdf_registry`, `html_and_pdf`, `pdf_and_dynamic`. |
| `document_id` | `TEXT` / `string` | **No** (`FK`) | Foreign key to `documents.document_id` (37 registered corpus files with SHA-256 checksums). |
| `secondary_document_id` | `TEXT` / `string` | Yes (`FK`) | Optional foreign key to `documents.document_id` preserving companion-table provenance when Area (`area-2024-25.pdf`) and Production (`production-2024-25-1.pdf`) rows are merged. |
| `run_id` | `TEXT` / `string` | **No** (`FK`) | Foreign key to `extraction_runs.run_id` (stores agent version, tool chain, timestamps). |
| `extracted_by` | `TEXT` / `string` | **No** | Specialist agent ID: `stats_tables_agent`, `advisory_registry_agent`, or `dynamic_portal_agent`. |
| `crop_id` | `TEXT` / `string` | Yes (`FK`) | Canonical crop ID in `crops` (**68 canonical HP crops**). Nullable (`NULL`) on pure meteorological `weather` normals (`missing_reason = "not_applicable_meteorological_observation"`). |
| `crop_name` | `TEXT` / `string` | Yes | Canonical English crop name (`NULL` when `crop_id` is `NULL`). |
| `district_id` | `TEXT` / `string` | **No** (`FK`) | Canonical HP district ID (`HP_BILASPUR` to `HP_UNA`, `HP_STATE`). |
| `district_name` | `TEXT` / `string` | **No** | Canonical English district name. |
| `district_lgd_code` | `INTEGER` / `int` | **No** | Official Local Government Directory (LGD) code (`15`–`26` for the 12 HP districts; `2` for HP State). |
| `time.year` / `year` | `TEXT` / `string` | Yes | Regex-validated agricultural year (`^\d{4}(-\d{2})?$`, e.g., `2024-25` or `2024`). |
| `time.season` / `season` | `TEXT` / `string` | **No** | Enum: `Kharif`, `Rabi`, `Annual`, `Summer`, `Unknown`. |
| `unit` | `TEXT` / `string` | **No** | Standardized base unit (`ha`, `MT`, `ha & MT`, `t/ha`, `Qtl`, `°C / mm`, `advisory`). |
| `raw_value` | `TEXT` / `string` | Yes | Unscaled verbatim string from source cell (`"42468 | 281246"` when merged). |
| `raw_unit` | `TEXT` / `string` | Yes | Original unit stated in source header (`'000 Ha`, `'000 MT`, `Lakh MT`, `Hectares`, `MT`). |
| `missing_reason` | `TEXT` / `string` | Yes | Required whenever a numeric measurement or crop link is `NULL`: `not_reported_in_source`, `not_applicable_agro_climatic`, `not_applicable_meteorological_observation`, `ocr_unreadable`. **Missing values are never stored as `0`.** |
| `source_location` | `OBJECT` / Columns | **No** | Contains `url`, `page`, `table_id`, `sheet_name`, `row_index`, `col_header`, `raw_cell_text`. |
| `validation_status` | `TEXT` / `string` | **No** | Enum: `valid`, `warning`, `rejected`. |

---

## 2. Official Himachal Pradesh District LGD Codes (`districts` Table — 13 Rows)

| `district_id` | `name_en` | `name_hi` | `lgd_code` | Agro-Climatic Zone |
|---|---|---|---:|---|
| `HP_BILASPUR` | Bilaspur | बिलासपुर | **15** | Zone-I (Sub-Mountain & Low Hills Subtropical) |
| `HP_CHAMBA` | Chamba | चंबा | **16** | Zone-III (High Hills Temperate Wet) |
| `HP_HAMIRPUR` | Hamirpur | हमीरपुर | **17** | Zone-I (Sub-Mountain & Low Hills Subtropical) |
| `HP_KANGRA` | Kangra | कांगड़ा | **18** | Zone-II (Mid Hills Sub-Humid) |
| `HP_KINNAUR` | Kinnaur | किन्नौर | **19** | Zone-IV (High Hills Temperate Dry) |
| `HP_KULLU` | Kullu | कुल्लू | **20** | Zone-III (High Hills Temperate Wet) |
| `HP_LAHAUL_SPITI` | Lahaul & Spiti | लाहौल और स्पीति | **21** | Zone-IV (High Hills Temperate Dry) |
| `HP_MANDI` | Mandi | मंडी | **22** | Zone-II (Mid Hills Sub-Humid) |
| `HP_SIRMAUR` | Sirmaur | सिरमौर | **23** | Zone-II (Mid Hills Sub-Humid) |
| `HP_SHIMLA` | Shimla | शिमला | **24** | Zone-III (High Hills Temperate Wet) |
| `HP_SOLAN` | Solan | सोलन | **25** | Zone-II (Mid Hills Sub-Humid) |
| `HP_UNA` | Una | ऊना | **26** | Zone-I (Sub-Mountain & Low Hills Subtropical) |
| `HP_STATE` | Himachal Pradesh (State Total) | हिमाचल प्रदेश (कुल) | **2** | All Zones (State Aggregate) |

---

## 3. Domain-Specific Columns & Row Counts by Table (`db/dump/agriagent.db`)

### 3.7 Dynamic Portal Tables
- `market_prices`: mandi/market, commodity, arrival date and aggregate min/max/modal prices and arrivals.
- `storage_facilities`: HPMC/partner facility type, capacity, utilization and stored commodities.
- `crop_insurance`: PMFBY/RWBCIS district-season aggregates only (`farmers_covered_count`, insured area, sums, premiums and claims); no farmer names, Aadhaar numbers or policy IDs are accepted.

### 3.1 `crop_production` (17,764 rows — Agent A + Agent E)
- `area_ha` (`REAL >= 0`, nullable): Cultivated area standardized to Hectares (`ha`).
- `production_mt` (`REAL >= 0`, nullable): Production standardized to Metric Tonnes (`MT`).
- `yield_mt_per_ha` (`REAL >= 0`, nullable): Yield in `MT/ha` (`<= 150.0` sanity check).
- `derived_yield` (`BOOLEAN`): `True` when derived as `round(production_mt / area_ha, 4)` after merging companion Area and Production tables.
- `metric_scope` (`TEXT`): Disambiguates realization vs. provisional/seasonal scope in natural-key hashing.

### 3.2 `trade_exports` (10 rows — Agent A + Agent E)
- `destination_country` (`TEXT`): Export market (`World (Total)`, `UAE`, `Bangladesh`, `Nepal`, `UK`, `Netherlands`).
- `quantity_mt` (`REAL >= 0`): Export volume in Metric Tonnes (`MT`).
- `value_inr_lakhs` (`REAL >= 0`): Export value in INR Lakhs.
- `value_usd_million` (`REAL >= 0`): Export value in USD Million.

### 3.3 `advisories` (27 rows — Agent B + Agent E)
- `advisory_type` (`TEXT`): `spray_schedule` | `package_of_practices` | `agro_advisory` | `weather_alert` | `fertilizer` | `other`.
- `growth_stage` (`TEXT`): Phenological stage (e.g., `1. Green Tip`, `2. Pink Bud`, `3. Petal Fall`, `Tillering to Booting`).
- `pest_disease_target` (`TEXT`): Target disease/insect (e.g., `Apple Scab`, `Apple Scab, Powdery Mildew & Core Rot`, `Yellow Rust`).
- `chemical_name` (`TEXT`): Recommended fungicide/insecticide active ingredient.
- `dosage` (`TEXT`): Concentration or quantity per 200 L water / per hectare.
- `timing` (`TEXT`): Application window and interval.
- `advisory_text` (`TEXT`): Grounded advisory sentence (translated to English if Hindi source).
- `translated_from_hindi` (`BOOLEAN`): `True` if translated via `tools/translator/core.py`.

### 3.4 `variety_registry` (71 rows — Agent B + Agent E)
- `variety_name` (`TEXT NOT NULL`): Official variety name (61 ICAR-CPRI `Kufri` potato varieties + 10 CSKHPKV field/vegetable varieties).
- `release_year` (`INTEGER`): Year of release (`1949`–`2025`).
- `yield_t_per_ha` (`REAL >= 0`): Potential yield in `t/ha`.
- `maturity_days` (`INTEGER >= 0`): Days from planting to harvest.
- `disease_resistance` (`TEXT`): Resistance profile.
- `sowing_season` (`TEXT`): Recommended sowing window and agro-climatic zone.
- `special_attributes` (`TEXT`): Adaptability and tuber/grain traits.

### 3.5 `seed_catalogue` (12 rows — Agent B + Agent E)
- `variety_name` (`TEXT`): Seed variety name.
- `seed_class` (`TEXT`): `Breeder` | `Foundation` | `Certified` | `Truthfully Labeled`.
- `seed_grade` (`TEXT`): Quality grade (`Grade A`, `TL`).
- `available_quantity_qtl` (`REAL >= 0`): Available stock in quintals (`Qtl`).
- `price_per_qtl_inr` (`REAL >= 0`): Sale price in INR per quintal.
- `availability_season` (`TEXT`): `Rabi 2024-25` | `Kharif 2024-25` | `Spring 2024-25`.
- `depot_state` (`TEXT`): Regional depot state (`Himachal Pradesh`).

### 3.6 `weather` (14 rows — Agent B + Agent E)
- `month` (`TEXT`): `Jan`–`Dec` or `Annual`.
- `parameter` (`TEXT`): `max_temp_c` | `min_temp_c` | `rainfall_mm` | `agro_advisory`.
- `max_temp_c` (`REAL`), `min_temp_c` (`REAL`): Validated with `max_temp_c >= min_temp_c`.
- `rainfall_mm` (`REAL >= 0`): Monthly/annual normal rainfall in `mm`.
- `frost_alert` (`BOOLEAN`): `True` when mean minimum temperature `<= 5.0°C` or frost warning active.
- **SQL Dump Integrity (`db/dump/agriagent_dump.sql`):** Exported in strict topological parent-before-child order (`districts`, `crops`, `units`, `sources`, `documents`, `extraction_runs` before the 6 fact tables) and verified on every build via fresh `:memory:` reload with `PRAGMA foreign_keys = ON` (`0` FK violations).
