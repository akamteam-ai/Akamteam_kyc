"""Re-verification ("fast KYC"): is the live person now the one approved before?

    enroll (from an approved case): its selfie -> embedding -> subject store
    session(subject_ref, level):
        02 capture (short) -> selfie, capture_id
          -> 05 liveness from that selfie, 1 task (2 at "high")
        finalize: 02 / 04 (on the still) / 05 results
                  + cosine(selfie, enrolled embedding) -> pass / review / fail
                  -> attempt recorded on the subject; too many failures lock it

The same chain as a full case without the card, and the same rule: the
server holds every link. The session starts the capture, liveness starts
from that capture, the comparison uses that capture and the reference from
the store - a client never sends a face, a score or an embedding, and never
gets one back (spec 08 R7).

Modules are reached through their public pipeline methods and injected, so
the suite runs with fakes.
"""

from __future__ import annotations

import logging
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from kyc.core.config import Settings, get_settings
from kyc.core.errors import CaptureNotFound, InvalidInput, KycError
from kyc.core.face.detector import Face
from kyc.core.face.embedder import FaceEmbedder, cosine
from kyc.core.face.registry import load_shared
from kyc.core.imaging import decode_image
from kyc.core.schemas import Decision, ModuleResult, Reason, Severity, Timer

from .store import Attempt, SubjectRecord, SubjectStore

logger = logging.getLogger("kyc.reverify")

MODULE_NAME = "reverify"
MODULE_VERSION = "0.1.0"
LEVELS = ("standard", "high")
MAX_ATTEMPTS_KEPT = 200

# Failures that say "this may not be the customer" - they count toward the
# lockout. Anything else that fails (timeout, face lost, a blurry still) is
# "soft": counted separately, with a higher limit.
# (`multiple_faces` is soft: someone walking behind the customer is common.)
HARD_CODES = frozenset({
    "not_same_person", "spoof_detected", "spoof_during_session", "face_changed", "still_face_mismatch",
})

_SUBJECT_REF = re.compile(r"^[A-Za-z0-9._:@-]{1,128}$")


class SubjectNotEnrolled(KycError):
    code = "not_enrolled"
    http_status = 404


class SubjectLocked(KycError):
    code = "subject_locked"
    http_status = 423


class ReverifyNotFound(KycError):
    code = "reverify_not_found"
    http_status = 404


class ReverifyConflict(KycError):
    code = "reverify_conflict"
    http_status = 409


@dataclass
class ReverifySession:
    reverify_id: str
    customer: str
    subject_ref: str
    level: str
    expires_at: float
    capture_session_id: str
    liveness_session_id: str | None = None
    result: ModuleResult | None = None
    # Kept server-side only (logs / a future operator view), never returned.
    similarity: float | None = None
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


def check_subject_ref(subject_ref: str) -> str:
    if not isinstance(subject_ref, str) or not _SUBJECT_REF.match(subject_ref):
        raise InvalidInput("subject_ref must be 1-128 characters of A-Z a-z 0-9 . _ : @ -",
                           code="invalid_subject_ref")
    return subject_ref


