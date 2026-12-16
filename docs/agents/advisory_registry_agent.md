# Agent Card: `advisory_registry_agent` (Agent B — Advisory & Registry Document Agent)

## 1. Overview & Owner
- **Agent Identifier:** `advisory_registry_agent` (`AdvisoryRegistryAgent`)
- **Implementation File:** [`agents/advisory_registry/agent.py`](../../agents/advisory_registry/agent.py)
- **Supporting Modules:** [`tools/translator/core.py`](../../tools/translator/core.py), [`agents/normalizer/agent.py`](../../agents/normalizer/agent.py)
- **Primary Owner:** Bhavya Singh (Model & Orchestration Lead)

## 2. Assigned Data Sources (5 Sources, 6 Corpus Documents)
| Source ID | Manifest Document ID(s) | Modality & Formats | Target Collections | Status |
|---|---|---|---|---|
| `eudyan_apple_spray` | `doc_eudyan_apple_spray_2026` | 12-page Hybrid Vector/Outlined PDF (`1699-horti-2026-eng.pdf`) | `advisories` (16 rows) | `done` |
| `cskhpkv_palampur` | `doc_cskhpkv_pop` | Multi-section HTML (`package_of_practices.html`) | `variety_registry` (10 rows), `advisories` (5 rows) | `done` |
| `icar_cpri_shimla` | `doc_icar_cpri_potato` | 64-page Registry PDF (`potato_varieties.pdf`) | `variety_registry` (61 rows) | `done` |
| `nsc_india_seeds` | `doc_nsc_seed_cat` | Bilingual HTML table (`nsc_hp_seed_catalogue_2024_25.html`) | `seed_catalogue` (12 rows) | `done` |
| `imd_shimla_weather` | `doc_imd_shimla`, `doc_imd_shimla_hi` | 83-page English Climatology PDF (`cli_shimla.pdf`) + 19-page Hindi Agro-Advisory PDF (`Agro-Advisory-Service-Bulletin-Hindi.pdf`) | `weather` (14 rows), `advisories` (6 Hindi advisories) | `done` |

## 3. Core Responsibilities
1. **Dynamic Hybrid PDF + Bounding-Box OCR Extraction:** Detects pages where tables are rendered as outlined paths or rasterized images (`len(page_text) < 120`, such as pages 2–5 of `1699-horti-2026-eng.pdf`), invokes `ocr_pdf_page_boxes` (`RapidOCR ONNX`), clusters horizontal stage rows and 4 column bands (`Phenological Stage`, `Target Pest/Disease`, `Chemical Name`, `Dosage per 200L`), and merges them with born-digital text stages from pages 6–12.
2. **Semantic HTML `<th>` Table Mapping:** Inspects `<th>` / header cells dynamically across arbitrary HTML `<table>` elements (zero hardcoded DOM `id` or fixed column index assumptions) to extract variety registries, crop protection advisories, and seed catalogues.
3. **Strict Per-Document Isolation & Bilingual Translation:** Processes `doc_imd_shimla` (parsing Table 1 temperature normals & Table 3 rainfall normals on pp. 81–82 with `crop_id = None` for pure meteorological observations) independently from `doc_imd_shimla_hi` (normalizing legacy Devanagari PDF ligatures and translating Hindi agro-advisories via `tools/translator/core.py`).
4. **Shared Agent E Normalization & Grounded Fallback:** Passes all extracted candidate records through `NormalizerValidatorLoaderAgent.normalize_and_load_advisory_records()` (`normalizer_validator_loader` in `tool_chain`). Never emits fabricated placeholder advisories; optional fields absent in source text remain `None`.

## 4. Inputs & Outputs
- **Inputs:**
  - Single document (`process_document(document_id=..., source_id=..., url=..., local_path=...)`), known `source_id` (`process_source`), or unseen local file (`process_file`), with optional `use_adapter=True` (`--use-adapter`) and `use_llm=True` (`--use-llm`).
- **Outputs:**
  - 5-step execution trace + `error_difficult_case` analysis.
  - Validated records in `variety_registry` (71 rows), `advisories` (27 rows), `weather` (14 rows), and `seed_catalogue` (12 rows).

## 5. Model vs. Fixed Code Boundary
- **Fixed Deterministic Code:** PyMuPDF page text/table scanning, RapidOCR bounding-box coordinate column clustering, semantic `<th>` HTML mapping, CPRI interval midpoint calculation (`"25-30 t/ha"` -> `27.5`), and Agent E Pydantic/LGD normalization.
- **Model Layer:** Disjointly trained **PEFT LoRA adapter** (`models/hp_agri_lora_adapter`, `r=16`, `--use-adapter`), optional `qwen2.5:3b` via Ollama (`--use-llm`), `RapidOCR ONNX`, and Hindi-to-English translation (`tools/translator/core.py`).

## 6. Known Limitations & Edge Cases
- **Large Multi-Page Bulletins:** Full 64–83 page PDFs exceed compact local LLM context windows; Agent B applies structural page filtering (`Year of release`, `Maximum Temperature`, `<120` char OCR trigger) before model/rule extraction.
- **Interval Yields & Dosages:** When varieties report yield intervals (`25-30 t/ha`), the midpoint (`27.5`) is stored in `yield_t_per_ha` while the verbatim range string is preserved in `source_location.raw_cell_text`.
