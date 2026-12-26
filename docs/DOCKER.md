# FinSight in Docker

This guide runs FinSight in Docker Desktop on Windows: first start, daily use, updates, the optional AI
assistant, and how the containers are kept apart. For backups and restores, see [BACKUPS.md](BACKUPS.md).

Tested: Windows with Docker Desktop. Not tested: Docker on Linux or macOS.

## Requirements

- Docker Desktop, with Docker Compose v2. Check with `docker compose version`.
- About 1 GB of disk space for the API image, about 160 MB for the web image, and enough free space for
  the data and the backups.
- Memory: the containers used about 95 MB together while idle. The API container may use up to 2 GB and
  the web container 128 MB, as set in `docker-compose.yml`.
- The first build took about 9 minutes on the test PC.
- For the assistant only: Ollama on this PC, with the model installed. See [The AI assistant](#the-ai-assistant).

## First start

The app reads its settings from a file named `.env`, which you create from `.env.example`. Never commit
`.env`: it holds the keys to your data.

1. Open PowerShell in the FinSight project folder. Copy the example file:

   ```powershell
   Copy-Item .env.example .env
   ```

2. Create the secrets. Each command prints a value. Paste each value into `.env`:

   ```powershell
   docker run --rm python:3.12-slim python -c "import secrets; print(secrets.token_hex(32))"
   ```

   Run it three times, and use the output for:
   - `FINSIGHT_JWT_SECRET`, which signs you in. At least 32 characters.
   - `FINSIGHT_MASTER_KEY`, which encrypts statement files. It must be exactly 64 hex characters. Keep a
     copy of it somewhere safe: without it, stored statement files cannot be opened.
   - `FINSIGHT_SETUP_TOKEN`, a code for the first start.

   Open `.env` in Notepad to paste them:

   ```powershell
   notepad .env
   ```

3. Start the app. The first build takes several minutes:

   ```powershell
   docker compose up -d --build
   ```

4. Open http://localhost:8080. The Setup screen appears. Enter a password of at least 12 characters, the
   setup code from `FINSIGHT_SETUP_TOKEN`, and a name for this browser.

5. Remove the `FINSIGHT_SETUP_TOKEN` line from `.env`, or leave it empty. After the owner exists, setup
   refuses further requests. Then apply the change:

   ```powershell
   docker compose up -d
   ```

6. Turn on backups. See [BACKUPS.md](BACKUPS.md#with-docker).

`.env` must be filled in before any `docker compose` command. Compose stops with a message when
`FINSIGHT_JWT_SECRET` or `FINSIGHT_MASTER_KEY` is empty.

## Daily use

| Task | Command |
|---|---|
| Start the app | `docker compose up -d` |
| Stop the app. Data is kept. | `docker compose down` |
| See whether the containers are healthy | `docker compose ps` |
| Read the logs | `docker compose logs api` |

Open http://localhost:8080 while the app runs.

> **Warning:** `docker compose down -v` deletes the database and the statement files in the data volume.
> Backups in the backup folder are not deleted. Do not add `-v` unless you mean to delete the data.

## Update

After you get a newer version of the project folder, rebuild and restart. Your data stays in the data
volume:

```powershell
docker compose up -d --build
```

Keep `.env` as it is. If the new version adds a setting, `.env.example` lists it.

## The AI assistant

The assistant is off by default. It uses Ollama, which runs on this PC and not inside Docker.

1. Install Ollama and the model, as described in the README under [The AI assistant](../README.md#the-ai-assistant).
   Ollama must run on this PC, with the model installed, before you switch the assistant on.

2. Open `.env` and remove the `#` in front of the `COMPOSE_PROFILES` line, so it reads:

   ```text
   COMPOSE_PROFILES=assistant
   ```

3. Apply the change:

   ```powershell
   docker compose up -d
   ```

The first answer can take a long time. On a PC short of memory, the first answer took 109 seconds. Later
answers took a few seconds. The limit is 120 seconds. Changing it in `.env` has no effect with Docker.

To switch the assistant off again, add the `#` back and run `docker compose up -d`.

The assistant works through a third container, `ai-bridge`. It passes on only two requests: the status
check (`GET /api/tags`) and chat (`POST /api/chat`). Every other request gets `403`, so the API container
cannot make Ollama download, upload or delete models.

## How the containers are kept apart

| Container | Can reach | Published to this PC | Notes |
|---|---|---|---|
| `api` | The `internal` network only, which has no route to the internet. The relay to `ai-bridge` | No | Read-only file system, no Linux capabilities, 2 GB and 2 CPUs at most. Data is in the `data` volume |
| `web` | `api`, and the normal network for the published port | Port 8080, on `FINSIGHT_BIND` | Serves the web page and passes `/api` on to `api`. 128 MB |
| `ai-bridge` (assistant only) | `api`, and the PC's Ollama through `host.docker.internal` | No | Passes on only the two requests in [The AI assistant](#the-ai-assistant) |

Every container runs with a read-only file system, drops all Linux capabilities, and sets
`no-new-privileges`. The API runs as user ID 10001.

## Settings used only by Docker

These are set in `.env`. The app itself does not read them; Compose reads them and passes the values on.

| Variable | Default | What it does |
|---|---|---|
| `FINSIGHT_BACKUP_FOLDER` | `./backups` | Folder on this PC for the encrypted backups. Create it first: Docker Desktop makes a new, empty folder when it does not find this one. Mounted as `/backups` |
| `FINSIGHT_BACKUP_COPY_FOLDER` | empty | Optional second folder for copies of the backups. Mounted as `/backups-copy` when set |
| `FINSIGHT_DATA_SET` | `live` | The folder in the data volume the app uses. Set to `restored-1` after a restore. See [BACKUPS.md](BACKUPS.md#restore-after-losing-the-pc) |
| `FINSIGHT_BIND` | `127.0.0.1` | The address the web page is published on. See [Phone and other devices](#phone-and-other-devices) |
| `FINSIGHT_PORT` | `8080` | The port the web page is published on |
| `COMPOSE_PROFILES` | empty | Set to `assistant` to start the AI assistant container |
| `TZ` | `Asia/Kolkata` | Time zone of the containers. The nightly backup runs at `FINSIGHT_BACKUP_HOUR` in this time zone |

Compose sets `FINSIGHT_BACKUP_DIR`, `FINSIGHT_BACKUP_COPY_DIR`, `FINSIGHT_DB_PATH`, `FINSIGHT_DOCS_DIR` and
`FINSIGHT_OLLAMA_RELAY` itself. Do not set them in `.env`. The other backup settings, `FINSIGHT_BACKUP_RECIPIENT`,
`FINSIGHT_BACKUP_KEEP` and `FINSIGHT_BACKUP_HOUR`, are read from `.env` as well.

## Phone and other devices

Keep `FINSIGHT_BIND=127.0.0.1`. Only this PC can open the page.

Do not set `FINSIGHT_BIND` to any other address. On any other address the password and the figures travel
without encryption, and sign-in does not survive a page reload. Browsers keep the sign-in cookie only on
HTTPS, or on `http://localhost`.

A private HTTPS address through Tailscale is not set up or tested. Caddy in the web container serves plain
HTTP only. Until that work is done, use this PC's browser.

## Refresh requirements.lock

The API image installs the packages listed in `backend/requirements.lock`, with a hash for each. Test
`backend/tests/test_docker_packages.py` fails when that list no longer matches `backend/uv.lock`. When it
fails, refresh the file from `backend/`:

```powershell
uv export --no-dev --no-emit-project --no-header --format requirements-txt -o requirements.lock
```

Then run `uv run pytest tests/test_docker_packages.py` to check it.

## Limits

- Tested only on Windows with Docker Desktop.
- The web page is served over plain HTTP on `127.0.0.1`. There is no HTTPS and no Tailscale yet.
- The PDF reader still runs in the API container, in a separate process. It does not have its own
  container, and the separate process is not yet blocked from the network by a container.
- The resource caps are set per container in `docker-compose.yml`. The project does
  not limit the memory that Docker Desktop itself may use.
- Images built here are not published to any registry.
