-- ============================================================================
-- HP AgriAgent Phase 2 — Relational & Document Database Schema DDL (db/schema.sql)
-- Supports SQLite / PostgreSQL relational dump (`db/dump/agriagent.db`) as well
-- as MongoDB (`hp_agri_kb`) JSON Schema validation (`schema/models.py`).
-- ============================================================================

PRAGMA foreign_keys = ON;

-- 1. Reference Table: HP Districts (with Official LGD Codes)
CREATE TABLE IF NOT EXISTS districts (
    district_id TEXT PRIMARY KEY,
    name_en TEXT NOT NULL,
    name_hi TEXT NOT NULL,
    lgd_code INTEGER NOT NULL,
    agro_climatic_zone TEXT NOT NULL,
    aliases_json TEXT
);

-- 2. Reference Table: HP Crops (68 Canonical HP Horticulture, Field, Vegetable & Spice Crops)
CREATE TABLE IF NOT EXISTS crops (
    crop_id TEXT PRIMARY KEY,
    name_en TEXT NOT NULL,
    name_hi TEXT NOT NULL,
    category TEXT NOT NULL,
    default_season TEXT NOT NULL,
    is_focus_crop INTEGER NOT NULL CHECK (is_focus_crop IN (0, 1)),
    aliases_json TEXT
);

-- 3. Reference Table: Units & Base Multipliers
CREATE TABLE IF NOT EXISTS units (
    unit_id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    dimension TEXT NOT NULL,
    to_base_multiplier REAL NOT NULL CHECK (to_base_multiplier > 0),
    base_unit TEXT NOT NULL,
    aliases_json TEXT
);

-- 4. Catalog Table: Phase 1 & Phase 2 Verified Data Sources
CREATE TABLE IF NOT EXISTS sources (
    source_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    source_type TEXT NOT NULL,
    modality TEXT NOT NULL,
    category TEXT NOT NULL,
    assigned_agent TEXT NOT NULL,
    language TEXT NOT NULL,
    license TEXT NOT NULL,
    period_covered TEXT,
    collection_date TEXT NOT NULL,
    implementation_status TEXT NOT NULL
);

-- 5. Provenance Table: Raw Documents & Checksums
CREATE TABLE IF NOT EXISTS documents (
    document_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(source_id),
    run_id TEXT NOT NULL,
    url TEXT NOT NULL,
    local_copy_path TEXT,
    source_type TEXT NOT NULL,
    language TEXT NOT NULL,
    page_number INTEGER DEFAULT 1,
    sheet_or_table_id TEXT,
    raw_text TEXT,
    sha256 TEXT NOT NULL,
    extraction_method TEXT NOT NULL,
    extracted_at TEXT NOT NULL
);

-- 6. Telemetry Table: Extraction Runs (Section 6 Automation Metrics)
CREATE TABLE IF NOT EXISTS extraction_runs (
    run_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    document_id TEXT,
    extracted_by TEXT NOT NULL,
    agent_version TEXT NOT NULL,
    model_used TEXT NOT NULL,
    tool_chain_json TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'partial', 'failed', 'manual_required')),
    inputs_attempted INTEGER NOT NULL DEFAULT 1,
    inputs_completed_automatically INTEGER NOT NULL DEFAULT 0,
    records_extracted INTEGER NOT NULL DEFAULT 0,
    records_valid INTEGER NOT NULL DEFAULT 0,
    records_rejected INTEGER NOT NULL DEFAULT 0,
    retries INTEGER NOT NULL DEFAULT 0,
    unnecessary_calls INTEGER NOT NULL DEFAULT 0,
    manual_interventions_json TEXT,
    errors_json TEXT
);

