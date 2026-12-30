# FinSight API reference

This is the reference for the HTTP API that the web client uses. It lists every route the server
registers, what each one needs, and what it returns. The API runs on your own computer and is meant
for one owner. The web client is the main caller.

The route list was taken from the running application (`api_router` in
`backend/app/api/v1/router.py`), not written by hand. If a route is added or removed, this file must
change with it.

## Base path and envelope

All routes are under `/api/v1`. The health route is `GET /api/v1/health`.

Every JSON response uses the same envelope, defined in `backend/app/api/envelope.py`:

```json
{ "data": { }, "error": null, "meta": null }
```

- On success, `data` holds the result and `error` is `null`.
- On failure, `data` is `null` and `error` holds `{ "code": "...", "message": "..." }`.
- `meta` is `null` unless the route adds something, such as `next_cursor` on the transaction list.

Three routes return a file instead of the envelope: the statement document download
(`GET /statements/{statement_id}/document`), the picture of a statement row
(`GET /statements/{statement_id}/import-errors/{error_id}/picture`) and the tax CSV export
(`GET /tax/summary/{fy}/export`). Their content type is named in the tables below.

OpenAPI, Swagger and ReDoc pages are turned off.

## Sign-in, tokens and headers

Sign-in is by password for a single owner. Each browser or device is a separate session, called a
device.

1. `POST /api/v1/auth/setup` creates the owner. It needs the setup code from `FINSIGHT_SETUP_TOKEN`.
   It is refused with 409 once an owner exists.
2. `POST /api/v1/auth/login` checks the password. It returns an access token and starts a session.
3. Send the access token on every other protected route:

   ```http
   Authorization: Bearer <access_token>
   ```

   Access tokens last 15 minutes (`expires_in` is 900). The token is checked against the device on
   every request, so signing a device out ends it at once.
4. The refresh token is not in the JSON. It is set as the cookie `fs_refresh`, which is `HttpOnly`,
   `Secure` and `SameSite=Strict`, with path `/api/v1/auth`. `POST /api/v1/auth/refresh` reads that
   cookie and returns a new access token and a new cookie. The refresh token rotates on each use.
   A session expires after 30 days without use, and in any case 90 days after it was created.

`X-Requested-With` is needed only on `POST /api/v1/auth/refresh`. It must be exactly `finsight`. This
is a cross-site request check. Without it the route returns 403 `CSRF_CHECK_FAILED`.

Other headers the API reads:

| Header | Where it is needed |
|---|---|
| `Authorization: Bearer <token>` | Every route except health, `auth/status`, `auth/setup`, `auth/login` and `auth/refresh` |
| `Idempotency-Key` | The eight create or action routes listed below |
| `If-Match` | `PATCH /accounts/{account_id}` and `PATCH /transactions/{transaction_id}` |
| `X-Requested-With: finsight` | `POST /auth/refresh` |
| `Content-Type: multipart/form-data` | `POST /statements/upload` (file upload) |

CORS allows the headers `Authorization`, `Content-Type`, `Idempotency-Key`, `If-Match` and
`X-Requested-With`. No origin is allowed unless `FINSIGHT_ALLOWED_ORIGINS` lists it.

## Idempotency-Key

Send a unique `Idempotency-Key` with each of these requests, so that a retry after a lost reply does
not record the action twice:

- `POST /accounts`
- `POST /transactions`
- `POST /transactions/{transaction_id}/reverse`
- `POST /splits/{split_id}/settle`
- `POST /statements/{statement_id}/commit`
- `POST /ai/chat`
- `POST /ai/insight`
- `POST /ai/cloud/analyze`

Rules, from `backend/app/api/deps.py`:

