# 08 — Re-verification ("fast KYC")

Status: **in progress** (2026-12-02): `kyc/modules/reverify/`, see §12.
Originally an up-front spec (2026-12-01). No prototype. Almost
every part already exists in 02/04/05/03; what is new is a **stored
reference face per customer** and a short flow that compares against it.

## 1. Purpose

A customer who already passed full KYC (07, verdict `approved`) comes back
for a sensitive action — a withdrawal, a new payout address, a password
reset. Answer one question in a few seconds: **is the live person in front
of the camera now the same person who was approved?**

This is **authentication (1:1 against an enrolled template)**, not KYC: no
document, no OCR, no face match against a card. It is only as good as the
original KYC it points back to.

## 2. Scope / non-goals

In scope:
- **Enrollment**: storing a reference face when a case is approved.
- **Re-verification session**: a short live capture compared to that reference.
- Attempt limits, lockout, deleting a customer's enrollment.

Non-goals:
- **Deciding when to ask.** Amounts, new device, new IP or country are the
  client's risk engine. This module takes a `level` (§4.3) and nothing else.
- **1:N search** ("who is this?", duplicate-account detection). That is a
  different product with a different legal footing. The `faiss_index` in
  `phase1_facedetect/` is not a starting point for this.
- **Virtual camera / injected video.** As in 05, this needs client
  attestation or 06; not solved here. See §8.4.
- **Renewing KYC.** When the reference is too old (§4.5), the answer is
  "do full KYC again", not a re-verification.

## 3. Interfaces

### 3.1 Enrollment

Done **by the orchestrator**, never by a client call with an image:

| Method | Path | |
|---|---|---|
| POST | `/v1/cases/{id}/enroll` `{subject_ref}` | only on an `approved` case; stores the case's selfie as the reference for `subject_ref` |
| GET | `/v1/subjects/{subject_ref}` | enrolled? when, model, case id, locked? (no image, no embedding) |
| DELETE | `/v1/subjects/{subject_ref}` | delete the reference (account closed, consent withdrawn) |

`subject_ref` is the client's opaque, stable id for the customer — **not** a
national id or a phone number. It is scoped per tenant: the same string from
two tenants is two different subjects.

Why the selfie from the case and not an upload: the case's selfie was taken
server-side by 02, proven live by 05 and matched to the card by 03. An
uploaded "reference" would let anyone enroll any face. Same principle as
07 §11 "server-held links".

What is stored (see §5.1 for why both):
- the ArcFace embedding (512 floats) + `embedding_model` name;
- the selfie JPEG, **encrypted**;
- `case_id`, `enrolled_at`, `policy_version`.

### 3.2 Re-verification

| Method | Path | |
|---|---|---|
| POST | `/v1/reverify/sessions` `{subject_ref, level}` | → `session_id`, then the 02 capture session to drive |
| POST | `/v1/reverify/sessions/{id}/frames` | frame → progress (capture phase, then liveness phase) |
| GET | `/v1/reverify/sessions/{id}/result` | terminal `ModuleResult` (409 until terminal) |

Flow inside one session — the same chain as a full case, minus the card:

```
02 face capture (short) ─► selfie (capture_id), 04 on the still
   └─► 05 liveness on the same stream, 1 task (2 at level "high"),
        identity every frame = this selfie
            └─► 03-style cosine: this selfie vs the enrolled embedding
```

The client sees one camera session. The two phases are internal.

Result `data`: `subject_ref`, `level`, `capture_id`, `liveness_session_id`,
`antispoof` (04 on the still), `tasks[]`, `enrolled_at`, `decision_band`
(`match` / `uncertain` / `no_match`). **No similarity value** goes to the
client. A returned score lets an attacker climb toward the threshold by
trial and error. It is kept in the audit record only.

### 3.3 Reason codes (proposed)

