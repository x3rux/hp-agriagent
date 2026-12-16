"""Agent A: Statistical Tables Agent (Owner: Ayush Chauhan).

Handles Sources:
- #1 `hp_agri_production`: HP Agriculture Dept – Area & Production (Hindi HTML tables + AAR scanned PDF via dynamic coordinate OCR)
- #2 `eudyan_hp_stats`: eUdyan – Statistical Data at a Glance (7 district-wise PDFs + 16 Excel workbooks)
- #10 `nhb_statistics`: National Horticulture Board – HP Horticulture Area & Production Statistics
- #12 `upag_portal`: UPAg – HP State Crop Time-Series Statistics
- #14 `apeda_exports`: APEDA – HP Fresh Fruit & Walnut Export Statistics

Produces full Section 3 trace:
  Source input -> agent decision -> tool invocation -> tool result -> extracted/processed output
and logs full telemetry to `extraction_runs` and `documents` in MongoDB via `upsert_records`.
"""

from __future__ import annotations

from datetime import datetime, timezone
import pathlib
from typing import Any, Optional

from agents.normalizer.agent import NormalizerValidatorLoaderAgent
from config import CORPUS_DIR, get_db, persist_snapshots
from schema.models import ExtractionRunRecord, RawDocumentRecord
from tools.mongodb.core import upsert_records
from tools.table_extractor.core import (
    extract_csv_stat_table,
    extract_district_workbook_xlsx,
    extract_eudyan_mushroom_xlsx,
    extract_eudyan_pdf_tables,
    extract_eudyan_timeseries_xlsx,
    extract_group_wise_xlsx,
    extract_hpagri_hindi_html,
    extract_scanned_ocr_tables,
    file_sha256,
    inspect_scanned_pdf,
)