- The key is required. A missing or blank key returns 400 `MISSING_IDEMPOTENCY_KEY`.
- The key is at most 128 characters, printable ASCII only. Otherwise 400 `INVALID_IDEMPOTENCY_KEY`.
- The key is scoped to the method and route, so the same key on two different routes does not clash.
- Reusing a key for a different request returns 409 `IDEMPOTENCY_KEY_REUSED`.
- Ledger writes keep their keys in the database. Chat and insight answers are kept in memory for
  10 minutes, so a retry within that time gets the same answer and is not sent to the model again.
  The in-memory store is cleared when the server restarts.

## If-Match

`PATCH /accounts/{account_id}` and `PATCH /transactions/{transaction_id}` need an `If-Match` header
with the version number you last read for that row, for example `If-Match: 3`. The quoted form
`"3"` and the weak form `W/"3"` are also accepted.

- No header returns 428 `PRECONDITION_REQUIRED`.
- A value that is not a version number returns 400 `INVALID_IF_MATCH`.
- A version that is no longer current returns 409 `VERSION_CONFLICT`. The response `meta` holds the
  current version under `current`, so the client can show the newer data.

## Money, dates and identifiers

- **Money** is always an integer number of paise (1 rupee is 100). JSON floats and numeric strings
  are rejected. Field names end in `_minor` to show this. Most amounts must be greater than zero, and
  no amount may exceed 10^13 paise.
- **Dates** are `YYYY-MM-DD`. Routes that take a month use `YYYY-MM`, for example `2026-04`.
- **Financial year** for the tax routes is the year in which it starts. The path or query value must
  be between 2000 and 2100.
- **Identifiers** are strings of up to 64 characters.
- **Timestamps** in responses are ISO 8601 strings.

## Limits

| Limit | Value | Where it is set |
|---|---|---|
| Requests per client address per minute, GET and HEAD | 600 | `FINSIGHT_RATE_LIMIT_READS_PER_MINUTE` |
| Requests per client address per minute, other methods | 120 | `FINSIGHT_RATE_LIMIT_WRITES_PER_MINUTE` |
| POST requests to `/api/v1/ai/*` per client address per minute | 20 | `FINSIGHT_RATE_LIMIT_AI_PER_MINUTE` |
| Failed sign-ins per client address, per 15 minutes | 5 | `backend/app/core/security.py` |
| Failed sign-ins across all addresses, per 15 minutes | 50 | `backend/app/core/security.py` |
| Statement file size | 25 MB | `backend/app/ingestion/pipeline.py` |
| Statement rows per file | 20,000 data rows (CSV) | README, CSV statement format |
| Password length | 12 to 256 characters at setup, 1 to 256 at sign-in | `backend/app/api/v1/schemas.py` |
| Device name | 1 to 100 characters | `backend/app/api/v1/schemas.py` |
| Free text such as descriptions and names | 1 to 200 characters (descriptions), 1 to 100 (names) | `backend/app/api/v1/schemas.py` |
| Notes on a transaction | 2,000 characters | `backend/app/api/v1/schemas.py` |
| Splits on one expense or one edit | 20 | `backend/app/api/v1/schemas.py` |
| Category lines in one budget | 50 | `backend/app/api/v1/schemas.py` |
| AI question | 1 to 500 characters | `backend/app/api/v1/schemas.py` |
| AI history | up to 6 messages of up to 2,000 characters | `backend/app/api/v1/schemas.py` |

The limiter counts requests in a 60-second window. A limited request returns 429 `RATE_LIMITED` with a
`Retry-After` header. `OPTIONS` requests and `GET /api/v1/health` are not counted. A request with a
malformed JSON body is rejected before it is counted.

Page sizes:

| Route | Default | Maximum |
|---|---|---|
| `GET /transactions` (`limit`) | 50 | 200 |
| `GET /statements` (`limit`) | 50 | 200 |
| `GET /merchants/review` (`limit`) | 50 | 200 |
| `GET /insights/summary` (`months`) | 6 | 12 |
| `GET /insights/categories` (`months`) | 6 | 60 |
| `GET /net-worth/history` (`months`) | 12 | 60 |

