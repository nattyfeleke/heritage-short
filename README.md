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
| Fix the 16:9 framing | Add `"crop_focus_y": 0.3` (0 = top, 1 = bottom) to the shot → `python pipeline/keyframes.py sheet` (no model calls) and check `outputs/keyframes/contact_sheet_16x9.jpg` |
| Re-render the Wan clip | After changing the keyframe or `motion_prompt`: `make shots-export` (only shots without an up-to-date clip are exported), render on Kaggle (or set `ONLY = ["s05"]` in the notebook), `make shots-import ZIP=…` |
| Rebuild the film | `make assemble`: only s05's segments and the final encodes are redone |

Shot ids, prompts and durations are in `storyboard.json`; `make validate` checks it after editing.

## What it costs

Everything so far ran on free tiers: **$0 paid**. `make costs` regenerates `COSTS.md` from `runs.jsonl`, with per-stage calls, latency and GPU-minutes, plus what the same usage would cost at paid list prices. As of the last run:

| | Usage | List-price equivalent |
| --- | --- | --- |
| FLUX.2 keyframes | 26 images | ≈ $0.22 (from an observed neurons/image estimate; TODO: verify in `pricing.json`) |
| Gemini TTS | 23 successful calls | TODO: fill in the TTS price in `pricing.json` |
| Wan 2.2 / ACE-Step | 0 GPU-minutes (no Kaggle/Colab runs imported yet) | TODO after the first runs |

Unit prices live in `pricing.json`; entries marked TODO need a value from the linked pricing page.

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
| `make clean-cache` | Delete `outputs/` (everything regenerates, using quota again) |

## Layout

```
storyboard.json   the film: shots, narration, prompts, seeds, choices (the contract)
schema/           storyboard.schema.json
pipeline/         one script per stage + common.py (logging, cache, retries)
notebooks/        Kaggle (Wan 2.2) and Colab (ACE-Step) notebooks
docs/kaggle.md    step-by-step Kaggle instructions
assets/fonts/     Noto Sans + Noto Sans Ethiopic (SIL OFL)
pricing.json      unit prices for COSTS.md
runs.jsonl        one line per model call (committed; prompts and timings, no secrets)
outputs/          everything generated (git-ignored)
```
