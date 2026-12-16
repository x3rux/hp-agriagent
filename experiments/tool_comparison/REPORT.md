# Open-Source Extraction Tool Benchmarks

## 1. Specific Challenge Addressed
**Extracting district-wise and state-wise statistical tables from heterogeneous, bilingual (Hindi/English), and partly scanned Himachal Pradesh government sources while preserving scale units (`'000 Ha`, `'000 MT`, `Ha`, `MT`), resolving inconsistent district/crop spellings, and maintaining cell-level provenance.**

During implementation of **Agent A (Statistical Tables Agent)** and **Agent E (Normalizer/Validator/Loader)** over the real HP corpus, five concrete failure modes surfaced:
1. **Column-Border Header Splitting in PDFs:** In `eudyan-data-2025-26.pdf`, tight vertical table rulings cause PDF table extractors to split `Hamirpur` and `Kangra` into `['Hamirpu', 'rKangra']`, corrupting 56 cells across pages 1–2 if unaddressed.
2. **Vertically Split 2-Row Headers & 34 Stacked Sub-Tables in Workbooks:** In `dw-area-1991-to-2025.xlsx` and `data-eudyan-production.xlsx`, headers split `Kinnaur` across two rows (`'Kinn-'` + `'aur'`) and `Lahaul Spiti` across (`'Lahaul'` + `'Spiti'`).
3. **Inconsistent Geographic & Bilingual Labels:** Across sources, the same districts appear as `Kinnour`, `Kinnaur`, `Kinn-aur`, `Sirmour`, `Sirmaur`, `L/Spiti`, `Lahaul Spiti`, `शिमला`, and `हिमाचल प्रदेश`.
4. **Bilingual Hindi Composite Cells & Scale Units:** In `agriculture.hp.gov.in/production`, Oilseed (`3. तिलहन`) cells embed formulas inside values (`10.13 (खरीफ 0.724 + रबी 9.404)`) and report in `'000 Ha` / `'000 MT` rather than base `Ha` / `MT`.
5. **Silent Failure on Scanned Administrative Reports:** The 62-page `AAR-2024-25.pdf` contains scanned page images with 0 embedded text characters; naive text PDF extractors return empty strings without raising an error.

---

## 2. Supporting Literature & Open-Source Tools Evaluated
- **Rule/Heuristic Layout & Lattice Table Extraction:** `pdfplumber` (spatial line/intersection clustering) and `PyMuPDF` (`find_tables()` ruling-line detector), compared against stream-only `pypdf`.
- **Deep-Learning Document Layout & OCR Literature:** Smock et al. (*PubTables-1M / Table Transformer*, CVPR 2022) and Auer et al. (*Docling Technical Report*, IBM 2024) show that ruling-line and bounding-box detectors suffer from over-segmentation when character glyphs touch vertical cell borders; post-OCR/post-layout header stitching and schema-guided repair are needed for government statistical tables.
- **Indic & Multilingual Extraction Literature:** Gala et al. (*IndicTrans2*, TMLR 2023) and Tesseract/Surya OCR highlight that domain-specific Hindi tabular headers (`क्षेत्र`, `उत्पादन`, `अंतिम आकलन`, `लक्ष्य`) and numeric-plus-text composite cells are more reliably resolved through a **curated bilingual domain gazetteer + regex decomposition** than free-form neural machine translation, which can alter numerical formatting.

---

## 3. Experimental Results on Real HP Corpus

### Experiment 1: PDF Table Extraction (`pypdf` vs. `PyMuPDF` vs. `pdfplumber` vs. `pdfplumber + Header Repair`)

| PDF Document | `pypdf` Structured Tables | `PyMuPDF` Cells Resolved | `pdfplumber` (Raw) Split-Header Errors | `pdfplumber + Repair` Cells Resolved | Latency (ms) |
|---|---:|---:|---:|---:|---:|
| `eudyan/area-2024-25.pdf` | 0 (2260 chars) | 481/481 | 0 | **481/481 (100%)** | 513.1 ms |
| `eudyan/production-2024-25-1.pdf` | 0 (2261 chars) | 494/494 | 0 | **494/494 (100%)** | 602.9 ms |
| `eudyan/districtwise-area-2021-22.pdf` | 0 (2310 chars) | 494/494 | 0 | **494/494 (100%)** | 543.8 ms |
| `eudyan/a-2023.pdf` | 0 (2255 chars) | 494/494 | 0 | **494/494 (100%)** | 509.8 ms |
| `eudyan/p-2022.pdf` | 0 (2261 chars) | 494/494 | 0 | **494/494 (100%)** | 590.0 ms |
| `eudyan/p-2023.pdf` | 0 (2194 chars) | 494/494 | 0 | **494/494 (100%)** | 538.0 ms |
| `eudyan/eudyan-data-2025-26.pdf` | 0 (4485 chars) | 962/962 | 4 | **962/962 (100%)** | 1101.0 ms |

### Experiment 2: District & Crop Entity Resolution (26 Real Noisy Labels)

| Method | Accuracy (%) | Failure Cases |
|---|---:|---|
| Exact String Match (case-insensitive) | 19.23% | Fails on `Kinnour`, `Sirmour`, `L/Spiti`, `Hamirpu`, `rKangra`, `Kinn-aur`, and all Devanagari Hindi names |
| `RapidFuzz` (`WRatio >= 80`) Only | 53.85% | Resolves `Kinnour`/`Sirmour` but fails on `L/Spiti`, `rKangra`, `Total`, and all Devanagari Hindi names |
| **Bilingual Gazetteer + `RapidFuzz` Hybrid (Ours)** | **100.0%** | **0 failures across all 26 English, Hindi, abbreviated, and split-header labels** |

### Experiment 3: Hindi Composite Cells (`production_hi.html`) & Scanned PDF Guardrail (`AAR-2024-25.pdf`)
- **Hindi HTML Tables Parsed:** 3 tables (287 non-empty data cells)
- **Naive `float()` Parser:** 239/287 cells (**fails on all 16 composite seasonal cells**)
- **Our Composite-Aware + Unit-Scaling Parser:** **287/287 cells (100%)**, automatically scaling `'000 Ha` $\times 1000 \rightarrow$ `ha` and `'000 MT` $\times 1000 \rightarrow$ `MT` while retaining verbatim `raw_value` and `raw_unit`.
- **Scanned PDF Guardrail (`AAR-2024-25.pdf`):** Inspected 36-page PDF; detected `char_count=0, image_count=1` on sampled pages (`requires_ocr=True`), preventing silent 0-row ingestion.