Transactions are paged with a cursor. Read `meta.next_cursor` from one response and send it as
`cursor` to get the next page. A `null` value means there are no more pages.

## Routes by area

Paths are shown in full. The success status is the HTTP status on success. Error codes are the
main ones the route returns; the general codes are listed after the tables.

### Health

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/health | Reports that the API is running. Used by the Docker health check. | 200 | none | none |

### Auth

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/auth/status | Says whether the owner has been created. | 200 | none | none |
| POST | /api/v1/auth/setup | Creates the owner with a password and the setup code. Starts the first session. | 201 | none | 403 `INVALID_SETUP_TOKEN`, 409 `ALREADY_CONFIGURED`, 503 `SETUP_TOKEN_NOT_CONFIGURED`, 429 `TOO_MANY_ATTEMPTS`, 422 `VALIDATION_ERROR` |
| POST | /api/v1/auth/login | Checks the password and starts a session on this device. | 200 | none | 401 `INVALID_CREDENTIALS`, 429 `TOO_MANY_ATTEMPTS` |
| POST | /api/v1/auth/refresh | Issues a new access token from the `fs_refresh` cookie and rotates the cookie. | 200 | `X-Requested-With: finsight` | 401 `INVALID_REFRESH_TOKEN`, 403 `CSRF_CHECK_FAILED` |
| POST | /api/v1/auth/logout | Signs out the current device. | 200 | `Authorization` | 401 `UNAUTHORIZED` |
| GET | /api/v1/auth/devices | Lists the owner's devices, with whether each is revoked, expired or the current one. | 200 | `Authorization` | 401 `UNAUTHORIZED` |
| POST | /api/v1/auth/device-revoke | Signs out another device by its id. | 200 | `Authorization` | 404 `NOT_FOUND`, 422 `VALIDATION_ERROR` |

### Accounts

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/accounts | Lists accounts. | 200 | `Authorization` | 401 |
| POST | /api/v1/accounts | Creates an account. An optional opening balance and date are posted to the ledger. | 201 | `Authorization`, `Idempotency-Key` | 422 `VALIDATION_ERROR`, 400 `MISSING_IDEMPOTENCY_KEY`, 409 `IDEMPOTENCY_KEY_REUSED` |
| PATCH | /api/v1/accounts/{account_id} | Changes name, institution, account type (within its family), last four digits for a bank account, credit limit, billing and due days, liquidity, or closes or reopens the account. A type or number change that the rules refuse changes nothing. | 200 | `Authorization`, `If-Match` | 409 `VERSION_CONFLICT`, 409 `ACCOUNT_NOT_EMPTY`, 409 `ACCOUNT_HAS_HOLDINGS`, 409 `ACCOUNT_TYPE_IN_USE`, 409 `ACCOUNT_NUMBER_IN_USE`, 428, 400 `INVALID_IF_MATCH`, 404 `NOT_FOUND`, 422 `VALIDATION_ERROR` |
| GET | /api/v1/accounts/{account_id}/opening-balance | Returns the opening balance and date as the ledger holds them, the lock reason if any, and whether it can be edited. | 200 | `Authorization` | 404 `NOT_FOUND` |
| PUT | /api/v1/accounts/{account_id}/opening-balance | Replaces the opening balance. The old live opening entry is reversed and a new one is posted. Refused when an imported statement set the balance or the account is closed. | 200 | `Authorization`, `Idempotency-Key`, `If-Match` | 409 `OPENING_BALANCE_LOCKED`, 409 `ACCOUNT_CLOSED`, 409 `VERSION_CONFLICT`, 409 `IDEMPOTENCY_KEY_REUSED`, 422 `VALIDATION_ERROR` |
| GET | /api/v1/accounts/{account_id}/pdf-password | Says whether a PDF password is saved for the account. The password is never returned. | 200 | `Authorization` | 404 `NOT_FOUND` |
| DELETE | /api/v1/accounts/{account_id}/pdf-password | Removes the saved PDF password for the account. | 200 | `Authorization` | 404 `NOT_FOUND` |

