"""Enrolled customers ("subjects"): the face each one was approved with.

One record per (customer, subject_ref) - `customer` is the tenant (whoever
holds the access code), `subject_ref` their own opaque id for the person.
The same subject_ref under two customers is two different people.

Biometric values (the embedding, the selfie and where the face is in it) are
the most sensitive thing this service keeps. In the sqlite store they are
encrypted with Fernet under KYC_REVERIFY_KEY; only bookkeeping (dates, model
name, lock, attempt times) is plain, so lockout can be counted without
decrypting anything.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np

from kyc.core.errors import KycError


class StoreMisconfigured(KycError):
    code = "subject_store_misconfigured"
    http_status = 500


@dataclass
class Attempt:
    at: float
    kind: str  # "pass" | "hard" | "soft" | "review"


@dataclass
class SubjectRecord:
    customer: str
    subject_ref: str
    case_id: str
    embedding: np.ndarray
    embedding_model: str
    enrolled_at: float
    policy_version: str
    # The enrolled selfie (JPEG) and its face, to re-embed after a model
    # change. None when store_reference_image is off.
    image: bytes | None = None
    face_box: tuple[float, float, float, float] | None = None
    kps: list | None = None
    locked_at: float | None = None
    attempts: list[Attempt] = field(default_factory=list)

    def count(self, kind: str, since: float) -> int:
        return sum(1 for a in self.attempts if a.kind == kind and a.at >= since)

    def public(self) -> dict:
        """What a client may see: never the embedding or the image."""
        return {
            "subject_ref": self.subject_ref,
            "enrolled": True,
            "enrolled_at": _iso(self.enrolled_at),
            "case_id": self.case_id,
            "embedding_model": self.embedding_model,
            "reference_image_kept": self.image is not None,
            "locked": self.locked_at is not None,
            "locked_at": _iso(self.locked_at) if self.locked_at else None,
            "attempts": len(self.attempts),
        }


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


class SubjectStore(Protocol):
    def get(self, customer: str, subject_ref: str) -> SubjectRecord | None: ...
    def put(self, record: SubjectRecord) -> None: ...
    def delete(self, customer: str, subject_ref: str) -> bool: ...


class MemorySubjectStore:
    """Per process, lost on restart. Tests and demos only."""

    def __init__(self) -> None:
        self._records: dict[tuple[str, str], SubjectRecord] = {}
        self._lock = threading.Lock()

    def get(self, customer: str, subject_ref: str) -> SubjectRecord | None:
        with self._lock:
            return self._records.get((customer, subject_ref))

    def put(self, record: SubjectRecord) -> None:
        with self._lock:
            self._records[(record.customer, record.subject_ref)] = record

    def delete(self, customer: str, subject_ref: str) -> bool:
        with self._lock:
            return self._records.pop((customer, subject_ref), None) is not None


_SCHEMA = """
CREATE TABLE IF NOT EXISTS subjects (
    customer        TEXT NOT NULL,
    subject_ref     TEXT NOT NULL,
    case_id         TEXT NOT NULL,
    embedding_model TEXT NOT NULL,
    enrolled_at     REAL NOT NULL,
    policy_version  TEXT NOT NULL,
    locked_at       REAL,
    attempts        TEXT NOT NULL,   -- json [[at, kind], ...]
    biometrics      BLOB NOT NULL,   -- Fernet(json: embedding, face_box, kps)
    image           BLOB,            -- Fernet(jpeg) or NULL
    PRIMARY KEY (customer, subject_ref)
)
"""


class SqliteSubjectStore:
    """A local file. Every biometric value is encrypted; a stolen database
    without the key holds dates and ids only."""

    def __init__(self, path: Path, key: str):
        if not key:
            raise StoreMisconfigured("KYC_REVERIFY_KEY is required for the sqlite subject store "
                                     "(scripts/archive_tool.py key makes one)")
        from cryptography.fernet import Fernet

        self._fernet = Fernet(key.encode())
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute(_SCHEMA)
        self._db.commit()
        self._lock = threading.Lock()

    def get(self, customer: str, subject_ref: str) -> SubjectRecord | None:
        with self._lock:
            row = self._db.execute(
                "SELECT case_id, embedding_model, enrolled_at, policy_version, locked_at, attempts, biometrics, "
                "image FROM subjects WHERE customer = ? AND subject_ref = ?", (customer, subject_ref)).fetchone()
        if row is None:
            return None
        case_id, model, enrolled_at, policy_version, locked_at, attempts, biometrics, image = row
        bio = json.loads(self._fernet.decrypt(biometrics))
        return SubjectRecord(
            customer=customer, subject_ref=subject_ref, case_id=case_id,
            embedding=np.asarray(bio["embedding"], np.float32), embedding_model=model, enrolled_at=enrolled_at,
            policy_version=policy_version,
            image=self._fernet.decrypt(image) if image is not None else None,
            face_box=tuple(bio["face_box"]) if bio.get("face_box") else None, kps=bio.get("kps"),
            locked_at=locked_at, attempts=[Attempt(at, kind) for at, kind in json.loads(attempts)],
        )

    def put(self, record: SubjectRecord) -> None:
        bio = {"embedding": [float(v) for v in record.embedding],
               "face_box": list(record.face_box) if record.face_box else None, "kps": record.kps}
        row = (
            record.customer, record.subject_ref, record.case_id, record.embedding_model, record.enrolled_at,
            record.policy_version, record.locked_at, json.dumps([[a.at, a.kind] for a in record.attempts]),
            self._fernet.encrypt(json.dumps(bio).encode()),
            self._fernet.encrypt(record.image) if record.image is not None else None,
        )
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO subjects VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", row)
            self._db.commit()

    def delete(self, customer: str, subject_ref: str) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM subjects WHERE customer = ? AND subject_ref = ?",
                                   (customer, subject_ref))
            self._db.commit()
            return cur.rowcount > 0


def build_store(settings) -> SubjectStore:
    cfg = settings.reverify
    if cfg.store == "sqlite":
        return SqliteSubjectStore(cfg.db_path, cfg.key)
    return MemorySubjectStore()
