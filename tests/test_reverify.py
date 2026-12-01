"""Re-verification (spec 08) with fake modules: the decision, lockout, tenancy,
enrollment from an approved case only, and the encrypted store."""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from kyc.api.app import app
from kyc.core.config import OrchestratorSettings, ReverifySettings, Settings
from kyc.core.errors import ModelNotAvailable
from kyc.core.schemas import Decision, ModuleResult, Reason
from kyc.modules.orchestrator.router import get_service as case_service
from kyc.modules.orchestrator.service import CaseConflict, CaseService
from kyc.modules.reverify.router import get_service as reverify_service
from kyc.modules.reverify.service import (
    ReverifyConflict,
    ReverifyService,
    SubjectLocked,
    SubjectNotEnrolled,
)
from kyc.modules.reverify.store import MemorySubjectStore, SqliteSubjectStore, SubjectRecord

from .test_orchestrator import Fakes, full_case


def _unit(*v):
    v = np.asarray(v, np.float32)
    return v / np.linalg.norm(v)


# A "person" is a flat grey selfie; the fake embedder maps the grey level to
# a vector, so each test picks who stands in front of the camera.
FACES = {
    100: _unit(1, 0, 0),          # the customer
    110: _unit(1, 0.3, 0),        # the customer on another day (cos 0.96)
    150: _unit(0.5, 0.866, 0),    # not sure (cos 0.50)
    200: _unit(0, 1, 0),          # someone else (cos 0)
}


def jpeg(grey: int) -> bytes:
    return cv2.imencode(".jpg", np.full((160, 160, 3), grey, np.uint8))[1].tobytes()


class FakeEmbedder:
    def embed(self, img, face):
        grey = min(FACES, key=lambda g: abs(g - float(img.mean())))
        return FACES[grey]


def result(module, decision=Decision.PASS, *reasons, **data):
    return ModuleResult(module=module, decision=decision, score=0.9, reasons=list(reasons), data=data)


class Camera:
    """Face capture + anti-spoof + liveness, faked. `person` is who is in front of it."""

    def __init__(self, person=100):
        self.person = person
        self.spoof = result("antispoof")
        self.live = result("liveness")
        self.captures: dict[str, SimpleNamespace] = {}
        self.liveness_tasks: list[int] = []
        self._n = 0

    def start(self, check_modes=None):
        self._n += 1
        return SimpleNamespace(session_id=f"cap-session-{self._n}")

    def result(self, session_id):
        cid = session_id.replace("cap-session", "cap")
        self.captures[cid] = SimpleNamespace(jpeg=jpeg(self.person), face_box=(10, 10, 150, 150),
                                             kps=np.array([[50, 60], [110, 60], [80, 90], [55, 120], [105, 120]]))
        return result("face_quality", capture_id=cid)

    def get_capture(self, capture_id):
        return self.captures.get(capture_id)

    # anti-spoof
    def verify(self, capture_id):
        if self.spoof == "down":
            raise ModelNotAvailable("model missing")
        return self.spoof

    # liveness (another object in production; one fake is enough here)
    def start_liveness(self, capture_id, task_count=None):
        self.liveness_tasks.append(task_count)
        return SimpleNamespace(session_id=f"live-{capture_id}",
                               tasks=[SimpleNamespace(name="BLINK")] * task_count)


class Liveness:
    def __init__(self, camera):
        self.camera = camera

    def start(self, capture_id, task_count=None):
        return self.camera.start_liveness(capture_id, task_count)

    def result(self, session_id):
        return self.camera.live


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


def make(camera=None, store=None, clock=None, **cfg):
    camera = camera or Camera()
    svc = ReverifyService(Settings(reverify=ReverifySettings(**cfg)), store=store or MemorySubjectStore(),
                          capture=camera, antispoof=camera, liveness=Liveness(camera),
                          embedder_factory=FakeEmbedder, clock=clock or Clock())
    return svc, camera


def enroll(svc, camera, customer="acme", ref="user-1", person=100):
    camera.person = person
    cid = camera.result("cap-session-enroll").data["capture_id"]
    return svc.enroll(customer, ref, case_id="case-1", capture_id=cid, policy_version="p1")


def run(svc, camera, person=100, customer="acme", ref="user-1", level="standard") -> ModuleResult:
    camera.person = person
    session = svc.start(customer, ref, level)
    svc.start_liveness(session.reverify_id, customer=customer)
    return svc.finalize(session.reverify_id, customer=customer)


# ------------------------------------------------------------------ decision


def test_the_same_person_passes_and_nothing_numeric_leaks():
    svc, cam = make()
    enroll(svc, cam)
    out = run(svc, cam, person=110)
    assert out.decision is Decision.PASS and out.data["decision_band"] == "match"
    dumped = out.model_dump_json()
    assert "similarity" not in dumped and "embedding" not in dumped
    assert out.score in (0.0, 0.5, 1.0)  # the decision, not the distance


