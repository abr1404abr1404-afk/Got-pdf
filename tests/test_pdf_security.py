import unittest

import pymupdf

from pdf_security import protect_pdf_bytes, unlock_pdf_bytes


class PdfSecurityTests(unittest.TestCase):
    def encrypted_pdf(self):
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, 72), "Password protected")
        data = doc.tobytes(
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw="owner-test",
            user_pw="user-test",
            permissions=int(pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_COPY),
        )
        doc.close()
        return data


    def test_protect_pdf_encrypts_with_distinct_user_and_owner_passwords(self):
        source = pymupdf.open()
        page = source.new_page()
        page.insert_text((72, 72), "Confidential document")
        original = source.tobytes()
        source.close()

        protected = protect_pdf_bytes(original, "user-pass-123", "owner-pass-456")
        with pymupdf.open(stream=protected, filetype="pdf") as document:
            self.assertTrue(document.needs_pass)
            self.assertEqual(document.authenticate("wrong-password"), 0)
            self.assertGreater(document.authenticate("user-pass-123"), 0)
            self.assertIn("Confidential document", document[0].get_text())
            self.assertFalse(document.permissions & pymupdf.PDF_PERM_MODIFY)

        with pymupdf.open(stream=protected, filetype="pdf") as document:
            self.assertGreater(document.authenticate("owner-pass-456"), 0)
            self.assertTrue(document.permissions & pymupdf.PDF_PERM_MODIFY)

    def test_protect_rejects_short_or_identical_passwords(self):
        source = pymupdf.open()
        source.new_page()
        data = source.tobytes()
        source.close()
        with self.assertRaises(ValueError):
            protect_pdf_bytes(data, "short", "owner-pass-456")
        with self.assertRaises(ValueError):
            protect_pdf_bytes(data, "same-pass-123", "same-pass-123")

    def test_protect_rejects_already_encrypted_pdf(self):
        data = self.encrypted_pdf()
        with self.assertRaises(ValueError):
            protect_pdf_bytes(data, "user-pass-123", "owner-pass-456")

    def test_wrong_password_is_rejected(self):
        with self.assertRaises(ValueError):
            unlock_pdf_bytes(self.encrypted_pdf(), "wrong")

    def test_owner_password_produces_unencrypted_copy(self):
        result = unlock_pdf_bytes(self.encrypted_pdf(), "owner-test")
        with pymupdf.open(stream=result, filetype="pdf") as doc:
            self.assertFalse(doc.needs_pass)
            self.assertIn("Password protected", doc[0].get_text())

    def test_plain_pdf_is_returned_unchanged(self):
        doc = pymupdf.open()
        doc.new_page()
        data = doc.tobytes()
        doc.close()
        self.assertEqual(unlock_pdf_bytes(data, "unused"), data)


if __name__ == "__main__":
    unittest.main()