| Code | Severity | |
|---|---|---|
| `not_enrolled` | error | no reference for this `subject_ref` (404 on session create) |
| `subject_locked` | error | too many failures (§4.4) (423 on session create) |
| `reference_outdated` | error | reference older than `max_reference_age_days`, or made with another embedding model and no stored image to re-embed |
| `not_same_person` | error | below `review_below` |
| `uncertain_match` | warn | between the two thresholds |
| plus every 02 / 04 / 05 failure code, unchanged | | `spoof_detected`, `face_changed`, `task_timeout`, ... |

## 4. Decision rules

### 4.1 Pass / review / fail

- Any 02/04/05 failure → `fail` with that module's reason. Their rules do
  not change because the flow is shorter.
- Similarity of **this session's selfie** vs the enrolled embedding:
  - `≥ accept_above` → `pass`
  - `< review_below` → `fail` (`not_same_person`)
  - otherwise → `review` (`uncertain_match`)
- The client decides what `review` means for its action. A withdrawal can
  wait for an operator. A login can fall back to a password plus OTP.

### 4.2 Thresholds: their own set, higher than card match

This is **selfie vs selfie**, both from 02 on a phone. It is not card
portrait vs selfie. The numbers in the repo already show the gap
(`FaceMatchSettings` docstring, 03 §12):

| Pair | Cosine |
|---|---|
| Two selfies of the tester (webcam) | 0.69 |
| Same person within one liveness session | 0.69–0.99 |
| Card vs selfie, same person | 0.38–0.73 |
| Card vs selfie, the tester's **sister** | 0.36 |
| Strangers | < 0.235 |

So the card-match thresholds (`accept_above` 0.45) **must not be reused**:
they would accept far too much here. Proposed starting point, **unmeasured**:
`accept_above` 0.60, `review_below` 0.45. They must be replaced by a measured
curve (R1).

The realistic attacker is not a stranger: it is **a family member with the
customer's phone**, the same lesson as the sister's card in 03. The
threshold has to be set from relatives, not strangers.

### 4.3 Levels

| Level | Liveness tasks | Anti-spoof on frames | Intended for |
|---|---|---|---|
| `standard` | 1 | as configured in 05 (`info` today) | routine withdrawal |
| `high` | 2 | same | large amount, new payout address, new device |

At both levels, 04 on the still and identity on every frontal frame are
always on. Passive checks alone are not enough: 04 is only calibrated on
stills, and its video-frame scores are not trusted yet (05 §12,
2026-10-17). The one random movement is what stops a replayed clip.

### 4.4 Attempts and lockout

- `max_failures` (proposed 3) **failed** sessions per subject in
  `failure_window_s` (proposed 24 h) → subject `locked`. A locked subject
  cannot start a session until an operator unlocks it or the customer does
  full KYC again.
- Only `not_same_person`, `spoof_*` and `face_changed` count as failures.
  `task_timeout` and `face_lost` do not (bad light, a shaky hand), but they
  have their own higher limit so they cannot be retried without end.
- Every attempt is logged per subject, whatever the result. A run of
  failures followed by a pass is something to show an operator.

### 4.5 The reference does not drift

- A successful re-verification **does not update** the reference. If it did,
  each pass just above the threshold could pull the template a little toward
  another face (template poisoning). Over many sessions a relative could
  "grow" into the account.
- Faces change. After `max_reference_age_days` (proposed 3 years; a
  business / legal number) the answer is `reference_outdated` → full KYC
  again, and the new approved case re-enrolls.
- Re-enrollment happens only through a newly `approved` case (§3.1).

## 5. Models and storage

No new model. Re-verification uses the same buffalo_l detector, landmarks
and embedder, and the same MiniFASNet, all loaded once through
`kyc/core/face/registry.py`.

### 5.1 Why store the image as well as the embedding

An embedding only means something to the model that made it (03 §5). If the
embedder is ever upgraded, embeddings alone would force **every** enrolled
customer through full KYC again. With the encrypted selfie kept, a migration
re-embeds offline. The cost is that the store now holds a face image. It
must be encrypted at rest (envelope encryption, key outside the database)
and covered by the retention rule.

