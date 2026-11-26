# ETHICS

## Consent record

The film depicts my mother and father (as illustrated characters, not generated from their photos) and mentions my sister. **Consent must be recorded here before generating anything of them.**

| Person | Shown / voiced / mentioned                           | What they agreed to | How (call, message, in person) | Date & time | Evidence kept |
| ------ | ---------------------------------------------------- | ------------------- | ------------------------------ | ----------- | ------------- |
| Mom    | Shown (illustrated), words paraphrased in narration  |                     |                                |             |               |
| Dad    | Shown (illustrated)                                  |                     |                                |             |               |
| Sister | Mentioned, not shown                                 |                     |                                |             |               |
| Me     | Shown (illustrated), narration via a stock TTS voice | Self                | n/a                            |             | n/a           |

No real voice is cloned. All narration uses a stock Gemini TTS voice.

## Private data

No family photos, full names, or locations are sent to free endpoints. Prompts describe characters in general terms only.

## Licences

| Component    | Model / tool                 | Licence / terms  | Output use             |
| ------------ | ---------------------------- | ---------------- | ---------------------- |
| Keyframes    | FLUX (Cloudflare Workers AI) |                  |                        |
| Moving shots | Wan 2.2 TI2V-5B              | Apache 2.0       |                        |
| Music        | ACE-Step 1.5                 |                  | Commercial use allowed |
| Narration    | Gemini 3.8 Flash TTS         | Gemini API terms |                        |
| Assembly     | FFmpeg                       | LGPL/GPL         |                        |

## Labelling plan

- AI end card in both exports (from `storyboard.json` → `end_card`).
- The platform's AI disclosure is switched on when posting.
- SynthID/C2PA metadata is left intact. The pipeline doesn't strip it.
