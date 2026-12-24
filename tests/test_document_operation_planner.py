"""Tests for deterministic, read-only document operation planning."""
import unittest
from uuid import uuid4

from document_model import DocumentObject, DocumentPage, DocumentSnapshot, EngineObjectRef, Rect
from document_operation_planner import plan_document_operation
from document_operations import USER_OBJECT_ORIGIN


class DocumentOperationPlannerTests(unittest.TestCase):
    def setUp(self):
        self.document_id = str(uuid4())
        self.page_id = str(uuid4())
        self.page = DocumentPage(self.page_id, 0, 600, 800)
        self.user_object = DocumentObject(
            object_id=str(uuid4()), page_id=self.page_id, kind="text",
            bounds=Rect(20, 30, 120, 70), text="ملاحظة", editable=True,
            metadata={"origin": USER_OBJECT_ORIGIN},
        )
        self.snapshot = DocumentSnapshot(
            self.document_id, 4, (self.page,), (self.user_object,),
            source_sha256="a" * 64,
        )

    def test_inspection_plan_is_deterministic_and_read_only(self):
        first = plan_document_operation(self.snapshot, "inspect")
        second = plan_document_operation(self.snapshot, "inspect")
        self.assertEqual(first, second)
        self.assertTrue(first["ready"])
        self.assertFalse(first["mutates_snapshot"])
        self.assertFalse(first["writes_pdf_bytes"])
        self.assertEqual([step["adapter"] for step in first["steps"]], ["pymupdf", "pdfjs"])

    def test_reconciliation_requires_both_adapters(self):
        plan = plan_document_operation(
            self.snapshot, "reconcile", available_adapters=("pymupdf",)
        )
        self.assertFalse(plan["ready"])
        self.assertIn("Reconciliation requires both PyMuPDF and PDF.js adapters.", plan["blockers"])

    def test_reconciliation_requires_verified_source_fingerprint(self):
        snapshot_without_fingerprint = DocumentSnapshot(
            self.document_id, 4, (self.page,), (self.user_object,),
        )
        plan = plan_document_operation(snapshot_without_fingerprint, "reconcile")
        self.assertFalse(plan["ready"])
        self.assertIn(
            "Reconciliation requires a verified source SHA-256 fingerprint.",
            plan["blockers"],
        )

    def test_invalid_adapter_and_selection_iterables_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "not a string"):
            plan_document_operation(self.snapshot, "inspect", available_adapters="pymupdf")
        with self.assertRaisesRegex(ValueError, "not a string"):
            plan_document_operation(self.snapshot, "inspect", selected_object_ids="object-id")
        with self.assertRaisesRegex(ValueError, "non-empty strings"):
            plan_document_operation(self.snapshot, "inspect", selected_object_ids=(None,))
        with self.assertRaisesRegex(ValueError, "Adapter names"):
            plan_document_operation(self.snapshot, "inspect", available_adapters=("pymupdf", None))

    def test_unregistered_engine_adapters_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown or unregistered adapter"):
            plan_document_operation(
                self.snapshot, "inspect", available_adapters=("pymupdf", "pdfium")
            )

    def test_planner_uses_declared_adapter_operations(self):
        plan = plan_document_operation(
            self.snapshot, "inspect", available_adapters=("pymupdf", "pdfjs")
        )
        self.assertTrue(plan["ready"])
        self.assertEqual(
            [step["adapter"] for step in plan["steps"]],
            ["pymupdf", "pdfjs"],
        )

    def test_user_overlay_plan_is_ready_and_requires_validation(self):
        plan = plan_document_operation(
            self.snapshot, "move_overlay",
            selected_object_ids=(self.user_object.object_id,),
        )
        self.assertTrue(plan["ready"])
        self.assertIn("write-new-buffer", [step["step_id"] for step in plan["steps"]])
        self.assertTrue(any("independent PDF parser" in item for item in plan["validation"]))

    def test_imported_objects_are_blocked_even_if_editable_flag_is_true(self):
        source_ref = EngineObjectRef("pymupdf", "page:0/span:0", "b" * 64)
        imported = DocumentObject(
            object_id=str(uuid4()), page_id=self.page_id, kind="text",
            bounds=Rect(20, 30, 120, 70), source_refs=(source_ref,),
            text="نص أصلي", editable=True, metadata={"origin": USER_OBJECT_ORIGIN},
        )
        snapshot = DocumentSnapshot(
            self.document_id, 4, (self.page,), (imported,), source_sha256="a" * 64,
        )
        plan = plan_document_operation(
            snapshot, "delete_overlay", selected_object_ids=(imported.object_id,),
        )
        self.assertFalse(plan["ready"])
        self.assertTrue(any("imported" in reason for reason in plan["blockers"]))

    def test_missing_and_duplicate_selections_are_rejected(self):
        missing = plan_document_operation(
            self.snapshot, "delete_overlay", selected_object_ids=(str(uuid4()),),
        )
        self.assertFalse(missing["ready"])
        with self.assertRaisesRegex(ValueError, "unique"):
            plan_document_operation(
                self.snapshot, "delete_overlay",
                selected_object_ids=(self.user_object.object_id, self.user_object.object_id),
            )

    def test_mutable_input_snapshot_is_not_changed(self):
        before = self.snapshot.to_dict()
        plan_document_operation(
            self.snapshot, "rotate_overlay",
            selected_object_ids=(self.user_object.object_id,),
        )
        self.assertEqual(self.snapshot.to_dict(), before)

    def test_unknown_operation_and_missing_writer_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "Unsupported document operation"):
            plan_document_operation(self.snapshot, "rewrite-paragraph")
        plan = plan_document_operation(
            self.snapshot, "move_overlay", available_adapters=("pymupdf",),
            selected_object_ids=(self.user_object.object_id,),
        )
        self.assertFalse(plan["ready"])
        self.assertTrue(any("pdf-lib" in reason for reason in plan["blockers"]))


    def test_stale_revision_and_source_fingerprint_fail_closed(self):
        stale_revision = plan_document_operation(
            self.snapshot, "inspect", expected_revision=3,
            expected_source_sha256="a" * 64,
        )
        self.assertFalse(stale_revision["ready"])
        self.assertTrue(any("revision is stale" in item for item in stale_revision["blockers"]))

        stale_source = plan_document_operation(
            self.snapshot, "inspect", expected_revision=4,
            expected_source_sha256="b" * 64,
        )
        self.assertFalse(stale_source["ready"])
        self.assertTrue(any("fingerprint" in item for item in stale_source["blockers"]))

    def test_matching_revision_and_fingerprint_are_accepted(self):
        plan = plan_document_operation(
            self.snapshot, "inspect", expected_revision=4,
            expected_source_sha256="a" * 64,
        )
        self.assertTrue(plan["ready"])

    def test_invalid_expected_revision_or_fingerprint_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "expected_revision"):
            plan_document_operation(self.snapshot, "inspect", expected_revision=True)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            plan_document_operation(self.snapshot, "inspect", expected_source_sha256="not-a-hash")


if __name__ == "__main__":
    unittest.main()
