# Evaluation Benchmark, Normalization Rules & Evaluator Selection (`eval/README.md`)

## 1. Benchmark Structure & Coverage (`>= 10` Cases per Agent, `44` Total Cases)
- **Input Cases (`eval/cases/`):** **44** source-verified JSON test cases (`case_001.json` – `case_044.json`):
  - **Agent A (`stats_tables_agent`):** **12 cases** (`case_001` – `case_012`), covering English PDF tables (including split-header repair), multi-table Excel workbooks, CSV national/export series, and **Non-English (Devanagari Hindi)** HTML composite cells & scanned OCR PDF tables (`source_group = "hindi_sources"`).
  - **Agent B (`advisory_registry_agent`):** **12 cases** (`case_013` – `case_024`), covering eUdyan Apple Spray Schedule 2026 (`RapidOCR` + digital pages), CSKHPKV Package of Practices, ICAR-CPRI Potato Varieties, NSC Certified Seed Catalogue, and IMD Shimla Climatological Normals + **Hindi Agro-Advisory Bulletin** (`source_group = "hindi_sources"`).
  - **Agent E (`normalizer_agent`):** **10 cases** (`case_025` – `case_030` & `case_037` – `case_040`), covering LGD district/crop entity normalization (`"Kinnour"`, `"Sirmour"`, `"Hazeulnut"`, `"Papaya1"`), `'000 Ha` and `Lakh MT` unit scaling, companion table yield derivation, pure meteorological `crop_id = None` preservation, and negative-area Pydantic rejection.
  - **Agent D (`supervisor_agent`):** **10 cases** (`case_031` – `case_036` & `case_041` – `case_044`), covering unseen file routing (`eval/held_out_surprise/`), secondary manifest document isolation (`doc_hpagri_aar_2024_25`, `doc_imd_shimla_hi`), live fault-injection recovery (`timeout`, `malformed_output`), missing-file escalation (`status = "escalated"`), and `dynamic_portal_agent` graceful fallback (`status = "manual_required"`).
- **Ground-Truth Reference (`eval/reference/`):** **44** matching reference files (`ref_001.json` – `ref_044.json`) containing `expected_tool`, `expected_tool_args`, `expected_trajectory`, and `reference_fields`.
- **Held-Out Unseen Surprise Benchmark (`eval/held_out_surprise/` & `eval/held_out_surprise_key.json`):** **3 unseen files** completely outside `data/corpus/` and `data/manifest.csv` (`surprise_solan_fruit_summary_2023_24.pdf`, `surprise_kullu_orchard_advisory_2025.html`, `surprise_chamba_spice_stats_2023_24.csv`) executed live via `SupervisorAgent.route_file()` during `M5` evaluation (with post-eval non-manifest cleanup so `db/dump/` stays corpus-pure).
- **Human-Labeled Judge Calibration (`eval/judge_calibration.json`):** **12** human-annotated groundedness & hallucination test pairs (8 grounded positive cases, 4 ungrounded/hallucinated negative cases) calibrating our Groundedness Judge (`M10`).

---

## 2. Declared Field Normalization & Match Rules (Protocol Page 4)

Before computing Field-Level Precision, Recall, and Macro F1 (**M3**, **M5**, **M18**), extracted and reference values are compared using the normalized Field Match Rule (`field_matches_protocol` in [`eval/run_eval.py`](run_eval.py)):

1. **String & Unit Normalization:**
   - Trim leading/trailing whitespace, collapse internal whitespace runs, strip trailing punctuation (`.,;:`), and require exact normalized match on `unit` (*a right number paired with a wrong unit counts as wrong*).
2. **Numeric Match & Tolerance:**
   - **Decimal floats (`area_ha`, `production_mt`, `yield_t_per_ha`, `max_temp_c`, `rainfall_mm`, etc.):** Match within **±1% relative tolerance** (`abs(pred - ref) <= max(1e-4, abs(ref) * 0.01)`) after unit standardization (`'000 Ha` -> `ha`, `'000 MT` -> `MT`, `Lakh MT` -> `MT`, `Qtl` -> `MT`).
   - **Integers, Codes, Years, Pages & Booleans (`district_lgd_code`, `release_year`, `maturity_days`, `page`, `frost_alert`, `translated_from_hindi`):** Require **exact match (`==`)**.
3. **District Canonicalization & Official HP LGD Codes (`13` Canonical Entities):**
   - Resolved via [`schema/gazetteer.py`](../schema/gazetteer.py): `HP_BILASPUR` (`15`), `HP_CHAMBA` (`16`), `HP_HAMIRPUR` (`17`), `HP_KANGRA` (`18`), `HP_KINNAUR` (`19`), `HP_KULLU` (`20`), `HP_LAHAUL_SPITI` (`21`), `HP_MANDI` (`22`), `HP_SIRMAUR` (`23`), `HP_SHIMLA` (`24`), `HP_SOLAN` (`25`), `HP_UNA` (`26`), and `HP_STATE` (`2`).