def test_someone_else_fails():
    svc, cam = make()
    enroll(svc, cam)
    out = run(svc, cam, person=200)
    assert out.decision is Decision.FAIL
    assert [r.code for r in out.errors] == ["not_same_person"]


def test_an_unsure_match_goes_to_review():
    svc, cam = make()
    enroll(svc, cam)
    out = run(svc, cam, person=150)
    assert out.decision is Decision.REVIEW and out.data["decision_band"] == "uncertain"


def test_a_spoof_fails_even_with_the_right_face():
    svc, cam = make()
    enroll(svc, cam)
    cam.spoof = result("antispoof", Decision.FAIL, Reason.error("spoof_detected", "x", "x"))
    out = run(svc, cam, person=100)
    assert out.decision is Decision.FAIL and "spoof_detected" in {r.code for r in out.errors}


def test_a_module_that_cannot_run_never_passes():
    svc, cam = make()
    enroll(svc, cam)
    cam.spoof = "down"
    assert run(svc, cam).decision is Decision.REVIEW


def test_level_sets_the_number_of_liveness_tasks():
    svc, cam = make()
    enroll(svc, cam)
    run(svc, cam, level="standard")
    run(svc, cam, level="high")
    assert cam.liveness_tasks == [1, 2]


def test_finalize_needs_every_step_and_is_idempotent():
    svc, cam = make()
    enroll(svc, cam)
    session = svc.start("acme", "user-1")
    with pytest.raises(ReverifyConflict) as exc:
        svc.finalize(session.reverify_id)
    assert exc.value.details["missing"] == ["liveness"]
    svc.start_liveness(session.reverify_id)
    with pytest.raises(ReverifyConflict):
        svc.start_liveness(session.reverify_id)  # one liveness per session
    first = svc.finalize(session.reverify_id)
    assert svc.finalize(session.reverify_id) is first


# ------------------------------------------------------------------ lockout


def test_repeated_failures_lock_and_an_operator_unlocks():
    svc, cam = make(max_failures=3)
    enroll(svc, cam)
    for _ in range(3):
        assert run(svc, cam, person=200).decision is Decision.FAIL
    with pytest.raises(SubjectLocked):
        svc.start("acme", "user-1")
    assert svc.subject("acme", "user-1")["locked"] is True
    svc.unlock("acme", "user-1")
    assert run(svc, cam, person=100).decision is Decision.PASS


def test_soft_failures_have_their_own_higher_limit():
    svc, cam = make(max_failures=1, max_soft_failures=3)
    enroll(svc, cam)
    cam.live = result("liveness", Decision.FAIL, Reason.error("task_timeout", "x", "x"))
    run(svc, cam)
    run(svc, cam)  # two timeouts: not locked by max_failures=1
    svc.start("acme", "user-1")
    run(svc, cam)
    with pytest.raises(SubjectLocked):
        svc.start("acme", "user-1")


def test_failures_outside_the_window_are_forgotten():
    clock = Clock()
    svc, cam = make(clock=clock, max_failures=2, failure_window_s=3600)
    enroll(svc, cam)
    run(svc, cam, person=200)
    clock.now += 7200
    run(svc, cam, person=200)
    svc.start("acme", "user-1")  # still open: only one failure in the last hour


# ------------------------------------------------------------------ subjects


def test_not_enrolled_and_tenants_are_apart():
    svc, cam = make()
    enroll(svc, cam, customer="acme")
    with pytest.raises(SubjectNotEnrolled):
        svc.start("globex", "user-1")  # same subject_ref, another customer
    with pytest.raises(SubjectNotEnrolled):
        svc.start("acme", "user-2")


def test_an_old_reference_needs_full_kyc():
    clock = Clock()
    svc, cam = make(clock=clock, max_reference_age_days=30)
    enroll(svc, cam)
    clock.now += 31 * 86400
    with pytest.raises(ReverifyConflict) as exc:
        svc.start("acme", "user-1")
    assert exc.value.code == "reference_outdated"


def test_a_new_face_model_re_embeds_the_kept_image_or_asks_for_full_kyc():
    store = MemorySubjectStore()
    svc, cam = make(store=store)
    enroll(svc, cam)
    store.get("acme", "user-1").embedding_model = "old-model.onnx"
    svc.start("acme", "user-1")
    assert store.get("acme", "user-1").embedding_model == svc.settings.reverify.embedding_model

    svc2, cam2 = make(store_reference_image=False)
    enroll(svc2, cam2)
    svc2.store.get("acme", "user-1").embedding_model = "old-model.onnx"
    with pytest.raises(ReverifyConflict) as exc:
        svc2.start("acme", "user-1")
    assert exc.value.code == "reference_outdated"


def test_delete_forgets_the_face():
    svc, cam = make()
    enroll(svc, cam)
    svc.delete_subject("acme", "user-1")
    with pytest.raises(SubjectNotEnrolled):
        svc.start("acme", "user-1")


def test_a_bad_subject_ref_is_refused():
    svc, cam = make()
    with pytest.raises(Exception) as exc:
        enroll(svc, cam, ref="0012345679 Ali Rezaei")
    assert getattr(exc.value, "code", None) == "invalid_subject_ref"