### Investments

All routes are under `/api/v1/wealth`. Holdings belong to an investment account. Money is in paise, units and NAV are
micro-units (x 1,000,000). Return values are in basis points.

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/wealth/portfolio | Returns the holdings, the totals, gain where a cost is added, the portfolio yearly return (XIRR) with its reason when it is not shown, the allocation by asset class, and the per-account totals. Net-worth history is at `/net-worth`. | 200 | `Authorization` | 401 |
| POST | /api/v1/wealth/holdings | Adds a holding to an open investment account. | 201 | `Authorization`, `Idempotency-Key` | 422 `VALIDATION_ERROR` or `INVALID_ISIN`, 404 `NOT_FOUND`, 409 `DUPLICATE_HOLDING`, 409 `ACCOUNT_CLOSED` |
| PATCH | /api/v1/wealth/holdings/{holding_id} | Changes a holding. Figures given are dated today unless a date is sent. | 200 | `Authorization`, `If-Match` | 409 `VERSION_CONFLICT`, 422 `VALIDATION_ERROR` |
| DELETE | /api/v1/wealth/holdings/{holding_id} | Deletes a holding and its cash flows. Allowed on a closed account. | 200 | `Authorization`, `If-Match` | 409 `VERSION_CONFLICT`, 404 `NOT_FOUND` |
| GET | /api/v1/wealth/holdings/{holding_id}/cashflows | Lists the purchases, sales and payouts of a holding. | 200 | `Authorization` | 404 `NOT_FOUND` |
| POST | /api/v1/wealth/holdings/{holding_id}/cashflows | Adds a purchase, sale, payout or reinvested dividend. | 201 | `Authorization`, `Idempotency-Key` | 422 `VALIDATION_ERROR`, 409 `DUPLICATE_CASHFLOW` |
| DELETE | /api/v1/wealth/holdings/{holding_id}/cashflows/{cashflow_id} | Deletes one cash flow. | 200 | `Authorization`, `If-Match` | 409 `VERSION_CONFLICT`, 404 `NOT_FOUND` |
| POST | /api/v1/wealth/accounts/{account_id}/match-balance | Posts one value update, dated today, that makes the account's ledger balance equal its holdings value. Sent with the total the owner confirmed. | 200 | `Authorization`, `Idempotency-Key` | 409 `HOLDINGS_CHANGED`, 409 `NO_HOLDINGS`, 422 `NOT_AN_INVESTMENT_ACCOUNT` |
| POST | /api/v1/wealth/cas/preview | Reads a CAS PDF and returns what an import would do. Writes nothing. The file is sent as multipart form data with the `account_id` and an optional `password`. | 200 | `Authorization` | 413 `FILE_TOO_LARGE`, 422 `UNSUPPORTED_FILE_TYPE`, 422 (a refusal code from the reader), 503 `PDF_READER_BUSY`, 422 `CAS_ACCOUNT_NOT_SUPPORTED` |
| POST | /api/v1/wealth/cas/import | Saves what the preview showed. The form also sends `file_hash` from the preview, so a different file is refused. | 200 | `Authorization`, `Idempotency-Key` | 409 `CAS_FILE_CHANGED`, plus the errors of `cas/preview` |

The uploaded file and the password are read by the PDF worker and are not stored.

### Categories

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/categories | Lists the spending and income categories. | 200 | `Authorization` | 401 |
| POST | /api/v1/categories | Creates an expense or income category, with a tax section and flags. | 201 | `Authorization` | 422 `VALIDATION_ERROR` |
| PATCH | /api/v1/categories/{category_id} | Sets whether one of your own expense categories is optional (`is_discretionary`), or whether any category you added is hidden from AI (`is_sensitive_private`). Send at least one. | 200 | `Authorization` | 404 `NOT_FOUND`, 422 `VALIDATION_ERROR` (system categories cannot change) |

