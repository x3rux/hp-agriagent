"""Pydantic v2 Schema Models, Record Hash Generator, and MongoDB JSON Schema Validators.

Implements Phase 2 Section 7 requirements:
- Identifies source, source_type, extracting agent, extraction run, and exact source_location
- Relevant crop, location (district), time, and explicit units
- Missing-value handling (null + missing_reason, never 0)
- Deterministic SHA-256 record_hash for duplicate prevention via idempotent upsert
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, field_validator, model_validator


def compute_record_hash(*parts: Any) -> str:
    """Deterministic SHA-256 hash over key dimensions for idempotent MongoDB upserts."""
    normalized = "|".join(str(p or "").strip().lower() for p in parts)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class SourceLocation(BaseModel):
    """Exact location within the raw source document where a value was extracted."""

    url: str
    page: Optional[int] = 1
    table_id: Optional[str] = None
    sheet_name: Optional[str] = None
    row_index: Optional[int] = None
    col_header: Optional[str] = None
    raw_cell_text: Optional[str] = None


class TimeDimension(BaseModel):
    """Normalized temporal context for an agricultural observation."""

    year: Optional[str] = Field(
        default=None, description="Agricultural year e.g. '2024-25' or '2024'"
    )
    season: Literal["Kharif", "Rabi", "Annual", "Summer", "Unknown"] = "Annual"
    date: Optional[str] = Field(default=None, description="ISO date YYYY-MM-DD if daily")
    estimate_stage: Optional[str] = Field(
        default="Final", description="Final | Target | Provisional | Revised"
    )

    @field_validator("year")
    @classmethod
    def validate_year_format(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v = v.strip()
        # Normalize 4-digit spans like 2024-2025 -> 2024-25
        m = re.match(r"^(\d{4})\s*[-/]\s*(\d{2,4})$", v)
        if m:
            y1, y2 = m.group(1), m.group(2)
            return f"{y1}-{y2[-2:]}"
        if re.match(r"^\d{4}$", v):
            return v
        raise ValueError(f"Invalid agricultural year format: {v!r}")


class SourceRecord(BaseModel):
    """Catalog entry in `sources` collection."""

    source_id: str
    name: str
    url: str
    source_type: str
    modality: str
    category: str
    assigned_agent: str
    language: str = "en"
    license: str = "OGL-India"
    period_covered: str = ""
    collection_date: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d")
    )


class ExtractionRunRecord(BaseModel):
    """Run telemetry in `extraction_runs` collection (supports Section 6 Automation report)."""

    run_id: str
    source_id: str
    document_id: Optional[str] = None
    extracted_by: str
    agent_version: str = "2.0.0"
    model_used: str = "rule_pipeline+qwen2.5:3b"
    tool_chain: list[str] = Field(default_factory=list)
    started_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    ended_at: Optional[str] = None
    status: Literal["running", "completed", "partial", "failed", "manual_required"] = (
        "running"
    )
    inputs_attempted: int = 1
    inputs_completed_automatically: int = 0
    records_extracted: int = 0
    records_valid: int = 0
    records_rejected: int = 0
    retries: int = 0
    unnecessary_calls: int = 0
    manual_interventions: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class RawDocumentRecord(BaseModel):
    """Raw snapshot in `documents` collection."""

    document_id: str
    source_id: str
    run_id: str
    url: str
    local_copy_path: Optional[str] = None
    source_type: str
    language: str = "en"
    page_number: int = 1
    sheet_or_table_id: Optional[str] = None
    raw_text: str
    sha256: str
    extraction_method: str
    extracted_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class ProvenanceFactBase(BaseModel):
    """Mandatory Phase 2 Section 7 envelope shared by all domain fact records."""

    record_hash: str = ""
    source_id: str
    source_type: str
    document_id: str
    secondary_document_id: Optional[str] = Field(
        default=None,
        description="Companion document_id when Area and Production tables are merged into one combined record",
    )
    run_id: str
    extracted_by: str
    source_location: SourceLocation
    crop_id: Optional[str] = None
    crop_name: Optional[str] = None
    district_id: str
    district_name: str
    district_lgd_code: Optional[int] = Field(
        default=None, description="Official Local Government Directory (LGD) code for HP district"
    )
    time: TimeDimension
    unit: str
    raw_value: Optional[str] = None
    raw_unit: Optional[str] = None
    missing_reason: Optional[str] = None
    validation_status: Literal["valid", "warning", "rejected"] = "valid"
    validation_notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def populate_lgd_code(self) -> "ProvenanceFactBase":
        if self.district_lgd_code is None and self.district_id:
            from schema.gazetteer import get_lgd_code
            self.district_lgd_code = get_lgd_code(self.district_id) or get_lgd_code(self.district_name)
        return self


class CropProductionRecord(ProvenanceFactBase):
    """Record in `crop_production` collection (Agent A output)."""

    area_ha: Optional[float] = None
    production_mt: Optional[float] = None
    yield_mt_per_ha: Optional[float] = None
    derived_yield: bool = False
    metric_scope: Literal["area", "production", "yield", "combined"] = "combined"

    @model_validator(mode="after")
    def validate_and_derive(self) -> "CropProductionRecord":
        # 1. Negative check
        for field_name in ("area_ha", "production_mt", "yield_mt_per_ha"):
            val = getattr(self, field_name)
            if val is not None and val < 0:
                self.validation_status = "rejected"
                self.validation_notes.append(f"{field_name} cannot be negative ({val})")

        # 2. Derive yield if both area_ha and production_mt exist
        if (
            self.area_ha is not None
            and self.area_ha > 0
            and self.production_mt is not None
            and self.production_mt >= 0
            and self.yield_mt_per_ha is None
        ):
            self.yield_mt_per_ha = round(self.production_mt / self.area_ha, 4)
            self.derived_yield = True

        # 3. Yield sanity check for HP crops
        if self.yield_mt_per_ha is not None and self.yield_mt_per_ha > 150.0:
            self.validation_status = "warning"
            self.validation_notes.append(
                f"Unusually high yield_mt_per_ha={self.yield_mt_per_ha} (>150 MT/ha)"
            )

        # 4. Missing-value check
        if (
            self.area_ha is None
            and self.production_mt is None
            and self.yield_mt_per_ha is None
            and not self.missing_reason
        ):
            self.missing_reason = "not_reported_in_source"

        # 5. Deterministic record hash (shared across companion area & production tables)
        if not self.record_hash:
            self.record_hash = compute_record_hash(
                self.source_id,
                "crop_production",
                self.crop_id,
                self.district_id,
                self.time.year,
                self.time.season,
                self.time.estimate_stage,
            )
        return self


class TradeExportRecord(ProvenanceFactBase):
    """Record in `trade_exports` collection (APEDA output via Agent A)."""

    destination_country: str = "World (Total)"
    quantity_mt: Optional[float] = None
    value_inr_lakhs: Optional[float] = None
    value_usd_million: Optional[float] = None

    @model_validator(mode="after")
    def finalize_hash(self) -> "TradeExportRecord":
        if not self.record_hash:
            self.record_hash = compute_record_hash(
                self.source_id,
                "trade_exports",
                self.crop_id,
                self.district_id,
                self.time.year,
                self.destination_country,
            )
        return self


# ---------------------------------------------------------------------------
# Agent B Domain Models (Owner: Bhavya Singh — Model Lead)
# ---------------------------------------------------------------------------


class AdvisoryRecord(ProvenanceFactBase):
    """Record in `advisories` collection (Agent B output).

    Captures growth-stage-specific pest/disease management advisories from
    eUdyan Apple Spray Schedule, CSKHPKV Package of Practices, ICAR-CPRI
    bulletins, and IMD Shimla Agro-Met advisories.
    """

    advisory_type: Literal[
        "spray_schedule",
        "package_of_practices",
        "agro_advisory",
        "weather_alert",
        "variety_recommendation",
        "fertilizer",
        "other",
    ] = "other"
    growth_stage: Optional[str] = Field(
        default=None,
        description="Phenological stage e.g. 'Dormant', 'Pink Bud', 'Petal Fall', 'Fruit Set'",
    )
    pest_disease_target: Optional[str] = Field(
        default=None,
        description="Target pest or disease e.g. 'Apple Scab', 'Woolly Apple Aphid', 'Fire Blight'",
    )
    chemical_name: Optional[str] = Field(
        default=None, description="Active ingredient or trade name of recommended chemical"
    )
    dosage: Optional[str] = Field(
        default=None, description="Recommended dosage e.g. '2 ml/litre water', '3 kg/ha'"
    )
    timing: Optional[str] = Field(
        default=None,
        description="Application window e.g. 'March–April', 'Before rain', '7–10 days interval'",
    )
    advisory_text: Optional[str] = Field(
        default=None, description="Full translated/original advisory prose"
    )
    language_original: str = Field(
        default="en", description="Original language of advisory (en | hi | en+hi)"
    )
    translated_from_hindi: bool = False

    @model_validator(mode="after")
    def finalize_hash(self) -> "AdvisoryRecord":
        if not self.record_hash:
            self.record_hash = compute_record_hash(
                self.source_id,
                "advisories",
                self.crop_id,
                self.district_id,
                self.time.year,
                self.advisory_type,
                self.growth_stage or "",
                self.pest_disease_target or "",
                self.chemical_name or "",
            )
        return self


class VarietyRegistryRecord(ProvenanceFactBase):
    """Record in `variety_registry` collection (Agent B output).

    Captures officially released crop variety metadata from CSKHPKV Package of
    Practices and ICAR-CPRI Shimla Potato Varieties bulletin.
    """

    variety_name: str = Field(
        description="Official variety name e.g. 'Kufri Jyoti', 'Kufri Himani'"
    )
    release_year: Optional[int] = Field(
        default=None, description="ICAR/SAU release year (4-digit integer)"
    )
    yield_t_per_ha: Optional[float] = Field(
        default=None,
        description="Expected yield in tonnes per hectare under recommended conditions",
    )
    maturity_days: Optional[int] = Field(
        default=None, description="Days to maturity from planting"
    )
    disease_resistance: Optional[str] = Field(
        default=None,
        description="Comma-separated list of diseases the variety is resistant to",
    )
    recommended_districts: list[str] = Field(
        default_factory=list,
        description="List of canonical HP district_ids where variety is recommended",
    )
    seed_rate_kg_per_ha: Optional[float] = Field(
        default=None, description="Recommended seed rate in kg/ha"
    )
    sowing_season: Optional[str] = Field(
        default=None,
        description="Primary sowing season e.g. 'Spring (Jan–Feb)', 'Autumn (Sep–Oct)'",
    )
    special_attributes: Optional[str] = Field(
        default=None,
        description="Notable traits e.g. 'High starch', 'Table purpose', 'Processing'",
    )

    @model_validator(mode="after")
    def finalize_hash(self) -> "VarietyRegistryRecord":
        if not self.record_hash:
            self.record_hash = compute_record_hash(
                self.source_id,
                "variety_registry",
                self.crop_id,
                self.variety_name,
                str(self.release_year or ""),
            )
        return self


class SeedCatalogueRecord(ProvenanceFactBase):
    """Record in `seed_catalogue` collection (Agent B output).

    Captures certified seed availability from NSC India (National Seeds Corporation)
    seed catalogue: variety, grade, quantity, price, and availability window.
    """

    variety_name: Optional[str] = Field(
        default=None, description="Seed variety name as listed in catalogue"
    )
    seed_class: Optional[str] = Field(
        default=None,
        description=(
            "Seed certification class: 'Breeder' | 'Foundation' | 'Certified' | 'Truthfully Labeled'"
        ),
    )
    seed_grade: Optional[str] = Field(
        default=None, description="Quality grade designation e.g. 'A', 'B', 'TL'"
    )
    available_quantity_qtl: Optional[float] = Field(
        default=None, description="Available quantity in quintals"
    )
    price_per_qtl_inr: Optional[float] = Field(
        default=None, description="Price per quintal in INR"
    )
    availability_season: Optional[str] = Field(
        default=None,
        description="Season for which seed is available e.g. 'Rabi 2024-25'",
    )
    depot_state: Optional[str] = Field(
        default=None, description="State of NSC depot holding the seed stock"
    )

    @model_validator(mode="after")
    def finalize_hash(self) -> "SeedCatalogueRecord":
        if not self.record_hash:
            self.record_hash = compute_record_hash(
                self.source_id,
                "seed_catalogue",
                self.crop_id,
                self.variety_name or "",
                self.seed_class or "",
                self.time.year or "",
                self.depot_state or "",
            )
        return self


class WeatherRecord(ProvenanceFactBase):
    """Record in `weather` collection (Agent B output).

    Captures district-level climatological normals and agro-met advisories from
    IMD Shimla — both the English CLI PDF and the Hindi Agro-Advisory Bulletin.
    """

    parameter: Literal[
        "max_temp_c",
        "min_temp_c",
        "rainfall_mm",
        "humidity_pct",
        "wind_speed_kmph",
        "sunshine_hrs",
        "frost_days",
        "fog_days",
        "agro_advisory",
    ] = "agro_advisory"
    max_temp_c: Optional[float] = Field(
        default=None, description="Maximum temperature in degrees Celsius"
    )
    min_temp_c: Optional[float] = Field(
        default=None, description="Minimum temperature in degrees Celsius"
    )
    rainfall_mm: Optional[float] = Field(
        default=None, description="Rainfall in millimetres"
    )
    humidity_pct: Optional[float] = Field(
        default=None, description="Relative humidity as percentage"
    )
    wind_speed_kmph: Optional[float] = Field(
        default=None, description="Wind speed in km/h"
    )
    frost_alert: bool = Field(
        default=False,
        description="True if frost is forecast or historically observed in period",
    )
    advisory_text: Optional[str] = Field(
        default=None,
        description=(
            "English text of agro-met advisory (translated from Hindi if applicable)"
        ),
    )
    advisory_text_hi: Optional[str] = Field(
        default=None,
        description="Original Hindi advisory text preserved for provenance",
    )
    translated_from_hindi: bool = False
    month: Optional[str] = Field(
        default=None,
        description="Month abbreviation e.g. 'Jan', 'Feb', or 'Annual'",
    )

    @model_validator(mode="after")
    def finalize_hash(self) -> "WeatherRecord":
        # Validate temperature logic
        if (
            self.max_temp_c is not None
            and self.min_temp_c is not None
            and self.max_temp_c < self.min_temp_c
        ):
            self.validation_status = "warning"
            self.validation_notes.append(
                f"max_temp_c ({self.max_temp_c}) < min_temp_c ({self.min_temp_c})"
            )
        if not self.record_hash:
            self.record_hash = compute_record_hash(
                self.source_id,
                "weather",
                self.district_id,
                self.time.year or "",
                self.month or "",
                self.parameter,
            )
        return self


# ---------------------------------------------------------------------------
# Phase 3 Dynamic Portal Models (Agent C)
# ---------------------------------------------------------------------------


class MarketPriceRecord(ProvenanceFactBase):
    """District/mandi aggregate price observation from Agmarknet or eNAM."""

    market_name: str
    variety_grade: Optional[str] = None
    arrival_date: Optional[str] = None
    arrival_qty_mt: Optional[float] = None
    min_price_inr_per_qtl: Optional[float] = None
    max_price_inr_per_qtl: Optional[float] = None
    modal_price_inr_per_qtl: Optional[float] = None

    @model_validator(mode="after")
    def validate_price_range(self) -> "MarketPriceRecord":
        numeric = (self.arrival_qty_mt, self.min_price_inr_per_qtl,
                   self.max_price_inr_per_qtl, self.modal_price_inr_per_qtl)
        if any(v is not None and v < 0 for v in numeric):
            self.validation_status = "rejected"
            self.validation_notes.append("price and arrival values cannot be negative")
        if (self.min_price_inr_per_qtl is not None and self.max_price_inr_per_qtl is not None
                and self.min_price_inr_per_qtl > self.max_price_inr_per_qtl):
            self.validation_status = "warning"
            self.validation_notes.append("minimum price exceeds maximum price")
        if not self.record_hash:
            self.record_hash = compute_record_hash(
                self.source_id, "market_prices", self.market_name, self.crop_id,
                self.district_id, self.arrival_date or self.time.year or "",
                self.variety_grade or "",
            )
        return self


class StorageFacilityRecord(ProvenanceFactBase):
    """Aggregate HPMC/partner storage or packhouse capacity; never farmer-level data."""

    facility_name: str
    facility_type: Literal[
        "cold_storage", "ca_store", "packhouse", "grading_line", "processing_plant"
    ] = "cold_storage"
    operator_agency: str = "HPMC"
    capacity_mt: Optional[float] = None
    utilization_mt: Optional[float] = None
    commodities_stored: Optional[str] = None

    @model_validator(mode="after")
    def validate_capacity(self) -> "StorageFacilityRecord":
        if any(v is not None and v < 0 for v in (self.capacity_mt, self.utilization_mt)):
            self.validation_status = "rejected"
            self.validation_notes.append("storage capacity cannot be negative")
        if (self.capacity_mt is not None and self.utilization_mt is not None
                and self.utilization_mt > self.capacity_mt):
            self.validation_status = "warning"
            self.validation_notes.append("utilization exceeds stated capacity")
        if not self.record_hash:
            self.record_hash = compute_record_hash(
                self.source_id, "storage_facilities", self.facility_name,
                self.district_id, self.facility_type,
            )
        return self


class CropInsuranceRecord(ProvenanceFactBase):
    """District-season PMFBY/RWBCIS aggregate, intentionally excluding PII."""

    scheme_name: Literal["PMFBY", "RWBCIS"] = "PMFBY"
    farmers_covered_count: Optional[int] = None
    insured_area_ha: Optional[float] = None
    sum_insured_inr_lakhs: Optional[float] = None
    gross_premium_inr_lakhs: Optional[float] = None
    claims_paid_inr_lakhs: Optional[float] = None

    @model_validator(mode="after")
    def validate_aggregate(self) -> "CropInsuranceRecord":
        values = (self.farmers_covered_count, self.insured_area_ha,
                  self.sum_insured_inr_lakhs, self.gross_premium_inr_lakhs,
                  self.claims_paid_inr_lakhs)
        if any(v is not None and v < 0 for v in values):
            self.validation_status = "rejected"
            self.validation_notes.append("insurance aggregate values cannot be negative")
        if not self.record_hash:
            self.record_hash = compute_record_hash(
                self.source_id, "crop_insurance", self.scheme_name,
                self.district_id, self.time.year or "", self.time.season,
            )
        return self


# MongoDB $jsonSchema validator for crop_production collection
CROP_PRODUCTION_JSON_SCHEMA: dict[str, Any] = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": [
            "record_hash",
            "source_id",
            "source_type",
            "document_id",
            "run_id",
            "extracted_by",
            "source_location",
            "crop_id",
            "district_id",
            "time",
            "unit",
            "validation_status",
        ],
        "properties": {
            "record_hash": {"bsonType": "string"},
            "source_id": {"bsonType": "string"},
            "source_type": {"bsonType": "string"},
            "document_id": {"bsonType": "string"},
            "run_id": {"bsonType": "string"},
            "extracted_by": {"bsonType": "string"},
            "crop_id": {"bsonType": ["string", "null"]},
            "district_id": {"bsonType": "string"},
            "unit": {"bsonType": "string"},
            "area_ha": {"bsonType": ["double", "int", "null"]},
            "production_mt": {"bsonType": ["double", "int", "null"]},
            "yield_mt_per_ha": {"bsonType": ["double", "int", "null"]},
            "validation_status": {
                "enum": ["valid", "warning", "rejected"]
            },
        },
    }
}
