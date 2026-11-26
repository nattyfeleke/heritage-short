# Sunday Can Wait

A 60–90 second family short, narrated in **Amharic** with English subtitles, about surprising my mom on her birthday. It is made end to end by an AI pipeline:

- **Narration:** Gemini TTS, one clip per shot.
- **Keyframes:** illustrated, from FLUX.2 on Cloudflare Workers AI, with a reference portrait per character for consistency.
- **Motion and music (optional):** Wan 2.2 clips rendered on Kaggle, and ACE-Step music generated on Colab.
- **Assembly:** FFmpeg puts it all together with crossfades, ducked music, burned-in subtitles and an Amharic end card.

It produces a **9:16** phone version (the main one) and a **16:9** version.

`storyboard.json` is the single source of truth for every stage.
- `ARCHITECTURE.md`: how the stages fit together.
- `COSTS.md`: what it used and costs.
- `ETHICS.md`: consent and data handling.
- `DESIGN.md`: the creative intent.

## Run it (one command)

```bash
make film
```

→ `outputs/final/film_9x16.mp4` (1080×1920), `outputs/final/film_16x9.mp4` (1920×1080), `outputs/final/film.en.srt`

`make film` creates the Python environment, validates the storyboard, and runs narration → keyframes → shots → music → assemble. Everything is cached, so re-running continues where a previous run stopped and only rebuilds what changed. A missing Wan clip, keyframe or music never blocks the film: it falls back to a Ken Burns move, a placeholder card, or no music.

## New teammate: first hour

Five steps, in order. The one command is **`make film`**, and the one file you edit is **`storyboard.json`** (JSON, in the repo root).

