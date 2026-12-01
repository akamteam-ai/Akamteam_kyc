"""What Swagger (/docs) and ReDoc (/redoc) show: an overview, a description
of every endpoint, its inputs and outputs, and example values filled in.

Kept apart from the routers on purpose: the routers say what the API does,
this file explains it to someone integrating it. `apply` adds the texts to the
schema FastAPI generates; a test checks that every endpoint here exists and
every endpoint has an entry, so the two cannot drift apart silently.

Example values are invented (a made-up person and a valid-looking national id
0012345679); nothing here comes from a real card.
"""

from __future__ import annotations

from typing import Any

PROFILES = ["ir_national_card_front", "iq_national_card_front"]

OVERVIEW = """
Identity verification (KYC) over HTTP: read an ID card, take a guided selfie,
check that the person is live and is the person on the card, and get one
verdict.

**Persian guide / راهنمای فارسی:** `docs/API.fa.md` in the repository.
**English guide:** `docs/API.md`.

## Start here

1. Click **Authorize** (top right), paste your access code, click Authorize.
   Every `/v1` call needs it (header `X-Access-Code`).
2. Try `GET /v1/ocr/profiles`: the document types this server reads.
3. Try `POST /v1/ocr/document` with a photo of a card: open it, click
   **Try it out**, choose a file, pick the `profile`, click **Execute**.

## Two ways to use the API

* **A verification case** (section *cases*, recommended): open a case, send the
  card photo, run the selfie and liveness from the camera, then `finalize`
  gives one verdict: `approved`, `manual_review` or `rejected`.
* **Fast re-verification** (section *reverify*): a customer approved before
  comes back (a withdrawal, say). Enroll the approved case once, then a short
  selfie + one liveness move says whether it is the same person.
* **Single checks**: call one module on its own, for example only OCR.

The selfie, anti-spoof and liveness steps need a live camera stream (a phone
or web front end sends frames). They cannot be done from Swagger by hand,
except one frame at a time to see the answers.

## Every check answers in the same shape

```json
{"module": "ocr", "decision": "pass", "score": 0.93,
 "reasons": [{"code": "...", "severity": "info", "message_en": "...", "message_fa": "..."}],
 "data": {}, "elapsed_ms": 812.4}
```

* `decision`: `pass`, `review` (a person should look) or `fail`.
* `score`: 0 to 1, how sure the module is that the check passed.
* `reasons`: what was found. Branch on `code`; show `message_fa` / `message_en`
  to people. `severity`: `info` = neutral, `warn` = leads to review,
  `error` = leads to fail.
* `data`: the module's own output, described on each endpoint.

## When a request cannot be processed

The answer is an error instead: `{"error": "<code>", "message": "...",
"message_fa": "...", "details": {}}` with HTTP 400 (bad input), 401 (access
code), 404 (unknown or expired id), 409 (step closed or missing), 413 (file
over 12 MB), 422 (photo unusable) or 503 (server problem).

## Images

JPEG, PNG, WebP or BMP, up to 12 MB. Send the **original photo**: do not
shrink or recompress it, that costs reading accuracy and hides edits from the
forensics check. Short side at least 200 px (below: refused), below 400 px
the result goes to review. Every image endpoint also has a `/base64` twin
that takes JSON.
"""

TAGS = [
    {"name": "cases", "description": "**Start here for a full verification.** One case = one person: card, "
     "selfie, liveness, then one verdict. The server keeps every intermediate result."},
    {"name": "reverify", "description": "**Fast re-verification of a customer approved before.** After an "
     "approved case, `POST /v1/cases/{case_id}/enroll` keeps its selfie under your own `subject_ref`. Later, "
     "a short selfie and one liveness move answer: same person or not. No similarity is ever returned."},
    {"name": "ocr", "description": "Read an ID card: the values on it (national id, names, dates), "
     "the portrait, and how sure each value is."},
    {"name": "face-capture", "description": "The guided selfie. The camera streams frames, the server says "
     "what to fix (closer, more light, look straight), then takes one still photo: the selfie, "
     "identified by `capture_id`. There is no endpoint that accepts a selfie file, on purpose."},
    {"name": "face-match", "description": "Is the person of the selfie the person on the card?"},
    {"name": "antispoof", "description": "Is the selfie a live face, not a photo of a screen or a print?"},
    {"name": "liveness", "description": "Short tasks in front of the camera (turn the head, blink) to prove "
     "a live person is there, checked against the selfie."},
    {"name": "forensics", "description": "Signs that a card photo was edited or re-photographed. "
     "Advisory only (review at most); not shown to the person being verified."},
    {"name": "ops", "description": "Service health and which customer an access code belongs to."},
]

# ------------------------------------------------------------------ examples

R = lambda code, sev, en, fa, field=None: {  # noqa: E731 - a reason, short
    "code": code, "severity": sev, "message_en": en, "message_fa": fa, "field": field}


def envelope(module: str, decision: str, score: float, reasons: list, data: dict, ms: float) -> dict:
    return {"module": module, "version": "0.1.0", "decision": decision, "score": score,
            "reasons": reasons, "data": data, "elapsed_ms": ms}


