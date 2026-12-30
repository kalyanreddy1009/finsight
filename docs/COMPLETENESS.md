# FinSight completeness audit

This audit checks the FinSight repository, requirement by requirement, against its specifications: the v2.0 architecture spec (`finsight_v2_0_technical_architecture_and_engineering_specification.md`), the web UI v3 and v2 specs (`docs/ui-v3-spec.md`, `docs/ui-v2-spec.md`), and the web design rules (`docs/web-design-rules.md`). It uses `README.md` and `CLAUDE.md` for project status and conventions. Each row cites the implementing code and, where one exists, a test. A row is Done only when the cited line was opened or found by search and does what the row says. Where the evidence is unclear the row is Partial, with the reason in Notes.

Audited commit: `562c37a` (branch `docs/completeness`). Date: 2026-12-23. Rows SPEC-2.2.3, SPEC-3.1.7, SPEC-5.6.2, SPEC-6.2.8, SPEC-7.1.13 and SPEC-10.1.5 were updated on 2026-12-30 for the row picture and similar-name suggestions. Rows SPEC-5.2.1, SPEC-5.2.2, SPEC-9.1.2, SPEC-11.4, SPEC-11.9, SPEC-2.1.5, SPEC-5.11.1 and SPEC-11.12 were updated later, then at `7985ea1` on 2026-12-24. The §10.1, SPEC-13.3.2 and UIV3 §2, §4.5, §7.1 and §9 rows were updated with milestone M6 on 2026-12-26. The §3, §4, §6, §10, §12 and §13 rows for backups and Docker were updated with milestone M7 on 2026-12-26. The rows for the optional cloud review and the phone guide (SPEC-1.3.1, 1.3.2, 3.1.11, 3.1.12, 4.2.1, 5.12.3, 9.1.3, 9.2.2 to 9.2.4, 10.1.13, 10.1.14, 11.13, 11.14, 12.1.4 and 13.3.10) were updated on 2026-12-29.

Status rules: "Out of scope" is used only where `CLAUDE.md` explicitly overrides the spec line, or where the spec or README marks the item as later, optional, or mobile. It is also used where a later design decision replaced a ui-v3-spec value. The quote is in Notes. `docs/ui-v3-spec.md` supersedes `docs/ui-v2-spec.md` and `docs/web-design-rules.md` where they conflict; those rows are marked Out of scope and quote the v3 line.

Audit status: the spec sections SPEC-1 to SPEC-13 and the UI v3 sections are audited. `docs/web-design-rules.md` (RULES) was rewritten from the code on 2026-12-26, so it describes the shipped design and has no rows of its own. `docs/ui-v2-spec.md` (UIV2) is history, replaced by ui-v3-spec.md and web-design-rules.md, and was not audited row by row. The spec's §14 holds only reference links and has no requirements.

## Summary

| Source | Done | Partial | Not done | Out of scope |
|---|---|---|---|---|
| SPEC (architecture spec §1-§13) | 133 | 35 | 0 | 14 |
| UIV3 (ui-v3-spec §2-§9) | 28 | 0 | 0 | 7 |
| UIV2 (ui-v2-spec) | history, not audited | | | |
| RULES (web-design-rules) | rewritten from the code | | | |

Total audited rows: 217 (SPEC 182, UIV3 35). The counts match the row counts in the tables.

## §1 Document purpose and invariants

| ID | Requirement | Status | Evidence | Notes |
|---|---|---|---|---|
| SPEC-1.3.1 | Strict zero-egress mode: a setting that disables all cloud AI calls | Done | backend/app/core/config.py (`cloud_ai_enabled`); backend/app/api/v1/ai_cloud.py (`_require_key`); backend/tests/test_api_ai_cloud.py::test_off_by_default_sends_nothing_on_every_route | With the setting false, every cloud route returns 403 before any work. In Docker there is a second layer: the API container has no route to the internet unless `docker-compose.cloud.yml` is named in `COMPOSE_FILE`. |
| SPEC-1.3.2 | Cloud payloads are bucketed to 500 INR, sensitive categories redacted, per-request consent | Partial | backend/app/ai/cloud_review.py (`build_months`); backend/app/ai/privacy_filter.py:50; backend/tests/test_cloud_review.py::test_only_built_in_names_leave_and_the_rest_is_summed_before_rounding; backend/tests/test_cloud_review.py::test_private_income_is_left_out_beside_public_income | Bucketing, redaction and per-request consent are built and tested. Private income is left out. Partial: only monthly totals are sent, not the full payload set in the spec. |
| SPEC-1.4.1 | Every posted journal entry's signed lines sum to zero | Done | backend/app/database/migrations/0001_initial.sql:340; backend/app/finance/ledger_service.py:549; backend/tests/test_schema.py::test_unbalanced_entry_refuses_to_post | Check runs on DRAFT to POSTED (CLAUDE.md:27). |
| SPEC-1.4.2 | Money is stored and computed as integer minor units; no floats in money paths | Done | backend/app/core/money.py:9; backend/tests/test_money.py::test_to_minor_rejects_float; backend/app/finance/xirr_engine.py:139; backend/tests/test_xirr_engine.py::test_engine_source_has_no_floats | Ledger money is integer. XIRR keeps amounts in paise, solves the rate with Decimal and returns basis points. |
| SPEC-1.4.2b | Fractional mutual fund units stored as integer micro-units | Done | backend/app/database/migrations/0020_investments.sql:6; backend/app/finance/holdings.py:27; backend/tests/test_holdings.py | Units and NAV are integer micro-units (1 unit = 1,000,000). Money stays in paise. |
| SPEC-1.4.3 | Re-uploading the same statement returns 409 and writes nothing | Done | backend/app/ingestion/pipeline.py:470; backend/app/api/v1/statements.py:115; backend/tests/test_pipeline.py::test_duplicate_file_raises_with_existing_id | |
| SPEC-1.4.3b | Replaying an idempotent request does not double-post | Done | backend/app/finance/ledger_service.py:27; backend/app/api/deps.py:77; backend/tests/test_api_ledger.py::test_idempotent_replay_returns_same_transaction_without_double_posting | |
| SPEC-1.4.4 | AI has no write path to ledger tables | Done | backend/app/ai/assistant.py:1; backend/app/mcp/server.py:1; backend/tests/test_api_ai.py::test_prompt_injection_text_cannot_change_the_ledger | Model gets no tools (assistant.py:1-5). MCP reader opens the DB read-only. |

## §2 Feature architecture

