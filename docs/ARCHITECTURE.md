# Architecture

This document explains how FinSight fits together, which rules must never break, and where to make a change.
It describes the code as it is in this repository. [CLAUDE.md](../CLAUDE.md) overrides the specification where
they differ, and [README.md](../README.md) covers setup and settings.

## Status and boundary

- FinSight is a private, single-owner personal finance app. It runs on one computer.
- The backend is a FastAPI app with raw `sqlite3`. The web client is React, Vite and TypeScript.
- Outbound calls: the local Ollama server, when the assistant is used, and the optional cloud review, which is off by
  default and sends only after the owner approves the exact request.
- Built: the ledger, auth and sessions, accounts and their edits, categories, transactions, splits, CSV and bank PDF
  import, investment holdings with a detailed CAMS or KFintech CAS import, the XIRR engine and investments screen,
  budgets, recurring bills, goals, tax summary, the local assistant, the optional cloud review, a picture of a
  text PDF row that does not add up, optional similar-name category suggestions from a local model, encrypted nightly
  backups, Docker, and tests on GitHub Actions.
- Not built: credit card PDF parsers (`NO_PARSER`), NSDL or CDSL statements, live prices, offline sync,
  SQLCipher in use by default, HTTPS outside localhost, and chat over the cloud review (which covers the monthly review only). See [Limits and open work](#limits-and-open-work).

## Technology decisions

| Choice | Reason | Where it is decided |
|---|---|---|
| Raw `sqlite3` with versioned SQL files | No ORM. Migrations are plain SQL, applied in order inside one transaction each | `backend/app/database/migrate.py`, `backend/app/database/migrations/` |
| Integer paise for every amount | No floats in money paths. Checked at the boundary and in the schema | `backend/app/core/money.py`, `journal_lines.signed_amount_minor` in `backend/app/database/migrations/0001_initial.sql` |
| Double-entry journal, entries start as `DRAFT` | Zero-sum is checked at the `DRAFT` to `POSTED` step, not per line insert | `backend/app/finance/ledger_service.py`, trigger in `backend/app/database/migrations/0001_initial.sql` |
| Posted entries are frozen | Corrections are reversal entries, so history is never rewritten | Triggers in migrations 0001, 0009 and 0010 |
| FastAPI with one response envelope | One shape for success and error: `data`, `error`, `meta` | `backend/app/api/envelope.py`, `backend/app/api/errors.py` |
| PDF parsing in a child process | A bad file cannot hold memory or CPU in the API process | `backend/app/ingestion/pdf_reader.py`, `backend/app/ingestion/pdf_worker.py` |
| AES-256-GCM for stored PDFs and passwords | Authenticated encryption under `FINSIGHT_MASTER_KEY` | `backend/app/ingestion/document_store.py`, `backend/app/ingestion/password_vault.py` |
| age encryption for backups | Backups open only with a private key kept off the PC | `backend/app/backup/encryption.py`, `backend/app/backup/service.py` |
| Argon2 for the owner password | Standard password hashing | `backend/app/core/security.py` |
| HS256 access tokens, 15 minutes | Short-lived bearer token, checked against the device row on every request | `backend/app/core/security.py`, `backend/app/api/deps.py` |
| React, Vite, TypeScript, mobile-first | The client is a responsive web app, not a native app | `CLAUDE.md`, `web/package.json` |
| Caddy in the web container | Serves the build, sets headers, passes `/api` to the API | `web/Caddyfile`, `web/Dockerfile` |
| Ollama for the assistant | Model runs on this computer only | `backend/app/ai/ollama_provider.py`, `web/bridge.Caddyfile` |
| Optional cloud review (Gemini or OpenAI) | Off by default. Sends rounded monthly totals only, after the owner approves the exact request | `backend/app/ai/cloud_review.py`, `backend/app/ai/cloud_providers.py`, `backend/app/api/v1/ai_cloud.py` |

## Diagrams

### 1. System context

```mermaid
flowchart LR
    owner["Owner in a browser on this PC"] -->|"HTTP on 127.0.0.1"| finsight["FinSight app"]
    finsight -->|"Only when the assistant is used"| ollama["Ollama on this PC"]
    finsight -->|"Nightly"| backups["Backup folder on this PC"]
    finsight -->|"Optional"| copy["Second backup folder"]
    owner -->|"Statement files"| finsight
```

### 2. Docker containers and networks

```mermaid
flowchart LR
    browser["Browser"] -->|"127.0.0.1:8080"| web["web (Caddy)"]
    web -->|"/api to api:8000"| api["api (FastAPI)"]
    api -.->|"relay, assistant profile"| bridge["ai-bridge (Caddy)"]
    bridge -->|"host.docker.internal:11434"| ollama["Ollama on the host"]
    subgraph internal ["internal network, no route to internet"]
        api
        bridge
    end
    subgraph edge ["edge network"]
        web
        bridge
    end
```

Source: `docker-compose.yml`. The `internal` network is declared with `internal: true`. The `web` and `ai-bridge`
services sit on both networks, and the `api` service sits only on `internal`. The `ai-bridge` service is
only started with the `assistant` profile.

### 3. Backend modules

```mermaid
flowchart TB
    main["app/main.py: create_app"] --> router["app/api/v1/router.py"]
    router --> routes["Route modules: transactions, statements, accounts, plan, ai, backups"]
    routes --> deps["app/api/deps.py: auth, idempotency, rate limit"]
    routes --> ledger["app/finance/ledger_service.py"]
    routes --> queries["app/finance/queries.py and read models"]
    routes --> ingest["app/ingestion: pipeline, statement_commit"]
    ingest --> reader["app/ingestion/pdf_reader.py"]
    reader --> worker["app/ingestion/pdf_worker.py in a child process"]
    ingest --> ledger
    routes --> ai["app/ai: tool_agent, assistant, ollama_provider"]
    ai --> mcp["app/mcp/tools.py read-only queries"]
    routes --> backup["app/backup: service, schedule, encryption"]
    ledger --> db[("SQLite via app/database/session.py")]
    queries --> db
    ingest --> db
    backup --> db
```

### 4. Sequence diagrams

#### (a) Posting a transaction

```mermaid
sequenceDiagram
    participant W as Web client
    participant A as API route
    participant D as deps.py
    participant L as LedgerService
    participant S as SQLite
    W->>A: POST /api/v1/transactions with Idempotency-Key
    A->>D: Check bearer token and device
    A->>D: Read and namespace Idempotency-Key
    A->>L: record_expense or record_income
    L->>S: BEGIN IMMEDIATE and look up the key
    alt key already used with same request
        S-->>L: Existing transaction
    else new key
        L->>S: Insert DRAFT entry, lines and transaction row
        L->>S: UPDATE status to POSTED
        S-->>L: Trigger checks zero-sum and fires rollup
    end
    L->>S: COMMIT
    A-->>W: 201 with envelope
```

Sources: `backend/app/api/v1/transactions.py` (`create_transaction`), `backend/app/api/deps.py`
(`idempotency_key`), `backend/app/finance/ledger_service.py` (`_run`, `_post_entry`).

#### (b) Importing a PDF statement from upload to commit

```mermaid
sequenceDiagram
    participant W as Web client
    participant A as statements route
    participant R as PdfReader
    participant P as pdf_worker process
    participant S as SQLite and document store
    participant C as statement_commit
    W->>A: POST /api/v1/statements/upload
    A->>A: Check size, kind and password
    A->>R: Read file
    R->>P: Start child with memory and CPU limits
    P-->>R: Parsed rows or a PDF_ error code
    R-->>A: ParsedStatement
    A->>S: Store encrypted file, statement and rows as REVIEW_REQUIRED
    W->>A: PATCH rows and review
    W->>A: POST /api/v1/statements/id/commit
    A->>C: commit_statement with Idempotency-Key
    C->>S: Post entries, set statement APPROVED
    A-->>W: 201, or 409 STATEMENT_NOT_RECONCILED
```

Sources: `backend/app/api/v1/statements.py` (`upload_statement`, `commit`),
`backend/app/ingestion/pdf_reader.py`, `backend/app/ingestion/pipeline.py`,
`backend/app/ingestion/statement_commit.py`.

#### (c) An assistant question with tool calls

```mermaid
sequenceDiagram
    participant W as Web client
    participant A as ai route
    participant T as tool_agent
    participant O as Ollama on loopback
    participant R as Read-only SQLite connection
    W->>A: POST /api/v1/ai/chat
    A->>A: Check one request at a time and loopback address
    A->>T: answer_with_tools
    loop Up to 3 rounds
        T->>O: Chat with tool specs
        O-->>T: Tool call
        T->>R: Run lookup, query_only
        R-->>T: Result, truncated to 12000 characters
    end
    T->>T: Check figures against tool results
    T-->>A: Answer, or withheld answer
    A->>A: Write ai_requests row without text
    A-->>W: Envelope with answer and tools_used
```

Sources: `backend/app/api/v1/ai.py` (`chat`, `_open_tool_reader`), `backend/app/ai/tool_agent.py`
(`MAX_TOOL_ROUNDS`, `TOOL_RESULT_MAX_CHARS`), `backend/app/ai/figure_guard.py`.

#### (d) Nightly backup

```mermaid
sequenceDiagram
    participant S as BackupScheduler
    participant B as backup service
    participant D as SQLite database
    participant F as Backup folder
    participant C as Second folder
    S->>B: Due after FINSIGHT_BACKUP_HOUR
    B->>D: Snapshot database
    B->>B: Check integrity and foreign keys, count missing documents
    B->>B: Build tar with manifest and optional master key
    B->>F: Write finsight-stamp.tar.age
    B->>C: Copy and check SHA-256, if set
    B->>F: Keep newest FINSIGHT_BACKUP_KEEP
    B->>D: Record BACKUP_CREATED in audit_events
```

Sources: `backend/app/backup/schedule.py`, `backend/app/backup/service.py` (`_run`, `_build_archive`),
`backend/app/backup/retention.py`, `backend/app/backup/folder.py`.

### 5. Trust boundaries

```mermaid
flowchart LR
    subgraph pc ["This PC, trusted"]
        browser["Browser with access token in memory"]
        api["API process"]
        db[("finsight.db")]
        files["Encrypted statement files"]
        subgraph child ["Child process per PDF"]
            worker["pdf_worker"]
        end
    end
    subgraph local ["Local model"]
        ollama["Ollama on loopback"]
    end
    browser -->|"HTTP, one origin"| api
    api --> db
    api --> files
    api -->|"stdin and stdout"| worker
    api -->|"loopback only"| ollama
```

The boundary that matters most is the PDF worker. It handles untrusted file content, so it gets its own process,
a memory and CPU cap, and no file writes (see [Security model](#security-model)). The second boundary is the
Ollama address, which must be loopback. The third is the backup folder, which holds encrypted data that can
leave the PC.

The cloud review consent flow. `POST /ai/cloud/preview-payload` builds the request from monthly totals and returns
its bytes, a SHA-256 hash of them and a signed token that lasts 10 minutes and is bound to that hash, the provider,
the model and the device (`backend/app/ai/cloud_review.py`, `issue_consent`). The token is signed with a key derived
for this purpose, not the JWT secret. `POST /ai/cloud/analyze` then checks the token, rebuilds the request and
refuses it if the hash differs. It records the approval in `audit_events` before anything is sent, so a token works
once, and a failed send uses it up. The bytes sent are the ones the owner saw. Sources: `backend/app/api/v1/ai_cloud.py`
(`analyze`, `_verify`, `_rebuild`, `_grant`), `backend/app/ai/cloud_review.py` (`grant_consent`, `verify_consent`).

## Rules that must not break

Each rule names the code or trigger that enforces it. A change that weakens one of them needs a review.

| Rule | What it means | Enforced by |
|---|---|---|
| Balanced entries | Lines of a posted entry sum to zero, with at least two lines and one currency | Trigger `trg_journal_entry_post_requires_balance` in `backend/app/database/migrations/0001_initial.sql` |
| Integer paise | Amounts are integers. Floats are refused | `backend/app/core/money.py` (`to_minor`, rejects floats); `journal_lines.signed_amount_minor` CHECK `typeof = 'integer'` in migration 0001 |
| Posted lines frozen | No insert, update or delete of lines once the entry is `POSTED` | Triggers `trg_journal_lines_no_insert_when_posted`, `trg_journal_lines_no_update_when_posted`, `trg_journal_lines_no_delete_when_posted` in migration 0001 |
| Posted entries frozen | Only a provisional entry can be upgraded to committed. Other fields cannot change | Trigger `trg_journal_entry_posted_is_frozen`, last recreated in `backend/app/database/migrations/0010_split_request_hash.sql` |
| Committed entries not deleted | A committed entry is removed only by a reversal | Trigger `trg_prevent_committed_journal_delete` in migration 0001 |
| Reversals | A correction posts a `REVERSAL` entry that undoes the current state | `LedgerService.reverse_entry` and `_build_reversal` in `backend/app/finance/ledger_service.py` |
| Idempotency keys | Every money write needs `Idempotency-Key`. A reused key with a different request is refused with 409 | `idempotency_key` in `backend/app/api/deps.py`; `_run` and `IdempotencyConflictError` in `backend/app/finance/ledger_service.py`; handler in `backend/app/api/errors.py` |
| If-Match on edits | `PATCH` on accounts and transactions needs `If-Match` with the row version. A stale version gets 409 `VERSION_CONFLICT` | `backend/app/api/versions.py` (`parse_if_match_version`, 428 when missing); `backend/app/api/v1/accounts.py`, `backend/app/api/v1/transactions.py` |
| Loopback-only AI | The Ollama host must be `localhost` or a loopback address, with no credentials | `is_local_url` and `ensure_local` in `backend/app/ai/ollama_provider.py`; `ai-bridge` relays only two paths (`web/bridge.Caddyfile`) |
| Read-only assistant | The model's tools read through a connection the database refuses to write through | `open_readonly` (`mode=ro`) in `backend/app/mcp/server.py`; `PRAGMA query_only` in `backend/app/api/v1/ai.py` (`_open_tool_reader`) |
| Statement must reconcile before commit | Commit is refused until the difference is zero, with no import errors or pending rows | `backend/app/ingestion/statement_commit.py` (`reconciliation_diff_minor != 0`, `_require_committable`) |

## Repository structure

```text
finsight/
├── backend/
│   ├── app/
│   │   ├── api/          routes (v1/), deps.py, envelope.py, errors.py, auth_service.py, versions.py
│   │   ├── core/         config.py, money.py, security.py, replay_cache.py
│   │   ├── database/     session.py, migrate.py, seed.py, migrations/ (0001 to 0019)
│   │   ├── finance/      ledger_service.py, queries.py, safe_to_spend.py, rollups, recurring, tax, goals
│   │   ├── ingestion/    pipeline.py, statement_commit.py, pdf_reader.py, pdf_worker.py, parsers/
│   │   ├── ai/           tool_agent.py, assistant.py, figure_guard.py, ollama_provider.py
│   │   ├── mcp/          read-only tool server (stdio), also used by the assistant
│   │   ├── backup/       service.py, schedule.py, encryption.py, retention.py, restore.py
│   │   └── main.py       create_app
│   ├── docker/           start.sh, relay.py
│   ├── tests/            pytest suite
│   ├── Dockerfile
│   └── pyproject.toml
├── web/
│   ├── src/              App.tsx, api/, auth/, components/, layout/, pages/, styles/, hooks/
│   ├── Caddyfile        web container, serves the build and /api
│   ├── bridge.Caddyfile ai-bridge container, two Ollama paths only
│   └── Dockerfile
├── docs/                 this file, DESIGN.md, DOCKER.md, BACKUPS.md, web-design-rules.md and others
├── docker-compose.yml
├── .env.example
└── CLAUDE.md
```

Sources: the directories above exist in the repository. `backend/docker/` holds `start.sh` and `relay.py`.

## Data flow and storage

### Where data lives

| Data | Where | Encrypted |
|---|---|---|
| Ledger, accounts, categories, transactions, budgets, bills, goals | SQLite file at `FINSIGHT_DB_PATH` (default `finsight.db`). In Docker, `/data/<set>/finsight.db` in the `data` volume | No. The database is plain SQLite. SQLCipher exists as a switch but is not the default |
| Device sessions (refresh token hashes) | `devices` table. Only the SHA-256 of each refresh token is stored | Hashed, not encrypted |
| Owner password | `owner_credentials` table, Argon2 hash | Hashed |
| Audit log | `audit_events` table | No |
| Statement files (original PDF or CSV) | Folder at `FINSIGHT_DOCS_DIR` (default `docs_store`). In Docker, `/data/<set>/docs` | Yes, AES-256-GCM. Each file has its own data key, wrapped by the master key (`FSD2` format in `backend/app/ingestion/document_store.py`) |
| Saved PDF password | Per account, when "Remember" is ticked | Yes, AES-256-GCM under the master key (`backend/app/ingestion/password_vault.py`) |
| Master key | `FINSIGHT_MASTER_KEY`, environment only | Not stored by the app |
| AI request audit | `ai_requests` and `ai_insights` tables. Question and answer text are not stored | No |
| Backups | Folder at `FINSIGHT_BACKUP_DIR`, files named `finsight-<stamp>.tar.age` | Yes, age. The archive holds the database, statement files, and the master key in plain text inside the encrypted archive when the key is set |

### Tables

Built by migrations in `backend/app/database/migrations/`:

- Auth and audit: `owner_credentials` (0002), `devices` (0001, with refresh grace columns from 0004), `audit_events` (0001, rebuilt in 0018).
- Accounts and categories: `accounts` (0001, `emi_card_id` from 0008), `account_balance_snapshots`, `categories`, `merchants`, `merchant_aliases` (0005), `account_requests` (0007), `dismissed_recurring_merchants` (0013).
- Statements: `statements` (0001, with `balance_source` from 0006, `read_from_scan` from 0016, `account_number_masked` from 0017), `statement_rows` (0003, transfer and review columns from 0006, `original_category_id` from 0012), `import_errors` (0001), `category_corrections` (0012).
- Ledger: `journal_entries` (0001, `adjusts_transaction_id` from 0009, `split_request_hash` from 0010), `journal_lines` (0001), `transactions` (0001), `reimbursable_splits` (0001), `used_bill_payments` (0014).
- Plan: `budgets`, `budget_categories`, `recurring_rules`, `financial_goals`, `investment_holdings` (0001, with `current_nav_micro` and `version` from 0020).
- Investments: `holding_cashflows` and `wealth_requests` (0020). The `account_requests` table (0007) also serves account opening-balance edits.
- Rollups: `monthly_category_rollups` (0001, maintained by trigger in 0015).
- AI: `ai_requests`, `ai_insights` (0001).
- Schema only, not written by the app: `server_changelog` (0001). The sync feature it was meant for is not built.

Each migration runs with its `schema_migrations` row in one `BEGIN IMMEDIATE` transaction (`backend/app/database/migrate.py`).

## Security model

- **Sessions.** Sign-in creates a `devices` row and returns an access token (15 minutes, `ACCESS_TOKEN_TTL_SECONDS` in `backend/app/core/security.py`). The access token lives in browser memory only (`web/src/api/client.ts`). The refresh token is set as cookie `fs_refresh`, which is `HttpOnly`, `Secure` and `SameSite=Strict` (`backend/app/api/v1/auth.py`).
- **Refresh rotation.** Each refresh replaces the token. A token reused outside a short grace period revokes its device (`rotate_refresh` in `backend/app/api/auth_service.py`). A session ends after 30 idle days (`REFRESH_TOKEN_TTL_SECONDS`) or 90 days total (`ABSOLUTE_SESSION_LIFETIME_SECONDS`).
- **Device check.** Every request checks that the device is not revoked (`current_device_id` in `backend/app/api/deps.py`).
- **Login and setup throttle.** In memory. Each address may fail 5 times in 15 minutes, and all addresses together may fail 50 times (`LoginThrottle` in `backend/app/core/security.py`). A wrong setup code counts as a failure (`backend/app/api/v1/auth.py`). Counters reset on restart.
- **Rate limits.** In memory, per client address, per 60 seconds: reads 600, writes 120, AI POST 20 (`backend/app/api/deps.py`, `backend/app/core/config.py`). Health is exempt.
- **Forwarded addresses.** Outside Docker, uvicorn runs with `--no-proxy-headers`. In Docker, `backend/docker/start.sh` trusts `X-Forwarded-For`, because only the `web` container can reach the API and it sets that header.
- **Statement encryption.** See the table in [Data flow and storage](#data-flow-and-storage).
- **PDF process limits.** Each read runs in a child process (`backend/app/ingestion/pdf_reader.py`). A row picture has
  its own queue: one at a time, two waiting (`PICTURE_LIMITS`), and uses the text limits below. Text PDFs: 60 seconds wall time, 60 seconds CPU, 512 MB on Windows or 1 GB on Linux, 2 at a time, 4 waiting. Scans: 280 seconds wall, 900 seconds CPU, 1.5 GB on Windows or 4 GB on Linux, 1 at a time, none waiting. The worker caps itself with a Windows job object or `RLIMIT_AS`, `RLIMIT_CPU` and `RLIMIT_FSIZE` set to 0 (`backend/app/ingestion/pdf_limits.py`). Limits are in `ReaderLimits` and `SCAN_LIMITS`.
- **Upload limits.** 25 MB per file (`MAX_FILE_BYTES` in `backend/app/ingestion/pipeline.py`). Up to 100 text PDF pages (`MAX_PAGES` in `backend/app/ingestion/pdf_text.py`). Scans up to 10 pages (`MAX_SCANNED_PAGES` in `backend/app/ingestion/pdf_scan.py`).
- **Container limits.** Set per service in `docker-compose.yml`. The `api` container has a read-only file system, 2 GB memory, 2 CPUs and 200 processes. The `web` container has 128 MB and 1 CPU. The `ai-bridge` container has 64 MB and 0.5 CPU. All containers drop Linux capabilities and set `no-new-privileges`. The API runs as user 10001 (`backend/Dockerfile`).
- **Web headers.** `web/Caddyfile` sets a Content Security Policy, `X-Content-Type-Options`, `Referrer-Policy` and `Permissions-Policy`. `/api` responses are `no-store`.
- **Secrets.** Only from environment variables. The app does not read a `.env` file (`backend/app/core/config.py`). With Docker, Compose reads `.env` and passes the named settings on.

## Limits and open work

- Not built: credit card PDF parsers (uploads return `NO_PARSER`, `backend/app/ingestion/pipeline.py`), NSDL and CDSL statements, live prices, offline sync (`server_changelog` is unused).
- The similar-name model is optional and runs only on this PC. `backend/app/ingestion/embedding_model.py` checks the two
  files by SHA-256 on first use, and keeps up to 5,000 vectors in memory. Nothing is written to `merchants.embedding_blob`,
  and vectors are lost on restart. A suggestion is a category only, and it is never stored as a merchant.
- A CAS is read only through `/api/v1/wealth/cas/preview` and `/api/v1/wealth/cas/import`. The CAS reader is written from an assumed layout and has not met a real file. A CAS sent to `/statements/upload` is refused with `NO_PARSER`.
- The PDF child process has no container of its own. In Docker it shares the API container, which cannot reach the
  internet unless the optional cloud review is on (`docker-compose.cloud.yml`). That file also lets the API container
  reach other services on this PC directly. Without Docker, nothing blocks its network access.
- Categories marked private (`is_sensitive_private`) are left out of what a model can read, or merged into one "Private" amount. Overall and tax section totals still include them. The rules are in `app/finance/ai_privacy.py`, and the assistant, the monthly insight and the MCP tools share them.
- The web page is plain HTTP on `127.0.0.1`. The Tailscale steps for HTTPS on phones are in [docs/DOCKER.md](DOCKER.md#phone-and-other-devices); they have not been tried.
- Docker has been tested on Windows only.
- Login throttle and rate limit counters are in memory and reset on restart.
- The assistant's figure check is limited. See [docs/EVALUATION.md](EVALUATION.md).
- Some statement statuses in the schema are not written by the pipeline yet. See [docs/DESIGN.md](DESIGN.md#life-of-a-statement).
- See [docs/COMPLETENESS.md](COMPLETENESS.md) for the requirement-by-requirement audit.
