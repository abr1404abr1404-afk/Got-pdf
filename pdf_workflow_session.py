"""Shared byte-level PDF workflow sessions with optimistic revisions and undo/redo.

The source PDF is immutable. Every accepted engine result becomes a new PDF
revision in one bounded journal, regardless of which adapter produced it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
import threading
import time
from uuid import uuid4


MAX_SESSIONS = 4
MAX_SESSION_STORE_BYTES = 160 * 1024 * 1024
MAX_SESSION_HISTORY_BYTES = 24 * 1024 * 1024
SESSION_TTL_SECONDS = 30 * 60
MAX_HISTORY_REVISIONS = 50


class WorkflowRevisionConflict(ValueError):
    """An operation was prepared against a stale PDF revision."""


@dataclass(slots=True)
class PDFWorkflowSession:
    session_id: str
    current_bytes: bytes
    source_sha256: str
    revision: int = 0
    journal: list[dict] = field(default_factory=list)
    _history: list[bytes] = field(default_factory=list, repr=False)
    _cursor: int = 0
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)
    updated_at: float = field(default_factory=time.monotonic, repr=False)
    _store: "PDFWorkflowSessionStore | None" = field(default=None, repr=False, compare=False)

    @classmethod
    def open(cls, pdf_bytes: bytes) -> "PDFWorkflowSession":
        payload = bytes(pdf_bytes)
        if not payload.startswith(b"%PDF-"):
            raise ValueError("The workflow source must be a PDF.")
        return cls(
            session_id=str(uuid4()),
            current_bytes=payload,
            source_sha256=sha256(payload).hexdigest(),
            _history=[payload],
        )

    @property
    def current_sha256(self) -> str:
        with self._lock:
            return sha256(self.current_bytes).hexdigest()

    @property
    def can_undo(self) -> bool:
        with self._lock:
            return self._cursor > 0

    @property
    def can_redo(self) -> bool:
        with self._lock:
            return self._cursor + 1 < len(self._history)

    def snapshot(self) -> dict:
        with self._lock:
            self.updated_at = time.monotonic()
            return {
                "session_id": self.session_id,
                "source_sha256": self.source_sha256,
                "current_sha256": sha256(self.current_bytes).hexdigest(),
                "revision": self.revision,
                "history_revisions": len(self._history),
                "can_undo": self._cursor > 0,
                "can_redo": self._cursor + 1 < len(self._history),
                "journal": [dict(item) for item in self.journal[-100:]],
            }

    def read(self, *, expected_revision: int | None = None) -> bytes:
        with self._lock:
            self._check_revision(expected_revision)
            self.updated_at = time.monotonic()
            return self.current_bytes

    def commit(
        self,
        output_bytes: bytes,
        *,
        expected_revision: int,
        operation: str,
        report: dict | None = None,
    ) -> dict:
        if self._store is not None:
            return self._store._commit(
                self,
                output_bytes,
                expected_revision=expected_revision,
                operation=operation,
                report=report,
            )
        with self._lock:
            return self._commit_locked(
                output_bytes,
                expected_revision=expected_revision,
                operation=operation,
                report=report,
            )

    def _commit_locked(
        self,
        output_bytes: bytes,
        *,
        expected_revision: int,
        operation: str,
        report: dict | None = None,
    ) -> dict:
        """Commit while the caller holds this session's lock."""
        output = bytes(output_bytes)
        if not output.startswith(b"%PDF-"):
            raise ValueError("An engine adapter returned invalid PDF bytes.")
        self._check_revision(expected_revision)
        if output == self.current_bytes:
            self.updated_at = time.monotonic()
            return self.snapshot()
        before_hash = sha256(self.current_bytes).hexdigest()
        del self._history[self._cursor + 1:]
        self._history.append(output)
        self._cursor += 1
        while (
            len(self._history) > 1
            and (
                len(self._history) > MAX_HISTORY_REVISIONS + 1
                or sum(len(item) for item in self._history) > MAX_SESSION_HISTORY_BYTES
            )
        ):
            del self._history[0]
            self._cursor -= 1
        self.revision += 1
        self.current_bytes = output
        self.journal.append({
            "revision": self.revision,
            "operation": str(operation)[:80],
            "status": "committed",
            "before_sha256": before_hash,
            "after_sha256": sha256(output).hexdigest(),
            "report": dict(report or {}),
        })
        if len(self.journal) > 100:
            del self.journal[:len(self.journal) - 100]
        self.updated_at = time.monotonic()
        return self.snapshot()

    def undo(self, *, expected_revision: int) -> dict:
        with self._lock:
            self._check_revision(expected_revision)
            if self._cursor == 0:
                raise IndexError("There is no PDF workflow revision to undo.")
            before = self.current_bytes
            self._cursor -= 1
            self.current_bytes = self._history[self._cursor]
            self.revision += 1
            self.journal.append({
                "revision": self.revision,
                "operation": "undo",
                "status": "committed",
                "before_sha256": sha256(before).hexdigest(),
                "after_sha256": sha256(self.current_bytes).hexdigest(),
            })
            if len(self.journal) > 100:
                del self.journal[:len(self.journal) - 100]
            self.updated_at = time.monotonic()
            return self.snapshot()

    def redo(self, *, expected_revision: int) -> dict:
        with self._lock:
            self._check_revision(expected_revision)
            if self._cursor + 1 >= len(self._history):
                raise IndexError("There is no PDF workflow revision to redo.")
            before = self.current_bytes
            self._cursor += 1
            self.current_bytes = self._history[self._cursor]
            self.revision += 1
            self.journal.append({
                "revision": self.revision,
                "operation": "redo",
                "status": "committed",
                "before_sha256": sha256(before).hexdigest(),
                "after_sha256": sha256(self.current_bytes).hexdigest(),
            })
            if len(self.journal) > 100:
                del self.journal[:len(self.journal) - 100]
            self.updated_at = time.monotonic()
            return self.snapshot()

    def _check_revision(self, expected_revision: int | None) -> None:
        if expected_revision is not None and expected_revision != self.revision:
            raise WorkflowRevisionConflict(
                f"Expected revision {expected_revision}, current revision is {self.revision}."
            )


