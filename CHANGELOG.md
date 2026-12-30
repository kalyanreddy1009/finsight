# Changelog

All notable changes to FinSight are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.1.0] - 2026-12-30

### Added

- Editing an account's type (within its family: asset types among themselves, loans among themselves,
  never credit cards), its last four digits for bank accounts, and its opening balance and date.
  An opening balance is locked once an imported statement sets it, and while the account is closed.
  A correction reverses the old ledger entry and posts a new one.
- An investments screen under Accounts, with holdings, purchases and payouts, allocation, gain, and
  yearly return (XIRR) where the recorded history explains the holding.
- Holdings of mutual funds, shares, ETFs, gold bonds, fixed deposits, and PF, EPF or PPF balances.
  Holdings never change net worth by themselves. "Use the holdings value" posts one value update
  after a confirmation.
- Importing a detailed CAS of CAMS or KFintech from the investments screen: a check step, then an
  import. The file and its password are not kept. Re-importing adds no cash flow twice.
- A picture of the printed row for a row that does not add up in a text bank PDF, from the statement review. The
  picture is drawn on request and never stored. Pictures have their own queue. Scans that do not add up are refused at
  upload, as before. Not checked with real bank statements.
- Optional similar shop names. With a local copy of the all-MiniLM-L6-v2 model, a row that no rule matched can get the
  category of a similar shop, for review. It never sets a merchant. Off until the model files are added in
  `docs/DOCKER.md`; FinSight never downloads them. Imports still work without them. Tried with made-up names only.
- GitHub Actions runs the tests, the style checks, a secret scan and the Docker builds on every push.
- An optional cloud review with Google Gemini or OpenAI, off by default. It sends rounded monthly totals only, after the
  owner approves the exact request. The approval works once, for ten minutes, for that request and device, and is
  recorded before sending. Private income is left out. Not yet tried with a real key or provider: the tests use pretend
  replies. Chat and the monthly summary stay on this computer.
- A phone access guide in `docs/DOCKER.md`, using Tailscale for a private HTTPS address. No app change is needed. It
  has not been tried with FinSight or on a real phone.

- A home page that explains what FinSight does, shown until you sign in and always at `/welcome`. It loads nothing from
  other sites.

### Changed

- A new look, shared with k8scnvs: near-black, pale steel and mist, with the Geist font, which is bundled with the app.
  The FinSight logo keeps its shape and takes the new colours. Setup and sign-in match it.
- An account with holdings must stay an investment account, and it cannot be closed while a holding has value.

### Fixed

- On a new install the built-in shops never got a category, because they were set up before any category existed. They
  now get it when a category with the matching name is created, so their rows are categorised and can be approved
  automatically. Shops that already have a category keep it. Categories created before this
  version are not linked: correct the category of a shop once and FinSight remembers it.

### Not built

- Offline sync, credit card PDFs, and chat over the cloud review (the review covers the monthly figures only).
- Live prices. Prices are typed in or come from the statement.
- Summary CAS files, NSDL and CDSL statements, and scanned CAS files.

## [1.0.0] - 2026-12-27

The first release.

### Added

- A ledger where every money movement is a balanced double-entry entry, stored as whole paise.
- Accounts for bank, cash, wallet, investment, fixed deposit, provident fund, physical asset and
  loan or credit card balances, with an optional opening balance.
- Closing and reopening accounts, with a check that the balance is settled first.
- Expense, income and transfer entries, with quick add on the Transactions tab.
- Refunds, recorded from the purchase they belong to, in full or in part.
- Splitting an expense between people, and recording when a split is paid back.
- Reversing a transaction with a correcting entry, so posted entries are never edited in place.
- Editing a transaction's notes, tax section, category and splits.
- Bank statement import for CSV files, with a review step before anything is saved.
- Bank statement import for text PDFs of SBI, HDFC, ICICI and Axis accounts.
- Password-protected PDF statements, with an option to remember the password for that account only.
- Scanned statements, read on this computer. Each scan is confirmed against the original before it
  is saved.
- Creating an account from the first statement, and discarding a statement that is not saved yet.
- Downloading the original file of a statement, and opening the statement behind a transaction.
- Monthly budgets, with a total limit, a limit for each category and an alert level for each.
- Recurring bills with reminders, a calendar of renewals up to a year ahead, and suggestions of
  bills from repeated charges.
- Goals with a target, an amount set aside, a monthly contribution and a priority.
- Net worth over time, shown on the Accounts tab.
- Spending insights with no AI: spending by category, a six-month trend and essential or optional
  spending.
- A tax summary for each Indian financial year, with a CSV download.
- A local AI assistant that answers questions with Ollama on this computer. It calls read-only
  lookups and shows which lookups each answer used.
- A privacy page that lists signed-in devices and lets you sign any of them out.
- Encrypted nightly backups with age, checked before they are saved, with a restore that goes into a
  separate folder.
- Hiding a category from the assistant, the monthly summary and connected AI tools.
- A command that resets a forgotten password on the computer that runs FinSight.
- A clear "Not checked" result for statements that state no closing balance.
- Docker setup with separate containers for the API, the web page and the optional AI bridge.

### Changed

- The web app is responsive and works on a phone. There is no native iOS or Android app.
- The screens use sentence case for every button, title and label.
- Transfers name both accounts, card due dates are shown, and overspending is named.
- Money is never stored or calculated as a decimal number.
- Bank PDFs are read in a separate process with a time limit and a memory limit.

### Fixed

- A reversal counts in the month of the mistake instead of lowering this month's spending.
- The assistant looks up one day when a question names one day, instead of the whole month.
- The assistant says what it searched when it finds no transactions, instead of showing an error.
- Equal reimbursable splits are allowed, because paying the whole bill for someone else is a real case.
- Refunds are left out of the tax totals.
- Essential and optional spending add up to 100 percent.
- Recurring bills no longer count the same payment twice, and a bill that was paused keeps its payments.
- Statements with a missing opening balance, dates out of order, or cut-off rows are refused with a
  reason.
- The net worth chart and the category totals stay in step with new entries.
- Backups are never replaced by a weaker copy, and a full disk or a wrong clock does not cost a good
  backup.
- Pages no longer scroll sideways at large text sizes on phones.

### Security

- Sign-in uses a password with rotating refresh tokens. Each device has its own session, and a
  reused refresh token signs that device out.
- Sign-in and setup are limited after repeated failures, from one address and across all addresses.
- Every API request is rate limited, with a separate, lower limit for the AI routes.
- Statement files and saved PDF passwords are encrypted with AES-256-GCM.
- The local AI address must be on this computer. Cloud model names are refused.
- The Docker containers have a read-only file system, drop Linux capabilities, and the API cannot
  reach the internet.
- The web page is published on 127.0.0.1 by default, so other devices on the network cannot reach it.
