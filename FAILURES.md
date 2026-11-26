# FAILURES

Things that broke, and what I did about it. `python pipeline/report_runs.py --errors` lists
every distinct error in `runs.jsonl` with counts.

## Template

```markdown
## F-XXX: <short title>

- **Date / stage:** YYYY-MM-DD HH:MM (UTC), <stage> (<shot ids>)
- **What broke:** What I saw (symptom).
- **Error:** Exact message (and runs.jsonl lines).
- **What I tried:** Attempts, in order, including the ones that didn't work.
- **Fix / workaround:** What resolved it (commit/file), or what's still open.
- **Prevention:** How a future run avoids or catches it early.
```

---

## F-001: TTS spoke the English style instruction

- **Date / stage:** 2026-11-26 10:58 (UTC), narration (s01–s11)
- **What broke:** Every clip started with "Read in Amharic. Warm, intimate, unhurried…" read aloud before the Amharic line. Clips were 15–21 s, every shot got stretched and the radio cut ran ~197 s.
- **Error:** None: all calls returned `ok` (runs.jsonl lines 3–15). Found by listening.
- **What I tried:** Checked clip durations in `outputs/narration/timing.json`: 10 of 11 were far longer than the line.
- **Fix / workaround:** Send only `narration_native` to TTS; prompt format added to the cache key so all clips regenerated. See E-001.
- **Prevention:** Style comes from the voice choice (E-003), never from text sent to TTS. After any change to how TTS is called, run `make radio` and check `outputs/narration/timing.json`: an `"extended": true` shot or a clip far longer than its line (normal: 0.10–0.16 s per Ethiopic character) means extra text is being spoken.

## F-002: Gemini text model overloaded (smoke)

- **Date / stage:** 2026-11-26 10:39 (UTC), smoke (text)
- **What broke:** Smoke test stalled on the text check.
- **Error:** `HTTP 503: This model is currently experiencing high demand…` (5 attempts across runs).
- **What I tried:** Retries with backoff (worked as designed, but all attempts failed).
- **Fix / workaround:** Open: transient on Google's side. Re-run later or set `GEMINI_TEXT_MODEL` to another model in `.env`.
- **Prevention:** The film never calls the text model; only `make smoke` does, so a 503 there doesn't block anything. If it persists, set `GEMINI_TEXT_MODEL` in `.env` to another model.

## F-003: Gemini TTS per-minute quota

- **Date / stage:** 2026-11-26 10:58 and 11:53 (UTC), narration (s04, s05, s06, s08)
- **What broke:** Some shots needed retries; s04 used all 3 attempts and failed in one run.
- **Error:** `HTTP 429: You exceeded your current quota…` (8 lines between 8 and 74).
- **What I tried:** Retry honours Gemini's `retryDelay` (~60 s waits). Re-ran the stage; finished clips came from the cache.
- **Fix / workaround:** Re-run fills only the missing clips. Free-tier TTS allows only a few requests per minute.
- **Prevention:** Expect it on the free tier: the retry waits for Gemini's `retryDelay` (E-010) and a second `make narration` fills any gap. Change one line at a time so a run needs only a few calls (E-002).

## F-004: Gemini API key rejected

- **Date / stage:** 2026-11-26 11:56 (UTC), narration (s04–s11)
- **What broke:** 8 shots failed in one second.
- **Error:** `HTTP 401: API key not valid. Please pass a valid API key.` (reason `ACCESS_TOKEN_TYPE_UNSUPPORTED`, lines 58–65).
- **What I tried:** I was rotating the API key between different accounts; the key in `.env` at 11:56:14 was rejected.
- **Fix / workaround:** Put a valid key from another account in `.env` as `GEMINI_API_KEY`; calls succeeded again from 11:56:44 (line 69).
- **Prevention:** After changing any key in `.env`, run `make smoke` (one call per service) before a stage. A 401 is fatal (no retries), so a bad key fails in about a second instead of burning attempts.

## F-005: Cloudflare daily free allocation used up

- **Date / stage:** 2026-11-26 11:20 (UTC), keyframes (s11)
- **What broke:** s11 keyframe never generated; s11 is the only missing keyframe.
- **Error:** `HTTP 429: you have used up your daily free allocation of 10,000 neurons…` (code 4006, lines 30–47). Preceded by one `HTTP 500: Internal server error`.
- **What I tried:** Re-ran; the retries were pointless because the limit is per day.
- **Fix / workaround:** Code 4006 is now treated as fatal (no retries). Re-run `keyframes.py s11` after the daily reset. FLUX.2 [dev] uses roughly the whole daily allocation for 3 reference sheets + 10 keyframes, so iterate on single shots.
- **Prevention:** Budget about 13 FLUX.2 images per day. Iterate on single shots (`python pipeline/keyframes.py s05`) and look at the contact sheet before re-rolling. The stage now stops on the first daily-quota error (E-009), and missing keyframes become placeholder cards, so the film still builds.

## F-006: flux-1-schnell rejects `seed`

- **Date / stage:** 2026-11-26 12:02 (UTC), smoke (flux)
- **What broke:** Smoke FLUX check failed.
- **Error:** `HTTP 400: Bad input: Error: Additional or unevaluated properties '/seed' at '/' not allowed` (line 94).
- **What I tried:** Checked Cloudflare's docs: schnell's schema has only `prompt` and `steps`.
- **Fix / workaround:** Removed `seed` from the schnell requests (`smoke.py`, and the non-FLUX.2 fallback in `keyframes.py`).
- **Prevention:** Before switching models, check the model's input schema on its Cloudflare page; `keyframes.py` sends `seed` and reference images only to FLUX.2.

