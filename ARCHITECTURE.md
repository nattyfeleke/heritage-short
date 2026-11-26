# ARCHITECTURE

## Overview

```mermaid
flowchart LR
    SB[("storyboard.json<br/>(contract)")] -->|validate vs schema| V{{validate}}
    V --> N[narration<br/>Gemini TTS]
    V --> K[keyframes<br/>Cloudflare FLUX.2]
    N -->|fitted shot timings| A
    N --> R[radio<br/>radio_cut.mp4]
    K --> K169[16:9 crops<br/>local, no calls]
    K -->|shots.py export| KJ[/shots_job.zip/]
    KJ --> KG[[Kaggle 2×T4<br/>wan22_shots.ipynb]]
    KG --> KZ[/wan22_clips.zip/]
    KZ -->|shots.py import| S[shots<br/>Wan 2.2 clips]
    SB -->|music.prompt, bpm| CL[[Colab T4<br/>acestep_music.ipynb]]
    CL --> MZ[/acestep_music.zip/]
    MZ -->|music.py import| M[music<br/>candidates]
    K --> A[assemble<br/>FFmpeg]
    K169 --> A
    S -. optional .-> A
    M -. if chosen .-> A
    A --> F9[film_9x16.mp4]
    A --> F16[film_16x9.mp4]
    A --> SRT[film.en.srt]
```

`make film` runs: setup → validate → narration → keyframes (failure ignored) → shots (status only) → music (status only) → assemble. Kaggle and Colab are manual round trips (export → notebook → import); `make film` never waits on them.

## Stages

| Stage | Script | Model / tool | Where it runs | Output |
| --- | --- | --- | --- | --- |
| validate | `pipeline/validate.py` | jsonschema | local | (exit code) |
| narration | `pipeline/narration.py` | `gemini-3.8-flash-tts`, voice from `storyboard.voice` | Gemini API | `outputs/narration/<shot>-<hash8>.wav`, `timing.json` |
| radio | `pipeline/radio.py` | FFmpeg | local | `outputs/radio_cut.mp4` |
| keyframes | `pipeline/keyframes.py` | `@cf/black-forest-labs/flux-2-dev` | Cloudflare Workers AI | `outputs/refs/<character>-<hash8>.png`, `outputs/keyframes/<shot>-<hash8>.png`, contact sheets, `outputs/keyframes_16x9/` |
| shots | `pipeline/shots.py` | Wan 2.2 TI2V-5B (diffusers) | Kaggle 2× T4 | `outputs/shots/<shot>-<hash8>.mp4` |
| music | `pipeline/music.py` | ACE-Step 1.5 (turbo DiT + 1.7B LM) | Colab T4 | `outputs/music/candidate_<n>-<hash8>.wav` |
| assemble | `pipeline/assemble.py` | FFmpeg (bundled by `imageio-ffmpeg`) | local | `outputs/final/film_9x16.mp4`, `film_16x9.mp4`, `film.en.srt` |

Shared code is in `pipeline/common.py`: env/secrets, storyboard validation, `runs.jsonl` logging, cache paths, HTTP with retries, Gemini/Cloudflare helpers, FFmpeg lookup, crop maths, and remote-manifest import.

## The storyboard contract

- `storyboard.json` is the only thing stages share. It is validated against `schema/storyboard.schema.json` before every stage, and a stage exits on any error.
- Stages never pass data through side files. A later stage **recomputes** where an earlier stage's output must be from the storyboard, using the same function that wrote it:
  - `narration.narration_path`, `narration.shot_timings`
  - `keyframes.keyframe_path`, `keyframes.landscape_path`
  - `shots.shot_clip_path`
  - `music.music_path`
- Human choices also go into the storyboard rather than a side file:
  - **Music:** `music.chosen_candidate` names the exact file stem, e.g. `candidate_2-1a2b3c4d`.
  - **Narration voice:** `voice.voice_name`.
  - **16:9 framing:** per-shot `crop_focus_y`.
  - **Re-rolls:** per-shot `seed`.
- `outputs/narration/timing.json` and the contact sheets are for people to read; no stage reads them.

## Cache keys

Every generated file is named `<id>-<hash8>.<ext>`, where hash8 is the first 8 hex characters of the sha256 of the canonical JSON (`common.input_hash`) of **only the inputs that affect that output**. If the file exists, the call is skipped (logged with `cache_hit: true` for model calls). Changing anything in a key produces a new name, so stale files are never reused and old ones stay on disk until deleted.

