# Rendering the Wan 2.2 shots on Kaggle

The `render: "video"` shots (s01, s03, s05, s06, s07, s09, s10, s11) are animated from their keyframes with **Wan 2.2 TI2V-5B** on a free Kaggle GPU. The rest of the pipeline runs locally. A shot without a clip falls back to a Ken Burns move in assembly, so this step can be skipped or done partially.

```
local: make shots-export ─► shots_job.zip ─► Kaggle dataset ─► notebook ─► wan22_clips.zip ─► local: make shots-import
```

## What it uses

| | |
| --- | --- |
| Hardware | Kaggle **GPU T4 x2** (free, 30 GPU-hours per week, 12 h max per session) |
| Model | `Wan-AI/Wan2.2-TI2V-5B-Diffusers` (Apache 2.0), downloaded fresh each session (~25 GB, a few minutes) |
| Output | 480×864 (9:16, 480p), 24 fps, up to 121 frames (~5 s) per clip |
| Sent to Kaggle | the keyframe images (AI-generated) and the text prompts in `shots_job.json`. No photos, names or audio. |

## One-time setup

1. Create a Kaggle account at <https://www.kaggle.com> and **verify your phone number** (Settings → Phone verification). Without it you get neither GPUs nor internet access in notebooks.
2. Check your GPU quota: Settings → *Quota*. One full run of 8 clips should fit comfortably in the 30 h/week.

## Each time you render

### 1. Export the job (local)

```bash
make shots-export          # or: .venv/Scripts/python.exe pipeline/shots.py export
```

This writes `outputs/shots/kaggle/shots_job.json` and **`outputs/shots/kaggle/shots_job.zip`** (the job file plus one keyframe per video shot). Shots that already have an up-to-date clip are left out; add `--all` (`python pipeline/shots.py export --all`) to re-render everything. Shots without a keyframe yet are skipped with a warning; run `make keyframes` first.

### 2. Upload the job as a Kaggle Dataset

1. Kaggle → **Datasets** → **New Dataset**.
2. Drag in `shots_job.zip`, give it a title (e.g. `wan22-shots-job`), keep it **Private**, click **Create**.
3. Re-exporting later: open the dataset → **New Version** → upload the new zip. (Kaggle usually unzips uploads; the notebook handles both unzipped and zipped.)

### 3. Import and configure the notebook

1. Kaggle → **Code** → **New Notebook** → **File → Import Notebook** → upload `notebooks/wan22_shots.ipynb`.
2. Right-hand panel → **Session options**:
   - **Accelerator: GPU T4 x2**
   - **Internet: On** (needed for `pip install` and the model download)
3. **Add Input** (right panel) → *Your Datasets* → add `wan22-shots-job`.

### 4. First run: one shot

In the first code cell set `LIMIT = 1`, then **Run All**. This catches setup problems (installs, memory, black frames) for the cost of one clip instead of eight. Expect roughly:

- install + model download: ~5–10 min
- prompt encoding: ~1–2 min
- model load per worker: a few minutes
- one clip: tens of minutes on a T4 (the manifest records the real number; note it in `EXPERIMENTS.md`)

Check the preview cell at the end: the motion should match the keyframe and look like the illustration style.

### 5. Full run

Set `LIMIT = None` and **Run All** again (the model is cached for the rest of the session). Two workers run in parallel, one per T4, each rendering half the shots. Progress prints every minute; per-worker logs are in `/kaggle/working/worker_0.log` and `worker_1.log`.

To keep a long run going after closing the tab, use **Save Version → Save & Run All (Commit)** instead: it runs in the background and keeps `/kaggle/working` as the version's output.

### 6. Download the result

Output panel (or the committed version's *Output* tab) → download **`wan22_clips.zip`**. It contains `clips/<shot_id>.mp4`, `manifest.jsonl` and the `shots_job.json` it was made from.

### 7. Import (local)

```bash
make shots-import ZIP=~/Downloads/wan22_clips.zip
# or: .venv/Scripts/python.exe pipeline/shots.py import ~/Downloads/wan22_clips.zip
make shots                 # status: which video shots now have clips
```

The import:

- copies each clip to `outputs/shots/<shot_id>-<hash8>.mp4`, where the hash covers keyframe, prompt, seed, model and settings;
- refuses **stale** clips: if the storyboard or a keyframe changed after you exported, the hash no longer matches and the clip is reported, not imported. Re-export and render those shots again;
- appends every manifest line to `runs.jsonl` (clips, model load, prompt encoding) with `latency_s`, `gpu_minutes`, `gpu`, `run_id` and `source: "kaggle"`. Importing the same zip twice doesn't duplicate lines.

`python pipeline/report_runs.py --stage shots` then shows calls, failures and GPU time.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| No GPU / no internet options | Phone verification missing (one-time setup, step 1). |
| `shots_job.json not found` | The dataset isn't attached: **Add Input** → your dataset, then re-run from the "Load the job" cell. |
| `CUDA out of memory` in a worker log | Set `OFFLOAD = True` (slower, less GPU memory). If it still fails, set `WORKERS = 1`. |
| Notebook restarts / kernel dies while workers start | CPU RAM limit: set `WORKERS = 1`. |
| A clip fails with `black or NaN frames (fp16 overflow?)` | T4 has no fast bfloat16, so the transformer runs in float16, which can overflow. Try a different `seed` for that shot in `storyboard.json`, re-export, render again. Log it in `FAILURES.md`. |
| Disk full | Model weights must go to `/tmp` (the notebook sets `HF_HOME=/tmp/hf`); `/kaggle/working` is limited to ~20 GB. |
| Import says *stale* | The storyboard/keyframe changed after export. `make shots-export`, upload a new dataset version, render those shots. |
| Clips are shorter than the shot | Expected: clips are capped at ~5 s (Wan 2.2's training length). Assembly fills the rest. |

## Notes

- The notebook takes **all generation settings from `shots_job.json`** (set in `pipeline/shots.py` → `SETTINGS`). Change them there, not in the notebook, or the cache hashes won't describe what was rendered.
- Seeds are applied with a CPU random generator, so the same job gives the same starting noise on any GPU.
- 480p is a speed/memory compromise for T4s. The 16:9 export crops these clips, so landscape video shots will be soft (see `ARCHITECTURE.md`).
