"""Agent E: Normalizer, Validator & Database Loader Agent (Owner: Ayush Chauhan).

Responsibilities:
1. Canonicalize district names (English, Devanagari Hindi, and split-column variants like
   `['Hamirpu', 'rKangra']`, `'L/Spiti'`, `'Kinnour'`, `'Sirmour'`) via `schema.gazetteer`
   and attach official HP Local Government Directory (`district_lgd_code`) codes.
2. Canonicalize crop names across 68 HP fruit, field-crop, vegetable, and group entries
   via `schema.gazetteer` — while allowing `crop_id=None` with explicit `missing_reason`
   on pure meteorological `weather` observations and crop-agnostic advisories (Fix #10).
3. Convert raw units (`'000 Ha` -> `ha`, `'000 MT` -> `MT`, `Qtl` -> `MT`, `Lakh Ha` -> `ha`)
   while preserving `raw_value` and `raw_unit` for provenance auditability.
4. Pair matching `area` and `production` observations for the same
   `(source_id, crop_id, district_id, year, season, estimate_stage)` and automatically derive
   `yield_mt_per_ha = round(production_mt / area_ha, 4)`.
5. Validate every record from both Agent A (`CropProductionRecord`, `TradeExportRecord`)
   and Agent B (`AdvisoryRecord`, `VarietyRegistryRecord`, `SeedCatalogueRecord`,
   `WeatherRecord`) via Pydantic v2 and idempotently upsert into MongoDB (Fix #9).
"""

from __future__ import annotations

import re
from typing import Any, Optional

from schema.gazetteer import get_lgd_code, normalize_unit, resolve_crop, resolve_district
from schema.models import (
    AdvisoryRecord,
    CropProductionRecord,
    SeedCatalogueRecord,
    SourceLocation,
    TimeDimension,
    TradeExportRecord,
    VarietyRegistryRecord,
    WeatherRecord,
    MarketPriceRecord,
    StorageFacilityRecord,
    CropInsuranceRecord,
)
from tools.mongodb.core import upsert_records