-- 7. Domain Fact Table: Crop Production (Agent A + Agent E)
CREATE TABLE IF NOT EXISTS crop_production (
    record_hash TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(source_id),
    source_type TEXT NOT NULL,
    document_id TEXT NOT NULL REFERENCES documents(document_id),
    secondary_document_id TEXT REFERENCES documents(document_id),
    run_id TEXT NOT NULL,
    extracted_by TEXT NOT NULL,
    crop_id TEXT NOT NULL REFERENCES crops(crop_id),
    crop_name TEXT NOT NULL,
    district_id TEXT NOT NULL REFERENCES districts(district_id),
    district_name TEXT NOT NULL,
    district_lgd_code INTEGER NOT NULL,
    year TEXT NOT NULL,
    season TEXT NOT NULL,
    estimate_stage TEXT,
    area_ha REAL CHECK (area_ha IS NULL OR area_ha >= 0),
    production_mt REAL CHECK (production_mt IS NULL OR production_mt >= 0),
    yield_mt_per_ha REAL CHECK (yield_mt_per_ha IS NULL OR yield_mt_per_ha >= 0),
    derived_yield INTEGER NOT NULL DEFAULT 0,
    metric_scope TEXT NOT NULL,
    unit TEXT NOT NULL,
    raw_value TEXT,
    raw_unit TEXT,
    missing_reason TEXT,
    source_url TEXT NOT NULL,
    source_page INTEGER,
    sheet_name TEXT,
    row_index INTEGER,
    col_header TEXT,
    raw_cell_text TEXT,
    validation_status TEXT NOT NULL CHECK (validation_status IN ('valid', 'warning', 'rejected'))
);

-- 8. Domain Fact Table: Trade Exports (APEDA — Agent A + Agent E)
CREATE TABLE IF NOT EXISTS trade_exports (
    record_hash TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(source_id),
    source_type TEXT NOT NULL,
    document_id TEXT NOT NULL REFERENCES documents(document_id),
    run_id TEXT NOT NULL,
    extracted_by TEXT NOT NULL,
    crop_id TEXT NOT NULL REFERENCES crops(crop_id),
    crop_name TEXT NOT NULL,
    district_id TEXT NOT NULL REFERENCES districts(district_id),
    district_name TEXT NOT NULL,
    district_lgd_code INTEGER NOT NULL,
    year TEXT NOT NULL,
    destination_country TEXT NOT NULL,
    quantity_mt REAL CHECK (quantity_mt IS NULL OR quantity_mt >= 0),
    value_inr_lakhs REAL CHECK (value_inr_lakhs IS NULL OR value_inr_lakhs >= 0),
    value_usd_million REAL CHECK (value_usd_million IS NULL OR value_usd_million >= 0),
    unit TEXT NOT NULL,
    raw_value TEXT,
    raw_unit TEXT,
    source_url TEXT NOT NULL,
    row_index INTEGER,
    raw_cell_text TEXT,
    validation_status TEXT NOT NULL CHECK (validation_status IN ('valid', 'warning', 'rejected'))
);

-- 9. Domain Fact Table: Advisories (Agent B — Spray Schedules, POP, Agro-Met)
CREATE TABLE IF NOT EXISTS advisories (
    record_hash TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(source_id),
    source_type TEXT NOT NULL,
    document_id TEXT NOT NULL REFERENCES documents(document_id),
    run_id TEXT NOT NULL,
    extracted_by TEXT NOT NULL,
    crop_id TEXT REFERENCES crops(crop_id),
    crop_name TEXT,
    district_id TEXT NOT NULL REFERENCES districts(district_id),
    district_name TEXT NOT NULL,
    district_lgd_code INTEGER NOT NULL,
    year TEXT,
    advisory_type TEXT NOT NULL,
    growth_stage TEXT,
    pest_disease_target TEXT,
    chemical_name TEXT,
    dosage TEXT,
    timing TEXT,
    advisory_text TEXT,
    language_original TEXT NOT NULL,
    translated_from_hindi INTEGER NOT NULL DEFAULT 0,
    source_url TEXT NOT NULL,
    source_page INTEGER,
    raw_cell_text TEXT,
    validation_status TEXT NOT NULL CHECK (validation_status IN ('valid', 'warning', 'rejected'))
);

