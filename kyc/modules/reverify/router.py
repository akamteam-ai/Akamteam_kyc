"""HTTP surface for re-verification ("fast KYC", spec 08).

    POST   /v1/reverify/sessions                 {subject_ref, level} -> reverify_id + capture session
    POST   /v1/reverify/sessions/{id}/liveness   -> liveness session + its task(s)
    POST   /v1/reverify/sessions/{id}/finalize   -> ModuleResult: pass / review / fail
    GET    /v1/reverify/sessions/{id}            -> state, or the result
    GET    /v1/subjects/{subject_ref}            -> enrolled? locked? (never the face)
    DELETE /v1/subjects/{subject_ref}            -> forget the face
    POST   /v1/subjects/{subject_ref}/unlock     -> after an operator's look

Enrollment is `POST /v1/cases/{case_id}/enroll` (orchestrator): a face is
only ever enrolled from an approved case, never uploaded.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel

from kyc.api.access import current_customer
from kyc.core.config import get_settings
from kyc.core.schemas import ModuleResult
from kyc.modules.antispoof.router import get_pipeline as antispoof_pipeline
from kyc.modules.face_capture.router import get_pipeline as capture_pipeline
from kyc.modules.liveness.router import get_pipeline as liveness_pipeline
from kyc.modules.liveness.tasks import INSTRUCTIONS_EN, INSTRUCTIONS_FA

from .service import ReverifyService
from .store import build_store

router = APIRouter(tags=["reverify"])

_service: ReverifyService | None = None


def get_service() -> ReverifyService:
    global _service
    if _service is None:
        settings = get_settings()
        _service = ReverifyService(settings, store=build_store(settings), capture=capture_pipeline(),
                                   antispoof=antispoof_pipeline(), liveness=liveness_pipeline())
    return _service


class StartRequest(BaseModel):
    subject_ref: str
    level: Literal["standard", "high"] = "standard"


@router.post("/v1/reverify/sessions", status_code=201, summary="Start a re-verification")
def start(payload: StartRequest, service: ReverifyService = Depends(get_service),
          customer: str = Depends(current_customer)) -> dict:
    session = service.start(customer, payload.subject_ref, payload.level)
    return {"reverify_id": session.reverify_id, "capture_session_id": session.capture_session_id,
            "level": session.level, "liveness_tasks": service.task_count(session.level),
            "expires_in_s": service.settings.reverify.session_ttl_s}


@router.post("/v1/reverify/sessions/{reverify_id}/liveness", summary="Start liveness for this re-verification")
def liveness(reverify_id: str, service: ReverifyService = Depends(get_service),
             customer: str = Depends(current_customer)) -> dict:
    session = service.start_liveness(reverify_id, customer=customer)
    return {
        "liveness_session_id": session.session_id,
        "tasks": [{"task": t.name, "instruction_fa": INSTRUCTIONS_FA[t.name], "instruction_en": INSTRUCTIONS_EN[t.name]}
                  for t in session.tasks],
        "first_instruction_fa": INSTRUCTIONS_FA["BASELINE"],
    }


@router.post("/v1/reverify/sessions/{reverify_id}/finalize", response_model=ModuleResult,
             summary="Is it the same person?")
def finalize(reverify_id: str, service: ReverifyService = Depends(get_service),
             customer: str = Depends(current_customer)) -> ModuleResult:
    return service.finalize(reverify_id, customer=customer)


@router.get("/v1/reverify/sessions/{reverify_id}", summary="Re-verification state, or its result")
def view(reverify_id: str, service: ReverifyService = Depends(get_service),
         customer: str = Depends(current_customer)) -> dict:
    return service.view(reverify_id, customer=customer)


@router.get("/v1/subjects/{subject_ref}", summary="Is this customer enrolled?")
def subject(subject_ref: str, service: ReverifyService = Depends(get_service),
            customer: str = Depends(current_customer)) -> dict:
    return service.subject(customer, subject_ref)


@router.delete("/v1/subjects/{subject_ref}", status_code=204, summary="Forget this customer's face")
def delete_subject(subject_ref: str, service: ReverifyService = Depends(get_service),
                   customer: str = Depends(current_customer)) -> Response:
    service.delete_subject(customer, subject_ref)
    return Response(status_code=204)


@router.post("/v1/subjects/{subject_ref}/unlock", summary="Unlock after repeated failures")
def unlock(subject_ref: str, service: ReverifyService = Depends(get_service),
           customer: str = Depends(current_customer)) -> dict:
    return service.unlock(customer, subject_ref)
