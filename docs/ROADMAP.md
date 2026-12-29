# FinSight roadmap to v1.0

v1.0 implements the whole v2.0 specification
(`finsight_v2_0_technical_architecture_and_engineering_specification.md`). Every gap listed in
`docs/COMPLETENESS.md` ("Gaps to finish") belongs to exactly one milestone below. A milestone is done
when every row it owns is marked Done in `docs/COMPLETENESS.md`, with evidence, and the full
verification suite passes.

Decided 2026-12-23:
- Scope is the entire spec, including the large subsystems (bank PDF parsers, ONNX categorizer, OCR,
  CAS holdings, cloud AI with consent, private networking).
- The in-app assistant answers by calling FinSight's read-only tools with the fine-tuned local model
  `finsight-sft:2b`. The prompt, tool definitions and loop have one source of truth
  (`backend/app/ai/tool_agent.py`), shared with the evaluation scripts and pinned by hash tests.
- Equal reimbursable splits stay allowed. This deviates from spec §8.1 (`>=`): paying the whole bill on
  someone else's behalf is a real case. Recorded in `docs/COMPLETENESS.md` (SPEC-8.1.1).
- Device keys (SPEC-5.1.2) are out of scope. Decided 2026-12-25: the project rules drop hardware key
  storage, so sign-in stays with the password and per-device refresh tokens.
- Statement fixtures are synthetic only. No real statements, ledgers or credentials enter the repository
  or any cloud service.

## How work is done

- One branch per task and one git worktree per parallel task. Tests are written first. Every substantial
  change is reviewed before it is merged locally into the integration branch.
- Commit messages use `<type>: <description>` (feat, fix, refactor, docs, test, chore, perf, ci).
- Nothing is pushed or published (GitHub, Docker Hub) without the owner's go-ahead.
- Verification suite: `uv run pytest`, `uv run ruff check .` and `uv run ruff format --check` in
  `backend/`; `npm run typecheck`, `npm run lint`, `npm test` and `npm run build` in `web/`.

## Milestones

| # | Milestone | Owns (COMPLETENESS IDs) | Depends on |
|---|---|---|---|
| M1 | Tool-calling assistant and prompt tuning | SPEC-5.12.1, SPEC-9.1.2, SPEC-3.1.9 | none |
| M2 | Ledger and API completeness | SPEC-1.4.2, SPEC-2.1.4, SPEC-2.1.5, SPEC-2.1.13, SPEC-2.1.15, SPEC-4.1.2, SPEC-5.2.1, SPEC-5.2.2, SPEC-5.3.1, SPEC-5.6.3, SPEC-5.8.2, SPEC-5.9.1, SPEC-5.10.1, SPEC-5.11.1, SPEC-6.2.5, SPEC-6.2.17, SPEC-7.1.4, SPEC-7.1.17, SPEC-11.4, SPEC-11.9, SPEC-11.12, SPEC-11.14 | none |
| M3 | Statement ingestion: PDF, bank parsers, OCR, isolated worker | SPEC-2.1.2, SPEC-2.2.1, SPEC-3.1.5, SPEC-3.1.6, SPEC-4.1.3, SPEC-5.4.2, SPEC-7.1.3, SPEC-7.1.6, SPEC-7.1.7, SPEC-7.1.8, SPEC-12.1.3, SPEC-13.1.4, SPEC-13.3.1 | M2 (per-file keys) |
| M4 | Wealth: CAS import, holdings, portfolio | SPEC-2.1.7, SPEC-6.2.15, SPEC-11.11, SPEC-13.3.7, SPEC-10.1.11 | M3 (PDF pipeline) |
| M5 | AI expansion: ONNX categorizer, cloud provider with consent | SPEC-1.3.1, SPEC-1.3.2, SPEC-3.1.7, SPEC-5.6.2, SPEC-5.12.3, SPEC-6.2.8, SPEC-7.1.13, SPEC-9.1.3, SPEC-9.2.2, SPEC-9.2.3, SPEC-9.2.4, SPEC-10.1.13, SPEC-10.1.14, SPEC-11.13, SPEC-12.1.4 | M1, M2 |
| M6 | Web completeness and design polish | UIV3-2.2 to 2.6, UIV3-2.9, UIV3-4.5, UIV3-7.1, UIV3-9.1 to 9.3, SPEC-10.1.4, SPEC-10.1.5, SPEC-10.1.7, SPEC-10.1.9, SPEC-10.1.10, SPEC-10.1.15; audit rows for docs/web-design-rules.md and docs/ui-v2-spec.md | M2 to M5 for the screens they feed |
| M7 | Operations and security: containers, backups, private network, CI and releases | SPEC-3.1.12, SPEC-3.1.13, SPEC-3.2.1, SPEC-4.2.1, SPEC-12.1.5, SPEC-12.2.1, SPEC-13.1.2, SPEC-13.1.6, SPEC-13.1.7, SPEC-13.3.9, SPEC-13.3.11 | M2, M3 |
| M8 | Release documentation | README landing page, ARCHITECTURE, DESIGN, TUTORIAL, USER_GUIDE, TROUBLESHOOTING, RELEASING, diagrams, screenshots (the app has a dark theme only) | M1 to M7 |

