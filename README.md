<div align="center">

<img src="docs/assets/banner.svg" width="100%" alt="FinSight. Your money, on your own computer.">

<p>
FinSight is a private personal finance app for Indian households.<br>
It keeps a real double-entry ledger, reads your bank statements and tells you what is safe to spend.<br>
Your data stays on your own computer.
</p>

<p>
<a href="LICENSE"><img alt="Licence: MIT" src="https://img.shields.io/badge/licence-MIT-0e7f94"></a>
<img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776ab">
<img alt="React 18" src="https://img.shields.io/badge/react-18-2b5f6b">
<img alt="Runs on your computer" src="https://img.shields.io/badge/runs-on%20your%20computer-5a4a8a">
</p>

<p>
<a href="#quick-start"><b>Quick start</b></a> ·
<a href="#what-it-does"><b>What it does</b></a> ·
<a href="#screens"><b>Screens</b></a> ·
<a href="docs/TUTORIAL.md"><b>Tutorial</b></a> ·
<a href="docs/USER_GUIDE.md"><b>User guide</b></a> ·
<a href="#settings"><b>Settings</b></a> ·
<a href="#limits"><b>Limits</b></a>
</p>

<img src="docs/media/welcome.webp" width="100%" alt="The home page: Know what you can spend today, beside glass slabs for cash, card dues, bills, goals and what is safe to spend.">

<img src="docs/media/home.webp" width="100%" alt="The Home screen: safe to spend per day, this month's spending and income, net worth, bills coming up and where the money went.">

<sub>A real screenshot with made-up data, like every picture here.</sub>

</div>

> [!NOTE]
> The bank statement readers and the CAS reader were built from made-up
> statements and have not been checked against real ones. Compare your first imports with the original.

## Contents