| ID | Requirement | Status | Evidence | Notes |
|---|---|---|---|---|
| SPEC-2.1.1 | Per-account AES-256-GCM encrypted PDF password rule | Done | backend/app/ingestion/password_vault.py:17; backend/app/finance/pdf_passwords.py; backend/tests/test_api_statement_pdfs.py::test_remembered_password_is_stored_encrypted | One password per account, saved only when the person ticks "Remember", and never returned by the API. |
| SPEC-2.1.2 | Ingestion unlocks encrypted PDFs automatically before parsing | Done | backend/app/ingestion/pdf_unlock.py; backend/tests/test_api_statement_pdfs.py::test_remembered_password_opens_the_next_locked_upload | Bank PDFs only. The first password is typed at upload. |
| SPEC-2.1.3 | P2P split routes friend shares to a receivable; settlement links an incoming credit | Done | backend/app/finance/ledger_service.py:197; backend/app/finance/ledger_service.py:424; backend/tests/test_ledger_service.py::test_friend_repayment_settles_receivable | Settlement is a user-initiated link (backend/app/api/v1/splits.py:20), not automatic UPI matching. |
| SPEC-2.1.4 | Tax sections tagged automatically (80C/80D/HRA) | Done | backend/app/finance/tax_rules.py; backend/tests/test_tax_rules.py | New expenses only. Clear phrases only; general medical and school charges are not tagged. Refunds recorded as refunds reduce the totals; one that arrives through a statement import is booked as income and does not. |
| SPEC-2.1.5 | One-tap financial-year tax summary export | Done | backend/app/api/v1/tax.py:83 (`tax_summary_export`); backend/app/finance/tax_export.py; web/src/pages/plan/TaxSection.tsx:91 (`TaxDownload`); web/src/api/tax.ts:36; web/src/api/client.ts:226 (`requestFile`); web/src/lib/download.ts:5; web/src/pages/plan/TaxSection.test.tsx (`TaxSection CSV download`) | The Plan tab's Download CSV button fetches the selected year with the in-memory bearer token and saves the file. |
| SPEC-2.1.6 | Safe-to-spend liquidity after card dues, 30-day obligations and goal locks | Done | backend/app/finance/safe_to_spend.py:28; backend/app/finance/queries.py:321; backend/tests/test_safe_to_spend.py::test_surplus_case_returns_disposable_cash_and_daily_burn | |
| SPEC-2.1.7 | CAMS/NSDL CAS parsing, ISIN holdings and cost basis | Partial | backend/app/ingestion/cas/reader.py (`read_cas`); backend/app/ingestion/cas/__init__.py (assumed layout); backend/app/finance/cas_import.py:271 (`apply`); backend/tests/test_cas_reader.py; backend/tests/test_cas_import.py | Detailed CAMS or KFintech CAS with selectable text: scheme, ISIN, folio, cost and cash flows are read. Tried only on made-up files in an assumed layout, never a real one. Summary CAS, NSDL and CDSL statements and scans are refused. A line that cannot be placed with certainty refuses the whole file. Sale and dividend amounts are assumed printed before STT and TDS. |
| SPEC-2.1.8 | Newton-Raphson XIRR over dated cashflows | Done | backend/app/finance/xirr_engine.py:54 (`_newton_raphson`); backend/app/finance/xirr_engine.py:139 (`compute_portfolio_xirr`); backend/tests/test_xirr_engine.py::test_single_year_gain_returns_about_ten_percent | Newton-Raphson with a bisection fallback. Returns basis points, or None when no rate is found. Served per holding and for the portfolio by `GET /wealth/portfolio` (backend/app/finance/portfolio.py:193). |
| SPEC-2.1.9 | Refunds net against the original purchase | Done | backend/app/finance/ledger_service.py:369; backend/tests/test_ledger_service.py::test_merchant_refund_offsets_expense; backend/tests/test_api_dashboard.py::test_refund_reduces_month_expense_and_reversal_restores_it | |
| SPEC-2.1.10 | Transfers and card bill payments paired across a ±3-day window | Done | backend/app/ingestion/transfer_scoring.py:13; backend/app/ingestion/transfer_scoring.py:182; backend/tests/test_transfer_matching.py::test_card_credit_four_days_after_the_bank_debit_is_review_only | Gaps of 4 to 7 days are review-only. |
| SPEC-2.1.11 | Real-time notification capture of provisional spends (Android/iOS) | Out of scope | CLAUDE.md:12-13 | "Dropped from the spec: … the Android notification listener and iOS payment shortcut". |
| SPEC-2.1.12 | Provisional entries merge into the statement row on import | Done | backend/app/ingestion/statement_commit.py:252; backend/app/ingestion/pipeline.py:213; backend/tests/test_statement_commit.py::test_provisional_upgrade_keeps_notes_and_splits | |
| SPEC-2.1.13 | Provisional spend can be entered manually in the web app | Done | backend/app/api/v1/transactions.py:48; web/src/pages/transactions/AddTransactionForm.tsx; web/src/pages/transactions/QuickAddDialog.test.tsx | A switch on the New Transaction form, for expenses only. |
| SPEC-2.1.14 | Subscription price-creep detection above a threshold (default 5%) | Done | backend/app/finance/price_creep.py:47; backend/tests/test_price_creep.py::test_assess_flags_increases_only_above_the_default_five_percent_threshold | |
| SPEC-2.1.15 | Alerts 7 days before a renewal | Done | backend/app/finance/due_dates.py:82 (settling) and :189 (effective date); backend/app/finance/bill_reminders.py:13; backend/app/finance/queries.py:426; web/src/pages/home/UpcomingBills.tsx:105; web/src/pages/HomePage.tsx:39; web/src/pages/plan/BillList.tsx:77; backend/tests/test_bill_reminders.py:156; backend/tests/test_due_dates.py:284; web/src/pages/home/UpcomingBills.test.tsx | In-app reminders on Home; no phone or desktop notifications. |
| SPEC-2.2.1 | Statement-first onboarding: a statement creates the institution, account and opening balance | Done | backend/app/ingestion/statement_accounts.py; backend/tests/test_api_statement_pdfs.py::test_committed_statement_of_a_new_account_sets_its_closing_balance | Bank PDFs of the four known banks. Recurring bills are suggested from the committed history (SPEC-2.1.5). |
| SPEC-2.2.2 | Rows with confidence ≥0.95 and no balance gap are auto-approved | Done | backend/app/ingestion/pipeline.py:30; backend/app/ingestion/pipeline.py:266; backend/tests/test_pipeline.py::test_happy_path_counts_and_staging | |
| SPEC-2.2.3 | Balance-diff helper shows the cropped PDF row beside the parsed fields | Done | backend/app/api/v1/statements.py:338 (`picture_of_statement_row`); backend/app/ingestion/pdf_picture.py:33 (`draw_row`); backend/tests/test_row_picture.py::test_picture_shows_the_printed_row_of_the_wrong_balance | Text bank PDFs only: a scan that does not add up is refused at upload. A locked PDF needs its saved password. The picture is drawn on request and never stored. Not checked with real bank statements. |

## §3 Technology stack and resources

| ID | Requirement | Status | Evidence | Notes |
|---|---|---|---|---|
| SPEC-3.1.1 | Python 3.12 backend with FastAPI and Pydantic v2 | Done | backend/.python-version:1; backend/pyproject.toml:5; backend/app/main.py | |
| SPEC-3.1.2 | SQLCipher-encrypted SQLite database | Partial | backend/app/database/session.py:25; backend/pyproject.toml | `FINSIGHT_DB_DRIVER=sqlcipher` exists, but `sqlcipher3` is not a dependency (README.md, Limits). Default is plain SQLite. |
| SPEC-3.1.3 | SQLite in WAL mode with strict synchronous settings | Done | backend/app/database/session.py:14; backend/tests/test_schema.py::test_connection_pragmas_are_applied | `synchronous = FULL` (CLAUDE.md:31). |
| SPEC-3.1.4 | SQLAlchemy 2.0 and Alembic migrations | Out of scope | CLAUDE.md:25-26 | "Raw sqlite3 DB-API with versioned SQL migrations … no SQLAlchemy or Alembic." |
| SPEC-3.1.5 | PyMuPDF text and table extraction | Done | backend/app/ingestion/pdf_text.py:67 (positioned words); backend/app/ingestion/parsers/row_reader.py:290 (table rows); backend/tests/test_pdf_text.py | Columns are read by position from the printed header, not with PyMuPDF's own table finder. |
| SPEC-3.1.6 | RapidOCR fallback for scanned pages | Done | backend/app/ingestion/pdf_scan.py; backend/app/ingestion/parsers/scanned.py; backend/tests/test_scanned_statements.py | Tried on made-up scans only. At most 10 pages; every row waits for review. |
| SPEC-3.1.7 | all-MiniLM-L6-v2 ONNX categorizer | Partial | backend/app/ingestion/embedding_model.py:67 (`EmbeddingModel`); backend/app/ingestion/merchant_suggester.py:80 (`suggest`); backend/app/ingestion/rule_categorizer.py:189 | Optional and off by default. The app never downloads the model; the two files are checked by SHA-256 at first use. Suggests only the category of a similar shop, for rows no rule matched, and never sets a merchant. Tested with stand-in files; the real model is tested only when FINSIGHT_TEST_EMBEDDING_MODEL_DIR is set, and in a small check of 71 made-up names. |
| SPEC-3.1.8 | Local Ollama assistant | Done | backend/app/ai/ollama_provider.py:64; backend/app/api/v1/ai.py (`chat`, `insight`) | |
| SPEC-3.1.9 | Local model is Llama-3.2-3B-Instruct Q4_K_M | Partial | backend/app/core/config.py:19 | Default model is `qwen3.5:2b` (README.md, Settings). Spec names a different model. |
| SPEC-3.1.10 | Ollama unloads after a 2-minute keep-alive | Done | backend/app/ai/ollama_provider.py:14; backend/app/ai/ollama_provider.py:101 | `KEEP_ALIVE = "2m"` is sent with each request. |
| SPEC-3.1.11 | Optional Gemini or OpenAI cloud providers | Partial | backend/app/ai/cloud_providers.py (`PROVIDERS`, `CloudProvider`); backend/tests/test_cloud_providers.py::test_sends_the_exact_bytes_to_the_fixed_host | Both providers are built, each to a fixed host. Never tried with a real key or a real provider: the tests use pretend replies. Chat does not use them. |
| SPEC-3.1.12 | Tailscale mesh and Caddy HTTPS | Partial | web/Caddyfile; docker-compose.yml | Caddy serves the web build inside Docker over plain HTTP (`auto_https off`) on 127.0.0.1 by default. No HTTPS and no Tailscale mesh in the code. The Tailscale steps in docs/DOCKER.md have not been tried. |
| SPEC-3.1.13 | Docker Compose, `age` and `rclone` backup stack | Partial | docker-compose.yml; backend/Dockerfile; backend/app/backup/encryption.py; backend/app/backup/service.py (`_second_copy`) | Docker Compose and age (through pyrage) are built. `rclone` is not used: a second local folder (`FINSIGHT_BACKUP_COPY_DIR`) takes its place, so nothing is sent off the PC. |
| SPEC-3.1.14 | Native mobile stack (React Native, Expo, Victory Native, FlashList) | Out of scope | CLAUDE.md:6-9 | "There is no native iOS/Android app." |
| SPEC-3.2.1 | Container CPU and RAM caps (`.wslconfig`, cgroups) | Partial | docker-compose.yml (`mem_limit`, `cpus` per service) | Per-container caps are set through cgroups (API 2 GB and 2 CPUs, web 128 MB, bridge 64 MB). No `.wslconfig` file, so Docker Desktop's VM is not capped by the project. |