| Output | Key (what is hashed) |
| --- | --- |
| Narration clip | `narration_native` text, voice name, TTS model, `prompt_format` |
| Reference portrait | model, character seed, prompt (character description + `style_block`), width, height, steps |
| Keyframe | model, shot seed, prompt (framing + `image_prompt` + descriptions of the shot's characters + `style_block`), width, height, steps, **file names of the attached reference portraits** (so a changed character re-renders only its shots) |
| 16:9 crop | source keyframe file name, `crop_focus_y`, output size |
| Wan clip | keyframe file name, prompt (`motion_prompt` + `image_prompt` + `style_block`), negative prompt, seed, frame count, model id, width, height, fps, steps, guidance, dtype (all set in `shots.SETTINGS`) |
| Music candidate | prompt, bpm, duration, DiT model, LM model, LM thinking, steps, shift, instrumental, seed (as recorded in the Colab manifest) |
| Assemble: shot segment | format, kind (video / still / placeholder), source file name, the full FFmpeg filter string (duration, zoom, crop), code `VERSION` |
| Assemble: end card | format, wrapped lines + sizes + colours, duration, font file, code version |
| Assemble: audio mix | narration clip names + start offsets, total length, music file name, bed level, ducking and loudness settings |
| Final film | names of all segments + mix, hash of the subtitle file, crossfade length, total length, stored in `outputs/assemble/stamps/film_<fmt>.json`, since the output name is fixed |

Not cached: `smoke` (always calls, so latency is real), `radio` (FFmpeg only, a few seconds).

Seeds: per shot, `shots[].seed` if set, else the seed of the shot's first character, else a stable number derived from the shot id. The same seed is used for the keyframe and for its Wan clip.

## Logging

- Every model call appends one line to `runs.jsonl` (`common.run_model`) with: timestamp, stage, shot_id, model, params, seed, latency_s, cost_usd, status (`ok` / `retry` / `failed`), cache_hit, error, attempt.
- **Remote runs:** Kaggle and Colab write the same fields into `manifest.jsonl`, plus `gpu_minutes`, `gpu`, `run_id` and `worker`. `import` appends those lines with `source` and `remote_timestamp`, and skips lines already logged, so importing a zip twice is harmless.
- **Not logged:** local FFmpeg/Pillow work makes no model calls.
- **Reports:** `make report` prints a summary; `make costs` writes `COSTS.md`.

## Retries and quota handling

| Condition | Behaviour |
| --- | --- |
| HTTP 429 (per-minute) or 5xx | Up to 3 attempts, backoff 2 s → 4 s (+ jitter), or the server's `Retry-After` / Gemini `retryDelay` (capped at 60 s) |
| Timeout, DNS failure, dropped connection | Up to 3 attempts, backoff 10 s → 20 s |
| Daily quota: Cloudflare code 4006, Gemini `*PerDay*` quota, or any `retryDelay` > 10 min | `QuotaExhausted`: no retry; the stage stops at the first one and lists what's missing. Finished outputs stay cached; re-run after the reset |
| Other 4xx (bad request, auth) | Fails immediately (`FatalError`), logged |

Every failed attempt is logged. Inside a stage, one failed shot doesn't stop the others (except on quota exhaustion), and the stage exits non-zero listing the failures.

## Fallbacks

| Missing | What happens |
| --- | --- |
| Wan clip for a `render: "video"` shot | Ken Burns move on the keyframe |
| Keyframe | Labelled "keyframe missing" placeholder card; `make film` still produces a film |
| Wan clip shorter than the shot (clips cap at ~5 s) | Slowed down up to 1.5×, then the last frame is held |
| Narration longer than `duration_s − 0.5` | The shot is extended to clip + 0.5 s and a warning printed; narration is never cut |
| Music not chosen / file missing | Narration-only mix, warning |
| Keyframes stage fails (e.g. quota) | Ignored by `make film`; assemble uses what exists |
| Narration stage fails | `make film` stops: there is no film without the voice |
| `storyboard.voice.voice_name` is "TODO" | Falls back to `GEMINI_TTS_VOICE` (default `Kore`) with a warning |

## Kaggle (Wan 2.2) export / import

Details for users: `docs/kaggle.md`.

1. `shots.py export` → `outputs/shots/kaggle/shots_job.json` + `shots_job.zip`.
   - **Contents:** one entry per `render: "video"` shot that has a keyframe and no up-to-date clip, holding the keyframe file, composed prompt, seed, frame count and `input_hash`, plus `settings` (resolution, fps, steps, guidance, dtype, negative prompt).
   - **Single source:** `shots.SETTINGS` decides all of these; the notebook only executes the job.
2. Run `notebooks/wan22_shots.ipynb` on Kaggle.
   - **Prompts:** encodes all prompts once with the umT5 text encoder in fp32, split across both T4s (avoids fp16 overflow).
   - **Rendering:** one worker process per GPU renders half the shots, with the transformer in fp16 and the VAE in fp32.
   - **Checks:** black or NaN output is caught and logged as failed.
   - **Output:** `clips/<shot>.mp4` + `manifest.jsonl` (per clip: latency, GPU-minutes, seed, input_hash, status), zipped as `wan22_clips.zip`.
3. `shots.py import <zip>` recomputes each shot's hash from the **current** storyboard and keyframes.
   - **Match:** the clip is copied to `outputs/shots/<shot>-<hash8>.mp4`.
   - **Mismatch:** the storyboard or keyframe changed after export, so the clip is reported **stale** and not imported.
   - **Log:** the manifest lines are appended to `runs.jsonl`.

Colab music works the same way without an export step: the notebook reads `music.prompt`/`bpm` from an uploaded `storyboard.json`, and `music.py import` names each candidate by the hash of the settings in its manifest.

## Assemble

- **Timing:** shot durations come from `narration.shot_timings` (planned, extended to fit narration). Each narration clip starts 0.25 s into its shot.
- **Crossfades:** 0.4 s, with offsets equal to each shot's start time. Every segment is rendered 0.4 s longer, so the overlap never shifts narration sync.
- **Audio:** narration, plus the chosen music ducked with `sidechaincompress` (measured ≈7.6 dB under speech on a test bed), then two-pass `loudnorm` to −14 LUFS / −3.5 dBTP on the WAV mix, which leaves headroom for the 1.9–2.7 dB of true peak the AAC encode adds, so the delivered .mp4 stays under −1.5 dBTP (EXPERIMENTS E-011). One mix is shared by both formats.
- **Subtitles:** `film.en.srt` is the deliverable. They are burned in from an ASS file built from the same cues with PlayRes = frame size, so font size and safe margins are exact pixels per format (9:16: 72 px text, 260 px bottom margin).
- **End card:** Noto Sans Ethiopic (covers Ethiopic and Latin) via `drawtext`. Fonts are copied to `outputs/assemble/fonts/` and referenced by short relative paths; long relative font paths make `drawtext` render wrong glyphs (FAILURES F-009).
- **Speed:** first build ≈10 min on a laptop CPU; with nothing changed ≈5 s.

## Decision: 16:9 export is cropped from the 9:16 keyframes

**Status:** implemented (`keyframes.py` step 4, `common.landscape_crop_box`).

9:16 is the primary version (family watching on phones). For the 16:9 version, each shot's frame is a **full-width 16:9 crop of the 9:16 keyframe**, centred vertically on `shots[].crop_focus_y` (0 = top, 1 = bottom, default 0.4) and upscaled to 1920×1080. Review it in `outputs/keyframes/contact_sheet_16x9.jpg`. Wan clips for `render: "video"` shots get the same crop box in assembly, so stills and motion match.

### Why crop (cost)

| | Crop from 9:16 (chosen) | Generate at 16:9 |
| --- | --- | --- |
| Extra FLUX calls | 0 | +11 keyframes |
| Cloudflare free quota | none | ≈ one more full day: 13 FLUX.2 images used up the 10,000-neuron daily allocation on 2026-11-26 (`FAILURES.md` F-005) |
| Extra Wan renders | 0 | +8 clips (every `render: "video"` shot rendered twice) |
| Consistency between versions | identical content, faces, timing | two separate generations: faces, props and composition drift, and character consistency has to be reviewed twice |
| Iteration | change one keyframe → both versions update | every change regenerates two images (and two clips) |

### What it costs (quality)

- **Resolution:** a 704×1280 frame yields a 704×396 crop, upscaled 2.7×. Wan clips are 480×864, so a video shot's crop is 480×270 (4× upscale): the 16:9 video shots will be noticeably soft.
- **Framing:** only ~31% of the frame height survives. Vertical compositions lose top and bottom (full-body figures, the doorway in s10, the shelf in s08). `crop_focus_y` moves the window but can't recover what's outside it.
- **Composition:** shots were composed for 9:16, so the crops feel tighter than shots designed for landscape.

### Mitigations, if the crops don't hold up

1. Set `crop_focus_y` on shots whose subject sits high or low, then run `python pipeline/keyframes.py sheet` (no model calls) and re-check the contact sheet.
2. Generate the 9:16 keyframes larger (`KEYFRAME_WIDTH=1080`, `KEYFRAME_HEIGHT=1920`): the crop becomes 1080×608 (1.8× upscale), at more neurons per image.
3. Not implemented: pillarbox the full 9:16 frame over a blurred copy of itself.
4. Revisit generating at 16:9 only if the 16:9 version becomes a primary deliverable.
