# FinSight troubleshooting

Find the problem by what you see on the screen or in the terminal. Each section gives the likely cause and the fix.
Most problems are fixed by one of three things: start the app again, check `.env`, or check the folder a file
should be in.

Commands are for PowerShell in the FinSight project folder. With Docker, the app runs at http://localhost:8080.

## The page does not open

**Cause:** the containers are not running, or the browser is not using the address the app is published on.

**Fix:**

1. Check the containers:

   ```powershell
   docker compose ps
   ```

   The `api` and `web` containers should show as running. If they are not, start the app:

   ```powershell
   docker compose up -d
   ```

2. Open exactly http://localhost:8080. With the default `FINSIGHT_BIND=127.0.0.1`, only this PC can open the page.
   See [Phone and other devices](DOCKER.md#phone-and-other-devices).
3. If the page still does not open, read the logs. See [Get the logs safely](#get-the-logs-safely).

## Docker says a value is missing

**Cause:** `.env` does not exist, or `FINSIGHT_JWT_SECRET` or `FINSIGHT_MASTER_KEY` is empty. Compose stops with a
message that ends in `copy .env.example to .env and fill it in`.

**Fix:**

1. If `.env` does not exist, copy the example file:

   ```powershell
   Copy-Item .env.example .env
   ```

2. Open `.env` and fill in the empty values. Each value is created as described in
   [DOCKER.md](DOCKER.md#first-start). Do not share the values.

   **If you have used FinSight on this PC before, do not make a new master key.** Your stored statement files open
   only with the old one. Put it back from your saved copy, or from a backup. See
   [Statement files cannot be opened](#statement-files-cannot-be-opened-master-key).
3. Start the app again:

   ```powershell
   docker compose up -d --build
   ```

## Port 8080 is in use

**Cause:** another program on this PC already uses port 8080. Docker cannot publish the web page on it.

**Fix:** choose another port in `.env`, then start the app again:

```text
FINSIGHT_PORT=8081
```

```powershell
docker compose up -d
```

Open http://localhost:8081 instead. Keep `FINSIGHT_BIND=127.0.0.1`.

## Setup code refused

The Setup screen shows **That setup code is not correct.** beside the **Setup code** field when the code does not
match. Other setup messages are listed here.

| Message | Meaning | What to do |
|---|---|---|
| That setup code is not correct. | The code does not match `FINSIGHT_SETUP_TOKEN`. | Type the code exactly as it is in `.env`. Check for spaces at the start or end. |
| The server has no setup code configured. Set FINSIGHT_SETUP_TOKEN and restart it. | `FINSIGHT_SETUP_TOKEN` is empty or missing. | Put a code in `.env`, then run `docker compose up -d`. |
| FinSight is already set up. | The owner account already exists. | Do not run setup again. Sign in with your password. |
| Setup did not finish. Check the details and try again. | Any other setup problem. | Check that the password is at least 12 characters and both passwords match. |

## Forgotten password

Reset it on the computer that runs FinSight. There is no reset page on the web, because anyone who could open the app
could use it. Your data is not changed, and every browser is signed out.

With Docker, run this in PowerShell from the project folder, while FinSight is running:

```powershell
docker compose exec api python -m app.account reset-password
```

Without Docker, run this from `backend/`, with the same `FINSIGHT_` settings as the server:

```powershell
uv run python -m app.account reset-password
```

The command names the database it will change, then asks for the new password twice. Nothing appears while you type. Use
at least 12 characters. If it says to use a terminal window, run it in PowerShell instead of Git Bash.

A backup holds the password from the day it was made. After restoring an old backup, use that password or reset it.

## Too many sign-in attempts

**Message:** Too many failed attempts. Wait a few minutes, then try again.

**Cause:** the app blocks sign-in after 5 failed attempts from one address, or 50 from all addresses, within 15
minutes. Setup-code failures count too.

**Fix:** wait 15 minutes. Restarting the server also clears the block, because the counters are kept in memory. With
Docker, run `docker compose restart api` if you need to sign in sooner. Then type the password carefully.

A wrong password shows **That password is not right. Check it and try again.**

## Signed out after a reload

**Cause:** the sign-in cookie is only kept on HTTPS or on `http://localhost`. Browsers drop it on any other address,
and then a reload signs you out. A session also ends after 30 days without use, or after 90 days in all.

**Fix:**

1. Open http://localhost:8080 exactly. Do not use a LAN address.
2. Sign in again. The session stays while you use the app.
3. If the session has ended, the message is **Session expired. Please sign in again.** Sign in again.

## A statement is refused

The message shows a code, a colon, and the reason. Find the code in the tables. Nothing is imported when a file is
refused. For a PDF, the message begins "This PDF could not be read with certainty, so nothing was imported" when the
app has no more specific text.

### CSV files

| Message | Meaning | What to do |
|---|---|---|
| `CSV_ENCODING: the file is not valid UTF-8` | The file is not saved as UTF-8. | Save it again as UTF-8 CSV from your spreadsheet or editor. |
| `CSV_MALFORMED: the file is not valid CSV` | The file has broken quotes or rows. | Open it in a text editor and fix the rows. |
| `CSV_NO_HEADER: the file has no header row` | The first line is empty. | Put the column names in the first line. |
| `CSV_MISSING_COLUMN: no date column` or `no description column` | A required column is not found. | Rename the column to an accepted name, listed in the README under [CSV statement format](../README.md#csv-statement-format). |
| `CSV_MISSING_COLUMN: need both debit and credit columns, or an amount column` | No amount columns are found. | Use either a debit and a credit column, or one amount column. |
| `CSV_BAD_DATE: data row N has an unparseable date` | Row N has a date in a format FinSight does not read. | Use `31/12/2026`, `2026-12-31`, `31-Dec-2026` or `31/12/26`. |
| `CSV_BAD_AMOUNT: data row N has an invalid debit amount` | A cell is not a rupee amount. | Use digits with at most two decimals, for example `1200.50`. |
| `CSV_BAD_AMOUNT: ... has a negative debit or credit` | A debit or credit cell is negative. | Use one amount column with a negative value for money out, or a positive value in the right column. |
| `CSV_BAD_ROW_AMOUNT: data row N must have exactly one of debit or credit above zero` | A row has both, or neither. | Leave one of the two cells empty on that row. |
| `CSV_TOO_MANY_ROWS: ...` | The file has more than 20,000 data rows. | Split the statement into smaller files. |
| `CSV_NO_ROWS: the statement has no transaction rows` | Only the header is present. | Check that the file has transactions, and that you chose the right file. |
| `FILE_TOO_LARGE` (Statement files are limited to 25 MB.) | The file is over 25 MB. | Choose a smaller file. |
| `UNSUPPORTED_FILE_TYPE: expected a PDF or UTF-8 text` | The file is neither a PDF nor a text file. | Choose a `.csv` or `.pdf` file. |

### PDF files

| Message | Meaning | What to do |
|---|---|---|
| This PDF is locked. Enter its password, then upload again. | `PDF_PASSWORD_REQUIRED`. The file needs a password. | Enter the **PDF password**, then upload again. |
| That password does not open this PDF. Check it and try again. | `PDF_PASSWORD_WRONG`. | Check the password and try again. |
| The saved password does not open this PDF. Enter the right one. | `PDF_SAVED_PASSWORD_WRONG`. The saved password is out of date. | Enter the current password, and tick **Remember** to save it again. |
| `PDF_UNREADABLE: the file is damaged` or `... is not a readable PDF` | The file is damaged or is not a PDF. | Download the statement again from your bank. |
| `PDF_UNKNOWN_LAYOUT` (This PDF is not a statement layout FinSight knows.) | The layout is not one of the SBI, HDFC, ICICI or Axis layouts. | Upload the CSV from your bank instead. |
| `PDF_BAD_SUMMARY: ...` | The summary block is incomplete, has a dated line in the middle, or has values that cannot be read. | Upload the CSV from your bank instead. |
| `PDF_BAD_ROW`, `PDF_BAD_AMOUNT`, `PDF_AMBIGUOUS_COLUMN`, `PDF_MISSING_BALANCE` | A row cannot be placed in its columns. The message gives the page and row. | Upload the CSV from your bank instead. |
| `PDF_TOTALS_MISMATCH: the printed totals do not match the rows` | The printed totals differ from the rows. | Check the file against the original. Upload the CSV if the bank provides one. |
| `PDF_INCOMPLETE` | The file is missing pages or closing lines. | Download the complete statement again. |
| `PDF_DATE_OUTSIDE_PERIOD`, `PDF_BAD_PERIOD` | A row date is outside the statement period, or the period cannot be read. | Check the period in the file. Upload the CSV if needed. |
| `PDF_TOO_MANY_ROWS`, `PDF_TOO_MANY_PAGES`, `PDF_TOO_COMPLEX` | The file is too large to read safely. | Split the file or upload the CSV. |
| `PDF_NO_PAGES`, `PDF_NO_ROWS`, `PDF_BLANK_PAGE` | The file has no pages or no transactions. | Check that you chose the right statement. |
| `PDF_SCANNED`, `PDF_ROTATED_PAGE`, `PDF_TEXT_OFF_PAGE` | A text PDF has a page that is an image, is rotated, or has amounts off the page. | Upload the CSV from your bank instead. |
| `PDF_READ_TIMEOUT: the file took too long to read` (Try once more, or upload the CSV.) | The reader stopped after 60 seconds, or 280 seconds for a scan. | Try once more. If it fails again, upload the CSV. |
| Wait a minute, then upload this one again. (`PDF_READER_BUSY`) | Another PDF is still being read. | Wait a minute, then upload again. |
| `PDF_SCAN_UNREADABLE` (This scan could not be read.) | The scan is blurred, cut off, tilted, or has no text. | Scan again with a sharp, upright page, or upload the CSV. |
| `PDF_SCAN_MISMATCH` (Some amounts in this scan do not add up.) | A row does not add up with the running balance. | Scan again more sharply, or upload the CSV. |
| `PDF_SCAN_TOO_LONG` (A scanned statement can have at most 10 pages.) | The scan has more than 10 pages. | Split the scan into shorter files. |
| `PDF_SCAN_DATE_ORDER` | A date in the scan is out of order. | Scan again, or upload the CSV. |

### Mutual fund statements (CAS)

These appear in **Import a statement** on the **Investments** page. Nothing is saved when a file is refused.

| Refusal | Meaning | What to do |
|---|---|---|
| `CAS_SUMMARY_ONLY` | The file is a summary without transactions. | Ask CAMS or KFintech for the detailed statement. |
| `CAS_DEMAT_NOT_SUPPORTED` | The file is an NSDL or CDSL demat statement. | Add those holdings by hand. |
| `CAS_SCANNED`, `CAS_NOT_A_CAS` | The file is a scan, or is not a CAS. | Upload the PDF as CAMS or KFintech sent it. |
| `CAS_UNKNOWN_LINE`, `CAS_UNREADABLE_LAYOUT`, `CAS_CHARGE_UNMATCHED`, `CAS_REVERSAL_UNMATCHED`, `CAS_REPEATED_SCHEME` | FinSight cannot place a line with certainty. | Add the holdings by hand. |
| `CAS_DOES_NOT_ADD_UP` | The units, amounts or value of a scheme do not add up. | Download the statement again. If it is refused again, add the holdings by hand. |
| `CAS_HOLDING_NEEDS_FOLIO` | A holding of the same scheme is saved without its full folio number. | Add the folio number to that holding, or delete it, then import again. |
| `CAS_REVERSED_FLOW_SAVED` | A purchase you imported earlier was reversed later. | Delete that entry under **Purchases and payouts**, then import again. |
| `CAS_ACCOUNT_NOT_SUPPORTED` | The account is not a mutual fund or demat account. | Choose another account. |
| `CAS_FILE_CHANGED` | The file is not the one that was checked. | Check the statement again. |

### Account refusals

| Message | Meaning | What to do |
|---|---|---|
| `ACCOUNT_CHOOSE` (This statement may belong to an account you already have.) | The statement has no clear account number, and it may match an account you have. | Choose that account in **Account**. If it is a different one, add it first, then choose it. |
| `ACCOUNT_NOT_RECOGNISED` (The account number in this statement could not be read.) | No account number could be read. | Add the account yourself, then upload the statement to it. |
| `ACCOUNT_NUMBER_MISMATCH` (This statement belongs to a different account number.) | The statement's number does not match the account you chose. | Choose the right account, or **New account from this statement**. |
| `ACCOUNT_INACTIVE` (This statement belongs to an account you closed.) | The account is closed. | Reopen the account, then upload again. |
| `ACCOUNT_REQUIRED` (Choose the account this statement belongs to.) | No account was chosen. | Choose the account in **Account**. |
| `STATEMENT_KIND_MISMATCH` (A bank statement cannot be imported into a credit card account.) | A bank statement was sent to a card account. | Choose the bank account. |
| `LAYOUT_DRIFT` (This statement's layout differs from the last one for this account.) | The columns differ from earlier statements of the account. | For a PDF, upload the CSV from your bank instead. For a CSV, make the header row match the last CSV you committed for this account, in names and order. |
| `DUPLICATE_STATEMENT` (This file was already uploaded.) | The same file was uploaded before. | Open the statement it points to. Do not upload it again. |
| `STORAGE_NOT_CONFIGURED` (The server's document storage is not configured (FINSIGHT_MASTER_KEY).) | `FINSIGHT_MASTER_KEY` is missing or not 64 hex characters. | See [Statement files cannot be opened](#statement-files-cannot-be-opened-master-key). |

## Commit is refused

The **Commit** section shows why the statement cannot be committed. Each message below appears there, or as the
server's reply when you choose **Commit statement**.

| Message | Meaning | What to do |
|---|---|---|
| N row(s) still need a decision. Approve or reject every pending row to commit. | Some rows say **Needs review**. | Choose **Approve** or **Reject** on each one, or **Approve all pending**. |
| The statement does not reconcile with its closing balance, so it cannot be committed yet. | The rows do not add up to the closing balance. | Approving or rejecting rows does not change this. Choose **Discard statement**, get a complete file from your bank, and upload it again. |
| This statement has not been reconciled yet, so it cannot be committed. | The check has not run. | Discard the statement, then upload the file again. |
| Confirm above that the scan matches the original. | A scan needs your check. | Compare the summary with the original scan, then confirm. |
| Statement does not reconcile to its closing balance. | The server refused the commit. | Same as above. |
| Statement has unresolved import errors. | The file has rows that could not be read. | Discard the statement. Fix the row named in the warning (CSV), or get a complete file from your bank, then upload it again. |
| Statement still has rows pending review. | Some rows are still waiting. | Decide on every pending row, then commit again. |
| Import statements for this account oldest first. (`STATEMENT_OUT_OF_ORDER`) | A newer statement of this account is already committed, or the account's opening balance is dated after this statement starts. | Discard it, then see [Importing older months](#importing-older-months). |
| This account already has a number ending in ... (`ACCOUNT_NUMBER_MISMATCH`) | The statement belongs to another account. | Discard it, then upload it to the right account. |
| This statement is already committed. | The statement was committed before. | Nothing to do. |

If the ledger balance does not match the statement, a warning appears: **The ledger balance does not match this
statement's closing balance.** Check the transactions you approved, and any you changed by hand.

### Importing older months

A statement that starts before the account's opening date, or before a statement you already committed, is refused.

- **No statement is committed to the account yet:** on **Accounts**, choose **Edit account** and set the opening balance
  and its date to the start of the oldest statement. Then import the oldest statement first.
- **A statement is already committed:** older months cannot be imported.

Do not keep two open accounts for the same bank account. Both would count in your net worth and safe to spend.

## The row picture cannot be shown

**Show the row in the PDF** is offered on a row of a bank PDF that does not add up. It shows the message below when the picture
cannot be drawn. A picture is only drawn for text PDFs: a scan that does not add up is refused at upload.

| Message | Meaning | What to do |
|---|---|---|
| This PDF is locked and its password is not saved, so the row cannot be shown. | `PDF_PASSWORD_REQUIRED`. The picture needs the saved password. | Discard the statement, upload it again with the **PDF password**, and tick **Remember this password**. |
| The saved password does not open this PDF, so the row cannot be shown. | `PDF_SAVED_PASSWORD_WRONG`. | Discard the statement, upload it again with the current password, and tick **Remember** to save it. |
| Other statements are being read. Try again in a minute. | `PDF_READER_BUSY`. The picture has its own queue: one drawing at a time, two waiting. | Wait a minute, then choose the button again. |
| The row could not be found in the PDF. | `PDF_ROW_NOT_FOUND`, or `PICTURE_UNAVAILABLE` on the route. The row is not in the file as it was read, or the record no longer matches. Any other failure to read the file, such as `PDF_UNREADABLE`, shows this message too. | Download the original and check the row by hand. |
| The original file is no longer available. | `DOCUMENT_UNAVAILABLE`. The stored file cannot be read. | Check the storage: see [Statement files cannot be opened](#statement-files-cannot-be-opened-master-key). |
| Could not load the picture. | Any other failure, including a network error. | Check the connection and try again. |

A discarded statement can be uploaded again because the file is no longer recorded. Discard works only on a statement
you have not committed. A statement with a row that does not add up cannot be committed, so this is the usual case.
**Download original** on the review page saves the file, so you can check the row yourself.

## Similar shop names give no suggestions

Suggestions are optional and off until the model files are in place. No suggestion is not an error: imports still work.

- **Nothing is set.** `FINSIGHT_EMBEDDING_MODEL_DIR` (or `FINSIGHT_CATEGORY_MODEL_FOLDER` in `.env` with Docker) is empty,
  so the feature is off and nothing is logged.
- **Files missing or changed.** The log says `Merchant suggestions skipped: The local name-matching model is not available.`
  The two files must be `model.onnx` and `vocab.txt`, from the pinned revision in [docs/DOCKER.md](DOCKER.md#similar-shop-names).
  Their SHA-256 must match the values in `backend/app/ingestion/embedding_model.py`. Check them with `Get-FileHash`,
  download them again if they differ, and restart.
- **Model would not start.** The log says `Local name-matching model failed to start:` followed by an error type. The model
  needs the `onnxruntime` and `numpy` packages that `uv sync` installs. Reinstall them, then restart.
- **Restart.** The folder and the files are checked once, when the first import needs them. A failed check is remembered
  until the API restarts, so restart after every fix.
- **Expected silence.** A row that a rule already matched is never sent to the model, and neither is a name with fewer than
  three letters. A name below 0.82 similarity gets no suggestion. Suggestions are only a category; no merchant is set.

Read the log as described in [Get the logs safely](#get-the-logs-safely). With Docker, `docker compose logs api` shows the
warning.

## Statement files cannot be opened (master key)

**Cause:** the statement files are encrypted with `FINSIGHT_MASTER_KEY`. The key in `.env` is not the key the files
were made with. Changing the key, or losing it, makes the stored files unreadable. Messages you may see:
**The original file is no longer available.** and **Statement storage is not configured.**

**Fix:**

1. Put back the key you used before, then run `docker compose up -d`. It is 64 hex characters. Check `.env` for an
   edited or copied value.
2. If you do not have the key, take it from a backup made before the key changed. Restore that backup into a practice
   folder, as in [Practice a restore](BACKUPS.md#practice-a-restore). Copy the 64 characters from `master.key` into
   `.env` (with Docker, print it with `docker compose run --rm --no-deps api cat /data/practice-1/master.key`; it is a secret, so
   do not share the screen), run `docker compose up -d`, then delete the practice folder.

   **Do not switch FinSight to the restored folder.** You would lose everything entered since that backup.
3. A file uploaded while the wrong key was set does not open with the old key.
4. Keep a copy of the master key somewhere safe. Never put it in a chat or a shared screen.

## The assistant is not ready, slow or busy

The status line and card show what is wrong. The **Check again** button tests it again.

| Message | Meaning | What to do |
|---|---|---|
| The local AI is not running. (Assistant offline) | Ollama is not running on this PC. | Start Ollama. The desktop app runs it in the background, or run `ollama serve` in a terminal. |
| Install the assistant model. (Model not installed) | The model is not in Ollama. | Run the `ollama pull` or `ollama create` command shown on the card, then choose **Check again**. |
| The local AI is not running. Start Ollama, then try again. (`AI_UNAVAILABLE`) | The backend cannot reach Ollama. | Start Ollama. With Docker, the assistant runs through the `ai-bridge` container. See [The AI assistant](DOCKER.md#the-ai-assistant). |
| The AI model is not installed. Install the model in Ollama, then try again. (`AI_MODEL_MISSING`) | The model in `FINSIGHT_OLLAMA_MODEL` is not installed. | Install that model, or set `FINSIGHT_OLLAMA_MODEL` to one you have. |
| The AI address is not on this computer. (`AI_NOT_LOCAL`) | `FINSIGHT_OLLAMA_URL` is not `localhost` or a loopback address. | Set the address to `http://127.0.0.1:11434`. With Docker, this is already set for you. |
| The AI model runs in the cloud, not on this computer. (`AI_NOT_LOCAL`) | The model name ends in `cloud`. | Choose a local model. |
| The local AI took too long to answer. Try again in a moment. (`AI_TIMEOUT`) | The answer took longer than `FINSIGHT_AI_TIMEOUT_SECONDS` (default 120). | Try again. The first answer after a start is often slow. |
| The local AI reported an error. Check that Ollama is healthy, then try again. (`AI_PROVIDER_ERROR`) | Ollama returned an error. | Restart Ollama and try again. |
| The local AI sent an answer that could not be used. Try again. (`AI_INVALID_RESPONSE`) | The answer was not in the expected form. | Try again with a shorter question. |
| The AI is busy with another request. Wait a moment, then try again. (`AI_BUSY`) | Another question or summary is running. Only one runs at a time. | Wait for it to finish, then try again. |
| The assistant could not answer. Try again. | A chat request failed for another reason. | Try again. |
| The assistant returned an empty reply. Try again. | The model sent no text. | Try again. |

With Docker, the assistant is off until you set `COMPOSE_PROFILES=assistant` in `.env`. See
[The AI assistant](DOCKER.md#the-ai-assistant).

## The cloud review is refused

The cloud review is optional and off by default. Its messages are shown on the review dialog. Setup is in
[Cloud review](DOCKER.md#cloud-review) with Docker, or [Cloud review (optional)](../README.md#cloud-review-optional)
otherwise.

| Message | Meaning | What to do |
|---|---|---|
| Cloud AI is turned off. (`AI_CLOUD_OFF`) | `FINSIGHT_CLOUD_AI_ENABLED` is not `true`. | Set it to `true`, then restart the server. |
| Cloud AI has no key. Set FINSIGHT_CLOUD_AI_KEY, then restart. (`AI_CLOUD_NOT_CONFIGURED`) | No key is set on the server. | Set your own key in `FINSIGHT_CLOUD_AI_KEY`, then restart. |
| The cloud AI did not accept the key. Check FINSIGHT_CLOUD_AI_KEY, then review again. (`AI_CLOUD_KEY_REJECTED`) | The provider refused the key. | Check the key for typos, or create a new one in the provider's console. |
| The cloud AI account has reached its limit. Try again later. (`AI_CLOUD_LIMIT`) | The provider's quota or rate limit is used up. | Wait, or check the account's limits with the provider. |
| The cloud AI does not offer this model. Check FINSIGHT_CLOUD_AI_MODEL, then review again. (`AI_CLOUD_MODEL_MISSING`) | The model name is not one the provider offers. | Leave `FINSIGHT_CLOUD_AI_MODEL` unset for the default, or name a model the provider lists. |
| Your figures changed since the preview. Review it again. (`AI_PREVIEW_CHANGED`) | The totals changed after the preview, so the approved request is no longer the one to send. Nothing was sent. | Choose **Review again** to see the new request. |
| This approval was already used, or is not valid. (`AI_CONSENT_USED`, `AI_CONSENT_INVALID`) | Each approval works once, for ten minutes, for that request and device. | Review again. |
| There is nothing to review yet. (`AI_NOTHING_TO_REVIEW`) | No income or spending in the months a review covers. | Add some transactions first. |

## Backups are off, late or failed

**Backups are off.** appears on the **Privacy** page when no backup folder or public key is set. Follow
[Set up backups](BACKUPS.md#set-up-backups).

For any other backup message, find it in the [Privacy page messages](BACKUPS.md#privacy-page-messages) table.
Each row says what to do. Two that come up often:

| Message | Cause | Fix |
|---|---|---|
| The newest backup is more than two days old. | No backup has been saved for 48 hours. The server was not running at the backup time. | Start the app, check that the backup folder is connected, then choose **Back up now**. |
| The last try failed on ..., followed by a reason. | The last run stopped. | Fix the cause the reason names, then choose **Back up now**. |

Errors that appear when you run a backup:

| Message | Cause | Fix |
|---|---|---|
| Set FINSIGHT_BACKUP_DIR to the folder for backups. (`BACKUP_DIR_MISSING`) | No backup folder is set. | With Docker, set `FINSIGHT_BACKUP_RECIPIENT` (your `age1...` public key) in `.env`, then run `docker compose up -d`. Without Docker, set `FINSIGHT_BACKUP_DIR`. |
| The backup folder does not exist. Create it or connect the disk. (`BACKUP_DIR_NOT_FOUND`) | The folder is missing, or its drive is away. | Create the folder with the exact name in `.env`, or reconnect the disk. |
| The database file was not found. Check FINSIGHT_DB_PATH. (`DATABASE_MISSING`) | `FINSIGHT_DB_PATH` points to a file that is not there. | Check the path. |
| FINSIGHT_MASTER_KEY must be 64 hex characters. (`MASTER_KEY_INVALID`) | The key is the wrong length or has other characters. | Check `FINSIGHT_MASTER_KEY` in `.env`. |
| Backups do not support SQLCipher databases yet. (`SQLCIPHER_NOT_SUPPORTED`) | `FINSIGHT_DB_DRIVER=sqlcipher` is set. | Use the default SQLite driver. |
| Encryption failed, so no backup was saved. (`ENCRYPTION_FAILED`) | The disk may be full. | Free space on the disk, then back up again. |
| The database could not be read. It may be damaged. (`DATABASE_ERROR`) | The database cannot be read. | Do not delete the database. Restore a backup into a new folder if needed. |
| The second copy does not match the first. (`COPY_MISMATCH`) | The copy did not match the backup it came from. | Check the second folder's disk, then back up again. |

## Restore is refused

| Message | Meaning | What to do |
|---|---|---|
| Restore needs a new or empty folder. (`TARGET_NOT_EMPTY`) | The folder you chose already has files. | Choose a new folder name, for example `restored-2`. Restore never writes into existing data. |
| That backup file does not exist. (`BACKUP_NOT_FOUND`) | The file name is wrong. | Copy the exact name from the backup folder. |
| The backup could not be decrypted. Check the identity file. (`DECRYPTION_FAILED`) | The key file does not match the backup. | Use the private key file that was created with the backup. |
| --identity must be the path of the private key file. (`IDENTITY_NOT_FOUND`) | The key file path is wrong. | Check the path. |
| The identity file does not contain a valid age private key. (`IDENTITY_INVALID`) | The file is not a private key. | Use the file `keygen` created. |
| The identity file cannot be read. (`IDENTITY_UNREADABLE`) | The file cannot be opened. | Check the path and the file's permissions. |
| The key file inside the backup is damaged. (`BAD_KEY_FILE`) | The backup's key data is damaged. | Use an older backup. |
| The database in the backup does not match its manifest. (`COUNT_MISMATCH`) | The backup is damaged. | Use an older backup. |
| A file operation failed: ... (`FILE_ERROR`) | A file could not be read or written. | Check the free space and the folder. The message gives the operating system's reason. |

## Changes refused because the account changed elsewhere

**Message:** The account was changed by someone else. Or: The transaction was changed by someone else.

**Cause:** the same record was changed in another browser or window after you opened it. FinSight refuses your
change so that nothing is overwritten.

**Fix:** reload the page, check the record's current values, and make your change again.

## Get the logs safely

With Docker:

```powershell
docker compose logs api
```

Without Docker, the server prints its logs in the terminal where it runs.

**Warning:** the logs can contain file names, paths, account details or amounts. Read them yourself first. Remove
anything private before you copy or share them. Never share `.env`, the master key, the JWT secret, the setup code,
or the backup key file.

## What to include in a problem report

Include only this, and remove anything private:

- What you did, and what you expected to happen.
- The exact message on the screen, or the code (for example `CSV_BAD_DATE`).
- The output of `docker compose ps`.
- The last 20 lines of `docker compose logs api`, after you have removed private details.
- The file type of the statement (CSV, bank PDF, or scan), and the bank. Do not share the statement itself.

Do not include the password, `.env`, the master key, the setup code, the JWT secret, your statement files, account
numbers, or the backup key.