## §4 Architecture and network

| ID | Requirement | Status | Evidence | Notes |
|---|---|---|---|---|
| SPEC-4.1.1 | `/api/v1` gateway with JWT auth, idempotency keys and device checks | Done | backend/app/api/v1/router.py:21; backend/app/api/deps.py:77; backend/tests/test_api_auth.py::test_missing_or_malformed_bearer_is_401 | |
| SPEC-4.1.2 | Rate limiting on endpoints | Done | backend/app/api/deps.py (`enforce_rate_limit`); backend/app/api/v1/router.py; backend/tests/test_rate_limit.py | Per client address, on every `/api/v1` route except health: 600 reads, 120 writes and 20 AI requests a minute by default. Failed logins and setup attempts have their own throttle. |
| SPEC-4.1.3 | Air-gapped PDF worker process | Partial | backend/app/ingestion/pdf_worker.py; backend/app/ingestion/pdf_reader.py; backend/tests/test_pdf_reader.py | Bank PDFs are read in a separate process with time, memory and processor limits and no access to the server's secrets through its input or environment. It is not air-gapped: it runs as the same user and nothing blocks its network or file access. |
| SPEC-4.2.1 | Only the API port binds to the private Tailscale IP | Partial | docker-compose.yml (`ports`, `FINSIGHT_BIND`) | The API publishes no port. The web container's port 8080 is published on `FINSIGHT_BIND`, which defaults to 127.0.0.1. No Tailscale address is used. |
| SPEC-4.2.2 | Ollama address restricted to loopback | Done | backend/app/ai/ollama_provider.py:41; backend/tests/test_api_ai.py::test_non_loopback_url_is_refused_with_zero_requests | |
| SPEC-4.2.3 | Offline replica, outbox and Wake-on-LAN | Out of scope | CLAUDE.md:16-19 | "The offline command outbox and changelog sync … are deferred until offline use is asked for." |

## §5 Backend modules

| ID | Requirement | Status | Evidence | Notes |
|---|---|---|---|---|
| SPEC-5.1.1 | Argon2id password hashing | Done | backend/app/core/security.py:14; backend/app/core/security.py:28; backend/tests/test_api_auth.py::test_password_is_stored_as_argon2id_only | |
| SPEC-5.1.2 | Ed25519 or ECDSA device key registration | Out of scope | CLAUDE.md:12-13 | "Dropped from the spec: … hardware keystore / biometric key storage". Owner decision, 2026-12-25: no device keys. Sign-in uses the password and per-device refresh tokens. |
| SPEC-5.1.3 | Short-lived access tokens | Done | backend/app/core/security.py:17; backend/app/core/security.py:56 | 15 minutes. |
| SPEC-5.1.4 | Refresh-token rotation with reuse detection | Done | backend/app/core/security.py:18; backend/tests/test_api_auth.py::test_reusing_a_rotated_refresh_token_revokes_the_device | The token replaced last still works for 10 seconds and returns the same replacement, so a quick second reload stays signed in. |
| SPEC-5.1.5 | Instant remote revocation of a device | Done | backend/app/api/v1/auth.py:178; backend/app/api/auth_service.py:89; backend/tests/test_api_auth.py::test_device_list_and_revoke_other_device | |
| SPEC-5.2.1 | Account CRUD for bank, card, cash, loan, investment and clearing accounts | Done | backend/app/api/v1/accounts.py (`create_account` and the PATCH route); backend/tests/test_api_accounts.py::test_closing_at_zero_balance_then_reopening; web/src/pages/accounts/useAccountActions.ts; web/src/pages/accounts/AccountsPage.test.tsx ("edit, close and reopen") | Accounts are closed at zero balance, not deleted, because the ledger is append-only. On the web, each account row has a menu to edit, close or reopen it. |
| SPEC-5.2.2 | Billing day, due day and credit limit per card | Done | backend/app/api/v1/schemas.py:75; backend/app/api/v1/accounts.py:58; backend/tests/test_api_accounts.py::test_list_includes_due_day | |
| SPEC-5.3.1 | Statement files stored encrypted with AES-256-GCM | Partial | backend/app/ingestion/document_store.py:56; backend/tests/test_document_store.py::test_saved_file_on_disk_does_not_contain_plaintext | One master key for all files, not a unique key per file (see SPEC-7.1.4). |
| SPEC-5.3.2 | Parser provenance stored on each statement | Done | backend/app/ingestion/pipeline.py:368; backend/app/database/migrations/0001_initial.sql:96 | Parser name, version and fingerprint are stored. |
| SPEC-5.4.1 | Layout fingerprint halts import on drift | Done | backend/app/ingestion/drift_guard.py:43; backend/app/ingestion/parsers/statement.py:111; backend/tests/test_pipeline.py::test_layout_drift_halts_and_writes_nothing; backend/tests/test_parsers_regression.py::test_swapped_amount_columns_are_read_by_their_headers | CSV headers, and page 1 headers with column positions for PDFs. |
| SPEC-5.4.2 | Institution parsers for SBI, HDFC, ICICI, Axis and CAS | Partial | backend/app/ingestion/parsers/__init__.py:10; backend/tests/test_parsers_regression.py::test_every_row_comes_back_exactly; backend/app/ingestion/cas/reader.py | SBI, HDFC, ICICI and Axis are built from the made-up layouts in docs/STATEMENT_LAYOUTS.md and have not met a real statement. A detailed CAMS or KFintech CAS reader exists (SPEC-2.1.7), also untested on a real file. No NSDL or CDSL parser. |
| SPEC-5.5.1 | Regex extraction of UPI VPA, UTR, IMPS and NEFT references | Done | backend/app/ingestion/normalizer.py:79; backend/tests/test_normalizer.py::test_upi_pattern_one_extracts_utr_vpa_and_clean_merchant; backend/tests/test_normalizer.py::test_imps_narration_is_classified_with_utr_and_no_vpa | |
| SPEC-5.6.1 | Exact VPA and regex-alias categorization | Done | backend/app/ingestion/rule_categorizer.py:148; backend/tests/test_merchant_matching.py::test_user_alias_beats_user_regex_rule_and_library | |
| SPEC-5.6.2 | ONNX embedding categorizer | Partial | see SPEC-3.1.7 | Same limits as SPEC-3.1.7. Built as a suggestion that a person confirms. |
| SPEC-5.6.3 | Learns merchant rules from user corrections | Done | backend/app/finance/category_learning.py; backend/tests/test_category_learning.py | A shop without a category learns from the first correction; one with a category switches after two corrections agree. Counts corrections on saved expenses and on the statement review screen. Expenses with a known merchant only. |
| SPEC-5.7.1 | Atomic balanced journal entries for every money movement | Done | backend/app/finance/ledger_service.py:134; backend/app/finance/ledger_service.py:616 | |
| SPEC-5.8.1 | Budget utilisation per month and category | Done | backend/app/finance/plan_queries.py:204; backend/app/api/v1/budgets.py:29; backend/tests/test_api_plan.py::test_budget_spent_nets_expense_refund_and_reversal | |
| SPEC-5.8.2 | Discretionary versus mandatory spend ratio | Done | backend/app/finance/insights.py:361 (spending_split); backend/app/api/v1/insights.py:22 (summary split); backend/app/api/v1/categories.py:31 (essential mark); web/src/pages/home/SpendingSplit.tsx; backend/tests/test_api_insights.py::test_split_adds_up_to_expense_with_all_three_kinds; web/src/pages/home/SpendingSplit.test.tsx::shows the split under the category list when essential or optional has spending | Essential and optional spend this month, with Uncategorized shown apart. Essential marks change on Plan. Refunds can make a part negative. |
| SPEC-5.8.3 | Threshold breach alerts for budgets | Done | backend/app/finance/insights.py:230 (category level); backend/app/finance/insights.py:223 (over limit); backend/app/finance/insights.py:248 (monthly total, fixed 90%); web/src/pages/plan/BudgetDialog.tsx:182 (Alert at); backend/tests/test_api_insights.py::test_each_category_uses_its_own_alert_level; web/src/pages/plan/BudgetSection.test.tsx::saves the alert level picked for a category | Home alerts use each category's own level (50 to 100%, default 80), set in the budget dialog. The monthly total keeps 90%. |
| SPEC-5.9.1 | Automatic periodicity detection of recurring charges | Done | backend/app/finance/recurring_detector.py:75; backend/app/finance/recurring_detector.py:87; backend/app/api/v1/recurring.py:79; web/src/pages/plan/BillSuggestions.tsx; backend/tests/test_recurring_detector.py::test_detects_monthly_charges | Weekly, monthly, quarterly and yearly charges are suggested on the Plan tab and added only through the bill form. Two-monthly and half-yearly bills, and several subscriptions at one merchant, are not detected. |
| SPEC-5.10.1 | Net-worth history | Done | backend/app/api/v1/net_worth.py:21; web/src/api/netWorth.ts:7; web/src/pages/accounts/AccountsOverview.tsx:35; web/src/pages/accounts/NetWorthSection.tsx:20; web/src/pages/accounts/NetWorthChart.tsx:40; web/src/pages/accounts/AccountsPage.test.tsx:320 | |
| SPEC-5.11.1 | Fiscal-year tax report by section | Done | backend/app/api/v1/tax.py (`tax_summary_itemised`, `tax_summary_export`); backend/app/finance/tax_export.py | Itemised by section, as JSON and CSV. |
| SPEC-5.12.1 | AI gateway intent routing | Partial | backend/app/api/v1/ai.py (`chat`, `insight`) | Two fixed routes, `/ai/chat` and `/ai/insight`. No intent router. |
| SPEC-5.12.2 | Pydantic validation of model output | Done | backend/app/api/v1/ai.py (`insight`); backend/tests/test_api_ai.py::test_insight_invalid_reply_is_rejected_and_not_stored | |
| SPEC-5.12.3 | Consent verification before cloud calls | Done | backend/app/api/v1/ai_cloud.py (`_verify`, `_grant`, `analyze`); backend/app/ai/cloud_review.py (`verify_consent`, `grant_consent`); backend/tests/test_api_ai_cloud.py::test_a_tampered_token_or_hash_is_refused_and_audited; backend/tests/test_api_ai_cloud.py::test_a_token_works_once | The token is signed and bound to the hash, provider, model and device, and lasts 10 minutes. The approval is recorded in `audit_events` before anything is sent. |
| SPEC-5.13.1 | CQRS sync engine | Out of scope | CLAUDE.md:16-19 | Sync endpoints deferred. |