OCR_IR = envelope("ocr", "pass", 0.94, [], {
    "profile": "ir_national_card_front", "country": "IR", "source_size": [1600, 1010],
    "values": {"national_id": "0012345679", "first_name": "علی", "last_name": "رضایی",
               "father_name": "حسین", "birth_date": "1370/05/12", "expiry_date": "1408/03/01"},
    "fields": {"national_id": {"key": "national_id", "label_fa": "کد ملی", "label_en": "National ID",
                               "kind": "digits", "raw": "۰۰۱۲۳۴۵۶۷۹", "value": "0012345679",
                               "confidence": 0.99, "low_confidence": False, "box": [412, 118, 690, 162]}},
    "missing_fields": [],
    "derived": {"birth_date_gregorian": "1991-08-03", "age": 35, "national_id_valid": True},
    "quality": {"sharpness": 182.4, "brightness": 151.2, "glare_ratio": 0.002},
    "portrait_base64": None, "card_base64": None,
}, 1240.5)

OCR_IQ = envelope("ocr", "pass", 0.9, [
    R("field_blank", "info", "This card has no surname", "این کارت «لقب» ندارد", "last_name"),
], {
    "profile": "iq_national_card_front", "country": "IQ",
    "values": {"national_id": "199012345678", "first_name": "أحمد", "father_name": "محمد",
               "grandfather_name": "علي", "last_name": None, "mother_name": "فاطمة",
               "mother_father_name": "حسن", "sex": "ذكر", "blood_group": "O+", "document_number": "A1234567"},
    "missing_fields": ["last_name"],
}, 1388.0)

OCR_BAD_PHOTO = envelope("ocr", "fail", 0.0, [
    R("card_blurry", "error", "Card is out of focus (sharpness 21.3 < 60)",
      "تصویر کارت تار است؛ لطفاً دوباره و واضح‌تر عکس بگیرید"),
], {"profile": "ir_national_card_front", "values": {}, "missing_fields": ["national_id", "first_name"]}, 310.2)

FRAME_SEARCHING = {
    "state": "SEARCHING",
    "primary_hint": {"code": "face_too_small", "message_fa": "نزدیک‌تر بیایید",
                     "message_en": "Face is too small in frame"},
    "hints": [{"code": "face_too_small", "severity": "error", "message_fa": "نزدیک‌تر بیایید",
               "message_en": "Face is too small in frame"}],
    "capture_id": None, "frames_seen": 12, "expires_in_s": 108.4,
}
FRAME_READY = {"state": "READY_FOR_STILL", "primary_hint": None, "hints": [], "capture_id": None,
               "frames_seen": 31, "expires_in_s": 96.0}
STILL_OK = {"state": "CAPTURED", "primary_hint": None, "hints": [], "capture_id": "cap_9f2c1e7a",
            "frames_seen": 31, "expires_in_s": 95.1}

CAPTURE_RESULT = envelope("face_quality", "pass", 1.0, [], {
    "capture_id": "cap_9f2c1e7a", "source": "still", "face_box": [402, 310, 868, 902],
    "frames_seen": 31, "stills_rejected": 0, "selfie_base64": None,
}, 2.1)

FACE_MATCH = envelope("face_match", "pass", 0.62, [], {
    "capture_id": "cap_9f2c1e7a", "model": "buffalo_l", "similarity": 0.5731,
    "thresholds": {"accept_above": 0.45, "reject_below": 0.25},
    "reference_face": {"box": [21.0, 30.5, 140.2, 182.0], "det_score": 0.81, "faces_found": 1},
}, 420.7)

ANTISPOOF = envelope("antispoof", "pass", 0.97, [], {
    "capture_id": "cap_9f2c1e7a", "retake": False, "live_score": 0.9712,
    "thresholds": {"accept_above": 0.4, "reject_below": 0.2},
}, 95.3)

LIVENESS_START = {
    "session_id": "lv_4d8e0b21",
    "tasks": [{"task": "TURN_LEFT", "instruction_fa": "سرتان را به سمت چپ بچرخانید",
               "instruction_en": "Turn your head to the left"},
              {"task": "BLINK", "instruction_fa": "چشم‌هایتان را یک ثانیه ببندید، بعد باز کنید",
               "instruction_en": "Close your eyes for a second, then open them"}],
    "task_time_limit_s": 8.0, "first_instruction_fa": "مستقیم به دوربین نگاه کنید",
}
LIVENESS_FRAME = {
    "state": "RUNNING", "step": "TURN_LEFT", "instruction_fa": "سرتان را به سمت چپ بچرخانید",
    "instruction_en": "Turn your head to the left", "task_index": 0, "total_tasks": 2,
    "time_remaining_s": 6.2, "hint": None, "failure": None,
}
LIVENESS_RESULT = envelope("liveness", "pass", 1.0, [], {
    "capture_id": "cap_9f2c1e7a", "state": "VERIFIED",
    "tasks": [{"task": "TURN_LEFT", "done": True}, {"task": "BLINK", "done": True}],
    "frames_seen": 48, "identity_min_similarity": 0.71, "live_score_median": 0.93,
}, 3.4)

