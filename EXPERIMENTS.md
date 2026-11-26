# EXPERIMENTS

One entry per deliberate change whose outcome I wanted to measure. Evidence points at
`runs.jsonl` line numbers (or `python pipeline/report_runs.py --since <timestamp>`) and at
files in `outputs/`. Local experiments (no model calls) used scripts that rebuild the inputs from
the cached files; the commands are given in each entry.

| ID | Question | Status | Decision |
| --- | --- | --- | --- |
| E-001 | Does the TTS speak the style instruction? | Done | Keep: send the Amharic line only |
| E-002 | Does editing one line regenerate only that clip? | Done | Keep the per-shot cache key |
| E-003 | Which narration voice? | Open (needs TTS quota) | – |
| E-004 | Do the narration changes fix the timeline confusion from user test 1? | Text changed; re-test pending | Keep the text, judge in user test 2 |
| E-005 | Reference sheet vs front-facing portrait as FLUX.2 reference | Done | Keep portraits |
| E-006 | Does changing a character re-render only that character's shots? | Done | Keep refs in the keyframe hash |
| E-007 | 16:9 version: crop the 9:16 keyframe or generate a new one? | Done | Keep crop |
| E-008 | Which `crop_focus_y` keeps the faces in s10/s11 at 16:9? | Done | 0.5 for s10 and s11 |
| E-009 | Stop on a daily quota instead of retrying? | Done | Keep |
| E-010 | Does honouring Gemini's `retryDelay` rescue per-minute 429s? | Done | Keep, with a re-run as the backstop |
| E-011 | Does the delivered .mp4 meet −14 LUFS / −1.5 dBTP? | Done | Changed: mix at −3.5 dBTP |
| E-012 | FLUX.1 [schnell] or FLUX.2 [dev] for keyframes? | Done | FLUX.2 [dev] |
| E-013 | Is a no-change re-run free? | Done | Keep |
| E-014 | Does the drawtext font path change the end-card glyphs? | Done | Short local font paths |

## Template

```markdown
## E-XXX: <short title>

- **Date:** YYYY-MM-DD HH:MM (UTC)
- **Hypothesis:** If I <change>, then <measurable outcome>, because <reason>.
- **Fixed:** What was held constant (seeds, prompts, sizes, model, inputs).
- **Change:** What exactly changed (file, field, parameter; before → after).
- **Result:** What happened, with numbers.
- **Evidence (runs.jsonl):** line range / `report_runs.py` command, plus output files.
- **Decision:** Keep / revert / follow-up (and why).
```

---

## E-001: TTS prompt = Amharic line only (no style instruction)

- **Date:** 2026-11-26 11:53 (UTC)
- **Hypothesis:** If only `narration_native` is sent to Gemini TTS, the clips will contain only Amharic, because the English `style_instruction` prefix was being spoken as part of the text.
- **Fixed:** Model `gemini-3.8-flash-tts`, voice `Kore`, the same 11 Amharic lines.
- **Change:** `pipeline/narration.py`: prompt `"<style_instruction>\n\n<line>"` → `"<line>"`; cache key gained `prompt_format: native_text_only`.
- **Result:** Clip length dropped from 15.2–21.1 s (10 of 11 clips) to 2.4–5.6 s. Before, 10 shots had to be extended to fit and the radio cut ran ~197 s; after, no shot is extended and it runs 82.0 s, matching the storyboard.
- **Evidence (runs.jsonl):** style+text calls lines 3–15 (10:58–11:00); text-only calls lines 48–78 (11:53–11:58). Clips in `outputs/narration/`.
- **Decision:** Keep. Tone now comes only from the chosen voice, so voice selection (E-003) matters more.

## E-002: Per-shot cache invalidation

- **Date:** 2026-11-26 12:06 (UTC)
- **Hypothesis:** Re-running `make radio` with no changes makes 0 TTS calls; changing one shot's `narration_native` makes exactly 1 call, because the cache key is a hash of that shot's line + voice + model + prompt format.
- **Fixed:** Voice, model, prompt format and the other 10 lines.
- **Change:** Ran `make radio` twice, then edited s02 `ስለዚህ ማለዳ ደወልኩላት።` → `ስለዚህ በማለዳ ደወልኩላት።` and ran it again.
- **Result:** Second run: 11/11 cache hits. After the edit: 1 call (s02, 3.5 s, new file `s02-e15b3610.wav`), 10 cache hits.
- **Evidence (runs.jsonl):** lines 106–116 (all `cache_hit: true`), lines 117–127 (only s02 `cache_hit: false`).
- **Decision:** Keep. Caching works as designed; reverting s02 would reuse `s02-961ad665.wav` with no call.