## §6 Database and ledger

| ID | Requirement | Status | Evidence | Notes |
|---|---|---|---|---|
| SPEC-6.1.1 | Bank expense posts expense debit and bank credit | Done | backend/app/finance/ledger_service.py:197; backend/tests/test_ledger_service.py::test_standard_bank_expense | |
| SPEC-6.1.2 | Credit card purchase posts a liability credit | Done | backend/tests/test_ledger_service.py::test_credit_card_purchase | |
| SPEC-6.1.3 | Card bill payment leaves expense unchanged | Done | backend/tests/test_ledger_service.py::test_card_bill_payment_leaves_expense_unchanged; backend/tests/test_api_dashboard.py::test_card_payment_and_transfer_do_not_move_month_totals | |
| SPEC-6.1.4 | Own-account transfer leaves net income and expense unchanged | Done | backend/app/finance/ledger_service.py:315; backend/tests/test_ledger_service.py::test_own_account_transfer | |
| SPEC-6.1.5 | Group split records user share and a pending receivable | Done | backend/app/finance/ledger_service.py:197; backend/tests/test_ledger_service.py::test_group_split_three_ways | |
| SPEC-6.2.1 | Per-insert zero-sum trigger on journal lines | Out of scope | CLAUDE.md:27-28 | "The spec's per-insert zero-sum trigger is not used (it rejects 3-line entries)." Replaced by the POSTED-time check (SPEC-1.4.1). |
| SPEC-6.2.2 | Committed journal entries cannot be deleted | Done | backend/app/database/migrations/0001_initial.sql:420; backend/tests/test_schema.py::test_posted_committed_entry_cannot_be_deleted | |
| SPEC-6.2.3 | Lines of a posted entry cannot be updated or deleted | Done | backend/app/database/migrations/0001_initial.sql:399; backend/tests/test_schema.py::test_line_of_posted_entry_cannot_be_updated | |
| SPEC-6.2.4 | Devices table with revocation flag | Done | backend/app/database/migrations/0001_initial.sql:4; backend/app/api/auth_service.py:89 | |
| SPEC-6.2.5 | Audit events for auth and statement actions | Partial | backend/app/api/auth_service.py:49; backend/app/ingestion/pipeline.py:444; backend/app/api/auth_service.py:97; backend/app/backup/service.py (`_record`) | Written for logins, device revocation, statements and each backup (`BACKUP_CREATED`). Not for password vault events (not built). |
| SPEC-6.2.6 | Accounts table with subtypes, balances and card fields | Done | backend/app/database/migrations/0001_initial.sql:32; backend/app/finance/queries.py:77 | |
| SPEC-6.2.7 | Balance snapshots per account and date | Done | backend/app/ingestion/statement_commit.py:311; backend/tests/test_statement_commit.py::test_snapshot_written_when_everything_posts | |
| SPEC-6.2.8 | Merchants table with embedding blob | Partial | backend/app/database/migrations/0001_initial.sql:87; backend/app/database/migrations/0005_merchant_aliases.sql:6; backend/app/ingestion/embedding_model.py:28 (`CACHE_LIMIT`) | Alias table is used. Vectors are kept in memory only (up to 5,000). `embedding_blob` is never written. |
| SPEC-6.2.9 | Statements table with hashes and reconciliation fields | Done | backend/app/database/migrations/0001_initial.sql:96; backend/app/ingestion/pipeline.py:368 | |
| SPEC-6.2.10 | Import errors recorded per row | Done | backend/app/ingestion/pipeline.py:424; backend/tests/test_pipeline.py::test_balance_mismatch_creates_import_error_and_forces_review | |
| SPEC-6.2.11 | Transactions with dedup and external-reference indexes | Done | backend/app/database/migrations/0001_initial.sql:195; backend/app/database/migrations/0001_initial.sql:198 | Indexes on account-date, external reference and dedup fingerprint. |
| SPEC-6.2.12 | Reimbursable splits table | Done | backend/app/database/migrations/0001_initial.sql:200; backend/app/finance/ledger_service.py (`_insert_splits`, `_write_splits`) | |
| SPEC-6.2.13 | Budgets and budget categories | Done | backend/app/database/migrations/0001_initial.sql:215; backend/app/finance/plan_queries.py:204 | |
| SPEC-6.2.14 | Recurring rules | Done | backend/app/database/migrations/0001_initial.sql:232; backend/app/finance/plan_queries.py:314 | |
| SPEC-6.2.15 | Investment holdings table | Done | backend/app/database/migrations/0001_initial.sql:249; backend/app/database/migrations/0020_investments.sql:14; backend/app/finance/holdings.py:198 (`create_holding`); backend/tests/test_holdings.py | Holdings are unique per account, ISIN and folio, and carry a version. Cash flows are in `holding_cashflows` (0020). Holdings change the ledger only through the explicit balance match (backend/app/finance/portfolio.py:321). |
| SPEC-6.2.16 | Financial goals | Done | backend/app/database/migrations/0001_initial.sql:266; backend/app/finance/plan_queries.py:256; backend/app/api/v1/goals.py:36 | |
| SPEC-6.2.17 | Monthly category rollups | Done | backend/app/database/migrations/0015_category_rollups.sql:44 (trigger), :19 (backfill); backend/app/finance/category_rollups.py:66 (mismatches), :71 (monthly_totals); backend/app/api/v1/insights.py:24; backend/app/finance/ledger_service.py:638; backend/tests/test_category_rollups.py::test_backfill_from_migration_0014_matches_a_fresh_calculation | reimbursement_credit_minor is always 0 by design: money owed by others is booked to a separate account. |
| SPEC-6.2.18 | AI request and insight audit rows | Done | backend/app/ai/assistant.py:217; backend/app/ai/assistant.py:239; backend/tests/test_api_ai.py::test_chat_writes_one_audit_row_without_question_or_answer | |
| SPEC-6.2.19 | Monotonic server changelog for sync | Out of scope | CLAUDE.md:16-19 | Sync is deferred. |