- [Why FinSight](#why-finsight)
- [Quick start](#quick-start)
- [What it does](#what-it-does)
- [Screens](#screens)
- [How it works](#how-it-works)
- [Importing bank statements](#importing-bank-statements)
- [Investments](#investments)
- [The AI assistant](#the-ai-assistant)
- [Backups](#backups)
- [Settings](#settings)
- [Run from source](#run-from-source)
- [Security and privacy](#security-and-privacy)
- [Tests and checks](#tests-and-checks)
- [Project layout](#project-layout)
- [Limits](#limits)
- [Documentation](#documentation)
- [Licence](#licence)

## Why FinSight

| | |
|---|---|
| **Private** | No cloud account, no tracking and no bank login. The AI assistant runs on your computer. An optional cloud review is off by default, and sends only rounded monthly totals after you approve the exact request. |
| **Exact** | Every movement of money is a balanced double-entry record in whole paise. No rounding errors, and nothing posted is ever changed: a correction is a new, visible entry. |
| **Useful today** | One number leads the Home screen: what you can spend each day after card dues, bills and goals are set aside. |
| **Careful** | Nothing from a statement reaches your books until you commit it. Rows that FinSight is sure of are approved for you, and the rest wait for you. The rows must add up to its closing balance, and a file that states none is marked "Not checked". |

## Quick start

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/). Tested on Windows.

1. Get the code:

   ```powershell
   git clone https://github.com/kalyanreddy1009/finsight.git
   cd finsight
   Copy-Item .env.example .env
   ```

2. Run this three times. Paste the results into `.env` as `FINSIGHT_JWT_SECRET`, `FINSIGHT_MASTER_KEY` and
   `FINSIGHT_SETUP_TOKEN`:

   ```powershell
   docker run --rm python:3.12-slim python -c "import secrets; print(secrets.token_hex(32))"
   ```

3. Start it. The first build takes several minutes:

   ```powershell
   docker compose up -d --build
   ```

4. Open <http://localhost:8080>, choose **Set up FinSight**, pick a password and enter your setup code.

Then follow the [tutorial](docs/TUTORIAL.md), and turn on [backups](docs/BACKUPS.md) before you rely on it.
Updates, stopping and everything else about Docker: [docs/DOCKER.md](docs/DOCKER.md).

> [!WARNING]
> `docker compose down` keeps your data. `docker compose down -v` deletes it.

## What it does

### Everyday money

| Feature | What you get |
|---|---|
| Safe to spend | Cash, less card dues, essential bills due in the next 30 days and money set aside for goals, shown as an amount for each day left in the month |
| Transactions | Expenses, income and transfers. Search, filter by account or category, edit notes and category, record refunds, and reverse mistakes |
| Shared expenses | Split an expense with friends, see your own share, and record repayments |
| Provisional spending | Note a cash or card expense now. The matching statement row normally updates it instead of adding it twice |
| Accounts | Savings, cash, wallets, credit cards, loans and investments by balance. Card limits, use and due dates. Edit or close an account |
| Investments | Holdings of mutual funds, shares, ETFs, gold bonds, fixed deposits and provident funds, with allocation, gain and yearly return. Import a detailed CAS of CAMS or KFintech. See [Investments](#investments) |
| Net worth | The Accounts tab shows the current figure, the change since last month and a chart. A transaction dated in the future already counts in today's figure, as it does on Home |

### Planning

| Feature | What you get |
|---|---|
| Budgets | A monthly total and a limit for each category, each with its own alert level (50% to 100%, default 80%). Spending is worked out from your saved transactions |
| Bills | Add, edit, mark paid, pause or delete. A matching payment marks the bill as paid by itself, and each payment counts once. The Plan tab suggests bills from charges that repeat; nothing is added until you confirm it. A calendar shows renewals up to a year ahead. See [bill details](#bill-details) |
| Price rises | Compares the latest charge for each bill with the amount you expect. A rise above the threshold (5% by default) shows an "Up N%" badge on the Plan tab |
| Goals | Target, amount set aside, monthly contribution, status (Active, Paused, Completed), priority (1 to 99). Priority can be set and edited in the web client |
| Tax summary | Totals per tax section for an Indian financial year (April to March). Shows old-regime limits as information only: 80C ₹1,50,000, 80D ₹25,000, 80CCD ₹50,000, 24B ₹2,00,000. Download CSV on the Plan tab saves the selected year as a CSV file |

### Bill details

- A payment counts when it goes to the same merchant for a similar amount, from a few days before the due date. An
  expense typed in by hand counts when its description is exactly the bill's name.
- If the app matches the wrong payment, change the due date back and it stays.
- Marking a bill paid moves its next due date only. It does not record an expense.
- A bill's merchant cannot be changed after the bill is added.
- Reversing a payment after you edited the bill or marked it paid does not move the date back. Set it by hand.
- Marking a bill paid almost a full period late, then importing that payment, can skip the next reminder.
- Home reminds you of bills due in the next 7 days and of overdue ones.

### Insight

| Feature | What you get |
|---|---|
| Where it went | Spending by category, essential against optional, and the six-month trend |
| Highlights | Categories that are up on last month, budgets close to their limit and your biggest spend, all worked out without AI |
| Assistant | Ask about your money in plain words. It looks up your figures with ten read-only tools and lists what it looked up |

### Looking after your data

| Feature | What you get |
|---|---|
| Statement import | CSV files, and PDF statements of SBI, HDFC, ICICI and Axis accounts, including locked and scanned ones. A text PDF row that does not add up can be shown as a picture. Optional similar-name category suggestions. Detailed CAS files of CAMS or KFintech on the Investments page |
| Encrypted backups | Every night, checked before saving, with an optional second folder |
| Devices | See every signed-in browser and sign any of them out |

## Screens

<table>
<tr>
<td width="50%" valign="top"><b>Transactions</b><br><img src="docs/media/transactions.webp" width="100%" alt="Transactions grouped by day with day totals, search and filters."></td>
<td width="50%" valign="top"><b>Accounts and net worth</b><br><img src="docs/media/accounts.webp" width="100%" alt="Net worth chart by month above the list of accounts."></td>
</tr>
<tr>
<td valign="top"><b>Plan: budgets and bills</b><br><img src="docs/media/plan.webp" width="100%" alt="A monthly budget with category limits, and bills with a price rise marked."></td>
<td valign="top"><b>Bill calendar</b><br><img src="docs/media/bill-calendar.webp" width="100%" alt="A month calendar with the days bills are due."></td>
</tr>
<tr>
<td valign="top"><b>Statement review</b><br><img src="docs/media/statement-review.webp" width="100%" alt="Rows of an uploaded statement waiting for approval, with the closing balance matched."></td>
<td valign="top"><b>Assistant</b><br><img src="docs/media/assistant.webp" width="100%" alt="The assistant lists the bills due soon and shows that it looked up the bills."></td>
</tr>
<tr>
<td valign="top"><b>Add a transaction</b><br><img src="docs/media/add-transaction.webp" width="100%" alt="The new transaction form with amount, account, category and a split with friends."></td>
<td valign="top"><b>Privacy, devices and backups</b><br><img src="docs/media/privacy.webp" width="100%" alt="Signed-in devices, where data is kept, and the last backup."></td>
</tr>
</table>

**It fits a phone-sized screen too**

<img src="docs/media/phone.webp" width="100%" alt="Home, Transactions, Accounts, Plan and Assistant at phone width, side by side.">

To open it on a phone, use Tailscale for a private HTTPS address. The steps are in [docs/DOCKER.md](docs/DOCKER.md#phone-and-other-devices). They have not been tried yet, with FinSight or on a real phone. See [Limits](#limits).

## How it works

```mermaid
flowchart LR
  Browser["Your browser"] -->|"localhost:8080"| Web["Web container<br/>Caddy, React app"]
  Web -->|"/api"| API["API container<br/>FastAPI, no internet by default"]
  API --> DB[("SQLite ledger<br/>and encrypted files")]
  API -->|"every night"| Backups["Encrypted backups<br/>on your disk"]
  API -.->|"optional"| Bridge["Relay<br/>two requests only"]
  Bridge -.-> Ollama["Ollama<br/>on your computer"]
```

| Part | Built with |
|---|---|
| Web client | React 18, TypeScript, Vite |
| API | Python 3.12, FastAPI, plain SQL on SQLite |
| Statement reading | PyMuPDF, and RapidOCR for scans, in a separate process with time and memory limits |
| Assistant | Ollama with a small model fine-tuned on FinSight's own tools |
| Backups | The [age](https://age-encryption.org) format, through pyrage |
| Containers | Docker Compose, Caddy |

The rules that never bend, enforced by the database or tests: every posted entry sums to zero, amounts are whole
paise, posted lines cannot be changed, and the assistant can only read. More in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/DESIGN.md](docs/DESIGN.md).

## Importing bank statements

On the Accounts tab, choose "Upload statement". Check the rows, set categories, approve them, then commit. Nothing
reaches your ledger before that. A commit is refused until the rows match the closing balance and none is waiting for
review. A CSV without a balance column has nothing to check against: the page says so, and you compare it with your bank yourself.

Import the oldest statement first. An account whose opening balance is dated later than a statement cannot take that
statement, so date the opening balance on or before the first one you want to import.

### PDF statements

- **Banks:** account statements of SBI, HDFC, ICICI and Axis, read against the made-up layouts in
  [docs/STATEMENT_LAYOUTS.md](docs/STATEMENT_LAYOUTS.md). Credit card statements are refused. A CAS is not read here:
  use [Investments](#investments).
- **All or nothing:** a file with an unknown layout, an amount that cannot be placed or totals that do not match its
  rows is refused with a reason, and nothing is imported. SBI and ICICI print no totals, so check the first and last
  rows of those yourself.
- **Finding the account:** choose "New account from this statement" and FinSight finds the account by bank and last
  four digits, or adds it. If an account without a number may be the same one, it asks you. An account gets its number
  from the first text PDF you commit to it, and a text PDF of another number is then refused.
- **Locked PDFs:** you are asked for the password. It is saved for that account only if you tick "Remember", encrypted
  with your master key. "Forget password" or closing the account removes it.
- **Scans:** up to 10 pages, read on your computer. A scan is refused when a row does not add up with the running
  balance, a date is out of order, some text could not be read, or the summary figures are printed so close together
  that they are read as one number. No scanned row is approved for you, and you confirm the opening and closing balance
  against the original. ICICI prints no opening balance, so nothing checks the oldest row of an ICICI scan. An account
  added from a scan has no number, so choose that account yourself next time.
- **Row picture:** when a balance check flags a row, **Show the row in the PDF** draws a picture of that printed row.
  It works for text PDFs only. A scan that does not add up is refused at upload. A locked PDF needs its saved
  password (see Locked PDFs above). The picture is drawn on request, in the PDF reader, and is never stored. Pictures
  have their own queue: one at a time, with two more waiting.
- **Wrong upload:** "Discard statement" removes one you have not committed.
- **Safety limits:** each PDF is read in its own process, limited to 60 seconds and 512 MB, or 280 seconds and 1.5 GB
  for a scan (1 GB and 4 GB on Linux).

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

### Similar shop names

Optional, and off until you add the model files. When no rule matches a row, FinSight compares its shop name with the
shops it already knows, using a copy of the all-MiniLM-L6-v2 model on this computer. When a name is similar enough (0.82
or more), the row gets the category of that shop, and stays in review for you to confirm. FinSight never sets the
merchant from a similar name. A row that is approved automatically as a transfer or card EMI gets no suggestion.

- FinSight never downloads the model, and nothing is sent. You fetch two files yourself, `model.onnx` (about 90 MB)
  and `vocab.txt`, from the pinned revision. The steps are in [docs/DOCKER.md](docs/DOCKER.md#similar-shop-names).
- Without Docker, set `FINSIGHT_EMBEDDING_MODEL_DIR` to the folder that holds them. With Docker, set
  `FINSIGHT_CATEGORY_MODEL_FOLDER` in `.env`. Restart after you change either.
- If a file is missing or does not match its checksum, imports still work without suggestions, and the server log says so.
- Honest limit: in a small check with 71 made-up names, every suggestion at this level was right, but it found only a
  few of the names that the rules miss.

## Investments

Open **Accounts**, then **Investments**. The page is for mutual fund, demat, fixed deposit and PF, EPF or PPF
holdings. Holdings belong to an investment account, so add one first.

- **Add holding** takes a name, a class, an optional ISIN and folio number, and either units with a price per unit or
  a current value for a fixed deposit or provident fund. Cost is optional. Leave it blank if you do not know it.
- **Purchases and payouts** records what you bought, sold, received as a payout, or reinvested. The entries do not
  change the holding's units or cost. They are the history the yearly return is worked out from.
- **Gain** is shown only where a cost is added. A sold holding shows the profit or loss it made.
- **Yearly return (XIRR)** counts the money you put in and took out. It is not shown when the history does not
  explain the holding, and the page says why: no purchases yet, entries that do not match the holding's units or value
  date, less than 90 days of history, or a figure that cannot be worked out.
- Sold or matured holdings are listed under **Sold or matured**.

Prices are typed in, or come from a statement you import. FinSight does not download live prices.

### Holdings and net worth

Holdings do not change net worth by themselves. Net worth uses the account's ledger balance. When the holdings
of an account add up to a different figure, the page shows a note with **Use the holdings value**. Choosing it
asks you to confirm, then posts one value update dated today. It is not income or spending.

### Importing a CAS

A CAS is the consolidated account statement that CAMS or KFintech send as a PDF. On the Investments page, choose
**Import a statement**, pick the mutual fund or demat account it belongs to, and choose the PDF. Add the password if
the file has one. **Check statement** reads the file and shows what would change, without saving anything. Choose
**Import** to save it. The button names the number of holdings it will save.

- The file must be the detailed statement with transactions and selectable text, not a summary.
- The file and the password are not kept. FinSight keeps the holdings and purchase and sale entries it read.
- Importing the same statement again adds nothing twice. A purchase or sale that is already saved is recognised.
- A statement is refused when a line cannot be placed with certainty. The whole file is refused, and nothing is saved.
  Summary CAS files, NSDL and CDSL statements, scans, figures that do not add up, and lines of an unknown kind are
  all refused.

> [!IMPORTANT]
> The CAS reader was written from an assumed layout of a CAMS or KFintech CAS. It has only been tried with
> made-up statements, never with a real one. Compare the first import with the statement you received.

## The AI assistant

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

   With Docker, put `FINSIGHT_OLLAMA_MODEL=qwen3.5:2b` in `.env` instead of using `export`.

3. Start Ollama. The desktop app runs the server in the background. `ollama serve` runs it in a
   terminal. The default address is `http://127.0.0.1:11434`.
4. Start the backend and the web client, sign in, and open the Assistant tab. The Local AI card
   should say "On this device" with the model name.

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
- Chat and the monthly summary never leave the machine. Their only network call goes to the Ollama address above.
  The optional cloud review is the one exception, described below.

If the Ollama address is not `localhost` or a loopback IP, the AI endpoints return `AI_NOT_LOCAL`
and no request is sent.

### Cloud review (optional)

The cloud review is off until you turn it on. When it is on, it asks Google Gemini or OpenAI to comment on your
monthly figures. Nothing is sent until you approve the exact request.

- Turn it on with `FINSIGHT_CLOUD_AI_ENABLED=true`, and give your own key in `FINSIGHT_CLOUD_AI_KEY`. The key stays on
  the server and is never shown in the browser. With Docker, see [docs/DOCKER.md](docs/DOCKER.md#cloud-review).
- What is sent: approximate monthly income, and spending totals for this month and up to two earlier months that have
  activity. All figures are rounded to the nearest Rs 500. Spending uses ten built-in category names. Any other
  category name is added together as "Other". Private categories are added together with no name. Private income is
  left out.
- Never sent: account names, merchants, payment dates, descriptions, balances, goals or bills.
- The Assistant page shows the exact request before anything is sent. An approval works once, for ten minutes, for
  that request and that device. The approval is recorded in `audit_events` before the request is sent. Each send adds
  one row to `ai_requests`, and a finished review is saved in `ai_insights`. A failed send still uses up the approval.
- Google's free tier may use what is sent to improve its products, and its reviewers may read it. The paid tier does
  not. OpenAI can keep requests for up to 30 days to check for abuse. FinSight sends `store: false` to both.
- The cloud review has not been tried with a real key or a real provider. Its replies in the tests were made up.
  Chat and the monthly summary never use it.

On 500 made-up questions, the fine-tuned model answered 96.2% correctly. That score is somewhat optimistic; how it was
measured and what it gets wrong is in [docs/EVALUATION.md](docs/EVALUATION.md). In Docker, the assistant is switched
on with one line in `.env`: see [docs/DOCKER.md](docs/DOCKER.md#the-ai-assistant).

Another program can use the same ten read-only lookups over the Model Context Protocol. From `backend/`, with
`FINSIGHT_DB_PATH` set:

```bash
uv run python -m app.mcp
```

## Backups

FinSight can make an encrypted backup every night, at 2 am or soon after the server next starts. A backup
holds the database, the statement files and the master key. Turn it on with a backup folder and a public
key. Create the key with `keygen`, then move the private key off this PC: without it no backup opens, and
with it anyone can read everything in a backup.

The full steps, how to check a backup, how to restore after losing the PC, what each Privacy page message
means, and the limits are in [docs/BACKUPS.md](docs/BACKUPS.md). In Docker, the steps are in
[docs/DOCKER.md](docs/DOCKER.md).

## Settings

### All settings

Settings are read from `FINSIGHT_*` environment variables only. The app does not read a `.env` file.

With Docker, Compose reads `.env` and passes on only the settings named in `docker-compose.yml`. Any other line in
`.env` is ignored, for example the AI time limit and the rate limits.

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
| `FINSIGHT_CLOUD_AI_ENABLED` | No | Set to `true` to allow the optional cloud review. Default `false`. Each request still needs your approval on the Assistant page. With Docker, see [docs/DOCKER.md](docs/DOCKER.md#cloud-review). | Leave unset, or `true` |
| `FINSIGHT_CLOUD_AI_PROVIDER` | No | `gemini` (default) or `openai`. Used only by the cloud review. | Leave unset |
| `FINSIGHT_CLOUD_AI_MODEL` | No | Model name for the chosen provider. Letters, digits, dots, dashes and underscores, up to 100 characters. Default is set in `backend/app/ai/cloud_providers.py`. | Leave unset, or a model your provider offers |
| `FINSIGHT_CLOUD_AI_KEY` | No | Your own API key for the chosen provider. Read on the server only. The cloud review needs it. Blank means no key. | Your key. Never commit it |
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
| `FINSIGHT_EMBEDDING_MODEL_DIR` | No | Folder with `model.onnx` and `vocab.txt` (all-MiniLM-L6-v2) for [similar shop names](#similar-shop-names). Empty means no suggestions. The files are checked by SHA-256 at first use. With Docker, use `FINSIGHT_CATEGORY_MODEL_FOLDER` in `.env` instead. | Path to the folder you made, for example `C:\FinSight\models\all-MiniLM-L6-v2` |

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

### Settings used only by Docker

Docker reads these from `.env` in the project folder: `FINSIGHT_BIND`, `FINSIGHT_PORT`, `FINSIGHT_BACKUP_FOLDER`,
`FINSIGHT_BACKUP_COPY_FOLDER`, `FINSIGHT_CATEGORY_MODEL_FOLDER`, `FINSIGHT_DATA_SET`, `COMPOSE_PROFILES` and `TZ`. Each is explained in
[docs/DOCKER.md](docs/DOCKER.md#settings-used-only-by-docker).

## Run from source

For development, or if you do not want Docker.

### Requirements

- Python 3.12 (`backend/.python-version`, `requires-python = ">=3.12"`) and [uv](https://docs.astral.sh/uv/).
  Checked with uv 0.13.6.
- Node.js and npm. The repo does not pin a Node version (no `engines` field, no `.nvmrc`).
  Checked with Node 26.13.0 and npm 11.20.0. The lockfile is npm `lockfileVersion` 3, so use npm 7 or later.

### Run the backend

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

### Run the web client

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

### First run

1. Start the backend with `FINSIGHT_JWT_SECRET`, `FINSIGHT_SETUP_TOKEN` and `FINSIGHT_MASTER_KEY` set, then the web
   client.
2. Open `http://localhost:5173` and choose **Set up FinSight**.
3. Choose a password of at least 12 characters and enter your setup code.
4. Continue with lesson 2 of the [tutorial](docs/TUTORIAL.md).

## Security and privacy

- The refresh cookie `fs_refresh` is `HttpOnly`, `Secure` and `SameSite=Strict`. Browsers keep `Secure`
  cookies only on HTTPS or `http://localhost`, so use one of those. On a LAN address over plain HTTP the
  session will not persist.
- Run Setup before exposing the port. Until the owner exists, the setup code is the only protection.
- Login throttling is in memory: 5 failed attempts per client address and 50 across all addresses, per
  15 minutes. Setup-code failures count too. Counters reset on restart. `X-Forwarded-For` is trusted only
  in Docker, where the web container sets it.
- Secrets reach the app only as environment variables. With Docker, Compose reads them from `.env`: never commit or
  share that file.
- The only outbound HTTP call for chat and the monthly summary goes to the local Ollama server at `FINSIGHT_OLLAMA_URL`,
  and only when the assistant is used. The address must be `localhost` or a loopback IP. Redirects are not followed,
  and proxy environment variables are ignored for this call.
- Similar shop names make no network call. FinSight reads the model from the folder you set and never downloads it.
- The cloud review is the only other outbound call. It is off unless `FINSIGHT_CLOUD_AI_ENABLED` is `true`, and it
  sends a request only after you approve that exact request. Its host is fixed in the code (Google's or OpenAI's API).
- In Docker, only the web page is published, on `127.0.0.1`. The API container has no route to the internet, runs
  without root rights and has a read-only file system. The optional cloud review adds a second compose file that
  gives the API container internet access. See [docs/DOCKER.md](docs/DOCKER.md#cloud-review).
- Statement files, saved PDF passwords and backups are encrypted. **The database itself is not**: anyone who can read
  your disk can read it. Turn on BitLocker or similar disk encryption.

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

A test also checks that the packages Docker installs match the ones the app is tested with.

GitHub Actions runs these checks on every push and pull request (`.github/workflows/tests.yml`), and also builds both
Docker images.

## Project layout

```text
finsight/
├── backend/            FastAPI app and its tests (uv project)
│   └── app/
│       ├── api/        endpoints, sign-in, limits
│       ├── finance/    ledger, safe to spend, bills, insights, tax
│       ├── ingestion/  CSV and PDF statement reading, review, commit
│       ├── ai/         assistant, its tools and the figure check
│       ├── mcp/        read-only tools for other programs
│       ├── backup/     encrypted backups and restore
│       └── database/   SQL migrations and sessions
├── web/                React client (npm project)
├── docs/               guides, design and audit documents
├── docker-compose.yml  the containers
└── CLAUDE.md           project instructions and differences from the spec
```

## Limits

**Not built**

- Tax section totals and overall totals that the assistant sees still include categories hidden from it.
- A reset screen for a forgotten password. It is reset with a
  [command on the computer that runs FinSight](docs/TROUBLESHOOTING.md#forgotten-password).
- Reading credit card statements, and CAS files other than a detailed CAMS or KFintech statement with selectable text.
  Summary CAS files, NSDL and CDSL statements and scanned CAS files are refused.
- Live prices. Holding prices are typed in or come from an imported statement.
- Offline use and encryption of the database file. `FINSIGHT_DB_DRIVER=sqlcipher` exists as a switch, but
  its package is not included and such a database cannot be backed up.
- Automated releases and published images.

**Built, but not yet proven**

- Statement reading on real statements. Only made-up ones have been tried.
- Docker on Linux and macOS, and the browsers Safari and Firefox. No real phone or screen reader has been tried.
- Phone access through Tailscale. The steps are written in [docs/DOCKER.md](docs/DOCKER.md#phone-and-other-devices),
  but they have not been tried with FinSight or on a phone.
- The row picture and similar shop names have been tried only with made-up statements and a small check of names. Not
  yet with real bank statements.
- The optional cloud review. It has been tested only with made-up replies, never with a real key or provider. It
  covers the monthly review only. Chat does not use it.

**Good to know**

- One owner per installation, in rupees, with a dark theme only.
- An account's type can change only within its family: asset types among themselves, loans among themselves, and never
  a credit card. Its last four digits and opening balance can be edited, but not once an imported statement has set them,
  and not while the account is closed. See [Editing an account](docs/USER_GUIDE.md#editing-closing-and-reopening).
- The assistant is a small model. It can misread a figure, so check anything important.
- A transaction dated in the future already counts in today's balances.
- FinSight is not financial or tax advice. Tax limits are shown for the old regime, as information only.

The full requirement-by-requirement check is in [docs/COMPLETENESS.md](docs/COMPLETENESS.md), and what comes next is in
[docs/ROADMAP.md](docs/ROADMAP.md).

## Documentation

| Read this | To |
|---|---|
| [Tutorial](docs/TUTORIAL.md) | Go from nothing to a useful month, step by step |
| [User guide](docs/USER_GUIDE.md) | Look up any screen or action |
| [Docker](docs/DOCKER.md) | Install, update, stop and switch on the assistant |
| [Backups](docs/BACKUPS.md) | Set up, check and restore backups |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | Fix a problem |
| [Architecture](docs/ARCHITECTURE.md) | See how the parts fit together |
| [Design](docs/DESIGN.md) | Understand the ledger, statements and screens |
| [API](docs/API.md) | Look up an endpoint |
| [Statement layouts](docs/STATEMENT_LAYOUTS.md) | See which PDF layouts are read |
| [Assistant evaluation](docs/EVALUATION.md) | See how well the assistant answers |
| [Web design rules](docs/web-design-rules.md) | Change the interface |
| [Completeness](docs/COMPLETENESS.md) and [roadmap](docs/ROADMAP.md) | See what is done and what is next |
| [Releasing](docs/RELEASING.md) and [changelog](CHANGELOG.md) | Prepare a version |

## Deviations from the spec

The full list is in [CLAUDE.md](CLAUDE.md). In short:

- The client is a responsive web app in `web/`, not a native iOS or Android app.
- Raw `sqlite3` with versioned SQL migrations in `backend/app/database/migrations/`; no SQLAlchemy or Alembic.
- Journal entries start as `DRAFT` and are zero-sum checked when `POSTED`. Posted lines are immutable;
  corrections are reversal entries.
- No floats in any money path. Amounts are integer paise.

## Licence

[MIT](LICENSE).
