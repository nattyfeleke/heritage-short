# ARCHITECTURE

## Pipeline

```
storyboard.json ──validate──► narration ──► radio (radio_cut.mp4)
   (contract)          │
                       ├────► keyframes ──► shots (Wan 2.2) ──┐
                       │         │                             ├─► assemble ─► film_9x16.mp4
                       │         └─► keyframes_16x9 (crop) ────┤              film_16x9.mp4
                       └────► music ───────────────────────────┘
```

- **Contract:** `storyboard.json`, validated against `schema/storyboard.schema.json` before every stage. Stages never read each other's outputs through side files; they recompute cache paths from the storyboard (`narration.narration_path`, `narration.shot_timings`, `keyframes.keyframe_path`, `keyframes.landscape_path`).
- **Cache:** `outputs/<stage>/<shot_id>-<hash8>.<ext>`, hash = sha256 of only the inputs that affect that output. Existing file → skipped, logged as `cache_hit: true`.
- **Log:** every model call appends one line to `runs.jsonl` (`common.run_model`). Local image/video work (crops, ffmpeg) is not a model call and is not logged. `pipeline/report_runs.py` summarises it.
- **Retries:** 3 attempts with exponential backoff on 429/5xx (2 s, 4 s) and network errors (10 s, 20 s), honouring `Retry-After` / Gemini `retryDelay`. Daily quotas (Cloudflare code 4006, Gemini `*PerDay*`, or any wait > 10 min) stop the stage instead: retrying cannot help until the reset.

## Assemble

- Per shot: Wan clip (slowed ≤1.5×, then last frame held) → else Ken Burns on the keyframe → else a labelled placeholder card, so `make film` always produces a film. Durations come from `narration.shot_timings` (extended to fit narration).
- Crossfades (0.4 s) use offsets equal to each shot's start time; every segment is rendered 0.4 s longer, so the overlap never shifts narration sync.
- Audio: narration + chosen music ducked with `sidechaincompress` (≈7–8 dB under speech), two-pass `loudnorm` to −14 LUFS / −1.5 dBTP, shared by both formats.
- Subtitles: `film.en.srt` is the deliverable; burned in from an ASS file built from the same cues with PlayRes = frame size, so font size and safe margins are exact pixels per format.
- Caching: segments, mix and end cards are named by input hash; each final film has a stamp with the hash of everything in it. No change → ~5 s no-op.

## Shots: rendered off-machine on Kaggle

There's no local GPU, so the shots stage is a round trip (`docs/kaggle.md`): `shots.py export` writes `shots_job.json` + a keyframes zip → `notebooks/wan22_shots.ipynb` renders on Kaggle 2× T4 → `shots.py import <zip>` files the clips under their cache names and appends the notebook's `manifest.jsonl` to `runs.jsonl`.

- `shots.py` is the single source of generation settings and of each clip's `input_hash`; the notebook only executes the job. On import the hash is recomputed from the current storyboard, and a clip rendered from an older storyboard or keyframe is rejected as stale.
- On the GPUs: the umT5 text encoder runs once in fp32 split across both T4s (avoids fp16 overflow), then one worker per GPU renders half the shots with the transformer in fp16 (T4 has no fast bf16). Clips are 480×864 @ 24 fps, capped at 121 frames (~5 s, Wan 2.2's training length); assembly fills longer shots.
- `make film` never waits on this: `make shots` only reports status, and assembly uses Ken Burns for any video shot without a clip.

## Decision: 16:9 export is cropped from the 9:16 keyframes

**Status:** implemented (`keyframes.py` step 4, `common.landscape_crop_box`).

9:16 is the primary version (family watching on phones). For the 16:9 version each shot's frame is a **full-width 16:9 crop of the 9:16 keyframe**, centred vertically on `shots[].crop_focus_y` (0 = top, 1 = bottom, default 0.4), upscaled to 1920×1080 → `outputs/keyframes_16x9/`. Review it in `outputs/keyframes/contact_sheet_16x9.jpg`. Wan clips for `render: "video"` shots get the same crop box in assembly, so stills and motion match.

### Why crop (cost)

| | Crop from 9:16 (chosen) | Generate at 16:9 |
| --- | --- | --- |
| Extra FLUX calls | 0 | +11 keyframes |
| Cloudflare free quota | none | ≈ one more full day: 13 FLUX.2 images used up the 10,000-neuron daily allocation on 2026-11-26 (`FAILURES.md` F-005) |
| Extra Wan renders | 0 | +8 clips (every `render: "video"` shot rendered twice; local GPU time doubles) |
| Consistency between versions | identical content, faces, timing | two separate generations: faces, props and composition drift between versions, and character consistency has to be reviewed twice |
| Iteration | change one keyframe → both versions update | every change regenerates two images (and two clips) |

### What it costs (quality)

- **Resolution:** a 704×1280 frame yields a 704×396 crop, upscaled 2.7× to 1920×1080. The 16:9 version will look softer than the 9:16. Wan clips are only 480×864, so a video shot's crop is 480×270 (4× upscale): the 16:9 video shots will be noticeably soft.
- **Framing:** only ~31% of the frame height survives. Vertical compositions lose their top and bottom: full-body figures, the doorway in s10, the high shelf in s08. `crop_focus_y` moves the window but can't recover what's outside it.
- **Composition:** the shots were composed for 9:16, so the 16:9 crops will feel tighter than shots designed for landscape.

### Mitigations, if the crops don't hold up

1. Set `crop_focus_y` on shots whose subject sits high or low, then run `python pipeline/keyframes.py sheet` (no model calls) and re-check the contact sheet.
2. Generate the 9:16 keyframes larger (`KEYFRAME_WIDTH=1080`, `KEYFRAME_HEIGHT=1920`): the crop becomes 1080×608 (1.8× upscale). That's more neurons per image, but still one set of images.
3. Not implemented: pillarbox the full 9:16 frame over a blurred copy of itself for shots where any crop loses the subject.
4. Revisit generating at 16:9 only if the 16:9 version becomes a primary deliverable.