### Transactions

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/transactions | Lists transactions, newest first, with filters and a cursor. | 200 | `Authorization` | 422 `VALIDATION_ERROR` |
| POST | /api/v1/transactions | Records an expense, income, transfer or refund. The body's `kind` picks the type. Expenses and refunds accept `is_provisional`. | 201 | `Authorization`, `Idempotency-Key` | 422 `VALIDATION_ERROR`, 400 `MISSING_IDEMPOTENCY_KEY`, 409 `IDEMPOTENCY_KEY_REUSED` |
| GET | /api/v1/transactions/{transaction_id} | Returns one transaction. | 200 | `Authorization` | 404 `NOT_FOUND` |
| GET | /api/v1/transactions/{transaction_id}/refunds | Returns `refunded_minor` and `refundable_minor`: what was refunded of an expense and what still can be. | 200 | `Authorization` | 404 `NOT_FOUND` |
| GET | /api/v1/transactions/{transaction_id}/statement | Returns the statement row the transaction came from, if any. | 200 | `Authorization` | 404 `NOT_FOUND` |
| PATCH | /api/v1/transactions/{transaction_id} | Changes notes, tax section, category, or the splits of an expense. | 200 | `Authorization`, `If-Match` | 409 `VERSION_CONFLICT`, 428, 400 `INVALID_IF_MATCH`, 404 `NOT_FOUND`, 422 `VALIDATION_ERROR` |
| POST | /api/v1/transactions/{transaction_id}/reverse | Posts a reversal entry for the transaction, dated like the transaction it cancels. An optional `transaction_date` in the body sets another date. | 201 | `Authorization`, `Idempotency-Key` | 404 `NOT_FOUND`, 400 `MISSING_IDEMPOTENCY_KEY`, 409 `IDEMPOTENCY_KEY_REUSED` |

### Splits

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/splits | Lists split shares, with optional `status` and `transaction_id` filters. | 200 | `Authorization` | 422 `VALIDATION_ERROR` |
| POST | /api/v1/splits/{split_id}/settle | Records money received for a split from one of your accounts. Returns the new transaction and the split. | 201 | `Authorization`, `Idempotency-Key` | 404 `NOT_FOUND`, 422 `VALIDATION_ERROR`, 400 `MISSING_IDEMPOTENCY_KEY` |

### Statements

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/statements | Lists uploaded statements, optionally by account or status. | 200 | `Authorization` | 422 `VALIDATION_ERROR` |
| POST | /api/v1/statements/upload | Uploads a CSV or bank PDF (multipart form). A bank PDF may create or find its account. | 201 | `Authorization`, `Content-Type: multipart/form-data` | 413 `FILE_TOO_LARGE`, 409 `DUPLICATE_STATEMENT`, 422 `ACCOUNT_REQUIRED`, 422 `VALIDATION_ERROR`, 404 `ACCOUNT_NOT_FOUND`, 503 `PDF_READER_BUSY`, 503 `STORAGE_NOT_CONFIGURED` |
| DELETE | /api/v1/statements/{statement_id} | Discards a statement that is not committed yet. | 200 | `Authorization` | 409 `STATEMENT_COMMITTED`, 404 `NOT_FOUND` |
| GET | /api/v1/statements/{statement_id}/review | Returns the statement, its rows and any import errors. | 200 | `Authorization` | 404 `NOT_FOUND` |
| PATCH | /api/v1/statements/rows/{row_id} | Sets a row's status, category, transfer decision, transfer account or EMI kind. | 200 | `Authorization` | 422 `VALIDATION_ERROR`, 404 `NOT_FOUND` |
| GET | /api/v1/statements/{statement_id}/document | Downloads the original file as an attachment, decrypted. Content type is the file's own. | 200 | `Authorization` | 404 `NOT_FOUND`, 404 `DOCUMENT_UNAVAILABLE`, 503 `STORAGE_NOT_CONFIGURED` |
| GET | /api/v1/statements/{statement_id}/import-errors/{error_id}/picture | Draws the printed row of an import error as a PNG, from a text bank PDF. A locked file uses the account's saved password. Nothing is stored. Returns `image/png`, with `no-store`. | 200 | `Authorization` | 404 `NOT_FOUND`, 404 `DOCUMENT_UNAVAILABLE`, 409 `PICTURE_UNAVAILABLE`, 422 `PDF_PASSWORD_REQUIRED`, 422 `PDF_SAVED_PASSWORD_WRONG`, 422 `PDF_ROW_NOT_FOUND`, 503 `PDF_READER_BUSY`, 503 `STORAGE_NOT_CONFIGURED` |
| POST | /api/v1/statements/{statement_id}/commit | Posts the reviewed statement to the ledger. Returns 200 if it was already committed. | 201 | `Authorization`, `Idempotency-Key` | 409 `STATEMENT_NOT_RECONCILED`, 409 `STATEMENT_OUT_OF_ORDER`, 409 `ACCOUNT_NUMBER_MISMATCH`, 422 `VALIDATION_ERROR`, 404 `NOT_FOUND` |

