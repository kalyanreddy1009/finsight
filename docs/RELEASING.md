# Releasing FinSight

This guide describes how a release is cut by hand. Read the whole guide first.

Current state:

- There is no automated release. This branch has no `.github/` folder. A test workflow exists on the
  `ci/github-tests` branch, and it is not merged into `main` yet.
- 1.0.0 is the first release. It is a tag in this repository, not a published package.
- Docker images are built on the local PC only. They are not published to any registry.
- Every step marked **Owner decision** needs the owner's go-ahead first: merging into `main`,
  creating a tag, pushing anything, and publishing images. Do not do these steps on your own.

The commands below are written for PowerShell, run from the project root unless a step says otherwise.

## Version numbers

The version is written in two files. They must hold the same value before a release:

| File | Current value | Field |
|---|---|---|
| `backend/pyproject.toml` | `1.0.0` | `version` under `[project]` |
| `web/package.json` | `1.0.0` | `"version"` |

For a new release, choose the next version and set both files to it. `backend/uv.lock` and
`web/package-lock.json` name the version too. Then check:

```powershell
Select-String -Path backend\pyproject.toml -Pattern '^version'
Select-String -Path web\package.json -Pattern '"version"'
```

Both lines must show the same number. Keep the tag as `v` plus that number, for example `v1.0.0`.

Use the version in the changelog too. Move the entries under `## [Unreleased]` in `CHANGELOG.md`
under a new heading `## [1.0.0] - YYYY-MM-DD`, with the date of the release, and start a fresh
empty `## [Unreleased]` above it.

## Pre-release checklist

Run each command and record the result. A step that fails stops the release until it is fixed.

1. **Working tree is clean and on the release branch.**

   ```powershell
   git status --short
   git branch --show-current
   ```

   Expect no output from `git status --short`.

2. **Backend tests.** From `backend/`:

   ```powershell
   cd backend
   uv run pytest -q
   ```

3. **Backend lint and format.** From `backend/`:

   ```powershell
   uv run ruff check .
   uv run ruff format --check
   ```

   `ruff format --check` still names a few older files that were never formatted. No new file may be added to that
   list.

4. **Web type check, lint and tests.** From `web/`:

   ```powershell
   cd ..\web
   npm run typecheck
   npm run lint
   npm test
   ```

5. **Web build.** From `web/`:

   ```powershell
   npm run build
   ```

   This writes the build to `web/dist/`. The build type-checks first.

6. **Docker build.** From the project root. Needs a `.env` file (see [DOCKER.md](DOCKER.md)):

   ```powershell
   cd ..
   docker compose build
   ```

