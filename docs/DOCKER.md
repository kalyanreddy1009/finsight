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

4. Open http://localhost:8080 and choose **Set up FinSight**. Enter a password of at least 12 characters, the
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
| `FINSIGHT_CATEGORY_MODEL_FOLDER` | empty | Folder with `model.onnx` and `vocab.txt` for [similar shop names](#similar-shop-names). Mounted read-only as `/models` when set |
| `TZ` | `Asia/Kolkata` | Time zone of the containers. The nightly backup runs at `FINSIGHT_BACKUP_HOUR` in this time zone |

Compose sets `FINSIGHT_BACKUP_DIR`, `FINSIGHT_BACKUP_COPY_DIR`, `FINSIGHT_DB_PATH`, `FINSIGHT_DOCS_DIR` and
`FINSIGHT_OLLAMA_RELAY` and `FINSIGHT_EMBEDDING_MODEL_DIR` itself. Do not set them in `.env`. The other backup settings, `FINSIGHT_BACKUP_RECIPIENT`,
`FINSIGHT_BACKUP_KEEP` and `FINSIGHT_BACKUP_HOUR`, are read from `.env` as well.

## Similar shop names

Optional and off by default. When no rule matches a row, FinSight can suggest the category of a similar shop name
from a copy of the all-MiniLM-L6-v2 model that runs on this PC. It suggests only the category, never a merchant, and
you always confirm it. Nothing is downloaded by FinSight and nothing is sent. See
[Similar shop names](../README.md#similar-shop-names) in the README for what it does and its limits.

1. Make a folder on this PC and download the two files from the pinned revision (PowerShell):

   ```powershell
   New-Item -ItemType Directory -Force -Path C:\FinSight\models\all-MiniLM-L6-v2 | Out-Null
   $base = "https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
   curl.exe --fail -L -o C:\FinSight\models\all-MiniLM-L6-v2\model.onnx "$base/onnx/model.onnx"
   curl.exe --fail -L -o C:\FinSight\models\all-MiniLM-L6-v2\vocab.txt "$base/vocab.txt"
   ```

   `model.onnx` is about 90 MB. Check the files against the SHA-256 values in
   `backend/app/ingestion/embedding_model.py`:

   ```powershell
   Get-FileHash C:\FinSight\models\all-MiniLM-L6-v2\model.onnx -Algorithm SHA256
   Get-FileHash C:\FinSight\models\all-MiniLM-L6-v2\vocab.txt -Algorithm SHA256
   ```

2. Point the API at the folder. With Docker, open `.env` and add:

   ```text
   FINSIGHT_CATEGORY_MODEL_FOLDER=C:\FinSight\models\all-MiniLM-L6-v2
   ```

   Compose mounts the folder read-only at `/models`. The folder must exist: Docker does not create it.

3. Apply the change:

   ```powershell
   docker compose up -d
   ```

If the files are missing or their SHA-256 does not match, imports still work, without suggestions. The API log says
`Merchant suggestions skipped` for each import that runs without them. After you fix the files, restart the API the same way. See
[Troubleshooting](TROUBLESHOOTING.md#similar-shop-names-give-no-suggestions).

Without Docker, set `FINSIGHT_EMBEDDING_MODEL_DIR` to the same folder instead, and restart the backend.

## Phone and other devices

Keep `FINSIGHT_BIND=127.0.0.1`. Do not set it to any other address: the password and the figures would travel
without encryption, and sign-in would not survive a page reload. Browsers keep the sign-in cookie only on HTTPS,
or on `http://localhost`.

[Tailscale](https://tailscale.com) gives this PC a private HTTPS address. Devices that your tailnet's access rules
allow can open it, so keep other people off your tailnet and do not share this PC with them. FinSight stays on `127.0.0.1`, and Tailscale passes requests on to it. These steps follow Tailscale's
documentation. They have not been tried with FinSight yet.

1. Install Tailscale on this PC and on your phone. Sign in to the same Tailscale account on both.
2. Check the PC's name on the Machines page of Tailscale's admin console. The next step puts that name in a public
   list of certificates, which anyone can search. Rename the PC first if its name says something private. The list
   holds the name only: it does not let anyone in.
3. On the DNS page of the admin console, turn on MagicDNS and then HTTPS Certificates.
4. Start FinSight as usual, then run this on the PC. Use your own port if you changed `FINSIGHT_PORT`.

   ```powershell
   tailscale serve --bg 8080
   ```

5. The command prints an address that ends in `.ts.net`. Open it in the phone's browser and sign in to FinSight.

It keeps working after a restart, as long as the PC is awake and FinSight and Tailscale are running. To see what is
shared, or to stop sharing:

```powershell
tailscale serve status
tailscale serve --https=443 off
```

- Never use `tailscale funnel` with FinSight. Funnel puts the page on the public internet.
- If the phone is lost, remove it on the Machines page, and sign it out of FinSight on the Privacy page.

## Cloud review

The cloud review is off, and the API container has no way to the internet. To allow it, set these in `.env` and run
`docker compose up -d`:

```
COMPOSE_PATH_SEPARATOR=,
COMPOSE_FILE=docker-compose.yml,docker-compose.cloud.yml
FINSIGHT_CLOUD_AI_PROVIDER=gemini
FINSIGHT_CLOUD_AI_KEY=your own key
```

`FINSIGHT_CLOUD_AI_PROVIDER` is `gemini` or `openai`. `FINSIGHT_CLOUD_AI_MODEL` is optional: leave it unset to use the
default for the provider, or name a model the provider offers. Set `FINSIGHT_CLOUD_AI_KEY` to your own key. Compose
refuses to start while it is empty. The key is kept in the API container's environment, so anyone who can run
`docker inspect` on this PC can read it.

The second file does more than the review needs. It gives the whole API container internet access, including the
part that reads statement PDFs. It also lets that container reach other services on this PC directly. FinSight
itself still sends nothing until you approve a request on the Assistant page. To turn it off, remove the lines and run
`docker compose up -d` again.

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
- The web page is served over plain HTTP on `127.0.0.1`. HTTPS for other devices comes from Tailscale, and that
  setup has not been tried yet.
- The PDF reader still runs in the API container, in a separate process. It does not have its own
  container, and the separate process is not yet blocked from the network by a container.
- The resource caps are set per container in `docker-compose.yml`. The project does
  not limit the memory that Docker Desktop itself may use.
- Images built here are not published to any registry.
