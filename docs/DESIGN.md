# Design

This document explains how FinSight works from the owner's side: the screens, the ledger model, the life of a
statement and a journal entry, how safe-to-spend is worked out, how the assistant answers, and how backups
are made and restored. For how the parts fit together, see [ARCHITECTURE.md](ARCHITECTURE.md). The interface
rules are in [web-design-rules.md](web-design-rules.md).

## Information architecture

The app has five tabs in the bottom bar on a phone and the side rail on a wide screen. Privacy is not a tab.
It is a link beside Sign out, at `/privacy`.

```mermaid
flowchart TB
    setup["Setup and sign in"] --> shell["App shell"]
    shell --> home["Home: this month, runway, bills, insights"]
    shell --> tx["Transactions: list, quick add, detail, split, reverse"]
    shell --> accounts["Accounts: balances, statements, net worth"]
    shell --> plan["Plan: budgets, bills, goals, tax, categories"]
    shell --> assistant["Assistant: status, chat, monthly summary"]
    shell --> privacy["Privacy: devices, backups"]
```

Sources: `web/src/layout/navItems.ts` (five tabs), `web/src/App.tsx` (routes, `/privacy` outside the tabs).

## Ledger model

Every money movement is a journal entry with two or more lines. The lines sum to zero. An account balance is the
sum of its lines. A transaction row is a summary of one entry, used for lists and filters.

```mermaid
erDiagram
    accounts ||--o{ journal_lines : "has lines"
    journal_entries ||--|{ journal_lines : "contains"
    journal_entries ||--o| transactions : "summarised by"
    transactions ||--o{ reimbursable_splits : "may have"
    categories }o--|| accounts : "ledger account"
    merchants |o--o{ transactions : "matched to"
    statements ||--o{ statement_rows : "stages"
    statements }o--|| accounts : "belongs to"
    statements ||--o{ journal_entries : "source of"
    statement_rows }o--o| transactions : "committed as"
    categories ||--o{ monthly_category_rollups : "summed per month"
    budgets ||--o{ budget_categories : "limits"
    categories ||--o{ budget_categories : "limited"
    merchants ||--o{ recurring_rules : "bill for"
    accounts ||--o{ financial_goals : "linked to"
    journal_entries ||--o{ journal_entries : "reverses"
    devices ||--o{ audit_events : "acts in"
    ai_requests ||--o{ ai_insights : "produces"

    accounts {
        TEXT id PK
        TEXT name
        TEXT account_class
        TEXT account_subtype
        INTEGER opening_balance_minor
        INTEGER version
    }
    journal_entries {
        TEXT id PK
        DATE entry_date
        TEXT entry_type
        TEXT status
        TEXT idempotency_key
        INTEGER is_provisional
    }
    journal_lines {
        TEXT id PK
        TEXT journal_entry_id FK
        TEXT account_id FK
        INTEGER signed_amount_minor
    }
    transactions {
        TEXT id PK
        TEXT journal_entry_id FK
        TEXT account_id FK
        TEXT category_id FK
        DATE transaction_date
        INTEGER amount_minor
        INTEGER user_share_minor
        TEXT transaction_type
        INTEGER version
    }
    statements {
        TEXT id PK
        TEXT account_id FK
        TEXT processing_status
        INTEGER opening_balance_minor
        INTEGER closing_balance_minor
        INTEGER reconciliation_diff_minor
    }
    statement_rows {
        TEXT id PK
        TEXT statement_id FK
        TEXT row_status
        TEXT transfer_status
        INTEGER amount_minor
    }
    categories {
        TEXT id PK
        TEXT ledger_account_id FK
        TEXT category_type
        TEXT name
    }
    merchants {
        TEXT id PK
        TEXT canonical_name
    }
    reimbursable_splits {
        TEXT id PK
        TEXT transaction_id FK
        INTEGER owed_amount_minor
        INTEGER settled_amount_minor
        TEXT status
    }
    budgets {
        TEXT id PK
        TEXT period_month
        INTEGER total_limit_minor
    }
    budget_categories {
        TEXT id PK
        TEXT budget_id FK
        TEXT category_id FK
        INTEGER limit_minor
    }
    recurring_rules {
        TEXT id PK
        TEXT merchant_id FK
        INTEGER expected_amount_minor
        TEXT frequency
        DATE next_expected_date
    }
    financial_goals {
        TEXT id PK
        INTEGER target_amount_minor
        INTEGER current_locked_amount_minor
        TEXT status
    }
    monthly_category_rollups {
        TEXT year_month PK
        TEXT category_id PK
        INTEGER net_expense_minor
        INTEGER tx_count
    }
    devices {
        TEXT id PK
        TEXT device_name
        INTEGER is_revoked
    }
    audit_events {
        TEXT id PK
        TEXT event_type
        TEXT actor_device_id FK
    }
    ai_requests {
        TEXT id PK
        TEXT purpose
        TEXT status
    }
    ai_insights {
        TEXT id PK
        TEXT ai_request_id FK
        TEXT insight_type
    }
```

