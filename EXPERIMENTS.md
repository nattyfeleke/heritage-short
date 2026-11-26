# EXPERIMENTS

One entry per deliberate change whose outcome I wanted to measure. Evidence points at
`runs.jsonl` line numbers (or `python pipeline/report_runs.py --since <timestamp>`) and at
files in `outputs/`.

## Template

```markdown
## E-XXX: <short title>

- **Date:** YYYY-MM-DD HH:MM (UTC)
- **Hypothesis:** If I <change>, then <measurable outcome>, because <reason>.
- **Change:** What exactly changed (file, field, parameter; before → after).
- **Result:** What happened, with numbers.
- **Evidence (runs.jsonl):** line range / `report_runs.py` command, plus output files.
- **Decision:** Keep / revert / follow-up (and why).
```

---

## E-001: TTS prompt = Amharic line only (no style instruction)

- **Date:** 2026-11-26 11:53 (UTC)
- **Hypothesis:** If only `narration_native` is sent to Gemini TTS, the clips will contain only Amharic, because the English `style_instruction` prefix was being spoken as part of the text.
- **Change:** `pipeline/narration.py`: prompt `"<style_instruction>\n\n<line>"` → `"<line>"`; cache key gained `prompt_format: native_text_only`.
- **Result:** Clip length dropped from 15.2–21.1 s (10 of 11 clips) to 2.4–5.6 s. Before, 10 shots had to be extended to fit and the radio cut ran ~197 s; after, no shot is extended and it runs 82.0 s, matching the storyboard.
- **Evidence (runs.jsonl):** style+text calls lines 3–15 (10:58–11:00); text-only calls lines 48–78 (11:53–11:58). Clips in `outputs/narration/`.
- **Decision:** Keep. Tone now comes only from the chosen voice, so voice selection (E-003) matters more.

## E-002: Per-shot cache invalidation

- **Date:** 2026-11-26 12:06 (UTC)
- **Hypothesis:** Re-running `make radio` with no changes makes 0 TTS calls; changing one shot's `narration_native` makes exactly 1 call, because the cache key is a hash of that shot's line + voice + model + prompt format.
- **Change:** Ran `make radio` twice, then edited s02 `ስለዚህ ማለዳ ደወልኩላት።` → `ስለዚህ በማለዳ ደወልኩላት።` and ran it again.
- **Result:** Second run: 11/11 cache hits. After the edit: 1 call (s02, 3.5 s, new file `s02-e15b3610.wav`), 10 cache hits.
- **Evidence (runs.jsonl):** lines 106–116 (all `cache_hit: true`), lines 117–127 (only s02 `cache_hit: false`).
- **Decision:** Keep. Caching works as designed; reverting s02 would reuse `s02-961ad665.wav` with no call.

## E-003: Narration voice choice (open)

- **Date:**
- **Hypothesis:**
- **Change:** `storyboard.json` → `voice.voice_name` (currently TODO; pipeline falls back to `Kore`). Listen to 3 voices on the same 2–3 lines.
- **Result:**
- **Evidence (runs.jsonl):**
- **Decision:**

## E-004: Fix the timeline confusion from user test 1

- **Date:** 2026-11-26 18:05 (UTC)
- **Hypothesis:** If the narration says how far away I was (s01), when the plan was made (s07) and how I got home that evening (s09), the three confusions from user test 1 go away: "how they managed to arrive that same evening" (Dad), "planned before the morning phone call or after" (sister), "the transition between hiding the cake and travelling home felt a little sudden" (cousin).
- **Change:** `storyboard.json`, `narration_en` + `narration_native`:
  - s01 "…And I was a city away from home." → "…And I was many hours away from home."
  - s07 "Dad and I had already decided. We would not wait." → "Right after that call, Dad and I made a plan from our offices. We would not wait."
  - s09 "That evening, I went home." → "That evening, as soon as I left the office, I took the long bus ride home."
- **Result:** Pending. Narration couldn't be regenerated: the Gemini TTS free-tier daily quota (10/day) was already used (FAILURES F-010); the stage stopped after 1 call. TODO after the reset: `make film` (expected: 3 new TTS calls s01, s07, s09; everything else cached), then `make radio` and re-test with the same three people (user test 2).
- **Evidence (runs.jsonl):** the failed s01 call at 2026-11-26 ~18:05 UTC (`daily quota exhausted`). TODO: line range of the successful re-run.
- **Decision:** Keep the text changes; judge them in user test 2. Amharic lines are drafts: TODO, re-read them aloud before regenerating.