## §7 Statement ingestion

| ID | Requirement | Status | Evidence | Notes |
|---|---|---|---|---|
| SPEC-7.1.1 | Reject files over 25 MB or without a PDF or UTF-8 signature | Done | backend/app/ingestion/pipeline.py:29; backend/app/ingestion/pipeline.py:101; backend/tests/test_pipeline.py::test_file_rejections | |
| SPEC-7.1.2 | SHA-256 duplicate check returns 409 DUPLICATE_STATEMENT | Done | backend/app/ingestion/pipeline.py:470; backend/app/api/v1/statements.py:115; backend/tests/test_api_statements.py | |
| SPEC-7.1.3 | Password vault unlocks PDFs before parsing | Done | see SPEC-2.1.2; the original locked file is what is stored: backend/tests/test_api_statement_pdfs.py::test_stored_document_is_the_original_locked_bytes | |
| SPEC-7.1.4 | Stored document encrypted with a unique AES-256-GCM key per file | Partial | backend/app/ingestion/document_store.py:56; backend/tests/test_document_store.py::test_each_save_uses_a_fresh_nonce | Per-file nonce, but one shared master key, not a unique key per file. |
| SPEC-7.1.5 | Layout fingerprint of page 1 headers and column spans | Done | backend/app/ingestion/drift_guard.py:28; backend/app/ingestion/parsers/statement.py:111; backend/tests/test_parsers_regression.py::test_fingerprint_does_not_depend_on_the_rows | |
| SPEC-7.1.6 | PyMuPDF text extraction, with RapidOCR for scanned pages | Done | backend/app/ingestion/pdf_text.py; backend/app/ingestion/pdf_scan.py; backend/tests/test_pdf_text.py; backend/tests/test_pdf_scan.py | A page that is a picture is answered with PDF_SCANNED inside the reader, which then runs the recognition (SPEC-3.1.6). |
| SPEC-7.1.7 | Institution-specific parser routing | Done | backend/app/ingestion/parsers/pdf_table.py:21; backend/app/api/v1/statements.py:42; backend/tests/test_api_statement_pdfs.py | The bank is recognised only from text above the table. |
| SPEC-7.1.8 | Continuation lines stitched into the parent description | Done | backend/app/ingestion/parsers/row_reader.py:162; backend/tests/test_parsers_regression.py::test_every_row_comes_back_exactly | Also across a page break. A word broken in the middle comes back with a space in it. |
| SPEC-7.1.9 | UPI, IMPS and NEFT regex normalization | Done | backend/app/ingestion/normalizer.py:79; backend/tests/test_normalizer.py::test_neft_narration_strips_corporate_noise_from_merchant | |
| SPEC-7.1.10 | Row-by-row running balance check; mismatch recorded at the exact row | Done | backend/app/ingestion/normalizer.py:70; backend/tests/test_normalizer.py::test_single_mismatch_is_flagged_only_at_its_row_after_reanchoring | |
| SPEC-7.1.11 | Dedup by UTR and fingerprint; provisional rows upgraded in place | Done | backend/app/ingestion/pipeline.py:178; backend/app/ingestion/statement_commit.py:252 | |
| SPEC-7.1.12 | Exact VPA and alias match before fuzzy matching | Done | backend/app/ingestion/rule_categorizer.py:148 | |
| SPEC-7.1.13 | Embedding match at cosine similarity ≥0.82 | Partial | backend/app/ingestion/merchant_suggester.py:20 (`MIN_SIMILARITY`); backend/app/ingestion/merchant_suggester.py:80 (`suggest`); backend/tests/test_merchant_suggester.py::test_match_suggests_at_exactly_the_minimum_similarity | Built at 0.82, off unless the model folder is set. Only the category of the most similar shop is suggested, for review. |
| SPEC-7.1.14 | Transfer, card settlement and refund pairing within ±3 days | Done | backend/app/ingestion/transfer_scoring.py:13; backend/tests/test_transfer_matching.py::test_bank_debit_then_card_credit_books_one_card_settlement | |
| SPEC-7.1.15 | Confidence-tiered routing to review | Done | backend/app/ingestion/pipeline.py:266; backend/tests/test_statement_commit.py::test_commit_refused_while_rows_pending | |
| SPEC-7.1.16 | Commit runs in one BEGIN IMMEDIATE transaction | Done | backend/app/ingestion/statement_commit.py:47; backend/app/database/session.py:84; backend/tests/test_statement_commit.py::test_failure_midway_rolls_everything_back | |
| SPEC-7.1.17 | Rollups and changelog published at commit | Partial | backend/app/ingestion/statement_commit.py:311; backend/app/database/migrations/0015_category_rollups.sql:44 | Balance snapshots and category rollups are written at commit. The sync changelog is not built. |

## §8 Financial engines

| ID | Requirement | Status | Evidence | Notes |
|---|---|---|---|---|
| SPEC-8.1.1 | Reject a split whose reimbursable sum is at or above the total | Partial | backend/app/finance/ledger_service.py (`_check_splits`) | The check uses `>`, so an equal split is accepted (test_ledger_service.py::test_split_equal_to_total_has_no_expense_line). Spec §8.1 says `>=`. Owner decision: equal splits stay allowed, so nothing is left to do. |
| SPEC-8.2.1 | Safe-to-spend formula: cash minus card, obligations and goal locks, floored at zero | Done | backend/app/finance/safe_to_spend.py:28; backend/app/finance/safe_to_spend.py:50 | |
| SPEC-8.2.2 | Daily safe burn over the remaining days of the month | Done | backend/app/finance/safe_to_spend.py:56; backend/tests/test_safe_to_spend.py::test_days_remaining_below_one_is_clamped_to_one | |
| SPEC-8.2.3 | Portfolio XIRR from dated cashflows | Done | backend/app/finance/portfolio.py:193 (`_portfolio_return`); backend/app/finance/xirr_engine.py:139; backend/tests/test_portfolio.py | Computed over the holdings whose history explains them. Returns None with a reason, not 0.0 as the spec's sketch does. |

## §9 AI architecture

| ID | Requirement | Status | Evidence | Notes |
|---|---|---|---|---|
| SPEC-9.1.1 | Known merchants and balances use deterministic code, not AI | Done | backend/app/ingestion/rule_categorizer.py:148; backend/app/finance/safe_to_spend.py:28 | |
| SPEC-9.1.2 | Offline natural-language Q&A translates questions into read-only SQL templates | Done | backend/app/ai/tool_agent.py (`tool_dialogue`); backend/app/api/v1/ai.py (`chat`); backend/tests/test_tool_agent.py | The local model picks from read-only tools with fixed queries; it never writes SQL. Scores and limits: `docs/EVALUATION.md`. |
| SPEC-9.1.3 | Cloud multi-month coaching | Partial | backend/app/ai/cloud_review.py (`build_months`); backend/tests/test_cloud_review.py::test_current_and_two_earlier_months_with_activity_oldest_first | One review over the current month and up to two earlier ones. No coaching conversation, and no chat over the cloud. |
| SPEC-9.2.1 | Insight schema limits: 160-char headline, 5 observations, 4 actions | Done | backend/app/ai/privacy_filter.py:23; backend/tests/test_privacy_gateway.py::test_response_schema_rejects_more_than_five_observations; backend/tests/test_privacy_gateway.py::test_response_schema_rejects_headline_longer_than_160_chars | |
| SPEC-9.2.2 | Cloud payload strips names and raw narrations | Partial | backend/app/ai/privacy_filter.py:50; backend/app/ai/cloud_review.py (`build_months`); backend/tests/test_cloud_review.py::test_a_renamed_category_is_summed_into_other | Account names, merchants, dates, descriptions, balances, goals and bills are never sent. Only built-in category names, `Other` and one private total leave. Private income is left out. Partial: the review sends monthly totals only. |
| SPEC-9.2.3 | Cloud payload hash stored with each request | Done | backend/app/ai/assistant.py (`record_request`, `record_insight`); backend/tests/test_api_ai_cloud.py::test_analyze_sends_the_previewed_bytes_after_recording_consent | Each send adds an `ai_requests` row with the SHA-256 hash of the exact request body and the consent signature. A finished review is saved in `ai_insights`. |
| SPEC-9.2.4 | Cloud provider abstraction | Done | backend/app/ai/cloud_providers.py (`PROVIDERS`, `request_document`, `CloudProvider`); backend/tests/test_cloud_providers.py::test_request_document_asks_for_json_and_no_storage | Gemini and OpenAI sit behind one client. The request bytes are built once and sent unchanged. |