-- 10. Domain Fact Table: Variety Registry (Agent B — CSKHPKV & ICAR-CPRI)
CREATE TABLE IF NOT EXISTS variety_registry (
    record_hash TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(source_id),
    source_type TEXT NOT NULL,
    document_id TEXT NOT NULL REFERENCES documents(document_id),
    run_id TEXT NOT NULL,
    extracted_by TEXT NOT NULL,
    crop_id TEXT REFERENCES crops(crop_id),
    crop_name TEXT,
    district_id TEXT NOT NULL REFERENCES districts(district_id),
    district_name TEXT NOT NULL,
    district_lgd_code INTEGER NOT NULL,
    variety_name TEXT NOT NULL,
    release_year INTEGER,
    yield_t_per_ha REAL CHECK (yield_t_per_ha IS NULL OR yield_t_per_ha >= 0),
    maturity_days INTEGER CHECK (maturity_days IS NULL OR maturity_days >= 0),
    disease_resistance TEXT,
    sowing_season TEXT,
    special_attributes TEXT,
    unit TEXT NOT NULL,
    source_url TEXT NOT NULL,
    source_page INTEGER,
    raw_cell_text TEXT,
    validation_status TEXT NOT NULL CHECK (validation_status IN ('valid', 'warning', 'rejected'))
);

-- 11. Domain Fact Table: Seed Catalogue (Agent B — NSC India)
CREATE TABLE IF NOT EXISTS seed_catalogue (
    record_hash TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(source_id),
    source_type TEXT NOT NULL,
    document_id TEXT NOT NULL REFERENCES documents(document_id),
    run_id TEXT NOT NULL,
    extracted_by TEXT NOT NULL,
    crop_id TEXT REFERENCES crops(crop_id),
    crop_name TEXT,
    district_id TEXT NOT NULL REFERENCES districts(district_id),
    district_name TEXT NOT NULL,
    district_lgd_code INTEGER NOT NULL,
    variety_name TEXT,
    seed_class TEXT,
    seed_grade TEXT,
    available_quantity_qtl REAL CHECK (available_quantity_qtl IS NULL OR available_quantity_qtl >= 0),
    price_per_qtl_inr REAL CHECK (price_per_qtl_inr IS NULL OR price_per_qtl_inr >= 0),
    availability_season TEXT,
    depot_state TEXT,
    unit TEXT NOT NULL,
    source_url TEXT NOT NULL,
    raw_cell_text TEXT,
    validation_status TEXT NOT NULL CHECK (validation_status IN ('valid', 'warning', 'rejected'))
);

-- 12. Domain Fact Table: Weather & Climatology (Agent B — IMD Shimla)
CREATE TABLE IF NOT EXISTS weather (
    record_hash TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(source_id),
    source_type TEXT NOT NULL,
    document_id TEXT NOT NULL REFERENCES documents(document_id),
    run_id TEXT NOT NULL,
    extracted_by TEXT NOT NULL,
    district_id TEXT NOT NULL REFERENCES districts(district_id),
    district_name TEXT NOT NULL,
    district_lgd_code INTEGER NOT NULL,
    year TEXT,
    month TEXT,
    parameter TEXT NOT NULL,
    max_temp_c REAL,
    min_temp_c REAL,
    rainfall_mm REAL CHECK (rainfall_mm IS NULL OR rainfall_mm >= 0),
    frost_alert INTEGER NOT NULL DEFAULT 0,
    advisory_text TEXT,
    translated_from_hindi INTEGER NOT NULL DEFAULT 0,
    unit TEXT NOT NULL,
    source_url TEXT NOT NULL,
    source_page INTEGER,
    raw_cell_text TEXT,
    validation_status TEXT NOT NULL CHECK (validation_status IN ('valid', 'warning', 'rejected'))
);

-- 13. Phase 3 Domain Fact Table: Agmarknet/eNAM mandi prices
CREATE TABLE IF NOT EXISTS market_prices (
    record_hash TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(source_id),
    source_type TEXT NOT NULL, document_id TEXT NOT NULL REFERENCES documents(document_id),
    run_id TEXT NOT NULL, extracted_by TEXT NOT NULL, crop_id TEXT REFERENCES crops(crop_id),
    crop_name TEXT, district_id TEXT NOT NULL REFERENCES districts(district_id),
    district_name TEXT NOT NULL, district_lgd_code INTEGER NOT NULL, year TEXT,
    season TEXT NOT NULL, market_name TEXT NOT NULL, variety_grade TEXT, arrival_date TEXT,
    arrival_qty_mt REAL CHECK (arrival_qty_mt IS NULL OR arrival_qty_mt >= 0),
    min_price_inr_per_qtl REAL CHECK (min_price_inr_per_qtl IS NULL OR min_price_inr_per_qtl >= 0),
    max_price_inr_per_qtl REAL CHECK (max_price_inr_per_qtl IS NULL OR max_price_inr_per_qtl >= 0),
    modal_price_inr_per_qtl REAL CHECK (modal_price_inr_per_qtl IS NULL OR modal_price_inr_per_qtl >= 0),
    unit TEXT NOT NULL, raw_value TEXT, raw_unit TEXT, source_url TEXT NOT NULL,
    source_page INTEGER, sheet_name TEXT, row_index INTEGER, raw_cell_text TEXT,
    validation_status TEXT NOT NULL CHECK (validation_status IN ('valid','warning','rejected'))
);

