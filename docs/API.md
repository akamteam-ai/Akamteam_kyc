# Akam KYC API

[نسخهٔ فارسی](API.fa.md)

Identity verification over HTTP: read an ID card, take a guided selfie, check
that the person is live and is the person on the card, and get one verdict.

This guide is for developers who call the API: a web or mobile front end, a
back office, or a customer's own system. The machine-readable reference
(every field of every request and response) is served by the API itself:

| | |
|---|---|
| Interactive reference (try requests in the browser) | `{BASE_URL}/docs` |
| Reference, read-only | `{BASE_URL}/redoc` |
| OpenAPI 3 file (generate a client from it) | `{BASE_URL}/openapi.json` |

`{BASE_URL}` is the address of the server you were given, for example
`https://kyc.example.com`.

---

## 1. Basics

### Access code

Every `/v1/...` request carries the access code you were given:

```
X-Access-Code: <your code>
```

Without it, or with a wrong one, the answer is `401 access_denied`. A case
opened with one code is visible only to that code. `GET /v1/access/whoami`
tells you which customer a code belongs to.

Keep the code on your server. If a browser or a phone app calls the API
directly, anyone can read the code from it; for production, call the API from
your back end, or ask us for per-session tokens.

### Sending images

Every image endpoint takes the image in one of two ways:

- `multipart/form-data` with a `file` field (the usual way), or
- JSON with a base64 string, at the same path plus `/base64`
  (`image_base64`, either raw base64 or a `data:image/jpeg;base64,...` URL).

JPEG, PNG, WebP and BMP are accepted, up to **12 MB** per upload.

Send **the original photo**. Do not resize or recompress a card photo before
sending it: recompression costs reading accuracy and erases the traces the
forensics check looks for. If you must shrink it, keep the short side at
least 1000 px. The short side must be at least 200 px (below that the photo
is refused), and below 400 px the result goes to review.

### The result envelope

Every check returns the same shape:

```json
{
  "module": "ocr",
  "version": "0.1.0",
  "decision": "pass",
  "score": 0.93,
  "reasons": [
    {
      "code": "field_blank",
      "severity": "info",
      "message_en": "This card has no surname",
      "message_fa": "این کارت «لقب» ندارد",
      "field": "last_name"
    }
  ],
  "data": { },
  "elapsed_ms": 812.4
}
```

| Field | Meaning |
|---|---|
| `decision` | `pass`, `review` (a person should look) or `fail` |
| `score` | 0 to 1, how confident the module is that the check passed |
| `reasons` | What was found. `code` is stable, branch on it; the messages are for people, in English and Persian. `severity` is `info` (neutral), `warn` (leads to review) or `error` (leads to fail). |
| `data` | The module's own output (described per endpoint below) |

### Errors

When a request cannot be processed at all, the answer is an error, not an
envelope:

```json
{ "error": "image_quality", "message": "...", "message_fa": "...", "details": { } }
```

`message_fa` is there when the message is meant for the person being
verified (image problems, access).

