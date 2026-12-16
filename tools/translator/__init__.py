"""tools/translator — Hindi ↔ English translation and scanned-PDF OCR utilities."""

from tools.translator.core import (
    TranslationResult,
    ocr_scanned_pdf_page,
    translate_hindi_to_english,
    translate_document,
)

__all__ = [
    "TranslationResult",
    "ocr_scanned_pdf_page",
    "translate_hindi_to_english",
    "translate_document",
]