## E-003: Narration voice choice (open)

- **Date:**
- **Hypothesis:** A warmer, slower voice than the fallback `Kore` will sound more like "telling a family story at the dinner table", as rated by two native Amharic speakers in the family.
- **Fixed:** The same 3 lines (s03, s05, s10), model, prompt format (text only).
- **Change:** `storyboard.json` → `voice.voice_name` (currently TODO; pipeline falls back to `Kore`). 3 voices × 3 lines = 9 TTS calls (one day of free quota, so it runs after E-004).
- **Result:**
- **Evidence (runs.jsonl):**
- **Decision:**

## E-004: Fix the timeline confusion from user test 1

- **Date:** 2026-11-26 18:05 (UTC)
- **Hypothesis:** If the narration says how far away I was (s01), when the plan was made (s07) and how I got home that evening (s09), the three confusions from user test 1 go away: "how they managed to arrive that same evening" (Dad), "planned before the morning phone call or after" (sister), "the transition between hiding the cake and travelling home felt a little sudden" (cousin).
- **Fixed:** Pictures, shot order and durations, voice, and the other 8 lines.
- **Change:** `storyboard.json`, `narration_en` + `narration_native`:
  - s01 "…And I was a city away from home." → "…And I was many hours away from home."
  - s07 "Dad and I had already decided. We would not wait." → "Right after that call, Dad and I made a plan from our offices. We would not wait."
  - s09 "That evening, I went home." → "That evening, as soon as I left the office, I took the long bus ride home."
- **Result:** Pending. Narration couldn't be regenerated: the Gemini TTS free-tier daily quota (10/day) was already used (FAILURES F-010); the stage stopped after 1 call. TODO after the reset: `make film` (expected: 3 new TTS calls s01, s07, s09; everything else cached), then `make radio` and re-test with the same three people. Measured outcome: how many of the 3 testers still report a timeline/distance confusion (user test 1: 3 of 3).
- **Evidence (runs.jsonl):** line 189, the failed s01 call at 2026-11-26 18:02 UTC (`daily quota exhausted`). TODO: line range of the successful re-run.
- **Decision:** Keep the text changes; judge them in user test 2. Amharic lines are drafts: TODO, re-read them aloud before regenerating.

## E-005: Reference sheet vs front-facing portrait as the FLUX.2 character reference

- **Date:** 2026-11-26 13:17 (UTC)
- **Hypothesis:** If each character's reference is a front-facing head-and-shoulders portrait (768×1024) instead of a two-figure reference sheet (1024×768: full body + portrait), the shots will keep the described details (glasses, scarf) and follow each shot's own framing, because in the sheet the face is a small part of the 496 px image FLUX.2 receives, and the full-body pose gets copied.
- **Fixed:** For every shot: the same prompt text (checked: identical strings in lines 19–28 and 139–148), the same seed (narrator 1101, mom 2202, dad 3303), 704×1280, 20 steps, `@cf/black-forest-labs/flux-2-dev`. Only the `refs` images differed.
- **Change:** `pipeline/keyframes.py` reference prompt "character reference sheet… Left: full body… Right: head-and-shoulders" → "character reference portrait… front-facing, head and shoulders"; size 1024×768 → 768×1024; references moved to `outputs/refs/`.
- **Result:** 9 character shots compared side by side (one rater, me, looking at both sets):

  | Check | v1 sheet refs | v2 portrait refs |
  | --- | ---: | ---: |
  | Mom shots that copy the sheet's standing, arms-down, full-length pose (s03, s05, s10) | 2 of 3 | 0 of 3 |
  | s05 shows the requested `medium_close_up` | no (waist-up, standing) | yes |
  | Dad's reading glasses visible in s07 (in his description) | no | yes |
  | Narrator matches the reference (hair, grey hoodie) in s01, s06, s09, s10 | 4 of 4 | 4 of 4 |
  | Mean / median latency of the same 9 shots | 20.4 s / 10.9 s | 11.3 s / 9.9 s |

  Worse in v2: the s08 insert became an awkward crouch under the shelf, and Mom's scarf turned into a turban-style wrap (the same in every v2 shot). Mom looks older in s10 than in s03 in both versions. The latency gap comes from two v1 outliers (51 s, 43 s on s07/s08), probably server load, so I don't attribute it to the references.
