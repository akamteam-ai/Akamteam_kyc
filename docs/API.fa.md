# API احراز هویت آکام (KYC)

[English version](API.md)

احراز هویت از طریق HTTP: کارت شناسایی خوانده می‌شود، سلفی با راهنمایی گرفته
می‌شود، بررسی می‌شود که فرد زنده است و همان کسی است که روی کارت است، و در
پایان یک نتیجهٔ نهایی برگردانده می‌شود.

این راهنما برای برنامه‌نویسانی است که API را فراخوانی می‌کنند: فرانت وب یا
موبایل، پنل داخلی، یا سامانهٔ خود مشتری. مرجع کامل و ماشین‌خوان (همهٔ
فیلدهای همهٔ درخواست‌ها و پاسخ‌ها) را خود API ارائه می‌دهد:

| | |
|---|---|
| مرجع تعاملی (امتحان درخواست‌ها در مرورگر) | `{BASE_URL}/docs` |
| مرجع فقط‌خواندنی | `{BASE_URL}/redoc` |
| فایل OpenAPI 3 (برای ساختن خودکار کلاینت) | `{BASE_URL}/openapi.json` |

`{BASE_URL}` نشانی سروری است که به شما داده شده، مثلاً
`https://kyc.example.com`.

---

## ۱. مبانی

### کد دسترسی

هر درخواست `/v1/...` باید کد دسترسی‌ای را که به شما داده شده همراه داشته
باشد:

```
X-Access-Code: <کد شما>
```

بدون کد یا با کد اشتباه، پاسخ `401 access_denied` است. پرونده‌ای که با یک کد
باز شده فقط با همان کد دیده می‌شود. `GET /v1/access/whoami` نشان می‌دهد کد
متعلق به کدام مشتری است.

کد را روی سرور خودتان نگه دارید. اگر مرورگر یا اپ موبایل مستقیماً API را صدا
بزند، هر کسی می‌تواند کد را از آن بخواند؛ در محیط عملیاتی API را از بک‌اند
خودتان صدا بزنید، یا از ما توکن جداگانه برای هر جلسه بخواهید.

### ارسال تصویر

همهٔ endpointهای تصویری تصویر را به یکی از دو روش می‌پذیرند:

- `multipart/form-data` با فیلد `file` (روش معمول)، یا
- JSON با رشتهٔ base64، روی همان مسیر به‌علاوهٔ `/base64`
  (فیلد `image_base64`، یا base64 خام یا به شکل `data:image/jpeg;base64,...`).

فرمت‌های JPEG، PNG، WebP و BMP پذیرفته می‌شوند، تا **۱۲ مگابایت** برای هر فایل.

**عکس اصلی** را بفرستید. عکس کارت را پیش از ارسال کوچک یا دوباره فشرده
نکنید: فشرده‌سازی دوباره دقت خواندن را کم می‌کند و ردهایی را که بررسی
جعل (forensics) دنبالشان است پاک می‌کند. اگر ناچارید کوچکش کنید، ضلع کوتاه را
دست‌کم ۱۰۰۰ پیکسل نگه دارید. ضلع کوتاه باید دست‌کم ۲۰۰ پیکسل باشد (کمتر از
آن عکس رد می‌شود) و زیر ۴۰۰ پیکسل نتیجه به بازبینی می‌رود.

### قالب نتیجه

همهٔ بررسی‌ها نتیجه را با یک قالب برمی‌گردانند:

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

| فیلد | معنا |
|---|---|
| `decision` | `pass` (قبول)، `review` (باید یک نفر بررسی کند) یا `fail` (رد) |
| `score` | عددی بین ۰ و ۱: اطمینان ماژول از اینکه بررسی قبول شده |
| `reasons` | آنچه پیدا شده. `code` ثابت است و برنامه را بر اساس آن بنویسید؛ پیام‌ها برای نمایش به انسان‌اند، به انگلیسی و فارسی. `severity` یکی از `info` (خنثی)، `warn` (به بازبینی می‌رود) یا `error` (به رد می‌رسد) است. |
| `data` | خروجی خاص هر ماژول (برای هر endpoint در ادامه آمده) |

### خطاها

وقتی درخواست اصلاً قابل پردازش نباشد، پاسخ یک خطاست، نه قالب نتیجه:

```json
{ "error": "image_quality", "message": "...", "message_fa": "...", "details": { } }
```

`message_fa` وقتی هست که پیام برای خودِ فردِ در حال احراز هویت است (مشکل
تصویر، دسترسی).