Decision for the business, not engineering: if the legal reading forbids
keeping the image, store the embedding only and accept re-KYC on every model
change. `store_reference_image` exists for this.

### 5.2 Store

Persistent: Postgres (or whatever 07 §5 decides). Not Redis with a TTL, since
these records live for years. Table `subject_reference(tenant, subject_ref,
case_id, embedding, embedding_model, image_enc, enrolled_at, locked_at,
failures[])`, unique on `(tenant, subject_ref)`. Sessions themselves are
short-lived and can share 05's session store.

## 6. Configuration — `KYC_REVERIFY_*`

| Setting | Proposed | |
|---|---|---|
| `accept_above` | 0.60 | **unmeasured**, see R1 |
| `review_below` | 0.45 | **unmeasured** |
| `tasks_standard` / `tasks_high` | 1 / 2 | |
| `max_failures`, `failure_window_s` | 3, 86400 | |
| `max_soft_failures` | 10 | timeouts / face lost per window |
| `max_reference_age_days` | 1095 | business / legal |
| `store_reference_image` | true | §5.1 |
| `session_ttl_s` | 60 | shorter than a full case |

## 7. Acceptance criteria

| # | Criterion | Status |
|---|---|---|
| R1 | Thresholds set from a measured curve of selfie-vs-selfie pairs on **phone cameras**: same person across days and lighting, and **relatives** (siblings) | TBD — needs a small consented set |
| R2 | At `accept_above`: no relative pair in the set passes; strangers FMR ≤ 0.01% | proposed |
| R3 | Genuine customer passes on the first try ≥ 95% (phone, indoor) | proposed |
| R4 | User time, session start → result, p50 ≤ 5 s at `standard` | proposed |
| R5 | Server time per session (excluding user) p95 ≤ 1 s on CPU | proposed |
| R6 | Printed photo / phone screen of the customer → `fail` | required |
| R7 | No endpoint returns the similarity, the embedding or the reference image | required |
| R8 | A subject is only visible to and verifiable by the tenant that enrolled it | required (same blocker as 07 O5) |
| R9 | `DELETE /v1/subjects/{ref}` removes embedding and image; a later session → `not_enrolled` | required |

## 8. Assumptions to verify before building

1. **Same-person spread over time.** The 0.69–0.99 figure is one person in
   one session. Across days, lighting, glasses and a beard it will be lower.
   Measure before trusting 0.60. Use phone cameras: the tester's webcam is
   old, and numbers from it have misled before.
2. **Relatives selfie-vs-selfie.** Card vs selfie gave the sister 0.36.
   Selfie vs selfie will likely be higher for her too. This one number
   decides `accept_above`. Identical twins cannot be separated by this model
   at any threshold. Write that down as a known limit and do not pretend
   otherwise.
3. **Short capture is still a good capture.** 02 is tuned for a careful
   first selfie. Check that it reaches a still quickly (≤ 2 s) without
   loosening its quality gates. If not, relax pacing, not thresholds.
4. **Injection.** A virtual camera feeding a deepfake of the customer, with
   one movement on request, passes every server-side check here. Decide with
   the client whether their app can provide attestation (Play Integrity /
   App Attest) before `high` is sold as strong.
5. **Legal basis.** Keeping a biometric template for years needs explicit
   consent at the original KYC and a stated retention period (07 §5). Find
   out before building enrollment, not after.

## 9. Migration

No prototype. Reuse: 02 capture session, 05 liveness session (with
`tasks_per_session` overridable per session), 03's embedder and cosine,
07's server-held-links rule. New: `kyc/modules/reverify/` (router, pipeline,
subject store), `POST /v1/cases/{id}/enroll`, the persistent store.

## 10. Test plan

- **Unit:** the decision function from a table (similarity × module results
  × level → decision). Lockout counting: which codes count, the window, and
  unlock.