### Dashboard

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/dashboard/summary | Returns the Home figures, such as safe-to-spend. | 200 | `Authorization` | 401 |

### Budgets

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/budgets/{month} | Returns the budget for a month (`YYYY-MM`). | 200 | `Authorization` | 422 `VALIDATION_ERROR` (bad month) |
| PUT | /api/v1/budgets/{month} | Creates or replaces the budget for a month, with per-category limits. | 200 | `Authorization` | 422 `VALIDATION_ERROR` |
| DELETE | /api/v1/budgets/{month} | Deletes the budget for a month. | 200 | `Authorization` | 404 `NOT_FOUND` |

### Merchants

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/merchants | Lists known merchants. | 200 | `Authorization` | 401 |
| GET | /api/v1/merchants/review | Groups unmatched statement descriptors for review. `limit` is 1 to 200. | 200 | `Authorization` | 422 `VALIDATION_ERROR` |
| POST | /api/v1/merchants/aliases | Assigns a descriptor to a merchant and updates matching transactions. Returns 200 if the alias already existed. | 201 | `Authorization` | 409 `ALIAS_EXISTS`, 422 `VALIDATION_ERROR` |

### Net worth

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/net-worth/history | Month-end net worth for the last `months` months. | 200 | `Authorization` | 422 `VALIDATION_ERROR` |

### Recurring bills

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/recurring | Lists recurring bills with their next due date and price-rise flag. | 200 | `Authorization` | 401 |
| GET | /api/v1/recurring/calendar | Lists bills due in a month. `month` is `YYYY-MM`, from this month up to 12 months ahead. | 200 | `Authorization` | 422 `VALIDATION_ERROR` |
| POST | /api/v1/recurring | Creates a recurring bill. The merchant is found or created by name. | 201 | `Authorization` | 422 `VALIDATION_ERROR` |
| PATCH | /api/v1/recurring/{rule_id} | Changes amount, frequency, next date, mandatory, active or category. Null values are refused. | 200 | `Authorization` | 404 `NOT_FOUND`, 422 `VALIDATION_ERROR` |
| POST | /api/v1/recurring/{rule_id}/advance | Marks the bill paid and moves the next due date on. Optional `due_date` in the body. | 200 | `Authorization` | 404 `NOT_FOUND` |
| DELETE | /api/v1/recurring/{rule_id} | Deletes a recurring bill. | 200 | `Authorization` | 404 `NOT_FOUND` |
| GET | /api/v1/recurring/suggestions | Lists bills suggested from repeated charges. Nothing is added until confirmed. | 200 | `Authorization` | 401 |
| POST | /api/v1/recurring/suggestions/{merchant_id}/dismiss | Hides a suggestion for a merchant. | 200 | `Authorization` | 404 `NOT_FOUND` |

