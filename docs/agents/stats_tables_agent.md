# Agent Card: `stats_tables_agent` (Agent A — Statistical Tables Agent)

## 1. Overview & Owner
- **Agent Identifier:** `stats_tables_agent` (`StatisticalTablesAgent`)
- **Implementation File:** [`agents/stats_tables/agent.py`](../../agents/stats_tables/agent.py)
- **Supporting Tool Module:** [`tools/table_extractor/core.py`](../../tools/table_extractor/core.py)
- **Primary Owner:** Ayush Chauhan (Data & Schema Lead)

## 2. Assigned Data Sources (5 Sources, 31 Corpus Files)
| Source ID | Source Name | Modality & Formats (31 Corpus Files) | Target Collection | Status |
|---|---|---|---|---|
| `hp_agri_production` | HP Dept. of Agriculture — Area & Production (Field Crops + AAR 2024–25) | Devanagari Hindi HTML tables (`production_hi.html`), Bilingual PDFs (`Stat_abstract`), 62-page Scanned PDF (`AAR-2024-25.pdf`) | `crop_production` | `done` |
| `eudyan_hp_stats` | eUdyan HP — Horticulture Statistical Data at a Glance | 7 Multi-column PDFs (`2021-22` to `2025-26`) + 16 Multi-table Excel workbooks (`dw-area`, `data-eudyan-production`, `group-wise-data`, `mushroom`, and all 12 district `.xlsx` workbooks) | `crop_production` | `done` |
| `nhb_statistics` | National Horticulture Board (NHB) — HP State Horticulture Series | Structured CSV (`hp_horticulture_nhb.csv`), static HTML (`statistics.html`), + ASP.NET portal shell (`rptProduction.html`) | `crop_production` | `done` |
| `upag_portal` | UPAg — Unified Portal for Agricultural Statistics (HP Series) | Structured CSV table (`hp_upag_series.csv`) | `crop_production` | `done` |
| `apeda_exports` | APEDA AgriXchange — HP Fresh Fruits & Walnuts Export Statistics | Structured CSV (`hp_exports.csv`) + ASP.NET portal shell (`agriexchange.html`) | `trade_exports` | `done` |

## 3. Core Responsibilities
1. **Generalized Modality-Specific Table Extraction:** Detects whether an input is a machine-readable multi-district or single-district PDF, a zero-text scanned PDF (`requires_ocr=True`), a multi-table/group/district Excel workbook (`.xlsx`), a Hindi/English HTML table (`.html`), an ASP.NET `__VIEWSTATE` portal query shell (`is_portal_shell=True` -> `status="manual_required"`), or a flexible-header CSV (`.csv`), and dispatches the appropriate parser without filename hardcoding.
2. **Dynamic Scanned Table Discovery & Coordinate GPU OCR:** Screens scanned PDFs at 72 DPI for horizontal/vertical ruling-line intersections (`discover_scanned_table_pages`), runs 220-DPI GPU `EasyOCR(['hi', 'en'])` (`extract_scanned_ocr_tables` — zero hardcoded crop/value lists), clusters bounding boxes into rows/columns, tags `संभावित` columns as `Provisional`, and scales `'000 Ha` / `'000 MT`.
3. **Gazetteer-Guided Broken Header Repair:** Repairs horizontally split PDF column headers (`["Hamirpu", "rKangra"]` -> `["Hamirpur", "Kangra"]` across any HP district pair) and vertically split 2-row Excel headers (`"Kinn-"` + `"aur"` -> `"Kinnaur"`).
4. **Bilingual Composite Cell Decomposition & Handoff to Agent E:** Decomposes Hindi composite seasonal cells (`"10.13 (खरीफ 0.724 + रबी 9.404)"`) into `Annual`, `Kharif`, and `Rabi` observations and passes cell-level provenance (`page`, `table_id`, `sheet_name`, `row_index`, `col_header`, `raw_cell_text`) to `NormalizerValidatorLoaderAgent` (`normalizer_validator_loader`).

## 4. Inputs & Outputs
- **Inputs:** `document_id`, `source_id`, `url`, `local_path` (`.pdf`, `.xlsx`, `.html`, or `.csv`).
- **Outputs:**
  - 5-step execution trace (`1_source_input`, `2_agent_decision`, `3_tool_invocation`, `4_tool_result`, `5_extracted_and_normalized_output`).
  - Validated `CropProductionRecord` rows in `crop_production` (**17,764 records** across **68 canonical HP crops**) and `TradeExportRecord` rows in `trade_exports` (**10 records**).
  - Provenance records in `documents` and `extraction_runs`.

## 5. Model vs. Fixed Code Boundary
- **Fixed Deterministic Code:** File inspection (`inspect_scanned_pdf`), 72-DPI ruling-line grid detection, coordinate-based PDF table extraction (`pdfplumber`), Excel multi-block segmentation (`openpyxl`), regex decomposition of Hindi composite seasonal cells, and arithmetic unit conversion.
- **Model / Hybrid Layer:** GPU `EasyOCR(['hi', 'en'])` bounding-box recognition + Hindi phrase/glossary translation (`tools.translator`) for scanned Hindi reports (`AAR-2024-25.pdf`), and `RapidFuzz` token-ratio entity linking (`schema/gazetteer.py`).

## 6. Known Limitations & Edge Cases
- **ASP.NET `__VIEWSTATE` Portal Shells:** Static HTML snapshots of interactive query forms (`nhb/rptProduction.html`, `apeda/agriexchange.html`) contain 0 data rows and are honestly flagged `status = "manual_required"` while their companion CSV exports populate the database.
- **Borderless Low-Contrast Scans:** Dynamic page screening prioritizes ruled/boxed tables on multi-decade reports (`> 10` pages); borderless whitespace-aligned tables in long scanned reports may require full-document OCR.
