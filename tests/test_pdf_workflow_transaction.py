"""Tests for validated byte-level PDF workflow transactions."""
import unittest
from hashlib import sha256
import pymupdf
from pdf_workflow_session import PDFWorkflowSession, WorkflowRevisionConflict
from pdf_workflow_transaction import WorkflowValidationError, execute_pdf_workflow_operation

def _pdf(text="source"):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data

class PDFWorkflowTransactionTests(unittest.TestCase):
    def setUp(self):
        self.source = _pdf()
        self.session = PDFWorkflowSession.open(self.source)

    def _writer(self, source):
        doc = pymupdf.open(stream=source, filetype="pdf")
        doc[0].insert_text((72, 110), "edited")
        output = doc.tobytes()
        doc.close()
        return {"pdf_bytes": output, "source_pdf_sha256": sha256(source).hexdigest(), "output_pdf_sha256": sha256(output).hexdigest(), "operation": "test_writer"}

    def test_valid_real_writer_output_is_reopened_and_committed(self):
        result = execute_pdf_workflow_operation(self.session, expected_revision=0, operation="text_edit", writer=self._writer)
        self.assertTrue(result["committed"])
        self.assertTrue(result["preservation"]["valid"])
        self.assertEqual(result["state"]["revision"], 1)
        reopened = pymupdf.open(stream=self.session.read(), filetype="pdf")
        try:
            self.assertIn("edited", reopened[0].get_text())
        finally:
            reopened.close()

    def test_noop_writer_does_not_create_revision_or_history_entry(self):
        before = self.session.snapshot()
        result = execute_pdf_workflow_operation(
            self.session, expected_revision=0, operation="noop",
            writer=lambda source: {"pdf_bytes": source, "operation": "noop_writer"},
        )
        after = self.session.snapshot()
        self.assertFalse(result["committed"])
        self.assertEqual(result["state"]["revision"], 0)
        self.assertEqual(after["revision"], before["revision"])
        self.assertEqual(after["history_revisions"], before["history_revisions"])
        self.assertEqual(self.session.read(), self.source)

    def test_invalid_output_leaves_history_and_revision_unchanged(self):
        before = self.session.snapshot()
        with self.assertRaises(WorkflowValidationError):
            execute_pdf_workflow_operation(self.session, expected_revision=0, operation="bad", writer=lambda source: {"pdf_bytes": b"not a pdf"})
        after = self.session.snapshot()
        self.assertEqual(after["revision"], before["revision"])
        self.assertEqual(after["history_revisions"], before["history_revisions"])
        self.assertEqual(self.session.read(), self.source)

    def test_malformed_pdf_with_header_is_rejected_without_mutation(self):
        with self.assertRaisesRegex(WorkflowValidationError, "could not be validated"):
            execute_pdf_workflow_operation(self.session, expected_revision=0, operation="malformed", writer=lambda source: {"pdf_bytes": b"%PDF-1.7\\nnot a valid document"})
        self.assertEqual(self.session.snapshot()["revision"], 0)
        self.assertEqual(self.session.read(), self.source)

    def test_structural_preservation_failure_is_atomic(self):
        def writer(source):
            doc = pymupdf.open(stream=source, filetype="pdf")
            doc.new_page()
            output = doc.tobytes()
            doc.close()
            return {"pdf_bytes": output}
        with self.assertRaisesRegex(WorkflowValidationError, "preservation"):
            execute_pdf_workflow_operation(self.session, expected_revision=0, operation="bad_structure", writer=writer)
        self.assertEqual(self.session.snapshot()["revision"], 0)
        self.assertEqual(self.session.read(), self.source)

    def test_stale_revision_during_writer_does_not_overwrite_newer_edit(self):
        def racing_writer(source):
            self.session.commit(self._writer(source)["pdf_bytes"], expected_revision=0, operation="concurrent")
            return self._writer(source)
        with self.assertRaises(WorkflowRevisionConflict):
            execute_pdf_workflow_operation(self.session, expected_revision=0, operation="stale", writer=racing_writer)
        self.assertEqual(self.session.snapshot()["revision"], 1)
        self.assertEqual(self.session.snapshot()["history_revisions"], 2)
        self.assertIn("edited", pymupdf.open(stream=self.session.read(), filetype="pdf")[0].get_text())

    def test_mismatched_writer_source_fingerprint_is_rejected(self):
        def writer(source):
            result = self._writer(source)
            result["source_pdf_sha256"] = "0" * 64
            return result
        with self.assertRaisesRegex(WorkflowValidationError, "source fingerprint"):
            execute_pdf_workflow_operation(self.session, expected_revision=0, operation="bad_hash", writer=writer)
        self.assertEqual(self.session.snapshot()["revision"], 0)

if __name__ == "__main__":
    unittest.main()