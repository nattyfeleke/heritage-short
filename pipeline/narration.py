"""Stage: narration. One Gemini TTS clip per shot, in the storyboard language (Amharic).

Sends ONLY shots[].narration_native (the Amharic line) to Gemini TTS. Any English
direction in the prompt (e.g. voice.style_instruction) gets read aloud by the TTS
model, so it is not sent; the voice is chosen via voice.voice_name instead.
Cache: outputs/narration/<shot_id>-<hash8>.wav, hash = line + voice name + TTS model
+ prompt format. Existing files are skipped.

After generating, each clip is measured. If it is longer than duration_s - 0.5
the shot is extended to fit (clip + 0.5 s) and a warning is printed; narration is
never cut. shot_timings() is the single source of that timing, used by later stages.

    python pipeline/narration.py            # all shots
    python pipeline/narration.py s01 s05    # a subset
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import common
from common import (
    QuotaExhausted, cache_path, gemini_tts, load_env, load_storyboard, run_model, wav_duration,
)

STAGE = "narration"
FALLBACK_VOICE = "Kore"
LEAD_IN_S = 0.25   # silence before the line starts within its shot
FIT_MARGIN_S = 0.5  # clip must be <= duration_s - FIT_MARGIN_S, else the shot is extended
PROMPT_FORMAT = "native_text_only"  # part of the cache key; bump if the prompt changes


_warned: list[bool] = []  # print the voice fallback warning once per run


def voice_settings(board: dict) -> dict:
    """Resolve TTS model/voice. Storyboard is the source; env vars only fill gaps/override model."""
    v = board["voice"]
    voice = v.get("voice_name", "").strip()
    if not voice or voice.upper().startswith("TODO"):
        voice = os.environ.get("GEMINI_TTS_VOICE", FALLBACK_VOICE)
        if not _warned:
            print(f"  warning: storyboard voice.voice_name not set; using {voice!r}", file=sys.stderr)
            _warned.append(True)
    return {
        "model": os.environ.get("GEMINI_TTS_MODEL") or v["model"],
        "voice": voice,
        "prompt_format": PROMPT_FORMAT,
    }


def narration_inputs(shot: dict, voice: dict) -> dict:
    """Everything that affects a shot's audio, and nothing else (this is what gets hashed)."""
    return {"text": shot.get("narration_native", "").strip(), **voice}


def narration_path(shot: dict, voice: dict) -> Path | None:
    inputs = narration_inputs(shot, voice)
    if not inputs["text"]:
        return None
    return cache_path(STAGE, shot["id"], inputs, "wav")


def shot_timings(board: dict, voice: dict | None = None, require_audio: bool = True) -> list[dict]:
    """Per-shot timeline after fitting narration: start, duration, clip, clip offset."""
    voice = voice or voice_settings(board)
    timeline, t = [], 0.0
    for shot in board["shots"]:
        planned = float(shot["duration_s"])
        clip = narration_path(shot, voice)
        clip_s = None
        if clip is not None:
            if clip.exists():
                clip_s = wav_duration(clip)
            elif require_audio:
                sys.exit(f"Missing narration for {shot['id']} ({clip.name}). Run `make narration`.")
            else:
                clip = None
        duration = planned
        if clip_s is not None and clip_s > planned - FIT_MARGIN_S:
            duration = round(clip_s + FIT_MARGIN_S, 2)
        timeline.append({
            "id": shot["id"],
            "start_s": round(t, 3),
            "planned_s": planned,
            "duration_s": duration,
            "extended": duration > planned,
            "clip": common.rel(clip) if clip else None,
            "clip_s": None if clip_s is None else round(clip_s, 3),
            "clip_offset_s": LEAD_IN_S,
        })
        t += duration
    return timeline


def generate(board: dict, voice: dict, only: set[str] | None = None) -> list[str]:
    """Generate missing clips. Returns ids of shots that failed."""
    failed = []
    for shot in board["shots"]:
        if only and shot["id"] not in only:
            continue
        out = narration_path(shot, voice)
        if out is None:
            print(f"[{shot['id']}] no narration, skipped")
            continue
        inputs = narration_inputs(shot, voice)
        try:
            path, rec = run_model(
                lambda: gemini_tts(voice["model"], voice["voice"], inputs["text"]),
                stage=STAGE, shot_id=shot["id"], model=voice["model"], params=inputs,
                out_path=out,
            )
        except QuotaExhausted as exc:
            # Daily cap (Gemini free tier: 10 TTS requests/day/project): every remaining
            # call would fail the same way, so stop; finished clips stay cached.
            rest = [s["id"] for s in board["shots"]
                    if (not only or s["id"] in only) and narration_path(s, voice)
                    and not narration_path(s, voice).exists()]
            print(f"[{shot['id']}] STOPPED: {exc}\n  not generated: {', '.join(rest)}. "
                  "Re-run after the quota resets (or use a paid key).", file=sys.stderr)
            failed += rest
            break
        except Exception as exc:
            print(f"[{shot['id']}] FAILED: {exc}", file=sys.stderr)
            failed.append(shot["id"])
            continue
        tag = "cached" if rec["cache_hit"] else f"{rec['latency_s']:.1f}s"
        print(f"[{shot['id']}] {path.name}  {wav_duration(path):.2f}s audio  ({tag})")
    return failed


def main(argv: list[str]) -> int:
    load_env()
    board = load_storyboard()
    ids = {s["id"] for s in board["shots"]}
    only = set(argv) or None
    if only and only - ids:
        sys.exit(f"Unknown shot id(s): {', '.join(sorted(only - ids))}")

    voice = voice_settings(board)
    print(f"Narration: model={voice['model']} voice={voice['voice']} lang={board['language']['code']}")
    failed = generate(board, voice, only)

    timeline = shot_timings(board, voice, require_audio=False)
    for row in timeline:
        if row["extended"]:
            print(f"  warning: {row['id']} narration is {row['clip_s']:.2f}s; shot extended "
                  f"{row['planned_s']:.1f}s -> {row['duration_s']:.2f}s", file=sys.stderr)
    timing_file = common.OUTPUTS / STAGE / "timing.json"
    timing_file.write_text(json.dumps(timeline, indent=2), encoding="utf-8")
    total = sum(r["duration_s"] for r in timeline)
    print(f"Timeline: {total:.1f}s of shots (+{board['end_card']['duration_s']}s end card) "
          f"-> {common.rel(timing_file)}")

    if failed:
        print(f"{len(failed)} shot(s) failed: {', '.join(failed)}. Re-run to retry; "
              "finished clips are cached.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