class StatisticalTablesAgent:
    """Specialist Agent A for extracting structured numeric tables across PDF, XLSX, HTML (Hindi/English), and CSV."""

    agent_name = "stats_tables_agent"
    agent_version = "2.0.0"

    def __init__(self) -> None:
        self.normalizer = NormalizerValidatorLoaderAgent()
        self.db = get_db()

    def process_document(
        self,
        *,
        document_id: str,
        source_id: str,
        url: str,
        local_path: str | pathlib.Path,
        default_year: Optional[str] = None,
        metric_hint: str = "area",
    ) -> dict[str, Any]:
        """Run end-to-end extraction + normalization on a single statistical document and return a 5-step trace."""
        p = pathlib.Path(local_path)
        if not p.is_absolute():
            p = CORPUS_DIR.parent.parent / p
        if not p.exists():
            raise FileNotFoundError(f"Statistical document not found on disk: {p}")

        run_id = f"run_{document_id}"
        started_at = datetime.now(timezone.utc).isoformat()
        tool_chain: list[str] = []
        decision_log: list[dict[str, str]] = []
        errors: list[str] = []
        manual_interventions: list[dict[str, Any]] = []
        retries = 0

        source_input = {
            "document_id": document_id,
            "source_id": source_id,
            "url": url,
            "local_path": str(p),
            "file_extension": p.suffix.lower(),
            "file_size_bytes": p.stat().st_size,
        }

        raw_observations: list[dict[str, Any]] = []
        raw_text_snapshot = ""
        extraction_method = ""
        source_type = ""
        language = "en"
        tool_result_summary: dict[str, Any] = {}
        is_portal_shell = False

        suffix = p.suffix.lower()
        if suffix == ".pdf":
            tool_chain.append("inspect_scanned_pdf")
            scan_info = inspect_scanned_pdf(p)
            if scan_info["requires_ocr"]:
                from tools.translator.core import translate_hindi_to_english

                tool_chain.append("translate_document_ocr")
                ocr_table_res = extract_scanned_ocr_tables(p, default_year=default_year)
                raw_observations = ocr_table_res["observations"]
                detected_pages = ocr_table_res["tabular_pages_detected"]
                ocr_hi = "\n\n".join(
                    f"[Page {pg}]\n{txt}" for pg, txt in ocr_table_res["ocr_text_by_page"].items()
                )
                tr_en = translate_hindi_to_english(ocr_hi[:2500], use_llm=False)
                ocr_en = tr_en.translated_text_en or ""

                decision_log.append(
                    {
                        "decision_maker": "rule_guardrail + dynamic_grid_detector + easyocr_gpu_hi_en",
                        "reason": (
                            f"PDF {p.name} has 0 extractable digital characters across {scan_info.get('total_pages')} pages. "
                            f"Dynamic 72-DPI ruling-line detector identified tabular page(s) {detected_pages}; "
                            f"GPU EasyOCR (`['hi', 'en']`) reconstructed {len(raw_observations)} coordinate-aligned "
                            "cell observations and translated Devanagari headers/units."
                        ),
                    }
                )
                source_type = "pdf_scanned_ocr"
                extraction_method = "easyocr_gpu_bbox_table+hindi_translator+gazetteer"
                language = "hi"
                retries = 1
                raw_text_snapshot = f"[GPU HINDI OCR (Devanagari)]\n{ocr_hi[:950]}\n\n[ENGLISH TRANSLATION]\n{ocr_en[:950]}"
                tool_result_summary = {
                    **scan_info,
                    "ocr_engine": "easyocr_gpu_hi_en (coordinate bounding-box table parser)",
                    "ocr_pages_processed": detected_pages,
                    "ocr_chars_recovered": len(ocr_hi),
                    "ocr_hindi_excerpt": ocr_hi[:320],
                    "ocr_english_translation": ocr_en[:320],
                    "observations_extracted": len(raw_observations),
                }
            else:
                decision_log.append(
                    {
                        "decision_maker": "rule_router + schema_header_mapper",
                        "reason": (
                            f"PDF {p.name} has machine-readable text layer. Invoking "
                            "`extract_eudyan_pdf_tables(strategy='pdfplumber')` with generalized "
                            "gazetteer split-header repair."
                        ),
                    }
                )
                tool_chain.append("extract_eudyan_pdf_tables")
                res = extract_eudyan_pdf_tables(p, default_year=default_year, strategy="pdfplumber")
                raw_observations = res["observations"]
                source_type = "pdf_table"
                extraction_method = "pdfplumber_table"
                raw_text_snapshot = "\n".join(
                    pg.get("raw_text_excerpt", "") for pg in res.get("pages", [])
                )
                tool_result_summary = {
                    "pages_parsed": len(res["pages"]),
                    "observations_extracted": len(raw_observations),
                    "header_repairs": res["repair_events"],
                }

        elif suffix == ".xlsx":
            source_type = "xlsx_table"
            extraction_method = "openpyxl_multi_table"
            fname = p.name.lower()
            if "mushroom" in fname:
                decision_log.append(
                    {
                        "decision_maker": "rule_router",
                        "reason": f"Workbook `{p.name}` contains state Mushroom time-series. Invoking `extract_eudyan_mushroom_xlsx`.",
                    }
                )
                tool_chain.append("extract_eudyan_mushroom_xlsx")
                res = extract_eudyan_mushroom_xlsx(p)
                raw_observations = res["observations"]
                tool_result_summary = {"sheet": res["sheet"], "observations_extracted": len(raw_observations)}
            elif "dw-area" in fname or "data-eudyan-production" in fname:
                m_type = "production" if "prod" in fname else "area"
                decision_log.append(
                    {
                        "decision_maker": "rule_router + header_stitcher",
                        "reason": (
                            f"Workbook `{p.name}` contains stacked multi-year district tables with 2-row split headers. "
                            f"Invoking `extract_eudyan_timeseries_xlsx(metric={m_type!r})`."
                        ),
                    }
                )
                tool_chain.append("extract_eudyan_timeseries_xlsx")
                res = extract_eudyan_timeseries_xlsx(p, metric=m_type)
                raw_observations = res["observations"]
                tool_result_summary = {
                    "sheet": res["sheet"],
                    "observations_extracted": len(raw_observations),
                    "header_repairs": res["repair_events"],
                }
            elif "group-wise" in fname:
                decision_log.append(
                    {
                        "decision_maker": "rule_router + group_column_unroller",
                        "reason": (
                            f"Workbook `{p.name}` contains multi-decade fruit-group columns (`1970-71` to `2022-23`). "
                            "Invoking `extract_group_wise_xlsx`."
                        ),
                    }
                )
                tool_chain.append("extract_group_wise_xlsx")
                res = extract_group_wise_xlsx(p)
                raw_observations = res["observations"]
                tool_result_summary = {
                    "sheet": res["sheet"],
                    "observations_extracted": len(raw_observations),
                }
            else:
                decision_log.append(
                    {
                        "decision_maker": "rule_router + merged_cell_unroller",
                        "reason": (
                            f"Workbook `{p.name}` contains multi-year merged `(Area, Production)` headers. "
                            "Invoking `extract_district_workbook_xlsx`."
                        ),
                    }
                )
                tool_chain.append("extract_district_workbook_xlsx")
                res = extract_district_workbook_xlsx(p)
                raw_observations = res["observations"]
                tool_result_summary = {
                    "sheet": res["sheet"],
                    "observations_extracted": len(raw_observations),
                }
            raw_text_snapshot = f"Excel workbook {p.name}: {len(raw_observations)} cell observations extracted."

        elif suffix in {".html", ".htm"}:
            source_type = "html_table"
            extraction_method = "beautifulsoup_hindi_table_parser"
            raw_html_text = p.read_text(encoding="utf-8", errors="replace")
            language = "hi" if any("\u0900" <= c <= "\u097F" for c in raw_html_text[:4000]) else "en"
            decision_log.append(
                {
                    "decision_maker": "rule_router + bilingual_gazetteer",
                    "reason": (
                        f"HTML document `{p.name}` (`lang={language}`). "
                        "Invoking `extract_hpagri_hindi_html` to extract static statistical tables or detect interactive portal shells."
                    ),
                }
            )
            tool_chain.append("extract_hpagri_hindi_html")
            res = extract_hpagri_hindi_html(p)
            raw_observations = res["observations"]
            is_portal_shell = bool(res.get("is_portal_shell"))
            raw_text_snapshot = raw_html_text[:1500]
            tool_result_summary = {
                "tables_found": res["tables_found"],
                "is_portal_shell": is_portal_shell,
                "observations_extracted": len(raw_observations),
                "composite_cells_parsed": res["composite_cells_parsed"][:6],
            }

        elif suffix == ".csv":
            source_type = "csv_table"
            extraction_method = "csv_structured_parser"
            decision_log.append(
                {
                    "decision_maker": "rule_router",
                    "reason": f"Structured CSV table `{p.name}`. Invoking `extract_csv_stat_table`.",
                }
            )
            tool_chain.append("extract_csv_stat_table")
            res = extract_csv_stat_table(p)
            raw_observations = res["observations"]
            raw_text_snapshot = p.read_text(encoding="utf-8", errors="replace")[:1000]
            tool_result_summary = {
                "is_trade": res["is_trade"],
                "observations_extracted": len(raw_observations),
            }

        # Step 4: Save raw document snapshot to `documents` collection
        repo_root = CORPUS_DIR.parent.parent
        rel_copy_path = (
            str(p.relative_to(repo_root)).replace("\\", "/")
            if p.is_relative_to(repo_root)
            else str(p)
        )
        doc_rec = RawDocumentRecord(
            document_id=document_id,
            source_id=source_id,
            run_id=run_id,
            url=url,
            local_copy_path=rel_copy_path,
            source_type=source_type or "unknown",
            language=language,
            page_number=1,
            sheet_or_table_id=document_id,
            raw_text=raw_text_snapshot[:2000],
            sha256=file_sha256(p),
            extraction_method=extraction_method or "unknown",
        )
        upsert_records("documents", [doc_rec.model_dump()])

        # Step 5: Pass raw observations to Agent E (Normalizer, Validator & DB Loader)
        tool_chain.append("normalizer_validator_loader")
        norm_summary = self.normalizer.process_and_load(
            raw_observations,
            source_id=source_id,
            source_type=source_type or "unknown",
            document_id=document_id,
            run_id=run_id,
            extracted_by=self.agent_name,
            source_url=url,
            merge_area_production=True,
        )

        valid_total = (
            norm_summary["valid_crop_production_records"]
            + norm_summary["valid_trade_export_records"]
        )
        if valid_total > 0:
            status = "completed"
        elif is_portal_shell:
            status = "manual_required"
            manual_interventions.append(
                {
                    "reason": (
                        f"Interactive ASP.NET/JS portal query shell ({p.name}) has 0 static data rows; "
                        "tabular export ingested via companion CSV in same source_id."
                    )
                }
            )
        else:
            status = "partial" if errors else "failed"
            errors.append(f"Zero valid records extracted from {p.name}.")

        run_rec = ExtractionRunRecord(
            run_id=run_id,
            source_id=source_id,
            document_id=document_id,
            extracted_by=self.agent_name,
            agent_version=self.agent_version,
            model_used="rule_pipeline+easyocr_gpu+gazetteer_v2",
            tool_chain=tool_chain,
            started_at=started_at,
            ended_at=datetime.now(timezone.utc).isoformat(),
            status=status,
            inputs_attempted=1,
            inputs_completed_automatically=1 if valid_total > 0 else 0,
            records_extracted=len(raw_observations),
            records_valid=valid_total,
            records_rejected=norm_summary["rejected_records"],
            retries=retries,
            unnecessary_calls=0,
            manual_interventions=manual_interventions,
            errors=errors,
        )
        upsert_records("extraction_runs", [run_rec.model_dump()])

        return {
            "1_source_input": source_input,
            "2_agent_decision": decision_log,
            "3_tool_invocation": tool_chain,
            "4_tool_result": tool_result_summary,
            "5_extracted_and_normalized_output": norm_summary,
            "run_status": status,
        }

    def run_all(self) -> list[dict[str, Any]]:
        """Process all statistical documents assigned to `stats_tables_agent` in `data/manifest.csv`."""
        import csv

        manifest_path = CORPUS_DIR.parent / "manifest.csv"
        traces: list[dict[str, Any]] = []
        if not manifest_path.exists():
            return traces
        with manifest_path.open("r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row.get("assigned_agent") != "stats_tables_agent":
                    continue
                if row.get("implementation_status") != "implemented":
                    continue
                rel_path = row.get("local_copy_path", "")
                if not rel_path:
                    continue
                doc_id = row["document_id"]
                metric_hint = "production" if "prod" in doc_id.lower() else "area"
                default_year = "2023-24" if "23_24" in doc_id else ("2021-22" if "21_22" in doc_id else "2024-25")
                tr = self.process_document(
                    document_id=doc_id,
                    source_id=row["source_id"],
                    url=row.get("url", ""),
                    local_path=rel_path,
                    default_year=default_year,
                    metric_hint=metric_hint,
                )
                traces.append(tr)
        persist_snapshots(self.db)
        return traces