## §10 Client application

| ID | Requirement | Status | Evidence | Notes |
|---|---|---|---|---|
| SPEC-10.1.1 | Five-tab navigation: Home, Transactions, Accounts, Plan, Assistant | Done | web/src/layout/navItems.ts:1 | CLAUDE.md:14-15 keeps the five tabs. |
| SPEC-10.1.2 | Home shows safe-to-spend, daily burn, net worth, trend and review | Done | web/src/pages/home/Runway.tsx:64; web/src/pages/home/UpcomingBills.tsx:57 | |
| SPEC-10.1.3 | Transactions search and filters | Done | backend/app/finance/queries.py:163; backend/app/api/v1/transactions.py:71; backend/tests/test_api_ledger.py::test_filters | Server-side search, not offline. |
| SPEC-10.1.4 | Statement review and approval queue | Done | web/src/pages/accounts/StatementReviewView.tsx; web/src/pages/accounts/UploadStatementDialog.tsx | CSV and bank PDFs, also scanned ones. |
| SPEC-10.1.5 | Visual balance-diff inspector | Done | web/src/pages/accounts/PrintedRow.tsx; web/src/pages/accounts/ReconciliationWarning.tsx | Shows the difference, the page and row number, the row text as read, and a picture of the printed row for text bank PDFs. Not checked with real bank statements. |
| SPEC-10.1.6 | Split-expense tagger | Done | web/src/pages/transactions/SplitSection.tsx; web/src/pages/transactions/splitEdit.ts | Used when adding an expense and when editing a saved one. |
| SPEC-10.1.7 | Receipt or statement link viewer | Partial | backend/app/api/v1/statements.py (`download_statement_document`); backend/app/api/v1/transactions.py (`get_transaction_statement`); web/src/pages/transactions/SourceStatement.tsx; web/src/pages/accounts/DownloadOriginal.tsx; backend/tests/test_statement_document.py | A transaction links to the statement it came from, and the original file can be downloaded. It is not shown inside the app. There are no receipts. |
| SPEC-10.1.8 | Credit utilisation bars with warning and negative thresholds | Done | web/src/pages/accounts/AccountRow.tsx:21; web/src/pages/accounts/accountOptions.ts:94 | 30% and 75%. |
| SPEC-10.1.9 | Billing-cycle grace-period countdown | Done | web/src/pages/accounts/cardDue.ts; web/src/pages/accounts/AccountRow.tsx; web/src/pages/accounts/cardDue.test.ts | "Payment due 2 Jan · in 7 days", from the billing and due days, on open cards with a balance owed. It does not know whether the last bill was already paid. |
| SPEC-10.1.10 | Plan renewal calendar with price-creep badges | Done | backend/app/finance/bill_calendar.py; backend/app/api/v1/recurring.py (`bill_calendar`); web/src/pages/plan/BillCalendar.tsx; web/src/pages/plan/PriceCreepBadge.tsx; backend/tests/test_api_bill_calendar.py; web/src/pages/plan/BillCalendar.test.tsx | Current month to 12 months ahead. Past months are not shown: the calendar lists dues, not payment history. |
| SPEC-10.1.11 | Portfolio allocation and XIRR scorecard | Done | web/src/pages/investments/Allocation.tsx; web/src/pages/investments/PortfolioSummary.tsx; web/src/pages/investments/InvestmentsPage.test.tsx | Allocation by asset class, with total value, gain and yearly return on Accounts > Investments. |
| SPEC-10.1.12 | Goal locks | Done | web/src/pages/plan/GoalRow.tsx:47; backend/app/api/v1/goals.py:36 | |
| SPEC-10.1.13 | Assistant toggles between local and cloud AI | Partial | web/src/pages/assistant/CloudReviewCard.tsx; web/src/pages/AssistantPage.tsx | The cloud card sits beside the local assistant. There is no switch between local and cloud. Chat stays local. |
| SPEC-10.1.14 | Live JSON preview before any cloud transmission | Done | web/src/pages/assistant/CloudReviewDialog.tsx; web/src/pages/assistant/CloudPayload.tsx; web/src/pages/assistant/CloudReview.test.tsx (`shows every figure, the exclusions, the provider note and the exact request`) | The dialog shows the exact request and the figures. Nothing is sent until the owner presses send. |
| SPEC-10.1.15 | Device list and backup status on the privacy screen | Done | web/src/pages/privacy/PrivacyPage.tsx; web/src/pages/privacy/DevicesSection.tsx; web/src/pages/privacy/BackupsSection.tsx; web/src/pages/privacy/backupText.ts; web/src/pages/privacy/PrivacyPage.test.tsx; web/src/pages/privacy/BackupsSection.test.tsx | Devices can be listed and signed out. The backup section shows the newest backup, late or failed runs, the second copy and warnings, and runs a backup on request. |
| SPEC-10.2.1 | Encrypted on-device SQLCipher replica and keystore | Out of scope | CLAUDE.md:12-13 | "Dropped from the spec: … hardware keystore / biometric key storage". |

## §11 REST API

| ID | Requirement | Status | Evidence | Notes |
|---|---|---|---|---|
| SPEC-11.1 | `POST /auth/device-register` issues a device key and refresh token | Partial | backend/app/api/v1/auth.py:86; backend/app/api/v1/auth.py:106 | Replaced by `/auth/setup` and `/auth/login`. Device keys are out of scope (SPEC-5.1.2). |
| SPEC-11.2 | `POST /auth/device-revoke` | Done | backend/app/api/v1/auth.py:178 | |
| SPEC-11.3 | `GET /dashboard/summary` | Done | backend/app/api/v1/dashboard.py:10; backend/tests/test_api_dashboard.py::test_dashboard_numbers_for_a_known_ledger | |
| SPEC-11.4 | `GET/POST /accounts` with Idempotency-Key | Done | backend/app/api/v1/accounts.py:36; backend/tests/test_api_accounts.py::test_replay_with_same_key_returns_the_same_account_once | |
| SPEC-11.5 | `POST /statements/upload` with SHA-256 dedup | Done | backend/app/api/v1/statements.py (`upload_statement`); backend/tests/test_api_statement_pdfs.py | CSV and bank PDFs. Credit card PDFs have no parser yet (`NO_PARSER`). A CAS goes to `/wealth/cas/import` instead (SPEC-2.1.7). |
| SPEC-11.6 | `GET /statements/{id}/review` | Done | backend/app/api/v1/statements.py:160 | |
| SPEC-11.7 | `POST /statements/{id}/commit` with Idempotency-Key | Done | backend/app/api/v1/statements.py:187; backend/tests/test_api_statements.py | |
| SPEC-11.8 | `GET /transactions` cursor-paginated with filters | Done | backend/app/api/v1/transactions.py:71; backend/tests/test_api_ledger.py::test_pagination_walks_every_row_exactly_once_in_order | |
| SPEC-11.9 | `PATCH /transactions/{id}` with If-Match version | Done | backend/app/api/v1/transactions.py (`patch_transaction`); backend/app/finance/ledger_service.py (`replace_splits`); backend/tests/test_api_ledger.py::test_patch_category_and_splits_together | Notes, tax section, category and splits. Corrections are dated with the transaction. Splits that add up to the full amount are allowed (owner decision). The web Edit form adds, corrects and removes people (web/src/pages/transactions/TransactionEditForm.tsx). Splits are edited in place by id: an amount cannot go below what was already repaid, and a person who has repaid cannot be removed. Known limitation: if a category edit was posted in a later month before migration 0009, reversing that expense on its own date leaves category figures off in both months; month totals stay right. |
| SPEC-11.10 | `POST /splits/{id}/settle` with Idempotency-Key | Done | backend/app/api/v1/splits.py:20; backend/tests/test_api_ledger.py::test_settle_split_flow | |
| SPEC-11.11 | `GET /wealth/portfolio` | Partial | backend/app/api/v1/wealth.py:52 (`get_portfolio`); backend/tests/test_api_wealth.py | Returns holdings, asset allocation and XIRR. Net-worth history is served by `GET /net-worth`, not by this route, so the spec's list is not met in one response. |
| SPEC-11.12 | `GET /tax/summary/{fy}` | Done | backend/app/api/v1/tax.py (`tax_summary_itemised`) | `/tax/summary?fy=` still returns totals only. |
| SPEC-11.13 | `POST /ai/preview-payload` | Done | backend/app/api/v1/ai_cloud.py (`preview_payload`); backend/tests/test_api_ai_cloud.py::test_preview_sends_nothing_and_shows_only_safe_figures | The route is `POST /api/v1/ai/cloud/preview-payload`. It sends nothing. |
| SPEC-11.14 | `POST /ai/analyze` with Idempotency-Key | Done | backend/app/api/v1/ai.py (`chat`, `insight`); backend/app/core/replay_cache.py; backend/tests/test_api_ai.py::test_same_chat_key_and_question_replays_the_stored_answer | Split into `/ai/chat` and `/ai/insight`; both require the key. Finished answers are replayed from memory for 10 minutes per device. After that they cannot be read, and they leave memory at the next AI request or restart. The cloud route, `POST /api/v1/ai/cloud/analyze`, also needs the key and a consent token (SPEC-5.12.3). |
| SPEC-11.15 | `POST /sync/push` and `GET /sync/pull` | Out of scope | CLAUDE.md:16-19 | Sync deferred. |

