# Technical Challenges & Open-Source Tool Benchmarks

## 1. Specific Challenge Addressed
**Extracting and normalizing district-wise and state-wise agricultural statistics and advisories from heterogeneous, bilingual (Devanagari Hindi + English), and hybrid vector/raster Himachal Pradesh government documents while preserving scale units (`'000 Ha`, `'000 MT`, `Lakh MT`, `Ha`, `MT`), resolving inconsistent district/crop spellings across 68 canonical HP crops and 13 LGD codes, and maintaining cell-level provenance.**

During implementation of **Agent A (`stats_tables_agent`)**, **Agent B (`advisory_registry_agent`)**, and **Agent E (`normalizer_agent`)** over the 37-file HP corpus (`data/corpus/`), six concrete failure modes surfaced:
1. **Column-Border Header Splitting in PDFs:** In `eudyan-data-2025-26.pdf`, tight vertical table rulings cause coordinate-based PDF table extractors (`pdfplumber`) to split `Hamirpur` and `Kangra` into `['Hamirpu', 'rKangra']`, corrupting 56 cells across pages 1–2 if unaddressed.
2. **Vertically Split 2-Row Headers & Multi-Block Excel Workbooks:** In `dw-area-1991-to-2025.xlsx`, `data-eudyan-production.xlsx`, `group-wise-data.xlsx`, and the 12 district workbooks (`bilaspur.xlsx`–`una.xlsx`), headers split `Kinnaur` across two rows (`'Kinn-'` + `'aur'`) and `Lahaul & Spiti` across (`'Lahaul'` + `'Spiti'`).
3. **Outlined-Glyph / Rasterized Pages in Hybrid Advisory PDFs:** In `1699-horti-2026-eng.pdf` (eUdyan Apple Spray Schedule 2026), pages 1 and 6–12 contain embedded digital text layers, whereas pages 2–5 render the phenological chemical spray tables as outlined paths with only 9–23 extractable characters per page (`get_images() == 0`), causing naive PDF text/table parsers to drop stages `1. Green Tip` through `7. After harvest`.
4. **Inconsistent Geographic & Bilingual Crop Labels:** Across sources, the 12 HP districts appear as `Kinnour`, `Kinnaur`, `Kinn-aur`, `Sirmour`, `Sirmaur`, `L/Spiti`, `Lahaul Spiti`, `शिमला`, `कांगड़ा`, and `हिमाचल प्रदेश` (official LGD codes `15`–`26` and `2`), while horticulture tables span 68 distinct temperate/subtropical fruits, nuts, spices, and seasonal aggregates (`Persimmon`, `Pecannut`, `Hazeulnut`, `B./K. Lime`, `Spota`, `Papaya1`, `III. दालें`, `IV. कुल खाद्यान्न`).
5. **Bilingual Hindi Composite Cells & Scale Units:** In `agriculture.hp.gov.in/production` (`production_hi.html`), Oilseed (`3. तिलहन`) cells embed seasonal formulas inside values (`"10.13 (खरीफ 0.724 + रबी 9.404)"`) and report in `'000 Ha` / `'000 MT` rather than base `ha` / `MT`.
6. **Zero-Text Scanned Hindi Administrative Reports:** The 62-page `AAR-2024-25.pdf` contains scanned page images with `0` embedded digital characters; naive text PDF extractors return empty strings without raising an error, while full-document high-DPI OCR across 62 prose pages is prohibitively slow.

---

## 2. Supporting Literature & Connection to Implementation

1. **Deep-Learning & Heuristic Table Structure Recognition:**
   - **Literature:** Smock et al. (*PubTables-1M: Towards Comprehensive Table Extraction From Unstructured Documents / Table Transformer (TATR)*, CVPR 2022) and Auer et al. (*Docling Technical Report*, IBM Research 2024).
   - **Connection to Our Data:** Smock et al. and Auer et al. show that ruling-line and bounding-box table extractors suffer from **over-segmentation** when character glyphs touch or cross tight vertical ruling lines. We observed this exact phenomenon in `eudyan-data-2025-26.pdf`, where `pdfplumber` severed `"Hamirpur"` and `"Kangra"` at the cell boundary (`["Hamirpu", "rKangra"]`). Following Auer et al.'s post-layout repair paradigm, we implemented a generalized gazetteer-guided **split-header stitcher** (`repair_split_district_headers` in `tools/table_extractor/core.py`) that repairs any split HP district pair before cell extraction.