| HTTP | `error` | چه باید کرد |
|---|---|---|
| 400 | `invalid_input` | فایل تصویر نیست، یا بدنهٔ درخواست خراب است |
| 401 | `access_denied` | `X-Access-Code` معتبر بفرستید |
| 404 | `profile_not_found` | نوع مدرک ناشناخته است؛ `GET /v1/ocr/profiles` را ببینید |
| 404 | `case_not_found`، `session_not_found`، `capture_not_found` | پرونده، جلسه یا سلفی منقضی شده (یا متعلق به کد دسترسی دیگری است)؛ از نو شروع کنید |
| 409 | `session_closed`، `case_conflict`، `case_incomplete` | آن مرحله قبلاً بسته شده، یا مراحلی انجام نشده‌اند (`details.missing`) |
| 413 | `payload_too_large` | فایل بزرگ‌تر از ۱۲ مگابایت است (این خطا، مثل `validation_error`، داخل `detail` می‌آید) |
| 422 | `image_quality` | عکس قابل استفاده نیست (خیلی کوچک، خیلی تاریک و ...)؛ `message_fa` یا `message` را نشان دهید و عکس تازه بخواهید |
| 422 | `validation_error` | یک فیلد لازم نیامده (فهرست `detail` در FastAPI) |
| 503 | `model_not_available`، `backend_not_installed` | مشکل سمت سرور؛ بعداً دوباره امتحان کنید و به ما خبر دهید |

### محدودیت‌های زمانی

| | مدت اعتبار |
|---|---|
| پروندهٔ احراز هویت | ۳۰ دقیقه |
| جلسهٔ گرفتن سلفی | ۲ دقیقه (حداکثر ۶۰۰ فریم) |
| جلسهٔ زنده‌بودن (liveness) | ۲ دقیقه (حداکثر ۴۰۰ فریم) |

پس از انقضای جلسه یا پرونده چیزی نگه داشته نمی‌شود، جز بایگانی رمزنگاری‌شدهٔ
پرونده‌های تمام‌شده (بخش ۴).

---

## ۲. پروندهٔ احراز هویت (روش پیشنهادی)

پرونده کل بررسی را اجرا می‌کند و یک نتیجهٔ نهایی می‌دهد. سرور کارت، سلفی و همهٔ
نتیجه‌های میانی را نگه می‌دارد، پس شما فقط تصویر می‌فرستید و نتیجه را
می‌خوانید. مراحل:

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

### ۲.۱ باز کردن پرونده

`POST /v1/cases` (بدون بدنه)

```json
{ "case_id": "...", "expires_in_s": 1800, "require_liveness": true, "policy_version": "..." }
```

### ۲.۲ عکس کارت

`POST /v1/cases/{case_id}/document` — فیلدهای فرم `file` (لازم) و `profile`
(نوع مدرک، پیش‌فرض `ir_national_card_front`).

قالب نتیجهٔ OCR را برمی‌گرداند (بخش ۳.۱). اگر `decision` به خاطر خود عکس
`fail` شد (تار، بازتاب نور، کارت پیدا نشد)، عکس تازه بخواهید و دوباره به همان
پرونده بفرستید؛ آخرین عکس حساب می‌شود.

### ۲.۳ سلفی با راهنمایی

`POST /v1/cases/{case_id}/capture` (بدون بدنه) پاسخ
`{"capture_session_id": "..."}` را برمی‌گرداند. سپس فریم‌های دوربین را بفرستید
(بخش ۳.۲) تا جلسه `READY_FOR_STILL` شود، و بعد عکس ثابت را بفرستید.

### ۲.۴ زنده‌بودن (liveness)

`POST /v1/cases/{case_id}/liveness` (بدون بدنه) جلسهٔ زنده‌بودن و کارهایی را
که فرد باید انجام دهد (مثلاً چرخاندن سر به چپ، پلک زدن) برمی‌گرداند:

```json
{
  "liveness_session_id": "...",
  "tasks": [ { "task": "TURN_LEFT", "instruction_fa": "...", "instruction_en": "..." } ],
  "first_instruction_fa": "..."
}
```

سپس فریم‌های دوربین را بفرستید (بخش ۳.۵).

### ۲.۵ نتیجهٔ نهایی

`POST /v1/cases/{case_id}/finalize` (بدون بدنه). ضدجعل چهره و تطبیق چهره را
اجرا می‌کند، همهٔ مراحل را با هم می‌سنجد و برمی‌گرداند:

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

