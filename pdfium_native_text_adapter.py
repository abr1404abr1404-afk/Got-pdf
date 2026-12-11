"""Experimental PDFium adapter for genuine existing text-object replacement.

This adapter is deliberately NOT registered by the application. It is an
opt-in proof of concept for simple ASCII/LTR replacements only. It does not
provide Arabic shaping, bidi, paragraph reflow, or width fitting.
"""
from __future__ import annotations

import ctypes
import hashlib
import importlib
import io
import threading
from typing import Any

from pdf_text_edit_engine_manager import TextEditCapabilities


_PDFIUM_LOCK = threading.RLock()


class PdfiumNativeTextAdapter:
    """Replace an existing PDF text page-object through PDFium's edit API.

    Object identifiers are stable only for the immutable source snapshot used
    by inspect()/begin_edit(). This prototype rejects non-ASCII text so it
    cannot accidentally claim Arabic support.
    """

    engine_id = "pdfium_native_text"
    capabilities = TextEditCapabilities(
        native_text_edit=True,
        paragraph_reflow=False,
        arabic_rtl=False,
        mixed_direction=False,
        preserves_font_metrics=False,
        preserves_unicode_text=False,
        validates_saved_output=True,
    )

    def __init__(self) -> None:
        self._source: bytes | None = None
        self._revision: str | None = None
        self._inspected: dict[str, dict[str, Any]] = {}
        self._document: Any = None
        self._pages: dict[int, Any] = {}
        self._expected: dict[str, str] = {}
        self._pdfium: Any = None
        self._raw: Any = None

    @staticmethod
    def _load_api() -> tuple[Any, Any]:
        pdfium = importlib.import_module("pypdfium2")
        raw = importlib.import_module("pypdfium2.raw")
        if not callable(getattr(raw, "FPDFText_SetText", None)):
            raise RuntimeError("This pypdfium2 build does not expose FPDFText_SetText.")
        if not hasattr(raw, "FPDF_PAGEOBJ_TEXT"):
            raise RuntimeError("pypdfium2 raw API lacks FPDF_PAGEOBJ_TEXT.")
        return pdfium, raw

    def is_available(self) -> bool:
        try:
            with _PDFIUM_LOCK:
                self._pdfium, self._raw = self._load_api()
            return True
        except Exception:
            return False

    @staticmethod
    def _object_id(page_index: int, text_object_index: int) -> str:
        return f"{page_index}:{text_object_index}"

    def inspect(self, source: bytes, selection: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(source, bytes) or not source.startswith(b"%PDF-"):
            raise ValueError("source must be PDF bytes.")
        page_index = selection.get("page_index")
        if not isinstance(page_index, int) or page_index < 0:
            raise ValueError("selection.page_index must be a non-negative integer.")
        with _PDFIUM_LOCK:
            pdfium, raw = self._load_api()
            revision = hashlib.sha256(source).hexdigest()
            objects_out: list[dict[str, Any]] = []
            with pdfium.PdfDocument(source) as document:
                if page_index >= len(document):
                    raise ValueError("page_index is outside the document.")
                page = document[page_index]
                textpage = page.get_textpage()
                try:
                    text_objects = list(page.get_objects(
                        filter=[raw.FPDF_PAGEOBJ_TEXT],
                        max_depth=0,
                        textpage=textpage,
                    ))
                    for index, obj in enumerate(text_objects):
                        text = obj.extract()
                        try:
                            bounds = tuple(float(v) for v in obj.get_bounds())
                        except Exception:
                            bounds = None
                        try:
                            font_size = float(obj.get_font_size())
                        except Exception:
                            font_size = None
                        object_id = self._object_id(page_index, index)
                        objects_out.append({
                            "object_id": object_id,
                            "text": text,
                            "bounds": bounds,
                            "font_size": font_size,
                            "object_type": "native_text",
                        })
                finally:
                    textpage.close()
                page.close()
            self._source = source
            self._revision = revision
            self._inspected = {
                item["object_id"]: item for item in objects_out
            }
            return {
                "snapshot_revision": revision,
                "page_index": page_index,
                "objects": objects_out,
                "mode": "native_text_objects",
                "arabic_rtl_supported": False,
                "paragraph_reflow_supported": False,
            }

    def begin_edit(self, snapshot_revision: str) -> None:
        if self._source is None or snapshot_revision != self._revision:
            raise ValueError("The edit snapshot is missing or stale.")
        if self._document is not None:
            raise RuntimeError("An edit transaction is already active.")
        with _PDFIUM_LOCK:
            self._pdfium, self._raw = self._load_api()
            self._document = self._pdfium.PdfDocument(self._source)
            self._pages = {}
            self._expected = {}

    def update_text(
        self,
        object_id: str,
        text: str,
        style: dict[str, Any],
        layout: dict[str, Any],
    ) -> dict[str, Any]:
        if self._document is None:
            raise RuntimeError("begin_edit() must be called before update_text().")
        if object_id not in self._inspected:
            raise ValueError("object_id was not present in the inspected snapshot.")
        if not isinstance(text, str) or not text:
            raise ValueError("Replacement text must be a non-empty string.")
        if not text.isascii():
            raise ValueError("This PDFium prototype is ASCII/LTR only; Arabic is not enabled.")
        if style or layout:
            raise ValueError("Style and layout overrides are not implemented in this prototype.")
        page_index_text, object_index_text = object_id.split(":", 1)
        page_index, object_index = int(page_index_text), int(object_index_text)
        original = self._inspected[object_id]["text"]
        if not original.isascii():
            raise ValueError("The selected source object is not ASCII/LTR.")
        with _PDFIUM_LOCK:
            page = self._pages.get(page_index)
            if page is None:
                page = self._document[page_index]
                self._pages[page_index] = page
            text_objects = list(page.get_objects(
                filter=[self._raw.FPDF_PAGEOBJ_TEXT], max_depth=0
            ))
            if object_index >= len(text_objects):
                raise ValueError("The selected text object no longer exists.")
            encoded = (text + "\x00").encode("utf-16-le")
            buffer = ctypes.create_string_buffer(encoded)
            text_pointer = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ushort))
            ok = self._raw.FPDFText_SetText(text_objects[object_index], text_pointer)
            if not ok:
                raise RuntimeError("PDFium rejected the native text-object replacement.")
            page.gen_content()
            self._expected[object_id] = text
            return {
                "updated": True,
                "object_id": object_id,
                "mode": "existing_pdf_text_object",
                "arabic_rtl_supported": False,
                "paragraph_reflow_supported": False,
            }

    def commit(self) -> bytes:
        if self._document is None:
            raise RuntimeError("There is no active edit transaction.")
        with _PDFIUM_LOCK:
            output = io.BytesIO()
            try:
                self._document.save(output)
                result = output.getvalue()
            finally:
                self._close_transaction()
            if not result.startswith(b"%PDF-"):
                raise RuntimeError("PDFium did not produce a valid PDF header.")
            # Reopen the serialized bytes and verify the edited text object.
            with self._pdfium.PdfDocument(result) as reopened:
                for object_id, expected in self._expected.items():
                    page_index_text, object_index_text = object_id.split(":", 1)
                    page_index, object_index = int(page_index_text), int(object_index_text)
                    page = reopened[page_index]
                    textpage = page.get_textpage()
                    try:
                        text_objects = list(page.get_objects(
                            filter=[self._raw.FPDF_PAGEOBJ_TEXT],
                            max_depth=0,
                            textpage=textpage,
                        ))
                        if object_index >= len(text_objects):
                            raise RuntimeError("Edited text object is missing after save.")
                        actual = text_objects[object_index].extract()
                        if actual != expected:
                            raise RuntimeError(
                                "Saved PDF text verification failed for "
                                f"{object_id}: expected {expected!r}, got {actual!r}."
                            )
                    finally:
                        textpage.close()
                        page.close()
            return result

    def _close_transaction(self) -> None:
        for page in self._pages.values():
            try:
                page.close()
            except Exception:
                pass
        self._pages.clear()
        if self._document is not None:
            try:
                self._document.close()
            finally:
                self._document = None

    def discard(self) -> None:
        with _PDFIUM_LOCK:
            self._close_transaction()
            self._expected.clear()


__all__ = ["PdfiumNativeTextAdapter"]