## §12 Security

| ID | Requirement | Status | Evidence | Notes |
|---|---|---|---|---|
| SPEC-12.1.1 | Lost phone: biometric gate and hardware-bound key | Out of scope | CLAUDE.md:12-13 | Native client dropped. |
| SPEC-12.1.2 | Lost device revoked remotely | Done | backend/app/api/v1/auth.py:178 | Same as SPEC-5.1.5. |
| SPEC-12.1.3 | PDFs parsed in an air-gapped, read-only container | Partial | backend/app/ingestion/pdf_worker.py; docker-compose.yml | Separate limited process, see SPEC-4.1.3. The API container has no route to the internet (`internal` network), but the worker still runs inside that container, not in a container of its own. |
| SPEC-12.1.4 | Cloud payloads never carry raw merchant strings; AI reads only rollup views | Partial | backend/app/ai/cloud_review.py (`build_months`); backend/app/mcp/server.py:1 | The cloud review sends monthly totals built in code, never merchant strings. Rollup-only read views for the assistant are not built. The assistant reads through its lookup tools. |
| SPEC-12.1.5 | Nightly `VACUUM INTO`, canary check, `age` encryption and offsite sync | Partial | backend/app/backup/service.py (`snapshot_database`); backend/app/backup/canary.py; backend/app/backup/encryption.py; backend/app/backup/schedule.py | Nightly `VACUUM INTO`, canary check and age encryption are built. Offsite sync is not: the optional second copy is another local folder, which is not offsite unless it is on another disk. |
| SPEC-12.1.6 | Replica pull within 15 seconds after a keystore reset | Out of scope | CLAUDE.md:12-13 | Mobile replica dropped. |
| SPEC-12.2.1 | Hardened `docker-compose.yml` and `.wslconfig` | Partial | docker-compose.yml | `docker-compose.yml` is hardened: read-only file systems, all capabilities dropped, `no-new-privileges`, internal network. No `.wslconfig`. |

## §13 Repository, verification and acceptance

| ID | Requirement | Status | Evidence | Notes |
|---|---|---|---|---|
| SPEC-13.1.1 | `mobile/` client tree | Out of scope | CLAUDE.md:11 | "Build a mobile-first responsive web app in `web/` … not `mobile/`." |
| SPEC-13.1.2 | Backend module layout (parsers/, refund_netting.py, onnx_categorizer.py) | Partial | backend/app/ingestion/csv_parser.py:189 | The parsers folder exists (backend/app/ingestion/parsers/). `refund_netting.py` and `onnx_categorizer.py` do not exist. |
| SPEC-13.1.3 | Hypothesis property tests for ledger invariants | Done | backend/tests/test_ledger_invariants.py:174 | |
| SPEC-13.1.4 | Synthetic PDF corpus regression tests | Done | backend/tests/test_parsers_regression.py; backend/tests/statement_pdfs.py | Four banks, seven sizes up to 150 rows, swapped columns, missing rows, overdrawn balances and password-protected files. |
| SPEC-13.1.5 | Privacy gateway tests | Done | backend/tests/test_privacy_gateway.py | |
| SPEC-13.1.6 | Backup verification script | Done | backend/app/backup/cli.py (`verify`); backend/app/backup/restore.py (`verify_backup`) | Built as `python -m app.backup verify`, not under `infrastructure/`. The difference is the location only. |
| SPEC-13.1.7 | Root `docker-compose.yml` and `.env.example` | Done | docker-compose.yml; .env.example | |
| SPEC-13.2.1 | 10-week delivery schedule | Out of scope | spec §13.2 | A schedule, not a requirement. Its deliverables are audited in §5 to §12. |
| SPEC-13.3.1 | Encrypted PDFs unlock automatically through the account vault | Done | see SPEC-2.1.2; web/src/pages/accounts/SavedPdfPassword.tsx (forget a saved password) | |
| SPEC-13.3.2 | Every statement row checked against the running balance | Partial | backend/tests/test_normalizer.py::test_single_mismatch_is_flagged_only_at_its_row_after_reanchoring; backend/tests/test_pdf_parsers.py::test_ingest_reconciles_with_zero_mismatches | CSV and bank PDFs, also scanned ones. ICICI prints no opening balance, so nothing checks the amount of its oldest row. |
| SPEC-13.3.3 | All journal lines sum to zero across the database | Done | backend/app/finance/ledger_service.py:549; backend/tests/test_ledger_invariants.py::test_random_sequences_keep_ledger_consistent | |
| SPEC-13.3.4 | Card payments and transfers do not change monthly totals | Done | backend/tests/test_api_dashboard.py::test_card_payment_and_transfer_do_not_move_month_totals | |
| SPEC-13.3.5 | Group split routing and repayment settle without changing income | Done | backend/tests/test_ledger_service.py::test_friend_repayment_settles_receivable | |
| SPEC-13.3.6 | Safe-to-spend shown after card liabilities, obligations and goal locks | Done | backend/app/finance/queries.py:321; backend/tests/test_api_plan.py::test_due_mandatory_bill_and_goal_lock_change_dashboard_figures | |
| SPEC-13.3.7 | CAS import updates valuations and XIRR | Partial | backend/app/finance/cas_import.py:271 (`apply`); backend/app/finance/portfolio.py:264 (`portfolio_summary`); backend/tests/test_cas_import.py | Implemented: an import updates units, NAV, cost and cash flows, and the XIRR follows. Verified only on made-up statements. Not run on a real CAMS or KFintech file, and NSDL is not read. |
| SPEC-13.3.8 | Provisional spends merge into statement rows without duplicates | Done | backend/tests/test_statement_commit.py::test_provisional_upgrade_keeps_notes_and_splits | |
| SPEC-13.3.9 | Host RAM below 2.5 GB and Ollama unload within 2 minutes | Partial | backend/app/ai/ollama_provider.py:14 | Keep-alive is set. RAM cap is not configured and was not measured in this audit. |
| SPEC-13.3.10 | No outbound packets to cloud AI without signed consent | Done | backend/app/api/v1/ai_cloud.py (`analyze`); backend/tests/test_api_ai_cloud.py::test_off_by_default_sends_nothing_on_every_route; backend/tests/test_api_ai_cloud.py::test_analyze_sends_the_previewed_bytes_after_recording_consent | Every cloud send needs a consent token that is verified and recorded first. Outside the cloud review, the only outbound call is to loopback Ollama. |
| SPEC-13.3.11 | Nightly encrypted backups with canary restore | Done | backend/app/backup/schedule.py; backend/app/backup/restore.py; backend/app/backup/canary.py; backend/tests/test_backup_schedule.py; backend/tests/test_backup_restore.py | The canary runs on each backup, verify and restore. Offsite copy is SPEC-12.1.5. |

## UI v3 (docs/ui-v3-spec.md)