7. **Practice restore.** Take a fresh backup and restore it into a practice folder. Follow the
   steps in [BACKUPS.md](BACKUPS.md#practice-a-restore). Use the real file name from the backup
   folder. Delete the practice folder when it is done.

8. **Secret scan.** Nothing secret may be in the tracked files. The first command lists tracked files
   that look like local data or keys, and should print only `backups/.gitkeep`:

   ```powershell
   git ls-files | Select-String -Pattern '\.env$|\.db$|\.db-wal$|\.db-shm$|\.age$|\.tar\.age$|docs_store/|backups/|\.key$'
   git grep -nE "FINSIGHT_(JWT_SECRET|MASTER_KEY|SETUP_TOKEN|DB_KEY)=[^[:space:]]+"
   git grep -nE "AGE-SECRET-KEY-"
   ```

   The second command should print only the placeholder lines in `README.md`. The third should print only
   the code, tests and guide that name the prefix, never a full key. If a command prints anything else, stop. Remove the file from the index with `git rm --cached <file>`, rotate the
   secret, and check the history before going on.

9. **Changelog and version are updated.** See the version numbers and the changelog steps above.

## Merge, tag and check

Each step below is marked where the owner must agree.

1. **Owner decision: merge into `main`.** Merge the release branch into `main`. Do not merge with
   failing checks.

   ```powershell
   git switch main
   git merge --no-ff <release-branch>
   ```

2. **Owner decision: create the tag.** Tag the merge commit with an annotated tag:

   ```powershell
   git tag -a v1.0.0 -m "FinSight 1.0.0"
   git show --stat v1.0.0
   ```

3. **Owner decision: push.** Push the branch and the tag:

   ```powershell
   git push origin main
   git push origin v1.0.0
   ```

4. **Owner decision: publish images.** Nothing in this repository publishes images. If images are
   ever published, that is a separate decision and is not part of this procedure.

5. **Check the release.** Confirm the tag points at the merge commit and that the version files
   match the tag:

   ```powershell
   git rev-parse 'v1.0.0^{commit}'
   git rev-parse HEAD
   git ls-remote --tags origin v1.0.0
   ```

   The first two commands must print the same hash. The third must print the tag's hash.

## What must never be in a release

Never commit, tag or publish any of these:

- `.env`, or any file with real values for `FINSIGHT_JWT_SECRET`, `FINSIGHT_MASTER_KEY`,
  `FINSIGHT_SETUP_TOKEN` or `FINSIGHT_DB_KEY`.
- Databases: `*.db`, `*.db-wal`, `*.db-shm`.
- Stored statement files and the `docs_store/` folder.
- Backups: `*.tar.age`, and anything in the `backups/` folder except `.gitkeep`.
- Keys: age identity files (`AGE-SECRET-KEY-...`), the `master.key` file, and any private key.
- Real bank statements, CSV exports or PDFs. The statement test data must be synthetic.
- Built output and caches that were not meant for the repository, such as `web/dist/` and
  `.venv/`. They are ignored by `.gitignore`, so check that they stay ignored.

`.gitignore` covers most of these. It is a backstop, not a check: step 8 of the checklist is the
check.

## Undo a release

Undo depends on how far the release got.

- **Before the tag is pushed.** Delete the local tag and reset the merge if it is not pushed:

  ```powershell
  git tag -d v1.0.0
  git switch main
  git reset --hard HEAD~1
  ```

  Only run `git reset --hard` when `HEAD` is the merge commit you created. This discards
  uncommitted work.

- **After the tag is pushed.** Do not move or reuse a published tag. Owner decision: delete the
  remote tag, then fix the problem and release a new version number.

  ```powershell
  git push origin --delete v1.0.0
  git tag -d v1.0.0
  ```

  Never move `v1.0.0` to a new commit. Ship a fix as the next version.

- **Owner decision: a revert on `main`.** If the merge is already on `main`, prefer a revert commit
  over a history rewrite:

  ```powershell
  git revert -m 1 <merge-commit>
  ```

Undoing a release does not remove the data on your own PC. Data lives in the database and the
statement folder, which are not part of the repository.

## What an automated workflow would still need

The workflow file `.github/workflows/tests.yml` is on the `ci/github-tests` branch only. Its jobs are:

- **Server**: `uv sync --locked`, then `uv run ruff check .` and `uv run pytest` over the test files, split into three
  parallel parts, on Ubuntu.
- **Web**: `npm ci`, `npm run lint`, `npm test` and `npm run build`, on Node 26.
- **Versions and secrets**: checks that `backend/pyproject.toml` and `web/package.json` hold the same version, and
  scans tracked files for private key and token patterns.
- **Docker images build**: `docker build backend` and `docker build web`.

Before it runs on `main`, these things would have to exist:

- Merging the `ci/github-tests` branch, which is an owner decision. The roadmap lists CI as still open in
  [ROADMAP.md](ROADMAP.md).
- A rule that the two version numbers match, checked in CI.
- A secret scan step in CI, in place of the manual step 8.
- A decision on whether images are published, and where. None is made.
- Repository settings that let the workflow tag and push only when the owner has approved.
- A changelog step that is either manual or generated from the commits. Today it is manual.
- A tested restore step. Practice restores are manual, and Docker is tested on Windows only.

Until these exist, the steps above are done by hand.