FORENSICS = envelope("forensics", "review", 0.55, [
    R("edit_suspected", "warn", "Signs of editing around the name field", "نشانه‌های ویرایش در اطراف فیلد نام",
      "first_name"),
], {"signals": {"first_name": {"ela": 0.71, "noise": 0.42}}, "calibration_version": "1"}, 980.0)

CASE_OPENED = {"case_id": "Vt3kQ9xZr2bL8mN1aP0sYw", "expires_in_s": 1800, "require_liveness": True,
               "policy_version": "1"}
CASE_VERDICT = {
    "case_id": "Vt3kQ9xZr2bL8mN1aP0sYw", "verdict": "approved", "policy_version": "1",
    "blocking_reasons": [], "review_score": 0.0,
    "values": OCR_IR["data"]["values"], "derived": OCR_IR["data"]["derived"],
    "steps": {
        "document": {"status": "done", "decision": "pass", "score": 0.94, "reasons": []},
        "selfie": {"status": "done", "decision": "pass", "score": 1.0, "reasons": []},
        "antispoof": {"status": "done", "decision": "pass", "score": 0.97, "reasons": []},
        "face_match": {"status": "done", "decision": "pass", "score": 0.62, "reasons": []},
        "liveness": {"status": "done", "decision": "pass", "score": 1.0, "reasons": []},
        "forensics": {"status": "not_run"},
    },
    "module_results": {"document": "... the full result of each step ..."},
    "attempts": {"document": 1, "selfie": 1, "liveness": 1},
    "decided_at": "2026-11-29T10:00:00Z", "archived": True,
}
CASE_REVIEW = {**CASE_VERDICT, "verdict": "manual_review", "review_score": 0.4,
               "blocking_reasons": [{"step": "face_match", "code": "faces_match_uncertain", "outcome": "review"}],
               "steps": {**CASE_VERDICT["steps"],
                         "face_match": {"status": "done", "decision": "review", "score": 0.4,
                                        "reasons": ["faces_match_uncertain"]}}}

ERRORS = {
    400: ("invalid_input", "Could not decode image; expected jpg/png/webp/bmp", None),
    401: ("access_denied", "A valid access code is required", "کد دسترسی معتبر نیست"),
    404: ("session_not_found", "Unknown or expired session", None),
    409: ("session_closed", "The session is already closed", None),
    413: ("payload_too_large", "Upload exceeds 12582912 bytes", None),
    422: ("image_quality", "Image is too small (150x95); the short side must be at least 200px",
          "تصویر خیلی کوچک است (150×95 پیکسل)؛ ضلع کوتاه باید دست‌کم 200 پیکسل باشد."),
    423: ("subject_locked", "Too many failed re-verifications; an operator must unlock, or run a full verification",
          "به‌دلیل تلاش‌های ناموفق زیاد، تأیید سریع قفل شده است"),
    503: ("model_not_available", "A model file this module needs is missing", None),
}
ERROR_TEXT = {
    400: "The file is not an image, or the request is malformed.",
    401: "No access code, or a wrong one. Click **Authorize** and paste your code.",
    404: "The id is unknown or has expired (or belongs to another access code). Start again.",
    409: "This step is already closed, or earlier steps are missing (`details.missing`).",
    413: "The file is over 12 MB.",
    422: "The photo cannot be used (too small, unreadable): show `message_fa` and ask for a new photo.",
    423: "Too many failed re-verifications for this subject: unlock it after a look "
         "(`POST /v1/subjects/{subject_ref}/unlock`) or run a full verification.",
    503: "A server-side problem. Try again later and tell us.",
}

SESSION_ID = {"description": "The `session_id` you got when the session was started.", "example": "s_3b9a7f10"}
LIVENESS_ID = {"description": "The `session_id` from `POST /v1/liveness/sessions` (or `liveness_session_id` "
               "of a case).", "example": "lv_4d8e0b21"}
SUBJECT_REF = {"description": "Your own stable id for the customer (1-128 of `A-Z a-z 0-9 . _ : @ -`). "
               "Not a national id or a phone number. Only visible to your access code.", "example": "user-48213"}
REVERIFY_ID = {"description": "The `reverify_id` from `POST /v1/reverify/sessions`.",
               "example": "Rv8mQ2xZk1pL7nB3cT0aYw"}
SUBJECT = {"subject_ref": "user-48213", "enrolled": True, "enrolled_at": "2026-11-29T10:00:05Z",
           "case_id": "Vt3kQ9xZr2bL8mN1aP0sYw", "embedding_model": "buffalo_l_w600k_r50.onnx",
           "reference_image_kept": True, "locked": False, "locked_at": None, "attempts": 0}