## F-007: Stage run with the system Python

- **Date / stage:** 2026-11-26, keyframes
- **What broke:** `python pipeline/keyframes.py ref` crashed.
- **Error:** `ModuleNotFoundError: No module named 'jsonschema'` (system Python 3.14 has no project deps). Also `ref` vs `refs`.
- **What I tried:** Ran with `.venv/Scripts/python.exe`.
- **Fix / workaround:** `common.py` now prints which Python is running and how to use the venv; `ref` is accepted as an alias.
- **Prevention:** Run stages through `make` (it uses `.venv`), or call `.venv/Scripts/python.exe` directly. `common.py` names the Python it's running on when a dependency is missing.

## F-008: `make` not on PATH (Windows)

- **Date / stage:** 2026-11-26, all
- **What broke:** `make` not found in Git Bash.
- **Error:** `make: command not found`
- **What I tried:** Found GnuWin32 make at `C:\Program Files (x86)\GnuWin32\bin\make.exe`; it runs the Makefile as written.
- **Fix / workaround:** Add that folder to PATH, or call it by full path.
- **Prevention:** README → Setup lists GNU make; on Windows `winget install ezwinports.make` and run commands from Git Bash.

## F-009: End card rendered wrong glyphs (ffmpeg drawtext + long font path)

- **Date / stage:** 2026-11-26 17:30 (UTC), assemble (end card)
- **What broke:** Amharic on the end card showed as empty boxes and the English as Ethiopic-looking glyphs.
- **Error:** None from ffmpeg: it rendered silently with the wrong glyph mapping.
- **What I tried:** Checked the text file (valid UTF-8) and that the font covers both scripts (Noto Sans Ethiopic includes Latin). Rendered the same font with drawtext, harfbuzz shaping on and off: both correct. Rendered via the 12-level relative path `../../…/assets/fonts/NotoSansEthiopic.ttf`: broken; same file via a short local path: correct.
- **Fix / workaround:** `assemble.py` copies the fonts to `outputs/assemble/fonts/` and filters reference them with short relative paths (`../fonts`, `../../fonts`). Relative because `C:` can't appear in a filtergraph (`:` is a separator).
- **Prevention:** Never pass long or absolute paths into an FFmpeg filtergraph; keep assets next to the work folder. After touching fonts or the end card, look at the last frame of `film_9x16.mp4` before sharing.

## F-010: Clean-clone `make film` stopped by the Gemini TTS daily cap

- **Date / stage:** 2026-11-26 15:15 (UTC), narration (clean clone in /tmp/cleantest)
- **What broke:** First `make film` from a clean clone: 3 clips generated, then every call failed; the second run also failed. Two short DNS outages in between (`getaddrinfo failed`) made it look like a network problem.
- **Error:** `HTTP 429 … You exceeded your current quota` (truncated in the log). A direct request showed the real quota: `GenerateRequestsPerDayPerProjectPerModel-FreeTier`, **limit 10**, `retryDelay: 60033s` (~16.7 h).
- **What I tried:** Checked connectivity (back up), re-ran: same 429s. The pipeline treated it as a per-minute limit: waited 60 s and retried every shot (~20 pointless calls).
- **Fix / workaround:** `common.py` now treats Gemini *PerDay* quotas (or any `retryDelay` > 10 min) like Cloudflare's daily cap (`QuotaExhausted`: no retries); `narration.py` stops at the first one and lists what's missing; the logged error now names the quota and limit. Network errors back off 10 s / 20 s instead of 2 s / 4 s. The film needs 11 TTS calls, so a fresh free-tier key needs two days (or billing); documented in README.
- **Prevention:** Plan TTS calls against the cap: a full narration is 11 calls, so a fresh free key needs two days. Regenerate only changed lines (the cache does this), use a billing-enabled key near a deadline, and the stage now stops after one failed call (E-009).

## F-011: Delivered films peak above 0 dBTP

- **Date / stage:** 2026-11-26 20:50 (UTC), assemble (audio), found while measuring for E-011
- **What broke:** Nothing audible on a laptop, but both `film_9x16.mp4` and `film_16x9.mp4` measure **+0.5 dBTP** true peak, above the −1.5 dBTP target: a clipping risk on phone speakers, where this film is watched.
- **Error:** None. The WAV mix logs −1.44 dBTP (`outputs/assemble/audio/mix-319307cd.json`), so the pipeline looked correct; the overshoot comes from the AAC 192 kbps encode afterwards.
- **What I tried:** Measured one-pass vs two-pass `loudnorm`, then TP targets −1.5 / −2.5 / −3.5 through the same AAC encode (E-011): the encode adds 1.9–2.7 dB.
- **Fix / workaround:** `assemble.py` now normalises the mix to −3.5 dBTP (→ −1.8 dBTP after AAC, −14.3 LUFS). It applies at the next `make assemble`; the current films were kept for user test 2.
- **Prevention:** `make loudness` measures the delivered .mp4 files (not the intermediate WAV) and runs at the end of `make film`, printing FAIL if a film is more than 1 LU off −14 LUFS or above −1.5 dBTP.