### Goals

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/goals | Lists goals. | 200 | `Authorization` | 401 |
| POST | /api/v1/goals | Creates a goal. | 201 | `Authorization` | 422 `VALIDATION_ERROR` |
| PATCH | /api/v1/goals/{goal_id} | Changes a goal. Only `target_date` and `linked_account_id` may be null. | 200 | `Authorization` | 404 `NOT_FOUND`, 422 `VALIDATION_ERROR` |
| DELETE | /api/v1/goals/{goal_id} | Deletes a goal. | 200 | `Authorization` | 404 `NOT_FOUND` |

### Tax

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/tax/summary | Totals per tax section for a financial year. `fy` is an optional query value; the default is the current year. | 200 | `Authorization` | 422 `VALIDATION_ERROR` |
| GET | /api/v1/tax/summary/{fy} | The same totals with the individual transactions in each section. | 200 | `Authorization` | 422 `VALIDATION_ERROR` |
| GET | /api/v1/tax/summary/{fy}/export | Downloads the itemised summary as CSV (`text/csv; charset=utf-8`). | 200 | `Authorization` | 422 `VALIDATION_ERROR` |

### Insights

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/insights/summary | Spending highlights, a monthly trend and the essential and optional split. No AI is used. | 200 | `Authorization` | 422 `VALIDATION_ERROR` |
| GET | /api/v1/insights/categories | Monthly totals per category. | 200 | `Authorization` | 422 `VALIDATION_ERROR` |

### AI assistant

These routes use the local model through Ollama. Nothing is sent to a cloud service. Requests are
limited to one at a time; a second one returns 429 `AI_BUSY`. Every POST here is counted against the
AI rate limit.

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/ai/status | Says whether Ollama is reachable, whether the model is installed, and lists installed models. | 200 | `Authorization` | 401 `UNAUTHORIZED` |
| POST | /api/v1/ai/chat | Answers a question by calling read-only lookup tools. Returns the answer and the tools used. | 200 | `Authorization`, `Idempotency-Key` | 503 `AI_UNAVAILABLE`, 503 `AI_MODEL_MISSING`, 503 `AI_NOT_LOCAL`, 504 `AI_TIMEOUT`, 502 `AI_PROVIDER_ERROR`, 502 `AI_INVALID_RESPONSE`, 429 `AI_BUSY`, 409 `IDEMPOTENCY_KEY_REUSED`, 422 `VALIDATION_ERROR` |
| POST | /api/v1/ai/insight | Writes the monthly summary from a snapshot of computed figures. No tools are used. | 200 | `Authorization`, `Idempotency-Key` | the same AI codes as `ai/chat`, plus 409 `IDEMPOTENCY_KEY_REUSED` |

### AI cloud review

The optional cloud review. It is off unless `FINSIGHT_CLOUD_AI_ENABLED` is `true`; `preview-payload` and `analyze` return 403
`AI_CLOUD_OFF` otherwise, and 503 `AI_CLOUD_NOT_CONFIGURED` when no key is set. The two POST routes are counted against the AI rate
limit. `preview-payload` sends nothing. `analyze` sends one request, and only with a consent token from
`preview-payload` for the same figures, provider, model and device. Source: `backend/app/api/v1/ai_cloud.py`.

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/ai/cloud/status | Says whether the cloud review is on and has a key, and the provider, host and model. Never returns the key. | 200 | `Authorization` | 401 `UNAUTHORIZED` |
| POST | /api/v1/ai/cloud/preview-payload | Returns the exact request body, the rounded figures, a payload hash and a consent token valid for 10 minutes. Sends nothing. | 200 | `Authorization` | 409 `AI_NOTHING_TO_REVIEW`, 403 `AI_CLOUD_OFF`, 503 `AI_CLOUD_NOT_CONFIGURED` |
| POST | /api/v1/ai/cloud/analyze | Checks the consent token and that the figures still match the hash, records the approval, then sends the approved bytes once. Returns the insight. | 200 | `Authorization`, `Idempotency-Key`, JSON body `payload_hash` and `consent_token` | 403 `AI_CONSENT_INVALID`, 409 `AI_PREVIEW_CHANGED`, 409 `AI_CONSENT_USED`, 502 `AI_CLOUD_KEY_REJECTED`, 503 `AI_CLOUD_LIMIT`, 503 `AI_CLOUD_MODEL_MISSING`, 504 `AI_CLOUD_TIMEOUT`, 503 `AI_CLOUD_UNREACHABLE`, 502 `AI_CLOUD_DECLINED`, 502 `AI_CLOUD_ERROR`, 502 `AI_INVALID_RESPONSE`, 429 `AI_BUSY`, 400 `MISSING_IDEMPOTENCY_KEY`, 409 `IDEMPOTENCY_KEY_REUSED` |