## M1: tool-calling assistant and prompt tuning (in progress)

- M1.1 Eval accepts a prompt file (`--system-prompt-file`). Done: 562c37a.
- M1.2 Move the prompt, tool specs and loop into `backend/app/ai/tool_agent.py`. Switch
  `POST /api/v1/ai/chat` to tool calls with `finsight-sft:2b`, and return `tools_used`. Branch
  `feat/assistant-tools`.
- M1.3 Prompt-tuning loop: find edits on `base/test_quick`, confirm them on `dateshift/test_quick`, and
  adopt one only if it targets an intent below 95%, beats run-to-run noise on the confirmation split,
  regresses no intent and survives sentence ablation. The sealed set is used once, for the final score.
- M1.4 The web chat shows the tools each answer used.

Acceptance: the backend suite passes; the hash tests pin the prompt and specs; the final scores on
`base` and `dateshift` are recorded in `docs/EVALUATION.md`.

## M3: statement ingestion (in progress)

- M3.1 Text PDFs of SBI, HDFC, ICICI and Axis account statements, with a synthetic test corpus.
  Layouts: `docs/STATEMENT_LAYOUTS.md`.
- M3.2 Password-protected PDFs through the password vault (SPEC-2.1.2, SPEC-7.1.3, SPEC-13.3.1). The password
  is typed at upload and saved only on request.
- M3.3 PDF parsing in an isolated worker process (SPEC-4.1.3, SPEC-12.1.3): done, except for the air gap.
  Each PDF is read by its own process, limited to 60 seconds and 512 MB (1 GB of address space on Linux),
  two at a time. A file that comes close to the memory limit is refused, because the PDF library can
  silently leave text out when memory runs out. Still open: a container of its own for the worker (M7), blocking its network and file access,
  and running the PDF tests on Linux.
- M3.4 OCR for scanned pages (SPEC-3.1.6, SPEC-7.1.6): done, tried on made-up scans only. RapidOCR runs in the
  same kind of process, one scan at a time, limited to 10 pages, 280 seconds and 1.5 GB (4 GB of address space on
  Linux, untested). A scan is refused unless every running balance holds and nothing below the table header is
  left unread. Very faint text on a noisy scan can still be missed, so the user confirms the balances.
- M3.5 Statement-first onboarding (SPEC-2.2.1): done. A bank PDF uploaded without an account is matched to one by
  bank and last four digits, or creates it; committing the statement posts the opening balance. An account created
  from a scan stores no number, because a misread digit would later refuse the right statements. When an account
  without a number may be the same one, the upload is refused and the person chooses, so money is never counted twice.
  This includes closed accounts and accounts whose bank name is not recognised. A number that another open account
  of the same bank already has is refused at upload and at commit.
  An uploaded statement can be discarded until it is committed.

## M4: wealth (in progress)

- M4.1 Account edits: type within its family, last four digits and opening balance, with the locks described in
  `docs/USER_GUIDE.md`. Done.
- M4.2 Holdings and cash flows (`investment_holdings`, `holding_cashflows`, migration 0020), the `/wealth` routes and the
  investments screen. Done. Prices are typed in or come from a statement.
- M4.3 Portfolio: totals, allocation, gain where a cost is added, yearly return (XIRR) with the reason when it is not
  shown, and "Use the holdings value" to post one value update. Done.
- M4.4 CAS import of detailed CAMS or KFintech statements with selectable text, with a check step before the import.
  Done, written from an assumed layout. Not confirmed against a real file.

Left: a real CAS to test the reader against (SPEC-5.4.2, SPEC-13.3.7); NSDL and CDSL statements (SPEC-2.1.7); the
net-worth history in the `/wealth/portfolio` response (it is served by `/net-worth`); and the sale and dividend
assumption in the CAS reader, which is unconfirmed (see `docs/USER_GUIDE.md`, Limits).

## M5: AI expansion (in progress)

- M5.1 Optional cloud review with consent: built and off by default. Gemini and OpenAI, a preview of the exact request,
  a ten-minute approval for that request and device, audit rows, and a saved result (SPEC-1.3.1, SPEC-1.3.2, SPEC-5.12.3,
  SPEC-9.2.2 to SPEC-9.2.4, SPEC-10.1.14, SPEC-11.13). Partial: never tried with a real key or provider; chat does not use
  it; private income is left out; no coaching (SPEC-3.1.11, SPEC-9.1.3).