def _safe_float(v: Any) -> Optional[float]:
    if v is None:
        return None
    try:
        return float(str(v).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def _safe_int(v: Any) -> Optional[int]:
    if v is None:
        return None
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (ValueError, TypeError):
        return None


class NormalizerValidatorLoaderAgent:
    """Shared Normalizer, Validator, and MongoDB Loader (Agent E) for both Agent A and Agent B."""

    agent_name = "normalizer_validator_loader"
    agent_version = "2.1.0"

    def process_and_load(
        self,
        raw_observations: list[dict[str, Any]],
        *,
        source_id: str,
        source_type: str,
        document_id: str,
        run_id: str,
        extracted_by: str,
        source_url: str,
        merge_area_production: bool = True,
    ) -> dict[str, Any]:
        """Normalize, validate, merge paired area/production metrics, and load Agent A records."""
        prod_candidates: dict[tuple[Any, ...], dict[str, Any]] = {}
        trade_records: list[dict[str, Any]] = []
        unresolved_districts: list[str] = []
        unresolved_crops: list[str] = []
        rejected_records: list[dict[str, Any]] = []

        for obs in raw_observations:
            raw_d_str = str(obs.get("raw_district", "")).strip()
            dist = resolve_district(raw_d_str)
            if not dist:
                if raw_d_str and not raw_d_str.isdigit():
                    unresolved_districts.append(raw_d_str)
                continue

            raw_c_str = str(obs.get("raw_crop", "")).strip()
            crop = resolve_crop(raw_c_str)
            if not crop:
                if raw_c_str and not raw_c_str.isdigit():
                    unresolved_crops.append(raw_c_str)
                continue

            loc = SourceLocation(
                url=source_url,
                page=obs.get("page", 1),
                table_id=obs.get("table_id"),
                row_index=obs.get("row_index"),
                col_header=obs.get("col_header"),
                raw_cell_text=obs.get("raw_value"),
            )
            t_dim = TimeDimension(
                year=obs.get("year"),
                season=obs.get("season", crop.get("default_season", "Annual")),
                estimate_stage=obs.get("estimate_stage", "Final"),
            )

            # Trade export observations (APEDA)
            if obs.get("domain") == "trade_exports":
                rec = TradeExportRecord(
                    source_id=source_id,
                    source_type=source_type,
                    document_id=document_id,
                    run_id=run_id,
                    extracted_by=extracted_by,
                    source_location=loc,
                    crop_id=crop["crop_id"],
                    crop_name=crop["name_en"],
                    district_id=dist["district_id"],
                    district_name=dist["name_en"],
                    time=t_dim,
                    destination_country=obs.get("destination_country", "World"),
                    quantity_mt=obs.get("quantity_mt"),
                    value_inr_lakhs=obs.get("value_inr_lakhs"),
                    unit="MT",
                    raw_value=obs.get("raw_value"),
                    raw_unit=obs.get("raw_unit", "MT"),
                    missing_reason=obs.get("missing_reason"),
                )
                dumped = rec.model_dump()
                if dumped["validation_status"] == "rejected":
                    rejected_records.append(dumped)
                else:
                    trade_records.append(dumped)
                continue

            # Already-combined row (e.g. NHB / UPAg CSV)
            if obs.get("metric") == "combined":
                rec = CropProductionRecord(
                    source_id=source_id,
                    source_type=source_type,
                    document_id=document_id,
                    run_id=run_id,
                    extracted_by=extracted_by,
                    source_location=loc,
                    crop_id=crop["crop_id"],
                    crop_name=crop["name_en"],
                    district_id=dist["district_id"],
                    district_name=dist["name_en"],
                    time=t_dim,
                    metric_scope="combined",
                    area_ha=obs.get("area_ha"),
                    production_mt=obs.get("production_mt"),
                    yield_mt_per_ha=obs.get("yield_mt_per_ha"),
                    unit="ha & MT",
                    raw_value=obs.get("raw_value"),
                    raw_unit=obs.get("raw_unit"),
                    missing_reason=obs.get("missing_reason") or None,
                )
                key = (
                    source_id,
                    crop["crop_id"],
                    dist["district_id"],
                    t_dim.year,
                    t_dim.season,
                    t_dim.estimate_stage,
                )
                prod_candidates[key] = rec.model_dump()
                continue

            # Single-metric observation ('area' or 'production')
            metric = obs.get("metric", "area")
            raw_unit = obs.get("raw_unit", "Hectares" if metric == "area" else "MT")
            base_unit, mult = normalize_unit(raw_unit, metric=metric)
            val = obs.get("value")
            scaled_val = round(val * mult, 4) if val is not None else None

            key = (
                source_id,
                crop["crop_id"],
                dist["district_id"],
                t_dim.year,
                t_dim.season,
                t_dim.estimate_stage,
                "merged" if merge_area_production else f"{metric}_{document_id}",
            )

            existing = prod_candidates.get(key)
            if existing is None:
                entry: dict[str, Any] = {
                    "source_id": source_id,
                    "source_type": source_type,
                    "document_id": document_id,
                    "run_id": run_id,
                    "extracted_by": extracted_by,
                    "source_location": loc.model_dump(),
                    "crop_id": crop["crop_id"],
                    "crop_name": crop["name_en"],
                    "district_id": dist["district_id"],
                    "district_name": dist["name_en"],
                    "time": t_dim.model_dump(),
                    "metric_scope": metric,
                    "area_ha": scaled_val if metric == "area" else None,
                    "production_mt": scaled_val if metric == "production" else None,
                    "yield_mt_per_ha": None,
                    "unit": base_unit,
                    "raw_value": obs.get("raw_value"),
                    "raw_unit": raw_unit,
                    "missing_reason": obs.get("missing_reason"),
                }
                prod_candidates[key] = entry
            else:
                if metric == "area" and existing.get("area_ha") is None:
                    existing["area_ha"] = scaled_val
                elif metric == "production" and existing.get("production_mt") is None:
                    existing["production_mt"] = scaled_val
                if existing.get("area_ha") is not None and existing.get("production_mt") is not None:
                    existing["metric_scope"] = "combined"
                    existing["unit"] = "ha & MT"
                    existing["raw_value"] = f"{existing.get('raw_value')} | {obs.get('raw_value')}"
                    existing["raw_unit"] = f"{existing.get('raw_unit')} | {raw_unit}"
                    ex_loc = dict(existing.get("source_location") or {})
                    ex_loc["raw_cell_text"] = f"{ex_loc.get('raw_cell_text')} | {obs.get('raw_value')}"
                    existing["source_location"] = ex_loc
                    existing["missing_reason"] = None

        valid_prod: list[dict[str, Any]] = []
        for cand in prod_candidates.values():
            try:
                validated = CropProductionRecord(**cand).model_dump()
            except Exception as exc:
                rejected_records.append({**cand, "validation_status": "rejected", "validation_error": str(exc)})
                continue
            if validated["validation_status"] == "rejected":
                rejected_records.append(validated)
            else:
                valid_prod.append(validated)

        db_stats: dict[str, Any] = {}
        if valid_prod:
            db_stats["crop_production"] = upsert_records("crop_production", valid_prod)
        if trade_records:
            db_stats["trade_exports"] = upsert_records("trade_exports", trade_records)

        return {
            "raw_observation_count": len(raw_observations),
            "valid_crop_production_records": len(valid_prod),
            "valid_trade_export_records": len(trade_records),
            "rejected_records": len(rejected_records),
            "unresolved_districts": sorted(set(unresolved_districts)),
            "unresolved_crops": sorted(set(unresolved_crops)),
            "db_upsert_stats": db_stats,
        }

    def normalize_and_load_advisory_records(
        self,
        extracted_records: list[dict[str, Any]],
        *,
        cfg: dict[str, Any],
        document_id: str,
        run_id: str,
        extracted_by: str,
        url: str,
        source_type: str,
        translated_from_hindi: bool = False,
        persist: bool = True,
    ) -> dict[str, Any]:
        """Normalize, validate, and upsert Agent B records across `advisories`, `variety_registry`,
        `seed_catalogue`, and `weather` using the shared Gazetteer + Pydantic v2 schema layer.
        """
        validated_by_collection: dict[str, list[dict[str, Any]]] = {}
        rejected_count = 0
        valid_count = 0
        validation_errors: list[str] = []

        source_id = cfg["source_id"]

        for item in extracted_records:
            item_copy = dict(item)
            collection = item_copy.pop("_collection", "advisories")
            try:
                raw_district = item_copy.get("district", cfg.get("default_district") or "HP_STATE")
                dist = resolve_district(str(raw_district or "HP_STATE")) or {
                    "district_id": "HP_STATE",
                    "name_en": "Himachal Pradesh (State Total)",
                    "lgd_code": 2,
                }
                lgd_code = dist.get("lgd_code") or get_lgd_code(dist["district_id"]) or 2

                # Crop resolution: meteorological weather rows and explicitly crop-agnostic advisories
                # keep crop_id=None with documented missing_reason (Fix #10).
                explicit_crop = item_copy.get("crop", "__MISSING__")
                crop_info: Optional[dict[str, Any]] = None
                missing_reason: Optional[str] = item_copy.get("missing_reason")

                if collection == "weather" and (explicit_crop in ("__MISSING__", None, "")):
                    crop_id = None
                    crop_name = None
                    missing_reason = missing_reason or "not_applicable_meteorological_observation"
                elif explicit_crop is None:
                    crop_id = None
                    crop_name = None
                    missing_reason = missing_reason or "crop_agnostic_advisory"
                else:
                    raw_crop_val = explicit_crop if explicit_crop != "__MISSING__" else cfg.get("default_crop")
                    if raw_crop_val:
                        crop_info = resolve_crop(str(raw_crop_val))
                    if crop_info is None and cfg.get("default_crop") and collection != "weather":
                        crop_info = resolve_crop(str(cfg["default_crop"]))
                    crop_id = crop_info["crop_id"] if crop_info else None
                    crop_name = crop_info["name_en"] if crop_info else None
                    if crop_id is None and not missing_reason:
                        missing_reason = "crop_not_specified_in_source"

                raw_year = str(item_copy.get("year") or cfg.get("period", "2024-25"))
                m_yr = re.search(r"\d{4}(?:-\d{2})?", raw_year)
                year_str = m_yr.group(0) if m_yr else "2024-25"
                time_dim = TimeDimension(year=year_str)

                loc = SourceLocation(
                    url=url,
                    page=int(item_copy.get("page", 1)),
                    table_id=item_copy.get("table_id"),
                    row_index=item_copy.get("row_index"),
                    raw_cell_text=item_copy.get("raw_cell_text") or item_copy.get("advisory_text"),
                )

                item_tr = bool(item_copy.get("translated_from_hindi", translated_from_hindi))
                raw_val = (
                    item_copy.get("raw_value")
                    or item_copy.get("dosage")
                    or item_copy.get("yield_t_per_ha")
                    or item_copy.get("price_per_qtl_inr")
                    or item_copy.get("max_temp_c")
                )

                common: dict[str, Any] = dict(
                    source_id=source_id,
                    source_type=source_type,
                    document_id=document_id,
                    run_id=run_id,
                    extracted_by=extracted_by,
                    source_location=loc,
                    crop_id=crop_id,
                    crop_name=crop_name,
                    district_id=dist["district_id"],
                    district_name=dist["name_en"],
                    district_lgd_code=lgd_code,
                    time=time_dim,
                    unit=str(item_copy.get("unit") or "advisory_unit"),
                    raw_value=str(raw_val) if raw_val is not None else None,
                    raw_unit=str(item_copy.get("raw_unit") or item_copy.get("unit") or "text"),
                    missing_reason=missing_reason,
                )

                built: Optional[dict[str, Any]] = None
                if collection == "advisories":
                    common["unit"] = str(item_copy.get("unit") or "spray_dose")
                    rec = AdvisoryRecord(
                        **common,
                        advisory_type=item_copy.get("advisory_type", "other"),
                        growth_stage=item_copy.get("growth_stage"),
                        pest_disease_target=item_copy.get("pest_disease_target"),
                        chemical_name=item_copy.get("chemical_name"),
                        dosage=item_copy.get("dosage"),
                        timing=item_copy.get("timing"),
                        advisory_text=item_copy.get("advisory_text"),
                        language_original=str(item_copy.get("language_original") or cfg["language"].split("+")[0]),
                        translated_from_hindi=item_tr,
                    )
                    built = rec.model_dump()

                elif collection == "variety_registry":
                    variety_name = item_copy.get("variety_name")
                    if not variety_name:
                        rejected_count += 1
                        continue
                    common["unit"] = "t/ha"
                    rec_v = VarietyRegistryRecord(
                        **common,
                        variety_name=str(variety_name),
                        release_year=_safe_int(item_copy.get("release_year")),
                        yield_t_per_ha=_safe_float(item_copy.get("yield_t_per_ha")),
                        maturity_days=_safe_int(item_copy.get("maturity_days")),
                        disease_resistance=item_copy.get("disease_resistance"),
                        sowing_season=item_copy.get("sowing_season"),
                        special_attributes=item_copy.get("special_attributes"),
                    )
                    built = rec_v.model_dump()

                elif collection == "seed_catalogue":
                    common["unit"] = "Qtl"
                    rec_s = SeedCatalogueRecord(
                        **common,
                        variety_name=item_copy.get("variety_name"),
                        seed_class=item_copy.get("seed_class"),
                        seed_grade=item_copy.get("seed_grade"),
                        available_quantity_qtl=_safe_float(item_copy.get("available_quantity_qtl")),
                        price_per_qtl_inr=_safe_float(item_copy.get("price_per_qtl_inr")),
                        availability_season=item_copy.get("availability_season"),
                        depot_state=item_copy.get("depot_state", "Himachal Pradesh"),
                    )
                    built = rec_s.model_dump()

                elif collection == "weather":
                    parameter = item_copy.get("parameter", "agro_advisory")
                    valid_params = {
                        "max_temp_c", "min_temp_c", "rainfall_mm", "humidity_pct",
                        "wind_speed_kmph", "sunshine_hrs", "frost_days", "fog_days",
                        "agro_advisory",
                    }
                    if parameter not in valid_params:
                        parameter = "agro_advisory"
                    common["unit"] = "°C / mm"
                    rec_w = WeatherRecord(
                        **common,
                        parameter=parameter,  # type: ignore[arg-type]
                        max_temp_c=_safe_float(item_copy.get("max_temp_c")),
                        min_temp_c=_safe_float(item_copy.get("min_temp_c")),
                        rainfall_mm=_safe_float(item_copy.get("rainfall_mm")),
                        frost_alert=bool(item_copy.get("frost_alert", False)),
                        advisory_text=item_copy.get("advisory_text"),
                        advisory_text_hi=item_copy.get("advisory_text_hi"),
                        translated_from_hindi=item_tr,
                        month=item_copy.get("month"),
                    )
                    built = rec_w.model_dump()

                if built is not None:
                    if built.get("validation_status") == "rejected":
                        rejected_count += 1
                    else:
                        validated_by_collection.setdefault(collection, []).append(built)
                        valid_count += 1
            except Exception as exc:
                rejected_count += 1
                validation_errors.append(f"Validation error: {exc}")

        upsert_summaries: dict[str, dict[str, int]] = {}
        for collection, records in validated_by_collection.items():
            upsert_summaries[collection] = upsert_records(collection, records, persist=persist)

        return {
            "records_extracted": len(extracted_records),
            "records_valid": valid_count,
            "records_rejected": rejected_count,
            "upsert_summaries": upsert_summaries,
            "errors": validation_errors,
        }

    def normalize_and_load_portal_records(
        self, extracted_records: list[dict[str, Any]], *, cfg: dict[str, Any],
        document_id: str, run_id: str, extracted_by: str, url: str,
        source_type: str = "dynamic_portal", persist: bool = True,
    ) -> dict[str, Any]:
        """Normalize Agent C records and load the three Phase 3 collections."""
        grouped: dict[str, list[dict[str, Any]]] = {}
        errors: list[str] = []
        for item in extracted_records:
            try:
                collection = str(item.get("_collection", "market_prices"))
                dist = resolve_district(str(item.get("district") or "HP_STATE")) or {
                    "district_id": "HP_STATE", "name_en": "Himachal Pradesh (State Total)", "lgd_code": 2
                }
                crop = resolve_crop(str(item.get("crop"))) if item.get("crop") else None
                year = str(item.get("year") or cfg.get("period", "2024-25"))
                year_match = re.search(r"\d{4}(?:-\d{2})?", year)
                time = TimeDimension(year=year_match.group(0) if year_match else "2024-25", season=item.get("season", "Annual"))
                loc = SourceLocation(url=url, page=item.get("page", 1), sheet_name=item.get("sheet_name"), row_index=item.get("row_index"), raw_cell_text=item.get("raw_cell_text"))
                common = dict(source_id=cfg["source_id"], source_type=source_type, document_id=document_id, run_id=run_id, extracted_by=extracted_by, source_location=loc, crop_id=crop["crop_id"] if crop else None, crop_name=crop["name_en"] if crop else None, district_id=dist["district_id"], district_name=dist["name_en"], district_lgd_code=dist.get("lgd_code", 2), time=time, raw_value=item.get("raw_value"), raw_unit=item.get("raw_unit"), missing_reason=item.get("missing_reason"))
                if collection == "market_prices":
                    rec = MarketPriceRecord(**common, unit="INR/Quintal", market_name=str(item["market_name"]), variety_grade=item.get("variety_grade"), arrival_date=item.get("arrival_date"), arrival_qty_mt=_safe_float(item.get("arrival_qty_mt")), min_price_inr_per_qtl=_safe_float(item.get("min_price_inr_per_qtl")), max_price_inr_per_qtl=_safe_float(item.get("max_price_inr_per_qtl")), modal_price_inr_per_qtl=_safe_float(item.get("modal_price_inr_per_qtl")))
                elif collection == "storage_facilities":
                    rec = StorageFacilityRecord(**common, unit="MT", facility_name=str(item["facility_name"]), facility_type=item.get("facility_type", "cold_storage"), operator_agency=item.get("operator_agency", "HPMC"), capacity_mt=_safe_float(item.get("capacity_mt")), utilization_mt=_safe_float(item.get("utilization_mt")), commodities_stored=item.get("commodities_stored"))
                elif collection == "crop_insurance":
                    rec = CropInsuranceRecord(**common, unit="ha & INR Lakhs", scheme_name=item.get("scheme_name", "PMFBY"), farmers_covered_count=_safe_int(item.get("farmers_covered_count")), insured_area_ha=_safe_float(item.get("insured_area_ha")), sum_insured_inr_lakhs=_safe_float(item.get("sum_insured_inr_lakhs")), gross_premium_inr_lakhs=_safe_float(item.get("gross_premium_inr_lakhs")), claims_paid_inr_lakhs=_safe_float(item.get("claims_paid_inr_lakhs")))
                else:
                    raise ValueError(f"unsupported portal collection: {collection}")
                if rec.validation_status != "rejected":
                    grouped.setdefault(collection, []).append(rec.model_dump())
            except Exception as exc:
                errors.append(str(exc))
        summaries = {name: upsert_records(name, rows, persist=persist) for name, rows in grouped.items()}
        return {"records_extracted": len(extracted_records), "records_valid": sum(map(len, grouped.values())), "records_rejected": len(errors), "upsert_summaries": summaries, "errors": errors}
