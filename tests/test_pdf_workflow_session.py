"""Tests for shared byte-level PDF workflow revisions."""
import unittest
from unittest.mock import patch

from pdf_workflow_session import (
    PDFWorkflowSessionStore,
    WorkflowRevisionConflict,
)


class PDFWorkflowSessionTests(unittest.TestCase):
    def setUp(self):
        self.store = PDFWorkflowSessionStore(max_sessions=4, ttl_seconds=60)
        self.source = b"%PDF-1.7\nsource"
        self.session = self.store.create(self.source)

    def test_commits_from_different_adapters_share_one_revision_and_history(self):
        first = b"%PDF-1.7\nnative-text-edit"
        second = b"%PDF-1.7\nimage-edit-plus-ocr"
        state = self.session.commit(
            first, expected_revision=0, operation="native_text"
        )
        self.assertEqual(state["revision"], 1)
        state = self.session.commit(
            second, expected_revision=1, operation="image_and_ocr",
            report={"ocr_pages": [2]},
        )
        self.assertEqual(state["revision"], 2)
        self.assertEqual(self.session.read(), second)
        self.assertTrue(state["can_undo"])

        state = self.session.undo(expected_revision=2)
        self.assertEqual(state["revision"], 3)
        self.assertEqual(self.session.read(), first)
        state = self.session.redo(expected_revision=3)
        self.assertEqual(state["revision"], 4)
        self.assertEqual(self.session.read(), second)
        self.assertEqual(
            [entry["operation"] for entry in state["journal"]],
            ["native_text", "image_and_ocr", "undo", "redo"],
        )

    def test_stale_revision_is_rejected_without_mutating_current_pdf(self):
        self.session.commit(b"%PDF-1.7\nnew", expected_revision=0, operation="native")
        with self.assertRaises(WorkflowRevisionConflict):
            self.session.commit(
                b"%PDF-1.7\nstale", expected_revision=0, operation="ocr"
            )
        self.assertEqual(self.session.read(), b"%PDF-1.7\nnew")
        self.assertEqual(self.session.snapshot()["revision"], 1)

    def test_new_commit_after_undo_clears_redo_branch(self):
        self.session.commit(b"%PDF-1.7\none", expected_revision=0, operation="native")
        self.session.undo(expected_revision=1)
        state = self.session.commit(
            b"%PDF-1.7\nnew-branch", expected_revision=2, operation="ocr"
        )
        self.assertFalse(state["can_redo"])
        with self.assertRaises(IndexError):
            self.session.redo(expected_revision=3)

    def test_rejects_non_pdf_output_and_preserves_current_revision(self):
        with self.assertRaisesRegex(ValueError, "invalid PDF"):
            self.session.commit(b"not a PDF", expected_revision=0, operation="bad")
        self.assertEqual(self.session.read(), self.source)
        self.assertEqual(self.session.snapshot()["revision"], 0)


    def test_history_is_bounded_by_revision_limit(self):
        with patch("pdf_workflow_session.MAX_HISTORY_REVISIONS", 2), patch(
            "pdf_workflow_session.MAX_SESSION_HISTORY_BYTES", 1024
        ):
            session = PDFWorkflowSessionStore().create(self.source)
            first = b"%PDF-1.7\nfirst"
            second = b"%PDF-1.7\nsecond"
            third = b"%PDF-1.7\nthird"
            session.commit(first, expected_revision=0, operation="native")
            session.commit(second, expected_revision=1, operation="image")
            state = session.commit(third, expected_revision=2, operation="ocr")

            self.assertEqual(state["history_revisions"], 3)
            self.assertEqual(session.read(), third)
            self.assertEqual(session.read(expected_revision=3), third)
            session.undo(expected_revision=3)
            self.assertEqual(session.read(), second)
            session.undo(expected_revision=4)
            self.assertEqual(session.read(), first)
            with self.assertRaises(IndexError):
                session.undo(expected_revision=5)

    def test_history_is_bounded_by_total_snapshot_bytes(self):
        with patch("pdf_workflow_session.MAX_HISTORY_REVISIONS", 50), patch(
            "pdf_workflow_session.MAX_SESSION_HISTORY_BYTES", 32
        ):
            session = PDFWorkflowSessionStore().create(self.source)
            first = b"%PDF-1.7\nfirst"
            second = b"%PDF-1.7\nsecond"
            session.commit(first, expected_revision=0, operation="native")
            state = session.commit(second, expected_revision=1, operation="ocr")

            self.assertEqual(state["history_revisions"], 2)
            self.assertEqual(session.read(), second)
            session.undo(expected_revision=2)
            self.assertEqual(session.read(), first)
            self.assertFalse(session.can_undo)
            with self.assertRaises(IndexError):
                session.undo(expected_revision=3)


    def test_store_rejects_sessions_over_aggregate_byte_budget(self):
        with patch("pdf_workflow_session.MAX_SESSION_STORE_BYTES", len(self.source)):
            store = PDFWorkflowSessionStore(max_sessions=4, ttl_seconds=60)
            first = store.create(self.source)
            self.assertEqual(first.read(), self.source)
            with self.assertRaisesRegex(OverflowError, "memory budget is full"):
                store.create(self.source)
            self.assertEqual(store.get(first.session_id).read(), self.source)

    def test_store_prunes_expired_sessions_before_lookup_and_capacity_check(self):
        store = PDFWorkflowSessionStore(max_sessions=1, ttl_seconds=10)
        expired = store.create(self.source)
        expired.updated_at -= 11
        with self.assertRaisesRegex(KeyError, "expired"):
            store.get(expired.session_id)
        replacement = store.create(self.source)
        self.assertEqual(store.get(replacement.session_id).read(), self.source)

    def test_store_rejects_commit_that_exceeds_aggregate_memory_budget(self):
        expanded = b"%PDF-1.7\\n" + b"x" * (len(self.source) * 2)
        with patch(
            "pdf_workflow_session.MAX_SESSION_STORE_BYTES",
            len(self.source) * 2,
        ):
            store = PDFWorkflowSessionStore(max_sessions=2, ttl_seconds=60)
            first = store.create(self.source)
            second = store.create(self.source)

            with self.assertRaisesRegex(OverflowError, "edit was not committed"):
                first.commit(
                    expanded,
                    expected_revision=0,
                    operation="large_expansion",
                )

            self.assertEqual(first.read(), self.source)
            self.assertEqual(first.snapshot()["revision"], 0)
            self.assertEqual(first.snapshot()["history_revisions"], 1)
            self.assertEqual(second.read(), self.source)

    def test_source_fingerprint_is_immutable(self):
        original_hash = self.session.snapshot()["source_sha256"]
        self.session.commit(b"%PDF-1.7\nchanged", expected_revision=0, operation="native")
        self.assertEqual(self.session.snapshot()["source_sha256"], original_hash)
        self.assertNotEqual(self.session.snapshot()["current_sha256"], original_hash)


if __name__ == "__main__":
    unittest.main()