-- 14. Phase 3 Domain Fact Table: HPMC cold-chain facilities
CREATE TABLE IF NOT EXISTS storage_facilities (
    record_hash TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(source_id),
    source_type TEXT NOT NULL, document_id TEXT NOT NULL REFERENCES documents(document_id),
    run_id TEXT NOT NULL, extracted_by TEXT NOT NULL, crop_id TEXT REFERENCES crops(crop_id),
    crop_name TEXT, district_id TEXT NOT NULL REFERENCES districts(district_id),
    district_name TEXT NOT NULL, district_lgd_code INTEGER NOT NULL, year TEXT,
    season TEXT NOT NULL, facility_name TEXT NOT NULL, facility_type TEXT NOT NULL,
    operator_agency TEXT NOT NULL, capacity_mt REAL CHECK (capacity_mt IS NULL OR capacity_mt >= 0),
    utilization_mt REAL CHECK (utilization_mt IS NULL OR utilization_mt >= 0),
    commodities_stored TEXT, unit TEXT NOT NULL, raw_value TEXT, raw_unit TEXT,
    source_url TEXT NOT NULL, source_page INTEGER, sheet_name TEXT, row_index INTEGER,
    raw_cell_text TEXT, validation_status TEXT NOT NULL CHECK (validation_status IN ('valid','warning','rejected'))
);

-- 15. Phase 3 Domain Fact Table: district-season insurance aggregates (no PII)
CREATE TABLE IF NOT EXISTS crop_insurance (
    record_hash TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(source_id),
    source_type TEXT NOT NULL, document_id TEXT NOT NULL REFERENCES documents(document_id),
    run_id TEXT NOT NULL, extracted_by TEXT NOT NULL, crop_id TEXT REFERENCES crops(crop_id),
    crop_name TEXT, district_id TEXT NOT NULL REFERENCES districts(district_id),
    district_name TEXT NOT NULL, district_lgd_code INTEGER NOT NULL, year TEXT,
    season TEXT NOT NULL, scheme_name TEXT NOT NULL, farmers_covered_count INTEGER CHECK (farmers_covered_count IS NULL OR farmers_covered_count >= 0),
    insured_area_ha REAL CHECK (insured_area_ha IS NULL OR insured_area_ha >= 0),
    sum_insured_inr_lakhs REAL CHECK (sum_insured_inr_lakhs IS NULL OR sum_insured_inr_lakhs >= 0),
    gross_premium_inr_lakhs REAL CHECK (gross_premium_inr_lakhs IS NULL OR gross_premium_inr_lakhs >= 0),
    claims_paid_inr_lakhs REAL CHECK (claims_paid_inr_lakhs IS NULL OR claims_paid_inr_lakhs >= 0),
    unit TEXT NOT NULL, raw_value TEXT, raw_unit TEXT, source_url TEXT NOT NULL,
    source_page INTEGER, sheet_name TEXT, row_index INTEGER, raw_cell_text TEXT,
    validation_status TEXT NOT NULL CHECK (validation_status IN ('valid','warning','rejected'))
);

CREATE INDEX IF NOT EXISTS idx_crop_prod_lookup ON crop_production(crop_id, district_id, year);
CREATE INDEX IF NOT EXISTS idx_advisories_crop ON advisories(crop_id, advisory_type);
CREATE INDEX IF NOT EXISTS idx_market_prices_lookup ON market_prices(crop_id, district_id, arrival_date);
CREATE INDEX IF NOT EXISTS idx_storage_district ON storage_facilities(district_id, facility_type);
CREATE INDEX IF NOT EXISTS idx_insurance_district ON crop_insurance(district_id, year, season);
CREATE INDEX IF NOT EXISTS idx_variety_crop ON variety_registry(crop_id, variety_name);