REVERIFY_PASS = {
    "module": "reverify", "version": "0.1.0", "decision": "pass", "score": 1.0, "reasons": [],
    "data": {"subject_ref": "user-48213", "level": "standard", "decision_band": "match",
             "capture_id": "cap_9f2c1e7a", "liveness_session_id": "lv_4d8e0b21",
             "enrolled_at": "2026-11-29T10:00:05Z",
             "steps": {"selfie": {"status": "done", "decision": "pass", "reasons": []},
                       "antispoof": {"status": "done", "decision": "pass", "reasons": []},
                       "liveness": {"status": "done", "decision": "pass", "reasons": []}}},
    "elapsed_ms": 41.0,
}
REVERIFY_FAIL = {**REVERIFY_PASS, "decision": "fail", "score": 0.0,
                 "reasons": [R("not_same_person", "error", "Not the person who was verified before",
                               "این فرد با شخصی که قبلاً احراز هویت شده یکی نیست")],
                 "data": {**REVERIFY_PASS["data"], "decision_band": "no_match"}}
CASE_ID = {"description": "The `case_id` from `POST /v1/cases`.", "example": CASE_OPENED["case_id"]}
CAPTURE_ID = {"description": "The selfie: `capture_id` from a finished face-capture session "
              "(`GET /v1/face-capture/sessions/{session_id}/result` → `data.capture_id`).",
              "example": "cap_9f2c1e7a"}
B64 = {"description": "The image as base64, raw or as a data URL (`data:image/jpeg;base64,...`).",
       "example": "/9j/4AAQSkZJRgABAQAAAQABAAD..."}
PROFILE = {"description": "Document type. `ir_national_card_front` = Iranian national card (front), "
           "`iq_national_card_front` = Iraqi national card (front). See `GET /v1/ocr/profiles`.",
           "enum": PROFILES, "default": "ir_national_card_front"}
FRAME = {"description": "One camera frame, JPEG (about 960 px wide is enough)."}

OCR_FORM = {
    "file": {"description": "Photo of the **front** of the card, as the camera took it (JPEG/PNG/WebP, ≤ 12 MB)."},
    "profile": PROFILE,
    "return_portrait": {"description": "`true` = also return the face on the card as `data.portrait_base64` "
                        "(JPEG, base64). Needed for face match.", "default": False},
    "return_card": {"description": "`true` = also return the straightened card as `data.card_base64`.",
                    "default": False},
}
OCR_DATA = """
**`data` in the answer**

| key | what it is |
|---|---|
| `values` | The values on the card, `{key: value}`. A value that could not be read is `null`. |
| `fields` | Per field: `value`, `raw` (as read, before clean-up), `confidence` 0-1, `low_confidence`, `box` |
| `missing_fields` | Fields that came back empty |
| `derived` | Computed: Gregorian dates, age, national id checksum |
| `quality` | Sharpness, brightness and glare of the card |
| `portrait_base64` / `card_base64` | Only when asked for |

**Keys in `values`** (* = always printed on that card)

* Iranian card: `national_id`*, `first_name`*, `last_name`*, `father_name`*, `birth_date`*, `expiry_date`
* Iraqi card: `national_id`*, `first_name`*, `father_name`*, `grandfather_name`*, `mother_name`*,
  `last_name`, `mother_father_name`, `sex`, `blood_group`, `document_number`

A field that card does not have (an Iraqi card without a surname) is not an error: it is `null`,
with an `info` reason `field_blank`. If `decision` is `fail` because of the photo (`card_blurry`,
`card_not_found`, ...), ask for a new photo.
"""


def _op(summary: str, description: str, *, form: dict | None = None, body: dict | None = None,
        params: dict | None = None, ok: Any = None, ok_examples: dict | None = None,
        errors: tuple[int, ...] = (401,)) -> dict:
    return {"summary": summary, "description": description.strip(), "form": form or {}, "body": body,
            "params": params or {}, "ok": ok, "ok_examples": ok_examples, "errors": errors}