| `verdict` | معنا |
|---|---|
| `approved` | همهٔ مراحل قبول شدند |
| `manual_review` | هیچ مرحله‌ای قطعاً رد نشده، اما یک نفر باید بررسی کند؛ دلیلش در `blocking_reasons` است |
| `rejected` | مرحله‌ای طوری رد شده که بازبینی ارزشی ندارد |

`steps.*.status` یکی از `done` (انجام شد)، `not_run` (آن مرحله انجام نشد) یا
`unavailable` (ماژول نتوانست اجرا شود) است. finalize را می‌توان دوباره صدا زد و
همان نتیجه برمی‌گردد. اگر پیش از finalize مراحلی انجام نشده باشند، پاسخ
`409 case_incomplete` همراه با `details.missing` است.

`GET /v1/cases/{case_id}` پیشرفت پرونده را، و پس از finalize نتیجهٔ نهایی را
برمی‌گرداند.

---

## ۳. بررسی‌های تکی

هر ماژول را می‌توان جداگانه هم صدا زد، مثلاً فقط برای خواندن کارت.

### ۳.۱ خواندن کارت شناسایی

`POST /v1/ocr/document` — فیلدهای فرم:

| فیلد | | |
|---|---|---|
| `file` | لازم | عکس روی کارت |
| `profile` | اختیاری | نوع مدرک، پیش‌فرض `ir_national_card_front` |
| `return_portrait` | اختیاری، پیش‌فرض `false` | عکس چهرهٔ روی کارت را هم جدا برمی‌گرداند |
| `return_card` | اختیاری، پیش‌فرض `false` | تصویر صاف‌شدهٔ کارت را هم برمی‌گرداند |

نسخهٔ JSON: `POST /v1/ocr/document/base64` با `image_base64` و همان گزینه‌ها.

`GET /v1/ocr/profiles` فهرست انواع مدرک را می‌دهد. در حال حاضر:

| `profile` | مدرک | کلیدهای `values` (* = همیشه روی کارت هست) |
|---|---|---|
| `ir_national_card_front` | کارت ملی ایران، رو | `national_id`*، `first_name`*، `last_name`*، `father_name`*، `birth_date`*، `expiry_date` |
| `iq_national_card_front` | کارت ملی عراق، رو | `national_id`*، `first_name`*، `father_name`*، `grandfather_name`*، `mother_name`*، `last_name`، `mother_father_name`، `sex`، `blood_group`، `document_number` |

`data` در نتیجه:

| کلید | |
|---|---|
| `values` | `{کلید: مقدار}`: فقط داده‌ها. فیلدی که خوانده نشد `null` است. |
| `fields` | برای هر فیلد: `value`، `raw` (آنچه پیش از پاک‌سازی خوانده شد)، `confidence`، `low_confidence`، `box` روی کارت صاف‌شده |
| `missing_fields` | فیلدهایی که خالی برگشتند |
| `derived` | مقادیر محاسبه‌شده: تاریخ‌های میلادی، سن، درستی رقم کنترل کد ملی |
| `quality` | وضوح، روشنایی و بازتاب نور کارت |
| `portrait_base64`، `card_base64` | JPEG، فقط اگر خواسته شود |

فیلدی که روی کارت وجود ندارد (کارت عراقی بدون لقب) خطا نیست: مقدارش `null` است
همراه با دلیل `field_blank` با شدت `info`.

### ۳.۲ سلفی با راهنمایی (face capture)

فرد به دوربین نگاه می‌کند؛ سرور او را تا جای درست راهنمایی می‌کند و بعد یک عکس
ثابت می‌خواهد که همان سلفی می‌شود.

1. `POST /v1/face-capture/sessions` (بدون بدنه) ← `session_id`، `expires_in_s`.
2. فریم‌های دوربین را به `POST /v1/face-capture/sessions/{session_id}/frames`
   (فیلد `file`) بفرستید، یکی‌یکی و هر فریم پس از رسیدن پاسخ فریم قبلی
   (حداکثر یکی در هر ۱۵۰ میلی‌ثانیه؛ JPEG با عرض حدود ۹۶۰ پیکسل کافی است).
   هر پاسخ:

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

   `primary_hint` را به فرد نشان دهید (در چند فریم پایدار شده است؛ `hints` فقط
   مربوط به همین فریم است).
3. وقتی `state` برابر `READY_FOR_STILL` شد، یک عکس با کیفیت کامل بگیرید و به
   `POST /v1/face-capture/sessions/{session_id}/still` بفرستید. اگر پذیرفته
   شود، `state` به `CAPTURED` تغییر می‌کند و `capture_id` پر می‌شود؛ وگرنه
   ارسال فریم‌ها را ادامه دهید.