- **Pipeline:** fake embedder and store. The full session should reach
  `pass`, each failure, `not_enrolled`, `subject_locked` and
  `reference_outdated`.
- **Security tests:**
  - enroll is refused on a non-approved case;
  - enroll is refused for another tenant's case;
  - no response field carries a score or an embedding (R7);
  - delete really deletes (R9).
- **Manual:** phone sessions of the tester on different days (R1, R3). A
  sibling's sessions against the tester's reference (R2). A photo and a
  screen held up to the camera (R6).

## 11. Open questions

- **Several references per subject?** For example, the original plus a
  newer one from a later full KYC: compare to both and take the max. It is
  more robust to ageing, but it widens the attack surface. Start with one.
- **Fallback for people who cannot do the movement.** Same issue as in 05.
  The fallback should be manual review, not a hard fail.
- **Client-side pre-check before upload?** It would save round trips, but it
  must never be trusted for the decision.
- **Webhook on lockout,** so the client can freeze withdrawals at once?

## 12. Build log (2026-12-02)

Built: `kyc/modules/reverify/` (`store.py`, `service.py`, `router.py`),
`POST /v1/cases/{id}/enroll`, `ReverifySettings` (`KYC_REVERIFY_*`),
Swagger texts, `tests/test_reverify.py` (fake models, 19 tests).

**Changes from §3–§6**

| Spec said | Built | Why |
|---|---|---|
| One `/frames` endpoint for both phases | The client drives the capture and liveness sessions with the existing `face-capture` / `liveness` endpoints, then `POST .../liveness` and `.../finalize` - the same shape as a case | A client that already runs a case needs no new camera code; the server still holds every link |
| `session_ttl_s` 60 | 300 | One session holds a capture and a liveness; 60 s was shorter than the two together |
| No unlock endpoint | `POST /v1/subjects/{ref}/unlock` | Lockout without a way back sends every locked customer to full KYC; the customer's operator decides |
| Store: Postgres | `memory` (default) or `sqlite` with every biometric value Fernet-encrypted (`KYC_REVERIFY_KEY`) | Postgres is still undecided (07 §5); sqlite is persistent on one machine and the `SubjectStore` protocol is the seam |

Decisions taken while building:

- **Enroll only from an `approved` case**, only with that case's own
  selfie, and one case → one `subject_ref` (`case_already_enrolled`). The
  selfie is held for a few minutes after finalize, so enroll right away
  (`selfie_expired` otherwise).
- **Re-enrolling** a `subject_ref` from a newer approved case replaces the
  reference and clears the lock and the attempt history.
- **Hard vs soft failures:** `not_same_person`, `spoof_detected`,
  `spoof_during_session`, `face_changed` and `still_face_mismatch` are hard.
  Everything else is soft. `multiple_faces` is soft: someone walking behind
  the customer is common.
- **One liveness per session.** A failed one is a failed attempt; it
  cannot be retried on the same session.
- A module that cannot run (5xx) → `review` with `module_unavailable`,
  never `pass`, and it is not counted as a failure.
- `score` is 1 / 0.5 / 0 for pass / review / fail. The similarity is only
  logged server-side (R7).
- After a model change, the kept image is re-embedded the first time the
  subject is used.
- `LivenessPipeline.start(capture_id, task_count=None)` takes the number of
  tasks per call; cases are unchanged.

**Not done / still open**

- **Thresholds** 0.60 / 0.45 are still unmeasured (R1, R2). Nothing has
  run on real faces yet; the suite uses fake embeddings.
- **The rest of the open list:**
  - no dev-page screen for re-verification;
  - `docs/API*.md` not updated (Swagger is);
  - no rate limit on starting sessions;
  - attempts live in the subject record (last 200), not a separate audit
    log.
- **Same as every endpoint:** auth/tenants beyond access codes is a blocker
  before any deployment (07 O5), and the legal basis for keeping the face
  (§8.5) is still undecided.

