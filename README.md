# Sunday Can Wait

A 60–90 s family short in Amharic, made with an AI pipeline: Gemini TTS narration, FLUX keyframes, optional Wan 2.2 motion and ACE-Step music, assembled with FFmpeg into a 9:16 (phone) and a 16:9 film with burned-in English subtitles.

`storyboard.json` is the only contract between stages. See `ARCHITECTURE.md` for how it fits together, `ETHICS.md` for consent and data handling.

## Setup

You need **git**, **GNU make**, **uv**, and two API keys. Python 3.11, all Python packages and FFmpeg are installed by `make` itself (FFmpeg comes from the `imageio-ffmpeg` wheel), and the fonts are in the repo.

1. **Tools**
   - **uv**: <https://docs.astral.sh/uv/getting-started/installation/>
     (Windows PowerShell: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`; macOS/Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`)
   - **GNU make**: preinstalled on macOS/Linux. Windows: `winget install ezwinports.make`, then open a new terminal.
   - **Windows only:** run every command below in **Git Bash** (comes with Git for Windows), not PowerShell or cmd.
2. **Clone and add your keys**
   ```bash
   git clone <this repo> sunday-can-wait && cd sunday-can-wait
   cp .env.example .env
   ```
   Fill in `.env`:
   - `GEMINI_API_KEY`: <https://aistudio.google.com/apikey>
   - `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN`: Cloudflare dashboard → AI → Workers AI → *Use REST API* (token needs the *Workers AI* permission)

   `.env` is git-ignored; never commit it.
3. **Build the film**
   ```bash
   make film
   ```
   → `outputs/final/film_9x16.mp4`, `outputs/final/film_16x9.mp4`, `outputs/final/film.en.srt`

That's all. `make film` runs: setup (venv + packages) → validate storyboard → narration → keyframes → shots → music → assemble.

## What to expect on the first run

| Stage | Calls | Notes |
| --- | --- | --- |
| narration | 11 × Gemini TTS | **The Gemini TTS free tier allows only 10 requests per day per project**, so on a fresh free key the first run stops after 10 clips with "daily quota exhausted": run `make film` again after the reset (it continues from the cache), or use a key with billing enabled. Per-minute limits are handled automatically (it waits and retries). |
| keyframes | 14 × Cloudflare FLUX.2 | 3 reference portraits + 11 shots ≈ the whole free daily allocation (10,000 neurons). If it runs out, the film is still built with placeholder cards for missing shots; run `make keyframes` again after 00:00 UTC. |
| shots / music | none | Rendered on Kaggle / Colab (below); without them the film uses Ken Burns moves and no music. |
| assemble | none (local FFmpeg) | ~10 min the first time on a laptop CPU; later runs only rebuild what changed (a no-op takes seconds). |

Everything is cached under `outputs/` by a hash of its inputs, so re-running `make film` after a failure picks up where it stopped. Every model call is logged to `runs.jsonl`; `make report` summarises it.

## Optional: motion and music (free GPUs)

- **Wan 2.2 clips** (Kaggle 2× T4): `make shots-export`, run `notebooks/wan22_shots.ipynb`, then `make shots-import ZIP=…`. Step by step: `docs/kaggle.md`.
- **ACE-Step music** (Colab T4): run `notebooks/acestep_music.ipynb`, then `make music-import ZIP=…`, listen in `outputs/music/`, and set `music.chosen_candidate` in `storyboard.json`.

Then `make film` again: only the affected parts are rebuilt.

## Other targets

| Command | Does |
| --- | --- |
| `make validate` | Check `storyboard.json` against the schema |
| `make smoke` | One call each to Gemini text, Gemini TTS and Cloudflare FLUX (checks your keys) |
| `make radio` | Narration over a quiet tone on black → `outputs/radio_cut.mp4` (for story/pacing tests) |
| `make keyframes` | Reference portraits + keyframes + contact sheets in `outputs/keyframes/` |
| `make shots` / `make music` | Status of imported Wan clips / music candidates |
| `make report` | Calls, cache hits, failures and latency per stage from `runs.jsonl` |
| `make clean-cache` | Delete `outputs/` (everything regenerates) |

## Repo layout

```
pipeline/     one script per stage + common.py (logging, cache, retries)
schema/       storyboard.schema.json
notebooks/    Kaggle (Wan 2.2) and Colab (ACE-Step) notebooks
assets/fonts/ Noto Sans + Noto Sans Ethiopic (OFL) for subtitles and the Amharic end card
docs/         kaggle.md
outputs/      generated, git-ignored
runs.jsonl    log of every model call (committed; contains prompts, no secrets)
```