Only the main columns are shown. The full shape is in the migrations under
`backend/app/database/migrations/`. The `journal_entries` shape includes `adjusts_transaction_id` (0009) and
`split_request_hash` (0010). `statements` includes `balance_source`, `read_from_scan` and
`account_number_masked` (0006, 0016, 0017). `statement_rows` includes the transfer, reversal and EMI columns
(0006) and `original_category_id` (0012).

Each category has its own ledger account, so an expense's category total is a ledger balance. Two system
accounts hold money that is not yet settled: `sys-pending-reimbursements` and `sys-opening-equity`
(`backend/app/database/seed.py`).

### How the common movements are written

Amounts below are paise, with made-up numbers. Each example sums to zero.

**Expense of 1,000.00, all yours.** The bank account pays. The category gets the full amount.

| Account | Signed amount (paise) |
|---|---|
| Savings account (asset) | -100000 |
| Groceries category (expense) | +100000 |
| Total | 0 |

**Split expense of 1,000.00, where 400.00 is owed back by a friend.** The category gets only your share.
The friend's share goes to the pending reimbursements account, and a split row records the 400.00 owed.
(`LedgerService.record_expense` in `backend/app/finance/ledger_service.py`.)

| Account | Signed amount (paise) |
|---|---|
| Savings account | -100000 |
| Dining category (your share, 600.00) | +60000 |
| Pending reimbursements (owed to you) | +40000 |
| Total | 0 |

When the friend pays 400.00, a `REIMBURSEMENT_SETTLEMENT` entry adds money to the bank and clears the pending
account: savings +40000, pending reimbursements -40000.

**Transfer of 5,000.00 between two of your accounts.** One account goes down, the other goes up. The entry type
is `INTERNAL_TRANSFER`. A payment to a credit card is a `CARD_SETTLEMENT` with the same shape.

| Account | Signed amount (paise) |
|---|---|
| Savings account | -500000 |
| Current account | +500000 |
| Total | 0 |

**Refund of 300.00 on an earlier grocery expense.** The refund goes back to the bank, and the category total
drops. The entry type is `REFUND`, and the transaction is linked to the original (`linked_transaction_id`).

| Account | Signed amount (paise) |
|---|---|
| Savings account | +30000 |
| Groceries category | -30000 |
| Total | 0 |

Income works the same way in reverse: the bank goes up and an income category goes down.

### Corrections

A posted entry is never edited. To correct one, the app posts a `REVERSAL` entry whose lines are the opposite of
the current lines. It has the date of the transaction it cancels, or of a later edit to that transaction, so the
figures of the right month change. A change of category or split posts an adjustment entry linked to the transaction. Editing the
notes or tax section changes only the transaction row.
(`reverse_entry` and `_build_reversal` in `backend/app/finance/ledger_service.py`.)

## Life of a statement

A statement is staged first, then committed. Nothing reaches the ledger until the commit.

```mermaid
stateDiagram-v2
    [*] --> REVIEW_REQUIRED: upload parsed and rows staged
    REVIEW_REQUIRED --> REVIEW_REQUIRED: rows edited, transfer choices made
    REVIEW_REQUIRED --> APPROVED: commit with zero difference
    REVIEW_REQUIRED --> [*]: discard, no ledger entries
    APPROVED --> [*]
```