| HTTP | `error` | What to do |
|---|---|---|
| 400 | `invalid_input` | The file is not an image, or the body is malformed |
| 401 | `access_denied` | Send a valid `X-Access-Code` |
| 404 | `profile_not_found` | Unknown document type; see `GET /v1/ocr/profiles` |
| 404 | `case_not_found`, `session_not_found`, `capture_not_found` | The case, session or selfie expired (or belongs to another access code); start again |
| 409 | `session_closed`, `case_conflict`, `case_incomplete` | The step is already closed, or steps are missing (`details.missing`) |
| 413 | `payload_too_large` | Upload over 12 MB (this one comes inside `detail`, like `validation_error`) |
| 422 | `image_quality` | The photo is unusable (too small, too dark ...); show `message_fa` / `message` and ask for a new photo |
| 422 | `validation_error` | A required field is missing (FastAPI's `detail` list) |
| 503 | `model_not_available`, `backend_not_installed` | Server-side problem; try later and tell us |

### Time limits

| | Lifetime |
|---|---|
| Verification case | 30 minutes |
| Selfie capture session | 2 minutes (at most 600 frames) |
| Liveness session | 2 minutes (at most 400 frames) |

Nothing is kept after a session or case expires, except the encrypted archive
of finished cases (see section 4).

---

## 2. The verification case (recommended)

A case runs the whole check and gives one verdict. The server keeps the card,
the selfie and every intermediate result, so you only send images and read
the verdict. Steps:

```
POST /v1/cases                        -> case_id
POST /v1/cases/{case_id}/document     card photo        (repeat until usable)
POST /v1/cases/{case_id}/capture      -> capture_session_id
   POST /v1/face-capture/sessions/{id}/frames   camera frames, until READY_FOR_STILL
   POST /v1/face-capture/sessions/{id}/still    the selfie photo
POST /v1/cases/{case_id}/liveness     -> liveness_session_id, tasks
   POST /v1/liveness/sessions/{id}/frames       camera frames, until VERIFIED / FAILED
POST /v1/cases/{case_id}/finalize     -> verdict
```

### 2.1 Open a case

`POST /v1/cases` (no body)

```json
{ "case_id": "...", "expires_in_s": 1800, "require_liveness": true, "policy_version": "..." }
```

### 2.2 Card photo

`POST /v1/cases/{case_id}/document` — form fields `file` (required) and
`profile` (document type, default `ir_national_card_front`).

Returns the OCR envelope (section 3.1). If `decision` is `fail` because of
the photo (blurry, glare, card not found), ask for a new photo and send it
again to the same case; the last one counts.

### 2.3 Guided selfie

`POST /v1/cases/{case_id}/capture` (no body) returns
`{"capture_session_id": "..."}`. Then stream the camera (section 3.2) until
the session says `READY_FOR_STILL`, and send the still photo.

### 2.4 Liveness

`POST /v1/cases/{case_id}/liveness` (no body) returns the liveness session and
the tasks the person must do (for example turn left, blink):

```json
{
  "liveness_session_id": "...",
  "tasks": [ { "task": "TURN_LEFT", "instruction_fa": "...", "instruction_en": "..." } ],
  "first_instruction_fa": "..."
}
```

Then stream the camera (section 3.5).

### 2.5 Verdict

`POST /v1/cases/{case_id}/finalize` (no body). It runs anti-spoofing and face
matching, combines every step and returns:

```json
{
  "case_id": "...",
  "verdict": "approved",
  "policy_version": "...",
  "blocking_reasons": [ { "step": "face_match", "code": "...", "outcome": "..." } ],
  "review_score": 0.0,
  "values":  { "national_id": "...", "first_name": "...", "last_name": "..." },
  "derived": { },
  "steps": {
    "document":   { "status": "done", "decision": "pass", "score": 0.93, "reasons": [] },
    "selfie":     { "status": "done", "decision": "pass", "score": 1.0, "reasons": [] },
    "antispoof":  { "status": "done", "decision": "pass", "score": 0.97, "reasons": [] },
    "face_match": { "status": "done", "decision": "pass", "score": 0.61, "reasons": [] },
    "liveness":   { "status": "done", "decision": "pass", "score": 1.0, "reasons": [] },
    "forensics":  { "status": "not_run" }
  },
  "module_results": { },
  "attempts": { "document": 1, "selfie": 1, "liveness": 1 },
  "decided_at": "2026-11-28T10:00:00Z",
  "archived": true
}
```

| `verdict` | Meaning |
|---|---|
| `approved` | Every step passed |
| `manual_review` | Nothing failed hard, but a person should look; `blocking_reasons` says why |
| `rejected` | A step failed in a way that is not worth a review |

`steps.*.status` is `done`, `not_run` (the step did not happen) or
`unavailable` (the module could not run). Finalize is idempotent: calling it
again returns the same verdict. Steps missing before finalize give
`409 case_incomplete` with `details.missing`.

`GET /v1/cases/{case_id}` returns the case's progress, or the verdict once
finalized.

---

## 3. Single checks

Each module can also be called on its own, for example only to read a card.

### 3.1 Read an ID card

`POST /v1/ocr/document` — form fields:

| Field | | |
|---|---|---|
| `file` | required | the card photo (front) |
| `profile` | optional | document type, default `ir_national_card_front` |
| `return_portrait` | optional, default `false` | also return the cropped card photo of the person |
| `return_card` | optional, default `false` | also return the straightened card |

JSON version: `POST /v1/ocr/document/base64` with `image_base64` and the same
options.

`GET /v1/ocr/profiles` lists the document types. Today:

| `profile` | Document | `values` keys (* = always on the card) |
|---|---|---|
| `ir_national_card_front` | Iranian national ID card, front | `national_id`*, `first_name`*, `last_name`*, `father_name`*, `birth_date`*, `expiry_date` |
| `iq_national_card_front` | Iraqi national ID card, front | `national_id`*, `first_name`*, `father_name`*, `grandfather_name`*, `mother_name`*, `last_name`, `mother_father_name`, `sex`, `blood_group`, `document_number` |

`data` of the result:

| Key | |
|---|---|
| `values` | `{key: value}`: just the data. A field that could not be read is `null`. |
| `fields` | Per field: `value`, `raw` (what was read before clean-up), `confidence`, `low_confidence`, `box` on the straightened card |
| `missing_fields` | Fields that came back empty |
| `derived` | Computed extras: Gregorian dates, age, national ID checksum |
| `quality` | Sharpness, brightness, glare of the card |
| `portrait_base64`, `card_base64` | JPEG, only when requested |

A field the card does not have (an Iraqi card without a surname) is not an
error: it is `null` with an `info` reason `field_blank`.

### 3.2 Guided selfie (face capture)

The person looks into the camera; the server guides them into position, then
asks for one still photo, which becomes the selfie.

1. `POST /v1/face-capture/sessions` (no body) → `session_id`, `expires_in_s`.
2. Send camera frames to `POST /v1/face-capture/sessions/{session_id}/frames`
   (`file`), one at a time, the next after the previous answer (at most one
   every 150 ms; JPEG about 960 px wide is enough). Each answer:

   ```json
   {
     "state": "SEARCHING",
     "primary_hint": { "code": "face_too_small", "message_fa": "...", "message_en": "..." },
     "hints": [ ],
     "capture_id": null,
     "frames_seen": 12,
     "expires_in_s": 108.4
   }
   ```

   Show `primary_hint` to the person (it is steadied over several frames;
   `hints` is this frame only).
3. When `state` is `READY_FOR_STILL`, take a full-resolution photo and send
   it to `POST /v1/face-capture/sessions/{session_id}/still`. If it is
   accepted, `state` becomes `CAPTURED` and `capture_id` is set; otherwise
   keep streaming.
4. `GET /v1/face-capture/sessions/{session_id}/result` returns the envelope;
   `data.capture_id` is the selfie for the next checks
   (`?include_selfie=true` adds the JPEG as `data.selfie_base64`).

A selfie can only be made this way; there is no endpoint to upload a selfie
file. That is deliberate: it is what makes a photo of a photo hard to submit.

`POST /v1/face-quality/check` (`file`) judges a single face image with the
same checks, without a session.

### 3.3 Card photo vs selfie

`POST /v1/face-match/verify` — form fields `reference` (the face from the
card, for example `portrait_base64` of the OCR result decoded to a file) and
`capture_id`. JSON version: `/v1/face-match/verify/base64` with
`reference_base64` and `capture_id`.

### 3.4 Is the selfie a live face?

`POST /v1/antispoof/verify` — JSON `{"capture_id": "..."}`. Detects a photo
of a screen or a print held up to the camera.

### 3.5 Liveness

1. `POST /v1/liveness/sessions` — JSON `{"capture_id": "..."}` →
   `session_id`, `tasks`, `task_time_limit_s`, `first_instruction_fa`.
2. Stream frames to `POST /v1/liveness/sessions/{session_id}/frames` as in
   3.2. Each answer has `state` (`BASELINE`, `RUNNING`, `VERIFIED`, `FAILED`,
   `EXPIRED`), the current `step` with `instruction_fa` / `instruction_en`,
   `task_index` of `total_tasks`, `time_remaining_s`, and an optional `hint`.
   Show the instruction; stop when `state` is `VERIFIED`, `FAILED` or
   `EXPIRED`.
3. `GET /v1/liveness/sessions/{session_id}/result` returns the envelope.

The server also checks that the face in the liveness video is the person of
the selfie.

### 3.6 Was the card photo edited?

`POST /v1/forensics/document` — form fields `file` and `profile`. Looks for
signs that the card photo was edited or is a photo of a screen or a print.
The result is advisory (`review` at most) and is not shown to the person
being verified.

---

## 4. Data and privacy

- Images are processed in memory on our server. No third-party service sees
  them.
- Sessions and open cases are deleted when they expire.
- A finalized case (verdict, card photo, selfie) is archived encrypted for the
  retention period agreed in your contract, then deleted.
- Show the person being verified only the messages meant for them
  (`message_fa` / `message_en`, `primary_hint`, instructions). Scores,
  forensics and `blocking_reasons` are for your staff.

## 5. Example (curl)

```bash
BASE=https://kyc.example.com
CODE=your-access-code

case=$(curl -s -X POST "$BASE/v1/cases" -H "X-Access-Code: $CODE")
id=$(echo "$case" | python -c "import sys,json;print(json.load(sys.stdin)['case_id'])")

curl -s -X POST "$BASE/v1/cases/$id/document" -H "X-Access-Code: $CODE" \
     -F file=@card.jpg -F profile=ir_national_card_front

# ... selfie and liveness from the camera (sections 2.3, 2.4) ...

curl -s -X POST "$BASE/v1/cases/$id/finalize" -H "X-Access-Code: $CODE"
```

Reading only a card:

```bash
curl -s -X POST "$BASE/v1/ocr/document" -H "X-Access-Code: $CODE" \
     -F file=@card.jpg -F profile=iq_national_card_front
```

## 6. Versions

The API is at version `0.1.0` (the `version` of each envelope). Reason
`code`s and the fields in this guide are stable within a major version; new
fields and new reason codes can appear at any time, so ignore what you do
not know.