OPS: dict[tuple[str, str], dict] = {
    # ---------------------------------------------------------------- ops
    ("get", "/health"): _op("Is the service up?", "No access code needed. `status` is `ok` when the "
                            "service runs.", ok={"status": "ok", "modules": ["ocr", "face_quality", "face_match",
                                                                             "antispoof", "liveness", "cases",
                                                                             "reverify"]},
                            errors=()),
    ("get", "/v1/access/whoami"): _op("Which customer is this access code?",
                                      "Answers the customer name the code belongs to. Use it to test the code.",
                                      ok={"customer": "acme"}),
    # ---------------------------------------------------------------- ocr
    ("get", "/v1/ocr/profiles"): _op(
        "Document types this server reads",
        "Every document type (`id`, to pass as `profile`), its country and its fields with Persian and "
        "English labels. `required` = always printed on that card.",
        ok=[{"id": "ir_national_card_front", "country": "IR", "name_en": "Iranian national card (front)",
             "name_fa": "کارت ملی ایران (رو)",
             "fields": [{"key": "national_id", "kind": "digits", "label_fa": "کد ملی", "label_en": "National ID",
                         "required": True}]}]),
    ("post", "/v1/ocr/document"): _op(
        "Read an ID card (upload a photo)",
        "Finds the card in the photo, straightens it and reads every field.\n" + OCR_DATA,
        form=OCR_FORM,
        ok_examples={"Iranian card": OCR_IR, "Iraqi card without surname": OCR_IQ,
                     "Blurry photo": OCR_BAD_PHOTO},
        errors=(400, 401, 404, 413, 422)),
    ("post", "/v1/ocr/document/base64"): _op(
        "Read an ID card (base64 JSON)",
        "Same as `POST /v1/ocr/document`, with the image as base64 in JSON.\n" + OCR_DATA,
        body={"image_base64": B64["example"], "profile": "ir_national_card_front",
              "return_portrait": False, "return_card": False},
        form={"image_base64": B64, "profile": PROFILE, "return_portrait": OCR_FORM["return_portrait"],
              "return_card": OCR_FORM["return_card"]},
        ok_examples={"Iranian card": OCR_IR}, errors=(400, 401, 404, 422)),
    # ---------------------------------------------------------------- face capture
    ("post", "/v1/face-capture/sessions"): _op(
        "1. Start a selfie session",
        "Starts a guided selfie. Then send camera frames to `.../frames`. The session lasts "
        "`expires_in_s` seconds (120). Send no body (the `check_modes` option works only on a test server).",
        ok={"session_id": "s_3b9a7f10", "expires_in_s": 120}),
    ("post", "/v1/face-capture/sessions/{session_id}/frames"): _op(
        "2. Send one camera frame",
        "Send frames one at a time, the next after this answer (at most one every 150 ms).\n\n"
        "* `state`: `SEARCHING` (keep going), `READY_FOR_STILL` (now take the still photo), "
        "`CAPTURED` (done), `EXPIRED` (start again).\n"
        "* `primary_hint`: the one instruction to show the person (steady over several frames).\n"
        "* `hints`: everything found in this frame only.",
        form={"file": FRAME}, params={"session_id": SESSION_ID},
        ok_examples={"Not yet: come closer": FRAME_SEARCHING, "Ready for the still photo": FRAME_READY},
        errors=(400, 401, 404, 409)),
    ("post", "/v1/face-capture/sessions/{session_id}/frames/base64"): _op(
        "2. Send one camera frame (base64 JSON)", "Same as `.../frames`, with the frame as base64.",
        body={"image_base64": B64["example"]}, form={"image_base64": B64}, params={"session_id": SESSION_ID},
        ok_examples={"Not yet: come closer": FRAME_SEARCHING}, errors=(400, 401, 404, 409)),
    ("post", "/v1/face-capture/sessions/{session_id}/still"): _op(
        "3. Send the still photo (the selfie)",
        "Only after a frame answered `READY_FOR_STILL`. Take a full-resolution photo with the same camera. "
        "If it is accepted, `state` is `CAPTURED` and `capture_id` is set; otherwise keep sending frames.",
        form={"file": {"description": "Full-resolution photo from the same camera."}},
        params={"session_id": SESSION_ID}, ok_examples={"Accepted": STILL_OK}, errors=(400, 401, 404, 409)),
    ("post", "/v1/face-capture/sessions/{session_id}/still/base64"): _op(
        "3. Send the still photo (base64 JSON)", "Same as `.../still`, with the photo as base64.",
        body={"image_base64": B64["example"]}, form={"image_base64": B64}, params={"session_id": SESSION_ID},
        ok_examples={"Accepted": STILL_OK}, errors=(400, 401, 404, 409)),
    ("get", "/v1/face-capture/sessions/{session_id}/result"): _op(
        "4. The selfie result",
        "`data.capture_id` is the selfie: pass it to face match, anti-spoof and liveness. "
        "`decision` `fail` with `capture_timeout` = no usable selfie in time.",
        form={"include_selfie": {"description": "`true` = also return the selfie JPEG as `data.selfie_base64`.",
                                 "default": False}},
        params={"session_id": SESSION_ID}, ok_examples={"Selfie taken": CAPTURE_RESULT}, errors=(401, 404)),
    ("post", "/v1/face-quality/check"): _op(
        "Check one face photo (no session)",
        "Runs the selfie checks (one face, distance, light, eyes, occlusion, head pose, background) on a "
        "single image and says what is wrong. It never produces a `capture_id`: a selfie for face match "
        "only comes from a capture session.",
        form={"file": {"description": "A photo of a face."},
              "check_modes": {"description": "Leave empty. Test servers only: JSON "
                              "`{\"group\": \"off\" | \"info\" | \"block\"}`."}},
        ok_examples={"Good photo": envelope("face_quality", "pass", 1.0, [], {"face_box": [402, 310, 868, 902]},
                                            61.0)},
        errors=(400, 401, 413)),
    ("get", "/v1/face-quality/check-modes"): _op(
        "The selfie checks on this server",
        "Each check group and its mode (`block` = must pass, `info` = reported only, `off`). "
        "`adjustable` = per-request `check_modes` are accepted (test servers only).",
        ok={"adjustable": False, "modes": {"distance": "block", "background": "block"},
            "groups": {"distance": ["face_too_small", "face_too_large", "face_off_center"]}}),
    # ---------------------------------------------------------------- face match
    ("post", "/v1/face-match/verify"): _op(
        "Card face vs selfie (upload)",
        "`similarity` ≥ 0.45 → `pass`, < 0.25 → `fail`, in between → `review`.\n\n"
        "Reasons you may see: `faces_do_not_match`, `faces_match_uncertain`, `reference_no_face` "
        "(no face found on the card image), `reference_low_quality`.",
        form={"reference": {"description": "The face from the card: OCR's `data.portrait_base64` "
                            "(ask for it with `return_portrait=true`) saved as a JPEG file."},
              "capture_id": CAPTURE_ID},
        ok_examples={"Same person": FACE_MATCH}, errors=(400, 401, 404, 413)),
    ("post", "/v1/face-match/verify/base64"): _op(
        "Card face vs selfie (base64 JSON)",
        "Same as `/verify`. `reference_base64` can be OCR's `data.portrait_base64` as it is.",
        body={"reference_base64": B64["example"], "capture_id": CAPTURE_ID["example"]},
        form={"reference_base64": {**B64, "description": "OCR's `data.portrait_base64`, as it is."},
              "capture_id": CAPTURE_ID},
        ok_examples={"Same person": FACE_MATCH}, errors=(400, 401, 404)),
    # ---------------------------------------------------------------- antispoof
    ("post", "/v1/antispoof/verify"): _op(
        "Is the selfie a live face?",
        "`live_score` ≥ 0.40 → `pass`, < 0.20 → `fail` (`spoof_detected`), in between → `review`. "
        "`retake: true` = the selfie is too blurry to judge; take a new one.",
        body={"capture_id": CAPTURE_ID["example"]}, form={"capture_id": CAPTURE_ID},
        ok_examples={"Live face": ANTISPOOF}, errors=(401, 404)),
    # ---------------------------------------------------------------- liveness
    ("post", "/v1/liveness/sessions"): _op(
        "1. Start liveness for a selfie",
        "Returns the tasks the person must do, in order, each within `task_time_limit_s`. Show "
        "`first_instruction_fa` first (look straight at the camera), then stream frames.",
        body={"capture_id": CAPTURE_ID["example"]}, form={"capture_id": CAPTURE_ID},
        ok=LIVENESS_START, errors=(401, 404)),
    ("post", "/v1/liveness/sessions/{session_id}/frames"): _op(
        "2. Send one camera frame",
        "Like the selfie frames. Show `instruction_fa` (and `hint` when there is one). Stop when `state` is "
        "`VERIFIED`, `FAILED` or `EXPIRED`.\n\n`state`: `BASELINE` (look straight), `RUNNING` (doing task "
        "`task_index` of `total_tasks`), then `VERIFIED` / `FAILED` / `EXPIRED`.",
        form={"file": FRAME}, params={"session_id": LIVENESS_ID},
        ok_examples={"Doing a task": LIVENESS_FRAME}, errors=(400, 401, 404, 409)),
    ("post", "/v1/liveness/sessions/{session_id}/frames/base64"): _op(
        "2. Send one camera frame (base64 JSON)", "Same as `.../frames`, with the frame as base64.",
        body={"image_base64": B64["example"]}, form={"image_base64": B64}, params={"session_id": LIVENESS_ID},
        ok_examples={"Doing a task": LIVENESS_FRAME}, errors=(400, 401, 404, 409)),
    ("get", "/v1/liveness/sessions/{session_id}/result"): _op(
        "3. The liveness result",
        "`pass` = every task done by the same person as the selfie.",
        params={"session_id": LIVENESS_ID}, ok_examples={"Verified": LIVENESS_RESULT}, errors=(401, 404)),
    # ---------------------------------------------------------------- forensics
    ("post", "/v1/forensics/document"): _op(
        "Was the card photo edited?",
        "Looks for edits around each field and for a photo of a screen or a print. At most `review`. "
        "Answers 503 until the server is calibrated for it.",
        form={"file": {"description": "The card photo exactly as the camera took it: not a screenshot, "
                       "not re-saved."}, "profile": PROFILE},
        ok_examples={"Possible edit": FORENSICS}, errors=(400, 401, 413, 503)),
    # ---------------------------------------------------------------- cases
    ("post", "/v1/cases"): _op(
        "1. Open a verification case",
        "No body. Keep `case_id`; the case lasts `expires_in_s` seconds (30 minutes). Then, in order:\n\n"
        "1. `POST /v1/cases/{case_id}/document`: the card photo\n"
        "2. `POST /v1/cases/{case_id}/capture`: the selfie (frames + still)\n"
        "3. `POST /v1/cases/{case_id}/liveness`: the liveness tasks (frames)\n"
        "4. `POST /v1/cases/{case_id}/finalize`: the verdict",
        ok=CASE_OPENED),
    ("post", "/v1/cases/{case_id}/document"): _op(
        "2. Send the card photo",
        "Runs OCR (and forensics, when enabled) and keeps the result in the case. If `decision` is `fail` "
        "because of the photo, send a new one: the last one counts.\n" + OCR_DATA,
        form={"file": OCR_FORM["file"], "profile": PROFILE}, params={"case_id": CASE_ID},
        ok_examples={"Iranian card": OCR_IR, "Blurry photo": OCR_BAD_PHOTO}, errors=(400, 401, 404, 413, 422)),
    ("post", "/v1/cases/{case_id}/capture"): _op(
        "3. Start the selfie for this case",
        "No body. Returns `capture_session_id`: use it with the `face-capture` endpoints (send frames, "
        "then the still photo). The selfie is attached to the case by itself.",
        params={"case_id": CASE_ID}, ok={"capture_session_id": "s_3b9a7f10"}, errors=(401, 404, 409)),
    ("post", "/v1/cases/{case_id}/liveness"): _op(
        "4. Start liveness for this case",
        "No body; needs the selfie first. Returns `liveness_session_id` and the tasks: send frames to "
        "`POST /v1/liveness/sessions/{session_id}/frames`.",
        params={"case_id": CASE_ID},
        ok={"liveness_session_id": "lv_4d8e0b21", "tasks": LIVENESS_START["tasks"],
            "first_instruction_fa": LIVENESS_START["first_instruction_fa"]},
        errors=(401, 404, 409)),
    ("post", "/v1/cases/{case_id}/face-match"): _op(
        "Optional: card face vs selfie now",
        "Finalize does this anyway. Call it to show the person early that the faces match.",
        params={"case_id": CASE_ID}, ok_examples={"Same person": FACE_MATCH}, errors=(401, 404, 409)),
    ("post", "/v1/cases/{case_id}/finalize"): _op(
        "5. Get the verdict",
        "Combines every step into one verdict:\n\n"
        "* `approved`: every step passed\n"
        "* `manual_review`: nothing failed hard but a person should look; `blocking_reasons` says why\n"
        "* `rejected`: a step failed beyond review\n\n"
        "`values` are the card's values. `steps.*.status`: `done`, `not_run` or `unavailable`. "
        "Calling it again returns the same verdict. Missing steps → 409 `case_incomplete` with "
        "`details.missing`.",
        params={"case_id": CASE_ID}, ok_examples={"Approved": CASE_VERDICT, "Manual review": CASE_REVIEW},
        errors=(401, 404, 409)),
    ("get", "/v1/cases/{case_id}"): _op(
        "The case so far (or its verdict)",
        "Before finalize: which steps are done (`document`, `capture_session_id`, `liveness_session_id`, "
        "`attempts`). After: the verdict, as `finalize` returned it.",
        params={"case_id": CASE_ID}, ok_examples={"After finalize": CASE_VERDICT}, errors=(401, 404)),
    ("post", "/v1/cases/{case_id}/enroll"): _op(
        "6. Keep the selfie for fast re-verification",
        "Only for an **approved** case, right after finalize (the selfie is held for a few minutes). "
        "Stores that selfie under your `subject_ref`; later re-verifications compare to it. A newer "
        "approved case for the same `subject_ref` replaces it (and clears a lock). One case can be enrolled "
        "as one subject only.",
        params={"case_id": CASE_ID}, body={"subject_ref": "user-48213"}, form={"subject_ref": SUBJECT_REF},
        ok=SUBJECT, errors=(400, 401, 404, 409)),
    # ---------------------------------------------------------------- reverify
    ("post", "/v1/reverify/sessions"): _op(
        "1. Start a re-verification",
        "For a customer enrolled from an approved case. `level`: `standard` (1 liveness move) or `high` "
        "(2 moves; large amounts, a new payout address, a new device - your risk rules decide). Returns "
        "`capture_session_id`: take the selfie with the `face-capture` endpoints, then start liveness. "
        "404 `not_enrolled`, 423 `subject_locked`, 409 `reference_outdated` (full verification needed).",
        body={"subject_ref": "user-48213", "level": "standard"}, form={"subject_ref": SUBJECT_REF},
        ok={"reverify_id": REVERIFY_ID["example"], "capture_session_id": "s_3b9a7f10", "level": "standard",
            "liveness_tasks": 1, "expires_in_s": 300},
        errors=(400, 401, 404, 409, 423)),
    ("post", "/v1/reverify/sessions/{reverify_id}/liveness"): _op(
        "2. Start liveness",
        "No body; needs the selfie first. Returns `liveness_session_id` and the task(s): send frames to "
        "`POST /v1/liveness/sessions/{session_id}/frames`. Once per re-verification.",
        params={"reverify_id": REVERIFY_ID},
        ok={"liveness_session_id": "lv_4d8e0b21", "tasks": LIVENESS_START["tasks"][:1],
            "first_instruction_fa": LIVENESS_START["first_instruction_fa"]},
        errors=(401, 404, 409)),
    ("post", "/v1/reverify/sessions/{reverify_id}/finalize"): _op(
        "3. Same person?",
        "`pass`: the same person, live. `review`: not sure - a person should look, or fall back to another "
        "check. `fail`: not the same person, a spoof, or a step failed; `reasons` says which. The answer "
        "never carries the similarity. Calling it again returns the same answer. Failures are counted per "
        "subject; too many lock it (423 on the next start).",
        params={"reverify_id": REVERIFY_ID}, ok_examples={"Same person": REVERIFY_PASS, "Someone else": REVERIFY_FAIL},
        errors=(401, 404, 409)),
    ("get", "/v1/reverify/sessions/{reverify_id}"): _op(
        "The re-verification so far",
        "Which steps are started, and `result` once finalized.",
        params={"reverify_id": REVERIFY_ID},
        ok={"reverify_id": REVERIFY_ID["example"], "subject_ref": "user-48213", "level": "standard",
            "capture_session_id": "s_3b9a7f10", "liveness_session_id": None, "result": None, "expires_in_s": 240},
        errors=(401, 404)),
    ("get", "/v1/subjects/{subject_ref}"): _op(
        "Is this customer enrolled?",
        "When and from which case, and whether re-verification is locked. Never the face or its numbers.",
        params={"subject_ref": SUBJECT_REF}, ok=SUBJECT, errors=(400, 401, 404)),
    ("delete", "/v1/subjects/{subject_ref}"): _op(
        "Forget this customer's face",
        "Deletes the stored face (account closed, consent withdrawn). Cannot be undone; the next "
        "re-verification answers 404 `not_enrolled`.",
        params={"subject_ref": SUBJECT_REF}, errors=(400, 401, 404)),
    ("post", "/v1/subjects/{subject_ref}/unlock"): _op(
        "Unlock after repeated failures",
        "After someone on your side has looked at the failed attempts and decided they were the customer. "
        "Clears the failure count.",
        params={"subject_ref": SUBJECT_REF}, ok=SUBJECT, errors=(400, 401, 404)),
}