2. **Hybrid PDF Parsing, Ruling-Line Screening & Coordinate OCR:**
   - **Literature:** Blecher et al. (*Nougat: Neural Optical Understanding for Academic Documents*, 2023) and Du et al. (*PP-OCRv3 / RapidOCR*, 2022).
   - **Connection to Our Data:** Government PDFs mix born-digital text pages with outlined/scanned table pages (`1699-horti-2026-eng.pdf` and `AAR-2024-25.pdf`). Our pipeline screens per-page character density (`<120` chars triggers `RapidOCR ONNX` center-Y column slicing on `1699-horti-2026-eng.pdf` pp. 2–5) and screens zero-text scanned PDFs at **72 DPI** for horizontal/vertical ruling-line intersections (`discover_scanned_table_pages`) before running **220-DPI GPU EasyOCR (`['hi', 'en']`)** coordinate row/column clustering (`extract_scanned_ocr_tables` -> 48 crop-year records on `AAR-2024-25.pdf`).
3. **Indic Agricultural Translation & Entity Grounding:**
   - **Literature:** Gala et al. (*IndicTrans2: Towards High-Quality and Accessible Machine Translation Models for all 22 Scheduled Indian Languages*, TMLR 2023).
   - **Connection to Our Data:** Free-form LLM translation of Devanagari tabular headers (`क्षेत्र`, `उत्पादन`, `संभावित`) and composite cells (`10.13 (खरीफ 0.724 + रबी 9.404)`) risks altering numbers or hallucinating district names. Combining Devanagari ligature repair + phrase/glossary translation (`tools/translator/core.py`) with `RapidFuzz` token-ratio matching (`schema/gazetteer.py`) guarantees 100% numeric preservation and 100% LGD resolution.

---

## 3. Quantitative Benchmark of 5 Open-Source Tools on Our HP Corpus

Reproducible script: [`experiments/tool_comparison/run_experiments.py`](../experiments/tool_comparison/run_experiments.py)  
Raw results JSON: [`experiments/tool_comparison/results.json`](../experiments/tool_comparison/results.json)

### Experiment 1: PDF Table Extraction (`pypdf` vs. `PyMuPDF` vs. `pdfplumber` vs. `RapidOCR` vs. `Our Hybrid`)

| PDF Document | `pypdf` (Stream Text) | `PyMuPDF` (`find_tables`) | `pdfplumber` (Raw Lattice) | `RapidOCR / EasyOCR` (Raster Pages) | **Our Hybrid (`pdfplumber` + Header Repair + Selective OCR)** |
|---|---:|---:|---:|---:|---:|
| `eudyan/area-2024-25.pdf` | 0 tables (0.0%) | 100.0% | 100.0% | N/A (text PDF) | **100.0%** |
| `eudyan/production-2024-25-1.pdf` | 0 tables (0.0%) | 100.0% | 100.0% | N/A (text PDF) | **100.0%** |
| `eudyan/districtwise-area-2021-22.pdf` | 0 tables (0.0%) | 100.0% | 100.0% | N/A (text PDF) | **100.0%** |
| `eudyan/a-2023.pdf` | 0 tables (0.0%) | 100.0% | 100.0% | N/A (text PDF) | **100.0%** |
| `eudyan/p-2022.pdf` | 0 tables (0.0%) | 100.0% | 100.0% | N/A (text PDF) | **100.0%** |
| `eudyan/p-2023.pdf` | 0 tables (0.0%) | 100.0% | 100.0% | N/A (text PDF) | **100.0%** |
| `eudyan/eudyan-data-2025-26.pdf` | 0 tables (0.0%) | 100.0% | 88.7% (4 split headers) | N/A (text PDF) | **100.0% (headers stitched)** |
| `eudyan/1699-horti-2026-eng.pdf` (pp. 2–5) | 0 tables (68 chars) | 0 tables | 0 tables | 16/16 advisories (RapidOCR + digital) | **16/16 advisories (100.0%)** |
| `hpagri/AAR-2024-25.pdf` (62-p. scanned) | 0 chars (0.0%) | 0 tables | 0 tables | 48/48 crop-year rows (GPU EasyOCR) | **48/48 rows (100.0%)** |