# ------------------------------------------------------------------ enrollment from a case


def case_service_with(fakes, **cfg):
    return CaseService(Settings(orchestrator=OrchestratorSettings(**cfg)), ocr=fakes, capture=fakes,
                       antispoof=fakes, face_match=fakes, liveness=fakes)


def test_only_an_approved_case_is_enrolled_with_its_own_selfie():
    calls = []

    def enroll_fn(customer, ref, **kw):
        calls.append((customer, ref, kw["capture_id"]))
        return {"subject_ref": ref}

    svc = case_service_with(Fakes())
    cid = full_case(svc)
    with pytest.raises(CaseConflict) as exc:
        svc.enroll(cid, "user-1", enroll_fn)
    assert exc.value.code == "case_not_finalized"
    svc.finalize(cid)
    svc.enroll(cid, "user-1", enroll_fn)
    assert calls == [("local", "user-1", "cap-1")]
    with pytest.raises(CaseConflict) as exc:
        svc.enroll(cid, "user-2", enroll_fn)  # one face, two accounts
    assert exc.value.code == "case_already_enrolled"

    review = case_service_with(Fakes(match=result("face_match", Decision.REVIEW,
                                                  Reason.warn("faces_match_uncertain", "x", "x"))))
    rid = full_case(review)
    review.finalize(rid)
    with pytest.raises(CaseConflict) as exc:
        review.enroll(rid, "user-1", enroll_fn)
    assert exc.value.code == "case_not_approved"


# ------------------------------------------------------------------ store


def test_sqlite_store_keeps_biometrics_encrypted(tmp_path):
    key = Fernet.generate_key().decode()
    db = tmp_path / "subjects.sqlite3"
    store = SqliteSubjectStore(db, key)
    image = jpeg(100)
    store.put(SubjectRecord(customer="acme", subject_ref="user-1", case_id="c1", embedding=FACES[100],
                            embedding_model="m.onnx", enrolled_at=1.0, policy_version="p1", image=image,
                            face_box=(1, 2, 3, 4), kps=[[1, 2]] * 5))
    back = SqliteSubjectStore(db, key).get("acme", "user-1")  # survives a restart
    assert np.allclose(back.embedding, FACES[100]) and back.image == image and back.face_box == (1, 2, 3, 4)
    raw = db.read_bytes()
    assert image[:200] not in raw
    row = sqlite3.connect(db).execute("SELECT biometrics FROM subjects").fetchone()[0]
    assert b"embedding" not in row
    assert store.get("globex", "user-1") is None
    assert store.delete("acme", "user-1") and store.get("acme", "user-1") is None


def test_sqlite_store_needs_a_key(tmp_path):
    with pytest.raises(Exception) as exc:
        SqliteSubjectStore(tmp_path / "s.sqlite3", "")
    assert exc.value.code == "subject_store_misconfigured"


# ------------------------------------------------------------------ API


def test_api_enroll_then_reverify():
    fakes = Fakes()
    cases = case_service_with(fakes)
    svc, cam = make()
    # the case's selfie, as face capture would hold it
    fakes.get_capture = lambda cid: SimpleNamespace(jpeg=jpeg(100), face_box=(10, 10, 150, 150),
                                                    kps=np.array([[50, 60], [110, 60], [80, 90], [55, 120],
                                                                  [105, 120]]))
    svc.capture = SimpleNamespace(get_capture=fakes.get_capture, start=cam.start, result=cam.result)
    app.dependency_overrides[case_service] = lambda: cases
    app.dependency_overrides[reverify_service] = lambda: svc
    try:
        client = TestClient(app)
        cid = full_case(cases)
        assert client.post(f"/v1/cases/{cid}/enroll", json={"subject_ref": "user-1"}).status_code == 409
        cases.finalize(cid)
        enrolled = client.post(f"/v1/cases/{cid}/enroll", json={"subject_ref": "user-1"}).json()
        assert enrolled["enrolled"] is True and "embedding" not in enrolled

        svc.capture = cam
        cam.person = 110
        started = client.post("/v1/reverify/sessions", json={"subject_ref": "user-1"})
        assert started.status_code == 201
        rid = started.json()["reverify_id"]
        assert len(client.post(f"/v1/reverify/sessions/{rid}/liveness").json()["tasks"]) == 1
        out = client.post(f"/v1/reverify/sessions/{rid}/finalize").json()
        assert out["decision"] == "pass" and "similarity" not in str(out)
        assert client.get(f"/v1/reverify/sessions/{rid}").json()["result"]["decision"] == "pass"

        assert client.post("/v1/reverify/sessions", json={"subject_ref": "nobody"}).status_code == 404
        assert client.get("/v1/subjects/user-1").json()["attempts"] == 1
        assert client.delete("/v1/subjects/user-1").status_code == 204
        assert client.get("/v1/subjects/user-1").status_code == 404
    finally:
        app.dependency_overrides.clear()
