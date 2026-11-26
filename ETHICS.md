# ETHICS

## Consent record

The film depicts my mother and father (as illustrated characters, not generated from their photos) and mentions my sister. **Consent must be recorded here before generating anything of them.**

**Status:** Mom and Dad gave verbal consent by phone call. No written record yet (see note below the table). Sister: not yet recorded.

| Person | Shown / voiced / mentioned                           | What they agreed to                                                        | How (call, message, in person) | Date & time               | Evidence kept                  |
| ------ | ---------------------------------------------------- | -------------------------------------------------------------------------- | ------------------------------ | ------------------------- | ------------------------------ |
| Mom    | Shown (illustrated), words paraphrased in narration  | Everything I described for the film (blanket consent, no limits given)     | Phone call                     | TODO: date & time of call | None (verbal only)             |
| Dad    | Shown (illustrated)                                  | Everything I described for the film (blanket consent, no limits given)     | Phone call                     | TODO: date & time of call | None (verbal only)             |
| Sister | Mentioned, not shown                                 |                     |                                |             |               |
| Me     | Shown (illustrated), narration via a stock TTS voice | Self                | n/a                            |             | n/a           |

No real voice is cloned. All narration uses a stock Gemini TTS voice.

**Note on evidence:** consent was given verbally, so there is no screenshot. To have a record, a short follow-up message ("Thanks for saying yes on the call to the film: illustrated, not your real face, narration by a computer voice, shared with family and my course") with their reply screenshotted would cover it. They can still withdraw or ask for changes at any time; if they do, the affected files are deleted.

### What the consent request covers

Sent separately to Mom and Dad, by message, so the reply can be screenshotted:

- Shown as a **painted, illustrated character**, not made from any photo of them.
- Mom: the Amharic narration (a stock computer voice, **not a copy of her voice**) retells what she said on the call ("let's celebrate on Sunday when everyone is home").
- Dad: shown hiding the cake and in on the surprise; no voice.
- No real names, photos or locations are given to any AI service.
- The film ends with an AI-made notice.
- Who will see it: the family group chat and my course instructors (add any public posting here before asking).
- They can say no, or ask for changes, now or later.

Sister: mentioned only ("abroad, back on Sunday"). A one-line check with her is planned even though she is not shown.

### Generated before consent was recorded

On 2026-11-26, while building the pipeline, these were generated **before** the table above was filled in (times UTC, from `runs.jsonl`):

| What                                   | Shots                     | When (UTC)    |
| -------------------------------------- | ------------------------- | ------------- |
| Narration (Mom's words paraphrased)    | s01–s11                   | 10:58 – 12:06 |
| Reference sheets of Mom and Dad        | `ref_mom`, `ref_dad`      | 11:16 – 11:17 |
| Keyframes showing Mom or Dad           | s03, s05, s07, s08, s10   | 11:17 – 11:20 |

None of this has been shared beyond the radio cut test. Mom and Dad have since agreed by phone (table above), so generation continues. **If either later withdraws or asks for changes, the affected files in `outputs/` are deleted and nothing of them is regenerated.**

## Private data

No family photos, full names, or locations are sent to free endpoints. Prompts describe characters in general terms only.

What each service actually receives:

| Service                  | Data sent                                                                                      |
| ------------------------ | ---------------------------------------------------------------------------------------------- |
| Gemini TTS (Google)      | The Amharic narration line only (`narration_native`); it says "my mother", never a name.       |
| FLUX.2 (Cloudflare)      | Text prompts with role labels (`mom`, `dad`, `narrator`) and generic descriptions (age range, clothing); AI-generated reference sheets as input images. No real photos. |
| Kaggle (notebook, private dataset) | `shots_job.zip`: the AI-generated keyframes and the same text prompts (role labels + generic descriptions). The Wan model is downloaded from Hugging Face; nothing is uploaded there. |
| Google Colab (music notebook) | `storyboard.json` is uploaded, but only `music.prompt` and `music.bpm` are read; the file also contains the narration lines (no names). Output: instrumental audio only. |
| `runs.jsonl` (committed) | The same prompts and parameters as above; contains no names, photos or locations.              |

Radio cut for feedback is sent privately to family members only.

## Licences

| Component    | Model / tool                                    | Licence / terms                                                                                  | Output use                                   |
| ------------ | ----------------------------------------------- | ------------------------------------------------------------------------------------------------ | -------------------------------------------- |
| Keyframes    | FLUX.2 [dev] via Cloudflare Workers AI          | Cloudflare Workers AI terms; FLUX.2 [dev] model licence from Black Forest Labs (TODO: verify output terms) | Personal / family film, non-commercial       |
| Moving shots | Wan 2.2 TI2V-5B                                 | Apache 2.0                                                                                       | Personal / family film                       |
| Music        | ACE-Step 1.5 (turbo DiT + 1.7B LM, via Colab)   | MIT                                                                                              | Commercial use allowed                       |
| Narration    | Gemini 3.8 Flash TTS (stock voice)              | Gemini API terms                                                                                 | Personal / family film                       |
| Assembly     | FFmpeg (bundled via `imageio-ffmpeg`)           | LGPL/GPL                                                                                         | Tool only; no licence on the output          |

## Risks to watch (anticipated, not yet observed)

These are predictions made before user test 1, to check against the real feedback. They are not feedback.

- **Amharic pronunciation.** A synthetic voice mispronouncing Amharic in a film about my own family is a respect issue, not only a quality one. If native speakers flag words, reword those lines or change voice rather than ship it.
- **Sister and the empty chair.** The Sunday ending is meant to include her; the empty chair (s04, s11) could instead single her out as the one who was missing. Ask her directly, and drop the image if it lands badly.
- **Factual corrections from Dad.** He lived the night; if he corrects details (where the cake was hidden, timing), his version wins unless he agrees to the change for the story.
- **Reported speech in one voice.** Mom's words and mine (s05–s06) are read by the same narrator voice; make sure nobody hears it as Mom's own voice.

## Labelling plan

- AI end card in both exports (from `storyboard.json` → `end_card`).
- The platform's AI disclosure is switched on when posting.
- SynthID/C2PA metadata is left intact. The pipeline doesn't strip it.
