# Kaggle GPU pilot

Measures two things on a Kaggle GPU:

1. Seconds per eval question for the local assistant model (`qwen3.5:2b`, stock Ollama).
2. Whether converting `Qwen/Qwen3.5-2B` from Hugging Face to GGUF (q8_0) and importing it
   into Ollama keeps the eval results. The same eval runs on both models and the pass/fail
   verdicts are compared record by record.

## Files

- `build_bundle.py`: stdlib-only builder. `bundle` copies `app/`, `finetune/`, `scripts/`,
  `pyproject.toml`, `uv.lock`, `.python-version` into `kaggle_out/bundle/` after a secret scan.
  `data` copies `finetune_data/d1/` (dataset plus ledgers) into `kaggle_out/d1/`. Symlinks are
  never copied. The data mode uses an allow-list (see below).
- `pilot/pilot.py`: Kaggle script kernel. Installs uv and Python 3.12, installs and starts
  Ollama, pulls `qwen3.5:2b`, runs the stock eval, converts and imports the round-trip model
  as `finsight-roundtrip`, runs the same eval on it, and writes `pilot/summary.json`.
- `pilot/kernel-metadata.json`: kernel id `pavanmasani/finsight-pilot`, private, GPU and
  internet on, mounting the two private datasets.

## Rebuild and upload (run from `backend/`)

```sh
uv run python -m finetune.build_dataset --out finetune_data/d1 --seed 7
uv run python kaggle/build_bundle.py bundle
uv run python kaggle/build_bundle.py data
```

### Data upload rules

`build_bundle.py data` refuses to copy anything unless every rule holds. A refusal prints the
reason to stderr, exits 1, and leaves `kaggle_out/d1/` untouched.

- `manifest.json` exists, is valid JSON, and has `"synthetic": true`.
- `"holdout"` is `false`. A sealed holdout (`"holdout": true`, or no `holdout` key) is refused.
- `HOLDOUT_DO_NOT_TRAIN` is refused, unless `--allow-holdout` is given.
- Only these files may be uploaded: `manifest.json`, `*.jsonl` at the dataset root, `ledgers/*.db`,
  and `HOLDOUT_DO_NOT_TRAIN` (with `--allow-holdout` only). Any other file, such as `.env`, `*.pem`,
  `*.csv`, or a folder other than `ledgers/`, is refused and listed by its relative path.
- No `.db` or `.sqlite` file may sit outside `ledgers/`, even with `--allow-holdout`.

`--allow-holdout` is for eval-only uploads of a sealed holdout. It is valid only with `data`
(`bundle` rejects it). Never use it for a dataset that will be trained on.

```sh
uv run python kaggle/build_bundle.py data                    # normal synthetic dataset
uv run python kaggle/build_bundle.py data --allow-holdout    # sealed holdout, eval-only
```

Create the private datasets the first time, then publish new versions after a rebuild:

```sh
kaggle datasets create -p kaggle_out/bundle --dir-mode zip      # first time only
kaggle datasets create -p kaggle_out/d1 --dir-mode zip          # first time only
kaggle datasets version -p kaggle_out/bundle -m "<message>" --dir-mode zip
kaggle datasets version -p kaggle_out/d1 -m "<message>" --dir-mode zip
```

On Windows the Kaggle CLI needs a Windows-style absolute `-p` path (for example
`'C:\...\backend\kaggle_out\d1'`); forward-slash relative paths fail in zip mode.

Never use `--public`. Never print or commit anything from `~/.kaggle`.

## Run

```sh
kaggle kernels push -p kaggle/pilot
kaggle kernels status pavanmasani/finsight-pilot          # poll no more than every 2 minutes
kaggle kernels output pavanmasani/finsight-pilot -p kaggle_out/pilot_output
```

Then read `kaggle_out/pilot_output/pilot/summary.json` (or the file in the output folder).
A run that exceeds 3 hours is reported as stalled.

## Outputs

`summary.json` holds the Ollama version, the GPU name, each stage's `ok` or `failed: <error>`
status, and per run: records evaluated, errors, pass rate per mode, total seconds, and mean and
p90 seconds per record per mode. The agreement block lists the share of matching verdicts and
the differing `mode` and `id` pairs. It contains no answer text and no ledger figures.