- M5.2 Built, off by default: similar shop names from a local all-MiniLM-L6-v2 copy at 0.82 similarity. It suggests only
  the category, for rows no rule matched, and a person confirms it. The model files are fetched by hand and checked by
  SHA-256 (SPEC-3.1.7, SPEC-5.6.2, SPEC-7.1.13). Partial: not checked with real statements; the real-model test runs only
  when `FINSIGHT_TEST_EMBEDDING_MODEL_DIR` is set.

## M6: web completeness and design polish (done)

- M6.1 Sentence case for every button, title and label.
- M6.2 Transfers name both accounts, rent has its own colour, Home says "Overspent", cards show when payment is
  due, and discarding a statement is confirmed (SPEC-10.1.9, UIV3-4.5, UIV3-7.1).
- M6.3 The original file of a statement can be downloaded, and a transaction links to its statement (SPEC-10.1.7).
  The file is never shown inside the app.
- M6.4 Privacy page: signed-in devices with sign-out, where data lives, and how to copy it by hand until backups
  exist (SPEC-10.1.15). The assistant refuses models with Ollama's cloud names.
- M6.5 `docs/web-design-rules.md` rewritten from the shipped design. The colours that differ from ui-v3-spec.md stay.

Done after 1.0.0: a picture of a text PDF row that does not balance (SPEC-10.1.5, SPEC-2.2.3), with its own reader queue.
It is not checked with real bank statements.

Still open: receipts (SPEC-10.1.7).

## M7: operations and security (in progress)

- M7.1 Encrypted backups (SPEC-12.1.5, SPEC-13.3.11): done. The database is copied with `VACUUM INTO`, the copy is
  checked, and the backup is encrypted with age through pyrage. A backup is published only when every check passes.
  `python -m app.backup` has create, status, verify, restore and keygen. Restore and verify use a private folder and
  never touch the live data. Newest 14 kept; an older backup is deleted only when the new one is at least as complete.
  A second folder replaces the planned rclone sync, so nothing is sent off the PC yet (SPEC-12.1.5 stays partial).
- M7.2 Nightly schedule and status (SPEC-13.3.11): done. The schedule runs inside the API server, one backup at a time,
  with a retry after an hour when a run fails. The status reports the newest backup, whether it is late, the second
  copy and warnings from old-backup checks. Missed backups run after the next start.
- M7.3 Privacy page backup section (SPEC-10.1.15): done. It shows the status, a "Back up now" button and each problem
  in plain words. The messages and their actions are in `docs/BACKUPS.md`.
- M7.4 Docker (SPEC-3.1.13, SPEC-12.2.1, SPEC-13.1.7): done, tested on Windows with Docker Desktop. Root
  `docker-compose.yml` and `.env.example`; the API has no route to the internet; the web container publishes port
  8080 on `127.0.0.1` by default; the assistant bridge is optional. Setup and restore steps are in `docs/DOCKER.md`.
  Resource caps are set per container (SPEC-3.2.1 partial: no `.wslconfig`).

Still open:
- Tailscale HTTPS for phones and other devices (SPEC-3.1.12, SPEC-4.2.1). The steps are in `docs/DOCKER.md` and use
  `tailscale serve`. They have not been tried with FinSight or on a real phone. Caddy itself serves plain HTTP on this PC.
- Done after 1.0.0: CI. The test and lint suites run on every push (`.github/workflows/tests.yml`).
- The release workflow: building and publishing the images (RELEASING in M8).
- The PDF reader in its own container, without network or file access (SPEC-12.1.3, SPEC-4.1.3).
- Running the PDF tests on Linux, where the memory limit is address space.

## M8: release documentation (done)

- M8.1 README landing page: what the app does, screenshots with made-up data, setup, every setting, limits.
- M8.2 `ARCHITECTURE.md`, `DESIGN.md` and `API.md`, checked against the code. The route list matches the running app.
- M8.3 `USER_GUIDE.md`, `TUTORIAL.md` and `TROUBLESHOOTING.md`. The tutorial's sample statement was imported for real.
- M8.4 `RELEASING.md` and `CHANGELOG.md`.

Found while writing, and fixed: the names and transactions of private categories are now hidden from AI; a forgotten password can be reset with
a command; a file without balances no longer says that it matches. Refunds have
a screen, a reversal counts in the month of the mistake, and both version files say 1.0.0.

## 1.0.0 (2026-12-27)

The first release holds M1 to M3, M6 and M8, and the finished parts of M7. Left for later versions: investments (M4,
in progress, see above), the wider AI features (M5), and the items marked still open under M6 and M7.

## M2 to M8

Each milestone gets a task breakdown here (files owned, acceptance commands) before its first task
starts.
