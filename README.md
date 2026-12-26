# FinSight

FinSight is a local-first personal finance ledger. Every money movement is a balanced double-entry
journal entry stored as integer paise, and it runs on your own machine with a FastAPI backend and
a mobile-first React web client.

The full specification is in [finsight_v2_0_technical_architecture_and_engineering_specification.md](finsight_v2_0_technical_architecture_and_engineering_specification.md).
[CLAUDE.md](CLAUDE.md) overrides it where they differ.

## Status

| Area | Status | Notes |
|---|---|---|
| Ledger engine | Built | Double-entry journal, `DRAFT` to `POSTED`, reversals, integer paise |
| Auth | Built | Single owner, setup, login, refresh, logout, device list and revoke |
| Accounts | Built | Asset and liability subtypes, optional opening balance |
| Categories | Built | Spending and income categories, list and create (Plan tab) |
| Transactions | Built | Expense, income, transfer, refund; expense splits; settle split; reverse; edit notes, tax section and category |
| Statement import | Built, CSV and bank PDFs | Upload, row review, commit once reconciled |
| Dashboard | Built | Safe-to-spend summary |
| Net-worth history | Built | `GET /api/v1/net-worth/history?months=12` month-end net worth. The Accounts tab shows the current figure, the change since last month and a chart. A transaction dated in the future already counts in today's figure, as it does on Home |
| Spending insights | Built | `GET /api/v1/insights/summary`, computed without AI. Home cards for spending by category, the six-month trend and highlights. The Assistant tab shows the same highlights. Monthly totals per category are kept current at posting and served by `GET /api/v1/insights/categories`. Home splits this month's spending into essential and optional, and a category's essential mark can be changed on Plan. |
| Web client | Built | Home, Transactions, Accounts, Plan and Assistant tabs. Plan holds budgets, recurring bills, goals, tax summary and categories. The Privacy page lists signed-in devices and signs them out |
| Bank PDF parsers | Built, not checked on real statements | Text PDFs of SBI, HDFC, ICICI and Axis account statements, read against the made-up layouts in [docs/STATEMENT_LAYOUTS.md](docs/STATEMENT_LAYOUTS.md). A file with an unknown layout, an amount that cannot be placed, or printed totals that do not match its rows is refused with a reason and nothing is imported. SBI and ICICI print no totals, so check the first and last rows of those yourself. You can upload a PDF without adding its account first: choose "New account from this statement" and FinSight finds the account by bank and last four digits, or adds it. When you already have an account that may be the same one but has no number, it asks you to choose instead of adding a second copy. An account gets its number from the first text PDF you commit to it. "Discard statement" removes an upload you have not committed yet, so you can upload it to another account. For an account that has a number, a text PDF of another number is refused. An account added from a scan has no number, so choose that account yourself for its next statement. A locked PDF asks for its password. The password is saved for that account only if you tick "Remember", encrypted with `FINSIGHT_MASTER_KEY`, and "Forget password" or closing the account removes it. A text PDF whose summary block is incomplete, has a dated line in the middle of it, or has values that cannot be read is refused with `PDF_BAD_SUMMARY`. Scanned PDFs of up to 10 pages are read with RapidOCR on this computer. Text recognition makes mistakes, so a scan is refused when a row does not add up with the running balance, when a date is out of order, or when it shows text that could not be read. A scan is also refused when the summary figures under the table are printed so close together that they are read as one number. No scanned row is approved automatically, and you confirm the opening and closing balance against the original before committing. ICICI prints no opening balance, so nothing checks the amount of the oldest row of an ICICI scan. Only made-up scans have been tried. Each PDF is read in a separate process limited to 60 seconds and 512 MB (1 GB on Linux), or 280 seconds and 1.5 GB (4 GB on Linux) for a scan, so a bad file cannot stall the app. That process is not cut off from the network yet |
| Card and CAS PDF parsers | Not built | Uploads are rejected (`NO_PARSER`) |
| Budgets | Built | Monthly total limit and per-category limits, each category with its own alert level (50% to 100%, default 80%); spending is read from posted ledger entries |
| Recurring bills | Built | Add, edit, mark paid (advances the next due date only), pause or resume, delete. Editing works in the web client and the API. The merchant cannot be changed after creation. The Plan tab also suggests bills from charges that repeat; nothing is added until you confirm it. A payment to the same merchant for a similar amount, from a few days before the due date, counts as paid. An expense typed in by hand counts when its description is exactly the bill's name. Each payment counts once. If the app matches the wrong one, change the due date back and it stays. Limits: reversing a payment after editing the bill or marking it paid does not move the date back, so set it by hand; and marking a bill paid almost a full period late, then importing that payment, can skip the next reminder |
| Price-creep detection | Built | `GET /api/v1/recurring` compares each bill's latest posted expense (matched by merchant, else by description) with its expected amount, in integer basis points. A rise above the bill's threshold (default 5%) shows an "Up N%" badge on the Plan tab. Home reminds you of bills due in the next 7 days and of overdue ones |
| Goals | Built | Target, amount set aside, monthly contribution, status (Active, Paused, Completed), priority (1 to 99). Priority can be set and edited in the web client |
| Investments, CAS import, XIRR screens | Not built | `backend/app/finance/xirr_engine.py` exists; no endpoint or screen uses it |
| Tax summary | Built | Totals per tax section for an Indian financial year (April to March). Shows old-regime limits as information only: 80C ₹1,50,000, 80D ₹25,000, 80CCD ₹50,000, 24B ₹2,00,000. Download CSV on the Plan tab saves the selected year as a CSV file |
| AI assistant | Built, local only | Ollama on this machine: status, chat and monthly summary. Off until Ollama is running with the model pulled. See [Local AI assistant](#local-ai-assistant-optional) |
| Offline sync | Not built | `/sync/*` is deferred per CLAUDE.md |
| Backend serving the web build | Built, in Docker | The web container serves the built client with Caddy and passes `/api` to the API. Plain HTTP on this PC only. Outside Docker only the Vite dev server is set up |
| Docker deployment | Built, tested on Windows | `docker-compose.yml` with the API, web and optional AI bridge containers. See [docs/DOCKER.md](docs/DOCKER.md). Not tested on Linux or macOS |
| Encrypted backups | Built | Nightly backup of the database, statement files and master key, encrypted with age (pyrage), checked before it is saved, newest 14 kept, optional second folder. Not copied off the PC. See [docs/BACKUPS.md](docs/BACKUPS.md) |
| SQLCipher encryption at rest | Not built | `FINSIGHT_DB_DRIVER=sqlcipher` switch exists, but `sqlcipher3` is not a declared dependency; default is plain SQLite |

## Requirements

- Python 3.12 (`backend/.python-version`, `requires-python = ">=3.12"`) and [uv](https://docs.astral.sh/uv/).
  Checked with uv 0.13.6.
- Node.js and npm. The repo does not pin a Node version (no `engines` field, no `.nvmrc`).
  Checked with Node 26.13.0 and npm 11.20.0. The lockfile is npm `lockfileVersion` 3, so use npm 7 or later.

## Run the backend

Run these from `backend/`:

```bash
cd backend
uv sync
```

Set the environment variables (see the table below) in the same shell, then start the server:

```bash
uv run uvicorn app.main:create_app --factory --reload --no-proxy-headers
```

`--no-proxy-headers` stops uvicorn from trusting `X-Forwarded-For` from loopback peers. Without it, a client behind the dev proxy could fake its address and dodge the login throttle and the rate limits.

The API listens on `http://127.0.0.1:8000`. Check it with:

```bash
curl http://127.0.0.1:8000/api/v1/health
```

The database is created and migrated on startup. OpenAPI docs are disabled.
In PowerShell, set variables with `$env:NAME = "value"` instead of `export NAME=value`.

### Environment variables

Settings are read from `FINSIGHT_*` environment variables only. The app does not read a `.env` file.

| Variable | Required | What it is | How to get a value |
|---|---|---|---|
| `FINSIGHT_JWT_SECRET` | Yes | Signs access tokens. At least 32 bytes. The API refuses to start without it. If it may have leaked, change it and also revoke every signed-in device. | `uv run python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `FINSIGHT_SETUP_TOKEN` | Yes, for first run | One-time code you choose. Typed into the Setup Code field on the first-run Setup screen. Without it, `/api/v1/auth/setup` returns 503. Once the owner exists, setup returns 409. | Choose any long random string, for example the output of the command above |
| `FINSIGHT_MASTER_KEY` | Yes, for statement upload | 32-byte key as 64 hex characters. Encrypts stored statement files with AES-256-GCM. Without it, uploads return 503 `STORAGE_NOT_CONFIGURED`. Losing it makes stored files unreadable. | `uv run python -c "import secrets; print(secrets.token_hex(32))"` |
| `FINSIGHT_DB_PATH` | No | SQLite database file. Default `finsight.db`, relative to the working directory (`backend/` in the commands above). | Path you choose |
| `FINSIGHT_DOCS_DIR` | No | Folder for stored statement files. Default `docs_store`, relative to the working directory. | Path you choose |
| `FINSIGHT_DB_DRIVER` | No | `sqlite` (default) or `sqlcipher`. The `sqlcipher` option needs the `sqlcipher3` package, which you must install yourself. | Leave unset |
| `FINSIGHT_DB_KEY` | No | Passphrase for SQLCipher. Only used when `FINSIGHT_DB_DRIVER=sqlcipher`. | Any long random string |
| `FINSIGHT_ALLOWED_ORIGINS` | No | JSON list of browser origins allowed to call the API. Empty by default. `"*"` is refused. The Vite dev proxy does not need it. | `'["http://localhost:5173"]'` |
| `FINSIGHT_CLOUD_AI_ENABLED` | No | Read into settings but nothing uses it yet. | Leave unset |
| `FINSIGHT_OLLAMA_URL` | No | Address of the local Ollama server. Default `http://127.0.0.1:11434`. The host must be `localhost` or a loopback address (`127.0.0.1`, `::1`, any `127.x.x.x`), with no user name or password. Any other host is refused with `AI_NOT_LOCAL`. | Leave unset unless Ollama listens on another port here |
| `FINSIGHT_OLLAMA_MODEL` | No | Model name sent to Ollama for chat and the monthly summary. Default `finsight-sft:2b`. It must run on this computer: names ending in `cloud` are refused. The model must be installed in Ollama, or the Assistant status shows it as missing. | Leave unset, or set the name of a model you installed |
| `FINSIGHT_AI_TIMEOUT_SECONDS` | No | Time limit for one question or summary, in whole seconds, including every tool lookup. Default `120`. Allowed range `1` to `600`. | Leave unset |
| `FINSIGHT_RATE_LIMIT_READS_PER_MINUTE` | No | Requests per client address per minute for GET and HEAD. Default `600`. Must be a positive whole number. | Leave unset |
| `FINSIGHT_RATE_LIMIT_WRITES_PER_MINUTE` | No | Requests per client address per minute for other methods. Default `120`. Must be a positive whole number. | Leave unset |
| `FINSIGHT_RATE_LIMIT_AI_PER_MINUTE` | No | POST requests under `/api/v1/ai` per client address per minute. Default `20`. Must be a positive whole number. | Leave unset |
| `FINSIGHT_BACKUP_DIR` | No | Folder for encrypted backups. It must exist; the app never creates it. Backups are off unless this and `FINSIGHT_BACKUP_RECIPIENT` are both set. In Docker, set `FINSIGHT_BACKUP_FOLDER` in `.env` instead. | Path you choose, for example `C:\FinSight\backups` |
| `FINSIGHT_BACKUP_COPY_DIR` | No | Optional second folder. Each backup is copied there and checked by SHA-256. In Docker, set `FINSIGHT_BACKUP_COPY_FOLDER` instead. | Path on another disk, if you have one |
| `FINSIGHT_BACKUP_RECIPIENT` | No | age public key (`age1...`) that backups are encrypted to. The private key never goes in this variable. | Run `uv run python -m app.backup keygen <file>` from `backend/`, or the Docker command in [docs/BACKUPS.md](docs/BACKUPS.md) |
| `FINSIGHT_BACKUP_KEEP` | No | How many of the newest backups to keep. Default `14`. Must be at least 1. | Leave unset |
| `FINSIGHT_BACKUP_HOUR` | No | Local hour (0 to 23) after which the nightly backup is due. Default `2`. | Leave unset |

Example, with placeholder values only (bash):

```bash
export FINSIGHT_JWT_SECRET='replace-with-a-random-string-of-at-least-32-bytes'
export FINSIGHT_SETUP_TOKEN='replace-with-your-setup-code'
export FINSIGHT_MASTER_KEY='0000000000000000000000000000000000000000000000000000000000000000'
export FINSIGHT_DB_PATH="$HOME/finsight-data/finsight.db"
export FINSIGHT_DOCS_DIR="$HOME/finsight-data/docs_store"
```

The all-zero master key above is a placeholder. Generate a real one for any actual use.
Keep the database and document folders outside the repository. The root `.gitignore` ignores `*.db`
and `docs_store/` as a backstop.

### FINSIGHT_SETUP_TOKEN

The setup token is a code you choose before the first start; the server does not issue it. The
first-run Setup screen asks for it in the Setup Code field. The owner account is created only if it
matches. After setup, `/auth/setup` refuses further requests, so the variable can be removed.

## Run the web client

Run these from `web/`:

```bash
cd web
npm install
npm run dev
```

Open `http://localhost:5173`. That is the Vite default; `web/vite.config.ts` does not set a port.
The dev server proxies every `/api` request to `http://127.0.0.1:8000`, so start the backend first and
use the Vite URL in the browser. The browser never calls the backend port directly.

To proxy to a backend on another address, set `FINSIGHT_API_TARGET` in the shell or in a `.env`
file in `web/`, for example `FINSIGHT_API_TARGET=http://127.0.0.1:8001`. `web/vite.config.ts` reads
it. The default is `http://127.0.0.1:8000`. This setting belongs to the web client; the backend
still reads no `.env` file.

## First run

1. Start the backend with `FINSIGHT_JWT_SECRET`, `FINSIGHT_SETUP_TOKEN` and `FINSIGHT_MASTER_KEY` set.
2. Open `http://localhost:5173`. The Setup screen appears because no owner exists yet.
3. Enter a password of at least 12 characters, confirm it, give this browser a name, and enter the
   setup code from `FINSIGHT_SETUP_TOKEN`.
4. On the Accounts tab, add an account and pick a subtype such as `BANK_SAVINGS` or `CREDIT_CARD`.
5. On the Plan tab, add a category (expense or income).
6. On the Plan tab, set a monthly budget, add a recurring bill, add a goal, and view the tax summary for the current financial year. Budget categories and bills use expense categories.
7. On the Transactions tab, add a transaction with quick add. Choose the account and category.
8. On the Accounts tab, upload a `.csv` statement for an account with the CSV file type. Review the
   rows, then commit. Commit is refused with 409 `STATEMENT_NOT_RECONCILED` until the statement
   reconciles to its closing balance, has no import errors, and has no rows pending review.

### CSV statement format

The parser is `backend/app/ingestion/csv_parser.py`. Header matching is case-insensitive and
ignores extra spaces. Each column may use any of these names:

- **Date** (required): `date`, `txn date`, `transaction date`, `value date`
- **Description** (required): `description`, `narration`, `particulars`, `remarks`
- **Amounts**, either split or single:
  - Split: a debit column (`debit`, `withdrawal`, `withdrawal amt`, `dr`) and a credit column
    (`credit`, `deposit`, `deposit amt`, `cr`).
  - Single: an `amount` column. A negative value is a debit.
- **Balance** (optional, used for reconciliation): `balance`, `closing balance`, `running balance`

Also: UTF-8 (a BOM is accepted); day-first dates such as `31/12/2026`, `2026-12-31`, `31-Dec-2026`
or `31/12/26`; amounts in rupees with at most two decimals, optionally with a `₹`, `INR` or `Rs` prefix,
a `Cr`/`Dr` suffix or commas; exactly one of debit or credit above zero per row. Newest-first files are
reversed automatically. Limits: 25 MB and 20,000 data rows.

## Local AI assistant (optional)

The Assistant tab answers questions with a model that runs on this machine through
[Ollama](https://ollama.com). It stays off until Ollama is running and the model is installed.

1. Install Ollama from `ollama.com`.
2. Install a model. The default, `finsight-sft:2b`, is qwen3.5:2b fine-tuned on FinSight's own tools. It is
   not in the Ollama library, so create it from the folder that holds its GGUF file and `Modelfile`:

   ```bash
   ollama create finsight-sft:2b -f Modelfile
   ```

   Without that file, use the stock model. It answers noticeably fewer questions correctly:

   ```bash
   ollama pull qwen3.5:2b
   export FINSIGHT_OLLAMA_MODEL=qwen3.5:2b
   ```

3. Start Ollama. The desktop app runs the server in the background. `ollama serve` runs it in a
   terminal. The default address is `http://127.0.0.1:11434`.
4. Start the backend and the web client, sign in, and open the Assistant tab. The Local AI card
   should show Ready.

How it works:

- To answer a question, the model calls FinSight's read-only lookup tools (budgets, bills, spending and so on)
  and words the result. The lookups use a read-only database connection, so it cannot change the ledger.
  The page lists what each answer looked up. A small model can still misread a figure: check anything important.
- The monthly summary works from a snapshot of figures FinSight has already computed, with no tools.
- One AI request runs at a time. The server refuses a second request with `AI_BUSY` (HTTP 429), and
  the page disables Send and the suggestion chips while a request runs.
- Each request that reaches the model writes one row to the `ai_requests` table in the local database:
  the purpose, the outcome, the latency and a hash (for a question: of its length and the tools used). The question and the answer text are not stored.
  Monthly summaries are also saved in `ai_insights`.
- Nothing leaves the machine. The only network call goes to the Ollama address above.

If the Ollama address is not `localhost` or a loopback IP, the AI endpoints return `AI_NOT_LOCAL`
and no request is sent.

## Backups

FinSight can make an encrypted backup every night, at 2 am or soon after the server next starts. A backup
holds the database, the statement files and the master key. Turn it on with a backup folder and a public
key. Create the key with `keygen`, then move the private key off this PC: without it no backup opens, and
with it anyone can read everything in a backup.

The full steps, how to check a backup, how to restore after losing the PC, what each Privacy page message
means, and the limits are in [docs/BACKUPS.md](docs/BACKUPS.md). In Docker, the steps are in
[docs/DOCKER.md](docs/DOCKER.md).

## Security notes

- The refresh cookie `fs_refresh` is `HttpOnly`, `Secure` and `SameSite=Strict`. Browsers keep `Secure`
  cookies only on HTTPS or `http://localhost`, so use one of those. On a LAN address over plain HTTP the
  session will not persist.
- Run Setup before exposing the port. Until the owner exists, the setup code is the only protection.
- Login throttling is in memory: 5 failed attempts per client address and 50 across all addresses, per
  15 minutes. Setup-code failures count too. Counters reset on restart. `X-Forwarded-For` is not trusted.
- Secrets come only from environment variables. Do not commit them or put them in a `.env` file.
- The only outbound HTTP call is to the local Ollama server at `FINSIGHT_OLLAMA_URL`, and only when
  the assistant is used. The address must be `localhost` or a loopback IP. Redirects are not followed,
  and proxy environment variables are ignored for this call.

## Tests and checks

Backend, from `backend/`:

```bash
uv run pytest -q
uv run ruff check .
```

Web, from `web/`:

```bash
npm run typecheck
npm run lint
npm test
npm run build
```

`npm run build` runs the type check and then `vite build`, writing to `web/dist/`.

## Project layout

```text
finsight/
├── backend/   FastAPI app, ledger, ingestion and pytest suite (uv project)
├── web/       React, Vite and TypeScript client (npm project)
├── docs/      web-design-rules.md, the rules the web client follows
└── CLAUDE.md  project instructions and deviations from the spec
```

## Deviations from the spec

The full list is in [CLAUDE.md](CLAUDE.md). In short:

- The client is a responsive web app in `web/`, not a native iOS or Android app.
- Raw `sqlite3` with versioned SQL migrations in `backend/app/database/migrations/`; no SQLAlchemy or Alembic.
- Journal entries start as `DRAFT` and are zero-sum checked when `POSTED`. Posted lines are immutable;
  corrections are reversal entries.
- No floats in any money path. Amounts are integer paise.
