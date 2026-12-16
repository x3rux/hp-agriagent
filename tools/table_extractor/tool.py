"""LangChain @tool wrappers for Agent A's statistical table extraction tools."""

from __future__ import annotations

import json
from langchain_core.tools import tool

from .core import (
    extract_eudyan_mushroom_xlsx,
    extract_eudyan_pdf_tables,
    extract_eudyan_timeseries_xlsx,
    extract_hpagri_hindi_html,
    inspect_scanned_pdf,
)


@tool
def extract_pdf_stat_table(pdf_path: str, default_year: str = "2024-25") -> str:
    """Extract district-wise crop area or production tables from an eUdyan/NHB PDF file."""
    res = extract_eudyan_pdf_tables(pdf_path, default_year=default_year, strategy="pdfplumber")
    return json.dumps(
        {
            "file": res["file"],
            "strategy": res["strategy"],
            "pages": res["pages"],
            "repair_events": res["repair_events"],
            "observation_count": len(res["observations"]),
            "sample_observations": res["observations"][:5],
        },
        ensure_ascii=False,
    )


@tool
def extract_xlsx_stat_table(xlsx_path: str, metric: str = "area") -> str:
    """Extract multi-year district-wise fruit or mushroom tables from an eUdyan Excel (.xlsx) file."""
    if "mushroom" in xlsx_path.lower():
        res = extract_eudyan_mushroom_xlsx(xlsx_path)
    else:
        res = extract_eudyan_timeseries_xlsx(xlsx_path, metric=metric)
    return json.dumps(
        {
            "file": res["file"],
            "observation_count": len(res["observations"]),
            "repair_events": res.get("repair_events", []),
            "sample_observations": res["observations"][:5],
        },
        ensure_ascii=False,
    )


@tool
def extract_hindi_html_stat_table(html_path: str) -> str:
    """Extract Hindi field-crop area and production tables from HP Agriculture Dept HTML."""
    res = extract_hpagri_hindi_html(html_path)
    return json.dumps(
        {
            "file": res["file"],
            "tables_found": res["tables_found"],
            "composite_cells_parsed": res["composite_cells_parsed"][:5],
            "observation_count": len(res["observations"]),
            "sample_observations": res["observations"][:5],
        },
        ensure_ascii=False,
    )


@tool
def check_pdf_scanned_status(pdf_path: str) -> str:
    """Check whether a PDF contains machine-readable text or scanned images requiring OCR."""
    res = inspect_scanned_pdf(pdf_path)
    return json.dumps(res, ensure_ascii=False)