The `processing_status` column in `statements` also allows `UPLOADED`, `PARSING` and `FAILED`
(`backend/app/database/migrations/0001_initial.sql`, `ProcessingStatus` in `backend/app/api/v1/statements.py`).
The current pipeline does not write `UPLOADED` or `PARSING`, and it writes `FAILED` nowhere, so those states are
not reached in practice. Discard accepts `REVIEW_REQUIRED` and `FAILED` (`backend/app/ingestion/statement_discard.py`).

Each row in `statement_rows` has its own `row_status`:

| Row status | Meaning |
|---|---|
| `PENDING_REVIEW` | Needs the owner to look at it |
| `AUTO_APPROVED` | Matched with confidence. Scanned rows are never auto-approved |
| `USER_APPROVED` | The owner accepted it |
| `REJECTED` | The owner rejected it, so it is not posted |
| `DUPLICATE` | Matches a transaction already in the ledger |
| `COMMITTED` | Posted to the ledger by the commit |

A row also has a `transfer_status` (`NONE`, `SUGGESTED`, `AUTO`, `CONFIRMED`, `REJECTED`). A row that is a
transfer between two of your accounts is posted as a transfer, not as an expense.

The commit checks the statement again before it posts anything. It needs `reconciliation_diff_minor` of zero,
no import errors, and no pending rows (`backend/app/ingestion/statement_commit.py`). The API returns 409
`STATEMENT_NOT_RECONCILED` otherwise. The commit posts each approved row with the key `stmt:<statement id>:<row index>`,
so a retry does not post twice.

## Life of a journal entry

```mermaid
sequenceDiagram
    participant S as Service method
    participant E as journal_entries
    participant L as journal_lines
    participant T as transactions
    participant R as monthly_category_rollups
    S->>E: INSERT with status DRAFT
    S->>L: INSERT each line, not yet posted
    S->>T: INSERT transaction summary
    S->>E: UPDATE status to POSTED
    E-->>S: Trigger checks at least two lines, one currency, sum zero
    E-->>R: Trigger adds expense lines to the month
    Note over E,L: From here, the entry and its lines cannot change
```

Insert as `DRAFT`, then post. The database refuses an insert with `POSTED`, and it refuses a `POSTED` entry
going back to `DRAFT` (migration 0001). Once posted, no column of the entry and no line can change, except that a
provisional entry can become committed (migration 0010). A committed entry cannot be deleted.

## Safe to spend

Safe to spend is the cash left after card dues, essential bills and money set aside for goals. Savings accounts
count as cash. It is calculated in
`calculate_safe_to_spend_minor` (`backend/app/finance/safe_to_spend.py`), with inputs from
`dashboard_summary` (`backend/app/finance/queries.py`):

1. Liquid cash: the balances of active accounts with subtype `BANK_SAVINGS`, `BANK_CURRENT`, `CASH` or `WALLET`.
2. Minus the unpaid balance on credit cards. The absolute value is used.
3. Minus the mandatory bills due in the next 30 days (`OBLIGATION_DAYS`). These are active, mandatory recurring
   rules whose next date falls in that window.
4. Minus the amounts locked for active goals.

The result is never below zero. `daily_safe_burn_minor` divides it by the days left in the month, counting
today, with a minimum of one. If the net figure is negative, the app shows a liquidity deficit and the amount.

## How the assistant answers

The assistant is local only. Each question runs one tool loop, and the model never writes to the ledger.

1. The request is refused with `AI_BUSY` (429) if another one is running. Only one runs at a time.
2. The app checks that the Ollama address is loopback, and that the model is not a cloud model.
3. The model may call read-only lookups: monthly summary, transactions, spending by category or merchant,
   accounts, bills, budgets, goals, tax and merchant search (`backend/app/mcp/server.py`). It may do up to 3 rounds
   and up to 8 calls per round (`backend/app/ai/tool_agent.py`). Each result is cut to 12,000 characters.
4. The answer is checked against the tool results. Each rupee figure must appear in a result. If the check
   fails after a retry, the answer is replaced with a short note that the figures could not be confirmed
   (`backend/app/ai/figure_guard.py`, `backend/app/ai/tool_agent.py`).