class PDFWorkflowSessionStore:
    """Bounded process-local store; deployment must use one worker or sticky routing."""

    def __init__(self, *, max_sessions: int = MAX_SESSIONS, ttl_seconds: int = SESSION_TTL_SECONDS):
        self._max_sessions = max_sessions
        self._ttl_seconds = ttl_seconds
        self._sessions: dict[str, PDFWorkflowSession] = {}
        self._lock = threading.RLock()

    def create(self, pdf_bytes: bytes) -> PDFWorkflowSession:
        session = PDFWorkflowSession.open(pdf_bytes)
        with self._lock:
            self._prune()
            if len(self._sessions) >= self._max_sessions:
                raise OverflowError("PDF workflow session capacity is full; retry after an active session expires.")
            stored_bytes = sum(
                sum(len(item) for item in current._history)
                for current in self._sessions.values()
            )
            if stored_bytes + len(session.current_bytes) > MAX_SESSION_STORE_BYTES:
                raise OverflowError("PDF workflow session memory budget is full; close or wait for an active session to expire.")
            session._store = self
            self._sessions[session.session_id] = session
        return session

    def _commit(
        self,
        session: PDFWorkflowSession,
        output_bytes: bytes,
        *,
        expected_revision: int,
        operation: str,
        report: dict | None = None,
    ) -> dict:
        """Serialize commits and preflight the store-wide memory budget."""
        with self._lock:
            if self._sessions.get(session.session_id) is not session:
                raise KeyError("PDF workflow session was not found or has expired.")
            with session._lock:
                output = bytes(output_bytes)
                if not output.startswith(b"%PDF-"):
                    raise ValueError("An engine adapter returned invalid PDF bytes.")
                session._check_revision(expected_revision)
                if output != session.current_bytes:
                    projected_history = list(session._history[:session._cursor + 1])
                    projected_history.append(output)
                    while (
                        len(projected_history) > 1
                        and (
                            len(projected_history) > MAX_HISTORY_REVISIONS + 1
                            or sum(len(item) for item in projected_history)
                            > MAX_SESSION_HISTORY_BYTES
                        )
                    ):
                        del projected_history[0]
                    other_sessions_bytes = sum(
                        sum(len(item) for item in current._history)
                        for current in self._sessions.values()
                        if current is not session
                    )
                    projected_store_bytes = other_sessions_bytes + sum(
                        len(item) for item in projected_history
                    )
                    if projected_store_bytes > MAX_SESSION_STORE_BYTES:
                        raise OverflowError(
                            "PDF workflow session memory budget is full; the edit was not committed."
                        )
                return session._commit_locked(
                    output,
                    expected_revision=expected_revision,
                    operation=operation,
                    report=report,
                )

    def get(self, session_id: str) -> PDFWorkflowSession:
        with self._lock:
            self._prune()
            session = self._sessions.get(str(session_id))
            if session is None:
                raise KeyError("PDF workflow session was not found or has expired.")
            session.updated_at = time.monotonic()
            return session

    def _prune(self) -> None:
        now = time.monotonic()
        expired = [
            key for key, session in self._sessions.items()
            if now - session.updated_at > self._ttl_seconds
        ]
        for key in expired:
            del self._sessions[key]


__all__ = [
    "PDFWorkflowSession", "PDFWorkflowSessionStore",
    "WorkflowRevisionConflict", "MAX_HISTORY_REVISIONS",
]