| ID | Requirement | Status | Evidence | Notes |
|---|---|---|---|---|
| UIV3-2.1 | Accent, on-accent, accent wash, positive and warning token values | Out of scope | web/src/styles/tokens.css; web/src/styles/contrast.test.ts | Replaced on purpose on 2026-12-30: the owner chose the steel look of k8scnvs. The contrast test checks the shipped values. |
| UIV3-2.2 | Negative token #FF8A80 | Out of scope | web/src/styles/tokens.css; web/src/styles/contrast.test.ts | Replaced on purpose: the app moved to a glass look after the spec was written. ui-v3-spec.md: "the token values and radii shipped differently on purpose". contrast.test.ts checks the shipped values. |
| UIV3-2.3 | Page, surface and line tokens with solid surfaces | Out of scope | web/src/styles/tokens.css; web/src/styles/contrast.test.ts | Replaced on purpose: the app moved to a glass look after the spec was written. ui-v3-spec.md: "the token values and radii shipped differently on purpose". contrast.test.ts checks the shipped values. |
| UIV3-2.4 | Text tokens #F2F4F7, #A3ABB8, #808998 | Out of scope | web/src/styles/tokens.css; web/src/styles/contrast.test.ts | Replaced on purpose: the app moved to a glass look after the spec was written. ui-v3-spec.md: "the token values and radii shipped differently on purpose". contrast.test.ts checks the shipped values. |
| UIV3-2.5 | Floating chrome fill rgba(15,18,24,.72) and 20px blur | Out of scope | web/src/styles/tokens.css; web/src/styles/contrast.test.ts | Replaced on purpose: the app moved to a glass look after the spec was written. ui-v3-spec.md: "the token values and radii shipped differently on purpose". contrast.test.ts checks the shipped values. |
| UIV3-2.6 | Category hue tokens | Out of scope | web/src/styles/tokens.css; web/src/styles/contrast.test.ts | Replaced on purpose: the app moved to a glass look after the spec was written. ui-v3-spec.md: "the token values and radii shipped differently on purpose". contrast.test.ts checks the shipped values. |
| UIV3-2.7 | No all-caps labels | Done | web/src/styles/base.css:67 | No `text-transform: uppercase` in web/src/styles. |
| UIV3-2.8 | Money: paise at 0.8em in tertiary text; whole mode drops paise | Done | web/src/components/Money.tsx:20; web/src/styles/base.css:143 | |
| UIV3-2.9 | Panel radius 16px | Out of scope | web/src/styles/tokens.css; web/src/styles/contrast.test.ts | Replaced on purpose: the app moved to a glass look after the spec was written. ui-v3-spec.md: "the token values and radii shipped differently on purpose". contrast.test.ts checks the shipped values. |
| UIV3-2.10 | Reduced motion removes transforms | Done | web/src/styles/base.css:268; web/src/styles/motion.css:64 | |
| UIV3-2.11 | Reduced transparency makes chrome solid | Done | web/src/styles/tokens.css:233 | Lines use .45 white, not `--control-edge`. |
| UIV3-3.1 | 48-64rem 4.5rem icon rail with tooltips | Done | web/src/styles/tokens.css:106; web/src/styles/layout.css:221; web/src/components/ChartTooltip.tsx:60 | |
| UIV3-3.2 | 15rem sidebar at 64rem and wider | Done | web/src/styles/tokens.css:105; web/src/styles/layout.css:390 | |
| UIV3-3.3 | Bottom tab bar below 48rem | Done | web/src/styles/layout.css:85 | |
| UIV3-3.4 | Page header turns frosted after scrolling | Done | web/src/components/PageHeader.tsx:22 | Uses a scroll listener, not an IntersectionObserver sentinel. Same behaviour. |
| UIV3-3.5 | Content column max 70rem | Done | web/src/styles/tokens.css:102 | |
| UIV3-4.1 | Runway headline "₹N a day" with "safe until" line | Done | web/src/pages/home/Runway.tsx:64; web/src/pages/home/Runway.tsx:67 | |
| UIV3-4.2 | Equation caption under the strip | Done | web/src/pages/home/Runway.tsx:25 | |
| UIV3-4.3 | Deficit headline "short this month" | Done | web/src/pages/home/Runway.tsx:55; web/src/pages/home/Runway.test.tsx::shows the per-day figure and the safe-until line | |
| UIV3-4.4 | Day buttons with roving tabindex and accessible names | Done | web/src/pages/home/Runway.tsx:128; web/src/pages/home/Runway.tsx:129 | |
| UIV3-4.5 | Income context line shows "Overspent" when spending exceeds income | Done | web/src/pages/home/ThisMonth.tsx (`incomeContext`); web/src/pages/home/ThisMonth.test.tsx |  |
| UIV3-4.6 | "Coming up" lists up to five bills, due-soon text within 3 days | Done | web/src/pages/home/UpcomingBills.tsx:7; web/src/pages/home/UpcomingBills.tsx:49 | |
| UIV3-4.7 | "Review" row only when pending count is above zero | Done | web/src/pages/home/UpcomingBills.tsx:58 | |
| UIV3-5.1 | Transactions "Add expense" primary action | Done | web/src/pages/transactions/TransactionsPage.tsx | |
| UIV3-5.2 | "Needs review" toggle chip in the toolbar | Done | web/src/pages/transactions/TransactionFilters.tsx | |
| UIV3-5.3 | Row shows caption, needs-review dot and label | Done | web/src/pages/transactions/TransactionRow.tsx:12; web/src/pages/transactions/TransactionRow.tsx:38 | |
| UIV3-6.1 | Bills row "Mark paid" and "More actions" menu | Done | web/src/pages/plan/BillList.tsx:117 (Mark paid; the menu follows it) | |
| UIV3-6.2 | Goal row "₹X of ₹Y" | Done | web/src/pages/plan/GoalRow.tsx:47 | |
| UIV3-6.3 | Tax row shows used against limit | Done | web/src/pages/plan/TaxSection.tsx:102 | |
| UIV3-7.1 | Card utilisation caption "of ₹limit" | Done | web/src/pages/accounts/AccountRow.tsx; web/src/pages/accounts/accountOptions.ts (`utilisationFor`) | Shows "6% of ₹2,00,000 limit". |
| UIV3-8.1 | Status pill "On this device · model" | Done | web/src/pages/assistant/StatusPill.tsx:10 | |
| UIV3-8.2 | Empty conversation offers "Summarise my month" and suggestion chips | Done | web/src/pages/assistant/SummariseMonth.tsx; web/src/pages/assistant/SuggestionChips.tsx:15 | |
| UIV3-9.1 | typecheck, lint, test and build pass | Done | web/package.json | Run on 2026-12-26: all four pass. |
| UIV3-9.2 | Contrast test covers the v3 tokens | Done | web/src/styles/contrast.test.ts | Checks the shipped token values (see UIV3-2.2 to 2.6). |
| UIV3-9.3 | Screens verified at 1440, 1024, 768 and 390 widths | Done | this row | Checked in a browser with made-up data on 2026-12-26: Home, Transactions, Accounts, Plan, Assistant and Privacy at 1440, 1024, 768, 390 and 320px, with no sideways scroll. Not checked: Safari, Firefox, a real phone, a screen reader. |

## Gaps to finish

Backend
- SPEC-2.1.7 / SPEC-5.4.2 / SPEC-13.3.7: check the CAMS or KFintech CAS reader against a real statement; add the NSDL
  and CDSL statements (not read).
- SPEC-11.11: net-worth history is not in the `/wealth/portfolio` response.
- SPEC-5.4.2: check the four bank parsers against real statements.
- SPEC-7.1.17: publish the sync changelog at commit (category rollups are done, SPEC-6.2.17).

AI
- SPEC-1.3.2 / SPEC-9.2.2 / SPEC-10.1.13: the review leaves private income out and sends monthly totals only; chat has no cloud path and there is no local or cloud switch.
- SPEC-3.1.11 / SPEC-9.1.3: the cloud providers have not been tried with a real key or provider; no multi-month coaching.
- SPEC-3.1.7 / SPEC-7.1.13 / SPEC-5.6.2: the similar-name suggestion is built and off by default. It has not been checked with real statements, and the category is the only thing it suggests.
- SPEC-3.1.9: the default model differs from the spec.

Web
- SPEC-10.1.7: receipts.

Security
- SPEC-12.1.3 / SPEC-4.1.3: block the PDF worker's network and file access (container).
- SPEC-12.1.4: rollup-only AI read views are not built.

Ops
- SPEC-3.1.12 / SPEC-4.2.1: Tailscale and HTTPS for Caddy, and the private address for other devices. The phone steps in docs/DOCKER.md have not been tried.
- SPEC-3.2.1 / SPEC-12.2.1: a `.wslconfig` file for the Docker Desktop VM.
- SPEC-12.1.5: an offsite copy of the backups. The second copy is a local folder only.
- SPEC-13.3.9: RAM cap and measured unload time.

## Not audited row by row

- RULES (docs/web-design-rules.md): written from the shipped code.
- UIV2 (docs/ui-v2-spec.md): history.