5. The answer and the tools used are shown on the page. The request writes one `ai_requests` row with the
   purpose, status, latency and a hash of the question's length and the tools used. The text is not stored.

The monthly summary does not use tools. It works from a snapshot of figures FinSight has already computed
(`backend/app/ai/assistant.py`), and its result is saved in `ai_insights`.

Time is limited by `FINSIGHT_AI_TIMEOUT_SECONDS` (default 120). A repeated request with the same
`Idempotency-Key` returns the stored answer for 10 minutes, kept in memory only (`backend/app/core/replay_cache.py`).

The answer quality has been measured. See [EVALUATION.md](EVALUATION.md), which also lists known limits.

## Backup and restore design

- **When.** A check runs every 10 minutes, starting a minute after the server starts. A backup is due once the
  local hour has passed `FINSIGHT_BACKUP_HOUR` (default 2) and the newest backup is older than that day's slot
  (`backend/app/backup/schedule.py`). A backup that is more than 48 hours late is reported as late.
- **What.** A consistent copy of the database, the statement files, and the master key when it is set. A
  manifest records the schema version, the number of posted entries and the document counts
  (`backend/app/backup/service.py`, `backend/app/backup/archive.py`).
- **Checks before it is kept.** The copy must pass `PRAGMA integrity_check` and `foreign_key_check`. If either
  fails, or the documents folder is missing, no backup is written. A single statement file that is missing or cannot
  be opened does not stop the backup: it is saved, and the Privacy page warns about it (`backend/app/backup/documents.py`).
- **Encryption.** The archive is encrypted to the age public key in `FINSIGHT_BACKUP_RECIPIENT`. The private key
  never goes in the app's environment (`backend/app/backup/encryption.py`).
- **Where.** The file is published as `finsight-<stamp>.tar.age` in `FINSIGHT_BACKUP_DIR`. A second copy goes to
  `FINSIGHT_BACKUP_COPY_DIR` when set, and its SHA-256 is compared with the first (`backend/app/backup/folder.py`).
- **How many.** The newest `FINSIGHT_BACKUP_KEEP` (default 14) are kept. Retention keeps the better-quality backups
  first (`backend/app/backup/retention.py`).
- **Record.** Each backup writes a `BACKUP_CREATED` row to `audit_events`.
- **Restore.** A restore verifies the archive first and then moves the content into a new folder in the data
  volume. Docker uses `FINSIGHT_DATA_SET` to choose the folder (`backend/app/backup/restore.py`,
  [DOCKER.md](DOCKER.md#settings-used-only-by-docker)). The steps are in [BACKUPS.md](BACKUPS.md).

## Interface design summary

The full rules are in [web-design-rules.md](web-design-rules.md). In short:

- Dark theme only. `web/src/styles/tokens.css` sets `color-scheme: dark`, and it is the only place raw colours live.
- Sentence case for all labels and tab names.
- Money is shown from integer paise. Parsing and formatting use strings and `BigInt` (`web/src/lib/money.ts`).
- Money always has a sign, and status always has a word or an icon, so colour is never the only cue.
- Blur only on the floating layer, such as the rail, the tab bar, dialogs and menus.
- The access token is kept in memory. Nothing is written to `localStorage` (`web/src/api/client.ts`).

## Accessibility commitments

- Text contrast of at least 4.5 to 1, and 3 to 1 for control edges. `web/src/styles/contrast.test.ts` reads the
  tokens and checks the ratios.
- Sizes in `rem`, with layouts that survive 200 percent text.
- Touch targets of 44 px on touch screens, and nothing smaller than 32 px.
- Icon-only controls have an `aria-label`. Everything works from the keyboard and focus is always visible.
- Nothing auto-dismisses on a timer.
- `prefers-reduced-motion`, `prefers-reduced-transparency`, `prefers-contrast` and `forced-colors` each have a
  CSS answer, described in web-design-rules.md.

### Not tested

- Safari and Firefox. Only Chromium-based browsers were used in the work recorded in this repository.
- A real phone. Phone layouts are checked in a desktop browser only.
- A screen reader. No screen reader was run against the app.
- Docker on Linux and macOS. See [DOCKER.md](DOCKER.md#limits).
