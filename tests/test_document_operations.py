"""Tests for Alfalqi's transactional document operation model."""

import unittest
from uuid import uuid4

from document_model import DocumentObject, DocumentPage, DocumentSnapshot, EngineObjectRef, Rect
from document_operations import (
    DocumentOperation,
    DocumentOperationHistory,
    MAX_TRANSACTION_OPERATIONS,
    MAX_HISTORY_ENTRIES,
    OperationTransaction,
    ReadOnlyObjectError,
    RevisionConflictError,
    USER_OBJECT_ORIGIN,
)


class DocumentOperationTests(unittest.TestCase):
    def setUp(self):
        self.document_id = str(uuid4())
        self.page_id = str(uuid4())
        self.page = DocumentPage(self.page_id, 0, 600, 800)
        self.snapshot = DocumentSnapshot(
            document_id=self.document_id,
            revision=0,
            pages=(self.page,),
            source_sha256="a" * 64,
        )
        self.history = DocumentOperationHistory(self.snapshot)

    def user_object(self, *, bounds=None, object_id=None, kind="text"):
        return DocumentObject(
            object_id=object_id or str(uuid4()),
            page_id=self.page_id,
            kind=kind,
            bounds=bounds or Rect(20, 30, 120, 70),
            text="ملاحظة",
            editable=True,
            metadata={"origin": USER_OBJECT_ORIGIN},
        )

    def transaction(self, revision, *operations, label="Test edit"):
        return OperationTransaction(
            document_id=self.document_id,
            expected_revision=revision,
            operations=operations,
            label=label,
        )

    def test_add_move_resize_rotate_and_delete_user_objects(self):
        item = self.user_object()
        added = self.history.apply(self.transaction(0, DocumentOperation.add_object(item)))
        self.assertEqual(added.revision, 1)
        self.assertEqual(added.objects, (item,))

        moved = self.history.apply(self.transaction(
            1, DocumentOperation.move_object(item.object_id, Rect(40, 150, 140, 190))
        ))
        self.assertEqual(moved.objects[0].bounds, Rect(40, 150, 140, 190))

        resized = self.history.apply(self.transaction(
            2, DocumentOperation.resize_object(item.object_id, Rect(40, 150, 240, 210))
        ))
        self.assertEqual(resized.objects[0].bounds.width, 200)
        self.assertEqual(resized.objects[0].bounds.height, 60)

        rotated = self.history.apply(self.transaction(
            3, DocumentOperation.rotate_object(item.object_id, 450)
        ))
        self.assertEqual(rotated.objects[0].metadata["alfalqi_transform"]["rotation_degrees"], 90)
        self.assertEqual(rotated.objects[0].bounds, resized.objects[0].bounds)

        deleted = self.history.apply(self.transaction(
            4, DocumentOperation.delete_object(item.object_id)
        ))
        self.assertEqual(deleted.objects, ())
        self.assertTrue(self.history.can_undo)

    def test_imported_objects_are_read_only_even_if_editable_flag_is_forged(self):
        source_ref = EngineObjectRef("pymupdf", "page:0/span:0", "b" * 64)
        imported = DocumentObject(
            object_id=str(uuid4()),
            page_id=self.page_id,
            kind="text",
            bounds=Rect(20, 30, 120, 70),
            source_refs=(source_ref,),
            text="نص أصلي",
            editable=True,
            metadata={"origin": USER_OBJECT_ORIGIN},
        )
        base = DocumentSnapshot(
            self.document_id, 0, (self.page,), (imported,), source_sha256="a" * 64
        )
        journal = DocumentOperationHistory(base)
        with self.assertRaises(ReadOnlyObjectError):
            journal.apply(self.transaction(
                0, DocumentOperation.move_object(imported.object_id, Rect(30, 40, 130, 80))
            ))
        self.assertEqual(journal.snapshot.objects[0].bounds, imported.bounds)
        self.assertFalse(journal.can_undo)

    def test_imported_object_without_user_origin_is_read_only(self):
        imported = DocumentObject(
            object_id=str(uuid4()),
            page_id=self.page_id,
            kind="image",
            bounds=Rect(10, 10, 80, 80),
            editable=False,
            metadata={"origin": "pymupdf"},
        )
        base = DocumentSnapshot(self.document_id, 0, (self.page,), (imported,))
        journal = DocumentOperationHistory(base)
        with self.assertRaises(ReadOnlyObjectError):
            journal.apply(self.transaction(0, DocumentOperation.delete_object(imported.object_id)))

    def test_add_rejects_objects_not_marked_as_user_created(self):
        forged = DocumentObject(
            object_id=str(uuid4()),
            page_id=self.page_id,
            kind="text",
            bounds=Rect(10, 10, 80, 40),
            editable=True,
        )
        with self.assertRaises(ReadOnlyObjectError):
            self.history.apply(self.transaction(0, DocumentOperation.add_object(forged)))
        self.assertEqual(self.history.snapshot.objects, ())

    def test_move_cannot_change_size_and_resize_must_stay_on_page(self):
        item = self.user_object()
        self.history.apply(self.transaction(0, DocumentOperation.add_object(item)))
        with self.assertRaisesRegex(ValueError, "move must preserve"):
            self.history.apply(self.transaction(
                1, DocumentOperation.move_object(item.object_id, Rect(30, 40, 150, 90))
            ))
        with self.assertRaisesRegex(ValueError, "inside the page"):
            self.history.apply(self.transaction(
                1, DocumentOperation.resize_object(item.object_id, Rect(30, 40, 700, 90))
            ))
        self.assertEqual(self.history.snapshot.revision, 1)
        self.assertEqual(self.history.snapshot.objects[0].bounds, item.bounds)

    def test_transaction_is_atomic_when_later_operation_fails(self):
        item = self.user_object()
        self.history.apply(self.transaction(0, DocumentOperation.add_object(item)))
        before = self.history.snapshot
        tx = self.transaction(
            1,
            DocumentOperation.move_object(item.object_id, Rect(40, 50, 140, 90)),
            DocumentOperation.resize_object(item.object_id, Rect(40, 50, 800, 90)),
        )
        with self.assertRaises(ValueError):
            self.history.apply(tx)
        self.assertIs(self.history.snapshot, before)
        self.assertEqual(self.history.snapshot.objects[0].bounds, item.bounds)
        self.assertFalse(self.history.can_redo)

    def test_undo_redo_restore_content_and_keep_revision_monotonic(self):
        item = self.user_object()
        self.history.apply(self.transaction(0, DocumentOperation.add_object(item)))
        self.history.apply(self.transaction(
            1, DocumentOperation.move_object(item.object_id, Rect(40, 50, 140, 90))
        ))

        undone = self.history.undo(expected_revision=2)
        self.assertEqual(undone.revision, 3)
        self.assertEqual(undone.objects[0].bounds, item.bounds)
        self.assertTrue(self.history.can_redo)

        redone = self.history.redo(expected_revision=3)
        self.assertEqual(redone.revision, 4)
        self.assertEqual(redone.objects[0].bounds, Rect(40, 50, 140, 90))
        self.assertTrue(self.history.can_undo)

        undone_again = self.history.undo(expected_revision=4)
        self.assertEqual(undone_again.revision, 5)
        self.assertEqual(undone_again.objects[0].bounds, item.bounds)

    def test_new_commit_after_undo_clears_redo_branch(self):
        item = self.user_object()
        self.history.apply(self.transaction(0, DocumentOperation.add_object(item)))
        self.history.undo(expected_revision=1)
        self.assertTrue(self.history.can_redo)

        other = self.user_object(bounds=Rect(150, 150, 250, 200))
        committed = self.history.apply(self.transaction(
            2, DocumentOperation.add_object(other)
        ))
        self.assertEqual(committed.revision, 3)
        self.assertFalse(self.history.can_redo)
        self.assertEqual([obj.object_id for obj in committed.objects], [other.object_id])

    def test_stale_revisions_and_wrong_document_are_rejected(self):
        item = self.user_object()
        with self.assertRaises(RevisionConflictError):
            self.history.apply(self.transaction(1, DocumentOperation.add_object(item)))
        with self.assertRaises(RevisionConflictError):
            self.history.undo(expected_revision=2)
        other_doc = OperationTransaction(
            document_id=str(uuid4()),
            expected_revision=0,
            operations=(DocumentOperation.add_object(item),),
        )
        with self.assertRaisesRegex(ValueError, "different document"):
            self.history.apply(other_doc)

    def test_transaction_serialization_is_json_compatible(self):
        item = self.user_object()
        operation = DocumentOperation.add_object(item)
        tx = self.transaction(0, operation, label="Add note")
        encoded = tx.to_dict()
        self.assertEqual(encoded["operations"][0]["object"]["metadata"]["origin"], USER_OBJECT_ORIGIN)
        self.assertEqual(encoded["operations"][0]["object"]["bounds"]["x0"], 20)
        self.assertEqual(encoded["label"], "Add note")

    def test_duplicate_operation_ids_and_oversized_transactions_are_rejected(self):
        operation = DocumentOperation.add_object(self.user_object())
        with self.assertRaisesRegex(ValueError, "unique"):
            OperationTransaction(
                self.document_id, 0, (operation, operation)
            )
        with self.assertRaisesRegex(ValueError, "at most"):
            OperationTransaction(
                self.document_id,
                0,
                tuple(DocumentOperation.rotate_object(str(uuid4()), 0) for _ in range(MAX_TRANSACTION_OPERATIONS + 1)),
            )

    def test_history_limit_is_bounded(self):
        journal = DocumentOperationHistory(self.snapshot, max_history=1)
        first = self.user_object()
        journal.apply(OperationTransaction(self.document_id, 0, (DocumentOperation.add_object(first),)))
        journal.apply(OperationTransaction(
            self.document_id, 1, (DocumentOperation.move_object(first.object_id, Rect(30, 40, 130, 80)),)
        ))
        journal.undo(expected_revision=2)
        self.assertEqual(journal.snapshot.objects[0].bounds, first.bounds)
        self.assertEqual(journal.snapshot.revision, 3)
        self.assertTrue(journal.can_undo is False)
        self.assertTrue(journal.can_redo)


    def test_rotated_extent_must_remain_inside_page(self):
        item = self.user_object(bounds=Rect(550, 100, 590, 180))
        self.history.apply(self.transaction(0, DocumentOperation.add_object(item)))
        before = self.history.snapshot
        with self.assertRaisesRegex(ValueError, "including rotation"):
            self.history.apply(self.transaction(1, DocumentOperation.rotate_object(item.object_id, 90)))
        self.assertIs(self.history.snapshot, before)
        self.assertEqual(self.history.snapshot.revision, 1)

    def test_move_checks_current_rotated_extent(self):
        item = self.user_object(bounds=Rect(480, 100, 520, 180))
        self.history.apply(self.transaction(0, DocumentOperation.add_object(item)))
        self.history.apply(self.transaction(1, DocumentOperation.rotate_object(item.object_id, 90)))
        before = self.history.snapshot
        with self.assertRaisesRegex(ValueError, "including rotation"):
            self.history.apply(self.transaction(2, DocumentOperation.move_object(item.object_id, Rect(550, 100, 590, 180))))
        self.assertIs(self.history.snapshot, before)

    def test_boolean_rotation_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "finite"):
            DocumentOperation.rotate_object(str(uuid4()), True)

    def test_non_overlay_kinds_are_read_only(self):
        item = self.user_object(kind="form_field")
        with self.assertRaises(ReadOnlyObjectError):
            self.history.apply(self.transaction(0, DocumentOperation.add_object(item)))
        self.assertEqual(self.history.snapshot.objects, ())

    def test_history_limit_has_a_hard_upper_bound(self):
        with self.assertRaisesRegex(ValueError, "between 1 and"):
            DocumentOperationHistory(self.snapshot, max_history=MAX_HISTORY_ENTRIES + 1)

    def test_transaction_payload_round_trips_all_operation_types(self):
        item = self.user_object()
        transaction = self.transaction(
            0,
            DocumentOperation.add_object(item),
            DocumentOperation.move_object(item.object_id, Rect(30, 40, 130, 80)),
            DocumentOperation.resize_object(item.object_id, Rect(30, 40, 150, 90)),
            DocumentOperation.rotate_object(item.object_id, 45),
            DocumentOperation.delete_object(item.object_id),
            label="Round trip operations",
        )
        decoded = OperationTransaction.from_dict(transaction.to_dict())
        self.assertEqual(decoded.to_dict(), transaction.to_dict())

    def test_transaction_decoder_rejects_unknown_fields(self):
        payload = self.transaction(
            0, DocumentOperation.add_object(self.user_object())
        ).to_dict()
        payload["unexpected"] = True
        with self.assertRaisesRegex(ValueError, "exactly"):
            OperationTransaction.from_dict(payload)

    def test_transaction_decoder_rejects_imported_objects(self):
        imported_ref = EngineObjectRef("pymupdf", "page:0/span:imported", "c" * 64)
        imported = DocumentObject(
            object_id=str(uuid4()), page_id=self.page_id, kind="text",
            bounds=Rect(20, 20, 100, 40), source_refs=(imported_ref,),
            text="Original PDF text", editable=True, metadata={"origin": USER_OBJECT_ORIGIN},
        )
        payload = self.transaction(0, DocumentOperation.add_object(imported)).to_dict()
        with self.assertRaises(ReadOnlyObjectError):
            OperationTransaction.from_dict(payload)

    def test_transaction_decoder_rejects_oversized_payload(self):
        payload = self.transaction(
            0, DocumentOperation.add_object(self.user_object())
        ).to_dict()
        payload["padding"] = "x" * (2 * 1024 * 1024)
        with self.assertRaisesRegex(ValueError, "2 MB"):
            OperationTransaction.from_dict(payload)

if __name__ == "__main__":
    unittest.main()