class ReverifyService:
    def __init__(self, settings: Settings | None = None, *, store: SubjectStore, capture, antispoof, liveness,
                 embedder_factory: Callable[[], FaceEmbedder] | None = None,
                 clock: Callable[[], float] = time.time):
        self.settings = settings or get_settings()
        self.store, self.capture, self.antispoof, self.liveness = store, capture, antispoof, liveness
        self._embedder_factory = embedder_factory or self._load_embedder
        self._embedder: FaceEmbedder | None = None
        self._clock = clock
        self._sessions: dict[str, ReverifySession] = {}
        self._lock = threading.Lock()
        # One subject is changed by one call at a time (attempts, lock).
        self._subject_locks: dict[tuple[str, str], threading.Lock] = {}

    def _load_embedder(self) -> FaceEmbedder:
        s = self.settings
        return load_shared(FaceEmbedder, s.model_path(s.reverify.embedding_model), providers=s.onnx_providers,
                           intra_threads=s.onnx_intra_threads)

    def _embed(self, jpeg: bytes, face_box, kps) -> np.ndarray:
        if self._embedder is None:
            self._embedder = self._embedder_factory()
        face = Face(box=tuple(face_box), score=1.0, kps=np.asarray(kps, np.float32))
        return np.asarray(self._embedder.embed(decode_image(jpeg), face), np.float32)

    def _subject_lock(self, customer: str, subject_ref: str) -> threading.Lock:
        with self._lock:
            return self._subject_locks.setdefault((customer, subject_ref), threading.Lock())

    # ------------------------------------------------------------------ subjects

    def enroll(self, customer: str, subject_ref: str, *, case_id: str, capture_id: str,
               policy_version: str) -> dict:
        """Store the selfie of an approved case as `subject_ref`'s reference.
        Only the orchestrator calls this, with a case it has checked."""
        cfg = self.settings.reverify
        check_subject_ref(subject_ref)
        capture = self.capture.get_capture(capture_id)
        if capture is None:
            raise CaptureNotFound("The case's selfie is no longer held; enroll right after finalize, or run "
                                  "a new case", code="selfie_expired")
        embedding = self._embed(capture.jpeg, capture.face_box, capture.kps)
        keep = cfg.store_reference_image
        record = SubjectRecord(
            customer=customer, subject_ref=subject_ref, case_id=case_id, embedding=embedding,
            embedding_model=cfg.embedding_model, enrolled_at=self._clock(), policy_version=policy_version,
            image=capture.jpeg if keep else None,
            face_box=tuple(float(v) for v in capture.face_box) if keep else None,
            kps=np.asarray(capture.kps, float).tolist() if keep else None,
        )
        with self._subject_lock(customer, subject_ref):
            self.store.put(record)  # a newer approved case replaces the reference, lock and history
        logger.info("enrolled subject %s of %s from case %s", subject_ref, customer, case_id)
        return record.public()

    def subject(self, customer: str, subject_ref: str) -> dict:
        record = self.store.get(customer, check_subject_ref(subject_ref))
        if record is None:
            raise SubjectNotEnrolled("This subject_ref is not enrolled")
        return record.public()

    def delete_subject(self, customer: str, subject_ref: str) -> None:
        with self._subject_lock(customer, check_subject_ref(subject_ref)):
            if not self.store.delete(customer, subject_ref):
                raise SubjectNotEnrolled("This subject_ref is not enrolled")
        logger.info("deleted subject %s of %s", subject_ref, customer)

    def unlock(self, customer: str, subject_ref: str) -> dict:
        """An operator of the customer decided the failures were not an attack."""
        with self._subject_lock(customer, check_subject_ref(subject_ref)):
            record = self.store.get(customer, subject_ref)
            if record is None:
                raise SubjectNotEnrolled("This subject_ref is not enrolled")
            record.locked_at = None
            record.attempts = [a for a in record.attempts if a.kind in ("pass", "review")]
            self.store.put(record)
            return record.public()

    def _usable_reference(self, record: SubjectRecord) -> SubjectRecord:
        """Raise if the reference cannot be used; re-embed it after a model change."""
        cfg = self.settings.reverify
        age_days = (self._clock() - record.enrolled_at) / 86400
        if age_days > cfg.max_reference_age_days:
            raise ReverifyConflict(f"The reference face is {age_days:.0f} days old; a full verification is "
                                   "needed", code="reference_outdated",
                                   message_fa="تصویر مرجع قدیمی است؛ احراز هویت کامل لازم است")
        if record.embedding_model != cfg.embedding_model:
            if record.image is None or record.face_box is None or record.kps is None:
                raise ReverifyConflict("The reference was made with another face model and its image was not "
                                       "kept; a full verification is needed", code="reference_outdated",
                                       message_fa="تصویر مرجع قدیمی است؛ احراز هویت کامل لازم است")
            record.embedding = self._embed(record.image, record.face_box, record.kps)
            record.embedding_model = cfg.embedding_model
            self.store.put(record)
            logger.info("re-embedded subject %s with %s", record.subject_ref, cfg.embedding_model)
        return record

    # ------------------------------------------------------------------ sessions

    def start(self, customer: str, subject_ref: str, level: str = "standard") -> ReverifySession:
        cfg = self.settings.reverify
        check_subject_ref(subject_ref)
        if level not in LEVELS:
            raise InvalidInput(f"level must be one of {', '.join(LEVELS)}", code="invalid_level")
        with self._subject_lock(customer, subject_ref):
            record = self.store.get(customer, subject_ref)
            if record is None:
                raise SubjectNotEnrolled("This subject_ref is not enrolled; run a full verification first",
                                         message_fa="این کاربر هنوز احراز هویت کامل نشده است")
            if record.locked_at is not None:
                raise SubjectLocked("Too many failed re-verifications; an operator must unlock, or run a full "
                                    "verification", message_fa="به‌دلیل تلاش‌های ناموفق زیاد، تأیید سریع "
                                    "قفل شده است")
            self._usable_reference(record)
        started = self.capture.start()
        now = self._clock()
        session = ReverifySession(
            reverify_id=secrets.token_urlsafe(16), customer=customer, subject_ref=subject_ref, level=level,
            expires_at=now + cfg.session_ttl_s, capture_session_id=started.session_id,
        )
        with self._lock:
            for rid in [r for r, s in self._sessions.items() if now - s.expires_at > cfg.session_ttl_s]:
                del self._sessions[rid]
            self._sessions[session.reverify_id] = session
        return session

    def get(self, reverify_id: str, customer: str | None = None) -> ReverifySession:
        with self._lock:
            session = self._sessions.get(reverify_id)
        if session is None or (customer is not None and session.customer != customer):
            raise ReverifyNotFound("Unknown or expired re-verification session")
        return session

    def _open(self, session: ReverifySession) -> None:
        if session.result is not None:
            raise ReverifyConflict("This re-verification is already finalized", code="reverify_finalized")
        if self._clock() >= session.expires_at:
            raise ReverifyConflict("This re-verification has expired; start a new one", code="reverify_expired")

    def task_count(self, level: str) -> int:
        cfg = self.settings.reverify
        return cfg.tasks_high if level == "high" else cfg.tasks_standard

    def start_liveness(self, reverify_id: str, *, customer: str | None = None):
        session = self.get(reverify_id, customer)
        with session.lock:
            self._open(session)
            if session.liveness_session_id is not None:
                # One liveness per session: a failed one is a failed attempt,
                # not something to retry against the same session.
                raise ReverifyConflict("Liveness already started for this re-verification",
                                       code="liveness_already_started")
            capture_id = self._capture_id(session)
            if capture_id is None:
                raise ReverifyConflict("Take the selfie before liveness", code="selfie_missing")
            live = self.liveness.start(capture_id, task_count=self.task_count(session.level))
            session.liveness_session_id = live.session_id
            return live

    def _selfie(self, session: ReverifySession) -> ModuleResult | None:
        try:
            return self.capture.result(session.capture_session_id)
        except KycError as exc:
            if exc.http_status >= 500:
                raise
            return None  # still capturing, or gone

    def _capture_id(self, session: ReverifySession) -> str | None:
        selfie = self._selfie(session)
        return selfie.data.get("capture_id") if selfie is not None else None

    # ------------------------------------------------------------------ finalize

    def finalize(self, reverify_id: str, *, customer: str | None = None) -> ModuleResult:
        session = self.get(reverify_id, customer)
        with session.lock:
            if session.result is not None:
                return session.result  # idempotent
            self._open(session)
            selfie = self._selfie(session)
            missing = []
            if selfie is None:
                missing.append("selfie")
            if session.liveness_session_id is None:
                missing.append("liveness")
            if missing:
                raise ReverifyConflict(f"Steps not done yet: {', '.join(missing)}", code="reverify_incomplete",
                                       details={"missing": missing})
            try:
                liveness = self.liveness.result(session.liveness_session_id)
            except KycError as exc:
                if exc.http_status >= 500:
                    liveness = None
                else:
                    raise ReverifyConflict("Liveness has not finished yet", code="liveness_not_finished",
                                           details={"missing": ["liveness"]}) from exc

            with self._subject_lock(session.customer, session.subject_ref):
                record = self.store.get(session.customer, session.subject_ref)
                if record is None:  # deleted while the session ran
                    raise SubjectNotEnrolled("This subject_ref is no longer enrolled")
                result = self._decide(session, record, selfie, liveness)
                self._record_attempt(record, result)
            session.result = result
            logger.info("reverify %s subject %s: %s (similarity %s)", session.reverify_id, session.subject_ref,
                        result.decision.value, session.similarity)
            return result

    def _decide(self, session: ReverifySession, record: SubjectRecord, selfie: ModuleResult,
                liveness: ModuleResult | None) -> ModuleResult:
        cfg = self.settings.reverify
        with Timer() as timer:
            reasons: list[Reason] = []
            steps: dict[str, dict] = {"selfie": _summary(selfie)}
            capture_id = selfie.data.get("capture_id")
            reasons += _blocking(selfie)

            antispoof = None
            if capture_id is not None:
                try:
                    antispoof = self.antispoof.verify(capture_id)
                except CaptureNotFound:
                    antispoof = None
                except KycError as exc:
                    if exc.http_status < 500:
                        raise
                    reasons.append(_unavailable("antispoof"))
            steps["antispoof"] = _summary(antispoof)
            reasons += _blocking(antispoof)

            steps["liveness"] = _summary(liveness)
            if liveness is None:
                reasons.append(_unavailable("liveness"))
            reasons += _blocking(liveness)

            band = None
            capture = self.capture.get_capture(capture_id) if capture_id else None
            if capture is None:
                reasons.append(Reason.error("selfie_expired", "The selfie of this session is no longer held",
                                            "عکس این جلسه دیگر در دسترس نیست؛ دوباره تلاش کنید"))
            else:
                similarity = cosine(record.embedding, self._embed(capture.jpeg, capture.face_box, capture.kps))
                session.similarity = round(similarity, 4)
                if similarity >= cfg.accept_above:
                    band = "match"
                elif similarity < cfg.review_below:
                    band = "no_match"
                    reasons.append(Reason.error("not_same_person", "Not the person who was verified before",
                                                "این فرد با شخصی که قبلاً احراز هویت شده یکی نیست"))
                else:
                    band = "uncertain"
                    reasons.append(Reason.warn("uncertain_match",
                                               "Not sure this is the person who was verified before",
                                               "تطابق با چهرهٔ ثبت‌شده قطعی نیست و بررسی دستی لازم است"))

            if any(r.severity is Severity.ERROR for r in reasons):
                decision = Decision.FAIL
            elif any(r.severity is Severity.WARN for r in reasons):
                decision = Decision.REVIEW
            else:
                decision = Decision.PASS
            data = {
                "subject_ref": session.subject_ref,
                "level": session.level,
                "decision_band": band,
                "capture_id": capture_id,
                "liveness_session_id": session.liveness_session_id,
                "enrolled_at": record.public()["enrolled_at"],
                "steps": steps,
            }
        # The score says how the decision went, never how close the faces
        # were: a returned similarity lets an attacker climb toward the line.
        score = {Decision.PASS: 1.0, Decision.REVIEW: 0.5, Decision.FAIL: 0.0}[decision]
        return ModuleResult(module=MODULE_NAME, version=MODULE_VERSION, decision=decision, score=score,
                            reasons=reasons, data=data, elapsed_ms=round(timer.ms, 1))

    def _record_attempt(self, record: SubjectRecord, result: ModuleResult) -> None:
        cfg = self.settings.reverify
        now = self._clock()
        if result.decision is Decision.PASS:
            kind = "pass"
        elif result.decision is Decision.REVIEW:
            kind = "review"
        else:
            kind = "hard" if any(r.code in HARD_CODES for r in result.errors) else "soft"
        record.attempts = [*record.attempts, Attempt(now, kind)][-MAX_ATTEMPTS_KEPT:]
        since = now - cfg.failure_window_s
        if record.count("hard", since) >= cfg.max_failures or record.count("soft", since) >= cfg.max_soft_failures:
            record.locked_at = record.locked_at or now
            logger.warning("subject %s of %s locked after repeated failures", record.subject_ref, record.customer)
        self.store.put(record)

    def view(self, reverify_id: str, *, customer: str | None = None) -> dict:
        session = self.get(reverify_id, customer)
        with session.lock:
            return {
                "reverify_id": session.reverify_id,
                "subject_ref": session.subject_ref,
                "level": session.level,
                "capture_session_id": session.capture_session_id,
                "liveness_session_id": session.liveness_session_id,
                "result": session.result.model_dump() if session.result is not None else None,
                "expires_in_s": max(0, round(session.expires_at - self._clock())),
            }


def _blocking(result: ModuleResult | None) -> list[Reason]:
    """A step's errors and warnings, as they are (codes unchanged)."""
    if result is None:
        return []
    out = [r for r in result.reasons if r.severity is not Severity.INFO]
    if result.decision is Decision.FAIL and not any(r.severity is Severity.ERROR for r in out):
        out.append(Reason.error(f"{result.module}_failed", f"{result.module} did not pass", "این مرحله رد شد"))
    elif result.decision is Decision.REVIEW and not out:
        out.append(Reason.warn(f"{result.module}_review", f"{result.module} needs review", "بررسی دستی لازم است"))
    return out


def _unavailable(step: str) -> Reason:
    return Reason.warn("module_unavailable", f"{step} could not run", "این بررسی انجام نشد و بررسی دستی لازم است",
                       field=step)


def _summary(result: ModuleResult | None) -> dict:
    """Decision and reason codes only - no scores, no images."""
    if result is None:
        return {"status": "not_run"}
    return {"status": "done", "decision": result.decision.value,
            "reasons": [r.code for r in result.reasons if r.severity is not Severity.INFO]}