1. **Install the tools and keys** (see [Setup](#setup)): git (Git Bash on Windows), GNU make, uv; then `cp .env.example .env` and add `GEMINI_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`.
2. **Check the keys:** `make smoke` (one call to each service), then `make validate` (checks `storyboard.json` against `schema/storyboard.schema.json`).
3. **Build the film:** `make film` → `outputs/final/film_9x16.mp4`. Re-run it any time; it only redoes what changed and prints how many calls were new vs cached.
4. **Read the contract:** open `storyboard.json`. Every shot has `id`, `duration_s`, `image_prompt`, `narration_native` (Amharic, what the voice says) and `narration_en` (the subtitle). Then read `ARCHITECTURE.md` for how each stage turns it into files.
5. **Make one change:** edit one shot's `narration_en` or `image_prompt`, run `make film` again and check the summary: only that shot should show a new call. [Regenerate one shot](#regenerate-one-shot) has the details.

Before showing anything: read `ETHICS.md` (no real names, photos or places go to any model) and never commit `.env`.

## Setup

### 1. Tools

| Tool | Install |
| --- | --- |
| git | <https://git-scm.com> (on Windows this also gives you **Git Bash**: run every command in this README there, not in PowerShell/cmd) |
| GNU make | macOS/Linux: preinstalled. Windows: `winget install ezwinports.make`, then open a new terminal. TODO: only GnuWin32 make 3.81 has been tested on Windows |
| uv | <https://docs.astral.sh/uv/getting-started/installation/> |

Python 3.11, all Python packages and FFmpeg are installed by `make` (FFmpeg comes with the `imageio-ffmpeg` package). The fonts are in `assets/fonts/`.

```bash
git clone <this repo> && cd heritage-short
cp .env.example .env      # then fill it in (below). .env is git-ignored: never commit it.
```

### 2. Gemini (narration)

1. Create an API key at <https://aistudio.google.com/apikey>.
2. Put it in `.env` as `GEMINI_API_KEY=...`.

**Free tier limit:** the TTS model allows **10 requests per day per project** (observed 2026-11-26; TODO: check the current limit at <https://ai.google.dev/gemini-api/docs/rate-limits>). The film needs 11 clips, so on a fresh free key the first run stops with "daily quota exhausted". Run `make film` again after the reset (it continues from the cache), or use a key with billing enabled.

### 3. Cloudflare Workers AI (keyframes)

1. In the Cloudflare dashboard, go to **AI → Workers AI → Use REST API**.
2. Copy your **Account ID**, and create an API token with **Workers AI** permissions (TODO: confirm the exact button/permission names in the current dashboard).
3. Put them in `.env` as `CLOUDFLARE_ACCOUNT_ID=...` and `CLOUDFLARE_API_TOKEN=...`.

**Free tier limit:** 10,000 neurons per day, which ran out after about 13 FLUX.2 images on 2026-11-26. The whole film is 3 portraits + 11 keyframes = 14 images, so a full set can take two days on the free tier. Missing keyframes become placeholder cards until the next `make keyframes` after 00:00 UTC.

### 4. Kaggle (optional: Wan 2.2 motion)

1. Create a Kaggle account and **verify your phone number** (needed for GPUs and internet in notebooks).
2. Then:
   ```bash
   make shots-export                          # -> outputs/shots/kaggle/shots_job.zip
   # upload it as a private Kaggle Dataset, run notebooks/wan22_shots.ipynb on "GPU T4 x2",
   # download wan22_clips.zip from the notebook's Output
   make shots-import ZIP=path/to/wan22_clips.zip
   ```

Full walkthrough and troubleshooting: `docs/kaggle.md`. The notebook hasn't been run on Kaggle yet: TODO, check the first run with `LIMIT = 1`.

### 5. Colab (optional: ACE-Step music)

1. Open <https://colab.research.google.com>, then **File → Upload notebook** → `notebooks/acestep_music.ipynb`.
2. **Runtime → Change runtime type → T4 GPU**, then **Run all**, and upload `storyboard.json` when asked. Free Colab GPUs depend on availability.
3. Then:
   ```bash
   make music-import ZIP=path/to/acestep_music.zip   # prints the candidate names
   ```
4. Listen in `outputs/music/`, then set `storyboard.json` → `music.chosen_candidate` to one of the printed names (e.g. `"candidate_2-1a2b3c4d"`).

The notebook hasn't been run on Colab yet (TODO).

After importing clips or music, run `make film` (or `make assemble`) again: only the affected parts are rebuilt.

## Regenerate one shot

Scripts run inside the project environment: `.venv/Scripts/python.exe` on Windows, `.venv/bin/python` on macOS/Linux (or `source .venv/Scripts/activate` first). Examples use shot `s05`.

| I want to… | Do this |
| --- | --- |
| Change the narration line | Edit `shots[s05].narration_native` → `make narration` (only s05 is regenerated: its cache key is the text) |
| Get a new take of the same line | Delete `outputs/narration/s05-*.wav` → `python pipeline/narration.py s05` (TTS has no seed, so each call differs) |
| Change the picture | Edit `image_prompt` (or `framing`) → `python pipeline/keyframes.py s05` |
| Re-roll the picture with the same prompt | Add `"seed": 12345` (any new number) to shot s05 → `python pipeline/keyframes.py s05`. The Wan clip uses the same seed |
| Change a character everywhere | Edit its `description` → `make keyframes` re-renders that character's portrait and only the shots it appears in |
| Fix the 16:9 framing | Add `"crop_focus_y": 0.5` (0 = top, 1 = bottom; default 0.4; s10 and s11 use 0.5, see EXPERIMENTS E-008) to the shot → `python pipeline/keyframes.py sheet` (no model calls) and check `outputs/keyframes/contact_sheet_16x9.jpg` |
| Re-render the Wan clip | After changing the keyframe or `motion_prompt`: `make shots-export` (only shots without an up-to-date clip are exported), render on Kaggle (or set `ONLY = ["s05"]` in the notebook), `make shots-import ZIP=…` |
| Rebuild the film | `make assemble`: only s05's segments and the final encodes are redone |

Shot ids, prompts and durations are in `storyboard.json`; `make validate` checks it after editing.

## What it costs

Everything so far ran on free tiers: **$0 paid**. `make costs` regenerates `COSTS.md` from `runs.jsonl`, with per-stage calls, latency and GPU-minutes, plus what the same usage would cost at paid list prices. As of the last run:

| | Usage | List-price equivalent |
| --- | --- | --- |
| FLUX.2 keyframes | 26 images | $0.81 – $1.28 at Cloudflare's published per-tile rate ($0.22 at the rate the free quota actually ran out) |
| Gemini TTS | 24 successful calls, ≤ 301 s of audio | $0.01 – $0.07 ($9 per 1M audio tokens, 25 tokens/s) |
| Wan 2.2 / ACE-Step | 0 GPU-minutes (no Kaggle/Colab runs imported yet) | $0 so far; $0.35 per T4 GPU-hour |

One finished film from scratch would be about **$0.46 – $0.71** at list prices, plus $0.35 per T4 GPU-hour for Wan/ACE-Step. Unit prices and their sources (checked 2026-11-26) live in `pricing.json`.

## Other commands

| Command | Does |
| --- | --- |
| `make validate` | Check `storyboard.json` against the schema |
| `make smoke` | One call each to Gemini text, Gemini TTS and Cloudflare FLUX (checks your keys) |
| `make radio` | Narration over a quiet tone on black → `outputs/radio_cut.mp4` (for story/pacing tests) |
| `make keyframes` | Reference portraits, keyframes and contact sheets |
| `make shots` / `make music` | Status of Wan clips / music candidates |
| `make report` | Calls, cache hits, failures and latency per stage |
| `make costs` | Regenerate `COSTS.md` |
| `make loudness` | Measure the delivered films: −14 LUFS ±1 and true peak ≤ −1.5 dBTP (also runs at the end of `make film`) |
| `make clean-cache` | Delete `outputs/` (everything regenerates, using quota again) |

## Layout

```
storyboard.json   the film: shots, narration, prompts, seeds, choices (the contract)
schema/           storyboard.schema.json
pipeline/         one script per stage + common.py (logging, cache, retries)
notebooks/        Kaggle (Wan 2.2) and Colab (ACE-Step) notebooks
docs/kaggle.md    step-by-step Kaggle instructions
assets/fonts/     Noto Sans + Noto Sans Ethiopic (SIL OFL)
experiments/      scripts for local experiments (EXPERIMENTS.md)
pricing.json      unit prices for COSTS.md
runs.jsonl        one line per model call (committed; prompts and timings, no secrets)
outputs/          everything generated (git-ignored)
```