- **Evidence (runs.jsonl):** v1 lines 16–31 (refs `ref_*.png`), v2 lines 133–149 (refs `outputs/refs/*.png`). Both image sets are still in `outputs/keyframes/` (v1 at 11:17–11:20 UTC, v2 at 13:18–13:20 UTC).
- **Decision:** Keep portraits. Follow-up: re-roll s08 with a new `seed` (it also crops badly at 16:9, E-008).

## E-006: Changing a character re-renders only the shots it appears in

- **Date:** 2026-11-26 13:18 (UTC)
- **Hypothesis:** Because each keyframe's cache key includes the file names of its reference portraits (which contain their own hash), replacing the references regenerates exactly the shots with characters, and s04 (no characters) stays cached.
- **Fixed:** Shot prompts, seeds, sizes, model.
- **Change:** The E-005 switch from sheets to portraits changed all three reference files at once.
- **Result:** 10 of 11 shots regenerated (s01–s03, s05–s11); s04 was a cache hit (line 142). Every regenerated shot's logged `refs` names the new portrait files. 10 calls instead of 11; with only Mom's portrait changed, the same rule regenerates 4 shots (s03, s05, s10, s11) and leaves 7.
- **Evidence (runs.jsonl):** lines 133–135 (new portraits), 139–149 (10 new keyframes, s04 `cache_hit: true`).
- **Decision:** Keep the references in the keyframe hash. The README's "Change a character everywhere" row relies on it.

## E-007: 16:9 version by cropping vs generating a second keyframe

- **Date:** 2026-11-26 (decided while building the keyframe stage); measured 20:55 (UTC)
- **Hypothesis:** Cropping each 9:16 keyframe to 16:9 costs nothing and takes seconds, while generating 11 landscape keyframes would cost roughly as many neurons as the 9:16 set, at the price of losing the top and bottom of each frame.
- **Fixed:** The 11 current 9:16 keyframes; output 1920×1080.
- **Change:** `keyframes.py` derives `outputs/keyframes_16x9/` from the 9:16 frames (full-width crop, `crop_focus_y`) instead of a second FLUX.2 call per shot.
- **Result:**

  | | Crop (chosen) | Generate 11 × 1280×704 |
  | --- | ---: | ---: |
  | Model calls | 0 | 11 (+ retries) |
  | Neurons (published tile formula, 13 reference inputs) | 0 | 33,200–54,400 |
  | List price | $0 | $0.37–$0.60 |
  | Free-tier days (10,000 neurons/day) | 0 | 3.3–5.4 (≈ 0.85 at the observed 769/image) |
  | Wall-clock time | 5.0 s for 11 crops (local Pillow) | ≈ 2 min of model latency (11 × 11.3 s mean, E-005) |

  Cost of the shortcut: only 396 of 1280 rows (31%) survive, upscaled 2.7× to 1080 p, so the 16:9 frames are softer, and 3 of 11 shots lost a key element at the default focus (E-008).