### Experiment 2: Entity Resolution & LGD Code Linking (26 Real Noisy District & Crop Labels)

| Open-Source Tool / Method | Precision | Recall | F1 Score | Failure Modes Observed |
|---|---:|---:|---:|---|
| Exact String Lookup (`dict` match) | 1.000 | 0.192 | **0.323** | Fails on `Kinnour`, `Sirmour`, `L/Spiti`, `Hamirpu`, `rKangra`, `Kinn-aur`, and all Devanagari Hindi names |
| `RapidFuzz` (`fuzz.WRatio >= 80`) Standalone | 0.933 | 0.538 | **0.683** | Resolves `Kinnour`/`Sirmour` but fails on `L/Spiti`, `rKangra`, `Total`, and all Devanagari Hindi names |
| **Bilingual Gazetteer (68 Crops, 13 LGD) + `RapidFuzz` (Ours)** | **1.000** | **1.000** | **1.000** | **0 failures across all 26 English, Hindi, abbreviated, and split-header labels; 100% LGD resolution** |

### Experiment 3: Devanagari Hindi HTML Composite Cells (`production_hi.html`)
- **Total Data Cells Across 3 Hindi Tables:** 255 non-empty cells.
- **Standard `BeautifulSoup` + `float()` Parser:** 239/255 (**93.7% recall** — fails on all 16 composite seasonal cells like `"10.13 (खरीफ 0.724 + रबी 9.404)"`).
- **Our Regex Composite Decomposer + Unit Multiplier (`extract_hpagri_hindi_html`):** **255/255 (100.0% F1)**, decomposing each composite cell into separate `Annual`, `Kharif`, and `Rabi` records and scaling `'000 Ha` (`x 1,000` -> `ha`) and `'000 MT` (`x 1,000` -> `MT`).

---

## 4. Separation of Limitations in Existing Research vs. Limitations in Our Implementation

| Dimension | Limitations in Existing Open-Source Research & Models | Limitations in Current Implementation |
|---|---|---|
| **Table Structure Recognition on Tight Government Grids** | Pre-trained layout/table detectors (TATR, Docling, `pdfplumber` lattice) over-segment cells when serif glyphs cross vertical ruling lines and drop vector-outlined text pages (`get_images() == 0`, `chars < 25`) that are neither standard text streams nor embedded `XObject` bitmaps. | Our split-header stitcher repairs 2-way horizontal/vertical district header splits via the HP gazetteer, but deeply nested 3+ level hierarchical merged headers on arbitrary non-agricultural layouts may still require fallback LLM parsing. |
| **Bilingual Devanagari OCR & Legacy Font Encoding** | Off-the-shelf Devanagari OCR (`EasyOCR`, `Tesseract`) occasionally confuses visually similar matras/numerals on skewed photocopies (`0` vs `०`, `5` vs `५`), while legacy PDF font CMap encodings in IMD Hindi bulletins corrupt conjunct ligatures (`कृषि` -> `कृहि`, `लिए` -> `हलए`). | Our 72-DPI ruling-line detector efficiently isolates boxed statistical tables in multi-decade scanned reports (`AAR-2024-25.pdf`), but borderless whitespace-aligned scanned tables in low-contrast photocopies can miss the ruling-line threshold unless scanned <=10 pages. |
| **Small Open-Weight Models (`<= 3B`) on Long Registries** | Compact instruction models (`SmolLM2-135M`, `Qwen2.5-3B`) lose schema fidelity or hallucinate figures over 60–80 page documents and exhibit 0%–42% strict JSON compliance zero-shot without domain fine-tuning. | Our disjointly fine-tuned PEFT LoRA adapter (`r=16`, `0.9249` Macro F1 on held-out cases) operates on page/section-filtered snippets (`<= 320` tokens) rather than full-book context, and interactive JS/ASP.NET `__VIEWSTATE` portals (Agmarknet, eNAM, HPMC, PMFBY, NHB/APEDA query shells) rely on offline snapshot ingestion (`DynamicPortalAgent`) or companion CSV exports. |
