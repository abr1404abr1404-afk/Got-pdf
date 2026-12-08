"""Password protection and authenticated unlocking for PDF files."""
from __future__ import annotations

import pymupdf

MAX_UNLOCK_PAGES = 200
MAX_PROTECT_PAGES = 200
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 256
DEFAULT_PERMISSIONS = int(pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_COPY)


def protect_pdf_bytes(
    data: bytes,
    user_password: str,
    owner_password: str,
    permissions: int = DEFAULT_PERMISSIONS,
) -> bytes:
    """Encrypt a PDF with AES-256 and explicit user/owner passwords.

    The default permission set allows printing and copying but disallows
    document modification, annotation, form filling and assembly. PDF reader
    implementations may interpret permission flags differently; encryption is
    not a substitute for access control over the file itself.
    """
    for value, label in ((user_password, "كلمة مرور الفتح"), (owner_password, "كلمة مرور المالك")):
        if not isinstance(value, str) or not MIN_PASSWORD_LENGTH <= len(value) <= MAX_PASSWORD_LENGTH:
            raise ValueError(f"{label} يجب أن تكون بين 8 و256 حرفًا.")
    if user_password == owner_password:
        raise ValueError("يجب أن تختلف كلمة مرور الفتح عن كلمة مرور المالك.")
    if isinstance(permissions, bool) or not isinstance(permissions, int) or permissions < 0:
        raise ValueError("صلاحيات PDF غير صالحة.")
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ValueError("الملف ليس PDF صالحًا.") from exc
    try:
        if document.needs_pass:
            raise ValueError("افتح ملف PDF المحمي أولًا قبل تعيين كلمة مرور جديدة.")
        if document.page_count < 1 or document.page_count > MAX_PROTECT_PAGES:
            raise ValueError("عدد صفحات الملف يتجاوز الحد المسموح للحماية.")
        output = document.tobytes(
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw=owner_password,
            user_pw=user_password,
            permissions=permissions,
            garbage=4,
            deflate=True,
            clean=True,
        )
        if not output.startswith(b"%PDF-"):
            raise ValueError("تعذّر إنشاء نسخة PDF محمية.")
        with pymupdf.open(stream=output, filetype="pdf") as verified:
            if not verified.needs_pass:
                raise ValueError("لم يتم تفعيل حماية كلمة المرور على الملف الناتج.")
            if verified.authenticate(user_password) <= 0:
                raise ValueError("تعذّر التحقق من كلمة مرور الفتح للنسخة الناتجة.")
        return output
    finally:
        document.close()


def unlock_pdf_bytes(data: bytes, password: str) -> bytes:
    if not isinstance(password, str) or not password or len(password) > 256:
        raise ValueError("أدخل كلمة مرور صحيحة لا تتجاوز 256 حرفًا.")
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ValueError("الملف ليس PDF صالحًا.") from exc
    try:
        if not document.needs_pass:
            return data
        auth = document.authenticate(password)
        if auth <= 0:
            raise ValueError("كلمة المرور غير صحيحة.")
        if document.page_count < 1 or document.page_count > MAX_UNLOCK_PAGES:
            raise ValueError("عدد صفحات الملف يتجاوز الحد المسموح لفك القفل.")
        if auth != 4 and not (document.permissions & pymupdf.PDF_PERM_MODIFY):
            raise PermissionError("كلمة المرور صحيحة، لكن مالك الملف لم يسمح بالتعديل. يلزم إذن المالك.")
        output = document.tobytes(
            encryption=pymupdf.PDF_ENCRYPT_NONE,
            garbage=4,
            deflate=True,
            clean=True,
        )
        if not output.startswith(b"%PDF-"):
            raise ValueError("تعذّر إنشاء نسخة PDF مفتوحة.")
        return output
    finally:
        document.close()