- **Evidence (runs.jsonl):** no lines (local work isn't a model call); neuron arithmetic as in `COSTS.md`; crops in `outputs/keyframes_16x9/`, review sheet `outputs/keyframes/contact_sheet_16x9.jpg`.
- **Decision:** Keep cropping: 9:16 is the primary format for this audience. Decision record in `ARCHITECTURE.md`.

## E-008: Crop focus for s10 and s11 at 16:9

- **Date:** 2026-11-26 20:55 (UTC)
- **Hypothesis:** The emotional peak (s10: Mom's face and mine at the door) and the ending (s11: three faces and the cake) sit lower than the default focus 0.4, so `crop_focus_y` 0.5 keeps all faces and the cake in the 16:9 frame. (After user test 1 I had guessed 0.3 for s10.)
- **Fixed:** The same 9:16 keyframes (`s10-92981248.png`, `s11-ccb3a457.png`), crop box from `common.landscape_crop_box`.
- **Change:** `crop_focus_y` 0.3 / 0.4 / 0.5, rendered side by side.
- **Result:**

  | Shot | 0.3 (rows 186–582) | 0.4 default (rows 314–710) | 0.5 (rows 442–838) |
  | --- | --- | --- | --- |
  | s10 | Both faces cut below the eyes | Mom whole; my face cut at the frame edge | Both faces and Mom's hands whole |
  | s11 | Faces cut at the eyes, mostly wall | Three faces, no cake | Three faces and the lit cake |

  My earlier 0.3 guess was wrong (worst of the three). Across all 11 shots at 0.4, 8 kept their key element; s08 (cake box), s10 and s11 didn't. With 0.5 on s10/s11: 10 of 11.
- **Evidence (runs.jsonl):** none (local). `outputs/keyframes/contact_sheet_16x9.jpg` (regenerated with `python pipeline/keyframes.py sheet`: "2 new" crops, 0 model calls, `runs.jsonl` unchanged at 189 lines).
- **Decision:** `"crop_focus_y": 0.5` on s10 and s11 in `storyboard.json`. The 16:9 film picks it up at the next `make assemble`. s08 needs a new keyframe (E-005 follow-up), not a crop change.

## E-009: Treat daily quotas as fatal instead of retrying

- **Date:** 2026-11-26 12:43 (Cloudflare) and 18:02 (Gemini) (UTC)
- **Hypothesis:** Recognising a *daily* limit (Cloudflare code 4006; Gemini `…PerDay…` quota or `retryDelay` > 10 min) and stopping the stage cuts wasted calls to 1 per run, because retries can't succeed until the daily reset.
- **Fixed:** Same keys, same exhausted quotas, same shots.
- **Change:** `common.py`: `QuotaExhausted` (no retries), raised by `_is_daily_quota`; `keyframes.py` / `narration.py` stop the stage on the first one and list what's missing.
- **Result:**

  | Provider | Before | After |
  | --- | --- | --- |
  | Cloudflare, quota gone | 3 attempts on s11 per run (lines 29–31, 45–47) | Fatal but stage continued: 1 per job, 3 jobs (lines 128–130); then stage stops: **1 attempt per run** (line 131) |
  | Gemini TTS, daily cap of 10 | ~20 attempts in the clean-clone run, each with a 60 s wait (F-010) | **1 attempt**, stage stopped, 10 shots listed as missing (line 189) |

- **Evidence (runs.jsonl):** lines 29–31, 45–47, 128–131, 189; the clean-clone log is described in FAILURES F-010.
- **Decision:** Keep. A run on an exhausted quota now costs one call and about a second instead of minutes.

## E-010: Honour Gemini's `retryDelay` on per-minute 429s

- **Date:** 2026-11-26 10:58–11:58 (UTC)
- **Hypothesis:** Waiting for the server's `retryDelay` (capped at 60 s) instead of the fixed 2 s → 4 s backoff lets most per-minute 429s succeed within the 3 attempts.
- **Fixed:** Same model, voice, lines; free tier.
- **Change:** `common._backoff_seconds` uses `Retry-After` / `retryDelay` when present.
- **Result:** 3 complete per-minute retry sequences: s06 succeeded on attempt 3 after 84 s (lines 8–10); s08 succeeded on attempt 3 after 64 s (lines 73–75); s04 failed after 3 attempts over 2 min (lines 51–53) and was filled by the next run (line 69). **2 of 3 recovered without a re-run**; the third cost one extra `make` invocation and no regenerated clips.
- **Evidence (runs.jsonl):** lines 8–10, 51–53, 69, 73–75.
- **Decision:** Keep. Not worth more attempts: the cache makes a re-run cheap.

## E-011: Loudness of the delivered film (true peak after AAC)

- **Date:** 2026-11-26 20:50 (UTC)
- **Hypothesis:** The two-pass `loudnorm` mix (−14 LUFS / −1.5 dBTP) still meets both targets after the AAC 192 kbps encode in the final .mp4.
- **Fixed:** The film's voice track rebuilt from the 11 narration clips at their shot start times + 0.25 s (the clips in the current film); ffmpeg 9.0.2; AAC 192 kbps; measured with `ebur128=peak=true`.
- **Change:** One-pass vs two-pass `loudnorm`, then TP target −1.5 / −2.5 / −3.5, each measured before and after the AAC encode.
- **Result:**

  | Version | Integrated | True peak (WAV) | True peak (after AAC) |
  | --- | ---: | ---: | ---: |
  | Raw voice track (no normalisation) | −14.1 LUFS | +0.1 dBTP | – |
  | One-pass, TP −1.5 | −14.4 LUFS | −1.4 | – |
  | Two-pass linear, TP −1.5 (what shipped) | −14.1 LUFS | −1.4 | **+0.5** |
  | Two-pass linear, TP −2.5 | −14.2 LUFS | −2.4 | +0.3 |
  | Two-pass linear, TP −3.5 | −14.3 LUFS | −3.4 | **−1.8** |
  | `outputs/final/film_9x16.mp4` and `film_16x9.mp4` as built | −14.1 LUFS | – | +0.5 |

  The hypothesis was wrong: the encode adds 1.9–2.7 dB of true peak, so the delivered films peak **above 0 dBTP** (clipping risk on phone speakers). Two-pass is 0.3 LU closer to target than one-pass. Gemini's raw TTS is already at −14 LUFS, so without music, normalisation mostly controls peaks.
- **Evidence (runs.jsonl):** none (local FFmpeg). Script: `experiments/e011_loudnorm.py`; delivered films checked with `make loudness`; `outputs/assemble/audio/mix-319307cd.json` logs −14.13 LUFS / −1.44 dBTP for the WAV mix that went into the films.
- **Decision:** Changed `assemble.py` `LOUDNESS["TP"]` −1.5 → −3.5 (comment links here). It takes effect at the next `make assemble`; the current films were left as they are for user test 2. Follow-up: re-measure the rebuilt film; the margin is small (−1.8 vs −1.5).

## E-012: FLUX.1 [schnell] vs FLUX.2 [dev] for keyframes

- **Date:** 2026-11-26 12:02–13:17 (UTC)
- **Hypothesis:** schnell is much faster and cheaper, but FLUX.2 [dev] is needed because only it takes a seed and reference images, which character consistency depends on.
- **Fixed:** The same style block; Cloudflare Workers AI; one account.
- **Change:** Smoke test on `@cf/black-forest-labs/flux-1-schnell` (4 steps) vs the keyframe stage on `@cf/black-forest-labs/flux-2-dev` (20 steps, 704×1280, up to 3 references).
- **Result:** schnell: 3.3 s, 58 neurons per image (published rates); a request with `seed` is rejected (`HTTP 400 … '/seed' … not allowed`, F-006), and it accepts no input images. FLUX.2 [dev]: 11.3 s mean, 2,834–4,486 neurons per image (published formula), seed and up to 4 references accepted. FLUX.2 [dev] is ~3.4× slower and ~50–80× more neurons.
- **Evidence (runs.jsonl):** schnell lines 94 (400 with seed) and 132 (ok, 3.28 s); FLUX.2 [dev] lines 133–149.
- **Decision:** FLUX.2 [dev] for refs and keyframes: without seeds and references the characters can't stay the same across shots. schnell stays in `make smoke` as a cheap key check.

## E-013: A no-change re-run is free

- **Date:** 2026-11-26 17:32 (UTC)
- **Hypothesis:** With every output cached, `make film` makes 0 model calls and finishes in seconds, because each stage checks `outputs/<stage>/<id>-<hash8>` before calling.
- **Fixed:** `storyboard.json`, `.env`, `outputs/`.
- **Change:** None: ran `make film` twice.
- **Result:** Second run: 25 cache lookups (11 narration, 3 portraits, 11 keyframes), **0 calls**, all logged within 1 s; the whole `make film` took about 10 s, mostly FFmpeg stamp checks and venv setup. In a scratch copy, editing only s08's line gave 1 new call and 24 cache hits.
- **Evidence (runs.jsonl):** lines 164–188 (all `cache_hit: true`).
- **Decision:** Keep. It's what makes free-tier iteration possible.

## E-014: End-card font path and Ethiopic glyphs

- **Date:** 2026-11-26 17:30 (UTC)
- **Hypothesis:** The end card's broken glyphs come from how ffmpeg `drawtext` resolves the font file, not from the font or the text, so a short path to the same file renders correctly.
- **Fixed:** The same UTF-8 text file, the same `NotoSansEthiopic.ttf`, the same ffmpeg build.
- **Change:** Font referenced by a 12-level relative path vs a short local path; harfbuzz shaping on vs off.
- **Result:** Long path: 0 of 2 scripts correct (Amharic as boxes, English as Ethiopic-looking glyphs). Short path: 2 of 2 correct, with shaping on and off.
- **Evidence (runs.jsonl):** none (local FFmpeg); FAILURES F-009.
- **Decision:** `assemble.py` copies fonts to `outputs/assemble/fonts/` and uses short relative paths.