4. **Crop Gazetteer (`68` Canonical HP Crops):**
   - Covers all **12 focus crops** (`Apple`, `Potato`, `Wheat`, `Maize`, `Paddy`, `Tomato`, `Ginger`, `Walnut`, `Plum`, `Pear`, `Mango`, `Mushroom`) plus **56 horticulture fruits, nuts, citrus species, vegetables, spices, and seasonal aggregates** (`Persimmon`, `Pecan Nut`, `Hazelnut`, `Litchi`, `Guava`, `Papaya`, `Strawberry`, `Olive`, `Fig`, `Kinnow`, `Galgal`, `Kagzi Lime`, `Garlic`, `Pea`, `Pulses`, `Oilseeds`, `Total Foodgrains`, etc.) in both English and Devanagari Hindi.

---

## 3. Agentic & Foundry Evaluator Selection Rationale (Protocol Area 5)

| Evaluator / Metric | Selected or Skipped | Implementation in `eval/run_eval.py` | Technical Rationale |
|---|---|---|---|
| **Tool Call Accuracy (`M6`, `M7`)** | **Selected** | Live tool selection & dynamic schema/argument validator (`_validate_tool_args_schema`) | Essential for verifying specialist routing (`extract_eudyan_pdf_tables` vs `translate_document_ocr` vs `extract_html_advisory_tables`) and valid file/schema arguments without cloud API dependencies. |
| **Trajectory Match (`M8`)** | **Selected** | `agentevals` (`create_trajectory_match_evaluator` in `strict` & `superset` modes) + LangSmith `@traceable` | Directly verifies multi-step agent pipelines (`inspect_scanned_pdf` -> `extractor` -> `normalizer_validator_loader` and Supervisor retry/fallback graphs). |
| **Task Adherence / Completion (`M9`, `M11`)** | **Selected** | Schema-valid output + `F1 >= 0.80` + Supervisor fault-recovery completion | Measures whether end-to-end extraction produces usable database-ready records and recovers cleanly from injected faults. |
| **Groundedness (`M10`)** | **Selected** | Calibrated lexical/numeric Groundedness Judge (`12/12 = 1.00` human agreement in `eval/judge_calibration.json`) | Agricultural spray dosages and district production figures require strict numeric/chemical verification against source snippets rather than subjective LLM fluency scoring. |
| **Domain Bonus Evaluators (`B1`, `B2`, `Hindi M3`)** | **Selected** | `unit_and_yield_consistency_evaluator`, `cross_source_district_sum_evaluator`, `hindi_sources` scope | Directly audits agricultural domain invariants (`production / area == yield` and `sum(12 districts) == HP_STATE`) plus Devanagari extraction fidelity. |
| **Fluency / Coherence / Tone (Foundry Chat Evaluators)** | **Skipped** | N/A | HP AgriAgent is a structured ETL & knowledge-base population pipeline outputting typed relational/JSON records rather than open-ended conversational prose. |
| **Content Safety / Hate / Self-Harm (Foundry Safety Evaluators)** | **Skipped** | N/A | Corpus consists exclusively of official government agricultural statistics, seed catalogues, and crop advisories with zero user-generated social text. |

---

## 4. Manual Acquisition Notes & Honest `M12` Accounting
- Two downloaded HTML files in `data/corpus/` (`nhb/rptProduction.html` and `apeda/agriexchange.html`) are interactive ASP.NET `__VIEWSTATE` query forms containing `0` static data rows; their exported data tables are stored alongside them (`hp_horticulture_nhb.csv`, `hp_exports.csv`). During `run.py --all`, Agent A detects `is_portal_shell = True` and logs those 2 shells as `status = "manual_required"`, and `eval/run_eval.py` includes them honestly in the `M12` denominator (`35/37 = 0.9459`).
- Four dynamic JS/API portals (`agmarknet_hp_prices`, `enam_hp_markets`, `hpmc_hp_horti`, `pmfby_hp_insurance`) are ingested via offline snapshots (`DynamicPortalAgent`).

## 5. Running the Evaluation Suite
```bash
# Run full live 44-case + 3-unseen-surprise evaluation and SQLite audits:
python eval/run_eval.py

# Run against an unseen held-out directory & answer key:
python eval/run_eval.py --surprise-dir <path_to_surprise_dir> --surprise-key <path_to_key.json>
```
Outputs:
- `eval/phase2_metrics.csv` (Standard 8-column `Eval.xlsx` format covering **M1–M18** across per-agent, per-source-group, `end_to_end`, and `surprise` scopes + Bonus Evaluators)
- `eval/eval_detailed_report.json`
