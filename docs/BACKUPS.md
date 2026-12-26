# Backups

FinSight makes an encrypted backup of your data once a night. This guide covers how to set backups
up, how to check that one works, how to restore after losing the PC, and what the messages on the
Privacy page mean.

Read the whole guide before you start. Two things matter most:

- **The private key file is the only way to open a backup.** Move it off this PC, for example to a
  USB stick or a password manager. Without it no backup can be opened. With it, anyone can read
  everything in the backup.
- **Test a restore before you need one.** A backup you have never restored is a guess.

For Docker, see [DOCKER.md](DOCKER.md). Each step shows the Docker command first and the command
without Docker after it.

## What is protected

Each backup is one file, named `finsight-YYYYMMDDTHHMMSSZ.tar.age`. The name holds the time the backup
was made, in UTC. Inside the encryption is a tar archive with:

| File | What it is |
|---|---|
| `finsight.db` | The whole database: accounts, transactions, budgets, goals and the audit log |
| `docs/` | The stored statement files (the PDFs and CSVs you uploaded) |
| `master.key` | The key that opens the statement files. Present only when `FINSIGHT_MASTER_KEY` is set |
| `manifest.json` | The schema version, the time of the backup and the counts used for checks |

The backup is encrypted with [age](https://age-encryption.org). The public key from step 2 of the set-up
encrypts it. The private key, in the identity file, decrypts it. Because these are standard age files,
the `age` command-line tool can open them too. The archive inside is a plain tar file.

Every backup is checked before it is saved. If the database cannot be read, or a check fails, nothing is
written.

## Set up backups

Backups stay off until both a backup folder and a public key are set.

### With Docker

1. Create the folder for the key. Create the backup folder too, unless you use the default `./backups`
   folder that comes with the repository:

   ```powershell
   New-Item -ItemType Directory -Path C:\FinSight\keys
   New-Item -ItemType Directory -Path C:\FinSight\backups
   ```

2. Create a key pair. The public key is printed. The private key is written to
   `C:\FinSight\keys\finsight-key.txt`:

   ```powershell
   docker compose run --rm --no-deps -v "C:\FinSight\keys:/key" api python -m app.backup keygen /key/finsight-key.txt
   ```

   The command refuses to overwrite an existing file. Choose a new name if you need a second key.

3. Open `.env` and set `FINSIGHT_BACKUP_RECIPIENT` to the `age1...` public key that was printed. Set
   `FINSIGHT_BACKUP_FOLDER` to the backup folder from step 1:

   ```text
   FINSIGHT_BACKUP_RECIPIENT=age1...
   FINSIGHT_BACKUP_FOLDER=C:\FinSight\backups
   ```

4. Apply the new settings:

   ```powershell
   docker compose up -d
   ```

   Check the spelling of the folder. Docker Desktop does not warn about a folder it cannot find: it creates
   a new, empty one. If the whole drive is missing, `docker compose up` stops with an error.

5. Do the checks in [Check that a backup works](#check-that-a-backup-works). They need the key file.

6. Copy `C:\FinSight\keys\finsight-key.txt` to a USB stick or a password manager. Open the copy to be sure
   it is there, then delete the file in `C:\FinSight\keys`. Bring it back only to verify or restore.

7. Optional: add a second copy. Set `FINSIGHT_BACKUP_COPY_FOLDER` to another folder, for example on
   another disk, and run `docker compose up -d` again. Each backup is copied there and the copy is
   checked by its SHA-256 hash. The copy is the same encrypted file, not encrypted again.

### Without Docker

Run these commands from `backend/`.

1. Create the folder for the key and the backup folder:

   ```powershell
   New-Item -ItemType Directory -Path C:\FinSight\keys
   New-Item -ItemType Directory -Path C:\FinSight\backups
   ```

2. Create a key pair:

   ```powershell
   uv run python -m app.backup keygen C:\FinSight\keys\finsight-key.txt
   ```

3. In the same PowerShell window, set the variables and start the server. The nightly backup runs inside
   the server, so the server must be running at 2 am:

   ```powershell
   $env:FINSIGHT_BACKUP_DIR = "C:\FinSight\backups"
   $env:FINSIGHT_BACKUP_RECIPIENT = "age1..."
   ```

   Also set `FINSIGHT_BACKUP_COPY_DIR` for a second copy. Set `FINSIGHT_DB_PATH` and `FINSIGHT_DOCS_DIR`
   to the files the app uses, and `FINSIGHT_MASTER_KEY`, or the backup will not contain `master.key`.

4. Do the checks below, then move the private key off this PC, as in step 6 above.

## Check that a backup works

Do these checks after set-up, and again after any change to the set-up.

### Make a backup now

With Docker:

```powershell
docker compose exec api python -m app.backup create
```

Without Docker, from `backend/`:

```powershell
uv run python -m app.backup create
```

A good run prints `Backup finsight-....tar.age was saved` and a line with the document counts. If it
prints `No master key is configured`, set `FINSIGHT_MASTER_KEY` before you rely on the backup.

### Show the latest backup

With Docker:

```powershell
docker compose exec api python -m app.backup status
```

Without Docker, from `backend/`:

```powershell
uv run python -m app.backup status
```

This prints the newest backup's name, time and size, or `There is no backup yet.`

### Verify a backup

Verify decrypts the backup into a private temporary folder, checks it and deletes that folder. Your live
data is not changed. Use a file name from your backup folder.

With Docker:

```powershell
docker compose run --rm --no-deps -v "C:\FinSight\keys:/key:ro" api python -m app.backup verify /backups/finsight-20261226T020000Z.tar.age --identity /key/finsight-key.txt
```

Without Docker, from `backend/`:

```powershell
uv run python -m app.backup verify C:\FinSight\backups\finsight-20261226T020000Z.tar.age --identity C:\FinSight\keys\finsight-key.txt
```

A good result prints `The backup is good: N posted entries.` and a line with the document counts.

### Practice a restore

A restore into a new folder shows that the backup is complete. Do this once, then delete the practice
folder. Restore never writes into the live data, and it refuses a folder that already holds files.

With Docker, restore into a practice folder in the data volume:

```powershell
docker compose run --rm --no-deps -v "C:\FinSight\keys:/key:ro" api python -m app.backup restore /backups/finsight-20261226T020000Z.tar.age /data/practice-1 --identity /key/finsight-key.txt
```

Then delete the practice folder:

```powershell
docker compose exec api rm -r /data/practice-1
```

Without Docker, from `backend/`, restore into a folder outside the live data, for example
`C:\FinSight\practice-1`, and delete that folder when you are done:

```powershell
uv run python -m app.backup restore C:\FinSight\backups\finsight-20261226T020000Z.tar.age C:\FinSight\practice-1 --identity C:\FinSight\keys\finsight-key.txt
```

## Restore after losing the PC

You need three things: a backup file from the backup folder, the private key file, and the FinSight
project folder. Use the newest backup, or an older one if the newest is damaged.

With Docker:

1. Install Docker Desktop. Copy the FinSight project folder to the new PC.

2. Copy the backup file, `finsight-YYYYMMDDTHHMMSSZ.tar.age`, into `C:\FinSight\backups`.

3. Copy the private key file to `C:\FinSight\keys\finsight-key.txt`.

4. Copy `.env.example` to `.env`. Fill in `FINSIGHT_JWT_SECRET` as described in [DOCKER.md](DOCKER.md). Set
   `FINSIGHT_MASTER_KEY` to any text for now: Docker needs a value, and you replace it in step 8. Set
   `FINSIGHT_BACKUP_FOLDER=C:\FinSight\backups`.

5. Build the images:

   ```powershell
   docker compose build
   ```

6. Restore into a new folder in the data volume. Use the real file name of your backup:

   ```powershell
   docker compose run --rm --no-deps -v "C:\FinSight\keys:/key:ro" api python -m app.backup restore /backups/finsight-20261226T020000Z.tar.age /data/restored-1 --identity /key/finsight-key.txt
   ```

7. Show the master key that came with the backup:

   ```powershell
   docker compose run --rm --no-deps api cat /data/restored-1/master.key
   ```

   > **Warning:** this prints a secret. Do not paste it into a chat, a ticket or a shared screen. Close the
   > window afterwards.

8. In `.env`, put those 64 characters in `FINSIGHT_MASTER_KEY`, add `FINSIGHT_DATA_SET=restored-1`, and set
   `FINSIGHT_BACKUP_RECIPIENT` to your public key so that backups continue. The public key is in the key
   file, on the line that starts with `# public key:`.

9. Start the app, then delete the key file from `C:\FinSight\keys` again:

   ```powershell
   docker compose up -d
   ```

10. Open http://localhost:8080 and sign in with the password you used before. The owner account and the
    device list come from the backup, so the setup code is not needed.

Without Docker, the same steps apply from `backend/`. Run `uv run python -m app.backup restore <backup
file> <new folder> --identity <key file>`, then set `FINSIGHT_DB_PATH` to the `finsight.db` in that
folder, `FINSIGHT_DOCS_DIR` to its `docs` folder, and `FINSIGHT_MASTER_KEY` to the contents of its
`master.key`. Then start the server.

## Privacy page messages

The Privacy page shows the backup status: the newest backup, its time and its size. These messages can
appear under it.

| Message | What it means | What to do |
|---|---|---|
| Backups are off. | No backup folder or no public key is set. | Follow the set-up steps. |
| The last try failed on ..., followed by a reason | The last backup run stopped. The reason follows the date. | Fix the cause the reason names, then choose Back up now. |
| The newest backup is more than two days old. | No backup has been saved for 48 hours. | Check that the server is running and that the backup folder is connected. Choose Back up now. |
| The second copy failed. Check that its disk or folder is connected. | The backup was saved, but the copy to the second folder did not finish. | Reconnect the disk or check the folder, then back up again. |
| N statement file(s) is/are missing from the backup. | A statement is in the database, but its file is not in the statement folder. | Find the statement folder (`FINSIGHT_DOCS_DIR`). If the files are lost, the backup cannot bring them back. |
| Old backups were kept: this backup holds less than an earlier one ... | The new backup has fewer entries, more missing or unreadable statement files, or no master key, compared with an older one. Nothing old was deleted. | Check the database, the statement folder and the master key. Once you have checked, move the older backups to another folder. |
| Old backups were kept: some were not recorded by this database ... | Some old backup files were not made by this database, so they are not deleted automatically. | Move or delete them by hand if you no longer need them. |
| Backups dated after this one were left alone, so check the clock ... | Some backup files are dated later than now. The clock may be wrong. | Check the PC's date and time. |
| Old backup NAME could not be removed ... | Deleting an old backup failed. | Check the folder's permissions and free space. |
| A temporary folder with unencrypted backup data could not be removed ... | A folder beside the database still holds unencrypted data. | Delete that folder by hand. Its name starts with `.finsight.db.backup-staging-`. |
| Old temporary backup files could not be removed. | Leftover temporary files from a stopped run could not be deleted. | Delete files named `.finsight-...partial` in the backup folder by hand. |
| Old backups were kept because they could not be listed, or the audit log could not be read. | The backup folder or the database could not be read, so nothing was deleted. | Check the folder and the database. Back up again when they can be read. |
| The notes about this backup could not be recorded ... | The backup is saved, but its warnings will be gone after a restart. | Check the warnings again after the next backup. |

Other messages come from a failed run: the backup folder does not exist, the database file was not
found, the database may be damaged, the master key is not 64 hex characters, the public key is not
valid, or the disk ran out of space during encryption. Each message says what to do.

## Limits

- Backups run only while the server is running. With Docker, that is the `api` container, and
  `docker compose down` stops it. A backup missed while the PC was off runs soon after the next start.
  The first check is 60 seconds after start, then one check every 10 minutes.
- The nightly time is 2 am in the server's time zone. With Docker that is `TZ` in `.env`, which defaults
  to `Asia/Kolkata`.
- The newest 14 backups are kept. Change this with `FINSIGHT_BACKUP_KEEP`.
- Nothing is copied off the PC automatically. A second folder helps only if it is on another disk.
  With Docker, if the second folder's drive is away, FinSight does not start until the drive is back, or
  until `FINSIGHT_BACKUP_COPY_FOLDER` is emptied in `.env`.
- The private key protects every backup. Lose it and no backup can be opened. Someone who gets it can
  read every backup.
- A backup holds the master key and all your data, but nobody can read it without the private key file. That
  is why the key file must not be kept beside the backups.
- Databases that use SQLCipher cannot be backed up yet.
- Tested on Windows with Docker Desktop. Docker on Linux or macOS is not tested. On a Linux host, both
  backup folders must belong to user ID 10001, the user the container runs as: `sudo chown 10001 <folder>`.
  This is also untested.
- Phone and other-device access over HTTPS is not set up or tested. See
  [DOCKER.md](DOCKER.md#phone-and-other-devices).