4. `GET /v1/face-capture/sessions/{session_id}/result` قالب نتیجه را
   برمی‌گرداند؛ `data.capture_id` همان سلفی است برای بررسی‌های بعدی
   (`?include_selfie=true` خود عکس JPEG را هم در `data.selfie_base64` می‌آورد).

سلفی فقط از همین راه ساخته می‌شود و endpointی برای آپلود فایل سلفی وجود ندارد.
این عمدی است: همین کار فرستادن «عکسِ عکس» را سخت می‌کند.

`POST /v1/face-quality/check` (فیلد `file`) یک تصویر چهره را با همین بررسی‌ها،
بدون جلسه، می‌سنجد.

### ۳.۳ تطبیق عکس کارت با سلفی

`POST /v1/face-match/verify` — فیلدهای فرم `reference` (چهرهٔ روی کارت، مثلاً
`portrait_base64` نتیجهٔ OCR که به فایل تبدیل شده) و `capture_id`. نسخهٔ JSON:
`/v1/face-match/verify/base64` با `reference_base64` و `capture_id`.

### ۳.۴ آیا سلفی چهرهٔ زنده است؟

`POST /v1/antispoof/verify` — JSON `{"capture_id": "..."}`. عکسی را که از روی
صفحهٔ نمایش یا کاغذ چاپی جلوی دوربین گرفته شده تشخیص می‌دهد.

### ۳.۵ زنده‌بودن (liveness)

1. `POST /v1/liveness/sessions` — JSON `{"capture_id": "..."}` ←
   `session_id`، `tasks`، `task_time_limit_s`، `first_instruction_fa`.
2. فریم‌ها را مثل بخش ۳.۲ به `POST /v1/liveness/sessions/{session_id}/frames`
   بفرستید. هر پاسخ شامل `state` (`BASELINE`، `RUNNING`، `VERIFIED`، `FAILED`،
   `EXPIRED`)، مرحلهٔ فعلی `step` همراه با `instruction_fa` / `instruction_en`،
   `task_index` از `total_tasks`، `time_remaining_s` و در صورت نیاز `hint` است.
   دستورالعمل را نشان دهید؛ وقتی `state` یکی از `VERIFIED`، `FAILED` یا
   `EXPIRED` شد، ارسال را متوقف کنید.
3. `GET /v1/liveness/sessions/{session_id}/result` قالب نتیجه را برمی‌گرداند.

سرور همچنین بررسی می‌کند که چهرهٔ داخل ویدیوی زنده‌بودن همان فرد سلفی باشد.

### ۳.۶ آیا عکس کارت دستکاری شده؟

`POST /v1/forensics/document` — فیلدهای فرم `file` و `profile`. نشانه‌های
ویرایش عکس کارت، یا اینکه عکس از روی صفحهٔ نمایش یا کاغذ چاپی گرفته شده باشد، را
جست‌وجو می‌کند. نتیجه فقط مشورتی است (حداکثر `review`) و به فردِ در حال احراز
هویت نشان داده نمی‌شود.

---

## ۴. داده و حریم خصوصی

- تصاویر در حافظهٔ سرور ما پردازش می‌شوند و هیچ سرویس شخص ثالثی آن‌ها را نمی‌بیند.
- جلسه‌ها و پرونده‌های باز پس از انقضا پاک می‌شوند.
- پروندهٔ نهایی‌شده (نتیجه، عکس کارت، سلفی) به‌صورت رمزنگاری‌شده و برای
  مدتی که در قرارداد شما توافق شده بایگانی می‌شود و سپس پاک می‌شود.
- به فردِ در حال احراز هویت فقط پیام‌هایی را نشان دهید که برای او هستند
  (`message_fa` / `message_en`، `primary_hint`، دستورالعمل‌ها). امتیازها،
  نتیجهٔ بررسی جعل و `blocking_reasons` برای کارکنان شماست.

## ۵. نمونه (curl)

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

فقط خواندن کارت:

```bash
curl -s -X POST "$BASE/v1/ocr/document" -H "X-Access-Code: $CODE" \
     -F file=@card.jpg -F profile=iq_national_card_front
```

## ۶. نسخه‌ها

نسخهٔ فعلی API `0.1.0` است (همان `version` در هر قالب نتیجه). `code` دلیل‌ها و
فیلدهای این راهنما در طول یک نسخهٔ اصلی ثابت می‌مانند؛ فیلدها و کدهای دلیل تازه
ممکن است هر زمان اضافه شوند، پس آنچه را نمی‌شناسید نادیده بگیرید.
