# Project: "Sunday Can Wait", a 60–90 s heritage short

A family film about surprising my mom on her birthday. Audience: my family, watching on phones (9:16 is primary).

## Rules for the agent

- Python 3.11. One script per stage in `pipeline/`: narration, keyframes, shots, music, assemble. Shared helpers in `pipeline/common.py`.
- `storyboard.json` is the only contract between stages. Validate it against `schema/storyboard.schema.json` before every stage runs. Fail loudly on errors.
- Every model call appends one JSON line to `runs.jsonl`: timestamp, stage, shot_id, model, params, seed, latency_s, cost_usd, status, cache_hit, error.
- Cache per shot: `outputs/<stage>/<shot_id>-<hash8>.<ext>`, where hash = sha256 of only the inputs that stage uses for that shot (plus the style_block and character descriptions where relevant). If the file exists, skip it and log cache_hit=true.
- Retries: 3 attempts with exponential backoff on 429/5xx/timeouts. Log each failure.
- Shots with `render: "video"` use Wan 2.2 clips from `outputs/shots/` if present, otherwise fall back to a Ken Burns pan/zoom of the keyframe. Never block the film on missing video.
- Secrets come only from `.env` (never committed). Keep `.env.example` current.
- `make film` runs everything end to end from a clean clone. `make validate` checks the storyboard.
- Don't send real names, photos, or locations to any model.
- After each task: stop, summarize the changes, and suggest a commit message. Do not commit yourself.

## Amharic specifics

- Narration language is Amharic (`am`). Send `narration_native` to Gemini TTS; English subtitles come from `narration_en`.
- Any on-screen Amharic text (the end card) needs an Ethiopic font: install Noto Sans Ethiopic and pass its path to FFmpeg drawtext/subtitles. Without it the glyphs render as boxes.
- After generating narration, measure each clip with ffprobe. If a clip is longer than `duration_s - 0.5`, extend that shot to fit and log a warning; never cut narration off.