TAG_OF = {"/v1/face-quality/": "face-capture"}


# ------------------------------------------------------------------ apply


def _error_example(status: int) -> dict:
    code, en, fa = ERRORS[status]
    body: dict = {"error": code, "message": en}
    if fa:
        body["message_fa"] = fa
    body["details"] = {}
    if status in (413,):
        body = {"detail": {"error": code, "message": en, "size": 13000000}}
    return body


def _schema_of(schema: dict, media: dict) -> dict | None:
    ref = media.get("schema", {}).get("$ref")
    if ref:
        return schema["components"]["schemas"][ref.split("/")[-1]]
    return media.get("schema")


def apply(schema: dict) -> dict:
    schema["info"]["description"] = OVERVIEW.strip()
    schema["tags"] = TAGS
    for (method, path), doc in OPS.items():
        op = schema["paths"][path][method]
        op["summary"] = doc["summary"]
        op["description"] = doc["description"]
        for param in op.get("parameters", []):
            extra = doc["params"].get(param["name"]) or doc["form"].get(param["name"])
            if extra:
                param["description"] = extra["description"]
                if "example" in extra:
                    param["example"] = extra["example"]
                if "default" in extra:
                    param.setdefault("schema", {})["default"] = extra["default"]
        for ctype, media in op.get("requestBody", {}).get("content", {}).items():
            body = _schema_of(schema, media)
            for name, extra in doc["form"].items():
                prop = (body or {}).get("properties", {}).get(name)
                if prop is None:
                    continue
                prop["description"] = extra["description"]
                if "enum" in extra:
                    prop.pop("anyOf", None)
                    prop.update(type="string", enum=extra["enum"])
                for key in ("default", "example"):
                    if key in extra:
                        prop[key] = extra[key]
            if ctype == "application/json" and doc["body"] is not None:
                media["example"] = doc["body"]
        ok = op["responses"].get("200") or op["responses"].get("201")
        if ok is not None:
            ok["description"] = "Done"
            media = ok.setdefault("content", {}).setdefault("application/json", {})
            if doc["ok_examples"]:
                media["examples"] = {name: {"summary": name, "value": value}
                                     for name, value in doc["ok_examples"].items()}
            elif doc["ok"] is not None:
                media["example"] = doc["ok"]
        responses = op["responses"]
        responses.pop("422", None)  # FastAPI's validation error; replaced below when it applies
        for status in doc["errors"]:
            responses[str(status)] = {
                "description": ERROR_TEXT[status],
                "content": {"application/json": {"example": _error_example(status)}},
            }
        for prefix, tag in TAG_OF.items():
            if path.startswith(prefix):
                op["tags"] = [tag]
    return schema


def install(app) -> None:
    """Wrap app.openapi so the texts are added once, when /docs first asks."""
    build = app.openapi

    def openapi() -> dict:
        if app.openapi_schema:
            return app.openapi_schema
        app.openapi_schema = apply(build())
        return app.openapi_schema

    app.openapi = openapi