### Backups

| Method | Path | What it does | Success | Headers | Main errors |
|---|---|---|---|---|---|
| GET | /api/v1/backups/status | Returns the newest backup, whether it is late, the second copy and any warnings. | 200 | `Authorization` | 401 |
| POST | /api/v1/backups | Starts a backup now. It runs in the background and returns at once. | 202 | `Authorization` | 503 `BACKUPS_OFF`, 409 `BACKUP_IN_PROGRESS` |

## General error codes

Every error uses the envelope. The `code` is one of the values below, or a code named in the route
tables.

| HTTP status | Code | When |
|---|---|---|
| 400 | `BAD_REQUEST` | A generic bad request |
| 400 | `MISSING_IDEMPOTENCY_KEY` | A route that needs `Idempotency-Key` got none or a blank one |
| 400 | `INVALID_IDEMPOTENCY_KEY` | The key is longer than 128 characters or not printable ASCII |
| 400 | `INVALID_IF_MATCH` | `If-Match` is not a version number |
| 401 | `UNAUTHORIZED` | No bearer token, a bad token, or a revoked session |
| 401 | `INVALID_CREDENTIALS` | Wrong password at sign-in |
| 401 | `INVALID_REFRESH_TOKEN` | The refresh cookie is missing, expired or not valid |
| 403 | `FORBIDDEN` | A generic refusal |
| 403 | `CSRF_CHECK_FAILED` | `X-Requested-With` is missing or not `finsight` on refresh |
| 403 | `INVALID_SETUP_TOKEN` | The setup code does not match |
| 404 | `NOT_FOUND` | The record does not exist |
| 405 | `METHOD_NOT_ALLOWED` | The path exists but not for that method |
| 409 | `CONFLICT` | A generic conflict |
| 409 | `VERSION_CONFLICT` | `If-Match` is out of date; `meta.current` holds the current version |
| 409 | `IDEMPOTENCY_KEY_REUSED` | The key was used before for a different request |
| 413 | `FILE_TOO_LARGE` | Statement file above 25 MB |
| 422 | `VALIDATION_ERROR` | The body or a query value failed validation, or a domain rule refused it |
| 428 | `PRECONDITION_REQUIRED` | `If-Match` is missing on a PATCH that needs it |
| 429 | `RATE_LIMITED` | Request limit reached; see `Retry-After` |
| 429 | `TOO_MANY_ATTEMPTS` | Sign-in or setup locked after failed attempts; see `Retry-After` |
| 429 | `TOO_MANY_REQUESTS` | A generic too-many-requests response |
| 500 | `INTERNAL_ERROR` | An unexpected failure. The detail is only in the server log |
| 503 | `STORAGE_NOT_CONFIGURED` | `FINSIGHT_MASTER_KEY` is missing or not 64 hex characters |
| 503 | `SETUP_TOKEN_NOT_CONFIGURED` | `FINSIGHT_SETUP_TOKEN` is not set, so first-run setup is off |

Validation errors list up to five problems in the `message`, separated by semicolons.
